#!/usr/bin/env python3
"""
Task 2 (Step 3) + Task 1: Same-Bitstream KU5P A/B Board Verification Planner & Runner
Compares vio_npu_en=0 (Pure FIR) vs vio_npu_en=1 (Hybrid FIR + L1 INT8 1D-CNN NPU)
with optional Triggered Ring Snapshot (vio_ring_snap_en=1, 0xAF30) on the same KU5P bitstream.

Features:
  1. Packs frozen QAT weights (npu_qat_weights.json) into a 60-beat (1,920 B) H2C 0xC010 frame
     and writes it to /dev/xdma0_h2c_0 for hot-update without recompiling the bitstream.
  2. Decodes interleaved 0xAF20 (32 B events with npu_class/npu_conf in [30:26]) and
     0xAF30 (triggered 352-448 us ring snapshots) from /dev/xdma0_c2h_0.
  3. Supports --dry-run (offline validation of packet encoding/decoding without touching board)
     and live A/B comparison mode (requires explicit --live flag and user authorization).
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import select
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

NPU_CLASS_NAMES = {0: "NOISE_OR_CM", 1: "SINGLE_PHONON", 2: "PILEUP_DUAL", 3: "EMI_GLITCH"}
REPO_ROOT = Path(__file__).resolve().parent.parent
C2H_SYNC_SRC = REPO_ROOT / "scripts" / "c2h_sync_dump.c"
C2H_SYNC_BIN = Path("/tmp/af_c2h_sync_dump")


def ensure_c2h_sync_dump_bin(src: Path = C2H_SYNC_SRC, dst: Path = C2H_SYNC_BIN) -> Path:
    """Auto-compile tracked CH4-safe synchronous C2H dumper by mtime into /tmp/."""
    if not src.exists():
        raise FileNotFoundError(f"Missing synchronous C2H dumper source: {src}")
    need_build = (not dst.exists()) or (src.stat().st_mtime > dst.stat().st_mtime)
    if need_build:
        tmp_dst = dst.with_suffix(".tmp")
        cmd = ["gcc", "-O2", "-Wall", "-Wextra", str(src), "-o", str(tmp_dst)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to compile {src}: {proc.stderr}")
        os.replace(tmp_dst, dst)
    return dst


def build_c010_h2c_frame(weights_json: Path, in_shift: int = 10) -> bytes:
    """Build 60-beat (1,920 B) 256-bit AXI-Stream H2C 0xC010 weight hot-update frame."""
    d = json.loads(weights_json.read_text())
    w_bytes = bytes.fromhex(d["packed_c010_hex"])
    assert len(w_bytes) == 1860, f"Unexpected weight size {len(w_bytes)}"

    hdr_int = (
        0xC010
        | (int(d["SHIFT1"]) << 16)
        | (int(d["SHIFT2"]) << 24)
        | (int(d["SHIFT3"]) << 32)
        | (int(d["SHIFT_AMP"]) << 40)
        | (int(d["CONF_SHIFT"]) << 48)
        | ((in_shift & 0x1F) << 56)
        | (1860 << 64)
    )
    hdr_bytes = hdr_int.to_bytes(32, "little")
    padded = w_bytes + b"\x00" * (59 * 32 - len(w_bytes))
    frame = hdr_bytes + padded
    assert len(frame) == 60 * 32 == 1920
    return frame


def decode_af20_event(beat: bytes) -> Dict[str, int]:
    """Decode 32-byte 0xAF20 event including Task 2 NPU fields in bits [30:26]."""
    assert len(beat) == 32
    magic, ev_class, flags_line, ch_id, burst_id = struct.unpack_from("<HBBHH", beat, 0)
    assert magic == 0xAF20
    trig_idx, peak_val, coinc_hits, dt_us, rise_us, width_us, raw_w_us = struct.unpack_from("<QiHHBBB", beat, 8)
    line_id = flags_line & 0x03
    npu_class = (flags_line >> 2) & 0x03
    npu_conf = (flags_line >> 4) & 0x07
    sat = (flags_line >> 7) & 0x01
    return {
        "ev_class": ev_class,
        "line_id": line_id,
        "npu_class": npu_class,
        "npu_class_name": NPU_CLASS_NAMES[npu_class],
        "npu_conf": npu_conf,
        "sat": sat,
        "ch_id": ch_id,
        "burst_id": burst_id,
        "trig_idx": trig_idx,
        "peak_val": peak_val,
        "coinc_hits": coinc_hits,
        "dt_us": dt_us,
        "rise_us": rise_us,
        "width_us": width_us,
        "raw_width_us": raw_w_us,
    }


def decode_c2h_stream(raw: bytes, keep_iq_limit: int = 0) -> Tuple[List[Dict[str, int]], List[Dict[str, object]]]:
    """Demux mixed 0xAF20 events and 0xAF30 triggered ring snapshots from C2H buffer."""
    events: List[Dict[str, int]] = []
    snaps: List[Dict[str, object]] = []
    off = 0
    n = len(raw)
    unknown = 0
    while off + 32 <= n:
        magic = struct.unpack_from("<H", raw, off)[0]
        if magic == 0xAF20:
            events.append(decode_af20_event(raw[off:off + 32]))
            off += 32
        elif magic == 0xAF30:
            _, ev_class, line_id, ch_id, n_samples = struct.unpack_from("<HBBHH", raw, off)
            start_idx, trig_idx, snap_seq, flags_bid = struct.unpack_from("<QQII", raw, off + 8)
            pay_bytes = n_samples * 8
            if off + 32 + pay_bytes > n:
                break
            rec: Dict[str, object] = {
                "ev_class": ev_class,
                "line_id": line_id & 0x03,
                "ch_id": ch_id,
                "n_samples": n_samples,
                "start_idx": start_idx,
                "trig_idx": trig_idx,
                "snap_seq": snap_seq,
                "merged": bool(flags_bid & 1),
                "trunc_flush": bool((flags_bid >> 1) & 1),
                "trunc_bp": bool((flags_bid >> 2) & 1),
                "burst_id": (flags_bid >> 16) & 0xFFFF,
                "payload_bytes": pay_bytes,
            }
            if keep_iq_limit > 0 and len(snaps) < keep_iq_limit and n_samples > 0:
                arr = np.frombuffer(raw, dtype="<i4", count=n_samples * 2, offset=off + 32).reshape((n_samples, 2))
                rec["i_raw"] = arr[:, 0].copy()
                rec["q_raw"] = arr[:, 1].copy()
            snaps.append(rec)
            off += 32 + pay_bytes
        else:
            unknown += 1
            off += 32
    return events, snaps


def _capture_c2h_loop(raw_chunks: List[bytes], stop_evt: threading.Event, err_list: List[str]) -> None:
    try:
        fd = os.open("/dev/xdma0_c2h_0", os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        err_list.append(f"open_c2h_failed:{exc}")
        return
    try:
        while True:
            r, _, _ = select.select([fd], [], [], 0.15)
            if not r:
                if stop_evt.is_set():
                    break
                continue
            try:
                data = os.read(fd, 65536)
            except (BlockingIOError, TimeoutError):
                if stop_evt.is_set():
                    break
                continue
            except OSError as exc:
                if exc.errno in (11, 110):  # EAGAIN / ETIMEDOUT
                    if stop_evt.is_set():
                        break
                    continue
                raise
            if data:
                raw_chunks.append(data)
            elif stop_evt.is_set():
                break
    except Exception as exc:  # noqa: BLE001
        err_list.append(f"c2h_read_err:{exc}")
    finally:
        os.close(fd)


def run_live_ab(args: argparse.Namespace) -> int:
    """Run live physical RF loopback A/B test on KU5P 0xAF000034 + T510 0xAF510030."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import phonon_2x128_live_verify as lv

    ku5p_build = Path(args.ku5p_build)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    hw_url = args.hw_url
    n_tones = args.tones_per_line
    pkt_chans = 16 if n_tones <= 16 else (64 if n_tones <= 64 else 128)
    lv._check_fault_lock()

    try:
        # 1. Load multi-tone RF combs into T510 DAC0/DAC1 BRAM & program DDC
        ks0, bins0, steps0 = lv._build_rf_tone_grid(n_tones, k_offset=0)
        ks1, bins1, steps1 = lv._build_rf_tone_grid(n_tones, k_offset=16)
        print(f"[LIVE_AB] Loading {n_tones} tones/line (pkt_chans={pkt_chans}) into T510 DAC0/DAC1...")
        lv._t510_write_dac_bram(hw_url, 0x80090000, lv._synth_rf_comb(ks0, seed=42), owner="ab_load_dac0")
        lv._t510_write_dac_bram(hw_url, 0x800A0000, lv._synth_rf_comb(ks1, seed=84), owner="ab_load_dac1")
        lv._t510_program_ddc_tones(hw_url, 0, bins0, steps0)
        lv._t510_program_ddc_tones(hw_url, 1, bins1, steps1)

        # 2. 0.25s unpulsed baseline calibration via KU5P raw_tee=1
        print("[LIVE_AB] Running 0.25s live RF baseline calibration...")
        rc, _, _ = lv.run_ku5p_vio(ku5p_build, "phonon_reset_raw_tee", hw_url)
        if rc != 0:
            raise RuntimeError("KU5P phonon_reset_raw_tee failed during calibration")
        cal_init_chans = [
            lv.ChannelConfig(ch_id=c, line_id=c // 128, i0=0, q0=0, cos_q15=32767, sin_q15=0, threshold=0x3FFF_FFFF)
            for c in range(256)
        ]
        cal_init_fir = lv.design_phonon_matched_fir(n_taps=16, tau_rise_us=float(args.rise_us), tau_decay_us=35.0)
        lv._send_xdma_packets(lv._build_ku5p_config_packets(cal_init_chans, cal_init_fir))
        time.sleep(0.05)

        cal_cap = lv.FastC2hCapture(active_tones=n_tones, cal_mode=True)
        cal_cap.start()
        time.sleep(0.05)
        cal_gain_word = (0 << 16) | (args.g_base & 0xFFFF)
        gain_word = ((args.pulse_amp & 0xFFFF) << 16) | (args.g_base & 0xFFFF)
        ctrl_rst_cal = lv._make_ctrl_word(pkt_chans, cfg_epoch=1, dac_play=True, dsp_rst=True, stream_en=False)
        ctrl_run_cal = lv._make_ctrl_word(pkt_chans, cfg_epoch=1, dac_play=True, dsp_rst=False, stream_en=True)
        ctrl_pause_cal = lv._make_ctrl_word(pkt_chans, cfg_epoch=1, dac_play=True, dsp_rst=False, stream_en=False)
        lv._t510_write_regs(hw_url, [
            (lv.T510_REG_PULSE_PERIOD, 0),
            (lv.T510_REG_PULSE_T0_L0, 1000),
            (lv.T510_REG_PULSE_T0_L1, 1000 + args.delay_l1_us),
            (lv.T510_REG_PULSE_GAIN, cal_gain_word),
            (lv.T510_REG_PULSE_CTRL, 0x00000001),
            (lv.T510_REG_CTRL, ctrl_rst_cal),
        ], owner="ab_cal_prep")
        lv._t510_write_regs(hw_url, [(lv.T510_REG_CTRL, ctrl_run_cal)], owner="ab_cal_start")
        time.sleep(0.25)
        cal_cap.stop(timeout=5.0)
        lv._t510_write_regs(hw_url, [(lv.T510_REG_CTRL, ctrl_pause_cal)], owner="ab_cal_pause")
        time.sleep(0.1)

        channels: List[Any] = []
        cal_summary: Dict[int, Dict[str, Any]] = {}
        dips: List[float] = []
        for line_id in (0, 1):
            for local_ch in range(pkt_chans):
                ch_id = line_id * 128 + local_ch
                n_cal = int(cal_cap.cal_len[ch_id])
                if local_ch < n_tones and n_cal >= 32:
                    arr_i = cal_cap.cal_i[ch_id, :n_cal].astype(np.float64)
                    arr_q = cal_cap.cal_q[ch_id, :n_cal].astype(np.float64)
                    i0 = int(round(float(np.mean(arr_i))))
                    q0 = int(round(float(np.mean(arr_q))))
                    mag = math.hypot(i0, q0)
                    sign = -1.0 if args.pulse_amp < 0 else 1.0
                    ux = sign * (i0 / max(mag, 1.0))
                    uy = sign * (q0 / max(mag, 1.0))
                    cos_q15 = max(-32767, min(32767, int(round(ux * 32767))))
                    sin_q15 = max(-32767, min(32767, int(round(uy * 32767))))
                    proj_noise = (arr_i - i0) * ux + (arr_q - q0) * uy
                    sigma = float(np.std(proj_noise))
                    expected_dip = mag * abs(args.pulse_amp) / max(args.g_base, 1)
                    dips.append(expected_dip)
                    if args.no_pulse:
                        thresh = int(max(sigma * args.threshold_sigma, 20.0))
                    else:
                        thresh = int(max(expected_dip * args.threshold_frac, sigma * args.threshold_sigma, 20.0))
                    cal_summary[ch_id] = {
                        "i0": i0, "q0": q0, "mag": round(mag, 1), "sigma": round(sigma, 1),
                        "expected_dip": round(expected_dip, 1), "threshold": thresh, "n_cal": n_cal,
                    }
                else:
                    i0, q0, cos_q15, sin_q15, thresh = 0, 0, 32767, 0, 0x70000000
                channels.append(lv.ChannelConfig(ch_id=ch_id, line_id=line_id, i0=i0, q0=q0, cos_q15=cos_q15, sin_q15=sin_q15, threshold=thresh))
        if len(cal_summary) < 2 * n_tones:
            raise RuntimeError(f"Calibration missing active channels: {len(cal_summary)}/{2*n_tones}")

        # Auto-select NPU in_shift so median expected dip maps near ~64 LSB (range [20, 127])
        med_dip = float(np.median(dips))
        auto_shift = max(0, min(15, int(round(math.log2(max(med_dip, 64.0) / 64.0)))))
        eff_in_shift = args.in_shift if args.in_shift >= 0 else auto_shift
        print(f"[LIVE_AB] Calibrated {len(cal_summary)} channels, median_dip={med_dip:.1f}, NPU in_shift={eff_in_shift} (auto={auto_shift})")

        fir_coeffs = lv.design_phonon_matched_fir(n_taps=16, tau_rise_us=float(args.rise_us), tau_decay_us=35.0)
        cfg_pkts = lv._build_ku5p_config_packets(
            channels, fir_coeffs, peak_win=16, deadtime=180, coinc_win_us=20,
            coinc_min_hits=min(3, 2 * n_tones), glitch_max_width_us=2,
        )
        c010_frame = build_c010_h2c_frame(args.weights, in_shift=eff_in_shift)

        sync_bin = ensure_c2h_sync_dump_bin()
        mode_results: Dict[str, Any] = {}
        all_modes = [
            ("mode_a_fir_ringsnap", "phonon_reset_ring_snap", "phonon_flush_ring_snap", False, 2),
            ("mode_b_npu_ringsnap", "phonon_reset_ring_snap_npu", "phonon_flush_ring_snap_npu", True, 3),
        ]
        if args.modes == "a":
            modes = [all_modes[0]]
        elif args.modes == "b":
            modes = [all_modes[1]]
        else:
            modes = all_modes

        for idx_m, (mname, reset_act, flush_act, use_npu, epoch) in enumerate(modes):
            is_last_mode = (idx_m == len(modes) - 1)
            print(f"\n[LIVE_AB] === Starting {mname} (duration={args.duration}s, npu={use_npu}, no_pulse={args.no_pulse}) ===")
            rc, _, _ = lv.run_ku5p_vio(ku5p_build, reset_act, hw_url)
            if rc != 0:
                raise RuntimeError(f"KU5P {reset_act} failed")
            lv._send_xdma_packets(cfg_pkts)
            if use_npu:
                with open("/dev/xdma0_h2c_0", "wb", buffering=0) as fh:
                    fh.write(c010_frame)
            time.sleep(0.1)
            _, _, vio_cfg = lv.run_ku5p_vio(ku5p_build, "read", hw_url)
            print(f"[{mname}] KU5P cfg ACK: ph_cfg={vio_cfg.get('ph_cfg')}, ph_bad={vio_cfg.get('ph_bad')}, ring_snap_en={vio_cfg.get('ring_snap_en')}, npu_en={vio_cfg.get('npu_en')}")

            raw_bin_path = out_dir / f"{mname}_c2h.bin"
            rx_errs: List[str] = []
            c2h_proc = subprocess.Popen([str(sync_bin), "/dev/xdma0_c2h_0", str(raw_bin_path)])
            time.sleep(0.08)

            guard = lv.GuardrailState()
            if args.no_pulse:
                pulse_ctrl = 0x00000001  # keep carrier gain=g_base, pulse_en=0 (pure noise exposure)
                eff_gain_word = cal_gain_word
                eff_period = 0
            else:
                pulse_ctrl = 0x1 | ((args.rise_us & 0xFF) << 8) | ((args.decay_shift & 0xF) << 16) | (1 << 20)
                eff_gain_word = gain_word
                eff_period = args.period_us
            ctrl_prep = lv._make_ctrl_word(pkt_chans, cfg_epoch=epoch, dac_play=True, dsp_rst=False, stream_en=False)
            ctrl_run = lv._make_ctrl_word(pkt_chans, cfg_epoch=epoch, dac_play=True, dsp_rst=False, stream_en=True)
            r_pre = lv._t510_write_regs(hw_url, [
                (lv.T510_REG_PULSE_PERIOD, eff_period),
                (lv.T510_REG_PULSE_T0_L0, 500),
                (lv.T510_REG_PULSE_T0_L1, 500 + args.delay_l1_us),
                (lv.T510_REG_PULSE_GAIN, eff_gain_word),
                (lv.T510_REG_PULSE_CTRL, pulse_ctrl),
                (lv.T510_REG_CTRL, ctrl_prep),
            ], owner=f"{mname}_prep")
            t0_tel = lv._t510_extract_telemetry(r_pre)
            r_start = lv._t510_write_regs(hw_url, [(lv.T510_REG_CTRL, ctrl_run)], owner=f"{mname}_start")
            t_start = time.monotonic()
            s_tel = lv._t510_extract_telemetry(r_start)
            guard.update(s_tel["pl_temp_c"], s_tel["pl_vccint_v"], s_tel["ps_temp_c"], t_start)

            while (time.monotonic() - t_start) < args.duration:
                rem = args.duration - (time.monotonic() - t_start)
                time.sleep(min(5.0, max(0.2, rem)))
                r_mid = lv._t510_read_all(hw_url, owner=f"{mname}_poll")
                mtel = lv._t510_extract_telemetry(r_mid)
                ok_g, abort_msg = guard.update(mtel["pl_temp_c"], mtel["pl_vccint_v"], mtel["ps_temp_c"], time.monotonic())
                if not ok_g:
                    raise RuntimeError(f"{mname} guardrail abort: {abort_msg}")

            # CRITICAL: Always pause stream_en=0 FIRST before clearing PULSE_CTRL=0 in SAFE_OFF,
            # so T510 does not emit an artificial RF stop-transient into KU5P.
            r_pause = lv._t510_write_regs(hw_url, [(lv.T510_REG_CTRL, ctrl_pause_cal)], owner=f"{mname}_pause")
            elapsed = time.monotonic() - t_start
            time.sleep(0.05)
            if is_last_mode:
                safe_ok, r_end = lv._t510_safe_off_verified(hw_url, owner=f"{mname}_stop")
            else:
                r_end = r_pause
                safe_ok = True
            time.sleep(0.15)
            lv.run_ku5p_vio(ku5p_build, flush_act, hw_url)
            time.sleep(0.25)
            rc_v, _, vio_end = lv.run_ku5p_vio(ku5p_build, "read", hw_url)
            vio_end = lv.decode_vio_mode_fields(vio_end, ring_snap_en=True, npu_en=use_npu)

            t_sig = time.monotonic()
            c2h_proc.terminate()
            try:
                c2h_rc = c2h_proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                rx_errs.append("c2h_sync_dump_sigterm_timeout")
                c2h_proc.kill()
                c2h_rc = c2h_proc.wait(timeout=2.0)
            c2h_stop_latency_s = round(time.monotonic() - t_sig, 4)
            if c2h_rc != 0:
                rx_errs.append(f"c2h_sync_dump_rc={c2h_rc}")

            raw_all = raw_bin_path.read_bytes() if raw_bin_path.exists() else b""
            c2h_mb_s = len(raw_all) / (1024.0 * 1024.0) / max(elapsed, 1e-3)
            events, snaps = decode_c2h_stream(raw_all, keep_iq_limit=64)

            ev_cls_hist = dict(collections.Counter(e["ev_class"] for e in events))
            npu_cls_hist = dict(collections.Counter(e["npu_class_name"] for e in events))
            npu_conf_hist = dict(collections.Counter(e["npu_conf"] for e in events))
            snap_nsamp_hist = dict(collections.Counter(s["n_samples"] for s in snaps))
            snap_full_ge_300 = sum(1 for s in snaps if int(s["n_samples"]) >= 300)
            snap_tail_lt_300 = sum(1 for s in snaps if int(s["n_samples"]) < 300)
            snap_trunc_flush = sum(1 for s in snaps if s["trunc_flush"])
            snap_trunc_bp = sum(1 for s in snaps if s["trunc_bp"])
            snap_merged = sum(1 for s in snaps if s["merged"])

            # Compute measured SNR on decoded 0xAF30 snapshot waveforms
            snap_snrs: List[float] = []
            for s in snaps:
                if "i_raw" in s:
                    iv = np.asarray(s["i_raw"], dtype=np.float64)
                    qv = np.asarray(s["q_raw"], dtype=np.float64)
                    if len(iv) >= 64:
                        di = iv - np.median(iv[:40])
                        dq = qv - np.median(qv[:40])
                        mag = np.hypot(di, dq)
                        sig_n = float(np.std(mag[:40]) + 1e-6)
                        snap_snrs.append(float(np.max(mag) / sig_n))

            end_tel = lv._t510_extract_telemetry(r_end)
            d_l0 = end_tel["l0_pkts"] - t0_tel["l0_pkts"]
            d_l1 = end_tel["l1_pkts"] - t0_tel["l1_pkts"]
            d_udp = end_tel["cmac_udp_pkts"] - t0_tel["cmac_udp_pkts"]

            (out_dir / f"{mname}_events.jsonl").write_text(
                "\n".join(json.dumps(e, sort_keys=True) for e in events) + ("\n" if events else ""),
                encoding="utf-8",
            )
            # Save sample 0xAF30 snapshots to npz
            iq_snaps = [s for s in snaps if "i_raw" in s]
            if iq_snaps:
                max_len = max(len(s["i_raw"]) for s in iq_snaps)
                i_mat = np.zeros((len(iq_snaps), max_len), dtype=np.int32)
                q_mat = np.zeros((len(iq_snaps), max_len), dtype=np.int32)
                for idx_s, s in enumerate(iq_snaps):
                    ln = len(s["i_raw"])
                    i_mat[idx_s, :ln] = s["i_raw"]
                    q_mat[idx_s, :ln] = s["q_raw"]
                np.savez_compressed(
                    out_dir / f"{mname}_af30_snaps.npz",
                    ch_id=np.array([s["ch_id"] for s in iq_snaps], dtype=np.int32),
                    n_samples=np.array([s["n_samples"] for s in iq_snaps], dtype=np.int32),
                    trig_idx=np.array([s["trig_idx"] for s in iq_snaps], dtype=np.uint64),
                    start_idx=np.array([s["start_idx"] for s in iq_snaps], dtype=np.uint64),
                    i_raw=i_mat,
                    q_raw=q_mat,
                )

            rec = {
                "elapsed_s": round(elapsed, 3),
                "c2h_total_bytes": len(raw_all),
                "c2h_bandwidth_mb_s": round(c2h_mb_s, 4),
                "c2h_stop_latency_s": c2h_stop_latency_s,
                "rx_errs": rx_errs,
                "af20_events": len(events),
                "af30_snaps": len(snaps),
                "af30_full_snaps_ge_300us": snap_full_ge_300,
                "af30_tail_trunc_snaps_lt_300us": snap_tail_lt_300,
                "af30_trunc_flush": snap_trunc_flush,
                "af30_nsamp_hist": snap_nsamp_hist,
                "af30_merged": snap_merged,
                "af30_trunc_bp": snap_trunc_bp,
                "af30_waveform_snr_median": round(float(np.median(snap_snrs)), 2) if snap_snrs else None,
                "ev_class_hist": ev_cls_hist,
                "npu_class_hist": npu_cls_hist,
                "npu_conf_hist": npu_conf_hist,
                "t510_d_l0": d_l0,
                "t510_d_l1": d_l1,
                "t510_d_udp": d_udp,
                "t510_r3_drops": end_tel["r3_drops"],
                "max_pl_temp_c": round(guard.max_pl_temp_c, 2),
                "min_pl_vccint_v": round(guard.min_pl_vccint_v, 4),
                "ring_snap_en": vio_end.get("ring_snap_en"),
                "npu_en": vio_end.get("npu_en"),
                "ph_snaps_emitted": vio_end.get("ph_snaps_emitted"),
                "npu_inferences": vio_end.get("npu_inferences"),
                "raw_tee_drops": vio_end.get("raw_tee_drops"),
                "epoch_sw": vio_end.get("epoch_sw"),
                "ku5p_vio_end": vio_end,
                "safe_ok": safe_ok and (rc_v == 0),
            }
            mode_results[mname] = rec
            print(
                f"[{mname}] DONE: c2h={len(raw_all)} B ({c2h_mb_s:.3f} MB/s, stop={c2h_stop_latency_s:.3f}s), "
                f"af20={len(events)} (hw ph_trig={vio_end.get('ph_trig')}, npu_inf={vio_end.get('npu_inferences')}), "
                f"af30={len(snaps)} (full>=300us={snap_full_ge_300}, tail<300us={snap_tail_lt_300}, hw snaps={vio_end.get('ph_snaps_emitted')}), "
                f"ph_drop={vio_end.get('ph_drop')}, raw_tee_drops={vio_end.get('raw_tee_drops')}"
            )
            print(f"[{mname}] npu_class_hist={npu_cls_hist}, npu_conf_hist={npu_conf_hist}, af30_snr_med={rec['af30_waveform_snr_median']}")

        summary = {
            "ku5p_build": str(ku5p_build),
            "weights": str(args.weights),
            "in_shift": eff_in_shift,
            "tones_per_line": n_tones,
            "pkt_chans": pkt_chans,
            "duration_s": args.duration,
            "calibration": cal_summary,
            "results": mode_results,
        }
        (out_dir / "summary_ab.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"\n[LIVE_AB] Saved full report to {out_dir / 'summary_ab.json'}")
        return 0
    finally:
        ok_f, r_f = lv._t510_safe_off_verified(hw_url, owner="ab_finally_safe_off")
        ftel = lv._t510_extract_telemetry(r_f)
        print(f"[FINALLY SAFE_OFF] ok={ok_f} ctrl={ftel['ctrl']} pctrl={ftel['pulse_ctrl']} pl_temp_c={ftel['pl_temp_c']} pl_vccint_v={ftel['pl_vccint_v']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="KU5P Phonon A/B Test (vio_npu_en=0 vs 1 + 0xAF30 Ring Snap)")
    ap.add_argument(
        "--weights",
        type=Path,
        default=Path("/home/dingjl/apertureforge/build/gem-phonon-npu-qat-20261220-01/npu_qat_weights.json"),
    )
    ap.add_argument("--in-shift", type=int, default=-1, help="Right shift from L0 int32 proj/rad to NPU int8 (-1 = auto)")
    ap.add_argument("--dry-run", action="store_true", help="Validate 0xC010 frame & 0xAF20/0xAF30 decoders offline")
    ap.add_argument("--live", action="store_true", help="Push 0xC010 weights to /dev/xdma0_h2c_0 (requires board auth)")
    ap.add_argument("--live-ab", action="store_true", help="Run full live RF loopback A/B test (Task 1 + Task 2)")
    ap.add_argument("--hw-url", default="tcp:127.0.0.1:3146")
    ap.add_argument("--ku5p-build", default="/home/dingjl/apertureforge/build/cx-ku5p-phonon-20261220-05")
    ap.add_argument("--out-dir", default="/home/dingjl/apertureforge/build/gem-phonon-34-board-20261220-01")
    ap.add_argument("--tones-per-line", type=int, default=4)
    ap.add_argument("--duration", type=float, default=10.0)
    ap.add_argument("--period-us", type=int, default=100000)
    ap.add_argument("--rise-us", type=int, default=2)
    ap.add_argument("--decay-shift", type=int, default=5)
    ap.add_argument("--delay-l1-us", type=int, default=5)
    ap.add_argument("--g-base", type=int, default=24000)
    ap.add_argument("--pulse-amp", type=int, default=-12000)
    ap.add_argument("--no-pulse", action="store_true", help="Pure unpulsed RF carrier noise exposure (FAR test)")
    ap.add_argument("--threshold-frac", type=float, default=0.35, help="FIR threshold fraction of expected dip")
    ap.add_argument("--threshold-sigma", type=float, default=10.0, help="FIR threshold minimum in noise sigma")
    ap.add_argument("--modes", choices=["both", "a", "b"], default="both")
    args = ap.parse_args()

    if args.live_ab:
        raise SystemExit(run_live_ab(args))

    shift_val = 6 if args.in_shift < 0 else args.in_shift
    frame = build_c010_h2c_frame(args.weights, in_shift=shift_val)
    print(f"[INFO] Built 0xC010 H2C weight frame: {len(frame)} bytes (60 beats), in_shift={shift_val}")

    if args.dry_run or not args.live:
        # Self-test 0xAF20 NPU field decoding + 0xAF30 snapshot decoding
        flags_line = (0 << 7) | (6 << 4) | (2 << 2) | 1  # sat=0, conf=6, cls=2(PILEUP), line=1
        ev_beat = struct.pack("<HBBHHQiHHBBB", 0xAF20, 2, flags_line, 131, 7, 1000, 50000, 4, 3, 5, 22, 12) + b"\x00" * 5
        snap_hdr = struct.pack("<HBBHHQQII", 0xAF30, 2, 1, 131, 352, 936, 1000, 1, (7 << 16) | 1)
        evs, snps = decode_c2h_stream(ev_beat + snap_hdr + b"\x00" * (352 * 8))
        assert len(evs) == 1 and evs[0]["npu_class"] == 2 and evs[0]["npu_conf"] == 6
        assert len(snps) == 1 and snps[0]["n_samples"] == 352 and snps[0]["merged"] is True
        print("[PASS] Dry-run verified 0xC010 frame builder + 0xAF20 NPU decoder + 0xAF30 ring-snap decoder.")
        print("[INFO] Board A/B procedure (once 0xAF000034 bitstream is built & flashed with user approval):")
        print("  Run A (FIR only):     vio_cmd[29]=0, vio_cmd[28]=1 (ring_snap ON, <5 MB/s)")
        print("  Load weights:         python3 scripts/run_phonon_npu_ab_test.py --live --in-shift 6")
        print("  Run B (FIR + NPU L1): vio_cmd[29]=1, vio_cmd[28]=1 (same T510 RF stimulus, compare npu_class/conf)")
        return

    h2c = Path("/dev/xdma0_h2c_0")
    if not h2c.exists():
        print(f"[ERROR] {h2c} not found", file=sys.stderr)
        sys.exit(1)
    with open(h2c, "wb", buffering=0) as f:
        n_w = f.write(frame)
    print(f"[PASS] Wrote {n_w} bytes of 0xC010 NPU weights to {h2c}")


if __name__ == "__main__":
    main()
