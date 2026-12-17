/*
 * af_xdma_read.c - Instrumented Linux AIO reader for XDMA ST-C2H.
 *
 * Preserves strict in-order scientific output (next_slot ordering), adds:
 *   - Periodic 1 Hz TELEM flushed to stderr (submitted, completed, inflight, oldest_req_ms,
 *     next_slot, gen, hol_blocked, ooo_events, short_reads, neg_reads, overruns, ring_hwm,
 *     last_seq, first_err)
 *   - Explicit close(STDOUT_FILENO) immediately after writer_thread joins so downstream
 *     receives EOF even if kernel exit_aio blocks on close/exit
 *   - Extended AF_TEST_MOCK_AIO fault-injection modes:
 *     normal | no_data | late_slot | ooo | short_submit | hang_inflight | hang_exit
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/aio_abi.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define DEFAULT_g_frame_len 8032
static size_t g_frame_len = DEFAULT_g_frame_len;
#define READ_SZ        131072 /* 32 x 4 KB page-aligned; fits ONE 16-frame 128,512 B EOP batch */
#define QDEPTH         64     /* 64 pre-queued C2H DMA descriptors (~8.0 MB host kernel queue) */
#define RING_SLOTS     16384  /* ~131 MB userspace ring buffer */
#define MAX_GAP_LOG    32
#define GAP_LOG_MS     3.0
#define SUBMIT_RETRIES 8

static double g_idle_timeout_s = 5.0;
static double g_drain_timeout_s = 1.5;
static double g_flush_s = 0.25;
static double g_telem_s = 1.0;

static volatile sig_atomic_t g_stop_requested = 0;
static volatile sig_atomic_t g_stop_signal = 0;

static void on_stop_signal(int sig) {
    g_stop_signal = sig;
    g_stop_requested = 1;
}

static double mono_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

#ifdef AF_TEST_MOCK_AIO
typedef struct {
    int used;
    struct iocb *cb;
    int done;
    int64_t res;
    double ready_at;
    uint64_t order;
} mock_req_t;

static struct {
    aio_context_t ctx;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    pthread_t th;
    int running;
    int stop;
    const char *mode;
    int stall_after;
    int completed_cnt;
    int late_done;
    uint64_t next_order;
    mock_req_t reqs[QDEPTH * 2];
} g_mock = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };

static ssize_t read_full_mock(int fd, uint8_t *buf, size_t target) {
    /* Emulate KU5P 16-frame EOP batching: read exact multiple of g_frame_len (<= target) */
    size_t eop_sz = (target / g_frame_len) * g_frame_len;
    if (eop_sz == 0) eop_sz = target;
    size_t got = 0;
    while (got < eop_sz && !g_mock.stop) {
        ssize_t r = read(fd, buf + got, eop_sz - got);
        if (r < 0) {
            if (errno == EINTR) continue;
            return (got > 0) ? (ssize_t)got : -errno;
        }
        if (r == 0) return (ssize_t)got;
        got += (size_t)r;
    }
    return (ssize_t)got;
}

static void *mock_aio_worker(void *arg) {
    (void)arg;
    while (1) {
        pthread_mutex_lock(&g_mock.mu);
        while (!g_mock.stop) {
            if (strcmp(g_mock.mode, "no_data") == 0) {
                pthread_cond_wait(&g_mock.cv, &g_mock.mu);
                continue;
            }
            int found = -1;
            uint64_t best_ord = UINT64_MAX;
            for (int i = 0; i < QDEPTH * 2; i++) {
                if (g_mock.reqs[i].used && !g_mock.reqs[i].done && g_mock.reqs[i].order < best_ord) {
                    best_ord = g_mock.reqs[i].order;
                    found = i;
                }
            }
            if (found >= 0) {
                if ((strcmp(g_mock.mode, "hang_inflight") == 0 || strcmp(g_mock.mode, "hang_exit") == 0) &&
                    g_mock.completed_cnt >= g_mock.stall_after) {
                    pthread_cond_wait(&g_mock.cv, &g_mock.mu);
                    continue;
                }
                struct iocb *cb = g_mock.reqs[found].cb;
                int fd = (int)cb->aio_fildes;
                uint8_t *buf = (uint8_t *)(uintptr_t)cb->aio_buf;
                size_t nb = (size_t)cb->aio_nbytes;
                int req_seq = g_mock.completed_cnt;
                pthread_mutex_unlock(&g_mock.mu);

                ssize_t r = read_full_mock(fd, buf, nb);

                pthread_mutex_lock(&g_mock.mu);
                double ready_at = 0.0;
                if (strcmp(g_mock.mode, "late_slot") == 0 && !g_mock.late_done && req_seq == 2) {
                    g_mock.late_done = 1;
                    ready_at = mono_s() + 0.060; /* 60 ms single-slot delay */
                } else if (strcmp(g_mock.mode, "ooo") == 0 && (req_seq % 4) == 1) {
                    /* Delay every 4th slot by 5 ms so subsequent slots complete earlier (strict OOO) */
                    ready_at = mono_s() + 0.005;
                }
                if (r > 0) {
                    g_mock.reqs[found].res = (int64_t)r;
                    g_mock.reqs[found].ready_at = ready_at;
                    g_mock.reqs[found].done = 1;
                    g_mock.completed_cnt++;
                    pthread_cond_broadcast(&g_mock.cv);
                } else {
                    g_mock.reqs[found].res = (r == 0) ? 0 : r;
                    g_mock.reqs[found].ready_at = 0.0;
                    g_mock.reqs[found].done = 1;
                    pthread_cond_broadcast(&g_mock.cv);
                    if (r == 0) {
                        pthread_cond_wait(&g_mock.cv, &g_mock.mu);
                    }
                }
                continue;
            }
            pthread_cond_wait(&g_mock.cv, &g_mock.mu);
        }
        pthread_mutex_unlock(&g_mock.mu);
        break;
    }
    return NULL;
}

static int sys_io_setup(unsigned nr, aio_context_t *ctxp) {
    (void)nr;
    g_mock.mode = getenv("AF_MOCK_MODE");
    if (!g_mock.mode) g_mock.mode = "normal";
    const char *sa = getenv("AF_MOCK_STALL_AFTER");
    g_mock.stall_after = sa ? atoi(sa) : 4;
    memset(g_mock.reqs, 0, sizeof(g_mock.reqs));
    g_mock.completed_cnt = 0;
    g_mock.late_done = 0;
    g_mock.next_order = 0;
    g_mock.stop = 0;
    g_mock.running = 1;
    *ctxp = 0x1234;
    pthread_create(&g_mock.th, NULL, mock_aio_worker, NULL);
    return 0;
}

static int sys_io_submit(aio_context_t ctx, long nr, struct iocb **iocbpp) {
    (void)ctx;
    if (strcmp(g_mock.mode, "short_submit") == 0) {
        errno = EAGAIN;
        return (nr > 2) ? 2 : -1;
    }
    pthread_mutex_lock(&g_mock.mu);
    int sub = 0;
    for (long k = 0; k < nr; k++) {
        for (int i = 0; i < QDEPTH * 2; i++) {
            if (!g_mock.reqs[i].used) {
                g_mock.reqs[i].used = 1;
                g_mock.reqs[i].cb = iocbpp[k];
                g_mock.reqs[i].done = 0;
                g_mock.reqs[i].res = 0;
                g_mock.reqs[i].ready_at = 0.0;
                g_mock.reqs[i].order = g_mock.next_order++;
                sub++;
                break;
            }
        }
    }
    pthread_cond_broadcast(&g_mock.cv);
    pthread_mutex_unlock(&g_mock.mu);
    return sub;
}

static int sys_io_getevents(aio_context_t ctx, long min_nr, long max_nr,
                            struct io_event *events, struct timespec *timeout) {
    (void)ctx;
    struct timespec abs_to;
    clock_gettime(CLOCK_REALTIME, &abs_to);
    if (timeout) {
        abs_to.tv_sec += timeout->tv_sec;
        abs_to.tv_nsec += timeout->tv_nsec;
        if (abs_to.tv_nsec >= 1000000000L) {
            abs_to.tv_sec += 1;
            abs_to.tv_nsec -= 1000000000L;
        }
    } else {
        abs_to.tv_sec += 1;
    }

    pthread_mutex_lock(&g_mock.mu);
    int nev = 0;
    while (!g_stop_requested) {
        double now = mono_s();
        int has_future = 0;
        for (int i = 0; i < QDEPTH * 2 && nev < max_nr; i++) {
            if (g_mock.reqs[i].used && g_mock.reqs[i].done) {
                if (g_mock.reqs[i].ready_at > 0.0 && now < g_mock.reqs[i].ready_at) {
                    has_future = 1;
                    continue;
                }
                events[nev].data = g_mock.reqs[i].cb->aio_data;
                events[nev].obj = (uint64_t)(uintptr_t)g_mock.reqs[i].cb;
                events[nev].res = g_mock.reqs[i].res;
                events[nev].res2 = 0;
                g_mock.reqs[i].used = 0;
                nev++;
            }
        }
        if (nev >= min_nr) break;
        if (has_future) {
            struct timespec short_to;
            clock_gettime(CLOCK_REALTIME, &short_to);
            short_to.tv_nsec += 5000000L; /* 5 ms poll for delayed slot */
            if (short_to.tv_nsec >= 1000000000L) {
                short_to.tv_sec += 1;
                short_to.tv_nsec -= 1000000000L;
            }
            pthread_cond_timedwait(&g_mock.cv, &g_mock.mu, &short_to);
            struct timespec cur;
            clock_gettime(CLOCK_REALTIME, &cur);
            if (cur.tv_sec > abs_to.tv_sec || (cur.tv_sec == abs_to.tv_sec && cur.tv_nsec >= abs_to.tv_nsec)) break;
        } else {
            int rc = pthread_cond_timedwait(&g_mock.cv, &g_mock.mu, &abs_to);
            if (rc == ETIMEDOUT) break;
        }
    }
    pthread_mutex_unlock(&g_mock.mu);
    if (g_stop_requested && nev == 0) {
        errno = EINTR;
        return -1;
    }
    return nev;
}

static int sys_io_destroy(aio_context_t ctx) {
    (void)ctx;
    pthread_mutex_lock(&g_mock.mu);
    g_mock.stop = 1;
    pthread_cond_broadcast(&g_mock.cv);
    pthread_mutex_unlock(&g_mock.mu);
    if (g_mock.running) {
        pthread_join(g_mock.th, NULL);
        g_mock.running = 0;
    }
    return 0;
}
#else
static inline int sys_io_setup(unsigned nr, aio_context_t *ctxp) {
    return (int)syscall(__NR_io_setup, nr, ctxp);
}
static inline int sys_io_destroy(aio_context_t ctx) {
    return (int)syscall(__NR_io_destroy, ctx);
}
static inline int sys_io_submit(aio_context_t ctx, long nr, struct iocb **iocbpp) {
    return (int)syscall(__NR_io_submit, ctx, nr, iocbpp);
}
static inline int sys_io_getevents(aio_context_t ctx, long min_nr, long max_nr,
                                   struct io_event *events, struct timespec *timeout) {
    return (int)syscall(__NR_io_getevents, ctx, min_nr, max_nr, events, timeout);
}
#endif

typedef struct {
    double   t_mono;
    double   gap_ms;
    uint32_t seq_lo;
    uint32_t seq_hi;
    int      inflight;
    int      nev;
} gap_rec_t;

static uint8_t *ring_buf = NULL;
static atomic_uint_fast64_t ring_head = 0;
static atomic_uint_fast64_t ring_tail = 0;
static atomic_int rx_done = 0;
static atomic_int writer_failed = 0;
static uint64_t ring_overruns = 0;
static uint64_t ring_hwm = 0;
static uint64_t bytes_written = 0;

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

static int submit_all(aio_context_t ctx, struct iocb **ptrs, int count,
                      int *slot_inflight, double *slot_submit_t, uint64_t *slot_gen,
                      uint64_t *total_submitted, uint64_t *partial_cnt) {
    int total = 0;
    int retries = 0;
    while (total < count && !g_stop_requested) {
        int r = sys_io_submit(ctx, count - total, ptrs + total);
        if (r > 0) {
            double now = mono_s();
            for (int k = 0; k < r; k++) {
                int s = (int)ptrs[total + k]->aio_data;
                if (s >= 0 && s < QDEPTH) {
                    slot_inflight[s] = 1;
                    slot_submit_t[s] = now;
                    slot_gen[s]++;
                }
            }
            total += r;
            *total_submitted += (uint64_t)r;
            if (total < count) {
                (*partial_cnt)++;
                if (++retries > SUBMIT_RETRIES) break;
            }
            continue;
        }
        if (r < 0 && errno == EINTR) continue;
        if (r < 0 && errno == EAGAIN && ++retries <= SUBMIT_RETRIES) {
            struct timespec ts = {0, 50000};
            nanosleep(&ts, NULL);
            continue;
        }
        break;
    }
    return total;
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_stop_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    int argi = 1;
    while (argi < argc && argv[argi][0] == 45) {
        if ((strcmp(argv[argi], "-l") == 0 || strcmp(argv[argi], "--frame-len") == 0) && argi + 1 < argc) {
            long fl = atol(argv[++argi]);
            if (fl < 64 || fl > READ_SZ) {
                fprintf(stderr, "ERROR: invalid frame_len=%ld (must be 64..%d)\n", fl, READ_SZ);
                return 2;
            }
            g_frame_len = (size_t)fl;
            argi++;
        } else if (strcmp(argv[argi], "--idle-timeout-s") == 0 && argi + 1 < argc) {
            g_idle_timeout_s = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--drain-timeout-s") == 0 && argi + 1 < argc) {
            g_drain_timeout_s = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--flush-s") == 0 && argi + 1 < argc) {
            g_flush_s = atof(argv[++argi]);
            argi++;
        } else if (strcmp(argv[argi], "--telem-s") == 0 && argi + 1 < argc) {
            g_telem_s = atof(argv[++argi]);
            argi++;
        } else {
            fprintf(stderr, "Usage: %s [-l frame_len] [--idle-timeout-s S] [--flush-s S] <char_dev> <duration_s> <n_ch> [fs_tod_hz]\n", argv[0]);
            return 2;
        }
    }
    if (argc - argi < 3) {
        fprintf(stderr, "Usage: %s [-l frame_len] <char_dev> <duration_s> <n_ch> [fs_tod_hz]\n", argv[0]);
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

    struct stat st;
    if (stat(dev, &st) < 0) {
        perror("stat");
        return 2;
    }
#ifdef AF_TEST_MOCK_AIO
    if (!S_ISCHR(st.st_mode) && !S_ISFIFO(st.st_mode) && !S_ISREG(st.st_mode)) {
        fprintf(stderr, "ERROR: %s must be char dev, FIFO, or file in mock mode\n", dev);
        return 2;
    }
    int fd = open(dev, O_RDONLY | (S_ISCHR(st.st_mode) ? O_TRUNC : 0));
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

    ring_buf = (uint8_t *)malloc((size_t)RING_SLOTS * g_frame_len);
    if (!ring_buf) { perror("malloc ring_buf"); close(fd); return 1; }
    memset(ring_buf, 0, (size_t)RING_SLOTS * g_frame_len);

    uint8_t *slot_buf[QDEPTH];
    struct iocb cbs[QDEPTH];
    struct iocb *cb_ptrs[QDEPTH];
    int slot_done[QDEPTH];
    int slot_inflight[QDEPTH];
    double slot_submit_t[QDEPTH];
    uint64_t slot_gen[QDEPTH];
    int64_t slot_res[QDEPTH];
    for (int i = 0; i < QDEPTH; i++) {
        slot_buf[i] = (uint8_t *)aligned_alloc(4096, READ_SZ);
        if (!slot_buf[i]) { perror("aligned_alloc"); close(fd); return 1; }
        memset(slot_buf[i], 0, READ_SZ);
        slot_done[i] = 0;
        slot_inflight[i] = 0;
        slot_submit_t[i] = 0.0;
        slot_gen[i] = 0;
        slot_res[i] = 0;
    }

    aio_context_t ctx = 0;
    if (sys_io_setup(QDEPTH * 2, &ctx) < 0) {
        perror("io_setup");
        close(fd);
        return 1;
    }

    pthread_t wth;
    pthread_create(&wth, NULL, writer_thread, NULL);

    uint64_t partial_submits = 0, total_submitted = 0, total_completed = 0;
    uint64_t short_reads = 0, neg_reads = 0, ooo_events = 0, max_hol_blocked = 0;
    int submit_failed = 0, timed_out = 0, getevents_err = 0, signaled = 0;
    int active_qdepth = 0;
    int inflight = 0;
    const char *stop_reason = "running";
    char first_err[128] = "none";

    for (int i = 0; i < QDEPTH; i++) {
        memset(&cbs[i], 0, sizeof(cbs[i]));
        cbs[i].aio_data = (uint64_t)i;
        cbs[i].aio_lio_opcode = IOCB_CMD_PREAD;
        cbs[i].aio_fildes = (uint32_t)fd;
        cbs[i].aio_buf = (uint64_t)(uintptr_t)slot_buf[i];
        cbs[i].aio_nbytes = READ_SZ;
        cbs[i].aio_offset = 0;
        cb_ptrs[i] = &cbs[i];
    }
    int sub = submit_all(ctx, cb_ptrs, QDEPTH, slot_inflight, slot_submit_t, slot_gen, &total_submitted, &partial_submits);
    active_qdepth = sub;
    inflight = sub;
    if (sub < QDEPTH) {
        fprintf(stderr, "ERROR: initial io_submit short (%d/%d, errno=%d)\n", sub, QDEPTH, errno);
        fflush(stderr);
        submit_failed = 1;
        stop_reason = "submit_failed";
        snprintf(first_err, sizeof(first_err), "initial_submit_short_%d_%d", sub, QDEPTH);
    } else {
        fprintf(stderr, "READY mode=aio qdepth=%d\n", active_qdepth);
        fflush(stderr);
    }

    uint64_t target_epochs = (uint64_t)llround(duration_s * fs_tod_hz);
    if (target_epochs < 1) target_epochs = 1;

    double t_flush_end = 0.0;
    double t_start = 0.0, t_end = 0.0, t_hard_deadline = 0.0, prev_read_t = 0.0;
    double t_last_event = mono_s(), last_telem_t = t_last_event;
    double t_stop_trigger = 0.0, t_drain_deadline = 0.0;
    double max_read_gap_ms = 0.0, max_oldest_req_ms = 0.0;
    int started = 0, seen_prev = 0, done = submit_failed;
    uint64_t prev_sidx = 0, start_sidx = 0, end_sidx = 0, cur_sidx = 0;
    int cur_sidx_cnt = 0;
    uint64_t bad_len = 0, good_frames = 0, n_reads = 0, total_read_b = 0;
    uint64_t min_read_b = UINT64_MAX, max_read_b = 0;
    uint32_t last_seq = 0;
    int next_slot = 0;
    struct io_event events[QDEPTH];
    gap_rec_t gap_log[MAX_GAP_LOG];
    int gap_log_n = 0;

    if (done) {
        t_stop_trigger = mono_s();
        t_drain_deadline = t_stop_trigger + g_drain_timeout_s;
    }

    while (inflight > 0) {
        if (g_stop_requested && !done) {
            signaled = 1;
            done = 1;
            stop_reason = "signal";
            t_stop_trigger = mono_s();
            t_drain_deadline = t_stop_trigger + g_drain_timeout_s;
        }
        if (done && mono_s() >= t_drain_deadline) {
            break;
        }

        struct timespec ts = {0, 200000000}; /* 200 ms bounded wait */
        int nev = sys_io_getevents(ctx, 1, QDEPTH, events, &ts);
        double now = mono_s();

        if (nev < 0) {
            if (errno == EINTR) {
                if (g_stop_requested && !done) {
                    signaled = 1;
                    done = 1;
                    stop_reason = "signal";
                    t_stop_trigger = now;
                    t_drain_deadline = now + g_drain_timeout_s;
                }
                continue;
            }
            perror("io_getevents");
            getevents_err = 1;
            stop_reason = "getevents_err";
            if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "getevents_errno=%d", errno);
            if (!done) {
                done = 1;
                t_stop_trigger = now;
                t_drain_deadline = now + g_drain_timeout_s;
            }
            break;
        }
        if (nev == 0) {
            if (!done && (now - t_last_event) >= g_idle_timeout_s) {
                fprintf(stderr, "ERROR: io_getevents idle timeout (%.2fs) with inflight=%d\n",
                        now - t_last_event, inflight);
                fflush(stderr);
                timed_out = 1;
                done = 1;
                stop_reason = "upstream_timeout";
                if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "idle_timeout_inflight=%d", inflight);
                t_stop_trigger = now;
                t_drain_deadline = now + g_drain_timeout_s;
            }
        } else {
            t_last_event = now;
            if (t_flush_end == 0.0) t_flush_end = now + g_flush_s;

            for (int e = 0; e < nev; e++) {
                int s = (int)events[e].data;
                if (s >= 0 && s < QDEPTH && slot_inflight[s]) {
                    if (slot_submit_t[s] > 0.0) {
                        double comp_age_ms = (now - slot_submit_t[s]) * 1000.0;
                        if (comp_age_ms > max_oldest_req_ms) max_oldest_req_ms = comp_age_ms;
                    }
                    slot_inflight[s] = 0;
                    slot_done[s] = 1;
                    slot_res[s] = (int64_t)events[e].res;
                    inflight--;
                    total_completed++;
                    if (s != next_slot && !slot_done[next_slot]) {
                        ooo_events++;
                    }
                }
            }

            if (atomic_load_explicit(&writer_failed, memory_order_acquire) && !done) {
                done = 1;
                stop_reason = "writer_failed";
                if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "writer_failed");
                t_stop_trigger = now;
                t_drain_deadline = now + g_drain_timeout_s;
            }

            struct iocb *resub[QDEPTH];
            int n_resub = 0;

            while (slot_done[next_slot]) {
                int s = next_slot;
                int64_t n = slot_res[s];
                slot_done[s] = 0;
                next_slot = (next_slot + 1) % QDEPTH;
                int guard = 0;
                while (!slot_done[next_slot] && !slot_inflight[next_slot] && guard < QDEPTH) {
                    next_slot = (next_slot + 1) % QDEPTH;
                    guard++;
                }

                if (!done) {
                    if (n <= 0) {
                        if (n == 0) {
                            done = 1;
                            stop_reason = "upstream_eof";
                            t_stop_trigger = now;
                            t_drain_deadline = now + g_drain_timeout_s;
                        } else {
                            neg_reads++;
                            bad_len++;
                            if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "neg_read=%" PRId64, n);
                        }
                    } else {
                        n_reads++;
                        total_read_b += (uint64_t)n;
                        if ((uint64_t)n < min_read_b) min_read_b = (uint64_t)n;
                        if ((uint64_t)n > max_read_b) max_read_b = (uint64_t)n;
                        if ((size_t)n < g_frame_len || ((size_t)n % g_frame_len) != 0) {
                            short_reads++;
                        }
                        double gap_ms = 0.0;
                        if (started && prev_read_t > 0.0) {
                            gap_ms = (now - prev_read_t) * 1000.0;
                            if (gap_ms > max_read_gap_ms) max_read_gap_ms = gap_ms;
                        }
                        prev_read_t = now;

                        if ((n % (int64_t)g_frame_len) != 0) {
                            if (started) {
                                bad_len++;
                                if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "bad_len=%" PRId64, n);
                            }
                        } else {
                            size_t nf = (size_t)n / g_frame_len;
                            if (started && gap_ms >= GAP_LOG_MS && gap_log_n < MAX_GAP_LOG && nf > 0) {
                                uint32_t slo = 0, shi = 0;
                                memcpy(&slo, slot_buf[s] + 4, sizeof(slo));
                                memcpy(&shi, slot_buf[s] + (nf - 1) * g_frame_len + 4, sizeof(shi));
                                gap_log[gap_log_n++] = (gap_rec_t){now, gap_ms, slo, shi, inflight, nev};
                            }
                            for (size_t fi = 0; fi < nf; fi++) {
                                const uint8_t *fp = slot_buf[s] + fi * g_frame_len;
                                uint32_t seq = 0;
                                uint64_t sidx = 0;
                                memcpy(&seq, fp + 4, sizeof(seq));
                                memcpy(&sidx, fp + 8, sizeof(sidx));
                                if (!started) {
                                    if (g_flush_s > 0.0 && now < t_flush_end) continue;
                                    if (g_flush_s > 0.0) {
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
                                    t_stop_trigger = now;
                                    t_drain_deadline = now + g_drain_timeout_s;
                                    break;
                                }
                            }
                        }
                    }
                }

                if (!done) {
                    memset(&cbs[s], 0, sizeof(cbs[s]));
                    cbs[s].aio_data = (uint64_t)s;
                    cbs[s].aio_lio_opcode = IOCB_CMD_PREAD;
                    cbs[s].aio_fildes = (uint32_t)fd;
                    cbs[s].aio_buf = (uint64_t)(uintptr_t)slot_buf[s];
                    cbs[s].aio_nbytes = READ_SZ;
                    cbs[s].aio_offset = 0;
                    resub[n_resub++] = &cbs[s];
                }
            }

            if (n_resub > 0 && !done) {
                int r = submit_all(ctx, resub, n_resub, slot_inflight, slot_submit_t, slot_gen, &total_submitted, &partial_submits);
                inflight += r;
                if (r < n_resub) {
                    fprintf(stderr, "ERROR: io_submit short (%d/%d, errno=%d)\n", r, n_resub, errno);
                    fflush(stderr);
                    submit_failed = 1;
                    done = 1;
                    stop_reason = "submit_failed";
                    if (strcmp(first_err, "none") == 0) snprintf(first_err, sizeof(first_err), "resubmit_short_%d_%d", r, n_resub);
                    t_stop_trigger = mono_s();
                    t_drain_deadline = t_stop_trigger + g_drain_timeout_s;
                }
            }
        }

        /* Track oldest inflight request age and HOL blocked slots */
        double oldest_ms = 0.0;
        uint64_t hol_blocked = 0;
        for (int i = 0; i < QDEPTH; i++) {
            if (slot_inflight[i] && slot_submit_t[i] > 0.0) {
                double age_ms = (now - slot_submit_t[i]) * 1000.0;
                if (age_ms > oldest_ms) oldest_ms = age_ms;
            }
            if (slot_done[i]) hol_blocked++;
        }
        if (oldest_ms > max_oldest_req_ms) max_oldest_req_ms = oldest_ms;
        if (hol_blocked > max_hol_blocked) max_hol_blocked = hol_blocked;

        if (g_telem_s > 0.0 && (now - last_telem_t) >= g_telem_s) {
            last_telem_t = now;
            fprintf(stderr,
                    "TELEM mode=aio t_mono=%.6f submitted=%" PRIu64 " completed=%" PRIu64
                    " inflight=%d oldest_req_ms=%.3f slot=%d gen=%" PRIu64
                    " hol_blocked=%" PRIu64 " ooo_events=%" PRIu64
                    " short_reads=%" PRIu64 " neg_reads=%" PRIu64
                    " overruns=%" PRIu64 " ring_hwm=%" PRIu64 " last_seq=%u first_err=%s\n",
                    now, total_submitted, total_completed,
                    inflight, oldest_ms, next_slot, slot_gen[next_slot],
                    hol_blocked, ooo_events, short_reads, neg_reads,
                    ring_overruns, ring_hwm, last_seq, first_err);
            fflush(stderr);
        }
    }

    if (t_end == 0.0) t_end = mono_s();
    double drain_ms = (t_stop_trigger > 0.0) ? ((mono_s() - t_stop_trigger) * 1000.0) : 0.0;
    atomic_store_explicit(&rx_done, 1, memory_order_release);
    pthread_join(wth, NULL);
    /* Explicitly close stdout so downstream verifier sees EOF immediately even if exit_aio stalls */
    close(STDOUT_FILENO);

    int io_destroyed = 0;
    if (inflight == 0) {
        sys_io_destroy(ctx);
        io_destroyed = 1;
        for (int i = 0; i < QDEPTH; i++) free(slot_buf[i]);
    } else {
        fprintf(stderr, "WARN: exit with inflight=%d; skipping sys_io_destroy & free(slot_buf) (note: kernel exit_aio still waits)\n", inflight);
        fflush(stderr);
    }
    close(fd);
    free(ring_buf);

    for (int i = 0; i < gap_log_n; i++) {
        fprintf(stderr, "GAP_EVENT idx=%d t=%.6f gap_ms=%.3f seq_lo=%u seq_hi=%u inflight=%d nev=%d\n",
                i, gap_log[i].t_mono, gap_log[i].gap_ms,
                gap_log[i].seq_lo, gap_log[i].seq_hi, gap_log[i].inflight, gap_log[i].nev);
    }

    int reached_end = (started && cur_sidx >= end_sidx && cur_sidx_cnt == n_ch);
    int wfail = atomic_load_explicit(&writer_failed, memory_order_acquire);
    double avg_b = n_reads ? ((double)total_read_b / (double)n_reads) : 0.0;
    fprintf(stderr,
            "STATS mode=aio t_start=%.6f t_end=%.6f good=%" PRIu64 " reads=%" PRIu64
            " submitted=%" PRIu64 " completed=%" PRIu64 " bad_len=%" PRIu64
            " short_reads=%" PRIu64 " neg_reads=%" PRIu64 " ooo_events=%" PRIu64
            " max_hol_blocked=%" PRIu64 " max_oldest_req_ms=%.3f"
            " overruns=%" PRIu64 " ring_hwm=%" PRIu64
            " min_b=%" PRIu64 " max_b=%" PRIu64 " avg_b=%.1f max_gap_ms=%.3f"
            " qdepth=%d partial_submits=%" PRIu64 " bytes_written=%" PRIu64
            " reached_end=%d writer_failed=%d timed_out=%d submit_failed=%d"
            " signaled=%d sig=%d inflight_at_exit=%d io_destroyed=%d drain_ms=%.2f"
            " stop_reason=%s first_err=%s\n",
            t_start, t_end, good_frames, n_reads,
            total_submitted, total_completed, bad_len,
            short_reads, neg_reads, ooo_events,
            max_hol_blocked, max_oldest_req_ms,
            ring_overruns, ring_hwm,
            (min_read_b == UINT64_MAX ? 0 : min_read_b), max_read_b, avg_b, max_read_gap_ms,
            active_qdepth, partial_submits, bytes_written,
            reached_end, wfail, timed_out, submit_failed,
            signaled, (int)g_stop_signal, inflight, io_destroyed, drain_ms,
            stop_reason, first_err);
    fflush(stderr);

#ifdef AF_TEST_MOCK_AIO
    if (strcmp(g_mock.mode, "hang_exit") == 0) {
        /* Offline fault-injection: simulate a child that refuses to exit after SIGTERM */
        signal(SIGTERM, SIG_IGN);
        while (1) {
            struct timespec sl = {0, 200000000};
            nanosleep(&sl, NULL);
        }
    }
#endif

    if (timed_out || getevents_err || submit_failed || wfail || signaled || inflight > 0 || !reached_end || good_frames == 0 || bad_len > 0 || ring_overruns > 0) {
        return 1;
    }
    return 0;
}
