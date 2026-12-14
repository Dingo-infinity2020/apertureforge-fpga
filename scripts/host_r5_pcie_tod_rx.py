#!/usr/bin/env python3
"""Stage A / R5 Host PCIe XDMA C2H Receiver & Strict ICD v1.2 ARRAY_TOD Verifier.

Reads raw 8,032-byte ICD v1.2 ARRAY_TOD frames delivered over 100GbE -> KU5P ->
PCIe Gen3 x8 XDMA AXI-Stream C2H (/dev/xdma0_c2h_0), performs streaming chunk-agnostic
verification with strict three-pillar gating (transport, sync_and_mapping, content + hw_counters).

Stage A2.5 Producer/Consumer Ring-Buffer Architecture:
- Pre-allocates a bounded ring buffer (default 128 x 2 MB = 256 MB flat RAM) so a 30-minute
  continuous capture (~1.157 TB online verification) never grows heap memory or stalls XDMA reads.
- Producer thread reads via os.readv() directly into pre-allocated ring slots.
- Consumer thread runs ArrayTodStreamVerifier online and optionally writes start/mid/end
  raw binary slices (e.g., 3 x 5 s = ~9.64 GB) with SHA-256 digests for offline readback.

Default mode is Stage A single-board (stream 0, RF 0..7, mask 0x00ff, 1,000 pts/ch,
int32 I/Q, 10 kHz/ch = 80,000 pps). Dual-board 16-ch mode is explicit (--mode dual-offline)
and never auto-narrowed from observed packets.

Usage:
  python3 scripts/host_r5_pcie_tod_rx.py --self-test
  python3 scripts/host_r5_pcie_tod_rx.py --self-test-ring
  python3 scripts/host_r5_pcie_tod_rx.py --dev /dev/xdma0_c2h_0 --mode single-a --duration-s 1800 \
      --slice-dir /home/dingjl/apertureforge/build/stage-a3-slices --slice-sec 5.0 \
      --content-mode nonzero_nonfrozen --out reports/stage-a3-30min.json
"""
import argparse
import hashlib
import json
import os
import queue
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from icd_v12_codec import (  # noqa: E402
    ArrayTodExpectation,
    ArrayTodStreamVerifier,
    DEFAULT_FRAME_BYTES,
    DEFAULT_RESONATORS_PER_RF,
    FMT_INT32_IQ,
    HDR_SIZE,
    HDR_STRUCT,
)

FRAME_BYTES = DEFAULT_FRAME_BYTES
HDR_BYTES = HDR_SIZE
N_CHANS_EXPECTED = DEFAULT_RESONATORS_PER_RF
SAMPLE_FMT_INT32_IQ = FMT_INT32_IQ


def parse_header(buf: memoryview):
    """Legacy tuple helper preserved for compatibility."""
    (
        stream_id,
        flags,
        seq_num,
        sample_idx,
        cfg_epoch,
        chan_offset,
        n_chans,
        n_time_steps,
        sample_fmt,
        rf_ch_id,
        pps_sec,
    ) = HDR_STRUCT.unpack_from(buf, 0)
    ok = (
        (flags & 0xF) == 0x3
        and n_chans == N_CHANS_EXPECTED
        and n_time_steps == 1
        and sample_fmt == SAMPLE_FMT_INT32_IQ
        and stream_id <= 1
        and rf_ch_id < 16
    )
    return ok, stream_id, flags, seq_num, sample_idx, cfg_epoch, chan_offset, rf_ch_id, pps_sec


def analyze_chunks(
    chunks: Iterable[bytes],
    *,
    expectation: Optional[ArrayTodExpectation] = None,
    elapsed_s: Optional[float] = None,
    t_start_monotonic: Optional[float] = None,
    t_end_monotonic: Optional[float] = None,
    hw_counters: Optional[Dict[str, Any]] = None,
    require_hw_counters: bool = False,
    max_read_bytes: int = 65536,
) -> Dict[str, Any]:
    """Verify an arbitrary-chunk byte stream against an explicit ArrayTodExpectation."""
    exp = expectation or ArrayTodExpectation.single_board_a()
    verifier = ArrayTodStreamVerifier(exp)
    for chunk in chunks:
        verifier.feed(chunk)
    return verifier.finalize(
        elapsed_s=elapsed_s,
        t_start_monotonic=t_start_monotonic,
        t_end_monotonic=t_end_monotonic,
        hw_counters=hw_counters,
        require_hw_counters=require_hw_counters,
    )


def analyze_buffer(
    raw_bytes: bytes,
    elapsed_s: Optional[float] = None,
    *,
    mode: str = "single_board_a",
    fs_tod_hz: float = 10000.0,
    sample_idx_step: int = 1,
    expected_cfg_epoch: Optional[int] = None,
    check_rate: bool = True,
    rate_tol_rel: float = 0.05,
    min_duration_s: float = 0.0,
    expected_total_frames: Optional[int] = None,
    content_mode: str = "none",
    pattern_validator=None,
    track_rf_ch: int = 0,
    track_res_indices=(0, 500, 999),
    max_tod_samples: int = 4096,
    hw_counters: Optional[Dict[str, Any]] = None,
    require_hw_counters: bool = False,
    t_start_monotonic: Optional[float] = None,
    t_end_monotonic: Optional[float] = None,
) -> Dict[str, Any]:
    """Verify an in-memory buffer with explicit single-board A or dual-board offline expectation."""
    if mode in ("single-a", "single_board_a"):
        exp = ArrayTodExpectation.single_board_a(
            fs_tod_hz=fs_tod_hz,
            sample_idx_step=sample_idx_step,
            expected_cfg_epoch=expected_cfg_epoch,
            check_rate=check_rate,
            rate_tol_rel=rate_tol_rel,
            min_duration_s=min_duration_s,
            expected_total_frames=expected_total_frames,
            content_mode=content_mode,
            pattern_validator=pattern_validator,
            track_rf_ch=track_rf_ch,
            track_res_indices=tuple(track_res_indices),
            max_tod_samples=max_tod_samples,
        )
    elif mode in ("dual-offline", "dual_board_offline"):
        exp = ArrayTodExpectation.dual_board_offline(
            fs_tod_hz=fs_tod_hz,
            sample_idx_step=sample_idx_step,
            expected_cfg_epoch=expected_cfg_epoch,
            check_rate=check_rate,
            rate_tol_rel=rate_tol_rel,
            min_duration_s=min_duration_s,
            expected_total_frames=expected_total_frames,
            content_mode=content_mode,
            pattern_validator=pattern_validator,
            track_rf_ch=track_rf_ch,
            track_res_indices=tuple(track_res_indices),
            max_tod_samples=max_tod_samples,
        )
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    return analyze_chunks(
        [raw_bytes],
        expectation=exp,
        elapsed_s=elapsed_s,
        t_start_monotonic=t_start_monotonic,
        t_end_monotonic=t_end_monotonic,
        hw_counters=hw_counters,
        require_hw_counters=require_hw_counters,
    )


class _SliceRecorder:
    """Records start / mid / end raw slices during long continuous runs."""

    def __init__(
        self,
        slice_dir: Optional[Path],
        slice_bytes: int,
        total_est_bytes: int,
    ):
        self.enabled = slice_dir is not None and slice_bytes > 0
        self.slice_dir = slice_dir
        self.slice_bytes = slice_bytes
        self.windows: List[Tuple[str, int, int]] = []
        self._files: Dict[str, Any] = {}
        self._hashes: Dict[str, Any] = {}
        self._written: Dict[str, int] = {}

        if not self.enabled:
            return
        self.slice_dir.mkdir(parents=True, exist_ok=True)
        # Start slice: [0, slice_bytes)
        self.windows.append(("start", 0, slice_bytes))
        if total_est_bytes >= 3 * slice_bytes:
            mid_start = (total_est_bytes // 2) - (slice_bytes // 2)
            # Align to frame boundary
            mid_start = (mid_start // FRAME_BYTES) * FRAME_BYTES
            end_start = total_est_bytes - slice_bytes
            end_start = (end_start // FRAME_BYTES) * FRAME_BYTES
            self.windows.append(("mid", mid_start, mid_start + slice_bytes))
            self.windows.append(("end", end_start, end_start + slice_bytes))
        for name, _, _ in self.windows:
            p = self.slice_dir / f"slice_{name}.bin"
            self._files[name] = open(p, "wb")
            self._hashes[name] = hashlib.sha256()
            self._written[name] = 0

    def record(self, stream_offset: int, data_mv: memoryview) -> None:
        if not self.enabled:
            return
        end_off = stream_offset + len(data_mv)
        for name, w_start, w_end in self.windows:
            ov_start = max(stream_offset, w_start)
            ov_end = min(end_off, w_end)
            if ov_end > ov_start:
                seg = data_mv[ov_start - stream_offset : ov_end - stream_offset]
                self._files[name].write(seg)
                self._hashes[name].update(seg)
                self._written[name] += len(seg)

    def close(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if not self.enabled:
            return out
        for name, w_start, w_end in self.windows:
            self._files[name].close()
            out[name] = {
                "path": str(self.slice_dir / f"slice_{name}.bin"),
                "window_bytes": [w_start, w_end],
                "written_bytes": self._written[name],
                "sha256": self._hashes[name].hexdigest(),
            }
        return out


def stream_fd_ring_and_verify(
    fd: int,
    exp: ArrayTodExpectation,
    *,
    target_frames: Optional[int] = None,
    duration_s: Optional[float] = None,
    chunk_frames: int = 256,
    ring_slots: int = 128,
    slice_dir: Optional[str] = None,
    slice_sec: float = 0.0,
    hw_counters: Optional[Dict[str, Any]] = None,
    require_hw_counters: bool = False,
    max_read_bytes: int = 65536,
) -> Dict[str, Any]:
    """Producer/consumer bounded-ring-buffer streaming verifier for XDMA fd or pipe fd."""
    if target_frames is None and duration_s is None:
        raise ValueError("Must specify target_frames or duration_s")

    chunk_bytes = chunk_frames * FRAME_BYTES
    target_bytes = target_frames * FRAME_BYTES if target_frames is not None else None

    nominal_pps = exp.fs_tod_hz * len(exp.expected_rf_channels)
    slice_bytes = int(round(slice_sec * nominal_pps)) * FRAME_BYTES if slice_sec > 0 else 0
    if target_bytes is not None:
        total_est_bytes = target_bytes
    else:
        total_est_bytes = int(round((duration_s or 0.0) * nominal_pps)) * FRAME_BYTES

    slots = [bytearray(chunk_bytes) for _ in range(ring_slots)]
    slot_mvs = [memoryview(s) for s in slots]

    free_q: "queue.Queue[int]" = queue.Queue(maxsize=ring_slots)
    filled_q: "queue.Queue[Optional[Tuple[int, int, float]]]" = queue.Queue(maxsize=ring_slots)
    for i in range(ring_slots):
        free_q.put(i)

    verifier = ArrayTodStreamVerifier(exp)
    recorder = _SliceRecorder(Path(slice_dir) if slice_dir else None, slice_bytes, total_est_bytes)

    stats: Dict[str, Any] = {
        "ring_slots": ring_slots,
        "chunk_bytes": chunk_bytes,
        "ring_total_mb": round((ring_slots * chunk_bytes) / (1024 * 1024), 2),
        "n_reads": 0,
        "min_read_bytes": None,
        "max_read_bytes": 0,
        "max_read_gap_us": 0.0,
        "ring_max_occupancy": 0,
        "ring_backpressure_events": 0,
        "ring_overruns": 0,
    }
    gap_reservoir: List[float] = []
    max_reservoir = 8192
    errors: List[str] = []

    t_start_holder = [0.0]
    t_end_holder = [0.0]

    def producer() -> None:
        got = 0
        t_start = 0.0
        t_prev = 0.0
        try:
            while True:
                if target_bytes is not None and got >= target_bytes:
                    break
                if duration_s is not None and t_start > 0.0 and (time.monotonic() - t_start) >= duration_s:
                    break
                try:
                    idx = free_q.get_nowait()
                except queue.Empty:
                    stats["ring_backpressure_events"] += 1
                    try:
                        idx = free_q.get(timeout=2.0)
                    except queue.Empty:
                        stats["ring_overruns"] += 1
                        errors.append("ring_buffer_overrun_consumer_timeout")
                        break

                # Always issue 4 KB page-aligned os.read() <= 64 KB (safe for xdma.ko ST-C2H)
                raw_need = chunk_bytes if target_bytes is None else min(chunk_bytes, target_bytes - got)
                read_sz = min(max_read_bytes, max(4096, ((raw_need + 4095) // 4096) * 4096))
                if target_bytes is not None and raw_need < 4096:
                    read_sz = raw_need  # only for tiny synthetic pipe tail in offline self-test
                if stats["n_reads"] == 0 and fd == sys.stdin.fileno():
                    print("STDIN_READY", file=sys.stderr, flush=True)
                data_chunk = os.read(fd, read_sz)
                t_now = time.monotonic()
                n = len(data_chunk)
                if n <= 0:
                    free_q.put(idx)
                    break
                if n > len(slots[idx]):
                    slots[idx] = bytearray(n)
                    slot_mvs[idx] = memoryview(slots[idx])
                slot_mvs[idx][:n] = data_chunk

                if stats["n_reads"] == 0:
                    t_start = t_now
                    t_start_holder[0] = t_start
                    t_prev = t_now
                stats["n_reads"] += 1
                if stats["min_read_bytes"] is None or n < stats["min_read_bytes"]:
                    stats["min_read_bytes"] = n
                if n > stats["max_read_bytes"]:
                    stats["max_read_bytes"] = n
                gap_us = (t_now - t_prev) * 1e6
                t_prev = t_now
                if gap_us > stats["max_read_gap_us"]:
                    stats["max_read_gap_us"] = gap_us
                if len(gap_reservoir) < max_reservoir:
                    gap_reservoir.append(gap_us)
                elif stats["n_reads"] % 16 == 0:
                    gap_reservoir[stats["n_reads"] % max_reservoir] = gap_us

                filled_q.put((idx, n, t_now))
                occ = filled_q.qsize()
                if occ > stats["ring_max_occupancy"]:
                    stats["ring_max_occupancy"] = occ
                got += n
        except Exception as exc:  # noqa: BLE001
            errors.append(f"producer_exception:{exc}")
        finally:
            t_end_holder[0] = time.monotonic()
            filled_q.put(None)

    def consumer() -> None:
        stream_off = 0
        try:
            while True:
                item = filled_q.get()
                if item is None:
                    break
                idx, n, _t_read = item
                mv = slot_mvs[idx][:n]
                verifier.feed(mv)
                if recorder.enabled:
                    recorder.record(stream_off, mv)
                stream_off += n
                free_q.put(idx)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"consumer_exception:{exc}")

    t_prod = threading.Thread(target=producer, name="xdma-producer", daemon=True)
    t_cons = threading.Thread(target=consumer, name="xdma-consumer", daemon=True)
    t_prod.start()
    t_cons.start()
    t_prod.join()
    t_cons.join()

    slices_info = recorder.close()
    res = verifier.finalize(
        t_start_monotonic=t_start_holder[0],
        t_end_monotonic=t_end_holder[0],
        hw_counters=hw_counters,
        require_hw_counters=require_hw_counters,
    )

    stats["min_read_bytes"] = stats["min_read_bytes"] or 0
    stats["max_read_gap_us"] = round(stats["max_read_gap_us"], 2)
    stats["p99_read_gap_us"] = round(float(np.percentile(gap_reservoir, 99)), 2) if gap_reservoir else 0.0
    res["xdma_read_stats"] = stats
    if slices_info:
        res["raw_slices"] = slices_info
    if stats["ring_overruns"] > 0 or errors:
        res["status"] = "FAIL"
        res["failure_reasons"].extend(errors or [f"ring_overruns={stats['ring_overruns']}"])
    return res


def stream_xdma_and_verify(
    dev_path: str,
    target_frames: Optional[int],
    chunk_frames: int,
    exp: ArrayTodExpectation,
    *,
    duration_s: Optional[float] = None,
    ring_slots: int = 128,
    slice_dir: Optional[str] = None,
    slice_sec: float = 0.0,
    hw_counters: Optional[Dict[str, Any]] = None,
    require_hw_counters: bool = False,
    max_read_bytes: int = 65536,
) -> Dict[str, Any]:
    """Stream directly from XDMA C2H device via bounded ring buffer into ArrayTodStreamVerifier."""
    fd = os.open(dev_path, os.O_RDONLY)
    try:
        return stream_fd_ring_and_verify(
            fd,
            exp,
            target_frames=target_frames,
            duration_s=duration_s,
            chunk_frames=chunk_frames,
            ring_slots=ring_slots,
            slice_dir=slice_dir,
            slice_sec=slice_sec,
            hw_counters=hw_counters,
            require_hw_counters=require_hw_counters,
        )
    finally:
        os.close(fd)


def _synth_stage_a_frames(n_steps: int, seq_start: int = 0xFFFFFFFC) -> bytes:
    rng = np.random.default_rng(42)
    frames = []
    seq = seq_start
    for step in range(n_steps):
        for rf_ch in range(8):
            hdr = HDR_STRUCT.pack(
                0,
                0x0403,
                seq & 0xFFFFFFFF,
                step,
                1,
                rf_ch * 1000,
                1000,
                1,
                SAMPLE_FMT_INT32_IQ,
                rf_ch,
                1000 + (step // 10000),
            )
            seq = (seq + 1) & 0xFFFFFFFF
            iq = np.zeros((1000, 2), dtype="<i4")
            iq[rf_ch, 0] = 10000 + step * 7 + rf_ch * 100
            iq[rf_ch, 1] = -5000 - step * 3
            if rf_ch == 0:
                noise = rng.normal(0.0, 2.0, size=(3, 2))
                for k, idx in enumerate((0, 500, 999)):
                    iq[idx, 0] = int(round(20000.0 + noise[k, 0]))
                    iq[idx, 1] = int(round(noise[k, 1]))
            frames.append(hdr + iq.tobytes())
    return b"".join(frames)


def run_self_test() -> int:
    """Offline Stage A single-board 8-ch (8,000-resonator) functional self-test."""
    n_steps = 128
    raw = _synth_stage_a_frames(n_steps)
    chunks = []
    pos = 0
    sizes = (17, 113, 4096, 13000, 8032, 333, 65536)
    i = 0
    while pos < len(raw):
        sz = sizes[i % len(sizes)]
        chunks.append(raw[pos : pos + sz])
        pos += sz
        i += 1

    t0 = time.monotonic()
    exp = ArrayTodExpectation.single_board_a(
        sample_idx_step=1,
        expected_cfg_epoch=1,
        check_rate=False,
        expected_total_frames=n_steps * 8,
        content_mode="nonzero_nonfrozen",
    )
    res = analyze_chunks(chunks, expectation=exp, t_start_monotonic=t0, t_end_monotonic=time.monotonic())
    assert res["status"] == "PASS", f"Self-test failed: {res}"
    assert res["active_rf_mask"] == "0x00ff"
    assert res["frames_b0"] == 1024 and res["frames_b1"] == 0
    assert res["seq_gaps_b0"] == 0 and res["frames_bad"] == 0
    assert res["complete_timestamps"] == n_steps and res["incomplete_timestamps"] == 0
    assert res["tone_metrics"]["0"]["tod_snr_dbc_hz"] > 100.0
    print("A0_HOST_PCIE_RX_SELF_TEST PASS (single-board 8-ch, wrap + irregular chunking, real monotonic clock)")
    return 0


def run_self_test_ring() -> int:
    """Offline Stage A2.5 producer/consumer ring-buffer + start/mid/end raw slice self-test."""
    n_steps = 300  # 2,400 frames = ~19.28 MB
    raw = _synth_stage_a_frames(n_steps, seq_start=0)
    r_fd, w_fd = os.pipe()

    def writer() -> None:
        mv = memoryview(raw)
        pos = 0
        # Irregular write sizes to exercise OS pipe + ring-buffer chunking
        step_sz = 65536
        try:
            while pos < len(mv):
                n = os.write(w_fd, mv[pos : pos + step_sz])
                pos += n
        finally:
            os.close(w_fd)

    wt = threading.Thread(target=writer, daemon=True)
    wt.start()
    try:
        with tempfile.TemporaryDirectory(prefix="stage_a25_slices_") as tmpdir:
            exp = ArrayTodExpectation.single_board_a(
                sample_idx_step=1,
                expected_cfg_epoch=1,
                check_rate=False,
                expected_total_frames=n_steps * 8,
                content_mode="nonzero_nonfrozen",
            )
            # 0.005 s @ 80,000 pps = 400 frames per slice -> start/mid/end all active for 2,400 frames
            res = stream_fd_ring_and_verify(
                r_fd,
                exp,
                target_frames=n_steps * 8,
                chunk_frames=32,
                ring_slots=16,
                slice_dir=tmpdir,
                slice_sec=0.005,
            )
            assert res["status"] == "PASS", f"Ring self-test failed: {res}"
            assert res["xdma_read_stats"]["ring_overruns"] == 0
            slices = res.get("raw_slices", {})
            assert set(slices.keys()) == {"start", "mid", "end"}, f"Unexpected slices: {slices}"
            for name in ("start", "mid", "end"):
                p = Path(slices[name]["path"])
                data = p.read_bytes()
                assert len(data) == 400 * FRAME_BYTES, f"{name} size mismatch: {len(data)}"
                assert hashlib.sha256(data).hexdigest() == slices[name]["sha256"]
                # Offline readback verification of every saved slice
                s_res = analyze_buffer(
                    data,
                    mode="single-a",
                    sample_idx_step=1,
                    expected_cfg_epoch=1,
                    check_rate=False,
                    expected_total_frames=400,
                    content_mode="nonzero_nonfrozen",
                )
                assert s_res["status"] == "PASS", f"Slice {name} offline readback failed: {s_res}"
            print(
                f"A25_RING_SELF_TEST PASS frames={res['frames_good']} "
                f"ring_max_occ={res['xdma_read_stats']['ring_max_occupancy']}/16 "
                f"overruns=0 slices=start/mid/end(400f_each_readback_PASS)"
            )
    finally:
        os.close(r_fd)
        wt.join()
    return 0



def evaluate_run_summary_strict(
    *,
    n_ch: int,
    duration_s: float,
    stats: Dict[str, Any],
    rx_frames: int,
    verifier_res: Optional[Dict[str, Any]] = None,
    hw_counters: Optional[Dict[str, Any]] = None,
    fs_tod_hz: float = 10000.0,
) -> Tuple[str, List[str]]:
    """Strict Stage A / P3-P4 capture gate.
    Never defaults missing counters/seq_gaps to 0 and never passes short frame counts.
    """
    reasons: List[str] = []
    if int(stats.get("reached_end", -1)) != 1:
        reasons.append(f"reached_end={stats.get('reached_end')}")
    if int(stats.get("timed_out", 1)) != 0:
        reasons.append(f"timed_out={stats.get('timed_out')}")
    if int(stats.get("writer_failed", 1)) != 0:
        reasons.append(f"writer_failed={stats.get('writer_failed')}")
    if int(stats.get("submit_failed", 1)) != 0:
        reasons.append(f"submit_failed={stats.get('submit_failed')}")
    if int(stats.get("bad_len", -1)) != 0:
        reasons.append(f"bad_len={stats.get('bad_len')}")
    if int(stats.get("overruns", -1)) != 0:
        reasons.append(f"overruns={stats.get('overruns')}")

    expected_frames = int(round(n_ch * fs_tod_hz * duration_s))
    if rx_frames != expected_frames:
        reasons.append(f"frame_count_mismatch(got={rx_frames},expected={expected_frames},delta={rx_frames - expected_frames})")

    if verifier_res is None:
        if "seq_gaps" not in stats:
            reasons.append("missing_seq_gaps_and_per_beat_verifier")
    else:
        if verifier_res.get("status") != "PASS":
            reasons.append(f"verifier_status={verifier_res.get('status')}:{verifier_res.get('failure_reasons')}")

    if hw_counters is None:
        reasons.append("hw_counters_unreadable_or_missing")
    else:
        for req_k in ("ku5p_unc_delta", "ku5p_bfcs_delta", "ku5p_br_drop_delta", "t510_fifo_drops_delta", "t510_lock_loss_delta"):
            if req_k not in hw_counters or hw_counters[req_k] is None:
                reasons.append(f"missing_hw_counter:{req_k}")
            elif int(hw_counters[req_k]) != 0:
                reasons.append(f"nonzero_hw_counter:{req_k}={hw_counters[req_k]}")

    if reasons:
        if all(r.startswith(("missing_hw_counter", "hw_counters_unreadable")) for r in reasons):
            return "UNVERIFIED", reasons
        return "FAIL", reasons
    return "PASS", []

def main() -> int:
    ap = argparse.ArgumentParser(description="Stage A / R5 KU5P PCIe XDMA C2H Array TOD Receiver")
    ap.add_argument("--self-test", action="store_true", help="Run offline Stage A 8-ch synthetic verifier")
    ap.add_argument("--self-test-ring", action="store_true", help="Run offline Stage A2.5 ring-buffer + slice self-test")
    ap.add_argument("--mode", choices=["single-a", "dual-offline"], default="single-a", help="Expected board/channel mode")
    ap.add_argument("--n-ch", type=int, default=8, choices=range(1, 9), help="Active RF channels ch0..ch(N-1) for single-a mode (default 8; <8 explicitly flagged as subset)")
    ap.add_argument("--expected-cfg-epoch", type=int, default=None, help="Expected cfg_epoch in ICD v1.2 headers")
    ap.add_argument("--dev", default="/dev/xdma0_c2h_0", help="XDMA C2H character device")
    ap.add_argument("--stdin", action="store_true", help="Read raw ICD v1.2 stream from stdin (e.g. piped from af_xdma_read)")
    ap.add_argument("--frames", type=int, default=0, help="Number of 8,032 B frames to capture (0 = use --duration-s)")
    ap.add_argument("--duration-s", type=float, default=0.0, help="Capture duration in seconds (0 = use --frames)")
    ap.add_argument("--chunk-frames", type=int, default=16, help="Frames per read() syscall (~128 KB default, safely below 256 KB XDMA ST-C2H ring)")
    ap.add_argument("--ring-slots", type=int, default=2048, help="Pre-allocated ring-buffer slots (~263 MB default at 16 frames/slot)")
    ap.add_argument("--slice-dir", default="", help="Optional directory for start/mid/end raw binary slices")
    ap.add_argument("--slice-sec", type=float, default=0.0, help="Duration of each raw slice in seconds (e.g. 5.0)")
    ap.add_argument("--track-rf-ch", type=int, default=0, help="RF channel to compute tone SNR on")
    ap.add_argument("--min-duration-s", type=float, default=0.0, help="Minimum required monotonic duration (s)")
    ap.add_argument("--content-mode", choices=["none", "nonzero_nonfrozen"], default="nonzero_nonfrozen")
    ap.add_argument("--require-hw-counters", action="store_true", help="Fail/UNVERIFIED if hw_counters JSON is absent or unreadable")
    ap.add_argument("--hw-counters-json", default="", help="Optional JSON file containing hardware counter deltas")
    ap.add_argument("--out", default="", help="Optional JSON report path")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()
    if args.self_test_ring:
        return run_self_test_ring()

    duration_s = args.duration_s if args.duration_s > 0 else None
    if args.frames > 0:
        target_frames = args.frames
        expected_total_frames = args.frames
    elif duration_s is not None:
        target_frames = None
        expected_total_frames = int(round(duration_s * 10000.0 * (args.n_ch if args.mode == "single-a" else 16)))
    else:
        target_frames = 80000
        expected_total_frames = 80000

    if args.mode == "single-a":
        exp = ArrayTodExpectation(
            expected_stream_ids=(0,),
            expected_rf_channels=tuple(range(args.n_ch)),
            sample_idx_step=1,
            expected_cfg_epoch=args.expected_cfg_epoch,
            expected_total_frames=expected_total_frames,
            min_duration_s=args.min_duration_s,
            content_mode=args.content_mode,
            track_rf_ch=args.track_rf_ch,
        )
    else:
        exp = ArrayTodExpectation.dual_board_offline(
            expected_total_frames=expected_total_frames,
            min_duration_s=args.min_duration_s,
            content_mode=args.content_mode,
            track_rf_ch=args.track_rf_ch,
        )

    hw_counters = None
    if args.hw_counters_json:
        hw_counters = json.loads(Path(args.hw_counters_json).read_text(encoding="utf-8"))
    if args.stdin:
        res = stream_fd_ring_and_verify(
            sys.stdin.fileno(),
            exp,
            target_frames=target_frames,
            duration_s=duration_s,
            chunk_frames=args.chunk_frames,
            ring_slots=args.ring_slots,
            slice_dir=args.slice_dir or None,
            slice_sec=args.slice_sec,
            hw_counters=hw_counters,
            require_hw_counters=args.require_hw_counters,
            max_read_bytes=max(65536, args.chunk_frames * FRAME_BYTES),
        )
    else:
        res = stream_xdma_and_verify(
            args.dev,
            target_frames,
            args.chunk_frames,
            exp,
            duration_s=duration_s,
            ring_slots=args.ring_slots,
            slice_dir=args.slice_dir or None,
            slice_sec=args.slice_sec,
            hw_counters=hw_counters,
            require_hw_counters=args.require_hw_counters,
        )
    print(json.dumps(res, indent=2))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, indent=2) + "\n")
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
