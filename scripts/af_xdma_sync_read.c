/*
 * af_xdma_sync_read.c - Synchronous blocking read() XDMA C2H reader for ApertureForge.
 *
 * Strictly zero Linux AIO (no io_setup / io_submit / io_getevents).
 * Reads aligned frames synchronously from /dev/xdma0_c2h_0 (or mock FIFO/file when
 * compiled with -DAF_TEST_MOCK_SYNC), checks strict alignment and sequence continuity,
 * and streams raw frames to stdout via a lock-free SPSC ring buffer and writer thread.
 *
 * Optional user-space tuning & diagnostic flags (all default off / backward compatible):
 *   --diag-gap-ms <F>   : log GAP_EVENT / SEQ_GAP_EVENT with read_dur_ms vs user_gap_ms (default 3.0)
 *   --watchdog-thread   : use lightweight 50ms background watchdog thread instead of per-read setitimer()
 *   --mlock             : mlockall(MCL_CURRENT | MCL_FUTURE) to prevent page faults in hot loop
 *   --reader-cpu <N>    : pin main read thread to logical CPU N via pthread_setaffinity_np
 *   --writer-cpu <N>    : pin writer_thread to logical CPU N via pthread_setaffinity_np
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define DEFAULT_FRAME_LEN 8032
#define READ_SZ           131072 /* 32 x 4 KB page-aligned; fits one 16-frame 128,512 B EOP batch */
#define RING_SLOTS        16384  /* ~131 MB userspace ring buffer */
#define MAX_GAP_LOG       64
#define DEFAULT_GAP_LOG_MS 3.0

static size_t g_frame_len = DEFAULT_FRAME_LEN;
static volatile sig_atomic_t g_stop_requested = 0;
static volatile sig_atomic_t g_stop_signal = 0;
static volatile sig_atomic_t g_alarm_fired = 0;

static void on_stop_signal(int sig) {
    g_stop_signal = sig;
    g_stop_requested = 1;
}

static void on_alarm(int sig) {
    (void)sig;
    g_alarm_fired = 1;
}

static double mono_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t mono_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static void arm_read_watchdog(double timeout_s) {
    struct itimerval it;
    memset(&it, 0, sizeof(it));
    if (timeout_s > 0.0) {
        it.it_value.tv_sec = (time_t)timeout_s;
        it.it_value.tv_usec = (suseconds_t)((timeout_s - (double)it.it_value.tv_sec) * 1e6);
        if (it.it_value.tv_sec == 0 && it.it_value.tv_usec < 10000) {
            it.it_value.tv_usec = 10000;
        }
    }
    setitimer(ITIMER_REAL, &it, NULL);
}

/* Lightweight background watchdog thread (avoids 10,000 setitimer() syscalls/s in hot loop) */
static atomic_int g_wd_active = 0;
static atomic_uint_fast64_t g_wd_enter_ns = 0;
static atomic_int g_wd_stop = 0;
static pthread_t g_main_tid;
static uint64_t g_wd_timeout_ns = 0;

static void *watchdog_thread(void *arg) {
    (void)arg;
    struct timespec ts = {0, 50000000}; /* 50 ms */
    while (!atomic_load_explicit(&g_wd_stop, memory_order_acquire)) {
        nanosleep(&ts, NULL);
        if (atomic_load_explicit(&g_wd_stop, memory_order_acquire)) break;
        if (atomic_load_explicit(&g_wd_active, memory_order_acquire)) {
            uint64_t enter = atomic_load_explicit(&g_wd_enter_ns, memory_order_acquire);
            uint64_t now = mono_ns();
            if (enter > 0 && now > enter && (now - enter) >= g_wd_timeout_ns) {
                g_alarm_fired = 1;
                pthread_kill(g_main_tid, SIGALRM);
            }
        }
    }
    return NULL;
}

static int pin_current_thread(int cpu) {
    if (cpu < 0) return 0;
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    return pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
}

typedef struct {
    double   t_enter;
    double   t_mono;
    double   gap_ms;
    double   read_dur_ms;
    double   user_gap_ms;
    uint32_t seq_lo;
    uint32_t seq_hi;
    uint32_t seq_missing;
    uint64_t ring_occ;
    long     nvcsw;
    long     nivcsw;
    int      cpu_before;
    int      cpu_after;
    size_t   bytes;
    int      is_seq_gap;
} gap_rec_t;

static uint8_t *ring_buf = NULL;
static atomic_uint_fast64_t ring_head = 0;
static atomic_uint_fast64_t ring_tail = 0;
static atomic_int rx_done = 0;
static atomic_int writer_failed = 0;
static uint64_t ring_overruns = 0;
static uint64_t ring_hwm = 0;
static uint64_t bytes_written = 0;
static int g_writer_cpu = -1;

static int write_all(int fd, const void *buf, size_t n) {
    const uint8_t *p = (const uint8_t *)buf;
    while (n > 0) {
        ssize_t w = write(fd, p, n);
        if (w < 0) {
            if (errno == EINTR) {
                if (g_stop_requested) return -1;
                continue;
            }
            return -1;
        }
        if (w == 0) return -1;
        p += (size_t)w;
        n -= (size_t)w;
        bytes_written += (uint64_t)w;
    }
    return 0;
}

static void *writer_thread(void *arg) {
    (void)arg;
    if (g_writer_cpu >= 0) {
        pin_current_thread(g_writer_cpu);
    }
    while (1) {
        uint64_t tail = atomic_load_explicit(&ring_tail, memory_order_relaxed);
        uint64_t head = atomic_load_explicit(&ring_head, memory_order_acquire);
        if (tail == head) {
            if (atomic_load_explicit(&rx_done, memory_order_acquire) || g_stop_requested) break;
            struct timespec ts = {0, 100000};
            nanosleep(&ts, NULL);
            continue;
        }
        uint64_t idx = tail & (RING_SLOTS - 1);
        uint64_t avail = head - tail;
        uint64_t contig = RING_SLOTS - idx;
        uint64_t n = avail < contig ? avail : contig;
        if (n > 128) n = 128;
        if (write_all(STDOUT_FILENO, ring_buf + idx * g_frame_len, (size_t)(n * g_frame_len)) < 0) {
            atomic_store_explicit(&writer_failed, 1, memory_order_release);
            break;
        }
        atomic_store_explicit(&ring_tail, tail + n, memory_order_release);
    }
    return NULL;
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_stop_signal;
    sigemptyset(&sa.sa_mask);
    /* Deliberately no SA_RESTART so blocking read() returns EINTR immediately on SIGTERM/SIGINT */
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    struct sigaction sa_alrm;
    memset(&sa_alrm, 0, sizeof(sa_alrm));
    sa_alrm.sa_handler = on_alarm;
    sigemptyset(&sa_alrm.sa_mask);
    sigaction(SIGALRM, &sa_alrm, NULL);

    double idle_timeout_s = 5.0;
    double flush_s = 0.25;
    double telem_interval_s = 1.0;
    double gap_log_ms = DEFAULT_GAP_LOG_MS;
    int strict_read_align = 1;
    int use_watchdog_thread = 0;
    int use_mlock = 0;
    int reader_cpu = -1;

    int argi = 1;
    while (argi < argc && argv[argi][0] == 45) {
        if ((strcmp(argv[argi], "-l") == 0 || strcmp(argv[argi], "--frame-len") == 0) && argi + 1 < argc) {
            long fl = atol(argv[++argi]);
            if (fl < 64 || fl > READ_SZ) {
                fprintf(stderr, "ERROR: invalid frame_len=%ld\n", fl);
                return 2;
            }
            g_frame_len = (size_t)fl;
            argi++;
        } else if (strcmp(argv[argi], "--idle-timeout-s") == 0 && argi + 1 < argc) {
            idle_timeout_s = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--flush-s") == 0 && argi + 1 < argc) {
            flush_s = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--telem-s") == 0 && argi + 1 < argc) {
            telem_interval_s = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--diag-gap-ms") == 0 && argi + 1 < argc) {
            gap_log_ms = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--stream-reassemble") == 0) {
            strict_read_align = 0;
            argi++;
        } else if (strcmp(argv[argi], "--watchdog-thread") == 0) {
            use_watchdog_thread = 1;
            argi++;
        } else if (strcmp(argv[argi], "--mlock") == 0) {
            use_mlock = 1;
            argi++;
        } else if (strcmp(argv[argi], "--reader-cpu") == 0 && argi + 1 < argc) {
            reader_cpu = atoi(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--writer-cpu") == 0 && argi + 1 < argc) {
            g_writer_cpu = atoi(argv[++argi]);
            argi++;
        } else {
            fprintf(stderr, "Usage: %s [-l frame_len] [--idle-timeout-s S] [--flush-s S] [--telem-s S] [--diag-gap-ms MS] [--watchdog-thread] [--mlock] [--reader-cpu N] [--writer-cpu N] [--stream-reassemble] <dev> <duration_s> <n_ch> [fs_tod_hz]\n", argv[0]);
            return 2;
        }
    }
    if (argc - argi < 3) {
        fprintf(stderr, "Usage: %s [-l frame_len] <dev> <duration_s> <n_ch> [fs_tod_hz]\n", argv[0]);
        return 2;
    }

    const char *dev = argv[argi];
    double duration_s = atof(argv[argi + 1]);
    int n_ch = atoi(argv[argi + 2]);
    double fs_tod_hz = (argc - argi >= 4) ? atof(argv[argi + 3]) : 10000.0;
    if (duration_s <= 0.0 || n_ch <= 0 || n_ch > 16 || fs_tod_hz <= 0.0) {
        fprintf(stderr, "ERROR: invalid args duration_s=%.3f n_ch=%d fs_tod_hz=%.1f\n",
                duration_s, n_ch, fs_tod_hz);
        return 2;
    }

    if (reader_cpu >= 0) {
        if (pin_current_thread(reader_cpu) != 0) {
            fprintf(stderr, "WARN: pin reader_cpu=%d failed: %s\n", reader_cpu, strerror(errno));
        }
    }

    struct stat st;
    if (stat(dev, &st) < 0) {
        perror("stat");
        return 2;
    }
#ifdef AF_TEST_MOCK_SYNC
    if (!S_ISCHR(st.st_mode) && !S_ISFIFO(st.st_mode) && !S_ISREG(st.st_mode)) {
        fprintf(stderr, "ERROR: %s must be char dev, FIFO, or regular file in mock mode\n", dev);
        return 2;
    }
    int fd = open(dev, O_RDONLY | (S_ISCHR(st.st_mode) ? O_TRUNC : 0));
    if (!S_ISCHR(st.st_mode)) {
        const char *force_strict = getenv("AF_SYNC_STRICT_ALIGN");
        if (!force_strict || strcmp(force_strict, "1") != 0) {
            strict_read_align = 0;
        }
    }
#else
    if (!S_ISCHR(st.st_mode)) {
        fprintf(stderr, "ERROR: %s is not a character device (refusing open with O_TRUNC)\n", dev);
        return 2;
    }
    int fd = open(dev, O_RDONLY | O_TRUNC);
#endif
    if (fd < 0) {
        perror("open");
        return 1;
    }
#ifdef F_SETPIPE_SZ
    /* Best-effort enlarge stdout pipe to 1 MB to cut writer/verifier wakeups. */
    (void)fcntl(STDOUT_FILENO, F_SETPIPE_SZ, 1048576);
#endif

    ring_buf = (uint8_t *)malloc((size_t)RING_SLOTS * g_frame_len);
    uint8_t *io_buf = (uint8_t *)aligned_alloc(4096, READ_SZ + g_frame_len);
    if (!ring_buf || !io_buf) {
        perror("alloc");
        free(ring_buf);
        free(io_buf);
        close(fd);
        return 1;
    }
    memset(ring_buf, 0, (size_t)RING_SLOTS * g_frame_len);
    memset(io_buf, 0, READ_SZ + g_frame_len);

    int mlock_ok = 0;
    if (use_mlock) {
        if (mlockall(MCL_CURRENT | MCL_FUTURE) == 0) {
            mlock_ok = 1;
        } else {
            fprintf(stderr, "WARN: mlockall failed: %s\n", strerror(errno));
        }
    }

    pthread_t wth;
    int wrc = 0;
#ifdef AF_TEST_MOCK_SYNC
    const char *fail_pth = getenv("AF_TEST_FAIL_PTHREAD_CREATE");
    if (fail_pth && strcmp(fail_pth, "writer") == 0) {
        wrc = EAGAIN;
    } else
#endif
    {
        wrc = pthread_create(&wth, NULL, writer_thread, NULL);
    }
    if (wrc != 0) {
        fprintf(stderr, "ERROR: pthread_create writer_thread failed: %s (rc=%d)\n", strerror(wrc), wrc);
        fflush(stderr);
        free(io_buf);
        free(ring_buf);
        close(fd);
        return 1;
    }

    pthread_t wdth;
    int wd_started = 0;
    if (use_watchdog_thread && idle_timeout_s > 0.0) {
        g_main_tid = pthread_self();
        g_wd_timeout_ns = (uint64_t)(idle_timeout_s * 1e9);
        if (g_wd_timeout_ns < 10000000ULL) g_wd_timeout_ns = 10000000ULL;
        int wdrc = 0;
#ifdef AF_TEST_MOCK_SYNC
        if (fail_pth && strcmp(fail_pth, "watchdog") == 0) {
            wdrc = EAGAIN;
        } else
#endif
        {
            wdrc = pthread_create(&wdth, NULL, watchdog_thread, NULL);
        }
        if (wdrc != 0) {
            fprintf(stderr, "ERROR: pthread_create watchdog_thread failed: %s (rc=%d)\n", strerror(wdrc), wdrc);
            fflush(stderr);
            atomic_store_explicit(&rx_done, 1, memory_order_release);
            pthread_join(wth, NULL);
            free(io_buf);
            free(ring_buf);
            close(fd);
            return 1;
        }
        wd_started = 1;
    }

    fprintf(stderr, "READY mode=sync read_sz=%d strict_align=%d wd_thread=%d mlock=%d reader_cpu=%d writer_cpu=%d\n",
            READ_SZ, strict_read_align, wd_started, mlock_ok, reader_cpu, g_writer_cpu);
    fflush(stderr);

    uint64_t target_epochs = (uint64_t)llround(duration_s * fs_tod_hz);
    if (target_epochs < 1) target_epochs = 1;

    double t_flush_end = 0.0, t_start = 0.0, t_end = 0.0, t_hard_deadline = 0.0;
    double prev_read_t = 0.0, last_telem_t = mono_s();
    double max_read_gap_ms = 0.0, max_read_dur_ms = 0.0, max_user_gap_ms = 0.0;
    int started = 0, seen_prev = 0, done = 0;
    int timed_out = 0, read_err = 0, signaled = 0, last_errno = 0;
    const char *stop_reason = "running";
    char first_err[128] = "none";

    uint64_t prev_sidx = 0, start_sidx = 0, end_sidx = 0, cur_sidx = 0;
    int cur_sidx_cnt = 0;
    uint64_t submitted = 0, completed = 0, good_frames = 0, total_read_b = 0;
    uint64_t short_reads = 0, neg_reads = 0, bad_len = 0, seq_gaps = 0, flush_unaligned = 0;
    uint64_t min_read_b = UINT64_MAX, max_read_b = 0;
    int seen_seq = 0;
    uint32_t last_seq = 0;
    size_t carry = 0;

    gap_rec_t gap_log[MAX_GAP_LOG];
    int gap_log_n = 0;

    uint64_t lat_hist[9] = {0}; /* <0.25, 0.25-0.5, 0.5-1.0, 1.0-1.5, 1.5-1.825, 1.825-2.0, 2.0-3.0, 3.0-5.0, >=5.0 ms */
    uint64_t cpu_migrations = 0;
    int last_seen_cpu = -1;

    struct rusage ru_start, ru_end;
    getrusage(RUSAGE_THREAD, &ru_start);

    while (!done) {
        if (g_stop_requested) {
            signaled = 1;
            stop_reason = "signal";
            break;
        }
        if (atomic_load_explicit(&writer_failed, memory_order_acquire)) {
            stop_reason = "writer_failed";
            if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "writer_failed");
            break;
        }

        submitted++;
        g_alarm_fired = 0;
        int cpu_before = sched_getcpu();
        double t_before = mono_s();
        double user_gap_ms = (started && prev_read_t > 0.0) ? ((t_before - prev_read_t) * 1000.0) : 0.0;
        if (started && user_gap_ms > max_user_gap_ms) max_user_gap_ms = user_gap_ms;

        if (wd_started) {
            atomic_store_explicit(&g_wd_enter_ns, mono_ns(), memory_order_release);
            atomic_store_explicit(&g_wd_active, 1, memory_order_release);
        } else {
            arm_read_watchdog(idle_timeout_s);
        }
        ssize_t n = read(fd, io_buf + carry, READ_SZ);
        int saved_errno = errno;
        if (wd_started) {
            atomic_store_explicit(&g_wd_active, 0, memory_order_release);
        } else {
            arm_read_watchdog(0.0);
        }
        double now = mono_s();
        int cpu_after = sched_getcpu();
        double read_dur_ms = (now - t_before) * 1000.0;
        if (started) {
            if (read_dur_ms > max_read_dur_ms) max_read_dur_ms = read_dur_ms;
            if (last_seen_cpu >= 0 && (cpu_before != last_seen_cpu || cpu_after != cpu_before)) cpu_migrations++;
            last_seen_cpu = cpu_after;
            if (read_dur_ms < 0.25) lat_hist[0]++;
            else if (read_dur_ms < 0.5) lat_hist[1]++;
            else if (read_dur_ms < 1.0) lat_hist[2]++;
            else if (read_dur_ms < 1.5) lat_hist[3]++;
            else if (read_dur_ms < 1.825) lat_hist[4]++;
            else if (read_dur_ms < 2.0) lat_hist[5]++;
            else if (read_dur_ms < 3.0) lat_hist[6]++;
            else if (read_dur_ms < 5.0) lat_hist[7]++;
            else lat_hist[8]++;
        }

        if (n < 0) {
            if (saved_errno == EINTR) {
                if (g_stop_requested) {
                    signaled = 1;
                    stop_reason = "signal";
                    break;
                }
                if (g_alarm_fired) {
                    timed_out = 1;
                    stop_reason = "upstream_timeout";
                    if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "read_idle_timeout_%.2fs", idle_timeout_s);
                    fprintf(stderr, "ERROR: sync read idle timeout (%.2fs)\n", idle_timeout_s);
                    fflush(stderr);
                    break;
                }
                continue;
            }
            neg_reads++;
            read_err = 1;
            last_errno = saved_errno;
            stop_reason = "read_error";
            if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "read_errno=%d", saved_errno);
            fprintf(stderr, "ERROR: sync read failed errno=%d (%s)\n", saved_errno, strerror(saved_errno));
            fflush(stderr);
            break;
        }
        if (n == 0) {
            stop_reason = "upstream_eof";
            break;
        }

        completed++;
        total_read_b += (uint64_t)n;
        if ((uint64_t)n < min_read_b) min_read_b = (uint64_t)n;
        if ((uint64_t)n > max_read_b) max_read_b = (uint64_t)n;
        if ((size_t)n < g_frame_len || ((size_t)n % g_frame_len) != 0) {
            short_reads++;
        }

        if (t_flush_end == 0.0) t_flush_end = now + flush_s;

        double gap_ms = 0.0;
        if (started && prev_read_t > 0.0) {
            gap_ms = (now - prev_read_t) * 1000.0;
            if (gap_ms > max_read_gap_ms) max_read_gap_ms = gap_ms;
        }
        prev_read_t = now;

        size_t avail = carry + (size_t)n;
        if (strict_read_align && ((size_t)n % g_frame_len) != 0) {
            int in_flush_window = (flush_s > 0.0 && !started && now < t_flush_end);
            if (in_flush_window) {
                flush_unaligned++;
            } else {
                bad_len++;
                if (strcmp(first_err, "none") == 0) {
                    snprintf(first_err, sizeof(first_err), "unaligned_read=%zd", n);
                }
            }
            carry = 0;
        } else {
            size_t nf = avail / g_frame_len;
            size_t consumed = nf * g_frame_len;
            int logged_this_read = 0;
            for (size_t fi = 0; fi < nf; fi++) {
                const uint8_t *fp = io_buf + fi * g_frame_len;
                uint32_t seq = 0;
                uint64_t sidx = 0;
                memcpy(&seq, fp + 4, sizeof(seq));
                memcpy(&sidx, fp + 8, sizeof(sidx));
                if (!started) {
                    if (flush_s > 0.0 && now < t_flush_end) continue;
                    if (flush_s > 0.0) {
                        if (!seen_prev) {
                            prev_sidx = sidx;
                            seen_prev = 1;
                            continue;
                        }
                        if (sidx == prev_sidx) continue;
                    }
                    started = 1;
                    start_sidx = sidx;
                    end_sidx = start_sidx + target_epochs - 1;
                    cur_sidx = sidx;
                    cur_sidx_cnt = 0;
                    t_start = now;
                    t_hard_deadline = now + duration_s + 2.0;
                }
                if (seen_seq && seq != (uint32_t)(last_seq + 1U)) {
                    uint32_t miss = (uint32_t)(seq - (last_seq + 1U));
                    seq_gaps++;
                    if (strcmp(first_err, "none") == 0) {
                        snprintf(first_err, sizeof(first_err), "seq_gap_exp=%u_got=%u", last_seq + 1U, seq);
                    }
                    if (gap_log_n < MAX_GAP_LOG) {
                        struct rusage ru_now;
                        getrusage(RUSAGE_THREAD, &ru_now);
                        uint64_t occ_now = atomic_load_explicit(&ring_head, memory_order_relaxed)
                                         - atomic_load_explicit(&ring_tail, memory_order_acquire);
                        gap_log[gap_log_n++] = (gap_rec_t){
                            t_before, now, gap_ms, read_dur_ms, user_gap_ms,
                            last_seq, seq, miss, occ_now,
                            ru_now.ru_nvcsw - ru_start.ru_nvcsw,
                            ru_now.ru_nivcsw - ru_start.ru_nivcsw,
                            cpu_before, cpu_after, (size_t)n, 1
                        };
                        logged_this_read = 1;
                    }
                }
                seen_seq = 1;
                last_seq = seq;

                if (sidx != cur_sidx) {
                    cur_sidx = sidx;
                    cur_sidx_cnt = 0;
                }
                cur_sidx_cnt++;

                uint64_t head = atomic_load_explicit(&ring_head, memory_order_relaxed);
                uint64_t tail = atomic_load_explicit(&ring_tail, memory_order_acquire);
                uint64_t occ = head - tail;
                if (occ > ring_hwm) ring_hwm = occ;
                if (occ >= RING_SLOTS) {
                    ring_overruns++;
                    if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "ring_overrun");
                } else {
                    memcpy(ring_buf + (head & (RING_SLOTS - 1)) * g_frame_len, fp, g_frame_len);
                    atomic_store_explicit(&ring_head, head + 1, memory_order_release);
                }
                good_frames++;
                if ((cur_sidx >= end_sidx && cur_sidx_cnt == n_ch) || now >= t_hard_deadline) {
                    t_end = now;
                    done = 1;
                    stop_reason = (cur_sidx >= end_sidx && cur_sidx_cnt == n_ch) ? "target_reached" : "hard_deadline";
                    break;
                }
            }
            if (!logged_this_read && started && gap_ms >= gap_log_ms && gap_log_n < MAX_GAP_LOG && nf > 0) {
                struct rusage ru_now;
                getrusage(RUSAGE_THREAD, &ru_now);
                uint32_t slo = 0, shi = 0;
                memcpy(&slo, io_buf + 4, sizeof(slo));
                memcpy(&shi, io_buf + (nf - 1) * g_frame_len + 4, sizeof(shi));
                uint64_t occ_now = atomic_load_explicit(&ring_head, memory_order_relaxed)
                                 - atomic_load_explicit(&ring_tail, memory_order_acquire);
                gap_log[gap_log_n++] = (gap_rec_t){
                    t_before, now, gap_ms, read_dur_ms, user_gap_ms,
                    slo, shi, 0, occ_now,
                    ru_now.ru_nvcsw - ru_start.ru_nvcsw,
                    ru_now.ru_nivcsw - ru_start.ru_nivcsw,
                    cpu_before, cpu_after, (size_t)n, 0
                };
            }
            carry = avail - consumed;
            if (carry > 0) {
                memmove(io_buf, io_buf + consumed, carry);
            }
        }

        if (telem_interval_s > 0.0 && (now - last_telem_t) >= telem_interval_s) {
            last_telem_t = now;
            fprintf(stderr,
                    "TELEM mode=sync t_mono=%.6f submitted=%" PRIu64 " completed=%" PRIu64
                    " inflight=0 oldest_req_ms=0.000 slot=0 gen=%" PRIu64
                    " short_reads=%" PRIu64 " neg_reads=%" PRIu64 " overruns=%" PRIu64
                    " ring_hwm=%" PRIu64 " last_seq=%u seq_gaps=%" PRIu64 " first_err=%s\n",
                    now, submitted, completed, completed,
                    short_reads, neg_reads, ring_overruns,
                    ring_hwm, last_seq, seq_gaps, first_err);
            fflush(stderr);
        }
    }

    getrusage(RUSAGE_THREAD, &ru_end);
    if (t_end == 0.0) t_end = mono_s();
    if (wd_started) {
        atomic_store_explicit(&g_wd_stop, 1, memory_order_release);
        pthread_join(wdth, NULL);
    }
    atomic_store_explicit(&rx_done, 1, memory_order_release);
    pthread_join(wth, NULL);
    /* Explicitly close stdout so downstream verifier receives EOF immediately */
    close(STDOUT_FILENO);
    close(fd);
    free(io_buf);
    free(ring_buf);

    for (int i = 0; i < gap_log_n; i++) {
        fprintf(stderr,
                "GAP_EVENT idx=%d kind=%s t_enter=%.6f t=%.6f gap_ms=%.3f read_dur_ms=%.3f user_gap_ms=%.3f"
                " cpu_before=%d cpu_after=%d seq_lo=%u seq_hi=%u seq_missing=%u ring_occ=%" PRIu64
                " nvcsw=%ld nivcsw=%ld bytes=%zu\n",
                i, gap_log[i].is_seq_gap ? "seq_gap" : "slow_read",
                gap_log[i].t_enter, gap_log[i].t_mono, gap_log[i].gap_ms,
                gap_log[i].read_dur_ms, gap_log[i].user_gap_ms,
                gap_log[i].cpu_before, gap_log[i].cpu_after,
                gap_log[i].seq_lo, gap_log[i].seq_hi, gap_log[i].seq_missing,
                gap_log[i].ring_occ, gap_log[i].nvcsw, gap_log[i].nivcsw, gap_log[i].bytes);
    }
    fprintf(stderr,
            "LAT_HIST lt025=%" PRIu64 " b025_05=%" PRIu64 " b05_10=%" PRIu64 " b10_15=%" PRIu64
            " b15_1825=%" PRIu64 " b1825_20=%" PRIu64 " b20_30=%" PRIu64 " b30_50=%" PRIu64
            " ge50=%" PRIu64 " cpu_migrations=%" PRIu64 "\n",
            lat_hist[0], lat_hist[1], lat_hist[2], lat_hist[3],
            lat_hist[4], lat_hist[5], lat_hist[6], lat_hist[7],
            lat_hist[8], cpu_migrations);

    int reached_end = (started && cur_sidx >= end_sidx && cur_sidx_cnt == n_ch);
    int wfail = atomic_load_explicit(&writer_failed, memory_order_acquire);
    double avg_b = completed ? ((double)total_read_b / (double)completed) : 0.0;
    long d_nvcsw = ru_end.ru_nvcsw - ru_start.ru_nvcsw;
    long d_nivcsw = ru_end.ru_nivcsw - ru_start.ru_nivcsw;
    fprintf(stderr,
            "STATS mode=sync t_start=%.6f t_end=%.6f good=%" PRIu64 " reads=%" PRIu64
            " submitted=%" PRIu64 " completed=%" PRIu64 " bad_len=%" PRIu64
            " short_reads=%" PRIu64 " flush_unaligned=%" PRIu64 " neg_reads=%" PRIu64 " seq_gaps=%" PRIu64
            " overruns=%" PRIu64 " ring_hwm=%" PRIu64 " min_b=%" PRIu64 " max_b=%" PRIu64
            " avg_b=%.1f max_gap_ms=%.3f max_read_dur_ms=%.3f max_user_gap_ms=%.3f"
            " ru_nvcsw=%ld ru_nivcsw=%ld bytes_written=%" PRIu64
            " reached_end=%d writer_failed=%d timed_out=%d read_err=%d last_errno=%d"
            " signaled=%d sig=%d inflight_at_exit=0 stop_reason=%s first_err=%s\n",
            t_start, t_end, good_frames, completed, submitted, completed, bad_len,
            short_reads, flush_unaligned, neg_reads, seq_gaps, ring_overruns, ring_hwm,
            (min_read_b == UINT64_MAX ? 0 : min_read_b), max_read_b, avg_b,
            max_read_gap_ms, max_read_dur_ms, max_user_gap_ms, d_nvcsw, d_nivcsw,
            bytes_written, reached_end, wfail, timed_out, read_err, last_errno,
            signaled, (int)g_stop_signal, stop_reason, first_err);
    fflush(stderr);

    if (timed_out || read_err || wfail || signaled || !reached_end || good_frames == 0 || bad_len > 0 || ring_overruns > 0 || seq_gaps > 0) {
        return 1;
    }
    return 0;
}
