/*
 * af_a0_verify.c - High-throughput C strict ICD v1.2 ARRAY_TOD A0 verifier.
 *
 * Reads raw 8,032-byte (or -l frame_len) ICD v1.2 frames from stdin (or --file),
 * enforces strict three-pillar A0 rules matching scripts/icd_v12_codec.py:
 *   1. Transport: header validity, frame alignment, trailing residue, per-stream seq_num (+1 mod 2^32)
 *   2. Sync & Mapping: exact expected RF channel mask, complete timestamps (all expected RF chs per sample_idx),
 *      monotonic sample_idx (+1 step), chan_offset == rf_ch_id * n_chans, expected cfg_epoch
 *   3. Content: nonzero_nonfrozen (payload not all-zero, not frozen across consecutive frames per RF ch)
 *
 * Emits JSON summary compatible with host_r5_pcie_tod_rx.py.
 * Exit code: 0 on PASS, 1 on FAIL, 2 on usage error.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <sys/stat.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define HDR_SIZE 32
#define DEFAULT_FRAME_BYTES 8032
#define DEFAULT_N_CHANS 1000
#define PKT_TYPE_ARRAY_TOD 3
#define FMT_INT32_IQ 2
#define READ_BUF_SZ (2 * 1024 * 1024)

typedef struct __attribute__((packed)) {
    uint16_t stream_id;
    uint16_t flags;
    uint32_t seq_num;
    uint64_t sample_idx;
    uint16_t cfg_epoch;
    uint16_t chan_offset;
    uint16_t n_chans;
    uint16_t n_time_steps;
    uint16_t sample_fmt;
    uint16_t rf_ch_id;
    uint32_t pps_sec;
} icd_v12_hdr_t;

_Static_assert(sizeof(icd_v12_hdr_t) == HDR_SIZE, "icd_v12_hdr_t must be 32 bytes");

static volatile sig_atomic_t g_stop = 0;
static void on_sig(int sig) { (void)sig; g_stop = 1; }

static double mono_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static inline uint64_t hash_and_check_nonzero(const uint8_t *payload, size_t len, int *is_zero) {
    const uint64_t *p64 = (const uint64_t *)payload;
    size_t n64 = len / 8;
    uint64_t acc_or = 0;
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < n64; i++) {
        uint64_t v = p64[i];
        acc_or |= v;
        h ^= v;
        h *= 1099511628211ULL;
    }
    for (size_t i = n64 * 8; i < len; i++) {
        acc_or |= payload[i];
        h ^= payload[i];
        h *= 1099511628211ULL;
    }
    *is_zero = (acc_or == 0);
    return h;
}

static void record_first_anomaly(char *buf, size_t sz, uint64_t frame_idx, const char *msg) {
    if (buf[0] == 0) {
        snprintf(buf, sz, "frame=%" PRIu64 ": %s", frame_idx, msg);
    }
}

typedef struct {
    int enabled;
    uint16_t slot_idx;
    double min_mag;
    uint64_t checked;
    uint64_t failures;
} rf_sig_spec_t;

static int parse_rf_signatures(const char *spec, rf_sig_spec_t sigs[16], uint16_t max_chans, int *n_enabled) {
    *n_enabled = 0;
    if (!spec || !spec[0]) return 0;
    const char *p = spec;
    while (*p) {
        char *end1 = NULL, *end2 = NULL, *end3 = NULL;
        long ch = strtol(p, &end1, 10);
        if (!end1 || *end1 != ':' || ch < 0 || ch >= 16) return -1;
        long slot = strtol(end1 + 1, &end2, 10);
        if (!end2 || *end2 != ':' || slot < 0 || slot >= (long)max_chans) return -1;
        double min_mag = strtod(end2 + 1, &end3);
        if (!end3 || min_mag <= 0.0) return -1;
        if (*end3 != ',' && *end3 != '\0') return -1;
        if (sigs[ch].enabled) return -1;
        for (int i = 0; i < 16; i++) {
            if (sigs[i].enabled && sigs[i].slot_idx == (uint16_t)slot) return -1;
        }
        (*n_enabled)++;
        sigs[ch].enabled = 1;
        sigs[ch].slot_idx = (uint16_t)slot;
        sigs[ch].min_mag = min_mag;
        p = (*end3 == ',') ? (end3 + 1) : end3;
    }
    return 0;
}


/* -------------------------------------------------------------------------
 * Self-contained FIPS 180-4 SHA-256 + Async Raw Slice / Anomaly Recorder
 * Activated only when --slice-dir is specified (zero overhead otherwise).
 * ------------------------------------------------------------------------- */
typedef struct {
    uint32_t h[8];
    uint64_t total_len;
    uint8_t  buf[64];
    size_t   buf_len;
} sha256_ctx_t;

static const uint32_t SHA256_K[64] = {
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
};

static inline uint32_t rotr32(uint32_t x, unsigned n) { return (x >> n) | (x << (32u - n)); }

static void sha256_init(sha256_ctx_t *c) {
    c->h[0]=0x6a09e667u; c->h[1]=0xbb67ae85u; c->h[2]=0x3c6ef372u; c->h[3]=0xa54ff53au;
    c->h[4]=0x510e527fu; c->h[5]=0x9b05688cu; c->h[6]=0x1f83d9abu; c->h[7]=0x5be0cd19u;
    c->total_len = 0;
    c->buf_len = 0;
}

static void sha256_compress(sha256_ctx_t *c, const uint8_t block[64]) {
    uint32_t w[64];
    for (int i = 0; i < 16; i++) {
        w[i] = ((uint32_t)block[i*4] << 24) | ((uint32_t)block[i*4+1] << 16) |
               ((uint32_t)block[i*4+2] << 8) | (uint32_t)block[i*4+3];
    }
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = rotr32(w[i-15], 7) ^ rotr32(w[i-15], 18) ^ (w[i-15] >> 3);
        uint32_t s1 = rotr32(w[i-2], 17) ^ rotr32(w[i-2], 19) ^ (w[i-2] >> 10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    uint32_t a=c->h[0], b=c->h[1], cc=c->h[2], d=c->h[3];
    uint32_t e=c->h[4], f=c->h[5], g=c->h[6], hh=c->h[7];
    for (int i = 0; i < 64; i++) {
        uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = hh + S1 + ch + SHA256_K[i] + w[i];
        uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
        uint32_t maj = (a & b) ^ (a & cc) ^ (b & cc);
        uint32_t t2 = S0 + maj;
        hh = g; g = f; f = e; e = d + t1;
        d = cc; cc = b; b = a; a = t1 + t2;
    }
    c->h[0]+=a; c->h[1]+=b; c->h[2]+=cc; c->h[3]+=d;
    c->h[4]+=e; c->h[5]+=f; c->h[6]+=g; c->h[7]+=hh;
}

static void sha256_update(sha256_ctx_t *c, const uint8_t *data, size_t len) {
    c->total_len += (uint64_t)len;
    if (c->buf_len > 0) {
        size_t take = 64 - c->buf_len;
        if (take > len) take = len;
        memcpy(c->buf + c->buf_len, data, take);
        c->buf_len += take;
        data += take;
        len -= take;
        if (c->buf_len == 64) {
            sha256_compress(c, c->buf);
            c->buf_len = 0;
        }
    }
    while (len >= 64) {
        sha256_compress(c, data);
        data += 64;
        len -= 64;
    }
    if (len > 0) {
        memcpy(c->buf, data, len);
        c->buf_len = len;
    }
}

static void sha256_final_hex(sha256_ctx_t *c, char out_hex[65]) {
    uint64_t bits = c->total_len * 8ULL;
    uint8_t pad = 0x80;
    sha256_update(c, &pad, 1);
    uint8_t zero = 0;
    while (c->buf_len != 56) sha256_update(c, &zero, 1);
    uint8_t len_be[8];
    for (int i = 0; i < 8; i++) len_be[i] = (uint8_t)(bits >> (56 - i * 8));
    sha256_update(c, len_be, 8);
    static const char HEX[] = "0123456789abcdef";
    for (int i = 0; i < 8; i++) {
        for (int j = 7; j >= 0; j--) {
            out_hex[i*8 + (7-j)] = HEX[(c->h[i] >> (j * 4)) & 0xFu];
        }
    }
    out_hex[64] = '\0';
}

#define MAX_SLICE_RANGES 8
#define SLICE_ANOMALY_IDX MAX_SLICE_RANGES
#define SLICE_RING_SLOTS 16384 /* ~65.8 MB (~102 ms @ 80k pps) async decouple buffer */

typedef struct {
    char     name[48];
    char     path[512];
    uint64_t start_sidx;
    uint64_t end_sidx;
    uint64_t frames;
    uint64_t bytes;
    FILE    *fp;
    uint8_t *stdio_buf;
    sha256_ctx_t sha;
    char     sha_hex[65];
    int      io_error;
} slice_target_t;

typedef struct {
    int            enabled;
    int            no_hash;
    size_t         frame_bytes;
    int            n_ranges;
    slice_target_t targets[MAX_SLICE_RANGES + 1]; /* index SLICE_ANOMALY_IDX is anomaly_window */
    uint8_t       *ring_data;
    uint8_t       *ring_tid;
    _Atomic uint64_t head;
    _Atomic uint64_t tail;
    _Atomic int      done;
    uint64_t       ring_drops;
    pthread_t      th;
    int            th_started;
} slice_recorder_t;

static int parse_slice_ranges(const char *spec, const char *slice_dir, slice_recorder_t *rec) {
    if (!spec || !spec[0]) return 0;
    const char *p = spec;
    while (*p) {
        if (rec->n_ranges >= MAX_SLICE_RANGES) return -1;
        char name[48];
        uint64_t s0 = 0, s1 = 0;
        const char *c1 = strchr(p, ':');
        if (!c1 || c1 == p || (size_t)(c1 - p) >= sizeof(name)) return -1;
        memcpy(name, p, (size_t)(c1 - p));
        name[c1 - p] = '\0';
        for (size_t k = 0; name[k]; k++) {
            char ch = name[k];
            if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
                  (ch >= '0' && ch <= '9') || ch == '_' || ch == '-')) return -1;
        }
        char *ep1 = NULL, *ep2 = NULL;
        s0 = strtoull(c1 + 1, &ep1, 10);
        if (!ep1 || *ep1 != ':') return -1;
        s1 = strtoull(ep1 + 1, &ep2, 10);
        if (!ep2 || (*ep2 != ',' && *ep2 != '\0') || s1 < s0) return -1;
        slice_target_t *t = &rec->targets[rec->n_ranges++];
        memset(t, 0, sizeof(*t));
        snprintf(t->name, sizeof(t->name), "%s", name);
        snprintf(t->path, sizeof(t->path), "%s/%s.bin", slice_dir, name);
        t->start_sidx = s0;
        t->end_sidx = s1;
        sha256_init(&t->sha);
        p = (*ep2 == ',') ? (ep2 + 1) : ep2;
    }
    return 0;
}

static void slice_write_one(slice_recorder_t *rec, uint8_t tid, const uint8_t *fp) {
    if (tid > SLICE_ANOMALY_IDX) return;
    slice_target_t *t = &rec->targets[tid];
    if (t->io_error) return;
    if (!t->fp) {
        t->fp = fopen(t->path, "wb");
        if (!t->fp) {
            t->io_error = errno ? errno : EIO;
            return;
        }
        t->stdio_buf = (uint8_t *)malloc(4 * 1024 * 1024);
        if (t->stdio_buf) setvbuf(t->fp, (char *)t->stdio_buf, _IOFBF, 4 * 1024 * 1024);
    }
    if (fwrite(fp, 1, rec->frame_bytes, t->fp) != rec->frame_bytes) {
        t->io_error = errno ? errno : EIO;
        return;
    }
    if (!rec->no_hash) sha256_update(&t->sha, fp, rec->frame_bytes);
    t->frames++;
    t->bytes += rec->frame_bytes;
}

static void *slice_writer_thread(void *arg) {
    slice_recorder_t *rec = (slice_recorder_t *)arg;
    for (;;) {
        uint64_t tail = atomic_load_explicit(&rec->tail, memory_order_relaxed);
        uint64_t head = atomic_load_explicit(&rec->head, memory_order_acquire);
        if (tail < head) {
            uint64_t avail = head - tail;
            for (uint64_t i = 0; i < avail; i++) {
                uint64_t idx = (tail + i) & (SLICE_RING_SLOTS - 1);
                slice_write_one(rec, rec->ring_tid[idx], rec->ring_data + idx * rec->frame_bytes);
            }
            atomic_store_explicit(&rec->tail, tail + avail, memory_order_release);
        } else {
            if (atomic_load_explicit(&rec->done, memory_order_acquire)) break;
            struct timespec ts = {0, 200000}; /* 200 us */
            nanosleep(&ts, NULL);
        }
    }
    /* Close & finalize SHA-256 for every opened slice */
    for (int i = 0; i <= SLICE_ANOMALY_IDX; i++) {
        slice_target_t *t = &rec->targets[i];
        if (t->fp) {
            if (fflush(t->fp) != 0 && !t->io_error) t->io_error = errno ? errno : EIO;
            if (fclose(t->fp) != 0 && !t->io_error) t->io_error = errno ? errno : EIO;
            t->fp = NULL;
        }
        free(t->stdio_buf);
        t->stdio_buf = NULL;
        if (t->frames > 0 && !t->io_error && !rec->no_hash) {
            sha256_final_hex(&t->sha, t->sha_hex);
        }
    }
    return NULL;
}

static inline void slice_enqueue(slice_recorder_t *rec, uint8_t tid, const uint8_t *fp) {
    uint64_t head = atomic_load_explicit(&rec->head, memory_order_relaxed);
    uint64_t tail = atomic_load_explicit(&rec->tail, memory_order_acquire);
    if ((head - tail) >= SLICE_RING_SLOTS) {
        rec->ring_drops++;
        return;
    }
    uint64_t idx = head & (SLICE_RING_SLOTS - 1);
    rec->ring_tid[idx] = tid;
    memcpy(rec->ring_data + idx * rec->frame_bytes, fp, rec->frame_bytes);
    atomic_store_explicit(&rec->head, head + 1, memory_order_release);
}

int main(int argc, char **argv) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_sig;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    int n_ch = 1;
    int expected_cfg_epoch = -1;
    uint64_t target_frames = 0;
    double min_duration_s = 0.0;
    double max_duration_s = 0.0;
    double min_rate_pps = 0.0;
    double max_rate_pps = 0.0;
    int has_exp_start_sidx = 0;
    uint64_t exp_start_sidx = 0;
    int has_exp_end_sidx = 0;
    uint64_t exp_end_sidx = 0;
    const char *rf_sig_arg = NULL;
    const char *slice_dir = NULL;
    const char *slice_ranges_arg = NULL;
    int anomaly_frames = -1;
    int slice_no_hash = 0;
    size_t frame_bytes = DEFAULT_FRAME_BYTES;
    const char *content_mode = "nonzero_nonfrozen";
    const char *in_file = NULL;
    const char *out_json = NULL;
    int dual_board = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--n-ch") == 0 && i + 1 < argc) {
            n_ch = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--expected-cfg-epoch") == 0 && i + 1 < argc) {
            expected_cfg_epoch = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--frames") == 0 && i + 1 < argc) {
            target_frames = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--min-duration-s") == 0 && i + 1 < argc) {
            min_duration_s = atof(argv[++i]);
        } else if (strcmp(argv[i], "--max-duration-s") == 0 && i + 1 < argc) {
            max_duration_s = atof(argv[++i]);
        } else if (strcmp(argv[i], "--min-rate-pps") == 0 && i + 1 < argc) {
            min_rate_pps = atof(argv[++i]);
        } else if (strcmp(argv[i], "--max-rate-pps") == 0 && i + 1 < argc) {
            max_rate_pps = atof(argv[++i]);
        } else if (strcmp(argv[i], "--expected-start-sample-idx") == 0 && i + 1 < argc) {
            has_exp_start_sidx = 1;
            exp_start_sidx = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--expected-end-sample-idx") == 0 && i + 1 < argc) {
            has_exp_end_sidx = 1;
            exp_end_sidx = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--expected-rf-signatures") == 0 && i + 1 < argc) {
            rf_sig_arg = argv[++i];
        } else if (strcmp(argv[i], "--slice-dir") == 0 && i + 1 < argc) {
            slice_dir = argv[++i];
        } else if (strcmp(argv[i], "--slice-ranges") == 0 && i + 1 < argc) {
            slice_ranges_arg = argv[++i];
        } else if (strcmp(argv[i], "--anomaly-frames") == 0 && i + 1 < argc) {
            anomaly_frames = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--slice-no-hash") == 0) {
            slice_no_hash = 1;
        } else if (strcmp(argv[i], "--frame-bytes") == 0 && i + 1 < argc) {
            frame_bytes = (size_t)atol(argv[++i]);
        } else if (strcmp(argv[i], "--content-mode") == 0 && i + 1 < argc) {
            content_mode = argv[++i];
        } else if (strcmp(argv[i], "--file") == 0 && i + 1 < argc) {
            in_file = argv[++i];
        } else if (strcmp(argv[i], "--dual-board") == 0) {
            dual_board = 1;
        } else if (strcmp(argv[i], "--stdin") == 0) {
            in_file = NULL;
        } else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) {
            out_json = argv[++i];
        } else {
            fprintf(stderr, "Unknown arg: %s\n", argv[i]);
            return 2;
        }
    }
    if (n_ch < 1 || n_ch > 16 || frame_bytes < HDR_SIZE + 8 || ((frame_bytes - HDR_SIZE) % 8) != 0) {
        fprintf(stderr, "Invalid parameters n_ch=%d frame_bytes=%zu\n", n_ch, frame_bytes);
        return 2;
    }

    int fd = STDIN_FILENO;
    if (in_file) {
        fd = open(in_file, O_RDONLY);
        if (fd < 0) {
            perror("open input");
            return 2;
        }
    }
#ifdef F_SETPIPE_SZ
    if (!in_file) {
        (void)fcntl(STDIN_FILENO, F_SETPIPE_SZ, 1048576);
    }
#endif

    uint16_t expected_rf_mask = (uint16_t)((1U << n_ch) - 1U);
    uint16_t expected_n_chans = (uint16_t)((frame_bytes - HDR_SIZE) / 8);
    int check_content = (strcmp(content_mode, "nonzero_nonfrozen") == 0);
    rf_sig_spec_t rf_sigs[16];
    memset(rf_sigs, 0, sizeof(rf_sigs));
    int rf_sig_enabled_cnt = 0;
    if (rf_sig_arg && parse_rf_signatures(rf_sig_arg, rf_sigs, expected_n_chans, &rf_sig_enabled_cnt) != 0) {
        fprintf(stderr, "Invalid --expected-rf-signatures: %s\n", rf_sig_arg);
        if (in_file) close(fd);
        return 2;
    }

    uint8_t *buf = (uint8_t *)malloc(READ_BUF_SZ + frame_bytes);
    if (!buf) {
        perror("malloc");
        if (in_file) close(fd);
        return 2;
    }

    slice_recorder_t srec;
    memset(&srec, 0, sizeof(srec));
    srec.frame_bytes = frame_bytes;
    srec.no_hash = slice_no_hash;
    uint8_t *anom_pre_ring = NULL;
    size_t anom_pre_cap = 0;
    size_t anom_pre_count = 0;
    size_t anom_pre_pos = 0;
    int anom_triggered = 0;
    size_t anom_post_rem = 0;

    if (slice_dir && slice_dir[0]) {
        (void)mkdir(slice_dir, 0755);
        if (slice_ranges_arg && parse_slice_ranges(slice_ranges_arg, slice_dir, &srec) != 0) {
            fprintf(stderr, "Invalid --slice-ranges: %s\n", slice_ranges_arg);
            free(buf);
            if (in_file) close(fd);
            return 2;
        }
        slice_target_t *at = &srec.targets[SLICE_ANOMALY_IDX];
        snprintf(at->name, sizeof(at->name), "anomaly_window");
        snprintf(at->path, sizeof(at->path), "%s/anomaly_window.bin", slice_dir);
        sha256_init(&at->sha);

        srec.ring_data = (uint8_t *)malloc((size_t)SLICE_RING_SLOTS * frame_bytes);
        srec.ring_tid = (uint8_t *)malloc(SLICE_RING_SLOTS);
        if (!srec.ring_data || !srec.ring_tid) {
            perror("malloc slice ring");
            free(srec.ring_data);
            free(srec.ring_tid);
            free(buf);
            if (in_file) close(fd);
            return 2;
        }
        if (anomaly_frames < 0) anomaly_frames = 256;
        if (anomaly_frames > 0) {
            anom_pre_cap = (size_t)anomaly_frames;
            anom_pre_ring = (uint8_t *)malloc(anom_pre_cap * frame_bytes);
            if (!anom_pre_ring) {
                perror("malloc anomaly ring");
                free(srec.ring_data);
                free(srec.ring_tid);
                free(buf);
                if (in_file) close(fd);
                return 2;
            }
        }
        atomic_init(&srec.head, 0);
        atomic_init(&srec.tail, 0);
        atomic_init(&srec.done, 0);
        if (pthread_create(&srec.th, NULL, slice_writer_thread, &srec) != 0) {
            perror("pthread_create slice_writer_thread");
            free(anom_pre_ring);
            free(srec.ring_data);
            free(srec.ring_tid);
            free(buf);
            if (in_file) close(fd);
            return 2;
        }
        srec.th_started = 1;
        srec.enabled = 1;
    }

    uint64_t frames_good = 0, frames_bad = 0;
    int has_first_sidx = 0;
    uint64_t first_sidx = 0, last_sidx = 0;
    uint64_t rf_stimulus_checked = 0, rf_stimulus_failures = 0;
    uint64_t seq_gaps[2] = {0, 0};
    int seen_stream[2] = {0, 0};
    uint32_t last_seq[2] = {0, 0};

    uint64_t complete_timestamps = 0, incomplete_timestamps = 0;
    uint64_t missing_rf_total = 0, timestamp_jump_errors = 0;
    uint64_t duplicate_rf_in_ts = 0, cfg_epoch_mismatches = 0;
    uint64_t unexpected_rf_frames = 0, bad_chan_offset = 0;
    uint64_t unexpected_stream_errors = 0, board_rf_mapping_errors = 0;
    uint64_t zero_payload_frames = 0, frozen_payload_frames = 0;
    uint64_t rf_ch_counts[16] = {0};
    uint16_t active_rf_mask = 0;

    int has_cur_ts = 0;
    uint64_t cur_sidx = 0;
    uint16_t cur_ts_mask = 0;

    int seen_rf_hash[16] = {0};
    uint64_t prev_rf_hash[16] = {0};

    char first_anomaly[256] = {0};
    uint64_t total_bytes = 0;
    size_t carry = 0;

    double t_start = 0.0, t_end = 0.0;
    uint64_t frame_ord = 0;
    int read_err = 0;

    while (!g_stop) {
        ssize_t r = read(fd, buf + carry, READ_BUF_SZ);
        if (r < 0) {
            if (errno == EINTR) continue;
            read_err = errno;
            record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "read_error");
            break;
        }
        if (r == 0) break;

        double now = mono_s();
        if (t_start == 0.0) t_start = now;
        t_end = now;
        total_bytes += (uint64_t)r;

        size_t avail = carry + (size_t)r;
        size_t n_frames = avail / frame_bytes;
        size_t consumed = n_frames * frame_bytes;

        for (size_t fi = 0; fi < n_frames; fi++) {
            const uint8_t *fp = buf + fi * frame_bytes;
            icd_v12_hdr_t h;
            memcpy(&h, fp, HDR_SIZE);

            int hdr_ok = ((h.flags & 0xFU) == PKT_TYPE_ARRAY_TOD) &&
                         (h.n_chans == expected_n_chans) &&
                         (h.n_time_steps == 1) &&
                         (h.sample_fmt == FMT_INT32_IQ) &&
                         (h.rf_ch_id < 16);

            if (!hdr_ok) {
                frames_bad++;
                record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "bad_header");
                if (srec.enabled && anom_pre_cap > 0) {
                    if (!anom_triggered) {
                        anom_triggered = 1;
                        size_t start = (anom_pre_count == anom_pre_cap) ? anom_pre_pos : 0;
                        for (size_t k = 0; k < anom_pre_count; k++) {
                            size_t idx = (start + k) % anom_pre_cap;
                            slice_enqueue(&srec, SLICE_ANOMALY_IDX, anom_pre_ring + idx * frame_bytes);
                        }
                        slice_enqueue(&srec, SLICE_ANOMALY_IDX, fp);
                        anom_post_rem = anom_pre_cap;
                    } else if (anom_post_rem > 0) {
                        slice_enqueue(&srec, SLICE_ANOMALY_IDX, fp);
                        anom_post_rem--;
                    }
                }
                frame_ord++;
                continue;
            }

            frames_good++;
            uint16_t sid = h.stream_id;
            if (!dual_board) {
                if (sid != 0) {
                    unexpected_stream_errors++;
                    char tmp[128];
                    snprintf(tmp, sizeof(tmp), "unexpected_stream_id=%u", sid);
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, tmp);
                }
            } else {
                if (sid > 1) {
                    unexpected_stream_errors++;
                    char tmp[128];
                    snprintf(tmp, sizeof(tmp), "unexpected_stream_id=%u", sid);
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, tmp);
                } else if ((sid == 0 && h.rf_ch_id >= 8) || (sid == 1 && h.rf_ch_id < 8)) {
                    board_rf_mapping_errors++;
                    char tmp[128];
                    snprintf(tmp, sizeof(tmp), "board_rf_mapping sid=%u rf=%u", sid, h.rf_ch_id);
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, tmp);
                }
            }
            if (sid <= 1) {
                if (seen_stream[sid]) {
                    uint32_t exp_seq = last_seq[sid] + 1U;
                    if (h.seq_num != exp_seq) {
                        seq_gaps[sid]++;
                        char tmp[128];
                        snprintf(tmp, sizeof(tmp), "seq_gap_b%u exp=%u got=%u", sid, exp_seq, h.seq_num);
                        record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, tmp);
                    }
                } else {
                    seen_stream[sid] = 1;
                }
                last_seq[sid] = h.seq_num;
            }

            if (expected_cfg_epoch >= 0 && (int)h.cfg_epoch != expected_cfg_epoch) {
                cfg_epoch_mismatches++;
                record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "cfg_epoch_mismatch");
            }

            uint16_t rf_bit = (uint16_t)(1U << h.rf_ch_id);
            active_rf_mask |= rf_bit;
            rf_ch_counts[h.rf_ch_id]++;
            if ((rf_bit & expected_rf_mask) == 0) {
                unexpected_rf_frames++;
                record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "unexpected_rf_ch");
            }
            if (h.chan_offset != (uint16_t)(h.rf_ch_id * expected_n_chans)) {
                bad_chan_offset++;
                record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "bad_chan_offset");
            }

            /* Timestamp group completeness & +1 monotonicity */
            if (!has_first_sidx) {
                has_first_sidx = 1;
                first_sidx = h.sample_idx;
            }
            last_sidx = h.sample_idx;
            if (!has_cur_ts) {
                has_cur_ts = 1;
                cur_sidx = h.sample_idx;
                cur_ts_mask = rf_bit;
            } else if (h.sample_idx == cur_sidx) {
                if (cur_ts_mask & rf_bit) {
                    duplicate_rf_in_ts++;
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "duplicate_rf_in_timestamp");
                }
                cur_ts_mask |= rf_bit;
            } else {
                if (cur_ts_mask == expected_rf_mask) {
                    complete_timestamps++;
                } else {
                    incomplete_timestamps++;
                    uint16_t miss = (uint16_t)(expected_rf_mask & ~cur_ts_mask);
                    missing_rf_total += (uint64_t)__builtin_popcount((unsigned)miss);
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "incomplete_timestamp");
                }
                if (h.sample_idx != cur_sidx + 1ULL) {
                    timestamp_jump_errors++;
                    char tmp[128];
                    snprintf(tmp, sizeof(tmp), "timestamp_jump prev=%" PRIu64 " got=%" PRIu64, cur_sidx, h.sample_idx);
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, tmp);
                }
                cur_sidx = h.sample_idx;
                cur_ts_mask = rf_bit;
            }

            /* Content check */
            if (check_content) {
                int is_zero = 0;
                uint64_t ph = hash_and_check_nonzero(fp + HDR_SIZE, frame_bytes - HDR_SIZE, &is_zero);
                if (is_zero) {
                    zero_payload_frames++;
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "zero_payload");
                } else if (seen_rf_hash[h.rf_ch_id] && prev_rf_hash[h.rf_ch_id] == ph) {
                    frozen_payload_frames++;
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "frozen_payload");
                }
                seen_rf_hash[h.rf_ch_id] = 1;
                prev_rf_hash[h.rf_ch_id] = ph;
            }

            /* A3 per-channel known RF stimulus / slot-dominance check */
            if (rf_sig_enabled_cnt > 0 && h.rf_ch_id < 16 && rf_sigs[h.rf_ch_id].enabled) {
                const int32_t *iq = (const int32_t *)(fp + HDR_SIZE);
                uint16_t own_slot = rf_sigs[h.rf_ch_id].slot_idx;
                double own_i = (double)iq[(size_t)own_slot * 2U];
                double own_q = (double)iq[(size_t)own_slot * 2U + 1U];
                double own_mag = hypot(own_i, own_q);
                int sig_ok = (own_mag >= rf_sigs[h.rf_ch_id].min_mag);
                if (sig_ok) {
                    for (int oc = 0; oc < 16; oc++) {
                        if (oc == (int)h.rf_ch_id || !rf_sigs[oc].enabled) continue;
                        uint16_t oslot = rf_sigs[oc].slot_idx;
                        if (oslot == own_slot) continue;
                        double oi = (double)iq[(size_t)oslot * 2U];
                        double oq = (double)iq[(size_t)oslot * 2U + 1U];
                        double omag = hypot(oi, oq);
                        if (omag >= own_mag) {
                            sig_ok = 0;
                            break;
                        }
                    }
                }
                rf_sigs[h.rf_ch_id].checked++;
                rf_stimulus_checked++;
                if (!sig_ok) {
                    rf_sigs[h.rf_ch_id].failures++;
                    rf_stimulus_failures++;
                    char tmp[160];
                    snprintf(tmp, sizeof(tmp), "rf_stimulus_mismatch ch=%u slot=%u own_mag=%.1f min=%.1f",
                             h.rf_ch_id, own_slot, own_mag, rf_sigs[h.rf_ch_id].min_mag);
                    record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, tmp);
                }
            }

            if (srec.enabled) {
                for (int si = 0; si < srec.n_ranges; si++) {
                    if (h.sample_idx >= srec.targets[si].start_sidx &&
                        h.sample_idx <= srec.targets[si].end_sidx) {
                        slice_enqueue(&srec, (uint8_t)si, fp);
                    }
                }
                if (anom_pre_cap > 0) {
                    if (!anom_triggered) {
                        if (first_anomaly[0] != 0) {
                            anom_triggered = 1;
                            size_t start = (anom_pre_count == anom_pre_cap) ? anom_pre_pos : 0;
                            for (size_t k = 0; k < anom_pre_count; k++) {
                                size_t idx = (start + k) % anom_pre_cap;
                                slice_enqueue(&srec, SLICE_ANOMALY_IDX, anom_pre_ring + idx * frame_bytes);
                            }
                            slice_enqueue(&srec, SLICE_ANOMALY_IDX, fp);
                            anom_post_rem = anom_pre_cap;
                        } else {
                            memcpy(anom_pre_ring + anom_pre_pos * frame_bytes, fp, frame_bytes);
                            anom_pre_pos = (anom_pre_pos + 1) % anom_pre_cap;
                            if (anom_pre_count < anom_pre_cap) anom_pre_count++;
                        }
                    } else if (anom_post_rem > 0) {
                        slice_enqueue(&srec, SLICE_ANOMALY_IDX, fp);
                        anom_post_rem--;
                    }
                }
            }

            frame_ord++;
        }

        carry = avail - consumed;
        if (carry > 0) {
            memmove(buf, buf + consumed, carry);
        }
        /* Drain until EOF so excess/trailing bytes are caught and upstream exits cleanly. */
    }

    if (has_cur_ts) {
        if (cur_ts_mask == expected_rf_mask) {
            complete_timestamps++;
        } else {
            incomplete_timestamps++;
            uint16_t miss = (uint16_t)(expected_rf_mask & ~cur_ts_mask);
            missing_rf_total += (uint64_t)__builtin_popcount((unsigned)miss);
            record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "incomplete_final_timestamp");
        }
    }

    uint64_t trailing_bytes = (uint64_t)carry;
    if (trailing_bytes > 0) {
        record_first_anomaly(first_anomaly, sizeof(first_anomaly), frame_ord, "trailing_partial_frame");
    }

    if (srec.th_started) {
        atomic_store_explicit(&srec.done, 1, memory_order_release);
        pthread_join(srec.th, NULL);
        srec.th_started = 0;
    }

    double elapsed_s = (t_start > 0.0 && t_end > t_start) ? (t_end - t_start) : 0.0;
    double rate_pps = (elapsed_s > 0.0) ? ((double)frames_good / elapsed_s) : 0.0;
    double mbps = (elapsed_s > 0.0) ? ((double)total_bytes / (1024.0 * 1024.0) / elapsed_s) : 0.0;

    int pass = 1;
    char reasons[1024] = {0};
    size_t rpos = 0;
#define ADD_REASON(fmt, ...) do { \
        pass = 0; \
        if (rpos < sizeof(reasons) - 2) { \
            rpos += (size_t)snprintf(reasons + rpos, sizeof(reasons) - rpos, \
                "%s\"" fmt "\"", (rpos ? ", " : ""), ##__VA_ARGS__); \
        } \
    } while (0)

    if (read_err) ADD_REASON("read_errno=%d", read_err);
    if (frames_good == 0) ADD_REASON("no_good_frames");
    if (target_frames > 0 && frames_good != target_frames)
        ADD_REASON("frames_good=%" PRIu64 "!=expected=%" PRIu64, frames_good, target_frames);
    if (frames_bad > 0) ADD_REASON("frames_bad=%" PRIu64, frames_bad);
    if (trailing_bytes > 0) ADD_REASON("trailing_bytes=%" PRIu64, trailing_bytes);
    if (seq_gaps[0] > 0 || seq_gaps[1] > 0)
        ADD_REASON("seq_gaps={0:%" PRIu64 ",1:%" PRIu64 "}", seq_gaps[0], seq_gaps[1]);
    if (timestamp_jump_errors > 0) ADD_REASON("timestamp_jump_errors=%" PRIu64, timestamp_jump_errors);
    if (incomplete_timestamps > 0)
        ADD_REASON("incomplete_timestamps=%" PRIu64 "(missing_rf=%" PRIu64 ")", incomplete_timestamps, missing_rf_total);
    if (duplicate_rf_in_ts > 0) ADD_REASON("duplicate_rf_in_ts=%" PRIu64, duplicate_rf_in_ts);
    if (active_rf_mask != expected_rf_mask)
        ADD_REASON("active_rf_mask=0x%04x!=expected=0x%04x", active_rf_mask, expected_rf_mask);
    if (unexpected_stream_errors > 0) ADD_REASON("unexpected_stream_errors=%" PRIu64, unexpected_stream_errors);
    if (board_rf_mapping_errors > 0) ADD_REASON("board_rf_mapping_errors=%" PRIu64, board_rf_mapping_errors);
    if (unexpected_rf_frames > 0) ADD_REASON("unexpected_rf_frames=%" PRIu64, unexpected_rf_frames);
    if (bad_chan_offset > 0) ADD_REASON("bad_chan_offset=%" PRIu64, bad_chan_offset);
    if (cfg_epoch_mismatches > 0) ADD_REASON("cfg_epoch_mismatches=%" PRIu64, cfg_epoch_mismatches);
    if (zero_payload_frames > 0) ADD_REASON("zero_payload_frames=%" PRIu64, zero_payload_frames);
    if (frozen_payload_frames > 0) ADD_REASON("frozen_payload_frames=%" PRIu64, frozen_payload_frames);
    if (min_duration_s > 0.0 && elapsed_s < min_duration_s)
        ADD_REASON("elapsed_s=%.6f<min_duration_s=%.6f", elapsed_s, min_duration_s);
    if (max_duration_s > 0.0 && elapsed_s > max_duration_s)
        ADD_REASON("elapsed_s=%.6f>max_duration_s=%.6f", elapsed_s, max_duration_s);
    if (min_rate_pps > 0.0 && rate_pps < min_rate_pps)
        ADD_REASON("rate_pps=%.2f<min_rate_pps=%.2f", rate_pps, min_rate_pps);
    if (max_rate_pps > 0.0 && rate_pps > max_rate_pps)
        ADD_REASON("rate_pps=%.2f>max_rate_pps=%.2f", rate_pps, max_rate_pps);
    if (has_exp_start_sidx && (!has_first_sidx || first_sidx != exp_start_sidx))
        ADD_REASON("first_sample_idx=%" PRIu64 "!=expected=%" PRIu64, first_sidx, exp_start_sidx);
    if (has_exp_end_sidx && (!has_first_sidx || last_sidx != exp_end_sidx))
        ADD_REASON("last_sample_idx=%" PRIu64 "!=expected=%" PRIu64, last_sidx, exp_end_sidx);
    if (rf_sig_enabled_cnt > 0) {
        if (rf_stimulus_failures > 0)
            ADD_REASON("rf_stimulus_failures=%" PRIu64, rf_stimulus_failures);
        for (int c = 0; c < 16; c++) {
            if (rf_sigs[c].enabled && rf_sigs[c].checked == 0)
                ADD_REASON("rf_stimulus_unchecked_ch=%d", c);
        }
    }
    if (srec.enabled) {
        if (srec.ring_drops > 0)
            ADD_REASON("slice_ring_drops=%" PRIu64, srec.ring_drops);
        for (int si = 0; si < srec.n_ranges; si++) {
            if (srec.targets[si].io_error)
                ADD_REASON("slice_io_error_%s=%d", srec.targets[si].name, srec.targets[si].io_error);
            if (srec.targets[si].frames == 0)
                ADD_REASON("slice_empty_%s", srec.targets[si].name);
        }
        if (srec.targets[SLICE_ANOMALY_IDX].io_error)
            ADD_REASON("anomaly_slice_io_error=%d", srec.targets[SLICE_ANOMALY_IDX].io_error);
    }

    FILE *out = stdout;
    if (out_json) {
        out = fopen(out_json, "w");
        if (!out) {
            perror("fopen out_json");
            free(buf);
            if (in_file) close(fd);
            return 2;
        }
    }

    fprintf(out, "{\n");
    fprintf(out, "  \"verifier\": \"af_a0_verify_c\",\n");
    fprintf(out, "  \"mode\": \"%s\",\n", dual_board ? "dual_board" : "single_board_a");
    fprintf(out, "  \"status\": \"%s\",\n", pass ? "PASS" : "FAIL");
    fprintf(out, "  \"frames_good\": %" PRIu64 ",\n", frames_good);
    fprintf(out, "  \"frames_bad\": %" PRIu64 ",\n", frames_bad);
    fprintf(out, "  \"trailing_bytes\": %" PRIu64 ",\n", trailing_bytes);
    fprintf(out, "  \"total_bytes\": %" PRIu64 ",\n", total_bytes);
    fprintf(out, "  \"seq_gaps_b0\": %" PRIu64 ",\n", seq_gaps[0]);
    fprintf(out, "  \"seq_gaps_b1\": %" PRIu64 ",\n", seq_gaps[1]);
    fprintf(out, "  \"complete_timestamps\": %" PRIu64 ",\n", complete_timestamps);
    fprintf(out, "  \"incomplete_timestamps\": %" PRIu64 ",\n", incomplete_timestamps);
    fprintf(out, "  \"missing_rf_total\": %" PRIu64 ",\n", missing_rf_total);
    fprintf(out, "  \"timestamp_jump_errors\": %" PRIu64 ",\n", timestamp_jump_errors);
    fprintf(out, "  \"duplicate_rf_in_ts\": %" PRIu64 ",\n", duplicate_rf_in_ts);
    fprintf(out, "  \"cfg_epoch_mismatches\": %" PRIu64 ",\n", cfg_epoch_mismatches);
    fprintf(out, "  \"unexpected_stream_errors\": %" PRIu64 ",\n", unexpected_stream_errors);
    fprintf(out, "  \"board_rf_mapping_errors\": %" PRIu64 ",\n", board_rf_mapping_errors);
    fprintf(out, "  \"bad_chan_offset\": %" PRIu64 ",\n", bad_chan_offset);
    fprintf(out, "  \"zero_payload_frames\": %" PRIu64 ",\n", zero_payload_frames);
    fprintf(out, "  \"frozen_payload_frames\": %" PRIu64 ",\n", frozen_payload_frames);
    fprintf(out, "  \"active_rf_mask\": \"0x%04x\",\n", active_rf_mask);
    fprintf(out, "  \"expected_rf_mask\": \"0x%04x\",\n", expected_rf_mask);
    fprintf(out, "  \"rf_ch_counts\": {");
    int first_ch = 1;
    for (int c = 0; c < 16; c++) {
        if (rf_ch_counts[c] > 0) {
            fprintf(out, "%s\"%d\": %" PRIu64, first_ch ? "" : ", ", c, rf_ch_counts[c]);
            first_ch = 0;
        }
    }
    fprintf(out, "},\n");
    if (has_first_sidx) {
        fprintf(out, "  \"first_sample_idx\": %" PRIu64 ",\n", first_sidx);
        fprintf(out, "  \"last_sample_idx\": %" PRIu64 ",\n", last_sidx);
    } else {
        fprintf(out, "  \"first_sample_idx\": null,\n");
        fprintf(out, "  \"last_sample_idx\": null,\n");
    }
    fprintf(out, "  \"rf_stimulus_checked\": %" PRIu64 ",\n", rf_stimulus_checked);
    fprintf(out, "  \"rf_stimulus_failures\": %" PRIu64 ",\n", rf_stimulus_failures);
    fprintf(out, "  \"rf_signature_per_ch\": {");
    int first_sig = 1;
    for (int c = 0; c < 16; c++) {
        if (rf_sigs[c].enabled) {
            fprintf(out, "%s\"%d\": {\"slot\": %u, \"min_mag\": %.2f, \"checked\": %" PRIu64 ", \"failures\": %" PRIu64 "}",
                    first_sig ? "" : ", ", c, rf_sigs[c].slot_idx, rf_sigs[c].min_mag, rf_sigs[c].checked, rf_sigs[c].failures);
            first_sig = 0;
        }
    }
    fprintf(out, "},\n");
    fprintf(out, "  \"elapsed_s\": %.6f,\n", elapsed_s);
    fprintf(out, "  \"rate_pps\": %.2f,\n", rate_pps);
    fprintf(out, "  \"throughput_mb_s\": %.2f,\n", mbps);
    fprintf(out, "  \"first_anomaly\": %s%s%s,\n",
            first_anomaly[0] ? "\"" : "",
            first_anomaly[0] ? first_anomaly : "null",
            first_anomaly[0] ? "\"" : "");
    if (srec.enabled) {
        fprintf(out, "  \"slice_ring_drops\": %" PRIu64 ",\n", srec.ring_drops);
        fprintf(out, "  \"slices\": [");
        for (int si = 0; si < srec.n_ranges; si++) {
            slice_target_t *t = &srec.targets[si];
            fprintf(out, "%s{\"name\": \"%s\", \"path\": \"%s\", \"start_sidx\": %" PRIu64 ", \"end_sidx\": %" PRIu64 ", \"frames\": %" PRIu64 ", \"bytes\": %" PRIu64 ", \"sha256\": \"%s\", \"io_error\": %d}",
                    si ? ", " : "", t->name, t->path, t->start_sidx, t->end_sidx, t->frames, t->bytes, t->sha_hex, t->io_error);
        }
        fprintf(out, "],\n");
        slice_target_t *at = &srec.targets[SLICE_ANOMALY_IDX];
        if (at->frames > 0) {
            fprintf(out, "  \"anomaly_slice\": {\"path\": \"%s\", \"frames\": %" PRIu64 ", \"bytes\": %" PRIu64 ", \"sha256\": \"%s\", \"io_error\": %d},\n",
                    at->path, at->frames, at->bytes, at->sha_hex, at->io_error);
        } else {
            fprintf(out, "  \"anomaly_slice\": null,\n");
        }
    }
    fprintf(out, "  \"failure_reasons\": [%s]\n", reasons);
    fprintf(out, "}\n");

    if (out_json) fclose(out);
    free(anom_pre_ring);
    free(srec.ring_data);
    free(srec.ring_tid);
    free(buf);
    if (in_file) close(fd);
    return pass ? 0 : 1;
}
