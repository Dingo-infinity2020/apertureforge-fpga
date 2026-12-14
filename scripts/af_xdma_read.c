#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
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
#define MAX_GAP_LOG    16
#define GAP_LOG_MS     3.0
#define SUBMIT_RETRIES 8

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
static uint64_t bytes_written = 0;

static double mono_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static int write_all(int fd, const void *buf, size_t n) {
    const uint8_t *p = (const uint8_t *)buf;
    while (n > 0) {
        ssize_t w = write(fd, p, n);
        if (w < 0) {
            if (errno == EINTR) continue;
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
            if (atomic_load_explicit(&rx_done, memory_order_acquire)) break;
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

/* Submit all `count` iocbs, handling partial submits per io_submit(2).
 * Returns total submitted count (== count on full success, < count on unrecovered error). */
static int submit_all(aio_context_t ctx, struct iocb **ptrs, int count,
                      int *slot_inflight, uint64_t *partial_cnt) {
    int total = 0;
    int retries = 0;
    while (total < count) {
        int r = sys_io_submit(ctx, count - total, ptrs + total);
        if (r > 0) {
            for (int k = 0; k < r; k++) {
                int s = (int)ptrs[total + k]->aio_data;
                if (s >= 0 && s < QDEPTH) slot_inflight[s] = 1;
            }
            total += r;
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
    int argi = 1;
    while (argi < argc && argv[argi][0] == '-') {
        if ((strcmp(argv[argi], "-l") == 0 || strcmp(argv[argi], "--frame-len") == 0) && argi + 1 < argc) {
            long fl = atol(argv[++argi]);
            if (fl < 64 || fl > READ_SZ) {
                fprintf(stderr, "ERROR: invalid frame_len=%ld (must be 64..%d)\n", fl, READ_SZ);
                return 2;
            }
            g_frame_len = (size_t)fl;
            argi++;
        } else {
            fprintf(stderr, "Usage: %s [-l frame_len] <char_dev> <duration_s> <n_ch> [fs_tod_hz]\n", argv[0]);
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

    /* Safety: verify target is a character device BEFORE open(O_RDONLY | O_TRUNC)
     * so O_TRUNC (required by xdma.ko ST-C2H eop_flush=1) can NEVER truncate a regular file. */
    struct stat st;
    if (stat(dev, &st) < 0) {
        perror("stat");
        return 2;
    }
    if (!S_ISCHR(st.st_mode)) {
        fprintf(stderr, "ERROR: %s is not a character device (refusing open with O_TRUNC)\n", dev);
        return 2;
    }

    int fd = open(dev, O_RDONLY | O_TRUNC);
    if (fd < 0) {
        perror("open");
        return 1;
    }
    struct stat fst;
    if (fstat(fd, &fst) < 0 || !S_ISCHR(fst.st_mode)) {
        fprintf(stderr, "ERROR: %s changed type on open\n", dev);
        close(fd);
        return 2;
    }

    ring_buf = (uint8_t *)malloc((size_t)RING_SLOTS * g_frame_len);
    if (!ring_buf) { perror("malloc ring_buf"); close(fd); return 1; }
    memset(ring_buf, 0, (size_t)RING_SLOTS * g_frame_len);

    uint8_t *slot_buf[QDEPTH];
    struct iocb cbs[QDEPTH];
    struct iocb *cb_ptrs[QDEPTH];
    int slot_done[QDEPTH];
    int slot_inflight[QDEPTH];
    int64_t slot_res[QDEPTH];
    for (int i = 0; i < QDEPTH; i++) {
        slot_buf[i] = (uint8_t *)aligned_alloc(4096, READ_SZ);
        if (!slot_buf[i]) { perror("aligned_alloc"); close(fd); return 1; }
        memset(slot_buf[i], 0, READ_SZ);
        slot_done[i] = 0;
        slot_inflight[i] = 0;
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

    uint64_t partial_submits = 0;
    int submit_failed = 0, timed_out = 0, getevents_err = 0;
    int active_qdepth = 0;
    int inflight = 0;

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
    int sub = submit_all(ctx, cb_ptrs, QDEPTH, slot_inflight, &partial_submits);
    active_qdepth = sub;
    inflight = sub;
    if (sub < QDEPTH) {
        fprintf(stderr, "ERROR: initial io_submit short (%d/%d, errno=%d)\n", sub, QDEPTH, errno);
        submit_failed = 1;
    } else {
        /* Signal caller that C2H AIO queue is pre-armed and ready before TX starts */
        fprintf(stderr, "READY qdepth=%d\n", active_qdepth);
        fflush(stderr);
    }

    uint64_t target_epochs = (uint64_t)llround(duration_s * fs_tod_hz);
    if (target_epochs < 1) target_epochs = 1;

    double t_flush_end = 0.0;
    double t_start = 0.0, t_end = 0.0, t_hard_deadline = 0.0, prev_read_t = 0.0;
    double max_read_gap_ms = 0.0;
    int started = 0, seen_prev = 0, done = submit_failed;
    uint64_t prev_sidx = 0, start_sidx = 0, end_sidx = 0, cur_sidx = 0;
    int cur_sidx_cnt = 0;
    uint64_t bad_len = 0, good_frames = 0, n_reads = 0, total_read_b = 0;
    uint64_t min_read_b = UINT64_MAX, max_read_b = 0;
    int next_slot = 0;
    struct io_event events[QDEPTH];
    gap_rec_t gap_log[MAX_GAP_LOG];
    int gap_log_n = 0;

    while (inflight > 0) {
        struct timespec ts = {5, 0};
        int nev = sys_io_getevents(ctx, 1, QDEPTH, events, &ts);
        if (nev < 0) {
            if (errno == EINTR) continue;
            perror("io_getevents");
            getevents_err = 1;
            break;
        }
        if (nev == 0) {
            fprintf(stderr, "ERROR: io_getevents timeout with inflight=%d\n", inflight);
            timed_out = 1;
            break;
        }
        double now = mono_s();
        if (t_flush_end == 0.0) t_flush_end = now + 0.25;

        for (int e = 0; e < nev; e++) {
            int s = (int)events[e].data;
            if (s >= 0 && s < QDEPTH && slot_inflight[s]) {
                slot_inflight[s] = 0;
                slot_done[s] = 1;
                slot_res[s] = (int64_t)events[e].res;
                inflight--;
            }
        }

        if (atomic_load_explicit(&writer_failed, memory_order_acquire)) {
            done = 1;
        }

        /* Process completed slots strictly in FIFO submission order (never block on unsubmitted slot) */
        struct iocb *resub[QDEPTH];
        int n_resub = 0;

        while (slot_done[next_slot]) {
            int s = next_slot;
            int64_t n = slot_res[s];
            slot_done[s] = 0;
            next_slot = (next_slot + 1) % QDEPTH;
            /* Skip any trailing unsubmitted slots if initial submit was short */
            int guard = 0;
            while (!slot_done[next_slot] && !slot_inflight[next_slot] && guard < QDEPTH) {
                next_slot = (next_slot + 1) % QDEPTH;
                guard++;
            }

            if (!done) {
                if (n <= 0) {
                    bad_len++;
                } else {
                    n_reads++;
                    total_read_b += (uint64_t)n;
                    if ((uint64_t)n < min_read_b) min_read_b = (uint64_t)n;
                    if ((uint64_t)n > max_read_b) max_read_b = (uint64_t)n;
                    double gap_ms = 0.0;
                    if (started && prev_read_t > 0.0) {
                        gap_ms = (now - prev_read_t) * 1000.0;
                        if (gap_ms > max_read_gap_ms) max_read_gap_ms = gap_ms;
                    }
                    prev_read_t = now;

                    if ((n % g_frame_len) != 0) {
                        if (started) bad_len++;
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
                            uint64_t sidx = 0;
                            memcpy(&sidx, fp + 8, sizeof(sidx));
                            if (!started) {
                                if (now < t_flush_end) continue;
                                if (!seen_prev) {
                                    prev_sidx = sidx;
                                    seen_prev = 1;
                                    continue;
                                }
                                if (sidx == prev_sidx) continue;
                                started = 1;
                                start_sidx = sidx;
                                end_sidx = start_sidx + target_epochs - 1;
                                cur_sidx = sidx;
                                cur_sidx_cnt = 0;
                                t_start = now;
                                t_hard_deadline = now + duration_s + 2.0;
                            }
                            if (sidx != cur_sidx) {
                                cur_sidx = sidx;
                                cur_sidx_cnt = 0;
                            }
                            cur_sidx_cnt++;
                            uint64_t head = atomic_load_explicit(&ring_head, memory_order_relaxed);
                            uint64_t tail = atomic_load_explicit(&ring_tail, memory_order_acquire);
                            if (head - tail >= RING_SLOTS) {
                                ring_overruns++;
                            } else {
                                memcpy(ring_buf + (head & (RING_SLOTS - 1)) * g_frame_len, fp, g_frame_len);
                                atomic_store_explicit(&ring_head, head + 1, memory_order_release);
                            }
                            good_frames++;
                            if ((cur_sidx >= end_sidx && cur_sidx_cnt == n_ch) || now >= t_hard_deadline) {
                                t_end = now;
                                done = 1;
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
            int r = submit_all(ctx, resub, n_resub, slot_inflight, &partial_submits);
            inflight += r;
            if (r < n_resub) {
                fprintf(stderr, "ERROR: io_submit short (%d/%d, errno=%d)\n", r, n_resub, errno);
                submit_failed = 1;
                done = 1;
            }
        }
    }

    if (t_end == 0.0) t_end = mono_s();
    atomic_store_explicit(&rx_done, 1, memory_order_release);
    pthread_join(wth, NULL);

    /* Drain all in-flight AIO requests while upstream is still streaming so
       sys_io_destroy() sees reqs_active==0 and never hits xdma kiocb_cancel hang. */
    double t_drain_deadline = mono_s() + 2.0;
    while (inflight > 0 && mono_s() < t_drain_deadline) {
        struct timespec dts = { .tv_sec = 0, .tv_nsec = 50000000 }; /* 50 ms */
        int dnes = sys_io_getevents(ctx, 1, QDEPTH, events, &dts);
        if (dnes <= 0) {
            if (dnes < 0 && errno == EINTR) continue;
            break;
        }
        inflight -= dnes;
    }

    if (inflight == 0) {
        sys_io_destroy(ctx);
    } else {
        fprintf(stderr, "WARN: skipping sys_io_destroy with inflight=%d to avoid xdma cancel hang\n", inflight);
    }
    close(fd);
    for (int i = 0; i < QDEPTH; i++) free(slot_buf[i]);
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
            "STATS t_start=%.6f t_end=%.6f good=%llu reads=%llu bad_len=%llu overruns=%llu min_b=%llu max_b=%llu avg_b=%.1f max_gap_ms=%.3f qdepth=%d partial_submits=%llu bytes_written=%llu reached_end=%d writer_failed=%d timed_out=%d submit_failed=%d\n",
            t_start, t_end, (unsigned long long)good_frames, (unsigned long long)n_reads,
            (unsigned long long)bad_len, (unsigned long long)ring_overruns,
            (unsigned long long)(min_read_b == UINT64_MAX ? 0 : min_read_b),
            (unsigned long long)max_read_b, avg_b, max_read_gap_ms,
            active_qdepth, (unsigned long long)partial_submits, (unsigned long long)bytes_written,
            reached_end, wfail, timed_out, submit_failed);

    if (timed_out || getevents_err || submit_failed || wfail || !reached_end || good_frames == 0) {
        return 1;
    }
    return 0;
}
