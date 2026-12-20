#!/usr/bin/env python3
"""
Phase 3 (P4) Matched-Filter & Scientific Pulse-Quality Independent Verification.

1. Freezes the actual T510 32-tap DDC fast FIR (`rtl/r3_rom/ddc_fast32_490khz.mem`)
   coefficients, group delay (5.1667 us @ 3.000 MS/s), and frequency response.
2. Evaluates KU5P 1.000 MS/s matched-filter + trigger + coincidence pipeline
   against independent synthetic ground truth across:
   - Rise times 1..10 us, decay times 20..200 us
   - Positive & negative tangent polarities
   - Linear amplitude sweep at high SNR (verifying <= 10% amplitude proxy error)
   - Timing accuracy after fixed causal delay calibration (verifying <= 2.0 us)
   - Multi-SNR detection recall & noise-only false-alarm rate
   - Single-pixel vs cross-line multi-hit coincidence classification
   - Fast electrical glitches (1-2 us) rejection vs phonon bursts
   - Overlapping pileup pulses & int32 saturation flagging
"""
from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from phonon_1msps_model import (  # noqa: E402
    CLASS_FAST_GLITCH,
    CLASS_PHONON_BURST,
    CLASS_SINGLE_EVENT,
    ChannelConfig,
    InjectedPulse,
    Ku5pPhononPipelineModel,
    design_phonon_matched_fir,
    generate_iq_stream,
)


def audit_ddc_fast32_rom() -> Dict[str, Any]:
    rom_path = REPO_ROOT / "rtl/r3_rom/ddc_fast32_490khz.mem"
    raw_lines = [ln.strip() for ln in rom_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    taps: List[int] = []
    for h in raw_lines:
        v = int(h, 16)
        if v >= 0x8000:
            v -= 0x10000
        taps.append(v)
    assert len(taps) == 32, f"Expected 32 taps, got {len(taps)}"
    symmetric = all(taps[i] == taps[31 - i] for i in range(16))
    fs_mhz = 3.0
    group_delay_samples = (len(taps) - 1) / 2.0
    group_delay_us = group_delay_samples / fs_mhz
    dc_gain = sum(taps)

    def resp_db(f_khz: float) -> float:
        w = 2.0 * math.pi * (f_khz / 1000.0) / fs_mhz
        re_s = sum(taps[k] * math.cos(w * k) for k in range(len(taps)))
        im_s = sum(-taps[k] * math.sin(w * k) for k in range(len(taps)))
        mag = math.hypot(re_s, im_s) / abs(dc_gain)
        return round(20.0 * math.log10(max(mag, 1e-12)), 2)

    return {
        "rom_path": str(rom_path.relative_to(REPO_ROOT)),
        "n_taps": len(taps),
        "symmetric_linear_phase": symmetric,
        "fs_in_msps": fs_mhz,
        "decimation": 3,
        "fs_out_msps": 1.0,
        "group_delay_samples": group_delay_samples,
        "group_delay_us": round(group_delay_us, 6),
        "dc_sum_q15": dc_gain,
        "response_db": {
            "100kHz": resp_db(100.0),
            "350kHz": resp_db(350.0),
            "490kHz": resp_db(490.0),
            "750kHz": resp_db(750.0),
            "1000kHz": resp_db(1000.0),
        },
        "taps_s16": taps,
    }


def make_channel(ch_id: int, line_id: int = 0, angle_deg: float = 0.0, threshold: int = 18000) -> ChannelConfig:
    ang = math.radians(angle_deg)
    return ChannelConfig(
        ch_id=ch_id,
        line_id=line_id,
        i0=50000,
        q0=-40000,
        cos_q15=int(round(math.cos(ang) * 32767)),
        sin_q15=int(round(math.sin(ang) * 32767)),
        threshold=threshold,
    )


def run_p4_suite() -> Dict[str, Any]:
    ddc_audit = audit_ddc_fast32_rom()
    fir_coeffs = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=35.0)

    # 1. Fixed causal filter delay calibration on noiseless reference pulse (tau_r=2us, tau_d=40us, amp=100k)
    ch0 = make_channel(0, 0, angle_deg=30.0, threshold=18000)
    cal_iq = generate_iq_stream(
        n_samples=600,
        channels=[ch0],
        pulses=[InjectedPulse(kind="single", t0_us=200, channels=[0], amp=100000.0, tau_rise_us=2.0, tau_decay_us=40.0)],
        noise_sigma=0.0,
        seed=1,
    )
    model_cal = Ku5pPhononPipelineModel(
        channels=[ch0], fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16, deadtime=80, coinc_win_us=20, coinc_min_hits=3, glitch_max_width_us=2
    )
    cal_evs = model_cal.run_all(cal_iq)
    assert len(cal_evs) == 1, f"Calibration pulse expected 1 event, got {len(cal_evs)}"
    # Use peak_idx as amplitude-invariant timing estimator (zero time-walk across SNR/amplitude)
    cal_peak_delay_us = cal_evs[0].peak_idx - 200
    cal_trig_delay_us = cal_evs[0].trig_idx - 200
    cal_gain = cal_evs[0].peak_val / 100000.0

    # 2. High-SNR linear amplitude sweep & timing accuracy (positive + negative polarity via 180 deg rotation)
    #    Use deadtime=180 us so high-amplitude (300k) 40 us decay tails do not re-trigger (t_tot ~ 112 us).
    amp_sweep = [50000.0, 75000.0, 100000.0, 150000.0, 200000.0, 300000.0]
    amp_rel_errs: List[float] = []
    peak_time_errs_linear: List[float] = []
    polarity_ok = True
    for pol_idx, angle in enumerate([30.0, 210.0]):  # +polarity & opposite tangent vector
        ch = make_channel(0, 0, angle_deg=angle, threshold=18000)
        pulses = [
            InjectedPulse(kind="single", t0_us=200 + i * 350, channels=[0], amp=a, tau_rise_us=2.0, tau_decay_us=40.0)
            for i, a in enumerate(amp_sweep)
        ]
        iq = generate_iq_stream(n_samples=2500, channels=[ch], pulses=pulses, noise_sigma=800.0, seed=100 + pol_idx)
        m = Ku5pPhononPipelineModel(channels=[ch], fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16, deadtime=180)
        evs = m.run_all(iq)
        if len(evs) != len(amp_sweep):
            polarity_ok = False
        for ev, a_true, p in zip(evs, amp_sweep, pulses):
            a_est = ev.peak_val / cal_gain
            rel_err = abs(a_est - a_true) / a_true
            amp_rel_errs.append(rel_err)
            t_err = (ev.peak_idx - cal_peak_delay_us) - p.t0_us
            peak_time_errs_linear.append(abs(t_err))

    # 3. Shape sweep: tau_rise in [1, 2, 4, 8, 10] us x tau_decay in [20, 40, 80, 150, 200] us
    #    Use threshold=30000 (30% of 100k peak) & deadtime=250 us so 200 us decay falls below threshold
    #    within peak_win+deadtime (t_tot ~ 200*ln(100/30)=241 us < 266 us), avoiding tail re-trigger.
    shape_results: List[Dict[str, Any]] = []
    shape_detected = 0
    shape_total = 0
    for tr in (1.0, 2.0, 4.0, 8.0, 10.0):
        for td in (20.0, 40.0, 80.0, 150.0, 200.0):
            shape_total += 1
            ch = make_channel(0, 0, angle_deg=45.0, threshold=35000)
            iq = generate_iq_stream(
                n_samples=1000,
                channels=[ch],
                pulses=[InjectedPulse(kind="single", t0_us=200, channels=[0], amp=100000.0, tau_rise_us=tr, tau_decay_us=td)],
                noise_sigma=800.0,
                seed=int(tr * 100 + td),
            )
            m = Ku5pPhononPipelineModel(channels=[ch], fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16, deadtime=250)
            evs = m.run_all(iq)
            ok = len(evs) == 1 and evs[0].ev_class == CLASS_SINGLE_EVENT
            if ok:
                shape_detected += 1
                shape_results.append({
                    "tau_rise_us": tr,
                    "tau_decay_us": td,
                    "trig_delay_us": evs[0].trig_idx - 200,
                    "peak_delay_us": evs[0].peak_idx - 200,
                    "peak_val": evs[0].peak_val,
                })
            else:
                shape_results.append({"tau_rise_us": tr, "tau_decay_us": td, "missed_or_extra": len(evs)})

    # 4. Multi-SNR Monte Carlo timing & recall (20 trials per SNR at fixed template pulse)
    snr_stats: Dict[str, Any] = {}
    for snr in (8, 12, 20, 40):
        sigma = 100000.0 / snr
        # Threshold scaled conservatively for noise floor (~4.5 sigma_filt where sigma_filt ~ sigma/3.2)
        thresh = max(18000, int(round(sigma * 2.2)))
        ch = make_channel(0, 0, angle_deg=15.0, threshold=thresh)
        t_errs: List[float] = []
        a_errs: List[float] = []
        hits = 0
        trials = 20
        for k in range(trials):
            iq = generate_iq_stream(
                n_samples=500,
                channels=[ch],
                pulses=[InjectedPulse(kind="single", t0_us=180, channels=[0], amp=100000.0, tau_rise_us=2.0, tau_decay_us=40.0)],
                noise_sigma=sigma,
                seed=5000 + snr * 100 + k,
            )
            m = Ku5pPhononPipelineModel(channels=[ch], fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16, deadtime=80)
            evs = m.run_all(iq)
            matched = [e for e in evs if abs((e.peak_idx - cal_peak_delay_us) - 180) <= 10]
            if matched:
                hits += 1
                ev = matched[0]
                t_errs.append(abs((ev.peak_idx - cal_peak_delay_us) - 180))
                a_errs.append(abs((ev.peak_val / cal_gain) - 100000.0) / 100000.0)
        snr_stats[f"SNR_{snr}"] = {
            "recall": round(hits / trials, 4),
            "max_time_err_us": round(max(t_errs), 3) if t_errs else None,
            "mean_time_err_us": round(statistics.mean(t_errs), 3) if t_errs else None,
            "max_amp_rel_err": round(max(a_errs), 4) if a_errs else None,
            "mean_amp_rel_err": round(statistics.mean(a_errs), 4) if a_errs else None,
        }

    # 5. Noise-only false-alarm test (16 channels x 20,000 us = 320,000 ch-us, sigma=1000, threshold=18000)
    noise_chs = [make_channel(i, i // 8, angle_deg=i * 22.5, threshold=18000) for i in range(16)]
    noise_iq = generate_iq_stream(n_samples=20000, channels=noise_chs, pulses=[], noise_sigma=1000.0, seed=9999)
    m_noise = Ku5pPhononPipelineModel(channels=noise_chs, fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16, deadtime=80)
    false_alarms = len(m_noise.run_all(noise_iq))

    # 6. Classification matrix: single, 2-hit (<3), 5-hit cross-line burst, 16-hit burst, 1us glitch, saturation, pileup
    cls_chs = [make_channel(i, 0 if i < 8 else 1, angle_deg=i * 20.0, threshold=20000) for i in range(16)]
    cls_pulses = [
        InjectedPulse(kind="single", t0_us=100, channels=[0], amp=90000.0, tau_rise_us=2.0, tau_decay_us=40.0),
        InjectedPulse(kind="phonon_burst", t0_us=350, channels=[1, 9], amp=90000.0, tau_rise_us=2.0, tau_decay_us=40.0, prop_delay_us=[0, 4]),
        InjectedPulse(kind="phonon_burst", t0_us=650, channels=[0, 2, 4, 8, 10], amp=95000.0, tau_rise_us=2.0, tau_decay_us=45.0, prop_delay_us=[0, 2, 5, 8, 11]),
        InjectedPulse(kind="glitch", t0_us=950, channels=[12], amp=450000.0),
        # Pileup: two pulses separated by 120 us on ch 3 (deadtime=80 + peak_win=16 = 96 us -> both resolved)
        InjectedPulse(kind="single", t0_us=1200, channels=[3], amp=90000.0, tau_rise_us=2.0, tau_decay_us=30.0),
        InjectedPulse(kind="single", t0_us=1330, channels=[3], amp=90000.0, tau_rise_us=2.0, tau_decay_us=30.0),
        # Saturation test: huge short pulse pushing proj/FIR into int32 saturation (tau_decay=4 us so tail clears in deadtime)
        InjectedPulse(kind="single", t0_us=1600, channels=[5], amp=2.3e9, tau_rise_us=1.0, tau_decay_us=4.0),
    ]
    cls_iq = generate_iq_stream(n_samples=2000, channels=cls_chs, pulses=cls_pulses, noise_sigma=800.0, seed=777)
    m_cls = Ku5pPhononPipelineModel(
        channels=cls_chs, fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16, deadtime=100, coinc_win_us=20, coinc_min_hits=3, glitch_max_width_us=2
    )
    cls_evs = m_cls.run_all(cls_iq)
    n_single = sum(1 for e in cls_evs if e.ev_class == CLASS_SINGLE_EVENT)
    n_burst = sum(1 for e in cls_evs if e.ev_class == CLASS_PHONON_BURST)
    n_glitch = sum(1 for e in cls_evs if e.ev_class == CLASS_FAST_GLITCH)
    sat_flagged = any(e.ch_id == 5 and e.saturated for e in cls_evs)
    pileup_resolved = sum(1 for e in cls_evs if e.ch_id == 3 and 1190 <= e.trig_idx <= 1400) == 2

    max_time_err_us = max(peak_time_errs_linear) if peak_time_errs_linear else 999.0
    max_amp_rel_err = max(amp_rel_errs) if amp_rel_errs else 999.0
    high_snr_time_ok = max_time_err_us <= 2.0 and (snr_stats["SNR_40"]["max_time_err_us"] or 999.0) <= 2.0
    high_snr_amp_ok = max_amp_rel_err <= 0.10 and (snr_stats["SNR_40"]["max_amp_rel_err"] or 999.0) <= 0.10

    passed = (
        ddc_audit["symmetric_linear_phase"]
        and polarity_ok
        and high_snr_time_ok
        and high_snr_amp_ok
        and shape_detected == shape_total
        and false_alarms == 0
        and n_burst == 5
        and n_glitch == 2  # 1 fast glitch + 1 saturated single event (phonon_1msps_model.py:319)
        and n_single == 5  # 1 single + 2 (2-hit below coinc_min_hits=3) + 2 pileup
        and sat_flagged
        and pileup_resolved
    )

    report = {
        "status": "P4_SCIENCE_PASS" if passed else "P4_SCIENCE_FAIL",
        "ddc_fast32_audit": ddc_audit,
        "matched_fir_16tap": {
            "coeffs_q15": fir_coeffs,
            "cal_trig_delay_us": cal_trig_delay_us,
            "cal_peak_delay_us": cal_peak_delay_us,
            "cal_gain": round(cal_gain, 6),
        },
        "linear_high_snr_sweep": {
            "polarity_ok": polarity_ok,
            "max_time_err_us": round(max_time_err_us, 3),
            "threshold_time_err_us": 2.0,
            "max_amp_rel_err_pct": round(max_amp_rel_err * 100.0, 3),
            "threshold_amp_rel_err_pct": 10.0,
        },
        "shape_sweep_25_grid": {
            "detected": shape_detected,
            "total": shape_total,
            "recall": round(shape_detected / shape_total, 4),
        },
        "snr_monte_carlo": snr_stats,
        "noise_only_false_alarms": {
            "ch_us_tested": 16 * 20000,
            "false_alarms": false_alarms,
        },
        "classification_and_edge_cases": {
            "total_events": len(cls_evs),
            "single_events": n_single,
            "phonon_burst_events": n_burst,
            "fast_glitch_events": n_glitch,
            "saturation_flagged": sat_flagged,
            "pileup_resolved_2of2": pileup_resolved,
        },
    }
    out_path = REPO_ROOT / "reports/phonon-p4-science-verify-20261218.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "ddc_fast32_audit"}, indent=2))
    print(f"DDC_FAST32: delay_us={ddc_audit['group_delay_us']} sym={ddc_audit['symmetric_linear_phase']} resp={ddc_audit['response_db']}")
    print(report["status"])
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(run_p4_suite())
