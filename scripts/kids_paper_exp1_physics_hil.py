#!/usr/bin/env python3
"""
ApertureForge Stage B6 — Experiment 1:
Physics-Realistic 1,024-Channel MKID Hardware-in-the-Loop (HIL) Scientific Evaluation
Runs directly against live KU5P AF000012 over 100GbE (ens9f0np0 -> KU5P -> 100GbE UDP event return):
  - Exp 1A: Energy Resolution (R = E / dE FWHM), Fixed-Point Quantization Loss (KU5P HW vs FP64
            optimal matched filter), and Arrival-Time Precision (integer peak vs sub_sample_q12)
            across 6 SNR levels under realistic IQ loop + TLS 1/f + HEMT white noise.
  - Exp 1B: Live Online Threshold Sweep (ROC: Detection Efficiency vs False-Trigger Rate) using
            UDP 0xC001 control frames without reprogramming the FPGA.
  - Exp 1C: Photon Count-Rate & Pile-Up / Deadtime Efficiency Curve vs analytical non-paralyzable
            deadtime model 1 / (1 + lambda * tau_d).
"""
import argparse
import json
import math
import pathlib
import socket
import struct
import sys
import time
import numpy as np

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import kids1_1024ch_ref_model as ref  # noqa: E402

FS_CH_HZ = 250_000_000.0 / 1024.0  # 244,140.625 Hz per channel (dt = 4.096 us)
DT_US = 1e6 / FS_CH_HZ             # 4.096 us
TAU_QP = 3.5                       # Quasiparticle recombination decay (samples = 14.3 us)
TAU_RISE = 0.35                    # Resonator ring-up time (samples)
N_CHANS = 1024
N_TAPS = 16


def parse_event_32b(raw: bytes):
    (
        magic_ver,
        chan_id,
        cfg_epoch,
        qflags,
        arrival_idx,
        peak_amp,
        sub_q12,
        pre_hi,
        post_hi,
        stream_id,
        ev_seq,
    ) = struct.unpack("<HHHHQihhhHI", raw)
    return {
        "ch": chan_id,
        "cfg_epoch": cfg_epoch,
        "qflags": qflags,
        "t": arrival_idx,
        "amp": peak_amp,
        "sub_q12": sub_q12,
        "pre": pre_hi,
        "post": post_hi,
        "seq": ev_seq,
        "hex": raw[::-1].hex(),
    }


def make_pink_noise(rng: np.random.Generator, n_t: int, n_ch: int, sigma_pink: float) -> np.ndarray:
    """Generate realistic TLS 1/f^0.5 phase noise via FFT spectral shaping (zero-mean per channel)."""
    if sigma_pink <= 0:
        return np.zeros((n_t, n_ch), dtype=np.float64)
    w = rng.standard_normal((n_t, n_ch))
    F = np.fft.rfft(w, axis=0)
    freqs = np.fft.rfftfreq(n_t)
    scale = np.zeros_like(freqs)
    scale[1:] = 1.0 / np.sqrt(freqs[1:])
    F *= scale[:, None]
    pink = np.fft.irfft(F, n=n_t, axis=0)
    std = np.std(pink, axis=0, keepdims=True)
    std = np.where(std > 1e-9, std, 1.0)
    return pink / std * sigma_pink


def pulse_shape(dt_samples: np.ndarray) -> np.ndarray:
    """Bi-exponential MKID quasiparticle pulse template (peak normalized to 1.0)."""
    y = np.zeros_like(dt_samples, dtype=np.float64)
    m = dt_samples >= 0.0
    t = dt_samples[m]
    raw = np.exp(-t / TAU_QP) - np.exp(-t / TAU_RISE)
    # Normalize peak to 1.0
    t_pk = (TAU_QP * TAU_RISE / (TAU_QP - TAU_RISE)) * math.log(TAU_QP / TAU_RISE)
    pk = math.exp(-t_pk / TAU_QP) - math.exp(-t_pk / TAU_RISE)
    y[m] = raw / pk
    return y


class KU5PClient:
    def __init__(self, local_ip="10.100.0.1", local_port=40001, fpga_ip="10.100.0.6", fpga_port=40001):
        self.fpga_addr = (fpga_ip, fpga_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
        self.sock.bind((local_ip, local_port))
        self.sock.settimeout(0.02)
        self.flush()

    def flush(self):
        while True:
            try:
                self.sock.recvfrom(9000)
            except socket.timeout:
                break

    def send_and_collect(self, datagrams, expected_min=0, pace_us=180.0, tail_wait_s=0.18):
        self.flush()
        rx = []
        t0 = time.perf_counter()
        pace_s = pace_us * 1e-6
        for idx, dg in enumerate(datagrams):
            self.sock.sendto(dg, self.fpga_addr)
            if pace_s > 0:
                target = t0 + (idx + 1) * pace_s
                while time.perf_counter() < target:
                    pass
            # Drain socket periodically so kernel buffer never overflows during large runs
            if (idx & 7) == 7:
                while True:
                    try:
                        data, _ = self.sock.recvfrom(9000)
                        if len(data) == 32:
                            rx.append(parse_event_32b(data))
                    except socket.timeout:
                        break

        deadline = time.perf_counter() + tail_wait_s
        while time.perf_counter() < deadline:
            try:
                data, _ = self.sock.recvfrom(9000)
                if len(data) == 32:
                    rx.append(parse_event_32b(data))
                    if expected_min > 0 and len(rx) >= expected_min:
                        deadline = min(deadline, time.perf_counter() + 0.05)
            except socket.timeout:
                continue
        return rx

    def close(self):
        self.sock.close()


def build_data_datagrams(iq_i16: np.ndarray, seq_start: int, sample_idx_start: int, cfg_epoch: int):
    """Pack (n_t, 1024, 2) int16 IQ array into 8,224-byte jumbo ICD v1.1 UDP datagrams (2 steps/pkt)."""
    n_t = iq_i16.shape[0]
    assert n_t % 2 == 0 and iq_i16.shape[1] == N_CHANS and iq_i16.shape[2] == 2
    dgs = []
    seq = seq_start
    for t in range(0, n_t, 2):
        hdr = ref.pack_hdr(0x0001, ref.FLAG_DATA, seq, sample_idx_start + t, cfg_epoch, 0, N_CHANS, 2)
        pay = iq_i16[t : t + 2].astype("<i2", copy=False).tobytes()
        assert len(pay) == 8192
        dgs.append(hdr + pay)
        seq += 1
    return dgs, seq


def build_all_chan_cfg_datagrams(thetas, i0s, q0s, thresholds, cfg_epoch):
    """Pack all 1,024 channel configs into 0xC001 UDP control frames (128 channels/frame -> 8 frames)."""
    dgs = []
    for base in range(0, N_CHANS, 128):
        entries = []
        for c in range(base, min(base + 128, N_CHANS)):
            entries.append(ref.make_chan_entry(c, float(thetas[c]), int(i0s[c]), int(q0s[c]), int(thresholds[c])))
        pkt = ref.pack_chan_cfg_pkt(entries, cfg_epoch=cfg_epoch)
        dgs.append(pkt["header"] + pkt["payload"])
    return dgs


def run_fp64_matched_filter(proj_f64: np.ndarray, coeffs_f64: np.ndarray):
    """Exact floating-point causal matched filter matching af_kids_fir: y[t] = sum_{k=0..15} x[t-k]*c[k]/4096."""
    n_t, _ = proj_f64.shape
    out = np.zeros_like(proj_f64)
    k_hw_scale = coeffs_f64 / 4096.0
    for k in range(N_TAPS):
        if k == 0:
            out[N_TAPS - 1 :] += proj_f64[N_TAPS - 1 :] * k_hw_scale[0]
        else:
            out[N_TAPS - 1 :] += proj_f64[N_TAPS - 1 - k : n_t - k] * k_hw_scale[k]
    return out


def run_exp1a_snr_resolution(client: KU5PClient, rng: np.random.Generator, seq_cur: int, epoch_cur: int):
    """
    Exp 1A: Energy Resolution R = E/dE (FWHM), Fixed-Point Quantization Loss (KU5P HW vs FP64),
    and Sub-Sample Arrival-Time Precision across 6 SNR levels.
    """
    coeffs = ref.build_fir_coeffs(tau=TAU_QP, n_taps=N_TAPS)
    coeffs_f64 = np.array(coeffs, dtype=np.float64)
    # Effective noise gain of 16-tap FIR (DC gain = 8.0)
    fir_noise_gain = math.sqrt(float(np.sum((coeffs_f64 / 4096.0) ** 2)))

    # Configure all 1,024 pixels with distinct IQ loop rotations and baselines
    thetas = rng.uniform(0.0, 2.0 * math.pi, size=N_CHANS)
    i0s = rng.integers(-800, 801, size=N_CHANS)
    q0s = rng.integers(-800, 801, size=N_CHANS)

    sigma_white = 120.0   # HEMT white noise per I/Q axis (ADC counts)
    sigma_pink = 35.0     # TLS 1/f phase noise (ADC counts)
    sigma_fir = math.sqrt(sigma_white**2 + sigma_pink**2) * fir_noise_gain
    thr_5sigma = int(round(5.0 * sigma_fir))

    # Load FIR coeffs (0xC002) and 1,024-ch config (0xC001) live over 100GbE
    fir_pkt = ref.pack_fir_cfg_pkt(coeffs, cfg_epoch=epoch_cur)
    cfg_dgs = [fir_pkt["header"] + fir_pkt["payload"]] + build_all_chan_cfg_datagrams(
        thetas, i0s, q0s, np.full(N_CHANS, thr_5sigma), cfg_epoch=epoch_cur
    )
    client.send_and_collect(cfg_dgs, pace_us=250.0, tail_wait_s=0.05)

    snr_levels = [6.0, 8.0, 12.0, 16.0, 22.0, 30.0]
    n_t = 96  # 48 jumbo packets = 98,304 samples per SNR level
    n_active_ch = 256  # 256 injected photons per SNR level across ch 0..1023 (4x stride)
    active_chs = np.arange(0, N_CHANS, 4)[:n_active_ch]

    results_1a = []
    for snr in snr_levels:
        epoch_cur += 1
        # Peak amplitude in projected signal so post-FIR peak SNR ~ snr
        # Because pulse decays over ~3.5 samples, matched filter peak gain on pulse is sum(h * p)/4096
        t_grid = np.arange(N_TAPS, dtype=np.float64)
        p_kern = pulse_shape(t_grid)
        # Peak of convolution of causal FIR with pulse:
        conv_peak_gain = float(np.max(np.convolve(p_kern, coeffs_f64 / 4096.0)))
        amp_proj = (snr * sigma_fir) / conv_peak_gain

        # Generate 1,024-ch realistic IQ array with TLS 1/f + HEMT white noise
        n_i = rng.normal(0.0, sigma_white, size=(n_t, N_CHANS))
        n_q = rng.normal(0.0, sigma_white, size=(n_t, N_CHANS))
        pink_phase = make_pink_noise(rng, n_t, N_CHANS, sigma_pink)

        # Project pink noise along each pixel's tangent direction (cos, sin)
        cos_t = np.cos(thetas)[None, :]
        sin_t = np.sin(thetas)[None, :]
        i_f64 = i0s[None, :].astype(np.float64) + n_i + pink_phase * cos_t
        q_f64 = q0s[None, :].astype(np.float64) + n_q + pink_phase * sin_t

        # Inject 256 photons with random sub-sample fractional arrival times t_true in [34, 52)
        t_trues = {}
        t_axis = np.arange(n_t, dtype=np.float64)
        for ch in active_chs:
            t0 = float(rng.uniform(34.0, 52.0))
            t_trues[int(ch)] = t0
            p = amp_proj * pulse_shape(t_axis - t0)
            # Include small 6% orthogonal dissipation component (realistic IQ arc curvature)
            diss = -0.06 * p
            i_f64[:, ch] += p * math.cos(thetas[ch]) - diss * math.sin(thetas[ch])
            q_f64[:, ch] += p * math.sin(thetas[ch]) + diss * math.cos(thetas[ch])

        # Quantize to int16 (matching RFSoC ADC/DDC output)
        i_i16 = np.clip(np.rint(i_f64), -32768, 32767).astype(np.int16)
        q_i16 = np.clip(np.rint(q_f64), -32768, 32767).astype(np.int16)
        iq_i16 = np.stack([i_i16, q_i16], axis=-1)

        # Floating-point optimal matched filter baseline (on continuous float64 IQ)
        proj_f64 = (i_f64 - i0s[None, :]) * cos_t + (q_f64 - q0s[None, :]) * sin_t
        y_fp64 = run_fp64_matched_filter(proj_f64, coeffs_f64)

        # Stream to live KU5P AF000012 over 100GbE!
        dgs, seq_cur = build_data_datagrams(iq_i16, seq_cur, 0, epoch_cur)
        rx_ev = client.send_and_collect(dgs, expected_min=n_active_ch, pace_us=180.0, tail_wait_s=0.18)

        # Match hardware events to injected photons (causal 16-tap FIR has ~16-sample group delay)
        hw_amps, fp_amps = [], []
        dt_int_errs, dt_sub_errs = [], []
        matched = 0
        false_trigs = 0
        seen_ch = set()
        for ev in rx_ev:
            ch = ev["ch"]
            if ch in t_trues and (0.0 <= (ev["t"] - t_trues[ch]) <= 24.0) and ch not in seen_ch:
                seen_ch.add(ch)
                matched += 1
                hw_amps.append(float(ev["amp"]))
                t_lo = max(N_TAPS, int(t_trues[ch]))
                t_hi = min(n_t, int(t_trues[ch]) + 25)
                fp_amps.append(float(np.max(y_fp64[t_lo:t_hi, ch])))
                dt_int_errs.append(float(ev["t"]) - t_trues[ch])
                # Parabolic sub-sample peak interpolation from hardware 32 B event (pre, amp, post)
                y_pre = float(ev["pre"]) * 8.0
                y_pk = float(ev["amp"])
                y_post = float(ev["post"]) * 8.0
                denom = 2.0 * (2.0 * y_pk - y_pre - y_post)
                delta_sub = (y_post - y_pre) / denom if abs(denom) > 1e-6 else 0.0
                delta_sub = max(-0.5, min(0.5, delta_sub))
                dt_sub_errs.append(float(ev["t"]) + delta_sub - t_trues[ch])
            else:
                false_trigs += 1

        hw_arr = np.array(hw_amps, dtype=np.float64)
        fp_arr = np.array(fp_amps, dtype=np.float64)
        # FWHM = 2.35482 * std; Energy resolution R = mean / FWHM
        r_hw = float(np.mean(hw_arr) / (2.35482 * np.std(hw_arr))) if len(hw_arr) > 5 else 0.0
        r_fp = float(np.mean(fp_arr) / (2.35482 * np.std(fp_arr))) if len(fp_arr) > 5 else 0.0
        quant_loss_pct = ((r_fp - r_hw) / r_fp * 100.0) if r_fp > 0 else 0.0

        # Timing jitter: std of (estimated_t - true_t) removes constant group delay of causal FIR
        sig_t_int = float(np.std(dt_int_errs)) if len(dt_int_errs) > 5 else 0.0
        sig_t_sub = float(np.std(dt_sub_errs)) if len(dt_sub_errs) > 5 else 0.0

        results_1a.append({
            "snr_target": snr,
            "injected_photons": n_active_ch,
            "hw_matched": matched,
            "hw_false_trigs": false_trigs,
            "completeness_pct": round(100.0 * matched / n_active_ch, 2),
            "r_fp64": round(r_fp, 3),
            "r_ku5p_hw": round(r_hw, 3),
            "quant_loss_pct": round(quant_loss_pct, 3),
            "sigma_t_int_samp": round(sig_t_int, 4),
            "sigma_t_sub_samp": round(sig_t_sub, 4),
            "sigma_t_sub_us": round(sig_t_sub * DT_US, 3),
        })
    return results_1a, seq_cur, epoch_cur, thetas, i0s, q0s, sigma_white, sigma_pink, sigma_fir, coeffs


def run_exp1b_roc_online_sweep(
    client: KU5PClient, rng: np.random.Generator, seq_cur: int, epoch_cur: int,
    thetas, i0s, q0s, sigma_white, sigma_pink, sigma_fir, coeffs
):
    """
    Exp 1B: Live Online Threshold Sweep via UDP 0xC001 (NO FPGA reprogram!)
    Measures Completeness vs False-Trigger Rate (ROC) at fixed SNR=7.5.
    """
    coeffs_f64 = np.array(coeffs, dtype=np.float64)
    p_kern = pulse_shape(np.arange(N_TAPS, dtype=np.float64))
    conv_peak_gain = float(np.max(np.convolve(p_kern, coeffs_f64 / 4096.0)))
    amp_proj = (7.5 * sigma_fir) / conv_peak_gain

    n_t = 96
    n_active_ch = 256
    active_chs = set(range(0, N_CHANS, 4))
    cos_t = np.cos(thetas)[None, :]
    sin_t = np.sin(thetas)[None, :]

    # Generate ONE fixed noisy dataset so all 6 live threshold points see identical noise/photons
    n_i = rng.normal(0.0, sigma_white, size=(n_t, N_CHANS))
    n_q = rng.normal(0.0, sigma_white, size=(n_t, N_CHANS))
    pink = make_pink_noise(rng, n_t, N_CHANS, sigma_pink)
    i_f64 = i0s[None, :].astype(np.float64) + n_i + pink * cos_t
    q_f64 = q0s[None, :].astype(np.float64) + n_q + pink * sin_t

    t_axis = np.arange(n_t, dtype=np.float64)
    t_trues = {}
    for ch in active_chs:
        t0 = float(rng.uniform(34.0, 52.0))
        t_trues[ch] = t0
        p = amp_proj * pulse_shape(t_axis - t0)
        i_f64[:, ch] += p * math.cos(thetas[ch])
        q_f64[:, ch] += p * math.sin(thetas[ch])

    iq_i16 = np.stack([
        np.clip(np.rint(i_f64), -32768, 32767).astype(np.int16),
        np.clip(np.rint(q_f64), -32768, 32767).astype(np.int16),
    ], axis=-1)

    # Effective observation time across all 768 noise-only pixels (excluding 16-sample FIR warmup)
    obs_pixel_sec = (N_CHANS - n_active_ch) * (n_t - N_TAPS) / FS_CH_HZ

    roc_points = []
    for k_sig in [3.5, 4.0, 4.5, 5.0, 6.0, 7.0]:
        epoch_cur += 1
        thr = int(round(k_sig * sigma_fir))
        # Live online threshold update via UDP 0xC001!
        cfg_dgs = build_all_chan_cfg_datagrams(thetas, i0s, q0s, np.full(N_CHANS, thr), cfg_epoch=epoch_cur)
        client.send_and_collect(cfg_dgs, pace_us=250.0, tail_wait_s=0.04)

        dgs, seq_cur = build_data_datagrams(iq_i16, seq_cur, 0, epoch_cur)
        rx_ev = client.send_and_collect(dgs, pace_us=180.0, tail_wait_s=0.18)

        tp = 0
        fp = 0
        seen_tp = set()
        for ev in rx_ev:
            ch = ev["ch"]
            if ch in t_trues and (0.0 <= (ev["t"] - t_trues[ch]) <= 24.0) and ch not in seen_tp:
                tp += 1
                seen_tp.add(ch)
            else:
                fp += 1

        roc_points.append({
            "threshold_sigma": k_sig,
            "threshold_counts": thr,
            "true_positives": tp,
            "false_positives": fp,
            "completeness_pct": round(100.0 * tp / n_active_ch, 2),
            "purity_pct": round(100.0 * tp / max(1, tp + fp), 2),
            "false_rate_hz_per_px": round(fp / obs_pixel_sec, 1),
        })
    return roc_points, seq_cur, epoch_cur


def run_exp1c_count_rate_deadtime(
    client: KU5PClient, rng: np.random.Generator, seq_cur: int, epoch_cur: int,
    thetas, i0s, q0s, sigma_white, sigma_fir, coeffs
):
    """
    Exp 1C: Photon Count-Rate & Deadtime/Pile-up Throughput Curve
    Sweeps Poisson arrival rate from 500 to 15,000 cps/pixel on KU5P AF000012 and compares
    against non-paralyzable deadtime theory: eff = 1 / (1 + rate * tau_d), tau_d = 32 * 4.096 us.
    """
    coeffs_f64 = np.array(coeffs, dtype=np.float64)
    p_kern = pulse_shape(np.arange(N_TAPS, dtype=np.float64))
    conv_peak_gain = float(np.max(np.convolve(p_kern, coeffs_f64 / 4096.0)))
    amp_proj = (14.0 * sigma_fir) / conv_peak_gain
    thr = int(round(5.5 * sigma_fir))

    epoch_cur += 1
    cfg_dgs = build_all_chan_cfg_datagrams(thetas, i0s, q0s, np.full(N_CHANS, thr), cfg_epoch=epoch_cur)
    client.send_and_collect(cfg_dgs, pace_us=250.0, tail_wait_s=0.04)

    n_t = 256  # 128 jumbo packets = 1.05 ms per pixel
    n_test_ch = 64  # Active Poisson channels (so total events stay clean without host UDP drops)
    test_chs = np.arange(0, N_CHANS, 16)[:n_test_ch]
    t_axis = np.arange(n_t, dtype=np.float64)
    cos_t = np.cos(thetas)[None, :]
    sin_t = np.sin(thetas)[None, :]
    tau_d_sec = (ref.PEAK_WIN + ref.DEADTIME) / FS_CH_HZ  # 32 * 4.096 us = 131.072 us

    curve = []
    for rate_cps in [1000, 3000, 6000, 12000, 20000]:
        epoch_cur += 1
        i_f64 = i0s[None, :].astype(np.float64) + rng.normal(0.0, sigma_white, size=(n_t, N_CHANS))
        q_f64 = q0s[None, :].astype(np.float64) + rng.normal(0.0, sigma_white, size=(n_t, N_CHANS))

        # Active window [20, n_t - 16) = 220 samples = 0.901 ms/pixel
        win_len_sec = (n_t - 36) / FS_CH_HZ
        total_injected = 0
        for ch in test_chs:
            n_ph = int(rng.poisson(rate_cps * win_len_sec))
            if n_ph == 0:
                continue
            times = rng.uniform(20.0, float(n_t - 16), size=n_ph)
            total_injected += n_ph
            for t0 in times:
                p = amp_proj * pulse_shape(t_axis - t0)
                i_f64[:, ch] += p * math.cos(thetas[ch])
                q_f64[:, ch] += p * math.sin(thetas[ch])

        iq_i16 = np.stack([
            np.clip(np.rint(i_f64), -32768, 32767).astype(np.int16),
            np.clip(np.rint(q_f64), -32768, 32767).astype(np.int16),
        ], axis=-1)

        dgs, seq_cur = build_data_datagrams(iq_i16, seq_cur, 0, epoch_cur)
        rx_ev = client.send_and_collect(dgs, pace_us=220.0, tail_wait_s=0.22)

        n_det = len(rx_ev)
        eff_hw = n_det / max(1, total_injected)
        eff_theory = 1.0 / (1.0 + rate_cps * tau_d_sec)
        curve.append({
            "rate_cps_per_px": rate_cps,
            "total_injected": total_injected,
            "hw_detected": n_det,
            "hw_efficiency_pct": round(100.0 * eff_hw, 2),
            "theory_nonparalyzable_pct": round(100.0 * eff_theory, 2),
        })
    return curve, seq_cur, epoch_cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()

    rng = np.random.default_rng(20261210)
    client = KU5PClient()
    seq_cur = 100
    epoch_cur = 10

    t_start = time.monotonic()
    exp1a, seq_cur, epoch_cur, thetas, i0s, q0s, sw, sp, sf, coeffs = run_exp1a_snr_resolution(
        client, rng, seq_cur, epoch_cur
    )
    exp1b, seq_cur, epoch_cur = run_exp1b_roc_online_sweep(
        client, rng, seq_cur, epoch_cur, thetas, i0s, q0s, sw, sp, sf, coeffs
    )
    exp1c, seq_cur, epoch_cur = run_exp1c_count_rate_deadtime(
        client, rng, seq_cur, epoch_cur, thetas, i0s, q0s, sw, sf, coeffs
    )
    elapsed_s = time.monotonic() - t_start
    client.close()

    report = {
        "experiment": "B6-Exp1-Physics-HIL",
        "usr_access": "0xAF000012",
        "n_chans": N_CHANS,
        "fs_ch_hz": round(FS_CH_HZ, 3),
        "dt_us": round(DT_US, 3),
        "tau_qp_samples": TAU_QP,
        "sigma_white_adc": sw,
        "sigma_pink_tls_adc": sp,
        "elapsed_s": round(elapsed_s, 2),
        "exp1a_snr_resolution_timing": exp1a,
        "exp1b_online_threshold_roc": exp1b,
        "exp1c_count_rate_deadtime": exp1c,
    }
    pathlib.Path(args.out_json).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
