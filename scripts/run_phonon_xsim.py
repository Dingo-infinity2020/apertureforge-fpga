#!/usr/bin/env python3
"""
Bit-exact XSim co-simulation runner for KU5P af_phonon_core (2 lines x 16 ch @ 1.000 MS/s).
Generates stimulus with scripts/phonon_1msps_model.py, runs Vivado 2025.1 XSim,
decodes 256-bit 0xAF20 hardware event packets, and checks 100% bit-exact agreement.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from phonon_1msps_model import (  # noqa: E402
    CLASS_NAMES,
    ChannelConfig,
    ClassifiedEvent,
    InjectedPulse,
    Ku5pPhononPipelineModel,
    design_phonon_matched_fir,
    generate_iq_stream,
)

VIVADO_BIN = Path("/opt/amd/vivado-2025.1/2025.1/Vivado/bin")
OUT_DIR = Path(os.environ.get("AF_PHONON_SIM_DIR", "/home/dingjl/apertureforge/build/sim-phonon-core-20261218-01"))


def decode_hw_event(hex_str: str) -> Dict[str, int]:
    val = int(hex_str.strip(), 16)
    magic = val & 0xFFFF
    ev_class = (val >> 16) & 0xFF
    flags_line = (val >> 24) & 0xFF
    line_id = flags_line & 0x3
    sat = (flags_line >> 7) & 0x1
    ch_id = (val >> 32) & 0xFFFF
    burst_id = (val >> 48) & 0xFFFF
    trig_idx = (val >> 64) & 0xFFFFFFFFFFFFFFFF
    peak_val_u = (val >> 128) & 0xFFFFFFFF
    peak_val = peak_val_u - 0x100000000 if (peak_val_u & 0x80000000) else peak_val_u
    coinc_hits = (val >> 160) & 0xFFFF
    dt_from_first_us = (val >> 176) & 0xFFFF
    rise_us = (val >> 192) & 0xFF
    width_us = (val >> 200) & 0xFF
    raw_width_us = (val >> 208) & 0xFF
    peak_idx_lo = (val >> 216) & ((1 << 40) - 1)
    return {
        "magic": magic,
        "ev_class": ev_class,
        "line_id": line_id,
        "saturated": bool(sat),
        "ch_id": ch_id,
        "burst_id": burst_id,
        "trig_idx": trig_idx,
        "peak_val": peak_val,
        "coinc_hits": coinc_hits,
        "dt_from_first_us": dt_from_first_us,
        "rise_us": rise_us,
        "width_us": width_us,
        "raw_width_us": raw_width_us,
        "peak_idx": peak_idx_lo,
    }


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Bit-exact XSim co-sim for af_phonon_core")
    ap.add_argument("--n-per-line", type=int, default=8, help="Active resonators per readout line (8..128)")
    ap.add_argument("--n-samples", type=int, default=1000, help="Samples per channel (1 us each @ 1 MS/s)")
    args = ap.parse_args()
    n_per_line = args.n_per_line
    n_samples = args.n_samples
    OUT_DIR.mkdir(parents=True, exist_ok=True)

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
    l1_off = n_per_line
    pulses = [
        # 1) Isolated single-pixel event on line 0 ch 2 at t=100 us
        InjectedPulse(kind="single", t0_us=100, channels=[2], amp=80000.0, tau_rise_us=2.0, tau_decay_us=40.0),
        # 2) Cross-line 5-pixel stress phonon burst at t=350 us with ballistic delays 0..12 us
        InjectedPulse(
            kind="phonon_burst",
            t0_us=350,
            channels=[1, 3, 5, l1_off + 1, l1_off + 4],
            amp=95000.0,
            tau_rise_us=2.5,
            tau_decay_us=45.0,
            prop_delay_us=[0, 2, 5, 9, 12],
        ),
        # 3) Fast 1-us electrical glitch on line 1 at t=680 us
        InjectedPulse(kind="glitch", t0_us=680, channels=[l1_off + 6], amp=450000.0),
        # 4) Second cross-line stress phonon burst at t=820 us (larger cluster when n_per_line=128)
        InjectedPulse(
            kind="phonon_burst",
            t0_us=820,
            channels=(
                [0, 4, l1_off + 0, l1_off + 7]
                if n_per_line < 64
                else [0, 4, 63, 127, l1_off + 0, l1_off + 31, l1_off + 64, l1_off + 127]
            ),
            amp=105000.0,
            tau_rise_us=1.8,
            tau_decay_us=35.0,
            prop_delay_us=(
                [0, 3, 7, 14]
                if n_per_line < 64
                else [0, 2, 4, 6, 8, 10, 12, 15]
            ),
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
        glitch_max_raw_width=2,
    ) if False else Ku5pPhononPipelineModel(
        channels=channels,
        fir_coeffs=fir_coeffs,
        fir_shift=14,
        peak_win=16,
        deadtime=80,
        coinc_win_us=20,
        coinc_min_hits=3,
        glitch_max_width_us=2,
    )
    ref_events: List[ClassifiedEvent] = model.run_all(iq)

    # Write simulation inputs
    (OUT_DIR / "fir_coeffs.txt").write_text("\n".join(str(c) for c in fir_coeffs) + "\n", encoding="utf-8")
    cfg_lines = [f"{c.ch_id} {c.i0} {c.q0} {c.cos_q15} {c.sin_q15} {c.threshold}" for c in channels]
    (OUT_DIR / "chan_cfg.txt").write_text("\n".join(cfg_lines) + "\n", encoding="utf-8")

    # Time-major TDM stream: for each sample_idx 0..999, emit ch 0..15
    stim_lines: List[str] = []
    for sidx in range(n_samples):
        for c in channels:
            ii, qq = iq[c.ch_id][sidx]
            stim_lines.append(f"{sidx} {c.ch_id} {c.line_id} {ii} {qq}")
    (OUT_DIR / "stimulus.txt").write_text("\n".join(stim_lines) + "\n", encoding="utf-8")

    # Compile & run XSim
    rtl_files = [
        str(REPO_ROOT / "rtl/af_phonon_proj_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_fir_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_trig_i32.sv"),
        str(REPO_ROOT / "rtl/af_phonon_coinc.sv"),
        str(REPO_ROOT / "rtl/af_phonon_core.sv"),
        str(REPO_ROOT / "sim/tb_af_phonon_core.sv"),
    ]
    subprocess.run([str(VIVADO_BIN / "xvlog"), "--sv", *rtl_files], cwd=OUT_DIR, check=True)
    subprocess.run(
        [str(VIVADO_BIN / "xelab"), "-debug", "typical", "tb_af_phonon_core", "-s", "sim_phonon"],
        cwd=OUT_DIR,
        check=True,
    )
    sim_proc = subprocess.run(
        [str(VIVADO_BIN / "xsim"), "sim_phonon", "-runall"],
        cwd=OUT_DIR,
        check=True,
        capture_output=True,
        text=True,
    )
    print(sim_proc.stdout.strip())

    # Decode hardware events & compare bit-exact against Python golden model
    hw_lines = [ln.strip() for ln in (OUT_DIR / "hw_events.hex").read_text(encoding="utf-8").splitlines() if ln.strip()]
    hw_events = [decode_hw_event(ln) for ln in hw_lines]

    assert len(hw_events) == len(ref_events), f"Event count mismatch: hw={len(hw_events)} vs ref={len(ref_events)}"

    # Sort both by (trig_idx, ch_id) for deterministic 1-to-1 comparison
    hw_sorted = sorted(hw_events, key=lambda e: (e["trig_idx"], e["ch_id"]))
    ref_sorted = sorted(ref_events, key=lambda e: (e.trig_idx, e.ch_id))

    for idx_e, (hw, ref) in enumerate(zip(hw_sorted, ref_sorted)):
        assert hw["magic"] == 0xAF20, f"ev[{idx_e}] bad magic: {hex(hw['magic'])}"
        checks = {
            "ev_class": (hw["ev_class"], ref.ev_class),
            "ch_id": (hw["ch_id"], ref.ch_id),
            "line_id": (hw["line_id"], ref.line_id),
            "trig_idx": (hw["trig_idx"], ref.trig_idx),
            "peak_idx": (hw["peak_idx"], ref.peak_idx),
            "peak_val": (hw["peak_val"], ref.peak_val),
            "rise_us": (hw["rise_us"], ref.rise_us),
            "width_us": (hw["width_us"], ref.width_us),
            "raw_width_us": (hw["raw_width_us"], ref.raw_width_us),
            "burst_id": (hw["burst_id"], ref.burst_id),
            "coinc_hits": (hw["coinc_hits"], ref.coinc_hits),
            "dt_from_first_us": (hw["dt_from_first_us"], ref.dt_from_first_us),
            "saturated": (hw["saturated"], ref.saturated),
        }
        mismatches = {k: v for k, v in checks.items() if v[0] != v[1]}
        assert not mismatches, f"ev[{idx_e}] bit-exact mismatch: {mismatches}\n  hw={hw}\n  ref={ref}"
        print(
            f"  [MATCH {idx_e:02d}] class={CLASS_NAMES[hw['ev_class']]:12s} "
            f"line={hw['line_id']} ch={hw['ch_id']:2d} trig={hw['trig_idx']:4d}us "
            f"peak={hw['peak_val']:6d} rise={hw['rise_us']:2d}us w={hw['width_us']:2d}us "
            f"raw_w={hw['raw_width_us']:2d}us burst={hw['burst_id']} hits={hw['coinc_hits']} dt={hw['dt_from_first_us']:2d}us"
        )

    m = re.search(r"dropped=(\d+)", sim_proc.stdout)
    assert m and int(m.group(1)) == 0, f"Unexpected dropped events in TB_SUMMARY: {sim_proc.stdout}"
    print(f"\nXSIM BIT-EXACT PASS: {len(hw_events)}/{len(ref_events)} events matched 100% (0 dropped, 0 mismatches)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
