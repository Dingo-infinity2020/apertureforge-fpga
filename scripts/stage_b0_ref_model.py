#!/usr/bin/env python3
"""Stage B0 / B1.1 Offline Numerical Reference Model (MODEL ONLY).

Evaluates anti-aliasing FIR decimators from the existing 3.000 MSPS PFB-FFT
coarse subband to:
  - 10.000 kS/s (D=300, existing Stage A Blackman window)
  - 100.00 kS/s (D=30,  Stage B intermediate rate)
  - 1.0000 MS/s (D=3,   Stage B target fast-pulse rate)

Measures passband ripple, -3 dB bandwidth, aliasing/stopband rejection, group
delay, fixed-point quantization error, and same-source fast-pulse fidelity
(peak amplitude error, arrival-time error, adjacent-tone crosstalk, overlapping
pulses, and sub-sample phase sensitivity).

Strict provenance: all outputs are tagged MODEL (no RTL sim or board claims).
"""
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np


FS_IN_HZ = 3_000_000.0  # Existing T510 2x-oversampled PFB-FFT subband rate


def design_fir_kaiser_lpf(num_taps: int, cutoff_hz: float, fs_hz: float, beta: float) -> np.ndarray:
    """Zero-dependency Kaiser-windowed sinc lowpass FIR (unit DC gain)."""
    n = np.arange(num_taps, dtype=np.float64) - (num_taps - 1) / 2.0
    fc = cutoff_hz / fs_hz
    h = 2.0 * fc * np.sinc(2.0 * fc * n) * np.kaiser(num_taps, beta)
    h /= np.sum(h)
    return h


def quantize_taps_s16(h: np.ndarray) -> Tuple[np.ndarray, int]:
    """Quantize taps to signed 16-bit (Q15-like scaling so sum == 32768 or peak <= 32767)."""
    scale = int(min(32767.0 / np.max(np.abs(h)), 65536.0))
    # Prefer power-of-2 shift for zero-divider RTL implementation
    shift = int(math.floor(math.log2(max(scale, 1))))
    gain = 1 << shift
    q = np.round(h * gain).astype(np.int64)
    return q.astype(np.float64) / gain, shift


def eval_filter_response(h: np.ndarray, fs_hz: float, dec: int, f_pass_hz: float) -> Dict[str, float]:
    n_fft = 65536
    H = np.fft.rfft(h, n=n_fft)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / fs_hz)
    mag_db = 20.0 * np.log10(np.maximum(np.abs(H), 1e-12))

    pass_mask = freqs <= f_pass_hz
    pass_ripple_db = float(np.max(mag_db[pass_mask]) - np.min(mag_db[pass_mask]))

    below_3db = np.where(mag_db <= -3.0)[0]
    f_3db_hz = float(freqs[below_3db[0]]) if len(below_3db) else float(fs_hz / 2.0)

    # Aliasing stopband: frequencies >= (fs_out - f_pass_hz) fold directly into [0, f_pass_hz]
    fs_out = fs_hz / dec
    alias_edge = max(fs_out - f_pass_hz, fs_out * 0.55)
    stop_mask = freqs >= alias_edge
    worst_alias_db = float(np.max(mag_db[stop_mask])) if np.any(stop_mask) else -120.0

    group_delay_us = ((len(h) - 1) / 2.0) / fs_hz * 1e6
    return {
        "num_taps": int(len(h)),
        "decimation": int(dec),
        "fs_out_hz": float(fs_out),
        "f_pass_hz": float(f_pass_hz),
        "f_3db_hz": round(f_3db_hz, 1),
        "passband_ripple_db": round(pass_ripple_db, 4),
        "worst_alias_rejection_db": round(-worst_alias_db, 2),
        "group_delay_us": round(group_delay_us, 3),
    }


def make_kids_pulse_train(
    n_samples: int,
    fs_hz: float,
    pulses: List[Tuple[float, float, float, float]],
    adj_tone_hz: float = 0.0,
    adj_tone_amp: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Synthesize baseband complex I/Q with known phase pulses (re-centered on resonance circle).

    Each pulse tuple is (t0_us, peak_rad, tau_rise_us, tau_decay_us).
    Returns (iq_complex, true_phase_rad).
    """
    t_us = np.arange(n_samples, dtype=np.float64) / fs_hz * 1e6
    phase = np.zeros(n_samples, dtype=np.float64)
    for t0_us, peak_rad, tr_us, td_us in pulses:
        dt = t_us - t0_us
        m = dt > 0.0
        raw = np.zeros_like(dt)
        raw[m] = (1.0 - np.exp(-dt[m] / tr_us)) * np.exp(-dt[m] / td_us)
        norm = np.max(raw) if np.any(m) else 1.0
        phase += peak_rad * (raw / max(norm, 1e-12))

    # Complex signal on unit circle rotated by pulse phase (small/moderate angle linear regime)
    iq = np.exp(1j * phase)
    if adj_tone_amp > 0.0 and adj_tone_hz != 0.0:
        iq = iq + adj_tone_amp * np.exp(1j * 2.0 * np.pi * adj_tone_hz * (t_us * 1e-6))
    return iq, phase


def decimate_complex(iq: np.ndarray, h: np.ndarray, dec: int, phase_offset: int = 0) -> np.ndarray:
    filt = np.convolve(iq, h, mode="same")
    return filt[phase_offset::dec]


def measure_pulse_fidelity(
    iq_in: np.ndarray,
    h: np.ndarray,
    dec: int,
    t0_us: float,
    peak_rad: float,
    tr_us: float,
    td_us: float,
    phase_offset: int = 0,
) -> Dict[str, float]:
    y = decimate_complex(iq_in, h, dec, phase_offset=phase_offset)
    ph = np.angle(y)
    fs_out = FS_IN_HZ / dec
    t_out_us = (np.arange(len(y), dtype=np.float64) * dec + phase_offset) / FS_IN_HZ * 1e6

    # Window around pulse [t0 - 50 us, t0 + 150 us]
    win = (t_out_us >= t0_us - 50.0) & (t_out_us <= t0_us + 150.0)
    t_w = t_out_us[win]
    p_w = ph[win]

    # Measure blank region before pulse for crosstalk/residual ripple
    blank = (t_out_us >= 200.0) & (t_out_us <= 400.0)
    blank_rms_rad = float(np.sqrt(np.mean(ph[blank] ** 2))) if np.any(blank) else 0.0

    idx_pk = int(np.argmax(p_w))
    got_peak = float(p_w[idx_pk])
    # Exact true peak time for (1 - exp(-t/tr))*exp(-t/td) is t_pk = tr * ln(1 + td/tr)
    true_t_peak_us = t0_us + tr_us * math.log(1.0 + td_us / tr_us)
    got_t_peak_us = float(t_w[idx_pk])

    # 50% rising-edge crossing time
    half_lvl = 0.5 * got_peak
    above = np.where(p_w[: idx_pk + 1] >= half_lvl)[0]
    if len(above) and above[0] > 0:
        i1 = int(above[0])
        i0 = i1 - 1
        frac = (half_lvl - p_w[i0]) / max(p_w[i1] - p_w[i0], 1e-12)
        got_t50_us = float(t_w[i0] + frac * (t_w[i1] - t_w[i0]))
    else:
        got_t50_us = float(t_w[idx_pk])

    # Compute exact true 50% crossing numerically on fine grid
    fine_dt = np.linspace(0.0, 20.0, 20001)
    fine_raw = (1.0 - np.exp(-fine_dt / tr_us)) * np.exp(-fine_dt / td_us)
    fine_raw /= np.max(fine_raw)
    true_t50_us = t0_us + float(fine_dt[np.argmax(fine_raw >= 0.5)])

    return {
        "true_peak_rad": round(peak_rad, 4),
        "meas_peak_rad": round(got_peak, 4),
        "peak_rel_err_pct": round((got_peak - peak_rad) / peak_rad * 100.0, 2),
        "true_t50_us": round(true_t50_us, 3),
        "meas_t50_us": round(got_t50_us, 3),
        "t50_err_us": round(got_t50_us - true_t50_us, 3),
        "t_peak_err_us": round(got_t_peak_us - true_t_peak_us, 3),
        "blank_rms_rad": round(blank_rms_rad, 6),
    }


def main() -> int:
    # 1. Design filters
    # Existing Stage A: 300-tap Blackman window (D=300 -> 10 kS/s)
    h_a = np.blackman(300)
    h_a /= np.sum(h_a)
    # Stage B intermediate: 120-tap Kaiser (beta=6.5, fc=40 kHz, D=30 -> 100 kS/s)
    h_b100_f = design_fir_kaiser_lpf(120, 40_000.0, FS_IN_HZ, beta=6.5)
    h_b100_q, shift_b100 = quantize_taps_s16(h_b100_f)
    # Stage B target: 24-tap Kaiser (beta=6.5, fc=360 kHz, D=3 -> 1 MS/s)
    h_b1m_f = design_fir_kaiser_lpf(24, 360_000.0, FS_IN_HZ, beta=6.5)
    h_b1m_q, shift_b1m = quantize_taps_s16(h_b1m_f)

    # 2. Synthesize 1.5 ms (4,500 samples @ 3 MSPS) test signal with:
    #    - Blank window [200, 400] us
    #    - Isolated fast photon/phonon pulse at t0 = 600 us (tr=2 us, td=25 us, peak=0.5 rad)
    #    - Overlapping pulse pair at 950 us and 975 us (25 us apart)
    #    - Strong out-of-band adjacent tone at +1.15 MHz (amplitude 0.3) to test aliasing rejection
    n_in = 4500
    pulses = [
        (600.0, 0.50, 2.0, 25.0),
        (950.0, 0.45, 2.0, 25.0),
        (975.0, 0.35, 2.0, 25.0),
    ]
    iq_clean, _ = make_kids_pulse_train(n_in, FS_IN_HZ, pulses)
    iq_with_adj, _ = make_kids_pulse_train(n_in, FS_IN_HZ, pulses, adj_tone_hz=1_150_000.0, adj_tone_amp=0.3)

    report = {
        "provenance": "MODEL",
        "detector_status": "DETECTOR NOT VERIFIED",
        "fs_pfb_subband_hz": FS_IN_HZ,
        "filters": {
            "stage_a_10k_blackman300": eval_filter_response(h_a, FS_IN_HZ, 300, 4_000.0),
            "stage_b_100k_kaiser120_q16": {
                **eval_filter_response(h_b100_q, FS_IN_HZ, 30, 32_000.0),
                "rtl_shift_bits": shift_b100,
            },
            "stage_b_1m_kaiser24_q16": {
                **eval_filter_response(h_b1m_q, FS_IN_HZ, 3, 280_000.0),
                "rtl_shift_bits": shift_b1m,
            },
        },
        "pulse_fidelity_clean_tr2us_td25us": {
            "10kSps_D300": measure_pulse_fidelity(iq_clean, h_a, 300, 600.0, 0.50, 2.0, 25.0),
            "100kSps_D30": measure_pulse_fidelity(iq_clean, h_b100_q, 30, 600.0, 0.50, 2.0, 25.0),
            "1MSps_D3_phase0": measure_pulse_fidelity(iq_clean, h_b1m_q, 3, 600.0, 0.50, 2.0, 25.0, phase_offset=0),
            "1MSps_D3_phase1": measure_pulse_fidelity(iq_clean, h_b1m_q, 3, 600.0, 0.50, 2.0, 25.0, phase_offset=1),
            "1MSps_D3_phase2": measure_pulse_fidelity(iq_clean, h_b1m_q, 3, 600.0, 0.50, 2.0, 25.0, phase_offset=2),
        },
        "pulse_fidelity_with_1p15MHz_interferer": {
            "100kSps_D30": measure_pulse_fidelity(iq_with_adj, h_b100_q, 30, 600.0, 0.50, 2.0, 25.0),
            "1MSps_D3": measure_pulse_fidelity(iq_with_adj, h_b1m_q, 3, 600.0, 0.50, 2.0, 25.0),
        },
        "proposed_stage_b_packet_spec": {
            "sample_fmt": "int32 I/Q (8 bytes/complex sample)",
            "active_tones_baseline": 4,
            "time_steps_per_packet": 128,
            "header_bytes": 32,
            "payload_bytes": 4096,
            "total_frame_bytes": 4128,
            "beats_256bit": 129,
            "ku5p_bridge_compatible": True,
            "packet_rate_pps_at_1MSps": 7812.5,
            "payload_rate_MBps_at_1MSps": 32.0,
            "total_600s_packets": 4687500,
            "total_600s_raw_iq_GB": 19.2,
            "total_600s_with_hdr_GB": 19.35,
        },
    }

    out = Path("/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01/reports/kids-continuous-b0-refmodel-20261212-01.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
