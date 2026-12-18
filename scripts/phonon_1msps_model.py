#!/usr/bin/env python3
"""
Phase 1 Golden Reference Model & Synthetic Phonon Pulse Generator (1.000 MS/s).

Models sub-mm MKIDs athermal phonon bursts (stress-relaxation / cosmic-ray)
vs single-pixel events and fast electrical glitches at 1.000 MS/s (1 us/sample),
and implements the bit-exact fixed-point KU5P int32 DSP pipeline:
  1. Per-channel baseline removal & I/Q tangent projection (int32 -> int32)
  2. 16-tap TDM matched filter (int32 * int16 -> int64 -> int32)
  3. Per-channel threshold trigger with peak search, rise-time, width, deadtime
  4. Multi-channel microsecond sliding-window coincidence classifier
     (SINGLE_EVENT vs STRESS_PHONON_BURST vs FAST_GLITCH)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple


# Event classification codes (matching planned KU5P hardware event flags)
CLASS_SINGLE_EVENT = 1
CLASS_PHONON_BURST = 2
CLASS_FAST_GLITCH = 3

CLASS_NAMES = {
    CLASS_SINGLE_EVENT: "SINGLE_EVENT",
    CLASS_PHONON_BURST: "PHONON_BURST",
    CLASS_FAST_GLITCH: "FAST_GLITCH",
}


def sat_s32(val: int) -> Tuple[int, bool]:
    if val > 0x7FFFFFFF:
        return 0x7FFFFFFF, True
    if val < -0x80000000:
        return -0x80000000, True
    return val, False


def round_shift_right(val: int, shift: int) -> int:
    if shift <= 0:
        return val
    return (val + (1 << (shift - 1))) >> shift


@dataclass
class ChannelConfig:
    ch_id: int
    line_id: int = 0
    i0: int = 0
    q0: int = 0
    cos_q15: int = 32767   # Q1.15 cosine of tangent projection angle
    sin_q15: int = 0       # Q1.15 sine of tangent projection angle
    threshold: int = 20000 # Filtered output trigger threshold


@dataclass
class InjectedPulse:
    kind: str                  # "single", "phonon_burst", "glitch"
    t0_us: int                 # Start sample index (1 us/sample @ 1 MS/s)
    channels: List[int]        # Affected channels
    amp: float                 # Peak projected amplitude (int32 units)
    tau_rise_us: float = 2.0   # Rise time constant (us)
    tau_decay_us: float = 40.0 # Quasiparticle decay constant (us)
    prop_delay_us: Optional[List[int]] = None  # Per-channel ballistic arrival delay
    burst_tag: str = ""


@dataclass
class ChannelTriggerEvent:
    ch_id: int
    line_id: int
    trig_idx: int      # Sample index where threshold was crossed
    peak_idx: int      # Sample index of peak filtered response
    peak_val: int      # Peak filtered response value
    rise_us: int       # peak_idx - trig_idx (us @ 1 MS/s)
    width_us: int      # Samples where filtered y >= threshold in peak window
    raw_width_us: int  # Samples where unfiltered proj >= threshold in FIR+peak window
    saturated: bool = False


@dataclass
class ClassifiedEvent:
    event_id: int
    ev_class: int
    ch_id: int
    line_id: int
    trig_idx: int
    peak_idx: int
    peak_val: int
    rise_us: int
    width_us: int
    raw_width_us: int
    burst_id: int
    coinc_hits: int
    dt_from_first_us: int
    saturated: bool


def design_phonon_matched_fir(
    n_taps: int = 16,
    tau_rise_us: float = 2.0,
    tau_decay_us: float = 35.0,
    q15_scale: int = 16384,
) -> List[int]:
    """Design a causal 16-tap matched filter for 1 MS/s phonon pulses (positive L1-normalized)."""
    raw: List[float] = []
    for k in range(n_taps):
        t = k + 0.5
        val = (1.0 - math.exp(-t / max(tau_rise_us, 0.25))) * math.exp(-t / max(tau_decay_us, 1.0))
        raw.append(val)
    rev = list(reversed(raw))
    s = sum(rev) or 1.0
    coeffs = [int(round(v / s * q15_scale)) for v in rev]
    return [max(-32768, min(32767, c)) for c in coeffs]


def generate_iq_stream(
    n_samples: int,
    channels: Sequence[ChannelConfig],
    pulses: Sequence[InjectedPulse],
    noise_sigma: float = 0.0,
    seed: int = 20261218,
) -> Dict[int, List[Tuple[int, int]]]:
    """Generate synthetic 1.000 MS/s int32 (I, Q) time series per channel."""
    import random
    rng = random.Random(seed)
    ch_map = {c.ch_id: c for c in channels}
    series: Dict[int, List[List[float]]] = {}
    for c in channels:
        if noise_sigma > 0.0:
            series[c.ch_id] = [
                [c.i0 + rng.gauss(0.0, noise_sigma), c.q0 + rng.gauss(0.0, noise_sigma)]
                for _ in range(n_samples)
            ]
        else:
            series[c.ch_id] = [[float(c.i0), float(c.q0)] for _ in range(n_samples)]

    for p in pulses:
        delays = p.prop_delay_us if p.prop_delay_us is not None else [0] * len(p.channels)
        for ch_id, d_us in zip(p.channels, delays):
            if ch_id not in ch_map:
                continue
            cfg = ch_map[ch_id]
            ux = cfg.cos_q15 / 32767.0
            uy = cfg.sin_q15 / 32767.0
            start = p.t0_us + d_us
            if p.kind == "glitch":
                if 0 <= start < n_samples:
                    series[ch_id][start][0] += p.amp * ux
                    series[ch_id][start][1] += p.amp * uy
                continue

            t_r = max(p.tau_rise_us, 0.25)
            t_d = max(p.tau_decay_us, 1.0)
            t_peak = t_r * math.log(1.0 + t_d / t_r)
            norm = (1.0 - math.exp(-t_peak / t_r)) * math.exp(-t_peak / t_d)
            norm = norm if norm > 1e-9 else 1.0
            span = min(n_samples - start, int(math.ceil(6.0 * t_d)) + 16)
            for dt in range(max(0, -start), span):
                t = dt + 0.5
                env = ((1.0 - math.exp(-t / t_r)) * math.exp(-t / t_d)) / norm
                val = p.amp * env
                idx = start + dt
                if 0 <= idx < n_samples:
                    series[ch_id][idx][0] += val * ux
                    series[ch_id][idx][1] += val * uy

    out: Dict[int, List[Tuple[int, int]]] = {}
    for ch_id, pts in series.items():
        ch_out: List[Tuple[int, int]] = []
        for ix, qx in pts:
            ii, _ = sat_s32(int(round(ix)))
            qq, _ = sat_s32(int(round(qx)))
            ch_out.append((ii, qq))
        out[ch_id] = ch_out
    return out


class Ku5pPhononPipelineModel:
    """Bit-exact fixed-point reference model for KU5P int32 projection + FIR + trigger + coincidence."""

    def __init__(
        self,
        channels: Sequence[ChannelConfig],
        fir_coeffs: Sequence[int],
        fir_shift: int = 14,
        peak_win: int = 12,
        deadtime: int = 40,
        coinc_win_us: int = 20,
        coinc_min_hits: int = 3,
        glitch_max_width_us: int = 2,
    ) -> None:
        self.channels = {c.ch_id: c for c in channels}
        self.fir_coeffs = list(fir_coeffs)
        self.n_taps = len(self.fir_coeffs)
        self.fir_shift = fir_shift
        self.peak_win = peak_win
        self.deadtime = deadtime
        self.coinc_win_us = coinc_win_us
        self.coinc_min_hits = coinc_min_hits
        self.glitch_max_width_us = glitch_max_width_us

    def run_channel(self, ch_id: int, iq_samples: Sequence[Tuple[int, int]]) -> List[ChannelTriggerEvent]:
        cfg = self.channels[ch_id]
        hist = [0] * self.n_taps
        sat_hist = [False] * self.n_taps
        filled = 0

        state = "IDLE"
        trig_idx = 0
        peak_idx = 0
        peak_val = 0
        peak_sat = False
        win_cnt = 0
        width_us = 0
        raw_width_us = 0
        dead_cnt = 0
        events: List[ChannelTriggerEvent] = []

        for idx, (raw_i, raw_q) in enumerate(iq_samples):
            di = raw_i - cfg.i0
            dq = raw_q - cfg.q0
            proj_acc = di * cfg.cos_q15 + dq * cfg.sin_q15
            proj, proj_sat = sat_s32(round_shift_right(proj_acc, 15))

            hist.pop()
            hist.insert(0, proj)
            sat_hist.pop()
            sat_hist.insert(0, proj_sat)
            if filled < self.n_taps:
                filled += 1
            fir_ready = filled >= self.n_taps
            win_sat = any(sat_hist)

            acc = 0
            for k in range(self.n_taps):
                acc += hist[k] * self.fir_coeffs[k]
            y, y_sat = sat_s32(round_shift_right(acc, self.fir_shift))
            any_sat = win_sat or y_sat

            if not fir_ready:
                continue

            if state == "IDLE":
                if y >= cfg.threshold:
                    state = "PEAK_SEARCH"
                    trig_idx = idx
                    peak_idx = idx
                    peak_val = y
                    peak_sat = any_sat
                    win_cnt = 1
                    width_us = 1
                    # Count raw unfiltered samples above threshold currently in FIR window
                    raw_width_us = sum(1 for v in hist if v >= cfg.threshold)
            elif state == "PEAK_SEARCH":
                if y >= cfg.threshold:
                    width_us += 1
                if proj >= cfg.threshold:
                    raw_width_us += 1
                if y > peak_val:
                    peak_val = y
                    peak_idx = idx
                    peak_sat = peak_sat or any_sat
                win_cnt += 1
                if win_cnt >= self.peak_win:
                    events.append(
                        ChannelTriggerEvent(
                            ch_id=ch_id,
                            line_id=cfg.line_id,
                            trig_idx=trig_idx,
                            peak_idx=peak_idx,
                            peak_val=peak_val,
                            rise_us=peak_idx - trig_idx,
                            width_us=width_us,
                            raw_width_us=raw_width_us,
                            saturated=peak_sat,
                        )
                    )
                    state = "DEADTIME"
                    dead_cnt = self.deadtime
            elif state == "DEADTIME":
                dead_cnt -= 1
                if dead_cnt <= 0:
                    state = "IDLE"

        return events

    def classify_coincidences(
        self, raw_events: Sequence[ChannelTriggerEvent]
    ) -> List[ClassifiedEvent]:
        """Cluster multi-channel triggers within coinc_win_us and classify phonon bursts."""
        ordered = sorted(raw_events, key=lambda e: (e.trig_idx, e.ch_id))
        classified: List[ClassifiedEvent] = []
        n = len(ordered)
        i = 0
        burst_seq = 1
        ev_seq = 1

        while i < n:
            cluster = [ordered[i]]
            t_start = ordered[i].trig_idx
            j = i + 1
            while j < n and (ordered[j].trig_idx - t_start) <= self.coinc_win_us:
                cluster.append(ordered[j])
                j += 1

            distinct_chs = {e.ch_id for e in cluster}
            n_hits = len(distinct_chs)
            is_burst = n_hits >= self.coinc_min_hits
            this_burst_id = burst_seq if is_burst else 0
            if is_burst:
                burst_seq += 1

            for e in cluster:
                if is_burst:
                    ev_cls = CLASS_PHONON_BURST
                elif e.raw_width_us <= self.glitch_max_width_us or e.saturated:
                    ev_cls = CLASS_FAST_GLITCH
                else:
                    ev_cls = CLASS_SINGLE_EVENT

                classified.append(
                    ClassifiedEvent(
                        event_id=ev_seq,
                        ev_class=ev_cls,
                        ch_id=e.ch_id,
                        line_id=e.line_id,
                        trig_idx=e.trig_idx,
                        peak_idx=e.peak_idx,
                        peak_val=e.peak_val,
                        rise_us=e.rise_us,
                        width_us=e.width_us,
                        raw_width_us=e.raw_width_us,
                        burst_id=this_burst_id,
                        coinc_hits=n_hits,
                        dt_from_first_us=e.trig_idx - t_start,
                        saturated=e.saturated,
                    )
                )
                ev_seq += 1

            i = j

        return classified

    def run_all(self, iq_by_ch: Dict[int, Sequence[Tuple[int, int]]]) -> List[ClassifiedEvent]:
        raw: List[ChannelTriggerEvent] = []
        for ch_id in sorted(iq_by_ch.keys()):
            raw.extend(self.run_channel(ch_id, iq_by_ch[ch_id]))
        return self.classify_coincidences(raw)
