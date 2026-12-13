#!/usr/bin/env python3
"""
Stage A3 End-to-End RF Loopback Characterization over T510 -> 100GbE -> KU5P -> PCIe XDMA.

Runs 4 excitation regimes (dark noise floor, single-tone, sparse 3-tone, 1000-tone comb)
strictly in memory via af_xdma_read (Linux Kernel AIO qdepth=16), with zero raw data files left on disk.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from typing import Dict, List, Tuple

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icd_v12_codec import ArrayTodExpectation, ArrayTodStreamVerifier
FRAME_BYTES = 8032
from t510_r4_live_verify import (
    N_DAC,
    build_1000_grid,
    run_xsdb,
    synth_comb,
    write_dac_bram,
)

FS_TOD = 10000.0
CLIP_THRESH = 1 << 30  # int32 saturation warning threshold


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


def capture_xdma_in_memory(duration_s: float, n_ch: int, ctrl_tx: int) -> Tuple[Dict[int, np.ndarray], Dict]:
    """Capture duration_s of n_ch frames via af_xdma_read purely in RAM + run ArrayTodStreamVerifier."""
    exp = ArrayTodExpectation(
        mode="single_board_a",
        expected_stream_ids=(0,),
        expected_rf_channels=tuple(range(n_ch)),
        expected_cfg_epoch=2,
        fs_tod_hz=FS_TOD,
        check_rate=True,
        rate_tol_rel=0.05,
        min_duration_s=max(0.5, duration_s - 0.5),
        content_mode="none",  # dark noise floor may have small values; content checked quantitatively below
        track_rf_ch=0,
    )
    verifier = ArrayTodStreamVerifier(exp)
    raw_chunks: List[bytes] = []
    stderr_text = ""

    ctrl_rst = (ctrl_tx & ~0x08) | 0x10  # dsp_rst=1, tx_en=0
    ctrl_idle = (ctrl_tx & ~0x18)        # dsp_rst=0, tx_en=0
    try:
        set_ctrl_seq([(ctrl_idle, 30), (ctrl_rst, 30), (ctrl_tx, 0)])
        time.sleep(0.25)
        proc = subprocess.Popen(
            ["taskset", "-c", "2,3", "./scripts/af_xdma_read", "/dev/xdma0_c2h_0", f"{duration_s:.2f}", str(n_ch)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        while True:
            chunk = proc.stdout.read(2 * 1024 * 1024)
            if not chunk:
                break
            verifier.feed(chunk)
            raw_chunks.append(chunk)
        proc.wait(timeout=20)
        stderr_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
    finally:
        set_ctrl_seq([(0x00020781, 0)])

    stats = {}
    m = re.search(r"STATS\s+(.*)", stderr_text)
    if m:
        for kv in m.group(1).split():
            k, v = kv.split("=", 1)
            stats[k] = float(v) if "." in v else int(v)

    ver_res = verifier.finalize(
        t_start_monotonic=stats.get("t_start"),
        t_end_monotonic=stats.get("t_end"),
        hw_counters={"xdma_bad_len": stats.get("bad_len"), "xdma_ring_overruns": stats.get("overruns")},
        require_hw_counters=True,
    )

    blob = b"".join(raw_chunks)
    n_frames = len(blob) // FRAME_BYTES
    # Unpack into per-channel complex64 arrays: shape (N_t, 1000)
    # Header is 32B: rf_ch_id is uint8 at offset 20 (let's read directly from header bytes)
    arr_u8 = np.frombuffer(blob[: n_frames * FRAME_BYTES], dtype=np.uint8).reshape(n_frames, FRAME_BYTES)
    rf_ids = arr_u8[:, 26].astype(np.uint16) | (arr_u8[:, 27].astype(np.uint16) << 8)
    payload_i32 = np.frombuffer(arr_u8[:, 32:].tobytes(), dtype="<i4").reshape(n_frames, 1000, 2)
    ch_iq: Dict[int, np.ndarray] = {}
    for c in range(n_ch):
        mask = rf_ids == c
        iq_c = payload_i32[mask, :, 0].astype(np.float64) + 1j * payload_i32[mask, :, 1].astype(np.float64)
        ch_iq[c] = iq_c
    return ch_iq, {
        "verifier_status": ver_res["status"],
        "frames_total": ver_res["frames_total"],
        "seq_gaps_b0": ver_res["seq_gaps_b0"],
        "incomplete_timestamps": ver_res["incomplete_timestamps"],
        "rate_pps": ver_res["rate_pps"],
        "xdma_stats": stats,
    }


def compute_psd_metrics(iq_matrix: np.ndarray, fs_tod: float = FS_TOD) -> Dict[str, np.ndarray]:
    """
    iq_matrix: shape (N_t, 1000) complex128.
    Uses 8192-sample Hann-windowed FFT (or power-of-2 <= N_t) to compute per-resonator:
      - carrier_mag: |mean(z)|
      - noise_psd_lin: median one-sided/two-sided noise power spectral density in counts^2/Hz (bins 32..N/2-32)
      - raw_snr_dbc_hz: 10*log10(carrier_mag^2 / noise_psd_lin)
      - max_abs: max(|I|, |Q|) for clipping check
    """
    n_t = iq_matrix.shape[0]
    n_fft = 1 << int(np.floor(np.log2(min(n_t, 8192))))
    z = iq_matrix[-n_fft:, :]  # steady-state tail
    carrier = np.mean(z, axis=0)
    carrier_mag = np.abs(carrier)
    z_ac = z - carrier[None, :]
    win = np.hanning(n_fft)
    enbw_norm = fs_tod * np.sum(win ** 2)
    fft_ac = np.fft.fft(z_ac * win[:, None], axis=0)
    psd = (np.abs(fft_ac) ** 2) / enbw_norm  # counts^2 / Hz (two-sided, consistent with R3)
    # Exclude DC leakage (0..16, -16..-1) and take median across clean noise band
    band = np.concatenate([psd[32 : n_fft // 2 - 32, :], psd[n_fft // 2 + 32 : n_fft - 32, :]], axis=0)
    noise_psd_med = np.median(band, axis=0)
    noise_psd_safe = np.maximum(noise_psd_med, 1e-30)
    raw_snr_dbc_hz = 10.0 * np.log10(np.maximum(carrier_mag ** 2, 1e-30) / noise_psd_safe)
    max_abs = np.maximum(np.max(np.abs(z.real), axis=0), np.max(np.abs(z.imag), axis=0))
    return {
        "n_fft": n_fft,
        "carrier_mag": carrier_mag,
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live-authorized", action="store_true", help="Required safety gate for live hardware execution")
    ap.add_argument("--duration-s", type=float, default=1.5, help="Capture duration per regime (seconds)")
    ap.add_argument("--out", default="reports/kids-continuous-a3-rf-xdma-20261213-01.json")
    args = ap.parse_args()
    if not args.live_authorized:
        print("Refusing live hardware run without --live-authorized", file=sys.stderr)
        return 2

    ks0, f_rf0, _, _, _, _ = build_1000_grid(k_shift=0)
    ks1, f_rf1, _, _, _, _ = build_1000_grid(k_shift=1)

    report = {
        "stage": "A3_RF_LOOPBACK_XDMA_SUBSET",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "detector_status": "DETECTOR_NOT_VERIFIED",
        "subset_mode": True,
        "active_digital_channels": 3,
        "full_8ch_status": "BLOCKED_BY_T510_CH4_CH5_LINK_AND_CTRL_ANOMALY",
        "path": "T510 (cx-t510-r4-lp-20261212-06) -> 100GbE -> KU5P (cx-ku5p-r5-a2-20261212-06) -> PCIe Gen3 x8 XDMA (AIO qdepth=16) -> Ubuntu 81",
        "psd_method": "8192-sample Hann-windowed two-sided FFT PSD on AC component (mean removed), median across clean noise bins [32..N/2-32] U [N/2+32..N-32], fs_tod=10000 Hz",
        "pre_registered_thresholds": {
            "single_and_sparse_tone_peak_over_off_med_db_min": 20.0,
            "comb_1000_valid_tone_carrier_over_dark_nf_db_min": 20.0,
            "comb_1000_valid_tone_ratio_min": 0.99,
            "clipping_threshold_int32": CLIP_THRESH,
        },
        "regimes": {},
    }

    # --- Regime 1: Dark / Unexcited Noise Floor (dac_en = 0) ---
    print("[1/4] Dark noise floor (dac_en=0)...", flush=True)
    ch_dark, meta_dark = capture_xdma_in_memory(args.duration_s, 3, ctrl_tx=0x00020788)  # dac_en=0, tx_en=1, dst_ku5p=1
    dark_summary = {"transport": meta_dark, "channels": {}}
    dark_nf_mag = {}
    for c in range(3):
        m = compute_psd_metrics(ch_dark[c])
        nf_rms = np.sqrt(m["noise_psd"] * FS_TOD)
        dark_nf_mag[c] = nf_rms
        dark_summary["channels"][f"ch{c}"] = {
            "n_samples": int(ch_dark[c].shape[0]),
            "n_fft": int(m["n_fft"]),
            "noise_psd_db_counts2_hz": pcts(10.0 * np.log10(np.maximum(m["noise_psd"], 1e-30))),
            "noise_rms_counts": pcts(nf_rms),
            "carrier_dc_residual_counts": pcts(m["carrier_mag"]),
            "clipped_resonators": int(np.sum(m["max_abs"] >= CLIP_THRESH)),
        }
    report["regimes"]["dark_noise_floor"] = dark_summary
    print(f"  dark ch0 noise_rms P50={dark_summary['channels']['ch0']['noise_rms_counts']['p50']} ch1 P50={dark_summary['channels']['ch1']['noise_rms_counts']['p50']} ch2 P50={dark_summary['channels']['ch2']['noise_rms_counts']['p50']}", flush=True)

    # --- Regime 2: Single-Tone (res[500]) ---
    print("[2/4] Single-tone (res[250])...", flush=True)
    w_single0 = synth_comb(np.array([ks0[250]]), seed=10)
    w_single1 = synth_comb(np.array([ks1[250]]), seed=11)
    set_ctrl_seq([(0x00020780, 10)])
    write_dac_bram(0x80090000, w_single0)
    write_dac_bram(0x800A0000, w_single1)
    ch_1t, meta_1t = capture_xdma_in_memory(args.duration_s, 3, ctrl_tx=0x00020789)
    single_summary = {"transport": meta_1t, "target_res_idx": 250, "target_freq_mhz_ch0": round(float(f_rf0[250] / 1e6), 4), "channels": {}}
    active_analog_chs = []
    for c in range(3):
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
        has_analog = bool(peak_idx == 250 and peak_over_off_med_db >= 20.0)
        if has_analog:
            active_analog_chs.append(c)
        single_summary["channels"][f"ch{c}"] = {
            "analog_loopback_detected": has_analog,
            "peak_res_idx": peak_idx,
            "target_mag": round(float(mag[250]), 2),
            "off_tone_med_mag": round(off_med, 2),
            "off_tone_max_mag": round(off_max, 2),
            "off_tone_max_idx": off_max_idx,
            "peak_over_off_med_db": round(float(peak_over_off_med_db), 2),
            "adj_bin_crosstalk_dbc": round(float(20.0 * np.log10(max(adj_max, 1e-12) / max(mag[250], 1e-12))), 2),
            "max_off_tone_crosstalk_dbc": round(float(20.0 * np.log10(max(off_max, 1e-12) / max(mag[250], 1e-12))), 2),
            "target_raw_tod_snr_dbc_hz": round(float(m["raw_snr_dbc_hz"][250]), 2),
            "clipped_resonators": int(np.sum(m["max_abs"] >= CLIP_THRESH)),
        }
    report["regimes"]["single_tone"] = single_summary
    report["active_analog_loopback_channels"] = active_analog_chs
    report["active_analog_loopback_count"] = len(active_analog_chs)
    print(f"  single-tone analog_chs={active_analog_chs} ch0 peak={single_summary['channels']['ch0']['peak_res_idx']} (+{single_summary['channels']['ch0']['peak_over_off_med_db']} dB, SNR={single_summary['channels']['ch0']['target_raw_tod_snr_dbc_hz']} dBc/Hz) ch1 peak={single_summary['channels']['ch1']['peak_res_idx']} (+{single_summary['channels']['ch1']['peak_over_off_med_db']} dB, SNR={single_summary['channels']['ch1']['target_raw_tod_snr_dbc_hz']} dBc/Hz)", flush=True)

    # --- Regime 3: Sparse 3-Tone (res[0, 500, 999]) ---
    print("[3/4] Sparse 3-tone (res[0, 500, 999])...", flush=True)
    idxs_3 = [0, 500, 999]
    set_ctrl_seq([(0x00020780, 10)])
    write_dac_bram(0x80090000, synth_comb(ks0[idxs_3], seed=20))
    write_dac_bram(0x800A0000, synth_comb(ks1[idxs_3], seed=21))
    ch_3t, meta_3t = capture_xdma_in_memory(args.duration_s, 3, ctrl_tx=0x00020789)
    sparse_summary = {"transport": meta_3t, "target_res_indices": idxs_3, "channels": {}}
    for c in range(3):
        m = compute_psd_metrics(ch_3t[c])
        mag = m["carrier_mag"]
        off_mask = np.ones(1000, dtype=bool)
        for ti in idxs_3:
            off_mask[ti] = False
        off_med = float(np.median(mag[off_mask]))
        off_max = float(np.max(mag[off_mask]))
        tones_d = {}
        f_grid = f_rf0 if c == 0 else f_rf1
        for ti in idxs_3:
            tones_d[str(ti)] = {
                "freq_mhz": round(float(f_grid[ti] / 1e6), 4),
                "carrier_mag": round(float(mag[ti]), 2),
                "peak_over_off_med_db": round(float(20.0 * np.log10(max(mag[ti], 1e-12) / max(off_med, 1e-12))), 2),
                "raw_tod_snr_dbc_hz": round(float(m["raw_snr_dbc_hz"][ti]), 2),
            }
        top3 = sorted(np.argsort(mag)[-3:].tolist())
        sparse_summary["channels"][f"ch{c}"] = {
            "top3_detected_indices": top3,
            "exact_top3_match": bool(top3 == idxs_3),
            "off_tone_med_mag": round(off_med, 2),
            "off_tone_max_mag": round(off_max, 2),
            "tones": tones_d,
            "clipped_resonators": int(np.sum(m["max_abs"] >= CLIP_THRESH)),
        }
    report["regimes"]["sparse_3_tone"] = sparse_summary
    for c in active_analog_chs:
        cs = sparse_summary["channels"][f"ch{c}"]
        print(f"  3-tone ch{c} match={cs['exact_top3_match']} SNRs={[cs['tones'][str(i)]['raw_tod_snr_dbc_hz'] for i in idxs_3]}", flush=True)

    # --- Regime 4: Full 1,000-Tone Comb (also restores standard comb in DAC0/DAC1) ---
    print("[4/4] Full 1,000-tone comb (Newman phase)...", flush=True)
    w1k0 = synth_comb(ks0, seed=42)
    w1k1 = synth_comb(ks1, seed=99)
    papr0_db = float(20.0 * np.log10(np.max(np.abs(w1k0)) / np.sqrt(np.mean(np.abs(w1k0) ** 2))))
    papr1_db = float(20.0 * np.log10(np.max(np.abs(w1k1)) / np.sqrt(np.mean(np.abs(w1k1) ** 2))))
    set_ctrl_seq([(0x00020780, 10)])
    write_dac_bram(0x80090000, w1k0)
    write_dac_bram(0x800A0000, w1k1)
    ch_1k, meta_1k = capture_xdma_in_memory(args.duration_s, 3, ctrl_tx=0x00020789)
    comb_summary = {
        "transport": meta_1k,
        "comb_papr_db": {"dac0": round(papr0_db, 2), "dac1": round(papr1_db, 2)},
        "channels": {},
    }
    for c in range(3):
        m = compute_psd_metrics(ch_1k[c])
        mag = m["carrier_mag"]
        c_over_nf_db = 20.0 * np.log10(np.maximum(mag, 1e-12) / np.maximum(dark_nf_mag[c], 1e-12))
        n_valid = int(np.sum(c_over_nf_db >= 20.0))
        failed_idxs = np.where(c_over_nf_db < 20.0)[0].tolist()
        comb_summary["channels"][f"ch{c}"] = {
            "analog_loopback_channel": c in active_analog_chs,
            "carrier_mag": pcts(mag),
            "carrier_over_dark_nf_db": pcts(c_over_nf_db),
            "raw_tod_snr_dbc_hz": pcts(m["raw_snr_dbc_hz"]),
            "valid_resonators_gt_20db": n_valid,
            "valid_ratio": round(n_valid / 1000.0, 4),
            "failed_resonator_count": len(failed_idxs),
            "failed_resonator_sample": failed_idxs[:10],
            "clipped_resonators": int(np.sum(m["max_abs"] >= CLIP_THRESH)),
            "note": "Raw measured electronic loopback values only; no unmeasured attenuation de-embedding claimed as measured.",
        }
    report["regimes"]["comb_1000_tone"] = comb_summary

    # Overall status evaluation on detected physical analog loopback channels + all 4 transport captures
    all_transport_pass = all(
        report["regimes"][r]["transport"]["verifier_status"] == "PASS"
        for r in ["dark_noise_floor", "single_tone", "sparse_3_tone", "comb_1000_tone"]
    )
    rf_pass = len(active_analog_chs) >= 1 and all(
        sparse_summary["channels"][f"ch{c}"]["exact_top3_match"]
        and comb_summary["channels"][f"ch{c}"]["valid_ratio"] >= 0.99
        and comb_summary["channels"][f"ch{c}"]["clipped_resonators"] == 0
        for c in active_analog_chs
    )
    report["status"] = "PASS" if (all_transport_pass and rf_pass) else "FAIL"
    report["transport_all_pass"] = all_transport_pass
    report["rf_loopback_pass"] = rf_pass

    with open(args.out, "w") as f:
        json.dump(report, f, indent=2)

    print("=== A3 RF LOOPBACK SUMMARY ===")
    print(f"status={report['status']} transport_all_pass={all_transport_pass} rf_loopback_pass={rf_pass} analog_chs={active_analog_chs}")
    for c in active_analog_chs:
        cb = comb_summary["channels"][f"ch{c}"]
        print(f"  1000-comb ch{c}: valid={cb['valid_resonators_gt_20db']}/1000 ({cb['valid_ratio']*100:.2f}%), raw_SNR P10/P50/P90={cb['raw_tod_snr_dbc_hz']['p10']}/{cb['raw_tod_snr_dbc_hz']['p50']}/{cb['raw_tod_snr_dbc_hz']['p90']} dBc/Hz, C/NF P50={cb['carrier_over_dark_nf_db']['p50']} dB, clipped={cb['clipped_resonators']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
