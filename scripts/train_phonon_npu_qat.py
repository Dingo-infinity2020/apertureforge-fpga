#!/usr/bin/env python3
"""
Task 2 (Step 1): Real-RF Closed-Loop QAT & Pure-Integer Hardware Reference Model
for KU5P Hybrid L0 + L1 INT8 1D-CNN Phonon NPU (af_phonon_npu_l1.sv).

Exact hardware topology (1,725 params, 16,336 MACs/window, < 1.5 us @ 250 MHz):
  Input : (2, 64) signed int8  [ch0 = tangent x_t, ch1 = radial y_t]
  Conv1 : 2 -> 8,  k=7, s=2 -> (8, 29),  ReLU + arith right shift (SHIFT1) + clamp [0, 127]
  Conv2 : 8 -> 16, k=5, s=2 -> (16, 13), ReLU + arith right shift (SHIFT2) + clamp [0, 127]
  Conv3 : 16 -> 16, k=3, s=2 -> (16, 6), ReLU + arith right shift (SHIFT3) + clamp [0, 127]
  Pool  : GlobalAvgPool ((sum * 43) >> 8) || GlobalMaxPool -> (32,) int8 [0, 127]
  FC_cls: 32 -> 4 (int32 logits -> argmax class 0..3, 3-bit conf = clamp((top1-top2)>>CONF_SHIFT, 0, 7))
  FC_amp: 32 -> 1 (int32 -> clamp(acc >> SHIFT_AMP, 0, 65535))

Classes:
  0: Noise / Baseline / Dark-Tone Common-Mode
  1: Single Non-Thermal Phonon (incl. Weak SNR 2.5-5 sigma & Real RF Board Pulses)
  2: Pile-up Dual Phonon (dt = 6..28 us)
  3: EMI Glitch / Step / Radial Artifact
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

WIN = 64
SHIFT1 = 7
SHIFT2 = 7
SHIFT3 = 7
SHIFT_AMP = 7
CONF_SHIFT = 8

REAL_RF_NPZ_PATHS = [
    Path("/home/dingjl/apertureforge/build/agy-phonon-p6-20261219-01/rf_short_10s_13_otrunc/paired_waveforms.npz"),
    Path("/home/dingjl/apertureforge/build/agy-phonon-p6-20261219-01/rf_short_10s_13_poll1/paired_waveforms.npz"),
    Path("/home/dingjl/apertureforge/build/gem-phonon-34-board-20261220-01/ab_10s_run3/mode_b_npu_ringsnap_af30_snaps.npz"),
]


def apply_af34_causal_wrap(sig: np.ndarray, end_off: int) -> np.ndarray:
    """Model KU5P 0xAF000034 causal ring-buffer read wrap:
    samples [0 .. 16+end_off] hold [trig_idx-16 .. trig_idx+end_off],
    while samples [17+end_off .. 63] wrap back to quiet pre-trigger baseline."""
    cut = max(24, min(WIN, 17 + int(end_off)))
    if cut >= WIN:
        return sig
    out = sig.copy()
    out[:, cut:] = 0.0
    return out


def load_real_rf_templates() -> Tuple[np.ndarray, np.ndarray, Dict[str, float]]:
    """Load real KU5P/T510 RF board paired I/Q waveforms and project to (tangent, radial)."""
    tan_pulses: List[np.ndarray] = []
    rad_pulses: List[np.ndarray] = []
    noise_segs_t: List[np.ndarray] = []
    noise_segs_r: List[np.ndarray] = []
    snrs: List[float] = []

    for npz_path in REAL_RF_NPZ_PATHS:
        if not npz_path.exists():
            continue
        d = np.load(npz_path, allow_pickle=True)
        i_raw = d["i_raw"].astype(np.float64)
        q_raw = d["q_raw"].astype(np.float64)
        for idx in range(i_raw.shape[0]):
            iv = i_raw[idx]
            qv = q_raw[idx]
            # Baseline from first 48 pre-trigger samples (or last 48 if pulse near start)
            i0 = np.median(iv[:48])
            q0 = np.median(qv[:48])
            di = iv - i0
            dq = qv - q0
            # Principal axis (tangent) from peak excursion
            mag2 = di * di + dq * dq
            pk = int(np.argmax(mag2))
            if mag2[pk] <= 1.0:
                continue
            ang = math.atan2(dq[pk], di[pk])
            c, s = math.cos(ang), math.sin(ang)
            xt = di * c + dq * s
            yt = -di * s + dq * c
            if xt[pk] < 0:
                xt = -xt
                yt = -yt
            sigma_n = float(np.std(xt[:48]) + 1e-6)
            snr = float(xt[pk] / sigma_n)
            snrs.append(snr)
            # Extract 64-sample window centered around onset (peak - 12)
            st = max(0, min(len(xt) - WIN, pk - 12))
            seg_t = xt[st:st + WIN] / (xt[pk] + 1e-6)
            seg_r = yt[st:st + WIN] / (xt[pk] + 1e-6)
            tan_pulses.append(seg_t)
            rad_pulses.append(seg_r)
            # Extract pre-trigger / tail noise segment normalized to unit std
            if len(xt) >= 64:
                # Use first 48 + tile 16 from 0..16 for pure baseline noise
                nt = np.concatenate([xt[:48], xt[:16]])
                nr = np.concatenate([yt[:48], yt[:16]])
                nt = (nt - np.mean(nt)) / (np.std(nt) + 1e-6)
                nr = (nr - np.mean(nr)) / (np.std(nr) + 1e-6)
                noise_segs_t.append(nt)
                noise_segs_r.append(nr)

    if not tan_pulses:
        raise RuntimeError("No real RF paired_waveforms.npz found!")

    stats = {
        "n_real_waveforms": len(tan_pulses),
        "real_snr_median": float(np.median(snrs)),
        "real_snr_min": float(np.min(snrs)),
        "real_snr_max": float(np.max(snrs)),
    }
    return (
        np.stack([np.array(tan_pulses), np.array(rad_pulses)], axis=1),  # (N, 2, 64)
        np.stack([np.array(noise_segs_t), np.array(noise_segs_r)], axis=1),  # (N, 2, 64)
        stats,
    )


def synth_mkid_pulse(t: np.ndarray, t0: float, tau_r: float, tau_f: float) -> np.ndarray:
    dt = np.maximum(0.0, t - t0)
    y = np.where(t >= t0, np.exp(-dt / tau_f) - np.exp(-dt / tau_r), 0.0)
    mx = float(np.max(y))
    return y / mx if mx > 1e-9 else y


def make_colored_noise(rng: np.random.Generator, real_noise: np.ndarray, sigma: float) -> np.ndarray:
    """Mix real RF baseline noise segment with white + slow 1/f drift."""
    idx = int(rng.integers(0, real_noise.shape[0]))
    shift = int(rng.integers(0, WIN))
    base = np.roll(real_noise[idx], shift, axis=1)
    w = rng.normal(0.0, 0.5, size=(2, WIN))
    drift = np.cumsum(rng.normal(0.0, 0.08, size=(2, WIN)), axis=1)
    drift -= np.mean(drift, axis=1, keepdims=True)
    comb = 0.7 * base + 0.5 * w + 0.35 * drift
    std = np.std(comb[0]) + 1e-6
    return comb * (sigma / std)


def generate_dataset(
    n_samples: int,
    seed: int,
    real_pulses: np.ndarray,
    real_noise: np.ndarray,
    mode: str = "train",
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Generate balanced 4-class dataset quantized to int8 (input scale: 1 LSB = 0.25 sigma_noise,
    so 1 sigma = 4 LSB, 5 sigma = 20 LSB, 25 sigma = 100 LSB, clipped to [-128, 127]).
    Returns:
      X_i8 : (N, 2, 64) int8
      y_cls: (N,) int64 in {0, 1, 2, 3}
      y_amp: (N,) float32 (target amplitude in int8 LSB units)
      subtag: (N,) int64 subcategory tag for detailed evaluation
              0=noise_bg, 1=dark_common_mode, 2=single_weak_2p5_5s,
              3=single_med_high, 4=single_real_rf, 5=pileup,
              6=emi_glitch, 7=emi_step_radial
    """
    rng = np.random.default_rng(seed)
    t = np.arange(WIN, dtype=np.float64)
    sigma_lsb = 4.0  # 1 sigma = 4 int8 LSBs

    X = np.zeros((n_samples, 2, WIN), dtype=np.int8)
    y_cls = np.zeros(n_samples, dtype=np.int64)
    y_amp = np.zeros(n_samples, dtype=np.float32)
    subtag = np.zeros(n_samples, dtype=np.int64)

    for i in range(n_samples):
        cls = i % 4
        if mode == "weak_only":
            cls = 1
        elif mode == "real_rf_only":
            cls = 1
        elif mode == "common_mode_only":
            cls = 0
        elif mode == "pileup_only":
            cls = 2
        elif mode == "glitch_only":
            cls = 3

        noise_sigma = float(rng.uniform(0.4, 4.5)) if cls != 0 else float(rng.uniform(1.0, 4.5))
        if mode == "weak_only":
            noise_sigma = 4.0
        noise = make_colored_noise(rng, real_noise, noise_sigma)
        sig = np.zeros((2, WIN), dtype=np.float64)
        amp_lsb = 0.0
        tag = 0
        use_wrap = (rng.random() < 0.65)
        wrap_end_off = int(rng.integers(15, 27))
        # Slow RFDC carrier phase drift causes steady radial DC baseline offset on live board
        rad_dc = float(rng.uniform(-28.0, 28.0)) if rng.random() < 0.60 else 0.0
        tan_dc = float(rng.uniform(-5.0, 5.0)) if rng.random() < 0.40 else 0.0

        if cls == 0:
            # Class 0: Pure noise OR Dark-tone common-mode slow drift / correlated radial-dominant shift
            u = rng.random()
            if mode == "common_mode_only" or u < 0.35:
                # Dark-tone common-mode: simultaneous low-freq / step-like shift in BOTH radial and tangent
                # with |radial| >= 0.85 * |tangent| (non-physical for single-pixel tangent MKID phonon)
                t0 = rng.uniform(10.0, 40.0)
                a = rng.uniform(3.0, 12.0) * sigma_lsb * rng.choice([-1.0, 1.0])
                ramp = 1.0 / (1.0 + np.exp(-(t - t0) / rng.uniform(2.0, 6.0)))
                sig[0] = 0.45 * a * ramp
                sig[1] = 0.90 * a * ramp
                tag = 1
            else:
                # Pure noise with optional steady radial DC offset
                sig[1] += rad_dc * 0.5
                tag = 0
            amp_lsb = 0.0

        elif cls == 1:
            # Class 1: Single non-thermal phonon (weak 2.5-5s, real RFDC pulses, medium/high SNR)
            u = rng.random()
            if mode == "weak_only" or (mode == "train" and u < 0.32) or (mode == "eval" and u < 0.30):
                snr = rng.uniform(2.5, 5.5)
                t0 = rng.uniform(12.0, 22.0) if use_wrap else rng.uniform(10.0, 26.0)
                tau_r = rng.uniform(1.5, 4.5)
                tau_f = rng.uniform(14.0, 45.0)
                p = synth_mkid_pulse(t, t0, tau_r, tau_f)
                amp_lsb = max(10.0, snr * noise_sigma)
                sig[0] = amp_lsb * p
                sig[1] = amp_lsb * rng.uniform(-0.14, 0.14) * p
                tag = 2
            elif mode == "real_rf_only" or u < 0.74:
                # Real RF board pulse template scaled to realistic operational range (12..118 LSB)
                ridx = int(rng.integers(0, real_pulses.shape[0]))
                rp = real_pulses[ridx]
                shift = int(rng.integers(-4, 10))
                rp_s = np.zeros_like(rp)
                if shift >= 0:
                    rp_s[:, shift:] = rp[:, :WIN - shift]
                else:
                    rp_s[:, :WIN + shift] = rp[:, -shift:]
                amp_lsb = float(rng.uniform(14.0, 118.0))
                sig[0] = amp_lsb * rp_s[0]
                sig[1] = amp_lsb * rp_s[1] * rng.uniform(0.3, 1.0)
                tag = 4
            else:
                t0 = rng.uniform(11.0, 22.0) if use_wrap else rng.uniform(8.0, 28.0)
                tau_r = rng.uniform(1.2, 5.0)
                tau_f = rng.uniform(15.0, 48.0)
                p = synth_mkid_pulse(t, t0, tau_r, tau_f)
                amp_lsb = float(rng.uniform(18.0, 118.0))
                sig[0] = amp_lsb * p
                sig[1] = amp_lsb * rng.uniform(-0.15, 0.15) * p
                tag = 3
            if use_wrap:
                sig = apply_af34_causal_wrap(sig, wrap_end_off)
            sig[0] += tan_dc
            sig[1] += rad_dc

        elif cls == 2:
            # Class 2: Pile-up dual phonon (dt = 6..20 us when wrapped, 6..26 us unwrapped)
            t1 = rng.uniform(8.0, 16.0)
            dt = rng.uniform(6.0, 18.0) if use_wrap else rng.uniform(7.0, 26.0)
            t2 = t1 + dt
            tau_r = rng.uniform(1.5, 4.0)
            tau_f = rng.uniform(12.0, 34.0)
            a1 = float(rng.uniform(18.0, 75.0))
            a2 = a1 * float(rng.uniform(0.45, 1.15))
            p1 = synth_mkid_pulse(t, t1, tau_r, tau_f)
            p2 = synth_mkid_pulse(t, t2, tau_r * rng.uniform(0.8, 1.2), tau_f * rng.uniform(0.8, 1.2))
            sig[0] = a1 * p1 + a2 * p2
            sig[1] = rng.uniform(-0.12, 0.12) * sig[0]
            if use_wrap:
                sig = apply_af34_causal_wrap(sig, wrap_end_off)
            sig[0] += tan_dc
            sig[1] += rad_dc
            # Target amplitude = primary pulse amplitude a1 (de-pileup recovery)
            amp_lsb = a1
            tag = 5

        else:
            # Class 3: EMI Glitch (incl. T510 rise_us=1, decay_shift=0 narrow RF spike) / Step / Radial Transient
            u = rng.random()
            if u < 0.50:
                # Narrow 1-4 us EMI spike (positive, bipolar, or fast 1-2 us exponential decay)
                t0 = int(rng.integers(10, 34)) if use_wrap else int(rng.integers(10, 48))
                a = float(rng.uniform(16.0, 115.0))
                if rng.random() < 0.45:
                    # Fast hardware glitch (rise=1 us, decay_shift=0 -> tau_f ~ 1.5-3.5 us)
                    p_gl = synth_mkid_pulse(t, float(t0), rng.uniform(0.5, 1.2), rng.uniform(1.2, 3.8))
                    sig[0] = a * p_gl
                    sig[1] = a * rng.uniform(-0.4, 0.4) * p_gl
                else:
                    w = int(rng.integers(1, 4))
                    sig[0, t0:t0 + w] = a
                    if rng.random() < 0.5 and t0 + w + 1 < WIN:
                        sig[0, t0 + w:t0 + w + 1] = -0.6 * a
                    sig[1, t0:t0 + w] = rng.uniform(-0.8, 0.8) * a
                if use_wrap:
                    sig = apply_af34_causal_wrap(sig, wrap_end_off)
                tag = 6
            elif u < 0.75:
                # Abrupt DC step jump (no exponential decay)
                t0 = int(rng.integers(10, 32)) if use_wrap else int(rng.integers(10, 44))
                a = float(rng.uniform(20.0, 100.0))
                sig[0, t0:] = a
                sig[1, t0:] = rng.uniform(-0.4, 0.4) * a
                tag = 7
            else:
                # Radial-dominant transient non-phonon artifact (orthogonal to tangent)
                t0 = rng.uniform(10.0, 26.0)
                p = synth_mkid_pulse(t, t0, rng.uniform(1.5, 4.0), rng.uniform(12.0, 35.0))
                a = float(rng.uniform(24.0, 100.0)) * rng.choice([-1.0, 1.0])
                sig[0] = 0.15 * a * p
                sig[1] = a * p
                if use_wrap:
                    sig = apply_af34_causal_wrap(sig, wrap_end_off)
                tag = 7
            amp_lsb = 0.0

        raw = np.round(sig + noise)
        X[i] = np.clip(raw, -128, 127).astype(np.int8)
        y_cls[i] = cls
        y_amp[i] = min(127.0, amp_lsb)
        subtag[i] = tag

    return X, y_cls, y_amp, subtag


# ---------------------------------------------------------------------------
# Pure-NumPy QAT 1D-CNN (Exact Hardware Integer Topology)
# ---------------------------------------------------------------------------
def fake_quant_w(w: np.ndarray, scale: float) -> np.ndarray:
    return np.clip(np.round(w / scale), -127, 127) * scale


def fake_quant_a(a: np.ndarray, scale: float) -> np.ndarray:
    return np.clip(np.round(np.maximum(0.0, a) / scale), 0, 127) * scale


def conv1d_fwd(x: np.ndarray, w: np.ndarray, b: np.ndarray, stride: int) -> np.ndarray:
    # x: (B, Cin, L), w: (Cout, Cin, K), b: (Cout,)
    B, Cin, L = x.shape
    Cout, _, K = w.shape
    Lout = (L - K) // stride + 1
    # im2col: (B, Lout, Cin*K)
    cols = np.empty((B, Lout, Cin * K), dtype=np.float32)
    for t in range(Lout):
        cols[:, t, :] = x[:, :, t * stride:t * stride + K].reshape(B, Cin * K)
    wm = w.reshape(Cout, Cin * K).T  # (Cin*K, Cout)
    out = np.matmul(cols, wm) + b.reshape(1, 1, Cout)  # (B, Lout, Cout)
    return out.transpose(0, 2, 1), cols


def conv1d_bwd(
    dout: np.ndarray, cols: np.ndarray, x_shape: Tuple[int, int, int], w: np.ndarray, stride: int
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    B, Cin, L = x_shape
    Cout, _, K = w.shape
    Lout = dout.shape[2]
    dout_t = dout.transpose(0, 2, 1)  # (B, Lout, Cout)
    db = np.sum(dout_t, axis=(0, 1))
    dw = np.matmul(dout_t.reshape(B * Lout, Cout).T, cols.reshape(B * Lout, Cin * K)).reshape(Cout, Cin, K)
    dcols = np.matmul(dout_t, w.reshape(Cout, Cin * K))  # (B, Lout, Cin*K)
    dx = np.zeros(x_shape, dtype=np.float32)
    for t in range(Lout):
        dx[:, :, t * stride:t * stride + K] += dcols[:, t, :].reshape(B, Cin, K)
    return dx, dw, db


class PhononNPUQAT:
    def __init__(self, seed: int = 42):
        rng = np.random.default_rng(seed)
        self.params: Dict[str, np.ndarray] = {
            "W1": rng.normal(0.0, math.sqrt(2.0 / (2 * 7)), (8, 2, 7)).astype(np.float32),
            "b1": np.zeros(8, dtype=np.float32),
            "W2": rng.normal(0.0, math.sqrt(2.0 / (8 * 5)), (16, 8, 5)).astype(np.float32),
            "b2": np.zeros(16, dtype=np.float32),
            "W3": rng.normal(0.0, math.sqrt(2.0 / (16 * 3)), (16, 16, 3)).astype(np.float32),
            "b3": np.zeros(16, dtype=np.float32),
            "W_cls": rng.normal(0.0, math.sqrt(2.0 / 32), (4, 32)).astype(np.float32),
            "b_cls": np.zeros(4, dtype=np.float32),
            "W_amp": rng.normal(0.0, math.sqrt(2.0 / 32), (1, 32)).astype(np.float32),
            "b_amp": np.zeros(1, dtype=np.float32),
        }
        # Weight quantization scales aligned to power-of-2 hardware shifts (SHIFT=7 -> scale = 1/128)
        self.s_w = 1.0 / 64.0
        self.s_a = 1.0 / 2.0  # activation float range [0, 63.5] maps to int8 [0, 127]

    def forward_backward(
        self, x_i8: np.ndarray, y_cls: np.ndarray, y_amp: np.ndarray, qat: bool = True
    ) -> Tuple[float, Dict[str, np.ndarray], np.ndarray]:
        B = x_i8.shape[0]
        # Scale input into float space matching int8 scale (1 int8 unit = 1/64 -> range [-2, 2])
        x = x_i8.astype(np.float32) * (1.0 / 64.0)

        W1 = fake_quant_w(self.params["W1"], self.s_w) if qat else self.params["W1"]
        W2 = fake_quant_w(self.params["W2"], self.s_w) if qat else self.params["W2"]
        W3 = fake_quant_w(self.params["W3"], self.s_w) if qat else self.params["W3"]
        Wc = fake_quant_w(self.params["W_cls"], self.s_w) if qat else self.params["W_cls"]
        Wa = fake_quant_w(self.params["W_amp"], self.s_w) if qat else self.params["W_amp"]

        # Conv1 -> ReLU -> clip [0, 2.0) (since 127/64 = 1.984)
        z1, c1 = conv1d_fwd(x, W1, self.params["b1"], stride=2)
        a1 = np.clip(z1, 0.0, 127.0 / 64.0)
        if qat:
            a1 = fake_quant_a(a1, 1.0 / 64.0)

        z2, c2 = conv1d_fwd(a1, W2, self.params["b2"], stride=2)
        a2 = np.clip(z2, 0.0, 127.0 / 64.0)
        if qat:
            a2 = fake_quant_a(a2, 1.0 / 64.0)

        z3, c3 = conv1d_fwd(a2, W3, self.params["b3"], stride=2)
        a3 = np.clip(z3, 0.0, 127.0 / 64.0)
        if qat:
            a3 = fake_quant_a(a3, 1.0 / 64.0)

        # GlobalAvgPool + GlobalMaxPool -> (B, 32)
        avg_p = np.mean(a3, axis=2)  # (B, 16)
        max_idx = np.argmax(a3, axis=2)  # (B, 16)
        max_p = np.take_along_axis(a3, max_idx[:, :, None], axis=2).squeeze(2)
        feat = np.concatenate([avg_p, max_p], axis=1)  # (B, 32)
        if qat:
            feat = fake_quant_a(feat, 1.0 / 64.0)

        # FC_cls
        logits = feat @ Wc.T + self.params["b_cls"]  # (B, 4)
        # FC_amp (target scaled to [0, 2.0])
        amp_pred = (feat @ Wa.T + self.params["b_amp"]).squeeze(1)  # (B,)
        amp_tgt = y_amp / 64.0

        # Losses: Cross-Entropy + Smooth/L2 amplitude loss on phonon classes (1, 2)
        lmax = np.max(logits, axis=1, keepdims=True)
        exps = np.exp(logits - lmax)
        probs = exps / np.sum(exps, axis=1, keepdims=True)
        ce = -np.mean(np.log(probs[np.arange(B), y_cls] + 1e-9))

        amp_mask = ((y_cls == 1) | (y_cls == 2)).astype(np.float32)
        amp_diff = (amp_pred - amp_tgt) * (0.25 + 0.75 * amp_mask)
        amp_loss = float(np.mean(amp_diff * amp_diff))
        loss = float(ce + 0.8 * amp_loss)

        # Backward
        dlogits = probs.copy()
        dlogits[np.arange(B), y_cls] -= 1.0
        dlogits /= B

        damp = (2.0 * 0.8 / B) * amp_diff * (0.25 + 0.75 * amp_mask)

        grads: Dict[str, np.ndarray] = {}
        grads["W_cls"] = dlogits.T @ feat
        grads["b_cls"] = np.sum(dlogits, axis=0)
        grads["W_amp"] = (damp[:, None]).T @ feat
        grads["b_amp"] = np.array([np.sum(damp)], dtype=np.float32)

        dfeat = dlogits @ Wc + damp[:, None] @ Wa  # (B, 32)
        davg = dfeat[:, :16]
        dmax = dfeat[:, 16:]

        da3 = np.broadcast_to(davg[:, :, None] / 6.0, a3.shape).copy()
        np.put_along_axis(da3, max_idx[:, :, None], np.take_along_axis(da3, max_idx[:, :, None], axis=2) + dmax[:, :, None], axis=2)

        dz3 = da3 * ((z3 > 0.0) & (z3 < 127.0 / 64.0))
        da2, grads["W3"], grads["b3"] = conv1d_bwd(dz3, c3, a2.shape, W3, stride=2)
        dz2 = da2 * ((z2 > 0.0) & (z2 < 127.0 / 64.0))
        da1, grads["W2"], grads["b2"] = conv1d_bwd(dz2, c2, a1.shape, W2, stride=2)
        dz1 = da1 * ((z1 > 0.0) & (z1 < 127.0 / 64.0))
        _, grads["W1"], grads["b1"] = conv1d_bwd(dz1, c1, x.shape, W1, stride=2)

        return loss, grads, np.argmax(logits, axis=1)

    def export_integer_weights(self) -> Dict[str, object]:
        """
        Convert trained QAT parameters into exact hardware INT8 weights + INT32 biases.
        Because float x = x_i8 / 64, float W = W_i8 / 64, float a = a_i8 / 64:
          z_float = sum(x_i8/64 * W_i8/64) + b_float = (sum(x_i8 * W_i8) + round(b_float * 4096)) / 4096
          a_i8 = round(z_float * 64) = (sum(x_i8 * W_i8) + round(b_float * 4096)) >> 6 !
        So SHIFT = 6 gives exact 1:1 scaling between float QAT and pure-integer RTL!
        """
        hw: Dict[str, object] = {
            "SHIFT1": 6,
            "SHIFT2": 6,
            "SHIFT3": 6,
            "SHIFT_AMP": 6,
            "CONF_SHIFT": 10,
        }
        for name in ["W1", "W2", "W3", "W_cls", "W_amp"]:
            hw[name] = np.clip(np.round(self.params[name] * 64.0), -127, 127).astype(np.int8)
        for name in ["b1", "b2", "b3", "b_cls", "b_amp"]:
            hw[name] = np.round(self.params[name] * 4096.0).astype(np.int32)
        return hw


def hw_int8_infer_single(x_i8: np.ndarray, hw: Dict[str, object]) -> Dict[str, object]:
    """
    Bit-exact pure-integer hardware reference matching rtl/af_phonon_npu_l1.sv.
    x_i8: shape (2, 64) int8
    """
    s1, s2, s3 = int(hw["SHIFT1"]), int(hw["SHIFT2"]), int(hw["SHIFT3"])
    s_amp, s_conf = int(hw["SHIFT_AMP"]), int(hw["CONF_SHIFT"])
    W1, b1 = hw["W1"], hw["b1"]
    W2, b2 = hw["W2"], hw["b2"]
    W3, b3 = hw["W3"], hw["b3"]
    Wc, bc = hw["W_cls"], hw["b_cls"]
    Wa, ba = hw["W_amp"], hw["b_amp"]

    x = x_i8.astype(np.int32)

    # Conv1: (2, 64) -> (8, 29)
    a1 = np.zeros((8, 29), dtype=np.int32)
    for oc in range(8):
        for t in range(29):
            acc = int(b1[oc])
            for ic in range(2):
                for k in range(7):
                    acc += int(x[ic, 2 * t + k]) * int(W1[oc, ic, k])
            if acc <= 0:
                a1[oc, t] = 0
            else:
                v = acc >> s1
                a1[oc, t] = 127 if v > 127 else v

    # Conv2: (8, 29) -> (16, 13)
    a2 = np.zeros((16, 13), dtype=np.int32)
    for oc in range(16):
        for t in range(13):
            acc = int(b2[oc])
            for ic in range(8):
                for k in range(5):
                    acc += int(a1[ic, 2 * t + k]) * int(W2[oc, ic, k])
            if acc <= 0:
                a2[oc, t] = 0
            else:
                v = acc >> s2
                a2[oc, t] = 127 if v > 127 else v

    # Conv3: (16, 13) -> (16, 6)
    a3 = np.zeros((16, 6), dtype=np.int32)
    for oc in range(16):
        for t in range(6):
            acc = int(b3[oc])
            for ic in range(16):
                for k in range(3):
                    acc += int(a2[ic, 2 * t + k]) * int(W3[oc, ic, k])
            if acc <= 0:
                a3[oc, t] = 0
            else:
                v = acc >> s3
                a3[oc, t] = 127 if v > 127 else v

    # GlobalAvgPool ((sum*43)>>8) + GlobalMaxPool -> 32-d
    feat = np.zeros(32, dtype=np.int32)
    for c in range(16):
        s_val = int(np.sum(a3[c, :]))
        avg_v = (s_val * 43) >> 8
        feat[c] = 127 if avg_v > 127 else avg_v
        feat[16 + c] = int(np.max(a3[c, :]))

    # FC_cls: 32 -> 4
    logits = np.zeros(4, dtype=np.int32)
    for k in range(4):
        acc = int(bc[k])
        for i in range(32):
            acc += int(feat[i]) * int(Wc[k, i])
        logits[k] = acc

    # Argmax (tie breaks to lower class index, matching RTL)
    best_c = 0
    best_v = int(logits[0])
    second_v = -2147483648
    for k in range(1, 4):
        v = int(logits[k])
        if v > best_v:
            second_v = best_v
            best_v = v
            best_c = k
        elif v > second_v:
            second_v = v
    margin = best_v - second_v
    conf = 0 if margin <= 0 else (margin >> s_conf)
    if conf > 7:
        conf = 7

    # FC_amp: 32 -> 1
    acc_a = int(ba[0])
    for i in range(32):
        acc_a += int(feat[i]) * int(Wa[0, i])
    amp_out = 0 if acc_a <= 0 else (acc_a >> s_amp)
    if amp_out > 65535:
        amp_out = 65535

    return {
        "class": int(best_c),
        "conf": int(conf),
        "amp": int(amp_out),
        "logits": [int(v) for v in logits],
    }


def hw_int8_infer_batch(X_i8: np.ndarray, hw: Dict[str, object]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized bit-exact integer inference matching hw_int8_infer_single."""
    s1, s2, s3 = int(hw["SHIFT1"]), int(hw["SHIFT2"]), int(hw["SHIFT3"])
    s_amp, s_conf = int(hw["SHIFT_AMP"]), int(hw["CONF_SHIFT"])
    W1, b1 = hw["W1"].astype(np.int32), hw["b1"].astype(np.int32)
    W2, b2 = hw["W2"].astype(np.int32), hw["b2"].astype(np.int32)
    W3, b3 = hw["W3"].astype(np.int32), hw["b3"].astype(np.int32)
    Wc, bc = hw["W_cls"].astype(np.int32), hw["b_cls"].astype(np.int32)
    Wa, ba = hw["W_amp"].astype(np.int32), hw["b_amp"].astype(np.int32)

    B = X_i8.shape[0]
    x = X_i8.astype(np.int32)

    def conv_int(inp, w, b, stride, shift):
        Bn, Cin, L = inp.shape
        Cout, _, K = w.shape
        Lout = (L - K) // stride + 1
        out = np.zeros((Bn, Cout, Lout), dtype=np.int32)
        for t in range(Lout):
            patch = inp[:, :, t * stride:t * stride + K].reshape(Bn, Cin * K)
            acc = patch @ w.reshape(Cout, Cin * K).T + b.reshape(1, Cout)
            acc = np.where(acc <= 0, 0, np.minimum(127, acc >> shift))
            out[:, :, t] = acc
        return out

    a1 = conv_int(x, W1, b1, 2, s1)
    a2 = conv_int(a1, W2, b2, 2, s2)
    a3 = conv_int(a2, W3, b3, 2, s3)

    avg_p = np.minimum(127, (np.sum(a3, axis=2) * 43) >> 8)
    max_p = np.max(a3, axis=2)
    feat = np.concatenate([avg_p, max_p], axis=1)  # (B, 32)

    logits = feat @ Wc.T + bc.reshape(1, 4)
    preds = np.argmax(logits, axis=1)
    part = np.sort(logits, axis=1)
    margins = part[:, -1] - part[:, -2]
    confs = np.clip(np.where(margins <= 0, 0, margins >> s_conf), 0, 7)

    acc_a = (feat @ Wa.T + ba.reshape(1, 1)).squeeze(1)
    amps = np.clip(np.where(acc_a <= 0, 0, acc_a >> s_amp), 0, 65535)
    return preds, confs, amps


def fir_baseline_eval(X_i8: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Phase 3 16-tap Matched FIR + threshold + width glitch filter baseline on tangent x_t."""
    # Matched exponential kernel (16 taps, sum normalized)
    k = np.exp(-np.arange(16) / 10.0)
    k = k / np.sum(k)
    sigma_lsb = 4.0
    thr = 3.5 * sigma_lsb  # 14 LSB
    preds = np.zeros(X_i8.shape[0], dtype=np.int64)
    amps = np.zeros(X_i8.shape[0], dtype=np.float32)
    for i in range(X_i8.shape[0]):
        xt = X_i8[i, 0].astype(np.float64)
        y = np.convolve(xt, k, mode="valid")
        pk = float(np.max(y))
        raw_above = int(np.sum(xt > thr))
        if pk < thr:
            preds[i] = 0
            amps[i] = 0.0
        elif raw_above <= 3:
            preds[i] = 3  # glitch
            amps[i] = 0.0
        else:
            preds[i] = 1  # FIR cannot separate pileup or step/common-mode from single phonon
            amps[i] = pk
    return preds, amps


def pack_c010_weight_bytes(hw: Dict[str, object]) -> bytes:
    """
    Pack frozen INT8 weights & INT32 biases into deterministic byte stream for H2C 0xC010 frames:
      Flat order (1,860 bytes = 1,680 int8 + 180 int32):
        W1[8][2][7] (112B), W2[16][8][5] (640B), W3[16][16][3] (768B),
        W_cls[4][32] (128B), W_amp[1][32] (32B),
        b1[8] (32B), b2[16] (64B), b3[16] (64B), b_cls[4] (16B), b_amp[1] (4B).
    """
    buf = bytearray()
    for name in ["W1", "W2", "W3", "W_cls", "W_amp"]:
        buf.extend(hw[name].astype(np.int8).tobytes())
    for name in ["b1", "b2", "b3", "b_cls", "b_amp"]:
        buf.extend(hw[name].astype("<i4").tobytes())
    assert len(buf) == 1680 + 45 * 4 == 1860
    return bytes(buf)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=Path("/home/dingjl/apertureforge/build/gem-phonon-npu-qat-20261220-01"))
    ap.add_argument("--epochs", type=int, default=32)
    ap.add_argument("--train-n", type=int, default=8000)
    ap.add_argument("--eval-n", type=int, default=2000)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    real_pulses, real_noise, rf_stats = load_real_rf_templates()
    print(f"[INFO] Loaded {rf_stats['n_real_waveforms']} real RF waveforms (median SNR={rf_stats['real_snr_median']:.2f})")

    X_tr, y_tr, amp_tr, _ = generate_dataset(args.train_n, seed=101, real_pulses=real_pulses, real_noise=real_noise, mode="train")
    X_ev, y_ev, amp_ev, tag_ev = generate_dataset(args.eval_n, seed=202, real_pulses=real_pulses, real_noise=real_noise, mode="eval")

    model = PhononNPUQAT(seed=42)
    # Adam state
    m = {k: np.zeros_like(v) for k, v in model.params.items()}
    v = {k: np.zeros_like(val) for k, val in model.params.items()}
    step = 0
    batch_size = 128
    rng = np.random.default_rng(7)

    for ep in range(args.epochs):
        perm = rng.permutation(args.train_n)
        qat_on = ep >= 6  # 6 warmup float epochs + 26 QAT STE epochs
        lr = 0.008 if ep < 18 else (0.003 if ep < 26 else 0.001)
        ep_loss = 0.0
        n_b = 0
        for s in range(0, args.train_n, batch_size):
            idx = perm[s:s + batch_size]
            loss, grads, _ = model.forward_backward(X_tr[idx], y_tr[idx], amp_tr[idx], qat=qat_on)
            ep_loss += loss
            n_b += 1
            step += 1
            for k in model.params:
                m[k] = 0.9 * m[k] + 0.1 * grads[k]
                v[k] = 0.999 * v[k] + 0.001 * (grads[k] * grads[k])
                mh = m[k] / (1.0 - 0.9 ** step)
                vh = v[k] / (1.0 - 0.999 ** step)
                model.params[k] -= lr * mh / (np.sqrt(vh) + 1e-8)
                # Keep weights within int8 representable range [-127/64, 127/64]
                if k.startswith("W"):
                    model.params[k] = np.clip(model.params[k], -127.0 / 64.0, 127.0 / 64.0)
        if (ep + 1) % 8 == 0 or ep == args.epochs - 1:
            hw_tmp = model.export_integer_weights()
            p_ev, _, _ = hw_int8_infer_batch(X_ev, hw_tmp)
            acc = float(np.mean(p_ev == y_ev))
            print(f"  epoch {ep+1:2d}/{args.epochs} (qat={qat_on}) loss={ep_loss/n_b:.4f} hw_int8_eval_acc={acc*100:.2f}%")

    hw = model.export_integer_weights()
    # Verify vectorized vs scalar bit-exactness on first 32 eval samples
    p_vec, c_vec, a_vec = hw_int8_infer_batch(X_ev[:32], hw)
    for i in range(32):
        res = hw_int8_infer_single(X_ev[i], hw)
        assert res["class"] == int(p_vec[i]) and res["conf"] == int(c_vec[i]) and res["amp"] == int(a_vec[i])

    # Evaluate on held-out general eval set + specialized stress sets
    p_all, c_all, a_all = hw_int8_infer_batch(X_ev, hw)
    fir_p, fir_a = fir_baseline_eval(X_ev)

    def cls_metrics(y_true, y_pred, mask=None):
        if mask is not None:
            y_true, y_pred = y_true[mask], y_pred[mask]
        return float(np.mean(y_true == y_pred)) if len(y_true) > 0 else 0.0

    # Dedicated stress test sets
    X_weak, y_weak, a_weak, _ = generate_dataset(500, seed=301, real_pulses=real_pulses, real_noise=real_noise, mode="weak_only")
    X_rf, y_rf, a_rf, _ = generate_dataset(400, seed=302, real_pulses=real_pulses, real_noise=real_noise, mode="real_rf_only")
    X_cm, y_cm, _, _ = generate_dataset(400, seed=303, real_pulses=real_pulses, real_noise=real_noise, mode="common_mode_only")
    X_pu, y_pu, a_pu, _ = generate_dataset(500, seed=304, real_pulses=real_pulses, real_noise=real_noise, mode="pileup_only")
    X_gl, y_gl, _, _ = generate_dataset(400, seed=305, real_pulses=real_pulses, real_noise=real_noise, mode="glitch_only")

    pw, _, aw = hw_int8_infer_batch(X_weak, hw)
    prf, _, arf = hw_int8_infer_batch(X_rf, hw)
    pcm, _, _ = hw_int8_infer_batch(X_cm, hw)
    ppu, _, apu = hw_int8_infer_batch(X_pu, hw)
    pgl, _, _ = hw_int8_infer_batch(X_gl, hw)

    fir_pw, _ = fir_baseline_eval(X_weak)
    fir_pcm, _ = fir_baseline_eval(X_cm)
    fir_ppu, _ = fir_baseline_eval(X_pu)
    fir_pgl, _ = fir_baseline_eval(X_gl)

    # Confusion matrix (4x4) on X_ev
    cm = np.zeros((4, 4), dtype=int)
    for yt, yp in zip(y_ev, p_all):
        cm[int(yt), int(yp)] += 1

    # Amplitude MAE on Single + Pileup
    ph_mask = (y_ev == 1) | (y_ev == 2)
    npu_amp_mae = float(np.mean(np.abs(a_all[ph_mask].astype(np.float64) - amp_ev[ph_mask])))
    fir_amp_mae = float(np.mean(np.abs(fir_a[ph_mask].astype(np.float64) - amp_ev[ph_mask])))

    report = {
        "real_rf_source_stats": rf_stats,
        "elapsed_sec": round(time.time() - t0, 2),
        "model_params": {"int8_weights": 1680, "int32_biases": 45, "total": 1725, "macs_per_window": 16336},
        "eval_overall_acc_npu_int8": round(cls_metrics(y_ev, p_all), 4),
        "eval_overall_acc_fir_baseline": round(cls_metrics(y_ev, fir_p), 4),
        "stress_weak_snr_2p5_5s_recall_npu": round(float(np.mean((pw == 1) | (pw == 2))), 4),
        "stress_weak_snr_2p5_5s_exact_cls1_npu": round(float(np.mean(pw == 1)), 4),
        "stress_weak_snr_2p5_5s_recall_fir": round(float(np.mean(fir_pw == 1)), 4),
        "stress_real_rf_board_recall_npu": round(float(np.mean((prf == 1) | (prf == 2))), 4),
        "stress_dark_common_mode_reject_npu": round(float(np.mean(pcm == 0)), 4),
        "stress_dark_common_mode_reject_fir": round(float(np.mean(fir_pcm == 0)), 4),
        "stress_pileup_acc_npu": round(float(np.mean(ppu == 2)), 4),
        "stress_pileup_acc_fir": round(float(np.mean(fir_ppu == 2)), 4),
        "stress_emi_glitch_reject_npu": round(float(np.mean(pgl == 3)), 4),
        "stress_emi_glitch_reject_fir": round(float(np.mean(fir_pgl == 3)), 4),
        "amp_mae_lsb_npu": round(npu_amp_mae, 3),
        "amp_mae_lsb_fir": round(fir_amp_mae, 3),
        "confusion_matrix_4x4": cm.tolist(),
    }

    # Export frozen weights JSON
    w_json = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in hw.items()}
    w_bytes = pack_c010_weight_bytes(hw)
    w_json["packed_c010_hex"] = w_bytes.hex()
    w_json["packed_c010_bytes"] = len(w_bytes)
    (args.out_dir / "npu_qat_weights.json").write_text(json.dumps(w_json, indent=2))
    (args.out_dir / "npu_qat_report.json").write_text(json.dumps(report, indent=2))

    # Export 64 diverse golden XSim test vectors (16 per class from eval set)
    vectors = []
    for c in range(4):
        idxs = np.where(y_ev == c)[0][:16]
        for idx in idxs:
            res = hw_int8_infer_single(X_ev[idx], hw)
            vectors.append({
                "true_class": int(y_ev[idx]),
                "subtag": int(tag_ev[idx]),
                "x_tan": [int(v) for v in X_ev[idx, 0]],
                "y_rad": [int(v) for v in X_ev[idx, 1]],
                "golden_class": res["class"],
                "golden_conf": res["conf"],
                "golden_amp": res["amp"],
                "golden_logits": res["logits"],
            })
    (args.out_dir / "xsim_test_vectors.json").write_text(json.dumps({
        "shifts": {k: hw[k] for k in ["SHIFT1", "SHIFT2", "SHIFT3", "SHIFT_AMP", "CONF_SHIFT"]},
        "packed_c010_hex": w_bytes.hex(),
        "vectors": vectors,
    }, indent=2))

    print("\n=== KU5P Phonon NPU INT8 QAT Summary ===")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
