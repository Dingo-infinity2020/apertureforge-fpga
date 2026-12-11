/*
 * ApertureForge Stage B3 Host PCIe Gen3 x8 XDMA Verification Tool
 * Zero external dependencies (standard Linux libc + pthread).
 *
 * Modes:
 *   1) loopback : Simultaneous H2C (/dev/xdma0_h2c_0) <-> C2H (/dev/xdma0_c2h_0)
 *                 byte-exact PRNG verification + sustained DMA bandwidth benchmark.
 *   2) net2pcie : End-to-end ConnectX-5 UDP (10.100.0.1 -> 10.100.0.6:40001)
 *                 -> KU5P 100GbE Shell -> Async Bridge -> PCIe XDMA C2H (/dev/xdma0_c2h_0)
 *                 byte-exact packet verification.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t xorshift64(uint64_t *s) {
    uint64_t x = *s;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

/* ---------------- Mode 1: PCIe H2C <-> C2H Loopback ---------------- */
typedef struct {
    int fd;
    uint8_t *buf;
    size_t chunk;
    size_t chunks;
    int verify;
    uint64_t seed;
    uint64_t total_bytes;
    uint64_t byte_errors;
    int rc;
} lpbk_arg_t;

static void *h2c_writer(void *p) {
    lpbk_arg_t *a = (lpbk_arg_t *)p;
    for (size_t i = 0; i < a->chunks; i++) {
        size_t off = 0;
        while (off < a->chunk) {
            ssize_t n = write(a->fd, a->buf + off, a->chunk - off);
            if (n < 0) {
                if (errno == EINTR) continue;
                fprintf(stderr, "H2C write error at chunk %zu: %s\n", i, strerror(errno));
                a->rc = -1;
                return NULL;
            }
            off += (size_t)n;
        }
        a->total_bytes += off;
    }
    return NULL;
}

static void *c2h_reader(void *p) {
    lpbk_arg_t *a = (lpbk_arg_t *)p;
    uint8_t *ref = NULL;
    if (a->verify) {
        if (posix_memalign((void **)&ref, 4096, a->chunk) != 0) {
            a->rc = -1;
            return NULL;
        }
        uint64_t st = a->seed;
        uint64_t *ref64 = (uint64_t *)ref;
        for (size_t j = 0; j < a->chunk / 8; j++) ref64[j] = xorshift64(&st);
    }
    for (size_t i = 0; i < a->chunks; i++) {
        size_t off = 0;
        while (off < a->chunk) {
            ssize_t n = read(a->fd, a->buf + off, a->chunk - off);
            if (n < 0) {
                if (errno == EINTR) continue;
                fprintf(stderr, "C2H read error at chunk %zu: %s\n", i, strerror(errno));
                a->rc = -1;
                free(ref);
                return NULL;
            }
            if (n == 0) break;
            off += (size_t)n;
        }
        a->total_bytes += off;
        if (a->verify && ref) {
            if (memcmp(a->buf, ref, a->chunk) != 0) {
                for (size_t j = 0; j < a->chunk; j++) {
                    if (a->buf[j] != ref[j]) a->byte_errors++;
                }
            }
        }
    }
    free(ref);
    return NULL;
}

static int run_loopback(size_t size_mb, size_t chunk_kb, int verify) {
    size_t chunk = chunk_kb * 1024ULL;
    size_t total_req = size_mb * 1024ULL * 1024ULL;
    size_t chunks = (total_req + chunk - 1) / chunk;

    int fd_h2c = open("/dev/xdma0_h2c_0", O_WRONLY);
    int fd_c2h = open("/dev/xdma0_c2h_0", O_RDONLY);
    if (fd_h2c < 0 || fd_c2h < 0) {
        perror("open /dev/xdma0_{h2c,c2h}_0");
        return 1;
    }

    uint8_t *tx_buf = NULL, *rx_buf = NULL;
    if (posix_memalign((void **)&tx_buf, 4096, chunk) != 0 ||
        posix_memalign((void **)&rx_buf, 4096, chunk) != 0) {
        perror("posix_memalign");
        return 1;
    }

    uint64_t seed = 0xAF000010CAFEBABEULL;
    uint64_t st = seed;
    uint64_t *tx64 = (uint64_t *)tx_buf;
    for (size_t j = 0; j < chunk / 8; j++) tx64[j] = xorshift64(&st);
    memset(rx_buf, 0, chunk);

    lpbk_arg_t wa = {.fd = fd_h2c, .buf = tx_buf, .chunk = chunk, .chunks = chunks, .verify = 0, .seed = seed};
    lpbk_arg_t ra = {.fd = fd_c2h, .buf = rx_buf, .chunk = chunk, .chunks = chunks, .verify = verify, .seed = seed};

    pthread_t th_r, th_w;
    double t0 = now_sec();
    pthread_create(&th_r, NULL, c2h_reader, &ra);
    usleep(5000); /* Let C2H post its first descriptor before H2C pushes */
    pthread_create(&th_w, NULL, h2c_writer, &wa);
    pthread_join(th_w, NULL);
    pthread_join(th_r, NULL);
    double dt = now_sec() - t0;

    double uni_gbs = (double)ra.total_bytes / dt / 1e9;
    double uni_gbps = uni_gbs * 8.0;
    printf("{\"mode\":\"loopback\",\"verify\":%d,\"chunk_kb\":%zu,\"chunks\":%zu,"
           "\"tx_bytes\":%llu,\"rx_bytes\":%llu,\"byte_errors\":%llu,"
           "\"elapsed_s\":%.4f,\"unidir_GB_s\":%.3f,\"unidir_Gb_s\":%.3f,\"bidir_GB_s\":%.3f,\"status\":\"%s\"}\n",
           verify, chunk_kb, chunks,
           (unsigned long long)wa.total_bytes, (unsigned long long)ra.total_bytes,
           (unsigned long long)ra.byte_errors, dt, uni_gbs, uni_gbps, uni_gbs * 2.0,
           (wa.rc == 0 && ra.rc == 0 && ra.total_bytes == wa.total_bytes && ra.byte_errors == 0) ? "PASS" : "FAIL");

    free(tx_buf);
    free(rx_buf);
    close(fd_h2c);
    close(fd_c2h);
    return (wa.rc == 0 && ra.rc == 0 && ra.total_bytes == wa.total_bytes && ra.byte_errors == 0) ? 0 : 1;
}

/* ---------------- Mode 2: 100GbE UDP -> KU5P -> PCIe C2H ---------------- */
typedef struct {
    int fd_c2h;
    uint32_t expected_pkts;
    uint32_t payload_bytes;
    uint32_t rx_pkts;
    uint64_t rx_bytes;
    uint32_t len_err;
    uint32_t seq_err;
    uint32_t pay_err;
    double t_first;
    double t_last;
} net2pcie_rx_t;

static void fill_udp_payload(uint8_t *buf, uint32_t len, uint16_t stream_id, uint32_t seq) {
    /* ApertureForge 24-byte header: stream_id(2), flags(2), seq(4), sample_idx(8), ts(8) */
    uint16_t flags = 0;
    uint64_t sample_idx = (uint64_t)seq * 184ULL;
    uint64_t ts = 0x2026121000000000ULL + seq;
    memcpy(buf + 0, &stream_id, 2);
    memcpy(buf + 2, &flags, 2);
    memcpy(buf + 4, &seq, 4);
    memcpy(buf + 8, &sample_idx, 8);
    memcpy(buf + 16, &ts, 8);
    for (uint32_t i = 24; i < len; i++) {
        buf[i] = (uint8_t)((seq * 13 + i * 7 + 0x5A) & 0xFF);
    }
}

static void *net2pcie_reader(void *p) {
    net2pcie_rx_t *r = (net2pcie_rx_t *)p;
    uint8_t *buf = NULL, *ref = NULL;
    if (posix_memalign((void **)&buf, 4096, 16384) != 0 ||
        posix_memalign((void **)&ref, 4096, 16384) != 0) {
        return NULL;
    }
    for (uint32_t i = 0; i < r->expected_pkts; i++) {
        ssize_t n = read(r->fd_c2h, buf, 16384);
        if (n <= 0) {
            if (n < 0 && errno == EINTR) { i--; continue; }
            fprintf(stderr, "C2H read stopped at pkt %u: n=%zd err=%s\n", i, n, strerror(errno));
            break;
        }
        double t = now_sec();
        if (r->rx_pkts == 0) r->t_first = t;
        r->t_last = t;
        r->rx_pkts++;
        r->rx_bytes += (uint64_t)n;

        if ((uint32_t)n != r->payload_bytes) {
            r->len_err++;
        } else {
            uint32_t got_seq = 0;
            memcpy(&got_seq, buf + 4, 4);
            if (got_seq != i) r->seq_err++;
            fill_udp_payload(ref, r->payload_bytes, 0x0007, got_seq);
            if (memcmp(buf, ref, r->payload_bytes) != 0) r->pay_err++;
        }
    }
    free(buf);
    free(ref);
    return NULL;
}

static int run_net2pcie(uint32_t count, uint32_t payload_bytes, uint32_t gap_us) {
    int fd_c2h = open("/dev/xdma0_c2h_0", O_RDONLY);
    if (fd_c2h < 0) {
        perror("open /dev/xdma0_c2h_0");
        return 1;
    }

    int sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) {
        perror("socket");
        close(fd_c2h);
        return 1;
    }
    struct sockaddr_in src = {0}, dst = {0};
    src.sin_family = AF_INET;
    src.sin_port = htons(54001);
    inet_pton(AF_INET, "10.100.0.1", &src.sin_addr);
    if (bind(sock, (struct sockaddr *)&src, sizeof(src)) < 0) {
        perror("bind 10.100.0.1");
        close(sock);
        close(fd_c2h);
        return 1;
    }
    dst.sin_family = AF_INET;
    dst.sin_port = htons(40001);
    inet_pton(AF_INET, "10.100.0.6", &dst.sin_addr);

    net2pcie_rx_t rx = {.fd_c2h = fd_c2h, .expected_pkts = count, .payload_bytes = payload_bytes};
    pthread_t th_r;
    pthread_create(&th_r, NULL, net2pcie_reader, &rx);
    usleep(20000); /* Ensure C2H reader is armed before first UDP packet hits KU5P */

    uint8_t *tx = (uint8_t *)malloc(payload_bytes);
    double t0 = now_sec();
    for (uint32_t i = 0; i < count; i++) {
        fill_udp_payload(tx, payload_bytes, 0x0007, i);
        ssize_t n = sendto(sock, tx, payload_bytes, 0, (struct sockaddr *)&dst, sizeof(dst));
        if (n != (ssize_t)payload_bytes) {
            perror("sendto");
            break;
        }
        if (gap_us > 0) usleep(gap_us);
    }
    pthread_join(th_r, NULL);
    double dt = (rx.t_last > t0) ? (rx.t_last - t0) : (now_sec() - t0);
    double gbps = ((double)rx.rx_bytes * 8.0) / dt / 1e9;

    int ok = (rx.rx_pkts == count && rx.len_err == 0 && rx.seq_err == 0 && rx.pay_err == 0);
    printf("{\"mode\":\"net2pcie\",\"sent\":%u,\"rx_pkts\":%u,\"payload_bytes\":%u,"
           "\"rx_bytes\":%llu,\"len_err\":%u,\"seq_err\":%u,\"pay_err\":%u,"
           "\"elapsed_s\":%.4f,\"payload_Gb_s\":%.3f,\"status\":\"%s\"}\n",
           count, rx.rx_pkts, payload_bytes, (unsigned long long)rx.rx_bytes,
           rx.len_err, rx.seq_err, rx.pay_err, dt, gbps, ok ? "PASS" : "FAIL");

    free(tx);
    close(sock);
    close(fd_c2h);
    return ok ? 0 : 1;
}

int main(int argc, char **argv) {
    const char *mode = "loopback";
    size_t size_mb = 64;
    size_t chunk_kb = 4096;
    int verify = 1;
    uint32_t count = 1000;
    uint32_t payload = 1472;
    uint32_t gap_us = 20;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mode") && i + 1 < argc) mode = argv[++i];
        else if (!strcmp(argv[i], "--size_mb") && i + 1 < argc) size_mb = (size_t)atoll(argv[++i]);
        else if (!strcmp(argv[i], "--chunk_kb") && i + 1 < argc) chunk_kb = (size_t)atoll(argv[++i]);
        else if (!strcmp(argv[i], "--verify") && i + 1 < argc) verify = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--count") && i + 1 < argc) count = (uint32_t)atoi(argv[++i]);
        else if (!strcmp(argv[i], "--payload") && i + 1 < argc) payload = (uint32_t)atoi(argv[++i]);
        else if (!strcmp(argv[i], "--gap_us") && i + 1 < argc) gap_us = (uint32_t)atoi(argv[++i]);
    }

    if (!strcmp(mode, "loopback")) return run_loopback(size_mb, chunk_kb, verify);
    if (!strcmp(mode, "net2pcie")) return run_net2pcie(count, payload, gap_us);
    fprintf(stderr, "Unknown mode: %s\n", mode);
    return 2;
}
