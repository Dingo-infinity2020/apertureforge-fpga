#!/usr/bin/env python3
"""
End-to-end 256-bit AXI-Stream XSim verification for af_phonon_stream_top.
Tests:
  1) Online UDP control frames: 0xC002 (16-tap FIR), 0xC003 (trigger/coinc params), 0xC001 (256-ch cal)
  2) Counterexample: legacy Stage-A packet (flags=0x0003) safely rejected & counted in cnt_bad_pkts
  3) Interleaved 2-line FAST_IQ int32 packets (flags=0x0004, 128 ch/line = 256 ch @ 1.000 MS/s)
  4) 100% bit-exact match of all 0xAF20 classified hardware events against phonon_1msps_model.py
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from phonon_1msps_model import (  # noqa: E402
    CLASS_NAMES,
    ChannelConfig,
    InjectedPulse,
    Ku5pPhononPipelineModel,
    design_phonon_matched_fir,
    generate_iq_stream,
)
from run_phonon_xsim import decode_hw_event  # noqa: E402

VIVADO_BIN = Path("/opt/amd/vivado-2025.1/2025.1/Vivado/bin")
OUT_DIR = Path(
    os.environ.get(
        "AF_PHONON_STREAM_SIM_DIR",
        "/home/dingjl/apertureforge/build/sim-phonon-stream-top-20261218-01",
    )
)


def _u(val: int, bits: int) -> int:
    return val & ((1 << bits) - 1)


def make_hdr_beat(
    flags: int,
    stream_id: int = 0,
    cfg_epoch: int = 1,
    seq_num: int = 0,
    base_idx: int = 0,
    chan_offset: int = 0,
    n_chans: int = 0,
    n_tsteps: int = 0,
    sample_fmt: int = 2,
    rf_ch_id: int = 0,
    pps_sec: int = 0,
) -> int:
    return (
        _u(stream_id, 16)
        | (_u(flags, 16) << 16)
        | (_u(seq_num, 32) << 32)
        | (_u(base_idx, 64) << 64)
        | (_u(cfg_epoch, 16) << 128)
        | (_u(chan_offset, 16) << 144)
        | (_u(n_chans, 16) << 160)
        | (_u(n_tsteps, 16) << 176)
        | (_u(sample_fmt, 16) << 192)
        | (_u(rf_ch_id, 16) << 208)
        | (_u(pps_sec, 32) << 224)
    )


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    n_per_line = 128
    n_samples = 1000
    tsteps_per_pkt = 4  # 4 us per packet (interleave line 0 & line 1 every 4 us -> well inside 20 us coinc win)

    channels: List[ChannelConfig] = []
    idx = 0
    for line_id in (0, 1):
        for _ in range(n_per_line):
            ang = (idx * 23.0) * math.pi / 180.0
            channels.append(
                ChannelConfig(
                    ch_id=idx,
                    line_id=line_id,
                    i0=100000 - idx * 1200,
                    q0=-80000 + idx * 900,
                    cos_q15=int(round(math.cos(ang) * 32767)),
                    sin_q15=int(round(math.sin(ang) * 32767)),
                    threshold=25000,
                )
            )
            idx += 1

    fir_coeffs = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=35.0)
    pulses = [
        InjectedPulse(kind="single", t0_us=100, channels=[2], amp=80000.0, tau_rise_us=2.0, tau_decay_us=40.0),
        InjectedPulse(
            kind="phonon_burst",
            t0_us=350,
            channels=[1, 3, 5, 129, 132],
            amp=95000.0,
            tau_rise_us=2.5,
            tau_decay_us=45.0,
            prop_delay_us=[0, 2, 5, 9, 12],
        ),
        InjectedPulse(kind="glitch", t0_us=680, channels=[134], amp=450000.0),
        InjectedPulse(
            kind="phonon_burst",
            t0_us=820,
            channels=[0, 4, 63, 127, 128, 159, 192, 255],
            amp=105000.0,
            tau_rise_us=1.8,
            tau_decay_us=35.0,
            prop_delay_us=[0, 2, 4, 6, 8, 10, 12, 15],
        ),
    ]

    iq = generate_iq_stream(n_samples=n_samples, channels=channels, pulses=pulses, noise_sigma=800.0, seed=42)
    model = Ku5pPhononPipelineModel(
        channels=channels,
        fir_coeffs=fir_coeffs,
        fir_shift=14,
        peak_win=16,
        deadtime=80,
        coinc_win_us=20,
        coinc_min_hits=3,
        glitch_max_width_us=2,
    )
    ref_events = model.run_all(iq)

    beats: List[Tuple[int, int]] = []

    # 1. Control Frame 0xC002: 16-tap FIR coefficients
    beats.append((make_hdr_beat(flags=0xC002), 0))
    fir_word = 0
    for k, c in enumerate(fir_coeffs):
        fir_word |= _u(c, 16) << (k * 16)
    beats.append((fir_word, 1))

    # 2. Control Frame 0xC003: trigger & coincidence params
    beats.append((make_hdr_beat(flags=0xC003), 0))
    coinc_word = (
        _u(16, 8)         # peak_win
        | (_u(80, 8) << 8)  # deadtime
        | (_u(20, 16) << 16) # coinc_win_us
        | (_u(3, 8) << 32)  # coinc_min_hits
        | (_u(2, 8) << 40)  # glitch_max_raw_width
    )
    beats.append((coinc_word, 1))

    # 3. Control Frame 0xC001: 256 per-channel int32 calibration beats
    beats.append((make_hdr_beat(flags=0xC001), 0))
    for i, c in enumerate(channels):
        w = (
            _u(c.ch_id, 16)
            | (_u(c.cos_q15, 16) << 16)
            | (_u(c.sin_q15, 16) << 32)
            | (_u(c.i0, 32) << 64)
            | (_u(c.q0, 32) << 96)
            | (_u(c.threshold, 32) << 128)
        )
        beats.append((w, 1 if i == len(channels) - 1 else 0))

    # 4. Counterexample: Legacy Stage-A packet (flags=0x0003) -> must be dropped & counted
    beats.append((make_hdr_beat(flags=0x0003, n_chans=1000, n_tsteps=1), 0))
    beats.append((0xDEADBEEF, 1))

    # 5. Interleaved 2-line FAST_IQ int32 packets (flags=0x0004, per-line seq_num per ICD v1.2)
    seq_by_line = [0, 0]
    for t_base in range(0, n_samples, tsteps_per_pkt):
        for line_id in (0, 1):
            ch_off = line_id * n_per_line
            beats.append(
                (
                    make_hdr_beat(
                        flags=0x0004,
                        stream_id=line_id,
                        cfg_epoch=1,
                        seq_num=seq_by_line[line_id],
                        base_idx=t_base,
                        chan_offset=ch_off,
                        n_chans=n_per_line,
                        n_tsteps=tsteps_per_pkt,
                    ),
                    0,
                )
            )
            seq_by_line[line_id] += 1
            # Flatten time-major payload: t_base..t_base+tsteps-1, ch_off..ch_off+n_per_line-1
            flat_iq = []
            for dt in range(tsteps_per_pkt):
                sidx = t_base + dt
                for ch_id in range(ch_off, ch_off + n_per_line):
                    flat_iq.append(iq[ch_id][sidx])
            assert len(flat_iq) % 4 == 0
            n_pay_beats = len(flat_iq) // 4
            for b in range(n_pay_beats):
                w = 0
                for s in range(4):
                    ii, qq = flat_iq[b * 4 + s]
                    w |= _u(ii, 32) << (s * 64)
                    w |= _u(qq, 32) << (s * 64 + 32)
                beats.append((w, 1 if b == n_pay_beats - 1 else 0))

    with (OUT_DIR / "axis_beats.hex").open("w", encoding="utf-8") as f:
        for w, last in beats:
            f.write(f"{w:064x} {last}\n")

    rtl_files = [
        str(REPO_ROOT / "rtl/af_phonon_proj_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_fir_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_trig_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_coinc.sv"),
        str(REPO_ROOT / "rtl/af_phonon_core.sv"),
        str(REPO_ROOT / "rtl/af_phonon_unpack_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_stream_top.sv"),
        str(REPO_ROOT / "sim/tb_af_phonon_stream_top.sv"),
    ]
    subprocess.run([str(VIVADO_BIN / "xvlog"), "--sv", *rtl_files], cwd=OUT_DIR, check=True)
    subprocess.run(
        [str(VIVADO_BIN / "xelab"), "-debug", "typical", "tb_af_phonon_stream_top", "-s", "sim_stream"],
        cwd=OUT_DIR,
        check=True,
    )
    sim_proc = subprocess.run(
        [str(VIVADO_BIN / "xsim"), "sim_stream", "-runall"],
        cwd=OUT_DIR,
        check=True,
        capture_output=True,
        text=True,
    )
    print(sim_proc.stdout.strip())

    # Verify telemetry summary
    m = re.search(
        r"STREAM_TB_SUMMARY pkts=(\d+) samples=(\d+) cfg=(\d+) bad=(\d+) trig=(\d+) "
        r"single=(\d+) burst=(\d+) glitch=(\d+) bursts=(\d+) dropped=(\d+) rx_ev=(\d+)",
        sim_proc.stdout,
    )
    assert m, f"Missing STREAM_TB_SUMMARY in output:\n{sim_proc.stdout}"
    pkts, samples, cfg_w, bad_p, trig, single, burst, glitch, bursts, dropped, rx_ev = [
        int(m.group(i)) for i in range(1, 12)
    ]
    assert pkts == (n_samples // tsteps_per_pkt) * 2, f"pkts mismatch: {pkts}"
    assert samples == n_samples * 256, f"samples mismatch: {samples}"
    assert cfg_w == 256 + 2, f"cfg_writes mismatch: {cfg_w}"
    assert bad_p == 1, f"expected 1 bad legacy packet rejected, got {bad_p}"
    assert dropped == 0, f"unexpected dropped={dropped}"

    hw_lines = [ln.strip() for ln in (OUT_DIR / "hw_events.hex").read_text(encoding="utf-8").splitlines() if ln.strip()]
    hw_events = [decode_hw_event(ln) for ln in hw_lines]
    assert len(hw_events) == len(ref_events) == rx_ev, f"count mismatch hw={len(hw_events)} ref={len(ref_events)}"

    hw_sorted = sorted(hw_events, key=lambda e: (e["trig_idx"], e["ch_id"]))
    ref_sorted = sorted(ref_events, key=lambda e: (e.trig_idx, e.ch_id))
    for idx_e, (hw, ref) in enumerate(zip(hw_sorted, ref_sorted)):
        assert hw["magic"] == 0xAF20
        for field_name in (
            "ev_class",
            "ch_id",
            "line_id",
            "trig_idx",
            "peak_idx",
            "peak_val",
            "rise_us",
            "width_us",
            "raw_width_us",
            "burst_id",
            "coinc_hits",
            "dt_from_first_us",
            "saturated",
        ):
            assert hw[field_name] == getattr(ref, field_name), (
                f"ev[{idx_e}] {field_name}: hw={hw[field_name]} != ref={getattr(ref, field_name)}"
            )
    print(
        f"\nSTREAM TOP XSIM BIT-EXACT PASS: {pkts} FAST_IQ pkts ({samples} samples, {cfg_w} cfg writes, "
        f"{bad_p} legacy pkt rejected), {len(hw_events)}/{len(ref_events)} events matched 100%!"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
