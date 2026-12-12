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

#define FRAME_LEN 8032
#define BATCH 32
#define RING_SLOTS 8192  /* ~65 MB userspace ring buffer */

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
            struct timespec ts = {0, 200000}; /* 200 us */
            nanosleep(&ts, NULL);
            continue;
        }
        uint64_t idx = tail & (RING_SLOTS - 1);
        uint64_t avail = head - tail;
        uint64_t contig = RING_SLOTS - idx;
        uint64_t n = avail < contig ? avail : contig;
        if (n > 64) n = 64;
        if (write_all(STDOUT_FILENO, ring_buf + idx * FRAME_LEN, (size_t)(n * FRAME_LEN)) < 0) {
            break;
        }
        atomic_store_explicit(&ring_tail, tail + n, memory_order_release);
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 6) {
        fprintf(stderr, "Usage: %s <host_ip> <fpga_ip> <port> <duration_s> <n_ch>\n", argv[0]);
        return 2;
    }
    const char *host_ip = argv[1];
    const char *fpga_ip = argv[2];
    int port = atoi(argv[3]);
    double duration_s = atof(argv[4]);
    int n_ch = atoi(argv[5]);

    ring_buf = (uint8_t *)malloc((size_t)RING_SLOTS * FRAME_LEN);
    if (!ring_buf) { perror("malloc"); return 1; }

    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) { perror("socket"); return 1; }
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    int rcvbuf = 64 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &rcvbuf, sizeof(rcvbuf));

    struct sockaddr_in loc;
    memset(&loc, 0, sizeof(loc));
    loc.sin_family = AF_INET;
    loc.sin_port = htons((uint16_t)port);
    inet_pton(AF_INET, host_ip, &loc.sin_addr);
    if (bind(fd, (struct sockaddr *)&loc, sizeof(loc)) < 0) { perror("bind"); return 1; }

    struct sockaddr_in dst;
    memset(&dst, 0, sizeof(dst));
    dst.sin_family = AF_INET;
    dst.sin_port = htons((uint16_t)port);
    inet_pton(AF_INET, fpga_ip, &dst.sin_addr);
    const char *prime = "PRIME_R4";
    sendto(fd, prime, strlen(prime), 0, (struct sockaddr *)&dst, sizeof(dst));

    struct timeval tv = {0, 200000};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    pthread_t wth;
    pthread_create(&wth, NULL, writer_thread, NULL);

    static uint8_t bufs[BATCH][9000];
    static struct iovec iovs[BATCH];
    static struct mmsghdr msgs[BATCH];
    for (int i = 0; i < BATCH; i++) {
        iovs[i].iov_base = bufs[i];
        iovs[i].iov_len = sizeof(bufs[i]);
        memset(&msgs[i], 0, sizeof(msgs[i]));
        msgs[i].msg_hdr.msg_iov = &iovs[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    int no_flush = (argc >= 7) ? atoi(argv[6]) : 0;
    double t_boot = mono_s();
    double t_flush_end = no_flush ? 0.0 : (t_boot + 0.15);
    double t_start = 0.0, t_end = 0.0, t_deadline = 0.0;
    int started = 0, seen_prev = 0;
    uint64_t prev_sidx = 0, cur_sidx = 0;
    int cur_sidx_cnt = 0;
    uint64_t bad_len = 0, good_frames = 0;

    while (1) {
        int n = recvmmsg(fd, msgs, BATCH, MSG_WAITFORONE, NULL);
        double now = mono_s();
        if (n < 0) {
            if (errno == EINTR) continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                if (started && now >= t_deadline) { t_end = now; break; }
                if (!started && now > t_boot + 10.0) { t_start = now; t_end = now; break; }
                continue;
            }
            perror("recvmmsg");
            break;
        }
        int done = 0;
        for (int i = 0; i < n; i++) {
            unsigned int len = msgs[i].msg_len;
            if (len != FRAME_LEN) {
                if (started) bad_len++;
                continue;
            }
            uint64_t sidx = 0;
            memcpy(&sidx, &bufs[i][8], sizeof(sidx)); /* little-endian sample_idx at byte 8..15 */
            if (!started) {
                if (now < t_flush_end) continue;
                if (!seen_prev) {
                    prev_sidx = sidx;
                    seen_prev = 1;
                    continue;
                }
                if (sidx == prev_sidx) continue;
                /* Exact timestamp boundary! */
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
                memcpy(ring_buf + (head & (RING_SLOTS - 1)) * FRAME_LEN, bufs[i], FRAME_LEN);
                atomic_store_explicit(&ring_head, head + 1, memory_order_release);
            }
            good_frames++;
            if (now >= t_deadline && cur_sidx_cnt == n_ch) {
                t_end = now;
                done = 1;
                break;
            }
        }
        if (done) break;
    }
    if (t_end == 0.0) t_end = mono_s();
    atomic_store_explicit(&rx_done, 1, memory_order_release);
    pthread_join(wth, NULL);
    fprintf(stderr, "STATS t_start=%.6f t_end=%.6f good=%llu bad_len=%llu overruns=%llu\n",
            t_start, t_end, (unsigned long long)good_frames,
            (unsigned long long)bad_len, (unsigned long long)ring_overruns);
    close(fd);
    free(ring_buf);
    return 0;
}
