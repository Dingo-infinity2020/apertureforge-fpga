#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define BATCH_SZ 64
#define MAX_PAY  9000
#define MAGIC_U32 0x41463037u /* "AF07" */

static const int MIXED_SIZES[] = {18, 64, 512, 1472, 4096, 8972};
static const int NUM_MIXED = 6;

typedef struct {
    int sock;
    struct sockaddr_in dst;
    int payload_bytes; /* 0 = mixed */
    double duration_s;
    atomic_int *stop_flag;
    uint64_t tx_pkts;
    uint64_t tx_bytes;
} tx_ctx_t;

typedef struct {
    int sock;
    atomic_int *stop_flag;
    uint64_t rx_pkts;
    uint64_t rx_bytes;
    uint64_t rx_valid;
    uint64_t rx_corrupt;
} rx_ctx_t;

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void *tx_worker(void *arg) {
    tx_ctx_t *ctx = (tx_ctx_t *)arg;
    uint8_t *bufs = calloc(BATCH_SZ, MAX_PAY);
    struct iovec iovs[BATCH_SZ];
    struct mmsghdr msgs[BATCH_SZ];
    memset(msgs, 0, sizeof(msgs));

    for (int i = 0; i < BATCH_SZ; i++) {
        uint8_t *p = bufs + (size_t)i * MAX_PAY;
        for (int b = 16; b < MAX_PAY; b++) p[b] = (uint8_t)((b * 13 + i) & 0xFF);
        iovs[i].iov_base = p;
        msgs[i].msg_hdr.msg_name = &ctx->dst;
        msgs[i].msg_hdr.msg_namelen = sizeof(ctx->dst);
        msgs[i].msg_hdr.msg_iov = &iovs[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    double t_end = now_sec() + ctx->duration_s;
    uint64_t seq = 1;
    while (now_sec() < t_end) {
        for (int i = 0; i < BATCH_SZ; i++) {
            int sz = (ctx->payload_bytes > 0) ? ctx->payload_bytes : MIXED_SIZES[(seq + i) % NUM_MIXED];
            uint8_t *p = bufs + (size_t)i * MAX_PAY;
            uint32_t magic = htonl(MAGIC_U32);
            uint32_t sz_be = htonl((uint32_t)sz);
            uint64_t seq_val = seq + (uint64_t)i;
            memcpy(p, &magic, 4);
            memcpy(p + 4, &sz_be, 4);
            memcpy(p + 8, &seq_val, 8);
            p[sz - 1] = (uint8_t)(seq_val & 0xFF);
            iovs[i].iov_len = (size_t)sz;
        }
        int sent = sendmmsg(ctx->sock, msgs, BATCH_SZ, 0);
        if (sent > 0) {
            for (int i = 0; i < sent; i++) {
                ctx->tx_pkts++;
                ctx->tx_bytes += iovs[i].iov_len;
            }
            seq += (uint64_t)sent;
        }
    }
    free(bufs);
    return NULL;
}

static void *rx_worker(void *arg) {
    rx_ctx_t *ctx = (rx_ctx_t *)arg;
    uint8_t *bufs = malloc((size_t)BATCH_SZ * MAX_PAY);
    struct iovec iovs[BATCH_SZ];
    struct mmsghdr msgs[BATCH_SZ];
    memset(msgs, 0, sizeof(msgs));

    for (int i = 0; i < BATCH_SZ; i++) {
        iovs[i].iov_base = bufs + (size_t)i * MAX_PAY;
        iovs[i].iov_len = MAX_PAY;
        msgs[i].msg_hdr.msg_iov = &iovs[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    struct timespec tv = { .tv_sec = 0, .tv_nsec = 50000000L }; /* 50 ms */
    while (!atomic_load(ctx->stop_flag)) {
        int n = recvmmsg(ctx->sock, msgs, BATCH_SZ, MSG_WAITFORONE, &tv);
        if (n <= 0) continue;
        for (int i = 0; i < n; i++) {
            unsigned int len = msgs[i].msg_len;
            uint8_t *p = bufs + (size_t)i * MAX_PAY;
            ctx->rx_pkts++;
            ctx->rx_bytes += len;
            if (len >= 18) {
                uint32_t magic, sz_be;
                uint64_t seq_val;
                memcpy(&magic, p, 4);
                memcpy(&sz_be, p + 4, 4);
                memcpy(&seq_val, p + 8, 8);
                if (ntohl(magic) == MAGIC_U32 && ntohl(sz_be) == len && p[len - 1] == (uint8_t)(seq_val & 0xFF)) {
                    ctx->rx_valid++;
                } else {
                    ctx->rx_corrupt++;
                }
            } else {
                ctx->rx_corrupt++;
            }
        }
    }
    /* Drain remaining packets for 150 ms */
    double drain_end = now_sec() + 0.15;
    while (now_sec() < drain_end) {
        int n = recvmmsg(ctx->sock, msgs, BATCH_SZ, MSG_DONTWAIT, NULL);
        if (n <= 0) { usleep(1000); continue; }
        for (int i = 0; i < n; i++) {
            unsigned int len = msgs[i].msg_len;
            uint8_t *p = bufs + (size_t)i * MAX_PAY;
            ctx->rx_pkts++;
            ctx->rx_bytes += len;
            if (len >= 18) {
                uint32_t magic, sz_be;
                uint64_t seq_val;
                memcpy(&magic, p, 4);
                memcpy(&sz_be, p + 4, 4);
                memcpy(&seq_val, p + 8, 8);
                if (ntohl(magic) == MAGIC_U32 && ntohl(sz_be) == len && p[len - 1] == (uint8_t)(seq_val & 0xFF)) {
                    ctx->rx_valid++;
                } else {
                    ctx->rx_corrupt++;
                }
            } else {
                ctx->rx_corrupt++;
            }
        }
    }
    free(bufs);
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 5) {
        fprintf(stderr, "Usage: %s <local_ip> <fpga_ip> <payload_bytes|0=mixed> <duration_s>\n", argv[0]);
        return 2;
    }
    const char *local_ip = argv[1];
    const char *fpga_ip  = argv[2];
    int payload_bytes    = atoi(argv[3]);
    double duration_s    = atof(argv[4]);

    int sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) { perror("socket"); return 1; }
    int buf_sz = 32 * 1024 * 1024;
    setsockopt(sock, SOL_SOCKET, SO_RCVBUF, &buf_sz, sizeof(buf_sz));
    setsockopt(sock, SOL_SOCKET, SO_SNDBUF, &buf_sz, sizeof(buf_sz));
    struct timeval rcv_tv = { .tv_sec = 0, .tv_usec = 50000 };
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &rcv_tv, sizeof(rcv_tv));

    struct sockaddr_in local_addr;
    memset(&local_addr, 0, sizeof(local_addr));
    local_addr.sin_family = AF_INET;
    local_addr.sin_port = htons(40001);
    inet_pton(AF_INET, local_ip, &local_addr.sin_addr);
    if (bind(sock, (struct sockaddr *)&local_addr, sizeof(local_addr)) < 0) {
        perror("bind");
        return 1;
    }

    struct sockaddr_in dst_addr;
    memset(&dst_addr, 0, sizeof(dst_addr));
    dst_addr.sin_family = AF_INET;
    dst_addr.sin_port = htons(40001);
    inet_pton(AF_INET, fpga_ip, &dst_addr.sin_addr);

    atomic_int stop_flag = 0;
    rx_ctx_t rx = { .sock = sock, .stop_flag = &stop_flag };
    tx_ctx_t tx = { .sock = sock, .dst = dst_addr, .payload_bytes = payload_bytes, .duration_s = duration_s, .stop_flag = &stop_flag };

    pthread_t rx_tid, tx_tid;
    double t0 = now_sec();
    pthread_create(&rx_tid, NULL, rx_worker, &rx);
    pthread_create(&tx_tid, NULL, tx_worker, &tx);
    pthread_join(tx_tid, NULL);
    double elapsed = now_sec() - t0;
    atomic_store(&stop_flag, 1);
    pthread_join(rx_tid, NULL);
    close(sock);

    double tx_gbps = (double)tx.tx_bytes * 8.0 / elapsed / 1e9;
    double rx_gbps = (double)rx.rx_bytes * 8.0 / elapsed / 1e9;
    printf("{\"payload_bytes\":%d,\"duration_s\":%.3f,\"tx_pkts\":%llu,\"tx_bytes\":%llu,\"tx_gbps\":%.3f,"
           "\"rx_pkts\":%llu,\"rx_bytes\":%llu,\"rx_gbps\":%.3f,\"rx_valid\":%llu,\"rx_corrupt\":%llu}\n",
           payload_bytes, elapsed,
           (unsigned long long)tx.tx_pkts, (unsigned long long)tx.tx_bytes, tx_gbps,
           (unsigned long long)rx.rx_pkts, (unsigned long long)rx.rx_bytes, rx_gbps,
           (unsigned long long)rx.rx_valid, (unsigned long long)rx.rx_corrupt);
    return (rx.rx_corrupt == 0 && rx.rx_valid > 0) ? 0 : 1;
}
