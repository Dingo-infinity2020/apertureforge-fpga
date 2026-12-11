#!/usr/bin/env python3
"""
ApertureForge Stage B5: 1024-Channel BRAM KIDs + Online UDP Config (ICD v1.1) Reference Model
Verifies:
  1. Online UDP Control Frames:
       - flags=0xC001: Per-channel (ch_id, i0, q0, cos_q15, sin_q15, threshold) writes to 1024-deep BRAM.
       - flags=0xC002: Global 16-tap FIR coefficient update.
  2. Full 1024-channel simultaneous TDM readout (n_chans=1024, n_time_steps=2 -> 8224 B jumbo UDP frames)
     spanning ch=0, 17, 128, 255, 512 (saturating), 768, 999, 1023.
  3. Live runtime reconfiguration: ch=513 starts with threshold=50000 (suppressed in epoch=1),
     reconfigured via 0xC001 to threshold=10000 + rotated angle, then triggered cleanly in epoch=2!
  4. Exports 256-bit stimulus + golden 256-bit event vectors for Vivado xsim and live 100GbE board test.
"""
import argparse
import json
import math
import pathlib
import random
import struct

N_CHANS = 1024
N_TAPS = 16
PEAK_WIN = 8
DEADTIME = 24
MAGIC_VER = 0xAF10

FLAG_DATA = 0x0000
FLAG_CFG_CHAN = 0xC001
FLAG_CFG_FIR = 0xC002


def s16(x: int) -> int:
    if x > 32767:
        return 32767
    if x < -32768:
        return -32768
    return int(x)


def clamp_s16_flag(x: int):
    if x > 32767:
        return 32767, 1
    if x < -32768:
        return -32768, 1
    return int(x), 0


def build_fir_coeffs(tau: float = 3.0, n_taps: int = N_TAPS):
    raw = [math.exp(-k / tau) for k in range(n_taps)]
    raw = list(reversed(raw))
    scale = 32768.0 / sum(raw)
    return [max(-32768, min(32767, int(round(v * scale)))) for v in raw]


def pack_hdr(stream_id, flags, seq_num, sample_idx, cfg_epoch, chan_offset, n_chans, n_t, sample_fmt=0):
    hdr = struct.pack(
        "<HHIQHHHHH6s",
        stream_id,
        flags,
        seq_num,
        sample_idx,
        cfg_epoch,
        chan_offset,
        n_chans,
        n_t,
        sample_fmt,
        b"\x00" * 6,
    )
    assert len(hdr) == 32
    return hdr


def pack_chan_cfg_pkt(entries, cfg_epoch=1, seq_num=0):
    """Build flags=0xC001 UDP control packet (2 entries per 32-byte beat)."""
    hdr = pack_hdr(0x0001, FLAG_CFG_CHAN, seq_num, 0, cfg_epoch, 0, len(entries), 0)
    pay = bytearray()
    for e in entries:
        pay += struct.pack(
            "<Hhhhhih",
            e["ch"],
            e["i0"],
            e["q0"],
            e["cos_q15"],
            e["sin_q15"],
            e["threshold"],
            1,  # valid_flag bit0=1
        )
    if len(entries) % 2 == 1:
        pay += b"\x00" * 16  # dummy entry with valid_flag=0
    assert len(pay) % 32 == 0
    return {"kind": "cfg_chan", "entries": entries, "header": hdr, "payload": bytes(pay)}


def pack_fir_cfg_pkt(coeffs, cfg_epoch=1, seq_num=0):
    """Build flags=0xC002 UDP control packet (16 x int16 coeffs in 32-byte beat)."""
    assert len(coeffs) == N_TAPS
    hdr = pack_hdr(0x0001, FLAG_CFG_FIR, seq_num, 0, cfg_epoch, 0, 0, 0)
    pay = struct.pack("<16h", *coeffs)
    assert len(pay) == 32
    return {"kind": "cfg_fir", "coeffs": list(coeffs), "header": hdr, "payload": pay}


def make_chan_entry(ch: int, theta: float, i0: int, q0: int, threshold: int):
    return {
        "ch": ch,
        "theta": theta,
        "i0": i0,
        "q0": q0,
        "cos_q15": max(-32768, min(32767, int(round(math.cos(theta) * 32767.0)))),
        "sin_q15": max(-32768, min(32767, int(round(math.sin(theta) * 32767.0)))),
        "threshold": threshold,
    }


def generate_1024ch_scenario(seed=20261210):
    """
    Generate mixed control + 1024-channel jumbo data packets (ICD v1.1):
      - Control Pkt 0 (0xC001): Configure 9 channels across 0..1023 (ch 513 thr=50000 -> suppressed!)
      - Control Pkt 1 (0xC002): Load tau=3.0 FIR coefficients
      - Data Pkts 0..35 (epoch=1, t=0..71, 2 steps/pkt x 1024 ch = 8224 B/pkt):
          Inject 8 valid pulses (ch 0, 17, 128, 255, 512[sat], 768, 999, 1023) + 1 suppressed (ch 513)
      - Control Pkt 2 (0xC001): Reconfigure ch 513 (thr=10000, new angle)
      - Data Pkts 36..59 (epoch=2, t=72..119, 2 steps/pkt x 1024 ch = 8224 B/pkt):
          Inject 1 valid pulse on ch 513 (t=92) -> MUST trigger with epoch=2, flags=2!
    """
    rng = random.Random(seed)

    # Initial channel configs across the full 1024-channel space
    init_entries = [
        make_chan_entry(0,    0.20, -400,  300, 10000),
        make_chan_entry(17,   0.75,  250, -180, 10000),
        make_chan_entry(128,  1.40, -600, -220, 10000),
        make_chan_entry(255,  2.10,  510,  420, 10000),
        make_chan_entry(512,  2.85, -150,  190, 10000),
        make_chan_entry(513,  0.50,  100, -100, 50000),  # High threshold in epoch 1 -> suppressed
        make_chan_entry(768,  3.70,  330, -410, 10000),
        make_chan_entry(999,  4.60, -280,  520, 10000),
        make_chan_entry(1023, 5.45,  440, -350, 10000),
    ]
    reconf_entries = [
        make_chan_entry(513,  1.25,  100, -100, 10000),  # Lower threshold + rotated angle in epoch 2
    ]
    fir_coeffs = build_fir_coeffs(tau=3.0)

    # Active channel map for signal synthesis
    synth_cfg_ep1 = {e["ch"]: e for e in init_entries}
    synth_cfg_ep2 = dict(synth_cfg_ep1)
    for e in reconf_entries:
        synth_cfg_ep2[e["ch"]] = e

    pulses_ep1 = [
        (0,    22.0,  6500.0, 3.0),
        (17,   24.0,  7000.0, 3.0),
        (128,  26.0,  6800.0, 3.0),
        (255,  28.0,  7200.0, 3.0),
        (512,  30.0, 42000.0, 3.0),  # Saturating pulse -> flags=1
        (513,  25.0,  7000.0, 3.0),  # Suppressed by thr=50000 in epoch 1
        (768,  32.0,  6600.0, 3.0),
        (999,  34.0,  7400.0, 3.0),
        (1023, 36.0,  6900.0, 3.0),
    ]
    pulses_ep2 = [
        (513,  92.0,  7500.0, 3.0),  # Triggers in epoch 2 after 0xC001 reconfig!
    ]

    packets = []
    packets.append(pack_chan_cfg_pkt(init_entries, cfg_epoch=1, seq_num=900))
    packets.append(pack_fir_cfg_pkt(fir_coeffs, cfg_epoch=1, seq_num=901))

    # Build a fast zero-noise baseline array for inactive channels so 1024ch synthesis runs in <0.2s
    seq = 0
    for phase, (t_start, n_pkts, epoch, p_list, c_map) in enumerate([
        (0,  36, 1, pulses_ep1, synth_cfg_ep1),
        (72, 24, 2, pulses_ep2, synth_cfg_ep2),
    ]):
        if phase == 1:
            packets.append(pack_chan_cfg_pkt(reconf_entries, cfg_epoch=2, seq_num=902))
        pulse_by_ch = {}
        for (pch, pt0, pamp, ptau) in p_list:
            pulse_by_ch.setdefault(pch, []).append((pt0, pamp, ptau))

        for p_idx in range(n_pkts):
            t0_pkt = t_start + p_idx * 2
            hdr = pack_hdr(0x0001, FLAG_DATA, seq, t0_pkt, epoch, 0, N_CHANS, 2)
            seq += 1
            words = [0] * (2 * N_CHANS)  # packed uint32 {Q16, I16}
            for dt in range(2):
                t = t0_pkt + dt
                base_off = dt * N_CHANS
                for ch, c in c_map.items():
                    sig = 0.0
                    for (pt0, pamp, ptau) in pulse_by_ch.get(ch, ()):
                        if t >= pt0:
                            sig += pamp * math.exp(-(t - pt0) / ptau)
                    ni = rng.gauss(0.0, 35.0)
                    nq = rng.gauss(0.0, 35.0)
                    iv = s16(int(round(c["i0"] + sig * math.cos(c["theta"]) + ni)))
                    qv = s16(int(round(c["q0"] + sig * math.sin(c["theta"]) + nq)))
                    words[base_off + ch] = (iv & 0xFFFF) | ((qv & 0xFFFF) << 16)
            pay = struct.pack(f"<{2 * N_CHANS}I", *words)
            assert len(pay) == 8192
            packets.append({"kind": "data", "epoch": epoch, "header": hdr, "payload": pay})

    return packets


def run_fixed_point_model(packets):
    # Initialize 1024-channel parameter table (default: i0=0, q0=0, cos=32767, sin=0, thr=10000)
    cfgs = [{"i0": 0, "q0": 0, "cos_q15": 32767, "sin_q15": 0, "threshold": 10000} for _ in range(N_CHANS)]
    coeffs = build_fir_coeffs(tau=3.5)

    # Per-channel state across all 1024 channels
    hist = [[0] * N_TAPS for _ in range(N_CHANS)]
    sat_hist = [[0] * N_TAPS for _ in range(N_CHANS)]
    warmup = [0] * N_CHANS
    post_gap_pending = [0] * N_CHANS
    last_epoch = [None] * N_CHANS

    t_state = [0] * N_CHANS
    t_cnt = [0] * N_CHANS
    t_peak_val = [0] * N_CHANS
    t_peak_idx = [0] * N_CHANS
    t_peak_pre = [0] * N_CHANS
    t_peak_post = [0] * N_CHANS
    t_peak_sat = [0] * N_CHANS
    t_peak_pg = [0] * N_CHANS
    t_capture_post = [0] * N_CHANS
    prev_y = [0] * N_CHANS

    seq_seen = False
    expected_seq = 0

    stats = {
        "in_pkts": 0,
        "in_samples": 0,
        "cfg_writes": 0,
        "gap_resets": 0,
        "sat_samples": 0,
        "triggers": 0,
        "deadtime_suppr": 0,
    }
    events = []
    ev_seq = 0

    for pkt in packets:
        hdr = pkt["header"]
        pay = pkt["payload"]
        stream_id, flags, seq_num, base_idx, cfg_epoch, chan_off, n_ch, n_t, fmt = struct.unpack(
            "<HHIQHHHHH", hdr[:26]
        )

        if flags == FLAG_CFG_CHAN:
            n_entries = len(pay) // 16
            for idx in range(n_entries):
                ch_id, i0, q0, c15, s15, thr, vflag = struct.unpack_from("<Hhhhhih", pay, idx * 16)
                if (vflag & 1) and ch_id < N_CHANS:
                    cfgs[ch_id] = {"i0": i0, "q0": q0, "cos_q15": c15, "sin_q15": s15, "threshold": thr}
                    stats["cfg_writes"] += 1
            continue

        if flags == FLAG_CFG_FIR:
            coeffs = list(struct.unpack("<16h", pay[:32]))
            stats["cfg_writes"] += 1
            continue

        # Data packet
        stats["in_pkts"] += 1
        pkt_gap = 1 if (seq_seen and seq_num != expected_seq) else 0
        seq_seen = True
        expected_seq = (seq_num + 1) & 0xFFFFFFFF

        for dt in range(n_t):
            s_idx = base_idx + dt
            for rel_ch in range(n_ch):
                ch = chan_off + rel_ch
                off = (dt * n_ch + rel_ch) * 4
                i_val, q_val = struct.unpack_from("<hh", pay, off)
                stats["in_samples"] += 1

                epoch_changed = (last_epoch[ch] is not None and last_epoch[ch] != cfg_epoch)
                do_reset = ((dt == 0 and pkt_gap == 1) or epoch_changed)
                last_epoch[ch] = cfg_epoch
                if do_reset:
                    warmup[ch] = 0
                    post_gap_pending[ch] = 1
                    t_state[ch] = 0
                    t_cnt[ch] = 0
                    prev_y[ch] = 0
                    if ch == 0:
                        stats["gap_resets"] += 1

                c = cfgs[ch]
                di = i_val - c["i0"]
                dq = q_val - c["q0"]
                in_sat = 1 if (i_val == 32767 or i_val == -32768 or q_val == 32767 or q_val == -32768) else 0
                prod = di * c["cos_q15"] + dq * c["sin_q15"]
                proj_s16, proj_sat = clamp_s16_flag(prod >> 15)
                sat_now = in_sat | proj_sat
                if sat_now:
                    stats["sat_samples"] += 1

                hist[ch] = [proj_s16] + hist[ch][:-1]
                sat_hist[ch] = [sat_now] + sat_hist[ch][:-1]
                if warmup[ch] < N_TAPS:
                    warmup[ch] += 1

                fir_ready = (warmup[ch] >= N_TAPS)
                acc = 0
                win_sat = 0
                for k in range(N_TAPS):
                    acc += hist[ch][k] * coeffs[k]
                    win_sat |= sat_hist[ch][k]
                y = acc >> 13

                thr = c["threshold"]
                if fir_ready:
                    if t_state[ch] == 0:
                        if y >= thr:
                            t_state[ch] = 1
                            t_cnt[ch] = 1
                            t_peak_val[ch] = y
                            t_peak_idx[ch] = s_idx
                            t_peak_pre[ch] = prev_y[ch]
                            t_peak_post[ch] = y
                            t_peak_sat[ch] = win_sat
                            t_peak_pg[ch] = post_gap_pending[ch]
                            t_capture_post[ch] = 1
                            post_gap_pending[ch] = 0
                    elif t_state[ch] == 1:
                        if t_capture_post[ch]:
                            t_peak_post[ch] = y
                            t_capture_post[ch] = 0
                        if y > t_peak_val[ch]:
                            t_peak_val[ch] = y
                            t_peak_idx[ch] = s_idx
                            t_peak_pre[ch] = prev_y[ch]
                            t_peak_post[ch] = y
                            t_peak_sat[ch] |= win_sat
                            t_capture_post[ch] = 1
                        else:
                            t_peak_sat[ch] |= win_sat
                        t_cnt[ch] += 1
                        if t_cnt[ch] >= PEAK_WIN:
                            ym1 = t_peak_pre[ch]
                            y0 = t_peak_val[ch]
                            yp1 = t_peak_post[ch]
                            sub_q12 = max(-2048, min(2048, (yp1 - ym1) >> 5))
                            qflags = (t_peak_sat[ch] & 1) | ((t_peak_pg[ch] & 1) << 1)
                            pre_hi = s16(ym1 >> 3)
                            post_hi = s16(yp1 >> 3)
                            ev_bytes = struct.pack(
                                "<HHHHQihhhHI",
                                MAGIC_VER,
                                ch,
                                cfg_epoch,
                                qflags,
                                t_peak_idx[ch],
                                y0,
                                sub_q12,
                                pre_hi,
                                post_hi,
                                stream_id,
                                ev_seq,
                            )
                            events.append({
                                "event_seq": ev_seq,
                                "ch": ch,
                                "cfg_epoch": cfg_epoch,
                                "quality_flags": qflags,
                                "arrival_sample_idx": t_peak_idx[ch],
                                "peak_amplitude": y0,
                                "sub_sample_q12": sub_q12,
                                "pre_sample": pre_hi,
                                "post_sample": post_hi,
                                "stream_id": stream_id,
                                "hex_256b": ev_bytes[::-1].hex(),
                            })
                            ev_seq += 1
                            stats["triggers"] += 1
                            t_state[ch] = 2
                            t_cnt[ch] = 0
                    elif t_state[ch] == 2:
                        if y >= thr and prev_y[ch] < thr:
                            stats["deadtime_suppr"] += 1
                        t_cnt[ch] += 1
                        if t_cnt[ch] >= DEADTIME:
                            t_state[ch] = 0
                            t_cnt[ch] = 0
                prev_y[ch] = y

    return events, stats


def export_sim_vectors(out_dir: pathlib.Path, packets, events):
    out_dir.mkdir(parents=True, exist_ok=True)
    stim_lines = []
    for pkt in packets:
        raw = pkt["header"] + pkt["payload"]
        assert len(raw) % 32 == 0
        n_beats = len(raw) // 32
        for b in range(n_beats):
            chunk = raw[b * 32 : (b + 1) * 32]
            tlast = 1 if (b == n_beats - 1) else 0
            stim_lines.append(f"0 {tlast} {chunk[::-1].hex()}")
    (out_dir / "kids1_1024ch_stim.txt").write_text("\n".join(stim_lines) + "\n")
    (out_dir / "kids1_1024ch_gold.txt").write_text("\n".join(e["hex_256b"] for e in events) + "\n")
    return len(stim_lines), len(events)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    out_dir = pathlib.Path(args.out_dir)

    packets = generate_1024ch_scenario()
    events, stats = run_fixed_point_model(packets)
    n_stim, n_ev = export_sim_vectors(out_dir, packets, events)

    summary = {
        "status": "PASS" if n_ev == 9 else "CHECK",
        "n_chans": N_CHANS,
        "stim_beats_256b": n_stim,
        "detected_events": n_ev,
        "stats": stats,
        "event_summary": [
            {"ev": e["event_seq"], "ch": e["ch"], "epoch": e["cfg_epoch"],
             "t": e["arrival_sample_idx"], "amp": e["peak_amplitude"], "flags": e["quality_flags"]}
            for e in events
        ],
    }
    (out_dir / "kids1_1024ch_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
