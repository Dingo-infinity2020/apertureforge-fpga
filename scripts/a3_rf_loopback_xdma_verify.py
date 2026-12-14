#!/usr/bin/env python3
"""
Stage A3 End-to-End RF Loopback Characterization over T510 -> 100GbE -> KU5P -> PCIe XDMA.

Safety & Acceptance Hardening (2026-12-13, addressing Codex P0 review):
  - Parameterized channel count (--n-ch, default 2) & pre-registered analog loopback channels
    (--loopback-chs, never reverse-selected from whichever channel happened to pass).
  - Pre-arms af_xdma_read and waits for explicit "READY qdepth=..." on stderr BEFORE enabling TX.
  - Clean stop / exception handling writes true low-activity safe-off
    (ch_mask=0x00, dac_en=0, tx_en=0, dsp_rst=0) and verifies CTRL readback; never writes 0x00020781.
  - Enforces non-zero subprocess exit check, required AIO/HW counters, per-tone position/threshold,
    separate numeric int32 clipping vs uninstrumented ADC clipping, and non-zero script exit on FAIL.
  - Strictly in-memory streaming with zero raw capture files left on disk.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from typing import Dict, List, Tuple

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icd_v12_codec import ArrayTodExpectation, ArrayTodStreamVerifier
from t510_r4_live_verify import (
    N_DAC,
    build_1000_grid,
    run_xsdb,
    synth_comb,
    program_resonators,
    write_dac_bram,
)

FRAME_BYTES = 8032
FS_TOD = 10000.0
OUTPUT_INT32_CLIP_THRESH = 1 << 30


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return h.hexdigest()


def build_ctrl(epoch: int, ch_mask: int, dst_ku5p: int = 1, dsp_rst: int = 0, tx_en: int = 0, dac_en: int = 0) -> int:
    return (
        ((epoch & 0xFFFF) << 16)
        | ((ch_mask & 0xFF) << 8)
        | ((dst_ku5p & 1) << 7)
        | ((dsp_rst & 1) << 4)
        | ((tx_en & 1) << 3)
        | (dac_en & 1)
    )


def set_ctrl_seq(vals: List[Tuple[int, int]]) -> int:
    lines = []
    for v, dly_ms in vals:
        lines.append(f"mwr 0x80080000 0x{v:08X}")
        if dly_ms > 0:
            lines.append(f"after {dly_ms}")
    lines.append('puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x80080000 1] 0]]')
    out = run_xsdb("\n".join(lines))
    m = re.search(r"T510_CTRL=0x([0-9a-fA-F]+)", out)
    return int(m.group(1), 16) if m else -1


def capture_xdma_in_memory(
    dev: str,
    reader_bin: str,
    duration_s: float,
    n_ch: int,
    epoch: int,
    dac_en: int,
) -> Tuple[Dict[int, np.ndarray], Dict]:
    """Pre-arm af_xdma_read, wait for READY, then enable T510 TX, capture in RAM, and force safe-off."""
    ch_mask = (1 << n_ch) - 1
    ctrl_idle = build_ctrl(epoch, ch_mask, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=dac_en)
    ctrl_rst = build_ctrl(epoch, ch_mask, dst_ku5p=1, dsp_rst=1, tx_en=0, dac_en=dac_en)
    ctrl_tx = build_ctrl(epoch, ch_mask, dst_ku5p=1, dsp_rst=0, tx_en=1, dac_en=dac_en)
    ctrl_safe_off = build_ctrl(epoch, 0x00, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)

    exp = ArrayTodExpectation(
        mode="single_board_a",
        expected_stream_ids=(0,),
        expected_rf_channels=tuple(range(n_ch)),
        expected_cfg_epoch=epoch,
        fs_tod_hz=FS_TOD,
        check_rate=True,
        rate_tol_rel=0.05,
        min_duration_s=max(0.5, duration_s - 0.5),
        content_mode="none",
        track_rf_ch=0,
    )
    verifier = ArrayTodStreamVerifier(exp)
    raw_chunks: List[bytes] = []
    stderr_lines: List[str] = []
    ready_evt = threading.Event()
    reader_rc = -1
    safe_off_readback = -1

    def stderr_reader(pipe):
        for raw in iter(pipe.readline, b""):
            line = raw.decode("utf-8", errors="replace").strip()
            stderr_lines.append(line)
            if line.startswith("READY "):
                ready_evt.set()

    proc = None
    try:
        set_ctrl_seq([(ctrl_idle, 20)])
        proc = subprocess.Popen(
            ["taskset", "-c", "2,3", reader_bin, dev, f"{duration_s:.3f}", str(n_ch), f"{FS_TOD:.1f}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        t_err = threading.Thread(target=stderr_reader, args=(proc.stderr,), daemon=True)
        t_err.start()
        if not ready_evt.wait(timeout=5.0):
            proc.terminate()
            proc.wait(timeout=5)
            t_err.join(timeout=2)
            raise RuntimeError(f"af_xdma_read did not emit READY within 5s (stderr={stderr_lines})")

        # Keep dsp_rst=0 so staggered BUFGCE ch_ce_q stays 1; transition tx_en 0->1 for unified start
        set_ctrl_seq([(ctrl_idle, 20), (ctrl_tx, 0)])

        while True:
            chunk = proc.stdout.read(2 * 1024 * 1024)
            if not chunk:
                break
            verifier.feed(chunk)
            raw_chunks.append(chunk)
        reader_rc = proc.wait(timeout=20)
        t_err.join(timeout=5)
    finally:
        safe_off_readback = set_ctrl_seq([(ctrl_safe_off, 10)])
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    stderr_text = "\n".join(stderr_lines)
    stats: Dict[str, object] = {}
    m = re.search(r"STATS\s+(.*)", stderr_text)
    if m:
        for kv in m.group(1).split():
            k, v = kv.split("=", 1)
            stats[k] = float(v) if "." in v else int(v)
    gap_events = [ln for ln in stderr_lines if ln.startswith("GAP_EVENT ")]

    ver_res = verifier.finalize(
        t_start_monotonic=stats.get("t_start"),
        t_end_monotonic=stats.get("t_end"),
        hw_counters={
            "xdma_bad_len": stats.get("bad_len"),
            "xdma_ring_overruns": stats.get("overruns"),
        },
        require_hw_counters=True,
    )

    reader_ok = (
        reader_rc == 0
        and stats.get("reached_end") == 1
        and stats.get("writer_failed") == 0
        and stats.get("timed_out") == 0
        and stats.get("submit_failed") == 0
        and stats.get("bad_len") == 0
        and stats.get("overruns") == 0
    )
    safe_off_ok = (safe_off_readback == ctrl_safe_off)
    transport_pass = (ver_res["status"] == "PASS") and reader_ok and safe_off_ok

    blob = b"".join(raw_chunks)
    n_frames = len(blob) // FRAME_BYTES
    ch_iq: Dict[int, np.ndarray] = {}
    if n_frames > 0:
        arr_u8 = np.frombuffer(blob[: n_frames * FRAME_BYTES], dtype=np.uint8).reshape(n_frames, FRAME_BYTES)
        rf_ids = arr_u8[:, 26].astype(np.uint16) | (arr_u8[:, 27].astype(np.uint16) << 8)
        payload_i32 = np.frombuffer(arr_u8[:, 32:].tobytes(), dtype="<i4").reshape(n_frames, 1000, 2)
        for c in range(n_ch):
            mask = rf_ids == c
            iq_c = payload_i32[mask, :, 0].astype(np.float64) + 1j * payload_i32[mask, :, 1].astype(np.float64)
            ch_iq[c] = iq_c
    else:
        for c in range(n_ch):
            ch_iq[c] = np.zeros((0, 1000), dtype=np.complex128)

    return ch_iq, {
        "transport_pass": transport_pass,
        "verifier_status": ver_res["status"],
        "reader_rc": reader_rc,
        "reader_ok": reader_ok,
        "safe_off_ctrl_expected": f"0x{ctrl_safe_off:08x}",
        "safe_off_ctrl_readback": f"0x{safe_off_readback:08x}" if safe_off_readback >= 0 else "ERR",
        "safe_off_ok": safe_off_ok,
        "frames_total": ver_res["frames_total"],
        "seq_gaps_b0": ver_res["seq_gaps_b0"],
        "incomplete_timestamps": ver_res["incomplete_timestamps"],
        "rate_pps": ver_res["rate_pps"],
        "xdma_stats": stats,
        "gap_events": gap_events,
    }


def compute_psd_metrics(iq_matrix: np.ndarray, fs_tod: float = FS_TOD) -> Dict[str, object]:
    n_t = iq_matrix.shape[0]
    if n_t < 128:
        zeros = np.zeros(1000, dtype=np.float64)
        return {
            "n_fft": 0,
            "carrier_mag": zeros,
            "carrier_phase_rad": zeros,
            "noise_psd": np.ones(1000, dtype=np.float64),
            "raw_snr_dbc_hz": zeros,
            "max_abs": zeros,
        }
    n_fft = 1 << int(np.floor(np.log2(min(n_t, 8192))))
    z = iq_matrix[-n_fft:, :]
    carrier = np.mean(z, axis=0)
    carrier_mag = np.abs(carrier)
    carrier_phase_rad = np.angle(carrier)
    z_ac = z - carrier[None, :]
    win = np.hanning(n_fft)
    enbw_norm = fs_tod * np.sum(win ** 2)
    fft_ac = np.fft.fft(z_ac * win[:, None], axis=0)
    psd = (np.abs(fft_ac) ** 2) / enbw_norm
    band = np.concatenate([psd[32 : n_fft // 2 - 32, :], psd[n_fft // 2 + 32 : n_fft - 32, :]], axis=0)
    noise_psd_med = np.median(band, axis=0)
    noise_psd_safe = np.maximum(noise_psd_med, 1e-30)
    raw_snr_dbc_hz = 10.0 * np.log10(np.maximum(carrier_mag ** 2, 1e-30) / noise_psd_safe)
    max_abs = np.maximum(np.max(np.abs(z.real), axis=0), np.max(np.abs(z.imag), axis=0))
    return {
        "n_fft": n_fft,
        "carrier_mag": carrier_mag,
        "carrier_phase_rad": carrier_phase_rad,
        "noise_psd": noise_psd_med,
        "raw_snr_dbc_hz": raw_snr_dbc_hz,
        "max_abs": max_abs,
    }


def pcts(x: np.ndarray) -> Dict[str, float]:
    return {
        "p10": round(float(np.percentile(x, 10)), 2),
        "p50": round(float(np.percentile(x, 50)), 2),
        "p90": round(float(np.percentile(x, 90)), 2),
        "min": round(float(np.min(x)), 2),
        "max": round(float(np.max(x)), 2),
    }


def parse_ch_list(spec: str, n_ch: int) -> List[int]:
    chs = [int(x.strip()) for x in spec.split(",") if x.strip() != ""]
    if not chs or any(c < 0 or c >= n_ch for c in chs):
        raise ValueError(f"Invalid --loopback-chs '{spec}' for --n-ch={n_ch}")
    return sorted(set(chs))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live-authorized", action="store_true", help="Required safety gate for live hardware execution")
    ap.add_argument("--n-ch", type=int, default=2, choices=[1, 2, 3], help="Active digital RF channels (default 2)")
    ap.add_argument("--loopback-chs", default="0,1", help="Pre-registered physical analog loopback channel IDs")
    ap.add_argument("--duration-s", type=float, default=1.5, help="Capture duration per regime (seconds)")
    ap.add_argument("--epoch", type=int, default=2, help="ICD cfg_epoch")
    ap.add_argument("--dev", default="/dev/xdma0_c2h_0", help="XDMA C2H character device")
    ap.add_argument("--reader-bin", default="./scripts/af_xdma_read", help="Path to af_xdma_read binary")
    ap.add_argument("--t510-build", default="unknown", help="Active T510 build ID in volatile SRAM")
    ap.add_argument("--ku5p-build", default="cx-ku5p-r5-a2-20261212-06", help="Active KU5P build ID in volatile SRAM")
    ap.add_argument("--out", default="reports/kids-continuous-a3-rf-xdma-20261213-03.json")
    args = ap.parse_args()

    if not args.live_authorized:
        print("Refusing live hardware run without --live-authorized", file=sys.stderr)
        return 2

    loopback_chs = parse_ch_list(args.loopback_chs, args.n_ch)
    ch_mask = (1 << args.n_ch) - 1
    ctrl_dac_prog = build_ctrl(args.epoch, ch_mask, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)

    ks0, f_rf0, _, bins0, _, steps0 = build_1000_grid(k_shift=0)
    ks1, f_rf1, _, bins1, _, steps1 = build_1000_grid(k_shift=1)

    # Staggered per-channel BUFGCE enable + resonator LUT programming (required after fresh FPGA load)
    print(f"[0/4] Programming 1,000-resonator LUTs for {args.n_ch} active channels...", flush=True)
    prog_mask = 0
    for c in range(args.n_ch):
        prog_mask |= (1 << c)
        set_ctrl_seq([(build_ctrl(args.epoch, prog_mask, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0), 50)])
        _, _, _, bc, _, sc = build_1000_grid(k_shift=c)
        program_resonators(bc, sc, c)

    report = {
        "stage": "A3_RF_LOOPBACK_XDMA_SUBSET",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "detector_status": "DETECTOR_NOT_VERIFIED",
        "subset_mode": True,
        "active_digital_channels": args.n_ch,
        "pre_registered_analog_loopback_channels": loopback_chs,
        "full_8ch_status": "BLOCKED_BY_T510_CH4_CH5_LINK_AND_CTRL_ANOMALY",
        "t510_build": args.t510_build,
        "ku5p_build": args.ku5p_build,
        "reader_bin": args.reader_bin,
        "reader_bin_sha256": file_sha256(args.reader_bin) if os.path.isfile(args.reader_bin) else "MISSING",
        "psd_method": "8192-sample Hann-windowed two-sided FFT PSD on AC component (mean removed), median across clean noise bins [32..N/2-32] U [N/2+32..N-32], fs_tod=10000 Hz",
        "adc_clipping_telemetry": "NOT_INSTRUMENTED_SEPARATE_FROM_INT32_OUTPUT",
        "pre_registered_thresholds": {
            "single_and_sparse_tone_peak_over_off_med_db_min": 20.0,
            "comb_1000_valid_tone_carrier_over_dark_nf_db_min": 20.0,
            "comb_1000_valid_tone_ratio_min": 0.99,
            "output_int32_clipping_threshold": OUTPUT_INT32_CLIP_THRESH,
        },
        "regimes": {},
    }

    print(f"[1/4] Dark noise floor (n_ch={args.n_ch}, dac_en=0)...", flush=True)
    ch_dark, meta_dark = capture_xdma_in_memory(args.dev, args.reader_bin, args.duration_s, args.n_ch, args.epoch, dac_en=0)
    dark_summary = {"transport": meta_dark, "channels": {}}
    dark_nf_mag = {}
    for c in range(args.n_ch):
        m = compute_psd_metrics(ch_dark[c])
        nf_rms = np.sqrt(m["noise_psd"] * FS_TOD)
        dark_nf_mag[c] = nf_rms
        dark_summary["channels"][f"ch{c}"] = {
            "n_samples": int(ch_dark[c].shape[0]),
            "n_fft": int(m["n_fft"]),
            "noise_psd_db_counts2_hz": pcts(10.0 * np.log10(np.maximum(m["noise_psd"], 1e-30))),
            "noise_rms_counts": pcts(nf_rms),
            "carrier_dc_residual_counts": pcts(m["carrier_mag"]),
            "output_int32_clipped_resonators": int(np.sum(m["max_abs"] >= OUTPUT_INT32_CLIP_THRESH)),
        }
    report["regimes"]["dark_noise_floor"] = dark_summary

    print("[2/4] Single-tone (res[250])...", flush=True)
    w_single0 = synth_comb(np.array([ks0[250]]), seed=10)
    w_single1 = synth_comb(np.array([ks1[250]]), seed=11)
    set_ctrl_seq([(ctrl_dac_prog, 10)])
    write_dac_bram(0x80090000, w_single0)
    write_dac_bram(0x800A0000, w_single1)
    ch_1t, meta_1t = capture_xdma_in_memory(args.dev, args.reader_bin, args.duration_s, args.n_ch, args.epoch, dac_en=1)
    single_summary = {"transport": meta_1t, "target_res_idx": 250, "target_freq_mhz_ch0": round(float(f_rf0[250] / 1e6), 4), "channels": {}}
    for c in range(args.n_ch):
        m = compute_psd_metrics(ch_1t[c])
        mag = m["carrier_mag"]
        peak_idx = int(np.argmax(mag))
        off_mask = np.ones(1000, dtype=bool)
        off_mask[250] = False
        off_med = float(np.median(mag[off_mask]))
        off_max = float(np.max(mag[off_mask]))
        off_max_idx = int(np.argmax(np.where(off_mask, mag, -1.0)))
        adj_max = float(max(mag[249], mag[251]))
        peak_over_off_med_db = 20.0 * np.log10(max(mag[250], 1e-12) / max(off_med, 1e-12))
        single_summary["channels"][f"ch{c}"] = {
            "pre_registered_loopback": c in loopback_chs,
            "exact_peak_match": bool(peak_idx == 250),
            "peak_res_idx": peak_idx,
            "target_mag": round(float(mag[250]), 2),
            "target_phase_rad": round(float(m["carrier_phase_rad"][250]), 5),
            "off_tone_med_mag": round(off_med, 2),
            "off_tone_max_mag": round(off_max, 2),
            "off_tone_max_idx": off_max_idx,
            "peak_over_off_med_db": round(float(peak_over_off_med_db), 2),
            "adj_bin_crosstalk_dbc": round(float(20.0 * np.log10(max(adj_max, 1e-12) / max(mag[250], 1e-12))), 2),
            "max_off_tone_crosstalk_dbc": round(float(20.0 * np.log10(max(off_max, 1e-12) / max(mag[250], 1e-12))), 2),
            "target_raw_tod_snr_dbc_hz": round(float(m["raw_snr_dbc_hz"][250]), 2),
            "output_int32_clipped_resonators": int(np.sum(m["max_abs"] >= OUTPUT_INT32_CLIP_THRESH)),
        }
    report["regimes"]["single_tone"] = single_summary

    print("[3/4] Sparse 3-tone (res[0, 500, 999])...", flush=True)
    idxs_3 = [0, 500, 999]
    set_ctrl_seq([(ctrl_dac_prog, 10)])
    write_dac_bram(0x80090000, synth_comb(ks0[idxs_3], seed=20))
    write_dac_bram(0x800A0000, synth_comb(ks1[idxs_3], seed=21))
    ch_3t, meta_3t = capture_xdma_in_memory(args.dev, args.reader_bin, args.duration_s, args.n_ch, args.epoch, dac_en=1)
    sparse_summary = {"transport": meta_3t, "target_res_indices": idxs_3, "channels": {}}
    for c in range(args.n_ch):
        m = compute_psd_metrics(ch_3t[c])
        mag = m["carrier_mag"]
        off_mask = np.ones(1000, dtype=bool)
        for ti in idxs_3:
            off_mask[ti] = False
        off_med = float(np.median(mag[off_mask]))
        off_max = float(np.max(mag[off_mask]))
        tones_d = {}
        f_grid = f_rf0 if c == 0 else f_rf1
        all_tones_gt_20 = True
        for ti in idxs_3:
            p_db = 20.0 * np.log10(max(mag[ti], 1e-12) / max(off_med, 1e-12))
            if p_db < 20.0:
                all_tones_gt_20 = False
            tones_d[str(ti)] = {
                "freq_mhz": round(float(f_grid[ti] / 1e6), 4),
                "carrier_mag": round(float(mag[ti]), 2),
                "carrier_phase_rad": round(float(m["carrier_phase_rad"][ti]), 5),
                "peak_over_off_med_db": round(float(p_db), 2),
                "raw_tod_snr_dbc_hz": round(float(m["raw_snr_dbc_hz"][ti]), 2),
            }
        top3 = sorted(np.argsort(mag)[-3:].tolist())
        sparse_summary["channels"][f"ch{c}"] = {
            "pre_registered_loopback": c in loopback_chs,
            "top3_detected_indices": top3,
            "exact_top3_match": bool(top3 == idxs_3),
            "all_tones_over_20db": all_tones_gt_20,
            "off_tone_med_mag": round(off_med, 2),
            "off_tone_max_mag": round(off_max, 2),
            "tones": tones_d,
            "output_int32_clipped_resonators": int(np.sum(m["max_abs"] >= OUTPUT_INT32_CLIP_THRESH)),
        }
    report["regimes"]["sparse_3_tone"] = sparse_summary

    print("[4/4] Full 1,000-tone comb (Newman phase)...", flush=True)
    w1k0 = synth_comb(ks0, seed=42)
    w1k1 = synth_comb(ks1, seed=99)
    papr0_db = float(20.0 * np.log10(np.max(np.abs(w1k0)) / np.sqrt(np.mean(np.abs(w1k0) ** 2))))
    papr1_db = float(20.0 * np.log10(np.max(np.abs(w1k1)) / np.sqrt(np.mean(np.abs(w1k1) ** 2))))
    set_ctrl_seq([(ctrl_dac_prog, 10)])
    write_dac_bram(0x80090000, w1k0)
    write_dac_bram(0x800A0000, w1k1)
    ch_1k, meta_1k = capture_xdma_in_memory(args.dev, args.reader_bin, args.duration_s, args.n_ch, args.epoch, dac_en=1)
    comb_summary = {
        "transport": meta_1k,
        "comb_papr_db": {"dac0": round(papr0_db, 2), "dac1": round(papr1_db, 2)},
        "channels": {},
    }
    for c in range(args.n_ch):
        m = compute_psd_metrics(ch_1k[c])
        mag = m["carrier_mag"]
        c_over_nf_db = 20.0 * np.log10(np.maximum(mag, 1e-12) / np.maximum(dark_nf_mag[c], 1e-12))
        n_valid = int(np.sum(c_over_nf_db >= 20.0))
        failed_idxs = np.where(c_over_nf_db < 20.0)[0].tolist()
        comb_summary["channels"][f"ch{c}"] = {
            "pre_registered_loopback": c in loopback_chs,
            "carrier_mag": pcts(mag),
            "carrier_over_dark_nf_db": pcts(c_over_nf_db),
            "raw_tod_snr_dbc_hz": pcts(m["raw_snr_dbc_hz"]),
            "valid_resonators_gt_20db": n_valid,
            "valid_ratio": round(n_valid / 1000.0, 4),
            "failed_resonator_count": len(failed_idxs),
            "failed_resonator_indices": failed_idxs[:50],
            "output_int32_clipped_resonators": int(np.sum(m["max_abs"] >= OUTPUT_INT32_CLIP_THRESH)),
            "note": "Raw measured electronic loopback values only; no unmeasured attenuation de-embedding claimed as measured.",
        }
    report["regimes"]["comb_1000_tone"] = comb_summary

    failure_reasons: List[str] = []
    for rname in ["dark_noise_floor", "single_tone", "sparse_3_tone", "comb_1000_tone"]:
        if not report["regimes"][rname]["transport"]["transport_pass"]:
            failure_reasons.append(f"transport_fail:{rname}")
        for c in loopback_chs:
            if report["regimes"][rname]["channels"][f"ch{c}"]["output_int32_clipped_resonators"] > 0:
                failure_reasons.append(f"output_int32_clip:{rname}:ch{c}")

    for c in loopback_chs:
        st_c = single_summary["channels"][f"ch{c}"]
        if not st_c["exact_peak_match"]:
            failure_reasons.append(f"single_tone_index_mismatch:ch{c}:got={st_c['peak_res_idx']}")
        if st_c["peak_over_off_med_db"] < 20.0:
            failure_reasons.append(f"single_tone_low_snr:ch{c}:{st_c['peak_over_off_med_db']}dB")
        sp_c = sparse_summary["channels"][f"ch{c}"]
        if not sp_c["exact_top3_match"]:
            failure_reasons.append(f"sparse_3_tone_index_mismatch:ch{c}:got={sp_c['top3_detected_indices']}")
        if not sp_c["all_tones_over_20db"]:
            failure_reasons.append(f"sparse_3_tone_low_snr:ch{c}")
        cb_c = comb_summary["channels"][f"ch{c}"]
        if cb_c["valid_ratio"] < 0.99:
            failure_reasons.append(f"comb_1000_low_valid_ratio:ch{c}:{cb_c['valid_resonators_gt_20db']}/1000")

    report["failure_reasons"] = failure_reasons
    report["status"] = "PASS" if len(failure_reasons) == 0 else "FAIL"

    with open(args.out, "w") as f:
        json.dump(report, f, indent=2)

    print("=== A3 RF LOOPBACK SUMMARY ===")
    print(f"status={report['status']} pre_reg_loopback={loopback_chs} failures={failure_reasons}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
