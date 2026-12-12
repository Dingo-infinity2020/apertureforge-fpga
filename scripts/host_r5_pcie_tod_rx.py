#!/usr/bin/env python3
"""Stage R5 Host PCIe XDMA C2H Receiver & Dual-Board 16,000-Ch ICD v1.2 ARRAY_TOD Verifier.

Reads raw 8,032-byte ICD v1.2 ARRAY_TOD frames delivered over 100GbE -> KU5P (AF000014) ->
PCIe Gen3 x8 XDMA AXI-Stream C2H (/dev/xdma0_c2h_0), verifies per-board sequence continuity,
active RF channel coverage (0..15 across 2x T510 boards), throughput (pps / Gbps), and per-tone
carrier magnitude & PSD SNR (dBc/Hz).

Usage:
  python3 scripts/host_r5_pcie_tod_rx.py --self-test
  python3 scripts/host_r5_pcie_tod_rx.py --dev /dev/xdma0_c2h_0 --frames 80000 --out reports/r5-pcie-tod.json
"""
import argparse
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import numpy as np

FRAME_BYTES = 8032
HDR_BYTES = 32
N_CHANS_EXPECTED = 1000
SAMPLE_FMT_INT32_IQ = 2
HDR_STRUCT = struct.Struct("<HHIQHHHHHHI")
assert HDR_STRUCT.size == HDR_BYTES


def parse_header(buf: memoryview):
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
        (flags & 0x3) == 0x3
        and n_chans == N_CHANS_EXPECTED
        and n_time_steps == 1
        and sample_fmt == SAMPLE_FMT_INT32_IQ
        and stream_id <= 1
        and rf_ch_id < 16
    )
    return ok, stream_id, flags, seq_num, sample_idx, cfg_epoch, chan_offset, rf_ch_id, pps_sec


def find_frame_sync(data: bytes) -> int:
    """Locate the first valid 8,032-byte frame boundary (aligned to 32-byte XDMA beat)."""
    mv = memoryview(data)
    limit = min(len(data) - FRAME_BYTES, FRAME_BYTES * 2)
    for off in range(0, max(0, limit), 32):
        ok0 = parse_header(mv[off : off + HDR_BYTES])[0]
        if ok0 and off + FRAME_BYTES + HDR_BYTES <= len(data):
            ok1 = parse_header(mv[off + FRAME_BYTES : off + FRAME_BYTES + HDR_BYTES])[0]
            if ok1:
                return off
        elif ok0 and off + FRAME_BYTES == len(data):
            return off
    return -1


def analyze_buffer(
    raw_bytes: bytes,
    elapsed_s: float,
    fs_tod_hz: float = 10000.0,
    track_rf_ch: int = 0,
    track_res_indices=(0, 500, 999),
    max_tod_samples: int = 4096,
):
    sync_off = find_frame_sync(raw_bytes)
    if sync_off < 0:
        return {
            "status": "FAIL",
            "reason": "no_valid_icd_v12_sync",
            "bytes_read": len(raw_bytes),
        }

    mv = memoryview(raw_bytes)[sync_off:]
    n_frames = len(mv) // FRAME_BYTES

    frames_per_board = [0, 0]
    seq_gaps_per_board = [0, 0]
    last_seq = [None, None]
    rf_ch_counts = [0] * 16
    bad_frames = 0
    active_rf_mask = 0
    last_pps_sec = 0

    tracked_iq = {idx: [] for idx in track_res_indices}

    for i in range(n_frames):
        f_off = i * FRAME_BYTES
        f_mv = mv[f_off : f_off + FRAME_BYTES]
        ok, sid, _flags, seq, _sidx, _ep, _coff, rf_ch, pps_sec = parse_header(f_mv)
        if not ok:
            bad_frames += 1
            continue

        frames_per_board[sid] += 1
        rf_ch_counts[rf_ch] += 1
        active_rf_mask |= 1 << rf_ch
        last_pps_sec = pps_sec

        if last_seq[sid] is not None:
            expected = (last_seq[sid] + 1) & 0xFFFFFFFF
            if seq != expected:
                seq_gaps_per_board[sid] += 1
        last_seq[sid] = seq

        if rf_ch == track_rf_ch and len(tracked_iq[track_res_indices[0]]) < max_tod_samples:
            payload = np.frombuffer(f_mv[HDR_BYTES:], dtype="<i4").reshape(N_CHANS_EXPECTED, 2)
            for idx in track_res_indices:
                tracked_iq[idx].append(complex(int(payload[idx, 0]), int(payload[idx, 1])))

    good_frames = frames_per_board[0] + frames_per_board[1]
    pps = good_frames / elapsed_s if elapsed_s > 0 else 0.0
    gbps = (good_frames * FRAME_BYTES * 8.0) / (elapsed_s * 1e9) if elapsed_s > 0 else 0.0

    tone_metrics = {}
    for idx, samples in tracked_iq.items():
        if len(samples) >= 64:
            arr = np.asarray(samples, dtype=np.complex128)
            dc = np.mean(arr)
            carrier_mag = float(np.abs(dc))
            noise = arr - dc
            noise_var = float(np.mean(np.abs(noise) ** 2))
            if carrier_mag > 0 and noise_var > 0:
                snr_dbc_hz = float(10.0 * math.log10((carrier_mag ** 2) / (noise_var / fs_tod_hz)))
            else:
                snr_dbc_hz = float("inf") if carrier_mag > 0 else 0.0
            tone_metrics[str(idx)] = {
                "n_samples": len(samples),
                "carrier_mag": round(carrier_mag, 2),
                "tod_snr_dbc_hz": round(snr_dbc_hz, 2),
            }

    return {
        "status": "PASS" if (good_frames > 0 and bad_frames == 0 and sum(seq_gaps_per_board) == 0) else "CHECK",
        "sync_offset_bytes": sync_off,
        "frames_total": n_frames,
        "frames_good": good_frames,
        "frames_bad": bad_frames,
        "frames_b0": frames_per_board[0],
        "frames_b1": frames_per_board[1],
        "seq_gaps_b0": seq_gaps_per_board[0],
        "seq_gaps_b1": seq_gaps_per_board[1],
        "active_rf_mask": f"0x{active_rf_mask:04x}",
        "active_rf_channels": bin(active_rf_mask).count("1"),
        "rf_ch_counts": rf_ch_counts,
        "last_pps_sec": last_pps_sec,
        "elapsed_s": round(elapsed_s, 4),
        "rate_pps": round(pps, 2),
        "rate_gbps_payload": round(gbps, 3),
        "track_rf_ch": track_rf_ch,
        "tone_metrics": tone_metrics,
    }


def run_self_test():
    """Synthesize a dual-board 16-RF-channel (16,000-resonator) ICD v1.2 stream and verify."""
    rng = np.random.default_rng(42)
    n_steps = 128
    frames = []
    seq = [100, 500]
    for step in range(n_steps):
        for rf_ch in range(16):
            sid = 0 if rf_ch < 8 else 1
            hdr = HDR_STRUCT.pack(
                sid,
                0x0003,
                seq[sid],
                step * 38400,
                1,
                rf_ch * 1000,
                1000,
                1,
                SAMPLE_FMT_INT32_IQ,
                rf_ch,
                1000 + (step // 10),
            )
            seq[sid] += 1
            iq = np.zeros((1000, 2), dtype="<i4")
            if rf_ch == 0:
                noise = rng.normal(0.0, 2.0, size=(3, 2))
                for k, idx in enumerate((0, 500, 999)):
                    iq[idx, 0] = int(round(20000.0 + noise[k, 0]))
                    iq[idx, 1] = int(round(noise[k, 1]))
            frames.append(hdr + iq.tobytes())

    raw = b"".join(frames)
    # Emulate 160,000 pps duration (2048 frames / 160000 pps = 0.0128 s)
    res = analyze_buffer(raw, elapsed_s=len(frames) / 160000.0)
    assert res["status"] == "PASS", f"Self-test failed: {res}"
    assert res["active_rf_mask"] == "0xffff", f"Expected 0xffff, got {res['active_rf_mask']}"
    assert res["frames_b0"] == 1024 and res["frames_b1"] == 1024
    assert res["seq_gaps_b0"] == 0 and res["seq_gaps_b1"] == 0
    assert res["frames_bad"] == 0
    assert res["tone_metrics"]["0"]["tod_snr_dbc_hz"] > 100.0
    print("R5_HOST_PCIE_RX_SELF_TEST PASS")
    print(json.dumps(res, indent=2))
    return 0


def capture_xdma(dev_path: str, target_frames: int, chunk_frames: int):
    target_bytes = target_frames * FRAME_BYTES
    chunk_bytes = chunk_frames * FRAME_BYTES
    fd = os.open(dev_path, os.O_RDONLY)
    chunks = []
    got = 0
    t0 = time.monotonic()
    try:
        while got < target_bytes:
            need = min(chunk_bytes, target_bytes - got)
            data = os.read(fd, need)
            if not data:
                break
            chunks.append(data)
            got += len(data)
    finally:
        os.close(fd)
    elapsed = time.monotonic() - t0
    return b"".join(chunks), elapsed


def main():
    ap = argparse.ArgumentParser(description="Stage R5 KU5P PCIe XDMA C2H Array TOD Receiver")
    ap.add_argument("--self-test", action="store_true", help="Run offline 16-ch synthetic verifier")
    ap.add_argument("--dev", default="/dev/xdma0_c2h_0", help="XDMA C2H character device")
    ap.add_argument("--frames", type=int, default=80000, help="Number of 8,032 B frames to capture")
    ap.add_argument("--chunk-frames", type=int, default=256, help="Frames per read() syscall")
    ap.add_argument("--track-rf-ch", type=int, default=0, help="RF channel to compute tone SNR on")
    ap.add_argument("--out", default="", help="Optional JSON report path")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()

    raw, elapsed = capture_xdma(args.dev, args.frames, args.chunk_frames)
    res = analyze_buffer(raw, elapsed_s=elapsed, track_rf_ch=args.track_rf_ch)
    print(json.dumps(res, indent=2))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, indent=2) + "\n")
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
