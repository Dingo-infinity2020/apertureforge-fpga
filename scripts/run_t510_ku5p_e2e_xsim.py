#!/usr/bin/env python3
"""
End-to-End T510 + KU5P XSim Co-Simulation Verifier (Phase 1c):
  T510 t510_phonon_2line_top (2 lines x 128 resonators @ 1.000 MS/s, 384 MHz RF -> 250 MHz TX)
    ---> 256-bit ICD v1.2 FAST_IQ AXI-Stream --->
  KU5P af_phonon_stream_top (256-ch int32 proj + 16-tap FIR + trig + coincidence -> 0xAF20 events)

Verifies:
  1) Exact fixed-point golden model of T510 NCO mixer + 32-tap 490 kHz anti-aliasing FIR
  2) Zero drops, zero bad packets, zero saturation across 2 x 128 = 256 resonators @ 1.000 MS/s
  3) 100% bit-exact match of all 0xAF20 classified hardware events (single-pixel pulse,
     cross-line ballistic athermal phonon burst spanning Line 0 & Line 1, and 1-us electrical glitch)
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
    CLASS_FAST_GLITCH,
    CLASS_NAMES,
    CLASS_PHONON_BURST,
    CLASS_SINGLE_EVENT,
    ChannelConfig,
    Ku5pPhononPipelineModel,
    design_phonon_matched_fir,
)
from run_phonon_stream_xsim import make_hdr_beat  # noqa: E402
from run_phonon_xsim import decode_hw_event  # noqa: E402

VIVADO_BIN = Path("/opt/amd/vivado-2025.1/2025.1/Vivado/bin")
OUT_DIR = Path(
    os.environ.get(
        "AF_T510_KU5P_E2E_SIM_DIR",
        "/home/dingjl/apertureforge/build/sim-t510-ku5p-e2e-20261218-01",
    )
)


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if (v & 0x8000) else v


def _s18(v: int) -> int:
    return max(-131072, min(131071, int(v)))


def _round_sat_s32(acc: int, shift: int = 12) -> int:
    if shift > 0:
        bias = (1 << (shift - 1)) - 1 if acc < 0 else (1 << (shift - 1))
        shifted = (acc + bias) >> shift
    else:
        shifted = acc
    return max(-2147483648, min(2147483647, shifted))


def load_rom_files() -> Tuple[List[Tuple[int, int]], List[int]]:
    nco_lut: List[Tuple[int, int]] = []
    for line in (REPO_ROOT / "rtl/r3_rom/nco_lut1024.mem").read_text().splitlines():
        s = line.strip()
        if not s:
            continue
        w = int(s, 16)
        cos_v = _s16(w & 0xFFFF)
        sin_v = _s16((w >> 16) & 0xFFFF)
        nco_lut.append((cos_v, sin_v))
    fir_coeffs: List[int] = []
    for line in (REPO_ROOT / "rtl/r3_rom/ddc_fast32_490khz.mem").read_text().splitlines():
        s = line.strip()
        if not s:
            continue
        fir_coeffs.append(_s16(int(s, 16)))
    assert len(nco_lut) == 1024 and len(fir_coeffs) == 32
    return nco_lut, fir_coeffs


class T510DdcFast128Model:
    """Bit-exact Python golden model of rtl/t510_ddc_fast128.sv."""

    def __init__(
        self,
        nco_lut: List[Tuple[int, int]],
        fir_coeffs: List[int],
        bins: List[int],
        steps: List[int],
        dec_factor: int = 3,
        out_shift: int = 12,
    ):
        self.nco_lut = nco_lut
        self.fir_coeffs = fir_coeffs
        self.bins = list(bins)
        self.steps = list(steps)
        self.n_tones = len(bins)
        self.dec_factor = dec_factor
        self.out_shift = out_shift
        self.phase = [0] * self.n_tones
        self.hist_i = [[0] * 64 for _ in range(self.n_tones)]
        self.hist_q = [[0] * 64 for _ in range(self.n_tones)]
        self.wr_ptr = 0
        self.dec_cnt = 0

    def step_frame(self, bin_re: List[int], bin_im: List[int]) -> List[Tuple[int, int]] | None:
        self.wr_ptr = (self.wr_ptr + 1) & 0x3F
        for ch in range(self.n_tones):
            yr = bin_re[ch]
            yi = bin_im[ch]
            idx = (self.phase[ch] >> 14) & 0x3FF
            cos_v, sin_v = self.nco_lut[idx]
            self.phase[ch] = (self.phase[ch] + self.steps[ch]) & 0xFFFFFF
            ci = yr * cos_v - yi * sin_v
            cq = yr * sin_v + yi * cos_v
            # Arithmetic right shift by 15 matches ci[35:15]
            mi = ci >> 15
            mq = cq >> 15
            self.hist_i[ch][self.wr_ptr] = mi
            self.hist_q[ch][self.wr_ptr] = mq

        self.dec_cnt += 1
        if self.dec_cnt >= self.dec_factor:
            self.dec_cnt = 0
            out: List[Tuple[int, int]] = []
            for ch in range(self.n_tones):
                acc_i = 0
                acc_q = 0
                for t in range(32):
                    slot = (self.wr_ptr - t) & 0x3F
                    c = self.fir_coeffs[t]
                    acc_i += self.hist_i[ch][slot] * c
                    acc_q += self.hist_q[ch][slot] * c
                out.append((_round_sat_s32(acc_i, self.out_shift), _round_sat_s32(acc_q, self.out_shift)))
            return out
        return None


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    nco_lut, ddc_fir = load_rom_files()

    n_per_line = 128
    n_chans = 2 * n_per_line
    dec_factor = 3
    n_epochs = 520  # 520 us @ 1.000 MS/s -> 130 packets/line = 260 FAST_IQ packets total
    n_frames = n_epochs * dec_factor  # 1,560 frames @ 3.000 MSPS

    # Assign distinct PFB bins (spread across 0..1023) & non-zero NCO offsets!
    bins_l0 = [4 + k * 7 for k in range(n_per_line)]
    bins_l1 = [4 + k * 7 for k in range(n_per_line)]
    # Small NCO offsets (e.g. +/- 15..120 kHz @ 3.000 MSPS -> step = f/3e6 * 2^24)
    steps_l0 = [((k % 9) * 16384) & 0xFFFFFF for k in range(n_per_line)]
    steps_l1 = [(((k + 3) % 9) * 16384) & 0xFFFFFF for k in range(n_per_line)]

    # Physical carrier amplitude at 3.000 MSPS PFB bin (int18)
    base_amp = 40000.0

    # Define realistic physical events in 1 us timebase (applied to baseband complex envelope
    # BEFORE modulating up by -NCO frequency so T510 NCO mixer demodulates them cleanly back to DC!):
    # 1) Single-pixel pulse on Line 0 ch 5 at t = 120 us
    # 2) Cross-line ballistic athermal phonon burst at t = 280 us spanning 4 ch on Line 0 + 4 ch on Line 1
    # 3) 1-us sharp electrical glitch on Line 1 ch 10 (global ch 138) at t = 420 us
    burst_hits = [
        (0, 20, 280.0, 28000.0),
        (0, 21, 282.0, 25000.0),
        (0, 22, 285.0, 22000.0),
        (0, 23, 288.0, 19000.0),
        (1, 20, 283.0, 26000.0),
        (1, 21, 286.0, 23000.0),
        (1, 22, 290.0, 20000.0),
        (1, 23, 293.0, 18000.0),
    ]

    def envelope_delta(line_id: int, tone_id: int, t_us: float) -> float:
        d = 0.0
        # Single-pixel pulse
        if line_id == 0 and tone_id == 5 and t_us >= 120.0:
            dt = t_us - 120.0
            d += 24000.0 * (1.0 - math.exp(-dt / 2.0)) * math.exp(-dt / 35.0)
        # Cross-line ballistic phonon burst
        for bl, bt, t0, amp in burst_hits:
            if line_id == bl and tone_id == bt and t_us >= t0:
                dt = t_us - t0
                d += amp * (1.0 - math.exp(-dt / 2.0)) * math.exp(-dt / 40.0)
        # 1-us sharp electrical glitch (single 3.000 MSPS frame = 0.33 us spike -> raw_width_us <= 2)
        if line_id == 1 and tone_id == 10 and 420.0 <= t_us < 420.5:
            d += 95000.0
        return d

    # Write T510 DDC config file
    cfg_lines = []
    for k in range(n_per_line):
        cfg_lines.append(f"0 {k} {bins_l0[k]} {steps_l0[k]}")
        cfg_lines.append(f"1 {k} {bins_l1[k]} {steps_l1[k]}")
    (OUT_DIR / "t510_ddc_cfg.txt").write_text("\n".join(cfg_lines) + "\n")

    # Generate 3.000 MSPS PFB stimulus and run bit-exact T510 golden model simultaneously
    ddc_l0 = T510DdcFast128Model(nco_lut, ddc_fir, bins_l0, steps_l0, dec_factor=dec_factor, out_shift=12)
    ddc_l1 = T510DdcFast128Model(nco_lut, ddc_fir, bins_l1, steps_l1, dec_factor=dec_factor, out_shift=12)

    iq_epochs: List[List[Tuple[int, int]]] = []  # [epoch][global_ch 0..255] = (I, Q)
    pfb_path = OUT_DIR / "t510_pfb_stim.txt"
    with pfb_path.open("w") as f:
        f.write(f"{n_frames}\n")
        for fr in range(n_frames):
            t_us = fr / float(dec_factor)
            l0_re = [0] * n_per_line
            l0_im = [0] * n_per_line
            l1_re = [0] * n_per_line
            l1_im = [0] * n_per_line
            for k in range(n_per_line):
                # Modulate baseband complex carrier (I=base_amp, Q=envelope_delta) by e^{-j*phase}
                # because T510 NCO mixer computes (yr + j yi) * (cos + j sin) = e^{+j*phase}!
                # So input carrier with phase -ph mixes down to exact DC!
                ph0 = (fr * steps_l0[k]) & 0xFFFFFF
                ang0 = 2.0 * math.pi * ph0 / float(1 << 24)
                c0, s0 = math.cos(ang0), math.sin(ang0)
                bi0 = base_amp
                bq0 = envelope_delta(0, k, t_us)
                r0 = _s18(round(bi0 * c0 + bq0 * s0))
                i0 = _s18(round(-bi0 * s0 + bq0 * c0))
                l0_re[k], l0_im[k] = r0, i0

                ph1 = (fr * steps_l1[k]) & 0xFFFFFF
                ang1 = 2.0 * math.pi * ph1 / float(1 << 24)
                c1, s1 = math.cos(ang1), math.sin(ang1)
                bi1 = base_amp
                bq1 = envelope_delta(1, k, t_us)
                r1 = _s18(round(bi1 * c1 + bq1 * s1))
                i1 = _s18(round(-bi1 * s1 + bq1 * c1))
                l1_re[k], l1_im[k] = r1, i1

                f.write(f"{bins_l0[k]} {r0} {i0} {r1} {i1}\n")

            out0 = ddc_l0.step_frame(l0_re, l0_im)
            out1 = ddc_l1.step_frame(l1_re, l1_im)
            if out0 is not None and out1 is not None:
                iq_epochs.append(out0 + out1)

    assert len(iq_epochs) == n_epochs

    # Estimate steady-state baseline (I0, Q0) per channel from quiet epoch 40 (after 32-tap FIR settles)
    # Note: signal is injected along +Q (tangent = (0, 32767) = sin=32767, cos=0)
    quiet_ep = 40
    ch_cfgs: List[ChannelConfig] = []
    for ch in range(n_chans):
        i0_cal, q0_cal = iq_epochs[quiet_ep][ch]
        ch_cfgs.append(
            ChannelConfig(
                ch_id=ch,
                line_id=0 if ch < n_per_line else 1,
                i0=i0_cal,
                q0=q0_cal,
                cos_q15=0,
                sin_q15=32767,
                threshold=55000,  # cleanly above steady-state NCO quantization ripple, below all real pulses & glitch
            )
        )

    ku5p_fir = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=40.0)
    ku5p_model = Ku5pPhononPipelineModel(
        channels=ch_cfgs,
        fir_coeffs=ku5p_fir,
        fir_shift=14,
        peak_win=16,
        deadtime=80,
        coinc_win_us=20,
        coinc_min_hits=3,
        glitch_max_width_us=3,
    )

    iq_by_ch = {ch: [iq_epochs[t][ch] for t in range(n_epochs)] for ch in range(n_chans)}
    tsteps_per_pkt = 4
    expected_events = ku5p_model.run_all(iq_by_ch)

    print(f"Golden E2E model predicted {len(expected_events)} events:")
    for e in expected_events:
        print(
            f"  ch={e.ch_id:3d} L{e.line_id} {CLASS_NAMES[e.ev_class]:12s} "
            f"burst={e.burst_id} hits={e.coinc_hits} dt={e.dt_from_first_us:2d}us "
            f"trig={e.trig_idx:3d} peak={e.peak_idx:3d} val={e.peak_val} "
            f"rise={e.rise_us}us w={e.width_us}us raw_w={e.raw_width_us}us"
        )

    # Sanity check physical classification before running XSim
    n_single = sum(1 for e in expected_events if e.ev_class == CLASS_SINGLE_EVENT)
    n_burst = sum(1 for e in expected_events if e.ev_class == CLASS_PHONON_BURST)
    n_glitch = sum(1 for e in expected_events if e.ev_class == CLASS_FAST_GLITCH)
    assert n_single == 1 and n_burst == 8 and n_glitch == 1, (
        f"Unexpected physical event counts: single={n_single}, burst={n_burst}, glitch={n_glitch}"
    )

    # Write KU5P online control beats (0xC002 FIR, 0xC003 coinc, 0xC001 256-ch cal)
    ctrl_beats: List[Tuple[int, int]] = []
    ctrl_beats.append((make_hdr_beat(flags=0xC002), 0))
    fir_w = 0
    for k, c in enumerate(ku5p_fir):
        fir_w |= (c & 0xFFFF) << (k * 16)
    ctrl_beats.append((fir_w, 1))

    ctrl_beats.append((make_hdr_beat(flags=0xC003), 0))
    coinc_w = (16 & 0xFF) | ((80 & 0xFF) << 8) | ((20 & 0xFFFF) << 16) | ((3 & 0xFF) << 32) | ((3 & 0xFF) << 40)
    ctrl_beats.append((coinc_w, 1))

    ctrl_beats.append((make_hdr_beat(flags=0xC001), 0))
    for i, c in enumerate(ch_cfgs):
        cw = (
            (c.ch_id & 0xFFFF)
            | ((c.cos_q15 & 0xFFFF) << 16)
            | ((c.sin_q15 & 0xFFFF) << 32)
            | ((c.i0 & 0xFFFFFFFF) << 64)
            | ((c.q0 & 0xFFFFFFFF) << 96)
            | ((c.threshold & 0xFFFFFFFF) << 128)
        )
        ctrl_beats.append((cw, 1 if i == len(ch_cfgs) - 1 else 0))

    with (OUT_DIR / "ku5p_ctrl_beats.hex").open("w") as f:
        for d, l in ctrl_beats:
            f.write(f"{d:064x} {l}\n")

    # Symlink rtl/r3_rom into OUT_DIR so relative ROM_DIR="rtl/r3_rom" works cleanly
    rtl_link_dir = OUT_DIR / "rtl"
    rtl_link_dir.mkdir(exist_ok=True)
    rom_link = rtl_link_dir / "r3_rom"
    if not rom_link.exists():
        rom_link.symlink_to(REPO_ROOT / "rtl/r3_rom")

    # Compile, elaborate & run Vivado 2025.1 XSim
    rtl_files = [
        REPO_ROOT / "rtl/t510_ddc_fast128.sv",
        REPO_ROOT / "rtl/t510_fast128_packer.sv",
        REPO_ROOT / "rtl/t510_phonon_2line_top.sv",
        REPO_ROOT / "rtl/af_phonon_proj_i32.sv",
        REPO_ROOT / "rtl/af_phonon_fir_i32.sv",
        REPO_ROOT / "rtl/af_phonon_trig_i32.sv",
        REPO_ROOT / "rtl/af_phonon_coinc.sv",
        REPO_ROOT / "rtl/af_phonon_ring_snap.sv",
        REPO_ROOT / "rtl/af_phonon_npu_l1.sv",
        REPO_ROOT / "rtl/af_phonon_core.sv",
        REPO_ROOT / "rtl/af_phonon_unpack_i32.sv",
        REPO_ROOT / "rtl/af_phonon_dual_stream_top.sv",
        REPO_ROOT / "sim/tb_t510_ku5p_phonon_e2e.sv",
    ]
    subprocess.run([str(VIVADO_BIN / "xvlog"), "--sv", *[str(p) for p in rtl_files]], cwd=OUT_DIR, check=True)
    subprocess.run(
        [str(VIVADO_BIN / "xelab"), "-debug", "off", "tb_t510_ku5p_phonon_e2e", "-s", "sim_e2e"],
        cwd=OUT_DIR,
        check=True,
    )
    res = subprocess.run(
        [str(VIVADO_BIN / "xsim"), "sim_e2e", "-runall"],
        cwd=OUT_DIR,
        check=True,
        capture_output=True,
        text=True,
    )
    print(res.stdout)

    m = re.search(
        r"E2E_SUMMARY l0_pkts=(\d+) l1_pkts=(\d+) l0_drops=(\d+) l1_drops=(\d+) "
        r"l0_sat=(\d+) l1_sat=(\d+) ku5p_pkts=(\d+) ku5p_samples=(\d+) ku5p_cfg=(\d+) ku5p_bad=(\d+) "
        r"trig=(\d+) single=(\d+) burst=(\d+) glitch=(\d+) bursts=(\d+) dropped=(\d+) rx_ev=(\d+)",
        res.stdout,
    )
    if not m:
        raise RuntimeError("Missing E2E_SUMMARY in XSim output")
    vals = [int(x) for x in m.groups()]
    (
        l0_pkts, l1_pkts, l0_drops, l1_drops, l0_sat, l1_sat,
        ku5p_pkts, ku5p_samples, ku5p_cfg, ku5p_bad,
        trig, single, burst, glitch, bursts, dropped, rx_ev,
    ) = vals

    exp_pkts_per_line = n_epochs // tsteps_per_pkt
    assert l0_pkts == exp_pkts_per_line and l1_pkts == exp_pkts_per_line, f"pkts mismatch: {l0_pkts}, {l1_pkts}"
    assert l0_drops == 0 and l1_drops == 0 and l0_sat == 0 and l1_sat == 0
    assert ku5p_pkts == 2 * exp_pkts_per_line and ku5p_samples == n_epochs * n_chans
    assert ku5p_cfg == 258 and ku5p_bad == 0 and dropped == 0

    hw_lines = [ln.strip() for ln in (OUT_DIR / "e2e_events_out.hex").read_text().splitlines() if ln.strip()]
    hw_events = [decode_hw_event(ln) for ln in hw_lines]
    assert len(hw_events) == len(expected_events), f"Event count mismatch: HW={len(hw_events)} vs Py={len(expected_events)}"

    hw_sorted = sorted(hw_events, key=lambda e: (e["trig_idx"], e["ch_id"]))
    py_sorted = sorted(expected_events, key=lambda e: (e.trig_idx, e.ch_id))
    mismatches = 0
    for idx, (hw, py) in enumerate(zip(hw_sorted, py_sorted)):
        diffs = []
        if hw["magic"] != 0xAF20:
            diffs.append(f"magic={hw['magic']:#x}")
        for f_hw, f_py in [
            ("ch_id", py.ch_id),
            ("line_id", py.line_id),
            ("ev_class", py.ev_class),
            ("burst_id", py.burst_id),
            ("coinc_hits", py.coinc_hits),
            ("dt_from_first_us", py.dt_from_first_us),
            ("trig_idx", py.trig_idx),
            ("peak_idx", py.peak_idx),
            ("peak_val", py.peak_val),
            ("rise_us", py.rise_us),
            ("width_us", py.width_us),
            ("raw_width_us", py.raw_width_us),
            ("saturated", py.saturated),
        ]:
            if hw[f_hw] != f_py:
                diffs.append(f"{f_hw}: HW={hw[f_hw]} != Py={f_py}")
        if diffs:
            print(f"[MISMATCH #{idx}] " + ", ".join(diffs))
            mismatches += 1

    if mismatches:
        raise AssertionError(f"{mismatches} mismatched events out of {len(expected_events)}")

    print(
        f"\nT510->KU5P E2E XSIM BIT-EXACT PASS: 2x128 ch @ 1.000 MS/s, "
        f"{ku5p_pkts} FAST_IQ pkts ({ku5p_samples} samples, 0 drops, 0 bad, 0 sat), "
        f"{len(hw_events)}/{len(expected_events)} events (1 single, 8 cross-line phonon burst, 1 glitch) "
        f"100% bit-exact!"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
