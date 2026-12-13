#!/usr/bin/env python3
"""Offline mock regression suite for scripts/af_xdma_read.c (zero hardware required).

Covers all Codex review failure modes:
  1. regular_file_rejected (must fail rc=2 and never truncate a regular file)
  2. zero_data_timeout     (io_getevents returns 0 -> must exit non-zero, timed_out=1)
  3. partial_submit_fail   (63/64 then -EAGAIN -> must exit non-zero, qdepth=63, no hang)
  4. partial_submit_recover(63/64 then 1/1 -> recovers, exact frames, rc=0)
  5. normal_full_load      (exact sample_idx windowing, READY emitted, rc=0)
  6. out_of_order_complete (reversed AIO completion order -> FIFO output preserved, rc=0)
  7. writer_epipe_fail     (closed stdout pipe -> writer_failed=1, clean drain, rc=1)
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

FRAME_LEN = 8032

MOCK_C = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/aio_abi.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#define FRAME_LEN 8032
#define BATCH_FRAMES 16
#define MAX_Q 128

static struct {
    int used;
    uint64_t data;
    uint8_t *buf;
    size_t len;
} q[MAX_Q];
static int q_head = 0, q_tail = 0, q_cnt = 0;
static uint32_t seq_gen = 0;
static uint64_t sidx_gen = 0;
static int ch_gen = 0;
static int n_ch_cfg = 2;
static int init_submit_done = 0;
static int mode_timeout = 0;
static int mode_partial_fail = 0;
static int mode_partial_recover = 0;
static int mode_ooo = 0;
static int mock_fd = 777;

static void init_env(void) {
    static int inited = 0;
    if (inited) return;
    inited = 1;
    const char *m = getenv("AF_MOCK_MODE");
    if (m) {
        if (strcmp(m, "timeout") == 0) mode_timeout = 1;
        else if (strcmp(m, "partial_fail") == 0) mode_partial_fail = 1;
        else if (strcmp(m, "partial_recover") == 0) mode_partial_recover = 1;
        else if (strcmp(m, "ooo") == 0) mode_ooo = 1;
    }
    const char *nc = getenv("AF_MOCK_NCH");
    if (nc) n_ch_cfg = atoi(nc);
}

static void fill_batch(uint8_t *buf) {
    for (int f = 0; f < BATCH_FRAMES; f++) {
        uint8_t *p = buf + f * FRAME_LEN;
        memset(p, 0, 32);
        uint16_t stream_id = 0, flags = 0x0003, n_chans = 1000, n_ts = 1, fmt = 2;
        uint16_t rf_ch = (uint16_t)ch_gen;
        uint32_t seq = seq_gen++;
        uint64_t sidx = sidx_gen;
        memcpy(p + 0, &stream_id, 2);
        memcpy(p + 2, &flags, 2);
        memcpy(p + 4, &seq, 4);
        memcpy(p + 8, &sidx, 8);
        memcpy(p + 20, &n_chans, 2);
        memcpy(p + 22, &n_ts, 2);
        memcpy(p + 24, &fmt, 2);
        memcpy(p + 26, &rf_ch, 2);
        if (++ch_gen >= n_ch_cfg) {
            ch_gen = 0;
            sidx_gen++;
        }
    }
}

int stat(const char *path, struct stat *st) {
    init_env();
    if (strcmp(path, "/dev/af_mock_xdma") == 0) {
        memset(st, 0, sizeof(*st));
        st->st_mode = S_IFCHR | 0666;
        return 0;
    }
    int (*real_stat)(const char *, struct stat *) = dlsym(RTLD_NEXT, "stat");
    return real_stat(path, st);
}

int fstat(int fd, struct stat *st) {
    init_env();
    if (fd == mock_fd) {
        memset(st, 0, sizeof(*st));
        st->st_mode = S_IFCHR | 0666;
        return 0;
    }
    int (*real_fstat)(int, struct stat *) = dlsym(RTLD_NEXT, "fstat");
    return real_fstat(fd, st);
}

int open(const char *path, int flags, ...) {
    init_env();
    if (strcmp(path, "/dev/af_mock_xdma") == 0) return mock_fd;
    mode_t mode = 0;
    if (flags & O_CREAT) {
        va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap);
    }
    int (*real_open)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
    return real_open(path, flags, mode);
}

int close(int fd) {
    if (fd == mock_fd) return 0;
    int (*real_close)(int) = dlsym(RTLD_NEXT, "close");
    return real_close(fd);
}

long syscall(long num, ...) {
    init_env();
    va_list ap;
    va_start(ap, num);
    if (num == __NR_io_setup) {
        unsigned nr = va_arg(ap, unsigned); (void)nr;
        aio_context_t *ctxp = va_arg(ap, aio_context_t *);
        va_end(ap);
        *ctxp = (aio_context_t)0x1234;
        return 0;
    }
    if (num == __NR_io_destroy) {
        va_end(ap);
        return 0;
    }
    if (num == __NR_io_submit) {
        aio_context_t ctx = va_arg(ap, aio_context_t); (void)ctx;
        long nr = va_arg(ap, long);
        struct iocb **ptrs = va_arg(ap, struct iocb **);
        va_end(ap);
        if (mode_partial_fail) {
            if (!init_submit_done && nr > 1) {
                init_submit_done = 1;
                long accept = nr - 1;
                for (long i = 0; i < accept; i++) {
                    q[q_tail].used = 1;
                    q[q_tail].data = ptrs[i]->aio_data;
                    q[q_tail].buf = (uint8_t *)(uintptr_t)ptrs[i]->aio_buf;
                    q[q_tail].len = ptrs[i]->aio_nbytes;
                    q_tail = (q_tail + 1) % MAX_Q;
                    q_cnt++;
                }
                return accept;
            }
            errno = EAGAIN;
            return -1;
        }
        long accept = nr;
        if (mode_partial_recover && !init_submit_done && nr > 1) {
            init_submit_done = 1;
            accept = nr - 1;
        }
        for (long i = 0; i < accept; i++) {
            q[q_tail].used = 1;
            q[q_tail].data = ptrs[i]->aio_data;
            q[q_tail].buf = (uint8_t *)(uintptr_t)ptrs[i]->aio_buf;
            q[q_tail].len = ptrs[i]->aio_nbytes;
            q_tail = (q_tail + 1) % MAX_Q;
            q_cnt++;
        }
        return accept;
    }
    if (num == __NR_io_getevents) {
        aio_context_t ctx = va_arg(ap, aio_context_t); (void)ctx;
        long min_nr = va_arg(ap, long); (void)min_nr;
        long max_nr = va_arg(ap, long);
        struct io_event *ev = va_arg(ap, struct io_event *);
        va_end(ap);
        if (mode_timeout) return 0;
        if (q_cnt == 0) return 0;
        long take = q_cnt < 4 ? q_cnt : 4;
        if (take > max_nr) take = max_nr;
        /* Fill in FIFO order first so frame seq matches submission order */
        struct io_event tmp[8];
        for (long i = 0; i < take; i++) {
            fill_batch(q[q_head].buf);
            tmp[i].data = q[q_head].data;
            tmp[i].res = BATCH_FRAMES * FRAME_LEN;
            q[q_head].used = 0;
            q_head = (q_head + 1) % MAX_Q;
            q_cnt--;
        }
        if (mode_ooo && take > 1) {
            for (long i = 0; i < take; i++) ev[i] = tmp[take - 1 - i];
        } else {
            for (long i = 0; i < take; i++) ev[i] = tmp[i];
        }
        /* Pace slightly so 0.25s flush passes quickly in test */
        usleep(1000);
        return take;
    }
    long a1 = va_arg(ap, long), a2 = va_arg(ap, long), a3 = va_arg(ap, long);
    long a4 = va_arg(ap, long), a5 = va_arg(ap, long), a6 = va_arg(ap, long);
    va_end(ap);
    long (*real_syscall)(long, ...) = dlsym(RTLD_NEXT, "syscall");
    return real_syscall(num, a1, a2, a3, a4, a5, a6);
}
"""


def parse_stats(stderr_s: str):
    m = re.search(r"STATS\s+(.*)", stderr_s)
    if not m:
        return {}
    out = {}
    for kv in m.group(1).split():
        k, v = kv.split("=", 1)
        out[k] = float(v) if "." in v else int(v)
    return out


def main() -> int:
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bin_path = os.path.join(repo, "scripts", "af_xdma_read")
    tmp = tempfile.mkdtemp(prefix="af_xdma_mock_")
    try:
        src = os.path.join(tmp, "mock.c")
        so = os.path.join(tmp, "mock.so")
        with open(src, "w") as f:
            f.write(MOCK_C)
        subprocess.check_call(["gcc", "-shared", "-fPIC", "-O2", src, "-ldl", "-o", so])

        # 1. Regular file rejection (no LD_PRELOAD, real stat)
        reg = os.path.join(tmp, "do_not_truncate.txt")
        with open(reg, "wb") as f:
            f.write(b"KEEP_ME_INTACT")
        p = subprocess.run([bin_path, reg, "0.05", "2"], capture_output=True, text=True, timeout=10)
        assert p.returncode == 2, f"Case 1 expected rc=2, got {p.returncode}"
        assert open(reg, "rb").read() == b"KEEP_ME_INTACT", "Case 1 truncated regular file!"
        print("[PASS] 1/7 regular_file_rejected (rc=2, file untouched)")

        # 2. Zero-data timeout -> must exit non-zero
        env = dict(os.environ, LD_PRELOAD=so, AF_MOCK_MODE="timeout", AF_MOCK_NCH="2")
        p = subprocess.run([bin_path, "/dev/af_mock_xdma", "0.05", "2"], env=env, capture_output=True, text=True, timeout=10)
        st = parse_stats(p.stderr)
        assert p.returncode != 0 and st.get("timed_out") == 1 and st.get("reached_end") == 0, f"Case 2 fail: rc={p.returncode} st={st}"
        print(f"[PASS] 2/7 zero_data_timeout (rc={p.returncode}, timed_out={st['timed_out']})")

        # 3. Unrecovered partial io_submit (63/64 then EAGAIN) -> non-zero, qdepth=63, no hang
        env = dict(os.environ, LD_PRELOAD=so, AF_MOCK_MODE="partial_fail", AF_MOCK_NCH="2")
        p = subprocess.run([bin_path, "/dev/af_mock_xdma", "0.05", "2"], env=env, capture_output=True, text=True, timeout=10)
        st = parse_stats(p.stderr)
        assert p.returncode != 0 and st.get("submit_failed") == 1 and st.get("qdepth") == 63, f"Case 3 fail: rc={p.returncode} st={st}"
        print(f"[PASS] 3/7 partial_submit_fail (rc={p.returncode}, qdepth={st['qdepth']}, submit_failed=1)")

        # 4. Recovered partial io_submit (63/64 then 1/1) -> rc=0, exact frames
        env = dict(os.environ, LD_PRELOAD=so, AF_MOCK_MODE="partial_recover", AF_MOCK_NCH="2")
        p = subprocess.run([bin_path, "/dev/af_mock_xdma", "0.05", "2"], env=env, capture_output=True, timeout=15)
        err = p.stderr.decode()
        st = parse_stats(err)
        assert p.returncode == 0 and st.get("partial_submits", 0) >= 1 and st.get("good") == 1000, f"Case 4 fail: rc={p.returncode} st={st}"
        assert "READY qdepth=64" in err
        print(f"[PASS] 4/7 partial_submit_recover (rc=0, good={st['good']}, partial_submits={st['partial_submits']})")

        # 5. Normal full-load capture (2 ch x 0.05 s @ 10 kHz = 500 epochs = 1000 frames)
        env = dict(os.environ, LD_PRELOAD=so, AF_MOCK_MODE="normal", AF_MOCK_NCH="2")
        p = subprocess.run([bin_path, "/dev/af_mock_xdma", "0.05", "2"], env=env, capture_output=True, timeout=15)
        err = p.stderr.decode()
        st = parse_stats(err)
        assert p.returncode == 0 and st.get("good") == 1000 and st.get("reached_end") == 1, f"Case 5 fail: rc={p.returncode} st={st}"
        assert len(p.stdout) == 1000 * FRAME_LEN
        print(f"[PASS] 5/7 normal_full_load (rc=0, good={st['good']}, bytes={len(p.stdout)})")

        # 6. Out-of-order AIO completion -> strict FIFO seq ordering preserved
        env = dict(os.environ, LD_PRELOAD=so, AF_MOCK_MODE="ooo", AF_MOCK_NCH="2")
        p = subprocess.run([bin_path, "/dev/af_mock_xdma", "0.05", "2"], env=env, capture_output=True, timeout=15)
        err = p.stderr.decode()
        st = parse_stats(err)
        assert p.returncode == 0 and len(p.stdout) == 1000 * FRAME_LEN, f"Case 6 fail: rc={p.returncode} len={len(p.stdout)}"
        seqs = [struct.unpack_from("<I", p.stdout, i * FRAME_LEN + 4)[0] for i in range(1000)]
        assert all(seqs[i + 1] == seqs[i] + 1 for i in range(999)), "Case 6 out-of-order seq detected!"
        print(f"[PASS] 6/7 out_of_order_complete (rc=0, 1000 frames strictly monotonic seq {seqs[0]}..{seqs[-1]})")

        # 7. Writer EPIPE failure -> writer_failed=1, non-zero exit, clean drain
        env = dict(os.environ, LD_PRELOAD=so, AF_MOCK_MODE="normal", AF_MOCK_NCH="2")
        proc = subprocess.Popen([bin_path, "/dev/af_mock_xdma", "0.2", "2"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        proc.stdout.close()
        _, err_b = proc.communicate(timeout=15)
        st = parse_stats(err_b.decode())
        assert proc.returncode != 0 and st.get("writer_failed") == 1, f"Case 7 fail: rc={proc.returncode} st={st}"
        print(f"[PASS] 7/7 writer_epipe_fail (rc={proc.returncode}, writer_failed=1)")

        print("ALL_7_MOCK_TESTS_PASS")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
