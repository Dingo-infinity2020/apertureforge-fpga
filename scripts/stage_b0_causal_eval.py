#!/usr/bin/env python3
"""Stage B0 Causal Fixed-Point FIR & B1 Compatibility Evaluation (MODEL ONLY).

Addresses Codex 2026-12-13 review items without modifying or overwriting the legacy
stage_b0_ref_model.py report:
  - Evaluates causal fixed-point FIR decimators (int18 PFB input x int16 taps >> shift -> int32)
    with exact group-delay index alignment (no centered mode="same" half-sample ambiguity).
  - Compares 24-tap (360 kHz), 32-tap even (490 kHz, Kaiser beta=7.5), and 31-tap odd
    (490 kHz, Kaiser beta=7.5, exact integer group delay = 15 input samples = 5.000 us = 5 output samples).
  - Sweeps passband edge [0..280 kHz], worst-case aliasing (>= 720 kHz), adjacent-tone crosstalk
    (300 kHz, 750 kHz, 1.0 MHz, 1.5 MHz), and sub-sample decimation phases (0, 1, 2) on
    standard (2 us / 25 us) and fast (1 us / 10 us) KIDs pulses.
  - Emits explicit B1 variable-packet compatibility checklist for KU5P monitor, af_xdma_read, and decoder.

Strict provenance: MODEL ONLY (no RTL sim or board hardware claims).
"""
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Dict, List

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stage_b0_ref_model import (
    FS_IN_HZ,
    design_fir_kaiser_lpf,
    eval_filter_response,
    make_kids_pulse_train,
    quantize_taps_s16,
)


def causal_fixed_point_decimate(
    iq_float: np.ndarray,
    h_q_float: np.ndarray,
    shift: int,
    dec: int,
    phase_offset: int,
    in_scale: float = 65536.0,
) -> np.ndarray:
    """Bit-accurate causal fixed-point FIR decimation:
    int18 PFB input * int16 taps -> int48 acc -> arithmetic right-shift -> int32 output.
    """
    h_int = np.round(h_q_float * (1 << shift)).astype(np.int64)
    re_in = np.clip(np.round(iq_float.real * in_scale), -(1 << 17), (1 << 17) - 1).astype(np.int64)
    im_in = np.clip(np.round(iq_float.imag * in_scale), -(1 << 17), (1 << 17) - 1).astype(np.int64)
    y_re = np.convolve(re_in, h_int, mode="full")[: len(re_in)] >> shift
    y_im = np.convolve(im_in, h_int, mode="full")[: len(im_in)] >> shift
    y_re_d = y_re[phase_offset::dec].astype(np.float64) / in_scale
    y_im_d = y_im[phase_offset::dec].astype(np.float64) / in_scale
    return y_re_d + 1j * y_im_d


def eval_candidate(name: str, num_taps: int, cutoff_hz: float, beta: float, dec: int = 3) -> Dict:
    h_f = design_fir_kaiser_lpf(num_taps, cutoff_hz, FS_IN_HZ, beta)
    h_q, shift = quantize_taps_s16(h_f)
    resp_q = eval_filter_response(h_q, FS_IN_HZ, dec=dec, f_pass_hz=280_000.0)
    gd_in_samples = (num_taps - 1) / 2.0
    gd_us = gd_in_samples / FS_IN_HZ * 1e6

    # Adjacent-tone attenuation at key offsets (300 kHz, 750 kHz, 1.0 MHz, 1.5 MHz)
    n_fft = 65536
    H = np.fft.rfft(h_q, n=n_fft)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / FS_IN_HZ)
    mag_db = 20.0 * np.log10(np.maximum(np.abs(H), 1e-12))
    adj_rej = {}
    for f_khz in [280, 300, 720, 750, 1000, 1500]:
        idx = int(np.argmin(np.abs(freqs - f_khz * 1e3)))
        adj_rej[f"{f_khz}_khz_db"] = round(float(mag_db[idx]), 2)

    # Pulse fidelity across decimation phases (0, 1, 2) with exact causal group-delay alignment
    n_samples = 6000  # 2,000 us @ 3 MSPS
    pulse_profiles = {
        "std_2us_25us": (500.0, 0.35, 2.0, 25.0),
        "fast_1us_10us": (500.0, 0.35, 1.0, 10.0),
    }
    pulse_results = {}
    for pname, (t0_us, peak_rad, tr_us, td_us) in pulse_profiles.items():
        iq_clean, _ = make_kids_pulse_train(n_samples, FS_IN_HZ, [(t0_us, peak_rad, tr_us, td_us)])
        iq_adj, _ = make_kids_pulse_train(
            n_samples, FS_IN_HZ, [(t0_us, peak_rad, tr_us, td_us)],
            adj_tone_hz=750_000.0, adj_tone_amp=1.0
        )
        true_t_pk = t0_us + tr_us * math.log(1.0 + td_us / tr_us)
        phase_scan = []
        for ph_off in range(dec):
            y_fp = causal_fixed_point_decimate(iq_clean, h_q, shift, dec, ph_off)
            y_adj = causal_fixed_point_decimate(iq_adj, h_q, shift, dec, ph_off)
            # Causal timestamp alignment: subtract exact group delay
            t_aligned_us = (np.arange(len(y_fp), dtype=np.float64) * dec + ph_off - gd_in_samples) / FS_IN_HZ * 1e6
            win = (t_aligned_us >= t0_us - 40.0) & (t_aligned_us <= t0_us + 120.0)
            ph_w = np.angle(y_fp[win])
            t_w = t_aligned_us[win]
            ipk = int(np.argmax(ph_w))
            got_pk = float(ph_w[ipk])
            got_t_pk = float(t_w[ipk])
            pk_err_pct = abs(got_pk - peak_rad) / peak_rad * 100.0
            t_err_us = got_t_pk - true_t_pk

            blank = (t_aligned_us >= 150.0) & (t_aligned_us <= 350.0)
            quant_rms = float(np.sqrt(np.mean(np.angle(y_fp[blank]) ** 2)))
            adj_rms = float(np.sqrt(np.mean(np.angle(y_adj[blank]) ** 2)))
            phase_scan.append({
                "phase_offset": ph_off,
                "peak_err_pct": round(pk_err_pct, 4),
                "t_peak_err_us": round(t_err_us, 4),
                "quant_blank_rms_rad": round(quant_rms, 7),
                "adj_750khz_blank_rms_rad": round(adj_rms, 6),
            })
        pulse_results[pname] = {
            "worst_peak_err_pct": round(max(x["peak_err_pct"] for x in phase_scan), 4),
            "worst_abs_t_err_us": round(max(abs(x["t_peak_err_us"]) for x in phase_scan), 4),
            "worst_adj_750khz_rms_rad": round(max(x["adj_750khz_blank_rms_rad"] for x in phase_scan), 6),
            "phase_scan": phase_scan,
        }

    return {
        "name": name,
        "num_taps": num_taps,
        "odd_length_exact_integer_gd": bool(num_taps % 2 == 1),
        "cutoff_hz": cutoff_hz,
        "kaiser_beta": beta,
        "s16_shift": shift,
        "group_delay_in_samples": gd_in_samples,
        "group_delay_us": round(gd_us, 4),
        "response_s16": resp_q,
        "key_freq_response_db": adj_rej,
        "causal_fixed_point_pulses": pulse_results,
    }


def main() -> int:
    report = {
        "stage": "STAGE_B0_CAUSAL_FIXED_POINT_MODEL",
        "provenance": "MODEL_ONLY",
        "detector_status": "DETECTOR_NOT_VERIFIED",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fs_in_hz": FS_IN_HZ,
        "fs_out_hz": FS_IN_HZ / 3.0,
        "candidates": [
            eval_candidate("legacy_24tap_360khz", 24, 360_000.0, 7.5, dec=3),
            eval_candidate("codex_32tap_490khz_even", 32, 490_000.0, 7.5, dec=3),
            eval_candidate("recommended_31tap_490khz_odd", 31, 490_000.0, 7.5, dec=3),
        ],
        "b1_packet_and_compatibility_checklist": {
            "4tone_1msps_128step_frame_bytes": 32 + 4 * 128 * 8,
            "1tone_1msps_128step_frame_bytes": 32 + 1 * 128 * 8,
            "4tone_pps": 1_000_000.0 / 128.0,
            "4tone_rate_mb_s": round((32 + 4 * 128 * 8) * (1_000_000.0 / 128.0) / 1e6, 3),
            "4tone_600s_total_packets": int(round(600.0 * (1_000_000.0 / 128.0))),
            "4tone_600s_total_gb": round(600.0 * (1_000_000.0 / 128.0) * (32 + 4 * 128 * 8) / 1e9, 3),
            "16frame_coalesced_bytes_4tone": 16 * (32 + 4 * 128 * 8),
            "required_updates_before_b1_board": [
                "rtl/af_r5_array_tod_mon.sv: parameterize or parse n_chans/n_time_steps/frame_beats dynamically instead of hardcoding 1000/1/251",
                "scripts/af_xdma_read.c: add variable frame_len/batch parsing (do not assume fixed 8032 B or full 16-frame EOP batches under 1 ms idle flush)",
                "scripts/icd_v12_codec.py: support Stage B multi-time-step (n_time_steps=128) framing alongside Stage A regression",
            ],
        },
    }
    out_path = Path("reports/kids-stage-b0-causal-model-20261213-01.json")
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    for c in report["candidates"]:
        r = c["response_s16"]
        p1 = c["causal_fixed_point_pulses"]["std_2us_25us"]
        p2 = c["causal_fixed_point_pulses"]["fast_1us_10us"]
        print(
            f"{c['name']}: taps={c['num_taps']} gd={c['group_delay_us']}us "
            f"ripple={r['passband_ripple_db']}dB alias_rej={r['worst_alias_rejection_db']}dB "
            f"std_pk_err={p1['worst_peak_err_pct']}% std_t_err={p1['worst_abs_t_err_us']}us "
            f"fast_pk_err={p2['worst_peak_err_pct']}% adj750k_rms={p1['worst_adj_750khz_rms_rad']}"
        )
    print(f"WROTE {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
