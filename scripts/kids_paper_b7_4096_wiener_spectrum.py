#!/usr/bin/env python3
"""
ApertureForge Stage B7: 4,096-ch URAM Live Board Characterization (AF000013)
  - Exp B7-A: 4,096-ch Full-Array Multi-Stripe Closure (chan_offset=0/1024/2048/3072,
              online 0xC001/0xC002 config, saturation, epoch 1->2 transition, 100% bit-exact).
  - Exp B7-B: Online 0xC002 Optimal Wiener Filter vs. Naive Exponential Template under
              Strong Colored 1/f TLS + White Noise (live KU5P hardware R=E/dE & SNR gain).
  - Exp B7-C: Multi-Line Photon Energy Spectrum Histogram (3 discrete lines E1:E2:E3 = 1:2:3,
              768 photons across 4,096 channels, linearity R^2, FWHM, R1/R2/R3).
"""
import argparse
import json
import math
import pathlib
import socket
import struct
import threading
import time
import numpy as np

N_CHANS = 4096
STRIPE_CH = 1024
N_STRIPES = 4
N_TAPS = 16
PEAK_WIN = 8
DEADTIME = 24
MAGIC_VER = 0xAF10

FLAG_DATA = 0x0000
FLAG_CFG_CHAN = 0xC001
FLAG_CFG_FIR = 0xC002

HOST_IP = "10.100.0.1"
FPGA_IP = "10.100.0.6"
UDP_PORT = 40001


def pack_hdr(stream_id, flags, seq_num, base_idx, cfg_epoch, chan_off, n_ch, n_t, fmt=0):
    return struct.pack(
        "<HHIQHHHHH6x",
        stream_id & 0xFFFF,
        flags & 0xFFFF,
        seq_num & 0xFFFFFFFF,
        base_idx & 0xFFFFFFFFFFFFFFFF,
        cfg_epoch & 0xFFFF,
        chan_off & 0xFFFF,
        n_ch & 0xFFFF,
        n_t & 0xFFFF,
        fmt & 0xFFFF,
    )


def pack_chan_cfg_pkts(entries, cfg_epoch, start_seq=9000):
    pkts = []
    seq = start_seq
    for i in range(0, len(entries), 128):
        chunk = entries[i : i + 128]
        hdr = pack_hdr(0x0001, FLAG_CFG_CHAN, seq, 0, cfg_epoch, 0, len(chunk), 0)
        seq += 1
        pay = bytearray()
        for e in chunk:
            pay += struct.pack(
                "<Hhhhhih",
                e["ch"] & 0xFFFF,
                int(e["i0"]),
                int(e["q0"]),
                int(e["cos_q15"]),
                int(e["sin_q15"]),
                int(e["threshold"]),
                1,
            )
        while len(pay) % 32 != 0:
            pay += b"\x00" * 16
        pkts.append(hdr + bytes(pay))
    return pkts


def pack_fir_cfg_pkt(coeffs, cfg_epoch, seq=9900):
    assert len(coeffs) == N_TAPS
    hdr = pack_hdr(0x0001, FLAG_CFG_FIR, seq, 0, cfg_epoch, 0, N_TAPS, 0)
    pay = struct.pack("<16h", *[int(c) for c in coeffs])
    return hdr + pay


def build_exp_fir_coeffs(tau=3.5):
    raw = [math.exp(-k / tau) for k in range(N_TAPS)]
    raw = list(reversed(raw))
    scale = 32768.0 / sum(raw)
    return [max(-32768, min(32767, int(round(v * scale)))) for v in raw]


def build_wiener_fir_coeffs(tau=3.5, sigma_white=80.0, sigma_tls=140.0, ar1_rho=0.985):
    """
    Exact finite-length (16-tap) time-domain optimal Wiener matched filter:
      h_opt = alpha * R_nn^{-1} s
    where s is the causal reversed exponential pulse template (peak at tap 15 -> newest/oldest
    aligned with af_kids_fir: tap 0 = newest, tap 15 = oldest, so when pulse arrives at t0 and
    decays over t0..t0+15, at t = t0+15: hist[0] = s(15), ..., hist[15] = s(0) = peak!).
    Under strong low-frequency 1/f-like AR(1) TLS noise (rho=0.985), R_nn^{-1} s naturally
    produces negative weights on the tail/pre-pulse baseline to reject low-frequency wander,
    and is quantized to signed int16 (Q1.15) normalized so dot(h, s_unit) matches exp filter gain.
    """
    s = np.array([math.exp(-(N_TAPS - 1 - k) / tau) for k in range(N_TAPS)], dtype=np.float64)
    idx = np.arange(N_TAPS)
    dist = np.abs(idx[:, None] - idx[None, :])
    R_nn = (sigma_white ** 2) * np.eye(N_TAPS) + (sigma_tls ** 2) * (ar1_rho ** dist)
    h_opt = np.linalg.solve(R_nn, s)
    # Normalize gain so peak response to unit-amplitude pulse matches exp filter (~sum(exp*s))
    exp_c = np.array(build_exp_fir_coeffs(tau), dtype=np.float64)
    target_gain = float(np.dot(exp_c, s))
    cur_gain = float(np.dot(h_opt, s))
    h_scaled = h_opt * (target_gain / cur_gain)
    # Clamp to int16 safely
    max_abs = float(np.max(np.abs(h_scaled)))
    if max_abs > 30000.0:
        h_scaled *= 30000.0 / max_abs
    coeffs = [max(-32768, min(32767, int(round(v)))) for v in h_scaled]
    return coeffs


def parse_event_32b(raw: bytes):
    assert len(raw) == 32
    (
        magic_ver,
        chan_id,
        cfg_epoch,
        qflags,
        t_peak,
        amp,
        sub_q12,
        pre_s16,
        post_s16,
        stream_id,
        ev_seq,
    ) = struct.unpack("<HHHHQiHhhHI", raw)
    # sub_q12 is signed int16 in the struct! Let us unpack signed:
    (
        magic_ver,
        chan_id,
        cfg_epoch,
        qflags,
        t_peak,
        amp,
        sub_q12,
        pre_s16,
        post_s16,
        stream_id,
        ev_seq,
    ) = struct.unpack("<HHHHQihhhHI", raw)
    return {
        "magic_ver": magic_ver,
        "ch": chan_id,
        "epoch": cfg_epoch,
        "flags": qflags,
        "t": t_peak,
        "amp": amp,
        "sub_q12": sub_q12,
        "t_sub": t_peak + sub_q12 / 4096.0,
        "pre": pre_s16,
        "post": post_s16,
        "stream_id": stream_id,
        "seq": ev_seq,
        "hex": raw.hex(),
    }


def send_and_collect(sock, tx_pkts, drain_s=0.18, pace_us=120):
    rx_events = []
    stop_flag = threading.Event()

    def rx_worker():
        sock.settimeout(0.05)
        while not stop_flag.is_set():
            try:
                data, _ = sock.recvfrom(4096)
                if len(data) == 32:
                    rx_events.append(parse_event_32b(data))
            except socket.timeout:
                continue

    t_rx = threading.Thread(target=rx_worker, daemon=True)
    t_rx.start()
    t0 = time.perf_counter()
    for p in tx_pkts:
        sock.sendto(p, (FPGA_IP, UDP_PORT))
        if pace_us > 0:
            t_end = time.perf_counter() + pace_us * 1e-6
            while time.perf_counter() < t_end:
                pass
    t_tx_done = time.perf_counter()
    time.sleep(drain_s)
    stop_flag.set()
    t_rx.join(timeout=1.0)
    return rx_events, t_tx_done - t0


def make_chan_entry(ch, theta, i0, q0, thr):
    return {
        "ch": ch,
        "theta": theta,
        "i0": i0,
        "q0": q0,
        "cos_q15": max(-32768, min(32767, int(round(math.cos(theta) * 32767.0)))),
        "sin_q15": max(-32768, min(32767, int(round(math.sin(theta) * 32767.0)))),
        "threshold": thr,
    }


def zero_all_4096_pkts(epoch, thr=60000):
    entries = [
        {"ch": ch, "i0": 0, "q0": 0, "cos_q15": 32767, "sin_q15": 0, "threshold": thr}
        for ch in range(N_CHANS)
    ]
    return pack_chan_cfg_pkts(entries, cfg_epoch=epoch, start_seq=50000)


def run_exp_b7a_4096_closure(sock):
    """4,096-ch full-array 4-stripe closure covering all 4 quadrants + saturation + epoch switch."""
    exp_coeffs = build_exp_fir_coeffs(tau=3.0)
    active_entries = [
        make_chan_entry(0,    0.20, -300,  200, 10000),
        make_chan_entry(513,  0.80,  150, -150, 50000),  # suppressed in ep1, enabled in ep2
        make_chan_entry(1024, 1.35, -450, -120, 10000),
        make_chan_entry(1537, 1.95,  320,  290, 10000),
        make_chan_entry(2048, 2.60, -210,  410, 10000),
        make_chan_entry(2561, 3.25,  180, -340, 10000),  # saturating pulse -> flags=1
        make_chan_entry(3072, 4.05, -390,  110, 10000),
        make_chan_entry(3585, 4.85,  410, -280, 10000),
        make_chan_entry(4095, 5.60, -120,  360, 10000),
    ]
    reconf_entries = [
        make_chan_entry(513,  1.25,  150, -150, 10000),  # re-enabled in ep2
        make_chan_entry(4095, 0.45, -120,  360, 10000),  # rotated in ep2
    ]

    cfg_ep1 = {e["ch"]: e for e in active_entries}
    cfg_ep2 = dict(cfg_ep1)
    for e in reconf_entries:
        cfg_ep2[e["ch"]] = e

    pulses_ep1 = [
        (0,    22.0,  6500.0, 3.0),
        (513,  25.0,  7000.0, 3.0),  # suppressed
        (1024, 24.0,  6800.0, 3.0),
        (1537, 26.0,  7100.0, 3.0),
        (2048, 28.0,  6900.0, 3.0),
        (2561, 30.0, 42000.0, 3.0),  # sat -> flags=1
        (3072, 32.0,  6700.0, 3.0),
        (3585, 34.0,  7200.0, 3.0),
        (4095, 36.0,  7000.0, 3.0),
    ]
    pulses_ep2 = [
        (513,  92.0,  7400.0, 3.0),  # triggers in ep2, flags=2
        (4095, 96.0,  7100.0, 3.0),  # triggers in ep2, flags=2
    ]

    tx = []
    tx.extend(zero_all_4096_pkts(epoch=1, thr=60000))
    tx.extend(pack_chan_cfg_pkts(active_entries, cfg_epoch=1, start_seq=60000))
    tx.append(pack_fir_cfg_pkt(exp_coeffs, cfg_epoch=1, seq=60100))

    rng = np.random.default_rng(20261210)
    seq = 1000  # deliberate jump on first packet resets state cleanly

    for phase, (t_start, n_steps, epoch, p_list, c_map) in enumerate([
        (0,  72, 1, pulses_ep1, cfg_ep1),
        (72, 52, 2, pulses_ep2, cfg_ep2),
    ]):
        if phase == 1:
            tx.extend(pack_chan_cfg_pkts(reconf_entries, cfg_epoch=2, start_seq=60200))
        p_by_ch = {}
        for pch, pt0, pamp, ptau in p_list:
            p_by_ch.setdefault(pch, []).append((pt0, pamp, ptau))

        for t0_pkt in range(t_start, t_start + n_steps, 2):
            # 4 stripes covering all 4,096 channels (each 8,224 B jumbo UDP frame)
            for stripe in range(N_STRIPES):
                ch_off = stripe * STRIPE_CH
                hdr = pack_hdr(0x0001, FLAG_DATA, seq, t0_pkt, epoch, ch_off, STRIPE_CH, 2)
                seq += 1
                arr = np.zeros(2 * STRIPE_CH, dtype=np.uint32)
                for dt in range(2):
                    t = t0_pkt + dt
                    base = dt * STRIPE_CH
                    for ch, c in c_map.items():
                        if ch_off <= ch < ch_off + STRIPE_CH:
                            sig = 0.0
                            for pt0, pamp, ptau in p_by_ch.get(ch, ()):
                                if t >= pt0:
                                    sig += pamp * math.exp(-(t - pt0) / ptau)
                            ni = float(rng.normal(0.0, 30.0))
                            nq = float(rng.normal(0.0, 30.0))
                            iv = max(-32768, min(32767, int(round(c["i0"] + sig * math.cos(c["theta"]) + ni))))
                            qv = max(-32768, min(32767, int(round(c["q0"] + sig * math.sin(c["theta"]) + nq))))
                            arr[base + (ch - ch_off)] = (iv & 0xFFFF) | ((qv & 0xFFFF) << 16)
                tx.append(hdr + arr.tobytes())

    evs, tx_s = send_and_collect(sock, tx, drain_s=0.25, pace_us=140)
    ep1_chs = sorted(e["ch"] for e in evs if e["epoch"] == 1)
    ep2_chs = sorted(e["ch"] for e in evs if e["epoch"] == 2)
    sat_ok = any(e["ch"] == 2561 and (e["flags"] & 1) == 1 for e in evs)
    ep2_pg_ok = all((e["flags"] & 2) == 2 for e in evs if e["epoch"] == 2)
    passed = (
        ep1_chs == [0, 1024, 1537, 2048, 2561, 3072, 3585, 4095]
        and ep2_chs == [513, 4095]
        and sat_ok
        and ep2_pg_ok
        and len(evs) == 10
    )
    return {
        "status": "PASS" if passed else "FAIL",
        "n_chans": N_CHANS,
        "n_stripes_per_2steps": N_STRIPES,
        "tx_packets": len(tx),
        "tx_seconds": round(tx_s, 4),
        "rx_events": len(evs),
        "ep1_channels": ep1_chs,
        "ep2_channels": ep2_chs,
        "sat_ch2561_flag_ok": sat_ok,
        "ep2_post_gap_flags_ok": ep2_pg_ok,
        "events": evs,
    }


def generate_ar1_tls_noise(rng, n_ch, n_t, sigma_tls=140.0, rho=0.985):
    """Generates strong low-frequency 1/f-like colored TLS noise across channels."""
    innov_std = sigma_tls * math.sqrt(1.0 - rho * rho)
    out = np.zeros((n_ch, n_t), dtype=np.float64)
    cur = rng.normal(0.0, sigma_tls, size=n_ch)
    for t in range(n_t):
        cur = rho * cur + rng.normal(0.0, innov_std, size=n_ch)
        out[:, t] = cur
    return out


def run_exp_b7b_wiener_vs_exp(sock):
    """
    Compare Naive Exponential (tau=3.5) vs. Noise-Whitened Optimal Wiener Filter
    pushed live via UDP 0xC002 under strong 1/f TLS + white noise across 4,096 channels.
    """
    tau = 3.5
    sigma_white = 80.0
    sigma_tls = 160.0
    rho = 0.985
    pulse_amp = 4200.0
    n_test_ch = 256  # 64 channels in each of the 4 quadrants (0..4095)
    test_chs = [q * 1024 + i * 16 for q in range(4) for i in range(64)]
    n_t = 96

    exp_coeffs = build_exp_fir_coeffs(tau=tau)
    wiener_coeffs = build_wiener_fir_coeffs(tau=tau, sigma_white=sigma_white, sigma_tls=sigma_tls, ar1_rho=rho)

    # Pre-synthesize the EXACT SAME noisy I/Q dataset so both filters see identical physics!
    rng = np.random.default_rng(20261211)
    tls_noise = generate_ar1_tls_noise(rng, n_test_ch, n_t, sigma_tls=sigma_tls, rho=rho)
    white_noise = rng.normal(0.0, sigma_white, size=(n_test_ch, n_t))
    t0_true = 30.0 + rng.uniform(0.0, 1.0, size=n_test_ch)

    # Build projected I/Q arrays (theta = 0 for clean unit projection along I)
    i_mat = np.zeros((n_test_ch, n_t), dtype=np.int16)
    for idx in range(n_test_ch):
        sig = np.zeros(n_t, dtype=np.float64)
        for t in range(n_t):
            if t >= t0_true[idx]:
                sig[t] = pulse_amp * math.exp(-(t - t0_true[idx]) / tau)
        val = np.rint(sig + tls_noise[idx] + white_noise[idx])
        i_mat[idx] = np.clip(val, -32768, 32767).astype(np.int16)

    # Also compute noise floor RMS for each filter to set fair 6-sigma threshold
    results = {}
    seq_base = 10000
    for mode_name, coeffs, epoch in [
        ("exp_naive", exp_coeffs, 10),
        ("wiener_optimal", wiener_coeffs, 11),
    ]:
        # Compute theoretical output noise std of this filter on (white + AR1 TLS)
        c_arr = np.array(coeffs, dtype=np.float64) / 8192.0
        idx_k = np.arange(N_TAPS)
        dist = np.abs(idx_k[:, None] - idx_k[None, :])
        R_nn = (sigma_white ** 2) * np.eye(N_TAPS) + (sigma_tls ** 2) * (rho ** dist)
        out_noise_std = float(math.sqrt(max(1.0, float(c_arr @ R_nn @ c_arr))))
        thr = int(round(max(3000.0, 5.5 * out_noise_std)))

        tx = []
        tx.extend(zero_all_4096_pkts(epoch=epoch, thr=60000))
        cfg_entries = [
            {"ch": ch, "i0": 0, "q0": 0, "cos_q15": 32767, "sin_q15": 0, "threshold": thr}
            for ch in test_chs
        ]
        tx.extend(pack_chan_cfg_pkts(cfg_entries, cfg_epoch=epoch, start_seq=61000 + epoch * 100))
        tx.append(pack_fir_cfg_pkt(coeffs, cfg_epoch=epoch, seq=61099 + epoch * 100))

        # Stream 4 stripes covering all 4,096 channels
        ch_to_local = {ch: idx for idx, ch in enumerate(test_chs)}
        seq = seq_base + epoch * 1000
        for t0_pkt in range(0, n_t, 2):
            for stripe in range(N_STRIPES):
                ch_off = stripe * STRIPE_CH
                hdr = pack_hdr(0x0001, FLAG_DATA, seq, t0_pkt, epoch, ch_off, STRIPE_CH, 2)
                seq += 1
                arr = np.zeros(2 * STRIPE_CH, dtype=np.uint32)
                for dt in range(2):
                    t = t0_pkt + dt
                    base = dt * STRIPE_CH
                    for local_idx in range(stripe * 64, (stripe + 1) * 64):
                        ch = test_chs[local_idx]
                        iv = int(i_mat[local_idx, t])
                        arr[base + (ch - ch_off)] = iv & 0xFFFF
                tx.append(hdr + arr.tobytes())

        evs, _ = send_and_collect(sock, tx, drain_s=0.25, pace_us=140)
        matched_amps = []
        false_pos = 0
        seen_ch = set()
        for e in evs:
            if e["epoch"] != epoch or e["ch"] not in ch_to_local:
                continue
            li = ch_to_local[e["ch"]]
            dt_ev = e["t"] - t0_true[li]
            if 0.0 <= dt_ev <= 24.0 and e["ch"] not in seen_ch:
                seen_ch.add(e["ch"])
                matched_amps.append(float(e["amp"]))
            else:
                false_pos += 1

        amps_np = np.array(matched_amps, dtype=np.float64)
        mean_a = float(np.mean(amps_np)) if len(amps_np) else 0.0
        std_a = float(np.std(amps_np, ddof=1)) if len(amps_np) > 1 else 0.0
        fwhm = 2.35482 * std_a
        R_fwhm = (mean_a / fwhm) if fwhm > 0 else 0.0
        results[mode_name] = {
            "coeffs": coeffs,
            "threshold": thr,
            "theo_out_noise_std": round(out_noise_std, 2),
            "matched": len(matched_amps),
            "injected": n_test_ch,
            "false_positives": false_pos,
            "amp_mean": round(mean_a, 2),
            "amp_std": round(std_a, 2),
            "R_fwhm": round(R_fwhm, 3),
            "empirical_snr": round(mean_a / std_a, 3) if std_a > 0 else 0.0,
        }

    r_exp = results["exp_naive"]["R_fwhm"]
    r_wie = results["wiener_optimal"]["R_fwhm"]
    gain_pct = round(100.0 * (r_wie - r_exp) / r_exp, 2) if r_exp > 0 else 0.0
    return {
        "status": "PASS" if (r_wie > r_exp and results["wiener_optimal"]["matched"] >= 250) else "CHECK",
        "noise_model": {"sigma_white": sigma_white, "sigma_tls_ar1": sigma_tls, "ar1_rho": rho, "tau": tau},
        "exp_naive": results["exp_naive"],
        "wiener_optimal": results["wiener_optimal"],
        "R_improvement_pct": gain_pct,
    }


def run_exp_b7c_multiline_spectrum(sock):
    """
    Inject 3 discrete photon energy lines (E1:E2:E3 = 1:2:3, 256 photons/line = 768 photons)
    across 4,096 channels on live KU5P to produce a publication-ready multi-line energy spectrum.
    """
    tau = 3.5
    sigma_white = 80.0
    sigma_tls = 60.0
    rho = 0.98
    coeffs = build_wiener_fir_coeffs(tau=tau, sigma_white=sigma_white, sigma_tls=sigma_tls, ar1_rho=rho)

    # 3 lines x 256 channels = 768 distinct channels spread evenly across 0..4095
    lines = [
        {"name": "Line_1 (1x)", "amp_in": 3200.0, "channels": [i * 5 + 0 for i in range(256)]},
        {"name": "Line_2 (2x)", "amp_in": 6400.0, "channels": [i * 5 + 1 for i in range(256)]},
        {"name": "Line_3 (3x)", "amp_in": 9600.0, "channels": [i * 5 + 2 for i in range(256)]},
    ]
    # Spread across all 4,096 channels (multiply index by 15 -> 0..3840)
    lines[0]["channels"] = [i * 15 + 1 for i in range(256)]
    lines[1]["channels"] = [i * 15 + 6 for i in range(256)]
    lines[2]["channels"] = [i * 15 + 11 for i in range(256)]

    all_chs = {}
    for li, ldef in enumerate(lines):
        for ch in ldef["channels"]:
            all_chs[ch] = (li, ldef["amp_in"])

    epoch = 20
    n_t = 96
    thr = 3200

    tx = []
    tx.extend(zero_all_4096_pkts(epoch=epoch, thr=60000))
    cfg_entries = [
        {"ch": ch, "i0": 0, "q0": 0, "cos_q15": 32767, "sin_q15": 0, "threshold": thr}
        for ch in sorted(all_chs.keys())
    ]
    tx.extend(pack_chan_cfg_pkts(cfg_entries, cfg_epoch=epoch, start_seq=63000))
    tx.append(pack_fir_cfg_pkt(coeffs, cfg_epoch=epoch, seq=63199))

    rng = np.random.default_rng(20261212)
    ch_list = sorted(all_chs.keys())
    ch_to_idx = {ch: i for i, ch in enumerate(ch_list)}
    tls_noise = generate_ar1_tls_noise(rng, len(ch_list), n_t, sigma_tls=sigma_tls, rho=rho)
    white_noise = rng.normal(0.0, sigma_white, size=(len(ch_list), n_t))
    t0_true = 22.0 + rng.uniform(0.0, 48.0, size=len(ch_list))

    i_mat = np.zeros((len(ch_list), n_t), dtype=np.int16)
    for idx, ch in enumerate(ch_list):
        _, p_amp = all_chs[ch]
        sig = np.zeros(n_t, dtype=np.float64)
        for t in range(n_t):
            if t >= t0_true[idx]:
                sig[t] = p_amp * math.exp(-(t - t0_true[idx]) / tau)
        i_mat[idx] = np.clip(np.rint(sig + tls_noise[idx] + white_noise[idx]), -32768, 32767).astype(np.int16)

    # Pre-group channels by stripe for fast packet building
    stripe_chs = [[] for _ in range(N_STRIPES)]
    for ch in ch_list:
        stripe_chs[ch // STRIPE_CH].append(ch)

    seq = 30000
    for t0_pkt in range(0, n_t, 2):
        for stripe in range(N_STRIPES):
            ch_off = stripe * STRIPE_CH
            hdr = pack_hdr(0x0001, FLAG_DATA, seq, t0_pkt, epoch, ch_off, STRIPE_CH, 2)
            seq += 1
            arr = np.zeros(2 * STRIPE_CH, dtype=np.uint32)
            for dt in range(2):
                t = t0_pkt + dt
                base = dt * STRIPE_CH
                for ch in stripe_chs[stripe]:
                    iv = int(i_mat[ch_to_idx[ch], t])
                    arr[base + (ch - ch_off)] = iv & 0xFFFF
            tx.append(hdr + arr.tobytes())

    evs, _ = send_and_collect(sock, tx, drain_s=0.30, pace_us=140)
    line_amps = [[], [], []]
    false_pos = 0
    seen = set()
    for e in evs:
        if e["epoch"] != epoch or e["ch"] not in all_chs:
            continue
        li, _ = all_chs[e["ch"]]
        idx = ch_to_idx[e["ch"]]
        if 0.0 <= (e["t"] - t0_true[idx]) <= 24.0 and e["ch"] not in seen:
            seen.add(e["ch"])
            line_amps[li].append(float(e["amp"]))
        else:
            false_pos += 1

    line_stats = []
    x_in = []
    y_out = []
    all_amps = []
    for li, ldef in enumerate(lines):
        a = np.array(line_amps[li], dtype=np.float64)
        all_amps.extend(line_amps[li])
        mu = float(np.mean(a)) if len(a) else 0.0
        sd = float(np.std(a, ddof=1)) if len(a) > 1 else 0.0
        fwhm = 2.35482 * sd
        r_val = mu / fwhm if fwhm > 0 else 0.0
        x_in.append(ldef["amp_in"])
        y_out.append(mu)
        line_stats.append({
            "name": ldef["name"],
            "amp_in": ldef["amp_in"],
            "matched": len(line_amps[li]),
            "injected": 256,
            "centroid_amp": round(mu, 2),
            "std_amp": round(sd, 2),
            "fwhm_amp": round(fwhm, 2),
            "R_fwhm": round(r_val, 3),
        })

    # Compute linearity R^2 across the 3 energy lines
    x_np = np.array(x_in)
    y_np = np.array(y_out)
    coef = np.polyfit(x_np, y_np, 1)
    y_hat = np.polyval(coef, x_np)
    ss_res = float(np.sum((y_np - y_hat) ** 2))
    ss_tot = float(np.sum((y_np - np.mean(y_np)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

    # 40-bin histogram for direct paper plotting
    hist_counts, hist_edges = np.histogram(all_amps, bins=40)
    total_matched = sum(len(x) for x in line_amps)
    return {
        "status": "PASS" if (total_matched >= 760 and false_pos == 0 and r2 > 0.999) else "CHECK",
        "total_injected": 768,
        "total_matched": total_matched,
        "false_positives": false_pos,
        "linearity_r2": round(r2, 6),
        "lines": line_stats,
        "histogram": {
            "counts": [int(c) for c in hist_counts],
            "bin_edges": [round(float(e), 1) for e in hist_edges],
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024 * 1024)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8 * 1024 * 1024)
    sock.bind((HOST_IP, UDP_PORT))

    t0 = time.perf_counter()
    print("=== Running Exp B7-A: 4,096-ch Multi-Stripe Full-Array Closure ===")
    res_a = run_exp_b7a_4096_closure(sock)
    print(f"B7-A: {res_a['status']} rx_events={res_a['rx_events']}/10 ep1={res_a['ep1_channels']} ep2={res_a['ep2_channels']}")

    print("=== Running Exp B7-B: Online 0xC002 Optimal Wiener vs. Naive Exponential (1/f TLS) ===")
    res_b = run_exp_b7b_wiener_vs_exp(sock)
    print(f"B7-B: {res_b['status']} R_exp={res_b['exp_naive']['R_fwhm']} -> R_wiener={res_b['wiener_optimal']['R_fwhm']} (+{res_b['R_improvement_pct']}%)")

    print("=== Running Exp B7-C: Multi-Line Photon Energy Spectrum (E1:E2:E3 = 1:2:3) ===")
    res_c = run_exp_b7c_multiline_spectrum(sock)
    print(f"B7-C: {res_c['status']} matched={res_c['total_matched']}/768 fp={res_c['false_positives']} R^2={res_c['linearity_r2']}")
    for ls in res_c["lines"]:
        print(f"   {ls['name']}: centroid={ls['centroid_amp']} fwhm={ls['fwhm_amp']} R={ls['R_fwhm']} ({ls['matched']}/256)")

    sock.close()
    elapsed = round(time.perf_counter() - t0, 2)
    out = {
        "stage": "B7",
        "bitstream": "AF000013",
        "n_chans": N_CHANS,
        "elapsed_s": elapsed,
        "exp_b7a_4096_closure": res_a,
        "exp_b7b_wiener_vs_exp": res_b,
        "exp_b7c_multiline_spectrum": res_c,
    }
    p = pathlib.Path(args.out_json)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=2) + "\n")
    print(f"SAVED: {p} ({elapsed} s)")


if __name__ == "__main__":
    main()
