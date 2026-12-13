#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/aio_abi.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define FRAME_LEN  8032
#define READ_SZ    131072 /* 32 x 4 KB page-aligned; fits exactly ONE 16-frame 128,512 B EOP batch */
#define QDEPTH     64     /* 64 pre-queued C2H DMA descriptors (~8.0 MB host-side kernel queue, ~34 ms @ 3-ch) */
#define RING_SLOTS 16384  /* ~131 MB userspace ring buffer */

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

static uint8_t *ring_buf = NULL;
static atomic_uint_fast64_t ring_head = 0;
static atomic_uint_fast64_t ring_tail = 0;
static atomic_int rx_done = 0;
static uint64_t ring_overruns = 0;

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
        p += (size_t)w;
        n -= (size_t)w;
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
        if (write_all(STDOUT_FILENO, ring_buf + idx * FRAME_LEN, (size_t)(n * FRAME_LEN)) < 0) {
            break;
        }
        atomic_store_explicit(&ring_tail, tail + n, memory_order_release);
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "Usage: %s <dev> <duration_s> <n_ch>\n", argv[0]);
        return 2;
    }
    const char *dev = argv[1];
    double duration_s = atof(argv[2]);
    int n_ch = atoi(argv[3]);

    ring_buf = (uint8_t *)malloc((size_t)RING_SLOTS * FRAME_LEN);
    if (!ring_buf) { perror("malloc ring_buf"); return 1; }
    memset(ring_buf, 0, (size_t)RING_SLOTS * FRAME_LEN);

    uint8_t *slot_buf[QDEPTH];
    struct iocb cbs[QDEPTH];
    struct iocb *cb_ptrs[QDEPTH];
    int slot_done[QDEPTH];
    int64_t slot_res[QDEPTH];
    for (int i = 0; i < QDEPTH; i++) {
        slot_buf[i] = (uint8_t *)aligned_alloc(4096, READ_SZ);
        if (!slot_buf[i]) { perror("aligned_alloc"); return 1; }
        memset(slot_buf[i], 0, READ_SZ);
        slot_done[i] = 0;
        slot_res[i] = 0;
    }

    int fd = open(dev, O_RDONLY | O_TRUNC);
    if (fd < 0) { perror("open"); return 1; }

    aio_context_t ctx = 0;
    if (sys_io_setup(QDEPTH * 2, &ctx) < 0) {
        perror("io_setup");
        close(fd);
        return 1;
    }

    pthread_t wth;
    pthread_create(&wth, NULL, writer_thread, NULL);

    /* Pre-submit all QDEPTH descriptors so xdma.ko always has a deep C2H queue */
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
    int sub = sys_io_submit(ctx, QDEPTH, cb_ptrs);
    if (sub < 0) {
        perror("io_submit init");
        sys_io_destroy(ctx);
        close(fd);
        return 1;
    }
    inflight = sub;

    double t_flush_end = 0.0;
    double t_start = 0.0, t_end = 0.0, t_deadline = 0.0, prev_read_t = 0.0;
    double max_read_gap_ms = 0.0;
    int started = 0, seen_prev = 0, done = 0;
    uint64_t prev_sidx = 0, cur_sidx = 0;
    int cur_sidx_cnt = 0;
    uint64_t bad_len = 0, good_frames = 0, n_reads = 0, total_read_b = 0;
    uint64_t min_read_b = UINT64_MAX, max_read_b = 0;
    int next_slot = 0;
    struct io_event events[QDEPTH];

    while (inflight > 0) {
        struct timespec ts = {5, 0};
        int nev = sys_io_getevents(ctx, 1, QDEPTH, events, &ts);
        if (nev < 0) {
            if (errno == EINTR) continue;
            perror("io_getevents");
            break;
        }
        if (nev == 0) {
            fprintf(stderr, "WARN: io_getevents timeout with inflight=%d\n", inflight);
            break;
        }
        double now = mono_s();
        if (t_flush_end == 0.0) t_flush_end = now + 0.25;

        for (int e = 0; e < nev; e++) {
            int s = (int)events[e].data;
            if (s >= 0 && s < QDEPTH) {
                slot_done[s] = 1;
                slot_res[s] = (int64_t)events[e].res;
                inflight--;
            }
        }

        /* Process completed slots strictly in FIFO submission order */
        struct iocb *resub[QDEPTH];
        int n_resub = 0;

        while (slot_done[next_slot]) {
            int s = next_slot;
            int64_t n = slot_res[s];
            slot_done[s] = 0;
            next_slot = (next_slot + 1) % QDEPTH;

            if (!done) {
                if (n <= 0) {
                    bad_len++;
                } else {
                    n_reads++;
                    total_read_b += (uint64_t)n;
                    if ((uint64_t)n < min_read_b) min_read_b = (uint64_t)n;
                    if ((uint64_t)n > max_read_b) max_read_b = (uint64_t)n;
                    if (started && prev_read_t > 0.0) {
                        double gap_ms = (now - prev_read_t) * 1000.0;
                        if (gap_ms > max_read_gap_ms) max_read_gap_ms = gap_ms;
                    }
                    prev_read_t = now;

                    if ((n % FRAME_LEN) != 0) {
                        if (started) bad_len++;
                    } else {
                        size_t nf = (size_t)n / FRAME_LEN;
                        for (size_t fi = 0; fi < nf; fi++) {
                            const uint8_t *fp = slot_buf[s] + fi * FRAME_LEN;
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
                                cur_sidx = sidx;
                                cur_sidx_cnt = 0;
                                t_start = now;
                                t_deadline = now + duration_s;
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
                                memcpy(ring_buf + (head & (RING_SLOTS - 1)) * FRAME_LEN, fp, FRAME_LEN);
                                atomic_store_explicit(&ring_head, head + 1, memory_order_release);
                            }
                            good_frames++;
                            if (now >= t_deadline && cur_sidx_cnt == n_ch) {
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

        if (n_resub > 0) {
            int r = sys_io_submit(ctx, n_resub, resub);
            if (r < 0) {
                perror("io_submit");
                break;
            }
            inflight += r;
        }
    }

    if (t_end == 0.0) t_end = mono_s();
    atomic_store_explicit(&rx_done, 1, memory_order_release);
    pthread_join(wth, NULL);

    sys_io_destroy(ctx);
    close(fd);
    for (int i = 0; i < QDEPTH; i++) free(slot_buf[i]);
    free(ring_buf);

    double avg_b = n_reads ? ((double)total_read_b / (double)n_reads) : 0.0;
    fprintf(stderr,
            "STATS t_start=%.6f t_end=%.6f good=%llu reads=%llu bad_len=%llu overruns=%llu min_b=%llu max_b=%llu avg_b=%.1f max_gap_ms=%.3f qdepth=%d\n",
            t_start, t_end, (unsigned long long)good_frames, (unsigned long long)n_reads,
            (unsigned long long)bad_len, (unsigned long long)ring_overruns,
            (unsigned long long)(min_read_b == UINT64_MAX ? 0 : min_read_b),
            (unsigned long long)max_read_b, avg_b, max_read_gap_ms, QDEPTH);
    return 0;
}
