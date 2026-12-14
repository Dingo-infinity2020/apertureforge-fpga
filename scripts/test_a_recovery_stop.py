#!/usr/bin/env python3
"""Fault-injection & safe-stop regression suite for scripts/af_xdma_read.c (A-Recovery STOP)."""
from __future__ import annotations

import json
import os
import re
import signal
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIM_BIN = Path("/tmp/af_xdma_read_sim")
FRAME_LEN = 8032
PAYLOAD_BYTES = 8000


def make_frame(seq: int, sidx: int, ch: int, n_ch: int) -> bytes:
    # Minimal valid ICD v1.2 8032-byte frame: magic(4B), seq(4B), sidx(8B), ch_id(1B)...
    hdr = bytearray(32)
    struct.pack_into("<IIQBBH", hdr, 0, 0x41463132, seq & 0xFFFFFFFF, sidx, ch & 0xFF, n_ch & 0xFF, 0)
    return bytes(hdr) + (b"\x55" * PAYLOAD_BYTES)


def parse_stats(stderr_text: str) -> dict[str, object]:
    stats: dict[str, object] = {}
    m = re.search(r"STATS\s+(.*)", stderr_text)
    if not m:
        return stats
    for tok in m.group(1).strip().split():
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        if re.fullmatch(r"-?\d+", v):
            stats[k] = int(v)
        elif re.fullmatch(r"-?\d+\.\d+", v):
            stats[k] = float(v)
        else:
            stats[k] = v
    return stats


def fifo_producer(
    fifo_path: str,
    n_ch: int,
    max_chunks: int | None,
    hold_open_s: float = 0.0,
    chunk_frames: int = 4,
    stop_evt: threading.Event | None = None,
) -> None:
    fd = os.open(fifo_path, os.O_WRONLY)
    try:
        seq = 0
        sidx = 0
        ch = 0
        chunks = 0
        while True:
            if stop_evt is not None and stop_evt.is_set():
                break
            if max_chunks is not None and chunks >= max_chunks:
                break
            buf = bytearray()
            for _ in range(chunk_frames):
                buf.extend(make_frame(seq, sidx, ch, n_ch))
                seq += 1
                ch += 1
                if ch >= n_ch:
                    ch = 0
                    sidx += 1
            try:
                os.write(fd, bytes(buf))
            except BrokenPipeError:
                break
            chunks += 1
            if max_chunks is None:
                time.sleep(0.001)
        if hold_open_s > 0:
            t0 = time.monotonic()
            while time.monotonic() - t0 < hold_open_s:
                if stop_evt is not None and stop_evt.is_set():
                    break
                time.sleep(0.05)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def run_case(name: str, fn) -> dict[str, object]:
    t0 = time.monotonic()
    res = fn()
    res["name"] = name
    res["wall_s"] = round(time.monotonic() - t0, 3)
    return res


def case_normal_drain() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        fifo = os.path.join(td, "xdma_c2h")
        os.mkfifo(fifo)
        stop_evt = threading.Event()
        # 2 ch * 0.2 s * 10000 Hz = 4000 frames -> 1000 chunks of 4 frames, feed continuously
        prod = threading.Thread(target=fifo_producer, args=(fifo, 2, None, 0.0, 4, stop_evt), daemon=True)
        prod.start()
        env = os.environ.copy()
        env["AF_MOCK_MODE"] = "normal"
        p = subprocess.Popen(
            [str(SIM_BIN), fifo, "0.2", "2", "10000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
        )
        _, stderr = p.communicate(timeout=10)
        stop_evt.set()
        prod.join(timeout=2)
        st = parse_stats(stderr)
        ok = (
            p.returncode == 0
            and st.get("reached_end") == 1
            and st.get("inflight_at_exit") == 0
            and st.get("io_destroyed") == 1
            and st.get("timed_out") == 0
        )
        return {"passed": ok, "rc": p.returncode, "stats": st}


def case_upstream_stall_timeout() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        fifo = os.path.join(td, "xdma_c2h")
        os.mkfifo(fifo)
        stop_evt = threading.Event()
        # Send only 16 chunks (64 frames < 4000), then hold FIFO open silently for 10 s
        prod = threading.Thread(target=fifo_producer, args=(fifo, 2, 16, 10.0, 4, stop_evt), daemon=True)
        prod.start()
        env = os.environ.copy()
        env["AF_MOCK_MODE"] = "normal"
        p = subprocess.Popen(
            [str(SIM_BIN), fifo, "1.0", "2", "10000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
        )
        _, stderr = p.communicate(timeout=12)
        stop_evt.set()
        prod.join(timeout=2)
        st = parse_stats(stderr)
        ok = (
            p.returncode != 0
            and st.get("timed_out") == 1
            and st.get("stop_reason") == "upstream_timeout"
        )
        return {"passed": ok, "rc": p.returncode, "stats": st}


def case_blocked_read_sigterm() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        fifo = os.path.join(td, "xdma_c2h")
        os.mkfifo(fifo)
        stop_evt = threading.Event()
        # 0 chunks, hold open silently so reader blocks in io_getevents
        prod = threading.Thread(target=fifo_producer, args=(fifo, 2, 0, 10.0, 16, stop_evt), daemon=True)
        prod.start()
        env = os.environ.copy()
        env["AF_MOCK_MODE"] = "normal"
        p = subprocess.Popen(
            [str(SIM_BIN), fifo, "5.0", "2", "10000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
        )
        time.sleep(0.5)
        t_sig = time.monotonic()
        p.send_signal(signal.SIGTERM)
        _, stderr = p.communicate(timeout=5)
        stop_latency_s = round(time.monotonic() - t_sig, 3)
        stop_evt.set()
        prod.join(timeout=2)
        st = parse_stats(stderr)
        ok = (
            p.returncode != 0
            and st.get("signaled") == 1
            and st.get("stop_reason") == "signal"
            and stop_latency_s <= 2.2
        )
        return {"passed": ok, "rc": p.returncode, "stop_latency_s": stop_latency_s, "stats": st}


def case_hang_inflight_aio() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        fifo = os.path.join(td, "xdma_c2h")
        os.mkfifo(fifo)
        stop_evt = threading.Event()
        prod = threading.Thread(target=fifo_producer, args=(fifo, 2, 8, 10.0, 4, stop_evt), daemon=True)
        prod.start()
        env = os.environ.copy()
        env["AF_MOCK_MODE"] = "hang_inflight"
        env["AF_MOCK_STALL_AFTER"] = "2"
        p = subprocess.Popen(
            [str(SIM_BIN), fifo, "5.0", "2", "10000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
        )
        time.sleep(0.6)
        t_sig = time.monotonic()
        p.send_signal(signal.SIGTERM)
        _, stderr = p.communicate(timeout=5)
        stop_latency_s = round(time.monotonic() - t_sig, 3)
        stop_evt.set()
        prod.join(timeout=2)
        st = parse_stats(stderr)
        ok = (
            p.returncode != 0
            and int(st.get("inflight_at_exit", 0)) > 0
            and st.get("io_destroyed") == 0
            and stop_latency_s <= 2.2
        )
        return {"passed": ok, "rc": p.returncode, "stop_latency_s": stop_latency_s, "stats": st}


def case_downstream_sigpipe() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        fifo = os.path.join(td, "xdma_c2h")
        os.mkfifo(fifo)
        stop_evt = threading.Event()
        prod = threading.Thread(target=fifo_producer, args=(fifo, 2, None, 0.0, 4, stop_evt), daemon=True)
        prod.start()
        env = os.environ.copy()
        env["AF_MOCK_MODE"] = "normal"
        p = subprocess.Popen(
            [str(SIM_BIN), fifo, "5.0", "2", "10000"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        # Read 16 KB from stdout and immediately close pipe to trigger EPIPE in writer thread
        assert p.stdout is not None
        _ = p.stdout.read(16384)
        p.stdout.close()
        _, stderr_b = p.communicate(timeout=6)
        stderr = stderr_b.decode("utf-8", errors="replace")
        stop_evt.set()
        prod.join(timeout=2)
        st = parse_stats(stderr)
        ok = (
            p.returncode != 0
            and st.get("writer_failed") == 1
            and st.get("stop_reason") == "writer_failed"
        )
        return {"passed": ok, "rc": p.returncode, "stats": st}


def main() -> int:
    if not SIM_BIN.exists():
        raise SystemExit(f"Missing {SIM_BIN}; compile with -DAF_TEST_MOCK_AIO first")
    cases = [
        run_case("normal_drain", case_normal_drain),
        run_case("upstream_stall_timeout", case_upstream_stall_timeout),
        run_case("blocked_read_sigterm", case_blocked_read_sigterm),
        run_case("hang_inflight_aio_ownership", case_hang_inflight_aio),
        run_case("downstream_sigpipe_writer_fail", case_downstream_sigpipe),
    ]
    n_pass = sum(1 for c in cases if c["passed"])
    summary = {
        "suite": "a-recovery-stop-20261214",
        "total": len(cases),
        "passed": n_pass,
        "failed": len(cases) - n_pass,
        "cases": cases,
    }
    out_json = ROOT / "reports" / "a-recovery-stop-20261214.json"
    out_md = ROOT / "reports" / "a-recovery-stop-20261214.md"
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        "# A 恢复 STOP 故障注入与安全停机报告（2026-12-14）",
        "",
        "- 验证层级：`SIM / OFFLINE`（`AF_TEST_MOCK_AIO` FIFO 异步 I/O 模拟器 + `scripts/af_xdma_read.c`）",
        f"- 结论：`{'PASS' if n_pass == len(cases) else 'FAIL'}`（`{n_pass}/{len(cases)}`）",
        "- 覆盖机制：`SIGTERM/SIGINT` 信号处理、200 ms `io_getevents` 有界轮询、5.0 s 上游断流超时、1.5 s 有界排空、`inflight > 0` 跳过 `sys_io_destroy` 与 `free(slot_buf)` 防止 UAF / `xdma` `D` 态卡死、下游 `SIGPIPE` 检测。",
        "",
        "| 用例 | 结果 | 退出码 | stop_reason | inflight_at_exit | io_destroyed | drain_ms / stop_latency_s |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in cases:
        st = c["stats"]
        lat = c.get("stop_latency_s", st.get("drain_ms", "-"))
        lines.append(
            f"| `{c['name']}` | {'PASS' if c['passed'] else 'FAIL'} | {c['rc']} | "
            f"`{st.get('stop_reason', '-')}` | {st.get('inflight_at_exit', '-')} | "
            f"{st.get('io_destroyed', '-')} | {lat} |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"STOP_SUITE: {n_pass}/{len(cases)} PASS")
    for c in cases:
        print(f"  - {c['name']}: {'PASS' if c['passed'] else 'FAIL'} rc={c['rc']} stats={c['stats']}")
    return 0 if n_pass == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
