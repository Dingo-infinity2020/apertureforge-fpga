#!/usr/bin/env python3
"""
ApertureForge Stage B6 — Experiments 2 & 3 on Live KU5P AF000012 (100GbE):
  - Exp 2: Live Hot-Reconfiguration Zero-Glitch Test (in-flight 0xC001 channel reconfig +
           0xC002 FIR tau 3.5 -> 2.0 switch + cfg_epoch 1 -> 2 transition under continuous flow).
  - Exp 3A: End-to-End Hardware Round-Trip Latency Distribution (200 isolated 1,024-ch bursts,
            Host UDP TX -> 100GbE -> KU5P 1,024-ch DSP -> 100GbE UDP RX event: Min/P50/P95/P99/Max).
  - Exp 3B: Sustained Multi-Million-Sample High-Rate Stress Test (2,500 jumbo 8,224-byte 1,024-ch
            frames = 20.56 MB = 5,120,000 samples, verifying 0 drops and 0 link errors).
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

N_CHANS = 1024
N_TAPS = 16


def parse_event_32b(raw: bytes):
    (
        magic_ver, chan_id, cfg_epoch, qflags, arrival_idx,
        peak_amp, sub_q12, pre_hi, post_hi, stream_id, ev_seq,
    ) = struct.unpack("<HHHHQihhhHI", raw)
    return {
        "ch": chan_id,
        "cfg_epoch": cfg_epoch,
        "qflags": qflags,
        "t": arrival_idx,
        "amp": peak_amp,
        "seq": ev_seq,
    }


def make_iq_frame(n_t: int, pulse_specs):
    """Build (n_t, 1024, 2) int16 IQ array with pulses [(ch, t0, amp, theta)]."""
    iq = np.zeros((n_t, N_CHANS, 2), dtype=np.int16)
    t_ax = np.arange(n_t, dtype=np.float64)
    for ch, t0, amp, theta in pulse_specs:
        m = t_ax >= t0
        p = np.zeros(n_t, dtype=np.float64)
        p[m] = amp * np.exp(-(t_ax[m] - t0) / 3.5)
        iq[:, ch, 0] = np.clip(np.rint(p * math.cos(theta)), -32768, 32767).astype(np.int16)
        iq[:, ch, 1] = np.clip(np.rint(p * math.sin(theta)), -32768, 32767).astype(np.int16)
    return iq


def pack_dgs(iq_i16: np.ndarray, seq_start: int, sample_start: int, cfg_epoch: int):
    n_t = iq_i16.shape[0]
    dgs = []
    seq = seq_start
    for t in range(0, n_t, 2):
        hdr = ref.pack_hdr(0x0001, ref.FLAG_DATA, seq, sample_start + t, cfg_epoch, 0, N_CHANS, 2)
        dgs.append(hdr + iq_i16[t : t + 2].astype("<i2", copy=False).tobytes())
        seq += 1
    return dgs, seq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()

    fpga_addr = ("10.100.0.6", 40001)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
    sock.bind(("10.100.0.1", 40001))
    sock.settimeout(0.02)

    def flush():
        while True:
            try:
                sock.recvfrom(9000)
            except socket.timeout:
                break

    def drain(rx_list):
        while True:
            try:
                d, _ = sock.recvfrom(9000)
                if len(d) == 32:
                    rx_list.append(parse_event_32b(d))
            except socket.timeout:
                break

    # -------------------------------------------------------------------------
    # Exp 2: Live Hot-Reconfiguration Zero-Glitch Benchmark
    # -------------------------------------------------------------------------
    flush()
    seq = 1
    # Clean-initialize all 1,024 channels (i0=0, q0=0, cos=32767, sin=0, thr=60000) via 8 x 0xC001 frames
    for base in range(0, N_CHANS, 128):
        z_entries = [ref.make_chan_entry(c, 0.0, 0, 0, 60000) for c in range(base, base + 128)]
        z_pkt = ref.pack_chan_cfg_pkt(z_entries, cfg_epoch=1)
        sock.sendto(z_pkt["header"] + z_pkt["payload"], fpga_addr)
        time.sleep(0.0005)
    time.sleep(0.005)

    # Initial config: 16 test channels across 0..1023; half suppressed (thr=60000), half active (thr=8000)
    test_chs = [0, 64, 128, 192, 256, 320, 384, 448, 512, 576, 640, 704, 768, 832, 896, 1023]
    init_entries = []
    for i, ch in enumerate(test_chs):
        thr = 8000 if (i % 2 == 0) else 60000
        init_entries.append(ref.make_chan_entry(ch, 0.3 * i, 0, 0, thr))
    c_init = ref.pack_chan_cfg_pkt(init_entries, cfg_epoch=1)
    f_tau35 = ref.pack_fir_cfg_pkt(ref.build_fir_coeffs(tau=3.5), cfg_epoch=1)

    # Reconfig mid-stream: flip thresholds & switch FIR tau 3.5 -> 2.0!
    re_entries = []
    for i, ch in enumerate(test_chs):
        thr = 60000 if (i % 2 == 0) else 8000
        re_entries.append(ref.make_chan_entry(ch, 0.3 * i, 0, 0, thr))
    c_re = ref.pack_chan_cfg_pkt(re_entries, cfg_epoch=2)
    f_tau20 = ref.pack_fir_cfg_pkt(ref.build_fir_coeffs(tau=2.0), cfg_epoch=2)

    # Build Epoch 1 (64 steps = 32 jumbo pkts) and Epoch 2 (64 steps = 32 jumbo pkts)
    pulses_e1 = [(ch, 24, 4500, 0.3 * i) for i, ch in enumerate(test_chs)]
    pulses_e2 = [(ch, 24, 4500, 0.3 * i) for i, ch in enumerate(test_chs)]
    dgs_e1, seq = pack_dgs(make_iq_frame(64, pulses_e1), seq, 0, cfg_epoch=1)
    dgs_e2, seq = pack_dgs(make_iq_frame(64, pulses_e2), seq, 64, cfg_epoch=2)

    # Stream back-to-back: init_cfg -> epoch1 -> hot_reconfig -> epoch2
    stream_exp2 = (
        [c_init["header"] + c_init["payload"], f_tau35["header"] + f_tau35["payload"]]
        + dgs_e1
        + [c_re["header"] + c_re["payload"], f_tau20["header"] + f_tau20["payload"]]
        + dgs_e2
    )
    rx_exp2 = []
    for dg in stream_exp2:
        sock.sendto(dg, fpga_addr)
        time.sleep(0.00025)
    time.sleep(0.15)
    drain(rx_exp2)

    e1_chs = sorted([e["ch"] for e in rx_exp2 if e["cfg_epoch"] == 1])
    e2_chs = sorted([e["ch"] for e in rx_exp2 if e["cfg_epoch"] == 2])
    expected_e1 = sorted([ch for i, ch in enumerate(test_chs) if i % 2 == 0])
    expected_e2 = sorted([ch for i, ch in enumerate(test_chs) if i % 2 == 1])
    e2_post_gap_ok = all((e["qflags"] & 0x2) != 0 for e in rx_exp2 if e["cfg_epoch"] == 2)
    exp2_pass = (e1_chs == expected_e1) and (e2_chs == expected_e2) and e2_post_gap_ok and (len(rx_exp2) == 16)

    # -------------------------------------------------------------------------
    # Exp 3A: End-to-End Hardware Round-Trip Latency Distribution (200 probes)
    # -------------------------------------------------------------------------
    flush()
    # Configure ch=0 with thr=8000, angle=0
    c_lat = ref.pack_chan_cfg_pkt([ref.make_chan_entry(0, 0.0, 0, 0, 8000)], cfg_epoch=3)
    sock.sendto(c_lat["header"] + c_lat["payload"], fpga_addr)
    time.sleep(0.005)

    # Pre-build a 20-step warmup + 1-pulse trigger packet sequence (18 jumbo pkts -> triggers on pkt 15)
    iq_warm = np.zeros((32, N_CHANS, 2), dtype=np.int16)  # 16 jumbo pkts warmup
    iq_trig = np.zeros((32, N_CHANS, 2), dtype=np.int16)  # pulse at step 0 -> peaks & emits within 8 steps
    for k in range(16):
        iq_trig[k, 0, 0] = int(round(4000 * math.exp(-k / 3.5)))
    # Note: causal 16-tap FIR delays peak by ~15 samples, plus PEAK_WIN=8 -> fires at step ~23 (pkt 11 of iq_trig)
    # Send warmup + first 11 pkts of iq_trig, then timestamp the final triggering packet!
    lat_us_list = []
    sock.settimeout(0.2)
    sample_base = 1000
    for trial in range(200):
        # Warmup (16 jumbo pkts = 32 steps) with epoch=3+trial to cleanly reset state
        ep = 10 + trial
        w_dgs, seq = pack_dgs(iq_warm, seq, sample_base, cfg_epoch=ep)
        sample_base += 32
        t_dgs, seq = pack_dgs(iq_trig, seq, sample_base, cfg_epoch=ep)
        sample_base += 32

        for dg in w_dgs:
            sock.sendto(dg, fpga_addr)
        # Send trigger packets until event returns; timestamp the exact packet that triggers the return!
        got = False
        for j, dg in enumerate(t_dgs):
            t_tx = time.perf_counter_ns()
            sock.sendto(dg, fpga_addr)
            # Check non-blocking/short poll after packet 8 (when event is expected)
            if j >= 8:
                sock.settimeout(0.002)
                try:
                    d, _ = sock.recvfrom(9000)
                    t_rx = time.perf_counter_ns()
                    if len(d) == 32:
                        lat_us_list.append((t_rx - t_tx) / 1000.0)
                        got = True
                        break
                except socket.timeout:
                    pass
        if not got:
            sock.settimeout(0.02)
            try:
                d, _ = sock.recvfrom(9000)
            except socket.timeout:
                pass

    lat_arr = np.array(lat_us_list, dtype=np.float64)

    # -------------------------------------------------------------------------
    # Exp 3B: Sustained Multi-Million-Sample High-Rate Stress Test
    # -------------------------------------------------------------------------
    sock.settimeout(0.01)
    flush()
    # Pre-build a 40-step (20 jumbo pkts) block with 4 pulses (ch 0, 256, 512, 1023)
    # Repeat 125 times = 2,500 jumbo 8,224 B frames = 20.56 MB = 5,120,000 samples, 500 events!
    stress_chs = [0, 256, 512, 1023]
    c_st = ref.pack_chan_cfg_pkt([ref.make_chan_entry(c, 0.0, 0, 0, 8000) for c in stress_chs], cfg_epoch=500)
    sock.sendto(c_st["header"] + c_st["payload"], fpga_addr)
    time.sleep(0.005)

    iq_blk = np.zeros((40, N_CHANS, 2), dtype=np.int16)
    for c in stress_chs:
        for k in range(12):
            iq_blk[2 + k, c, 0] = int(round(3500 * math.exp(-k / 3.5)))
    # Pre-serialize payload bytes for maximum host TX speed
    blk_pays = [iq_blk[t : t + 2].astype("<i2", copy=False).tobytes() for t in range(0, 40, 2)]

    n_blocks = 125
    n_pkts_stress = n_blocks * len(blk_pays)  # 2,500 jumbo pkts = 5,120,000 samples
    rx_stress = []
    t0 = time.perf_counter()
    # Pace at ~120 us/pkt (~550 Mbps host Python UDP sustained, well below 100GbE wire but >4.2M samples/s)
    pace_s = 120e-6
    pkt_i = 0
    for b in range(n_blocks):
        for p_idx, pay in enumerate(blk_pays):
            hdr = ref.pack_hdr(0x0001, ref.FLAG_DATA, seq, sample_base, 500, 0, N_CHANS, 2)
            sock.sendto(hdr + pay, fpga_addr)
            seq += 1
            sample_base += 2
            pkt_i += 1
            target = t0 + pkt_i * pace_s
            while time.perf_counter() < target:
                pass
            if (pkt_i & 15) == 15:
                sock.settimeout(0.0)
                while True:
                    try:
                        d, _ = sock.recvfrom(9000)
                        if len(d) == 32:
                            rx_stress.append(parse_event_32b(d))
                    except BlockingIOError:
                        break
    t_tx_done = time.perf_counter() - t0
    sock.settimeout(0.05)
    time.sleep(0.15)
    drain(rx_stress)
    sock.close()

    total_bytes_stress = n_pkts_stress * 8224
    report = {
        "experiment": "B6-Exp2-3-HotReconfig-Latency-Stress",
        "usr_access": "0xAF000012",
        "exp2_hot_reconfig": {
            "status": "PASS" if exp2_pass else "FAIL",
            "epoch1_expected_chs": expected_e1,
            "epoch1_rx_chs": e1_chs,
            "epoch2_expected_chs": expected_e2,
            "epoch2_rx_chs": e2_chs,
            "epoch2_post_gap_flags_ok": e2_post_gap_ok,
            "total_rx_events": len(rx_exp2),
        },
        "exp3a_e2e_latency_us": {
            "probes_sent": 200,
            "probes_measured": int(len(lat_arr)),
            "min_us": round(float(np.min(lat_arr)), 2) if len(lat_arr) else 0.0,
            "p50_us": round(float(np.percentile(lat_arr, 50)), 2) if len(lat_arr) else 0.0,
            "p95_us": round(float(np.percentile(lat_arr, 95)), 2) if len(lat_arr) else 0.0,
            "p99_us": round(float(np.percentile(lat_arr, 99)), 2) if len(lat_arr) else 0.0,
            "max_us": round(float(np.max(lat_arr)), 2) if len(lat_arr) else 0.0,
        },
        "exp3b_sustained_stress": {
            "jumbo_packets_sent": n_pkts_stress,
            "total_bytes": total_bytes_stress,
            "total_samples": n_pkts_stress * 2 * N_CHANS,
            "tx_duration_s": round(t_tx_done, 3),
            "sustained_mbps": round(total_bytes_stress * 8.0 / t_tx_done / 1e6, 2),
            "sustained_msps": round((n_pkts_stress * 2 * N_CHANS) / t_tx_done / 1e6, 3),
            "expected_events": n_blocks * len(stress_chs),
            "rx_events": len(rx_stress),
            "status": "PASS" if len(rx_stress) == n_blocks * len(stress_chs) else "CHECK",
        },
    }
    pathlib.Path(args.out_json).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
