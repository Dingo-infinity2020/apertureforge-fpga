#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define FRAME_LEN 8032
#define READ_SZ   65536  /* 16 x 4 KB page-aligned, safely < 256 KB XDMA ST-C2H ring */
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
            struct timespec ts = {0, 100000};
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
    if (argc < 4) {
        fprintf(stderr, "Usage: %s <dev> <duration_s> <n_ch>\n", argv[0]);
        return 2;
    }
    const char *dev = argv[1];
    double duration_s = atof(argv[2]);
    int n_ch = atoi(argv[3]);

    ring_buf = (uint8_t *)malloc((size_t)RING_SLOTS * FRAME_LEN);
    uint8_t *rdbuf = (uint8_t *)aligned_alloc(4096, READ_SZ);
    if (!ring_buf || !rdbuf) { perror("alloc"); return 1; }

    int fd = open(dev, O_RDONLY);
    if (fd < 0) { perror("open"); return 1; }

    pthread_t wth;
    pthread_create(&wth, NULL, writer_thread, NULL);

    double t_flush_end = mono_s() + 0.15;
    double t_start = 0.0, t_end = 0.0, t_deadline = 0.0;
    int started = 0, seen_prev = 0;
    uint64_t prev_sidx = 0, cur_sidx = 0;
    int cur_sidx_cnt = 0;
    uint64_t bad_len = 0, good_frames = 0, n_reads = 0;

    while (1) {
        ssize_t n = read(fd, rdbuf, READ_SZ);
        double now = mono_s();
        if (n <= 0) {
            if (n < 0 && errno == EINTR) continue;
            perror("read");
            break;
        }
        n_reads++;
        if (n != FRAME_LEN) {
            if (started) bad_len++;
            continue;
        }
        uint64_t sidx = 0;
        memcpy(&sidx, &rdbuf[8], sizeof(sidx));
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
            memcpy(ring_buf + (head & (RING_SLOTS - 1)) * FRAME_LEN, rdbuf, FRAME_LEN);
            atomic_store_explicit(&ring_head, head + 1, memory_order_release);
        }
        good_frames++;
        if (now >= t_deadline && cur_sidx_cnt == n_ch) {
            t_end = now;
            break;
        }
    }
    if (t_end == 0.0) t_end = mono_s();
    atomic_store_explicit(&rx_done, 1, memory_order_release);
    pthread_join(wth, NULL);
    fprintf(stderr, "STATS t_start=%.6f t_end=%.6f good=%llu reads=%llu bad_len=%llu overruns=%llu\n",
            t_start, t_end, (unsigned long long)good_frames, (unsigned long long)n_reads,
            (unsigned long long)bad_len, (unsigned long long)ring_overruns);
    close(fd);
    free(rdbuf);
    free(ring_buf);
    return 0;
}
