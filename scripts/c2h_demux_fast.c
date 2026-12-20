#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/aio_abi.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <pthread.h>
#include <sched.h>
#include <unistd.h>

#define MAX_CHANS   256
#define RING_CAP    4096
#define RING_MASK   (RING_CAP - 1)
#define MAX_PENDING 512

/*
 * KU5P AF000031 batches up to 64 FAST_IQ packets (~35 KB) per C2H EOP (TLAST)
 * with a 16 us inter-EOP cooldown so each 64 KB AIO descriptor captures one
 * complete EOP batch cleanly under XDMA poll_mode=0 (~4-8 kHz MSI-X rate).
 */
#define READ_SZ     65536
#define QDEPTH      32

typedef struct {
    uint16_t ch_id;
    uint8_t  ev_class;
    int32_t  peak_val;
    uint64_t trig_idx;
} PendingEv;

typedef struct {
    int32_t  active_tones;
    int32_t  pre_us;
    int32_t  post_us;
    int32_t  win_len;
    int32_t  max_events;
    int32_t  max_pairs;
    int32_t  cal_mode;

    /* Output buffers */
    uint8_t  *ev_raw_out;      /* max_events * 32 */
    int32_t  *pair_ch_out;     /* max_pairs */
    uint64_t *pair_trig_out;   /* max_pairs */
    int32_t  *pair_cls_out;    /* max_pairs */
    int32_t  *pair_peak_out;   /* max_pairs */
    int32_t  *pair_nsamp_out;  /* max_pairs */
    int32_t  *pair_i_out;      /* max_pairs * win_len */
    int32_t  *pair_q_out;      /* max_pairs * win_len */

    /* Calibration ring dump (used when cal_mode != 0) */
    int32_t  *cal_len_out;     /* 256 */
    int32_t  *cal_i_out;       /* 256 * RING_CAP */
    int32_t  *cal_q_out;       /* 256 * RING_CAP */

    /* Live atomic stats (readable from Python while running) */
    volatile uint64_t ev_count;
    volatile uint64_t fast_iq_pkts;
    volatile uint64_t unknown_beats;
    volatile uint64_t pair_count;
    volatile int32_t  last_errno;
} CaptureCtx;

static inline int io_setup_sys(unsigned nr, aio_context_t *ctxp) {
    return (int)syscall(__NR_io_setup, nr, ctxp);
}
static inline int io_destroy_sys(aio_context_t ctx) {
    return (int)syscall(__NR_io_destroy, ctx);
}
static inline int io_submit_sys(aio_context_t ctx, long nr, struct iocb **iocbpp) {
    return (int)syscall(__NR_io_submit, ctx, nr, iocbpp);
}
static inline int io_getevents_sys(aio_context_t ctx, long min_nr, long max_nr,
                                   struct io_event *events, struct timespec *timeout) {
    return (int)syscall(__NR_io_getevents, ctx, min_nr, max_nr, events, timeout);
}

static inline void extract_pair(
    const PendingEv *pe,
    const uint64_t *ring_sidx,
    const int32_t  *ring_i,
    const int32_t  *ring_q,
    const uint32_t *ring_wr,
    const uint32_t *ring_len,
    CaptureCtx *ctx
) {
    uint64_t p = ctx->pair_count;
    if ((int64_t)p >= ctx->max_pairs) return;

    uint16_t ch = pe->ch_id;
    int32_t win = ctx->win_len;
    int32_t *dst_i = ctx->pair_i_out + p * (uint64_t)win;
    int32_t *dst_q = ctx->pair_q_out + p * (uint64_t)win;
    memset(dst_i, 0, (size_t)win * sizeof(int32_t));
    memset(dst_q, 0, (size_t)win * sizeof(int32_t));

    int32_t n_out = 0;
    if (ch < MAX_CHANS && ring_len[ch] > 0) {
        uint64_t t_start = (pe->trig_idx >= (uint64_t)ctx->pre_us) ? (pe->trig_idx - (uint64_t)ctx->pre_us) : 0;
        uint64_t t_end   = pe->trig_idx + (uint64_t)ctx->post_us;
        uint32_t cnt = ring_len[ch];
        uint32_t wr  = ring_wr[ch];
        uint32_t start_pos = (wr + RING_CAP - cnt) & RING_MASK;
        const uint64_t *rs = ring_sidx + (uint64_t)ch * RING_CAP;
        const int32_t  *ri = ring_i    + (uint64_t)ch * RING_CAP;
        const int32_t  *rq = ring_q    + (uint64_t)ch * RING_CAP;

        uint32_t k = cnt;
        while (k > 0) {
            uint32_t pos = (start_pos + k - 1) & RING_MASK;
            if (rs[pos] < t_start) break;
            k--;
        }
        for (; k < cnt && n_out < win; k++) {
            uint32_t pos = (start_pos + k) & RING_MASK;
            uint64_t s = rs[pos];
            if (s >= t_end) break;
            if (s >= t_start) {
                dst_i[n_out] = ri[pos];
                dst_q[n_out] = rq[pos];
                n_out++;
            }
        }
    }

    ctx->pair_ch_out[p]    = (int32_t)ch;
    ctx->pair_trig_out[p]  = pe->trig_idx;
    ctx->pair_cls_out[p]   = (int32_t)pe->ev_class;
    ctx->pair_peak_out[p]  = pe->peak_val;
    ctx->pair_nsamp_out[p] = n_out;
    __atomic_store_n(&ctx->pair_count, p + 1, __ATOMIC_RELEASE);
}

static void try_pair_pending(
    PendingEv *pending,
    int32_t *n_pending,
    const uint64_t *ring_sidx,
    const int32_t  *ring_i,
    const int32_t  *ring_q,
    const uint32_t *ring_wr,
    const uint32_t *ring_len,
    CaptureCtx *ctx
) {
    int32_t w = 0;
    for (int32_t i = 0; i < *n_pending; i++) {
        PendingEv *pe = &pending[i];
        uint16_t ch = pe->ch_id;
        if (ch < MAX_CHANS && ring_len[ch] > 0) {
            uint32_t last_pos = (ring_wr[ch] + RING_CAP - 1) & RING_MASK;
            uint64_t latest = ring_sidx[(uint64_t)ch * RING_CAP + last_pos];
            if (latest >= pe->trig_idx + (uint64_t)ctx->post_us - 1) {
                extract_pair(pe, ring_sidx, ring_i, ring_q, ring_wr, ring_len, ctx);
                continue;
            }
        }
        if (w != i) pending[w] = *pe;
        w++;
    }
    *n_pending = w;
}

typedef struct {
    int      in_pkt;
    uint32_t pkt_rem_beats;
    uint64_t pkt_base_idx;
    uint16_t pkt_ch_off;
    uint16_t pkt_n_chans;
    uint32_t pkt_sample_pos;
    uint64_t last_idx[2];
    int      has_last[2];
    int      gap_prints;
    double   t0_s;
} ParseState;

static inline void parse_buffer(
    const uint8_t *buf,
    size_t n_bytes,
    ParseState *st,
    uint64_t *ring_sidx,
    int32_t  *ring_i,
    int32_t  *ring_q,
    uint32_t *ring_wr,
    uint32_t *ring_len,
    PendingEv *pending,
    int32_t *n_pending,
    CaptureCtx *ctx
) {
    size_t n_beats = n_bytes >> 5;
    const uint8_t *p = buf;
    for (size_t b = 0; b < n_beats; b++, p += 32) {
        if (st->in_pkt) {
            const int32_t *iq = (const int32_t *)p;
            for (int s = 0; s < 4; s++) {
                uint32_t pos = st->pkt_sample_pos++;
                uint32_t c = pos % st->pkt_n_chans;
                if ((int32_t)c < ctx->active_tones) {
                    uint32_t dt = pos / st->pkt_n_chans;
                    uint16_t ch_id = (uint16_t)(st->pkt_ch_off + c);
                    if (ch_id < MAX_CHANS) {
                        uint32_t wr = ring_wr[ch_id];
                        size_t off = (size_t)ch_id * RING_CAP + wr;
                        ring_sidx[off] = st->pkt_base_idx + dt;
                        ring_i[off]    = iq[2 * s];
                        ring_q[off]    = iq[2 * s + 1];
                        ring_wr[ch_id] = (wr + 1) & RING_MASK;
                        if (ring_len[ch_id] < RING_CAP) ring_len[ch_id]++;
                    }
                }
            }
            st->pkt_rem_beats--;
            if (st->pkt_rem_beats == 0) {
                st->in_pkt = 0;
                __atomic_store_n(&ctx->fast_iq_pkts, ctx->fast_iq_pkts + 1, __ATOMIC_RELAXED);
                if (*n_pending > 0) {
                    try_pair_pending(pending, n_pending, ring_sidx, ring_i, ring_q, ring_wr, ring_len, ctx);
                }
            }
            continue;
        }

        uint64_t w0, w1, w2, w3;
        memcpy(&w0, p + 0,  8);
        memcpy(&w1, p + 8,  8);
        memcpy(&w2, p + 16, 8);
        memcpy(&w3, p + 24, 8);

        uint16_t magic = (uint16_t)(w0 & 0xFFFFu);
        uint16_t flags = (uint16_t)((w0 >> 16) & 0xFFFFu);
        if ((flags & 0x000Fu) == 0x0004u) {
            uint16_t ch_off     = (uint16_t)((w2 >> 16) & 0xFFFFu);
            uint16_t n_chans    = (uint16_t)((w2 >> 32) & 0xFFFFu);
            uint16_t n_tsteps   = (uint16_t)((w2 >> 48) & 0xFFFFu);
            uint16_t sample_fmt = (uint16_t)(w3 & 0xFFFFu);
            uint32_t n_samp     = (uint32_t)n_chans * (uint32_t)n_tsteps;
            if (sample_fmt == 2u && n_samp > 0u && (n_samp & 3u) == 0u) {
                st->in_pkt         = 1;
                st->pkt_rem_beats  = n_samp >> 2;
                st->pkt_base_idx   = w1;
                st->pkt_ch_off     = ch_off;
                st->pkt_n_chans    = n_chans;
                st->pkt_sample_pos = 0;
                int ln = (ch_off >= 128u) ? 1 : 0;
                if (!ctx->cal_mode) {
                    if (st->has_last[ln] && w1 > st->last_idx[ln] + n_tsteps) {
                        uint64_t lost = (w1 - st->last_idx[ln] - n_tsteps) / n_tsteps;
                        if (st->gap_prints < 15) {
                            struct timespec ts_now;
                            clock_gettime(CLOCK_MONOTONIC, &ts_now);
                            double dt = (ts_now.tv_sec + ts_now.tv_nsec * 1e-9) - st->t0_s;
                            fprintf(stderr, "[C2H_GAP] t=%.4fs ln=%d lost_pkts=%llu prev=%llu cur=%llu pkts=%llu\n",
                                    dt, ln, (unsigned long long)lost,
                                    (unsigned long long)st->last_idx[ln], (unsigned long long)w1,
                                    (unsigned long long)ctx->fast_iq_pkts);
                            st->gap_prints++;
                        }
                    }
                    st->last_idx[ln] = w1;
                    st->has_last[ln] = 1;
                }
                continue;
            }
        }
        if (magic == 0xAF20u) {
            uint64_t ec = ctx->ev_count;
            if (ctx->ev_raw_out && (int64_t)ec < ctx->max_events) {
                memcpy(ctx->ev_raw_out + ec * 32u, p, 32u);
            }
            __atomic_store_n(&ctx->ev_count, ec + 1, __ATOMIC_RELEASE);

            if (!ctx->cal_mode &&
                (int64_t)(ctx->pair_count + (uint64_t)(*n_pending)) < ctx->max_pairs &&
                (*n_pending) < MAX_PENDING) {
                PendingEv *pe = &pending[(*n_pending)++];
                pe->ch_id    = (uint16_t)((w0 >> 32) & 0xFFFFu);
                pe->ev_class = (uint8_t)((w0 >> 16) & 0xFFu);
                pe->trig_idx = w1;
                pe->peak_val = (int32_t)(w2 & 0xFFFFFFFFu);
                try_pair_pending(pending, n_pending, ring_sidx, ring_i, ring_q, ring_wr, ring_len, ctx);
            }
            continue;
        }
        __atomic_store_n(&ctx->unknown_beats, ctx->unknown_beats + 1, __ATOMIC_RELAXED);
    }
}

#define DMA_SLOTS 512
#define DMA_MASK  (DMA_SLOTS - 1)

typedef struct {
    int               fd;
    volatile int32_t *stop_flag;
    CaptureCtx       *ctx;
    uint8_t          *dma_ring;
    size_t            dma_len[DMA_SLOTS];
    volatile uint64_t wr_idx;
    volatile uint64_t rd_idx;
    volatile int32_t  reader_done;
    int64_t           max_read_us;
    uint64_t          slow_reads;
    uint64_t          total_reads;
} DmaReaderArg;

static void pin_to_cpu(int cpu_id) {
    cpu_set_t cpuset;
    CPU_ZERO(&cpuset);
    CPU_SET(cpu_id, &cpuset);
    (void)sched_setaffinity(0, sizeof(cpuset), &cpuset);
}

static void *dma_reader_thread(void *argp) {
    DmaReaderArg *a = (DmaReaderArg *)argp;
    pin_to_cpu(20); /* NUMA node 1 (PCIe b1:00.0 local socket) */
    while (!__atomic_load_n(a->stop_flag, __ATOMIC_ACQUIRE)) {
        uint64_t wr = __atomic_load_n(&a->wr_idx, __ATOMIC_RELAXED);
        uint64_t rd = __atomic_load_n(&a->rd_idx, __ATOMIC_ACQUIRE);
        if ((wr - rd) >= DMA_SLOTS) {
            sched_yield();
            continue;
        }
        uint8_t *slot = a->dma_ring + (size_t)(wr & DMA_MASK) * (size_t)READ_SZ;
        struct timespec t_a, t_b;
        clock_gettime(CLOCK_MONOTONIC, &t_a);
        ssize_t res = read(a->fd, slot, (size_t)READ_SZ);
        clock_gettime(CLOCK_MONOTONIC, &t_b);
        int64_t dur_us = (t_b.tv_sec - t_a.tv_sec) * 1000000LL + (t_b.tv_nsec - t_a.tv_nsec) / 1000LL;
        if (res > 0) {
            if (dur_us > a->max_read_us) a->max_read_us = dur_us;
            if (dur_us >= 1500) a->slow_reads++;
            a->total_reads++;
            if (!__atomic_load_n(a->stop_flag, __ATOMIC_ACQUIRE)) {
                a->dma_len[wr & DMA_MASK] = (size_t)res;
                __atomic_store_n(&a->wr_idx, wr + 1, __ATOMIC_RELEASE);
            }
        } else if (res < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == ETIMEDOUT) {
                continue;
            }
            a->ctx->last_errno = errno;
            break;
        }
    }
    __atomic_store_n(&a->reader_done, 1, __ATOMIC_RELEASE);
    return NULL;
}

int c2h_capture_run(const char *dev_path, volatile int32_t *stop_flag, CaptureCtx *ctx) {
    pin_to_cpu(21); /* Parser on adjacent NUMA node 1 core */
    (void)mlockall(MCL_CURRENT | MCL_FUTURE);
    int fd = open(dev_path, O_RDONLY | O_TRUNC);
    if (fd < 0) {
        ctx->last_errno = errno;
        return -1;
    }

    uint64_t *ring_sidx = (uint64_t *)calloc((size_t)MAX_CHANS * RING_CAP, sizeof(uint64_t));
    int32_t  *ring_i    = (int32_t *)calloc((size_t)MAX_CHANS * RING_CAP, sizeof(int32_t));
    int32_t  *ring_q    = (int32_t *)calloc((size_t)MAX_CHANS * RING_CAP, sizeof(int32_t));
    uint8_t  *dma_ring  = NULL;
    size_t dma_bytes    = (size_t)DMA_SLOTS * (size_t)READ_SZ;
    if (posix_memalign((void **)&dma_ring, 4096, dma_bytes) != 0) {
        dma_ring = NULL;
    }
    if (!ring_sidx || !ring_i || !ring_q || !dma_ring) {
        free(ring_sidx); free(ring_i); free(ring_q); free(dma_ring);
        close(fd);
        ctx->last_errno = ENOMEM;
        return -2;
    }
    memset(dma_ring, 0, dma_bytes); /* prefault all DMA pages before streaming */

    uint32_t ring_wr[MAX_CHANS];
    uint32_t ring_len[MAX_CHANS];
    memset(ring_wr, 0, sizeof(ring_wr));
    memset(ring_len, 0, sizeof(ring_len));

    PendingEv pending[MAX_PENDING];
    int32_t n_pending = 0;
    ParseState pst;
    memset(&pst, 0, sizeof(pst));
    {
        struct timespec ts0;
        clock_gettime(CLOCK_MONOTONIC, &ts0);
        pst.t0_s = ts0.tv_sec + ts0.tv_nsec * 1e-9;
    }

    DmaReaderArg rarg;
    memset(&rarg, 0, sizeof(rarg));
    rarg.fd        = fd;
    rarg.stop_flag = stop_flag;
    rarg.ctx       = ctx;
    rarg.dma_ring  = dma_ring;

    pthread_t rtid;
    if (pthread_create(&rtid, NULL, dma_reader_thread, &rarg) != 0) {
        free(ring_sidx); free(ring_i); free(ring_q); free(dma_ring);
        close(fd);
        ctx->last_errno = EAGAIN;
        return -2;
    }

    for (;;) {
        uint64_t rd = __atomic_load_n(&rarg.rd_idx, __ATOMIC_RELAXED);
        uint64_t wr = __atomic_load_n(&rarg.wr_idx, __ATOMIC_ACQUIRE);
        if (rd < wr) {
            const uint8_t *slot = dma_ring + (size_t)(rd & DMA_MASK) * (size_t)READ_SZ;
            size_t n_bytes = rarg.dma_len[rd & DMA_MASK];
            parse_buffer(slot, n_bytes, &pst,
                         ring_sidx, ring_i, ring_q, ring_wr, ring_len,
                         pending, &n_pending, ctx);
            __atomic_store_n(&rarg.rd_idx, rd + 1, __ATOMIC_RELEASE);
        } else if (__atomic_load_n(&rarg.reader_done, __ATOMIC_ACQUIRE)) {
            break;
        } else {
            struct timespec ts = {0, 10000}; /* 10 us sleep when idle */
            nanosleep(&ts, NULL);
        }
    }
    pthread_join(rtid, NULL);
    if (!ctx->cal_mode) {
        fprintf(stderr, "[C2H_STATS] total_reads=%llu slow_ge_1500us=%llu max_read_us=%lld\n",
                (unsigned long long)rarg.total_reads,
                (unsigned long long)rarg.slow_reads,
                (long long)rarg.max_read_us);
    }

    if (!ctx->cal_mode) {
        for (int32_t i = 0; i < n_pending; i++) {
            extract_pair(&pending[i], ring_sidx, ring_i, ring_q, ring_wr, ring_len, ctx);
        }
    }

    if (ctx->cal_mode && ctx->cal_len_out && ctx->cal_i_out && ctx->cal_q_out) {
        for (int ch = 0; ch < MAX_CHANS; ch++) {
            uint32_t cnt = ring_len[ch];
            ctx->cal_len_out[ch] = (int32_t)cnt;
            if (cnt > 0) {
                uint32_t start_pos = (ring_wr[ch] + RING_CAP - cnt) & RING_MASK;
                const int32_t *ri = ring_i + (size_t)ch * RING_CAP;
                const int32_t *rq = ring_q + (size_t)ch * RING_CAP;
                int32_t *di = ctx->cal_i_out + (size_t)ch * RING_CAP;
                int32_t *dq = ctx->cal_q_out + (size_t)ch * RING_CAP;
                for (uint32_t k = 0; k < cnt; k++) {
                    uint32_t pos = (start_pos + k) & RING_MASK;
                    di[k] = ri[pos];
                    dq[k] = rq[pos];
                }
            }
        }
    }

    free(ring_sidx);
    free(ring_i);
    free(ring_q);
    free(dma_ring);
    close(fd);
    return (ctx->last_errno == 0) ? 0 : -3;
}

#ifdef C2H_STANDALONE_MAIN
#include <sys/stat.h>

typedef struct {
    volatile int32_t  stop_flag;
    volatile int32_t  ready;
    volatile int32_t  done;
    volatile int32_t  rc;
    uint64_t          off_ev_raw;
    uint64_t          off_pair_ch;
    uint64_t          off_pair_trig;
    uint64_t          off_pair_cls;
    uint64_t          off_pair_peak;
    uint64_t          off_pair_nsamp;
    uint64_t          off_pair_i;
    uint64_t          off_pair_q;
    uint64_t          off_cal_len;
    uint64_t          off_cal_i;
    uint64_t          off_cal_q;
    CaptureCtx        ctx;
} ShmHeader;

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s <shm_file> <xdma_c2h_dev>\n", argv[0]);
        return 2;
    }
    const char *shm_path = argv[1];
    const char *dev_path = argv[2];
    int sfd = open(shm_path, O_RDWR);
    if (sfd < 0) {
        perror("open shm");
        return 3;
    }
    struct stat st;
    if (fstat(sfd, &st) < 0 || st.st_size < (off_t)sizeof(ShmHeader)) {
        perror("fstat shm");
        close(sfd);
        return 4;
    }
    uint8_t *base = (uint8_t *)mmap(NULL, (size_t)st.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, sfd, 0);
    close(sfd);
    if (base == MAP_FAILED) {
        perror("mmap shm");
        return 5;
    }
    ShmHeader *hdr = (ShmHeader *)base;
    CaptureCtx *ctx = &hdr->ctx;
    ctx->ev_raw_out    = hdr->off_ev_raw    ? (base + hdr->off_ev_raw) : NULL;
    ctx->pair_ch_out   = hdr->off_pair_ch   ? (int32_t *)(base + hdr->off_pair_ch) : NULL;
    ctx->pair_trig_out = hdr->off_pair_trig ? (uint64_t *)(base + hdr->off_pair_trig) : NULL;
    ctx->pair_cls_out  = hdr->off_pair_cls  ? (int32_t *)(base + hdr->off_pair_cls) : NULL;
    ctx->pair_peak_out = hdr->off_pair_peak ? (int32_t *)(base + hdr->off_pair_peak) : NULL;
    ctx->pair_nsamp_out= hdr->off_pair_nsamp? (int32_t *)(base + hdr->off_pair_nsamp) : NULL;
    ctx->pair_i_out    = hdr->off_pair_i    ? (int32_t *)(base + hdr->off_pair_i) : NULL;
    ctx->pair_q_out    = hdr->off_pair_q    ? (int32_t *)(base + hdr->off_pair_q) : NULL;
    ctx->cal_len_out   = hdr->off_cal_len   ? (int32_t *)(base + hdr->off_cal_len) : NULL;
    ctx->cal_i_out     = hdr->off_cal_i     ? (int32_t *)(base + hdr->off_cal_i) : NULL;
    ctx->cal_q_out     = hdr->off_cal_q     ? (int32_t *)(base + hdr->off_cal_q) : NULL;

    __atomic_store_n(&hdr->ready, 1, __ATOMIC_RELEASE);
    int rc = c2h_capture_run(dev_path, &hdr->stop_flag, ctx);
    hdr->rc = rc;
    __atomic_store_n(&hdr->done, 1, __ATOMIC_RELEASE);
    munmap(base, (size_t)st.st_size);
    return (rc == 0) ? 0 : 1;
}
#endif
