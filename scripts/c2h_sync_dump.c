/*
 * c2h_sync_dump.c - CH4-safe synchronous blocking XDMA C2H raw stream dumper.
 *
 * Strictly synchronous single-shot blocking read() on /dev/xdma0_c2h_0
 * (open with O_RDONLY | O_TRUNC, 4096-aligned 65536 B DMA buffer, mlockall).
 * Uses a pre-allocated userspace RAM buffer (32 MB) so the hot read() loop
 * executes zero disk write() syscalls between consecutive C2H EOP packets,
 * then flushes the complete capture to disk cleanly on SIGTERM/SIGINT/EOF.
 * Uses sigaction with sa_flags = 0 (NO SA_RESTART) so SIGTERM/SIGINT interrupts
 * a blocked read() with EINTR and exits immediately without hanging.
 * Zero Linux asynchronous I/O syscalls.
 *
 * Usage: c2h_sync_dump <c2h_device_or_fifo> <output_bin_path>
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define ALIGN_SZ   4096
#define READ_SZ    65536
#define RAM_BUF_SZ (32U * 1024U * 1024U)

static volatile sig_atomic_t g_stop = 0;

static void on_stop_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

static int write_all(int fd, const uint8_t *buf, size_t len) {
    size_t off = 0;
    while (off < len) {
        ssize_t w = write(fd, buf + off, len - off);
        if (w < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        off += (size_t)w;
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s <c2h_dev> <out_bin>\n", argv[0]);
        return 2;
    }
    const char *dev_path = argv[1];
    const char *out_path = argv[2];

    /* Install SIGTERM / SIGINT handler WITHOUT SA_RESTART so read() returns EINTR immediately. */
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_stop_signal;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    if (sigaction(SIGTERM, &sa, NULL) != 0 || sigaction(SIGINT, &sa, NULL) != 0) {
        perror("sigaction");
        return 1;
    }

    void *raw_buf = NULL;
    if (posix_memalign(&raw_buf, ALIGN_SZ, READ_SZ) != 0 || raw_buf == NULL) {
        fprintf(stderr, "posix_memalign(%d, %d) failed\n", ALIGN_SZ, READ_SZ);
        return 1;
    }
    memset(raw_buf, 0, READ_SZ);

    uint8_t *ram_buf = (uint8_t *)malloc(RAM_BUF_SZ);
    if (!ram_buf) {
        fprintf(stderr, "malloc(%u) failed\n", RAM_BUF_SZ);
        free(raw_buf);
        return 1;
    }
    /* Pre-fault RAM buffer pages before mlockall so zero page faults occur in read() loop. */
    memset(ram_buf, 0, RAM_BUF_SZ);

    if (mlockall(MCL_CURRENT | MCL_FUTURE) != 0) {
        fprintf(stderr, "[c2h_sync_dump] warn: mlockall failed (errno=%d: %s), continuing\n",
                errno, strerror(errno));
    }

    int out_fd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (out_fd < 0) {
        fprintf(stderr, "[c2h_sync_dump] open(%s) failed: %s\n", out_path, strerror(errno));
        free(ram_buf);
        free(raw_buf);
        return 1;
    }

    /* Open C2H device with O_RDONLY | O_TRUNC (enables XDMA eop_flush on c2h char device). */
    int dev_fd = open(dev_path, O_RDONLY | O_TRUNC);
    if (dev_fd < 0) {
        if (errno == EINTR && g_stop) {
            close(out_fd);
            free(ram_buf);
            free(raw_buf);
            return 0;
        }
        fprintf(stderr, "[c2h_sync_dump] open(%s) failed: %s\n", dev_path, strerror(errno));
        close(out_fd);
        free(ram_buf);
        free(raw_buf);
        return 1;
    }

    uint64_t total_bytes = 0;
    uint64_t read_calls = 0;
    size_t ram_used = 0;
    int exit_code = 0;

    while (!g_stop) {
        ssize_t n = read(dev_fd, raw_buf, READ_SZ);
        if (n > 0) {
            read_calls++;
            size_t un = (size_t)n;
            if (ram_used + un > RAM_BUF_SZ) {
                if (write_all(out_fd, ram_buf, ram_used) != 0) {
                    fprintf(stderr, "[c2h_sync_dump] write error: %s\n", strerror(errno));
                    exit_code = 1;
                    break;
                }
                ram_used = 0;
            }
            memcpy(ram_buf + ram_used, raw_buf, un);
            ram_used += un;
            total_bytes += (uint64_t)un;
        } else if (n == 0) {
            break;
        } else {
            if (errno == EINTR) {
                if (g_stop) break;
                continue;
            }
            if (errno == EAGAIN || errno == ETIMEDOUT) {
                if (g_stop) break;
                continue;
            }
            fprintf(stderr, "[c2h_sync_dump] read error: %s (errno=%d)\n", strerror(errno), errno);
            exit_code = 1;
            break;
        }
    }

    close(dev_fd);
    if (ram_used > 0 && exit_code == 0) {
        if (write_all(out_fd, ram_buf, ram_used) != 0) {
            fprintf(stderr, "[c2h_sync_dump] final write error: %s\n", strerror(errno));
            exit_code = 1;
        }
    }
    if (fsync(out_fd) != 0 && errno != EINVAL) {
        /* ignore EINVAL on special files */
    }
    close(out_fd);
    free(ram_buf);
    free(raw_buf);

    fprintf(stderr, "[c2h_sync_dump] done bytes=%" PRIu64 " reads=%" PRIu64 " stop=%d\n",
            total_bytes, read_calls, (int)g_stop);
    return exit_code;
}
