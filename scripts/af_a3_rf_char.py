#!/usr/bin/env python3
"""Stage A3 8-channel physical RF loopback characterization suite.

Runs four short (default 2.0 s) synchronous 8T8R captures through the verified
af_sync_multich pipeline with strict hardware source-window enforcement
(CSR 0x50), zero-residual KU5P conservation, SHA-256 slice verification,
DAC-zeroed stop readback, and mode-specific RF acceptance checks:
  1. dark_noise       : all 8 DAC banks zeroed (8,000 dark noise slots)
  2. single_tone      : 1 unique CW tone per channel (slots 100..800), 8x8 crosstalk & image
  3. sparse_multitone : 8 distinct tones/ch (64 simultaneous tones across 8 channels)
  4. comb_1000        : all 1,000 resonator slots/ch (8,000 simultaneous RF tones, Schroeder phase)

The exact same `run_rf_char_suite()` entrypoint powers both offline unit/counterexample
self-tests and live hardware re-verification.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import af_sync_multich as mc  # noqa: E402

N_CH = 8
N_SLOTS = 1000
N_DAC_SAMPLES = 16384
FS_DAC_BB_MHZ = 3072.0
F_NCO_MHZ = 2304.0
FS_TOD_HZ = 10000.0
FRAME_BYTES = 8032
CLIP_THRESH = 0x7FFF0000  # int32 near full-scale saturation check


def slot_to_dac_bin(slot: int) -> int:
    return int(round(-3988.0 + (7976.0 * slot) / 999.0))


def slot_to_rf_mhz(slot: int) -> float:
    k = slot_to_dac_bin(slot)
    return round(F_NCO_MHZ + k * (FS_DAC_BB_MHZ / N_DAC_SAMPLES), 4)


def build_default_modes_spec() -> List[Tuple[str, Dict[int, List[int]]]]:
    return [
        ("dark_noise", {ch: [] for ch in range(N_CH)}),
        ("single_tone", {ch: [100 + 100 * ch] for ch in range(N_CH)}),
        ("sparse_multitone", {ch: [50 + ch * 10 + 115 * k for k in range(8)] for ch in range(N_CH)}),
        ("comb_1000", {ch: list(range(N_SLOTS)) for ch in range(N_CH)}),
    ]


def synthesize_multitone_words(
    slots: List[int],
    *,
    peak_amp: int = 24000,
    phase_seed: int = 0,
) -> Tuple[List[int], Dict[str, Any]]:
    """Synthesize 16,384-sample complex waveform via IFFT with Schroeder quadratic phases."""
    if not slots:
        return [0] * N_DAC_SAMPLES, {"n_tones": 0, "peak_iq": 0, "rms_iq": 0.0, "crest_factor": 0.0}

    spec = np.zeros(N_DAC_SAMPLES, dtype=np.complex128)
    m_tot = len(slots)
    for m, s in enumerate(slots):
        k = slot_to_dac_bin(s)
        phi = math.pi * (m * m) / float(max(1, m_tot)) + 0.137 * phase_seed * (m + 1)
        spec[k % N_DAC_SAMPLES] += np.exp(1j * phi)

    x = np.fft.ifft(spec) * N_DAC_SAMPLES
    max_comp = max(float(np.max(np.abs(x.real))), float(np.max(np.abs(x.imag))))
    scale = (peak_amp / max_comp) if max_comp > 0.0 else 0.0
    xs = x * scale
    iv = np.clip(np.rint(xs.real).astype(np.int64), -32767, 32767) & 0xFFFF
    qv = np.clip(np.rint(xs.imag).astype(np.int64), -32767, 32767) & 0xFFFF
    words = ((qv << 16) | iv).astype(np.uint32).tolist()
    rms = float(np.sqrt(np.mean(np.abs(xs) ** 2)))
    peak_abs = float(np.max(np.abs(xs)))
    meta = {
        "n_tones": m_tot,
        "peak_iq": round(max_comp * scale, 2),
        "rms_iq": round(rms, 2),
        "crest_factor": round(peak_abs / rms, 3) if rms > 0 else 0.0,
        "per_tone_dac_amp": round(scale, 3),
    }
    return words, meta


def load_slice_iq(slice_path: Path, max_ts: int = 4096) -> Dict[int, np.ndarray]:
    """Load raw ICD frames from slice_path -> {ch: int32 array shape (T, 1000, 2)}."""
    raw = slice_path.read_bytes()
    n_frames = len(raw) // FRAME_BYTES
    per_ch_frames: Dict[int, List[np.ndarray]] = {ch: [] for ch in range(N_CH)}
    for i in range(n_frames):
        off = i * FRAME_BYTES
        _w4, _w5, w6 = struct.unpack_from("<III", raw, off + 16)
        ch = (w6 >> 16) & 0xF
        if 0 <= ch < N_CH and len(per_ch_frames[ch]) < max_ts:
            iq = np.frombuffer(raw, dtype="<i4", count=2000, offset=off + 32).reshape(N_SLOTS, 2)
            per_ch_frames[ch].append(iq)
    out: Dict[int, np.ndarray] = {}
    for ch in range(N_CH):
        if per_ch_frames[ch]:
            out[ch] = np.stack(per_ch_frames[ch], axis=0)
    return out


def welch_nsd_batch(
    z: np.ndarray,
    *,
    fs_hz: float = FS_TOD_HZ,
    nperseg: int = 1024,
    fmin_hz: float = 100.0,
    fmax_hz: float = 4000.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute white-region Welch PSD (LSB^2/Hz) for complex array z shape (T, M)."""
    t_len, m_slots = z.shape
    if t_len < nperseg:
        nperseg = 1 << int(math.floor(math.log2(max(16, t_len))))
    step = max(1, nperseg // 2)
    win = np.hanning(nperseg).astype(np.float64)
    win_norm = float(np.sum(win ** 2)) * fs_hz

    mean_z = np.mean(z, axis=0)
    carrier_mag = np.abs(mean_z)
    dz = z - mean_z[None, :]

    acc = np.zeros((nperseg, m_slots), dtype=np.float64)
    n_seg = 0
    for start in range(0, t_len - nperseg + 1, step):
        seg = dz[start : start + nperseg, :] * win[:, None]
        fft_seg = np.fft.fft(seg, axis=0)
        acc += (fft_seg.real ** 2 + fft_seg.imag ** 2)
        n_seg += 1
    psd_two_sided = acc / (max(1, n_seg) * win_norm)
    freqs = np.fft.fftfreq(nperseg, d=1.0 / fs_hz)
    mask = (np.abs(freqs) >= fmin_hz) & (np.abs(freqs) <= fmax_hz)
    if not np.any(mask):
        mask = np.ones_like(freqs, dtype=bool)
    mean_psd_complex = np.mean(psd_two_sided[mask, :], axis=0)
    return mean_psd_complex, carrier_mag


def pct_triplet(vals: np.ndarray) -> Dict[str, float]:
    if vals.size == 0:
        return {"p10": 0.0, "p50": 0.0, "p90": 0.0, "min": 0.0, "max": 0.0}
    p10, p50, p90 = np.percentile(vals, [10, 50, 90])
    return {
        "p10": round(float(p10), 2),
        "p50": round(float(p50), 2),
        "p90": round(float(p90), 2),
        "min": round(float(np.min(vals)), 2),
        "max": round(float(np.max(vals)), 2),
    }


def analyze_mode(
    mode_name: str,
    iq_map: Dict[int, np.ndarray],
    active_slots_by_ch: Dict[int, List[int]],
    dark_rms_by_ch: Optional[Dict[int, np.ndarray]] = None,
) -> Tuple[Dict[str, Any], Dict[int, np.ndarray]]:
    res: Dict[str, Any] = {
        "mode": mode_name,
        "welch_method": {
            "fs_tod_hz": FS_TOD_HZ,
            "window": "hann",
            "nperseg": 1024,
            "overlap_pct": 50,
            "band_hz": [100.0, 4000.0],
            "formula_complex_dbc_hz": "10*log10(S_complex(f) / |mean(z)|^2)",
            "formula_ssb_dbc_hz": "10*log10(0.5 * S_complex(f) / |mean(z)|^2)",
            "note": "Raw measured TOD noise spectral density; zero theoretical extrapolation applied.",
        },
        "channels": {},
    }

    dark_rms_out: Dict[int, np.ndarray] = {}
    all_hit = 0
    all_active = 0
    all_clip = 0
    all_snr_db: List[float] = []
    all_ssb_dbc_hz: List[float] = []
    all_channels_present = True

    for ch in range(N_CH):
        if ch not in iq_map:
            all_channels_present = False
            res["channels"][str(ch)] = {"present": False}
            continue
        arr = iq_map[ch]
        t_len = arr.shape[0]
        clip_cnt = int(np.sum((np.abs(arr[:, :, 0]) >= CLIP_THRESH) | (np.abs(arr[:, :, 1]) >= CLIP_THRESH)))
        all_clip += clip_cnt
        z = arr[:, :, 0].astype(np.float64) + 1j * arr[:, :, 1].astype(np.float64)
        mag_rms = np.sqrt(np.mean(z.real ** 2 + z.imag ** 2, axis=0))
        psd_c, carrier_mag = welch_nsd_batch(z)
        nsd_lsb_rthz = np.sqrt(np.maximum(psd_c, 1e-30))

        slots = active_slots_by_ch[ch]
        ch_info: Dict[str, Any] = {
            "present": True,
            "timestamps_analyzed": int(t_len),
            "active_tones_configured": len(slots),
            "clip_samples": clip_cnt,
            "all_slots_mag_rms": pct_triplet(mag_rms),
            "all_slots_nsd_lsb_per_rthz": pct_triplet(nsd_lsb_rthz),
        }

        if mode_name == "dark_noise":
            dark_rms_out[ch] = mag_rms
            top3 = np.argsort(mag_rms)[::-1][:3]
            ch_info["top3_spurs"] = [
                {"slot": int(s), "rf_mhz": slot_to_rf_mhz(int(s)), "mag_rms": round(float(mag_rms[s]), 2)}
                for s in top3
            ]
        else:
            idx = np.array(slots, dtype=np.int64)
            active_mags = carrier_mag[idx]
            active_psd = psd_c[idx]
            bg_mask = np.ones(N_SLOTS, dtype=bool)
            bg_mask[idx] = False
            bg_mags = mag_rms[bg_mask] if np.any(bg_mask) else np.array([], dtype=np.float64)

            if dark_rms_by_ch is not None and ch in dark_rms_by_ch:
                ref_noise = np.maximum(dark_rms_by_ch[ch][idx], 1.0)
            else:
                ref_noise = np.full(len(idx), max(float(np.median(bg_mags)) if bg_mags.size else 600.0, 1.0))

            snr_db = 20.0 * np.log10(np.maximum(active_mags, 1.0) / ref_noise)
            complex_dbc_hz = 10.0 * np.log10(np.maximum(active_psd, 1e-30) / np.maximum(active_mags ** 2, 1.0))
            ssb_dbc_hz = complex_dbc_hz - 3.0103

            hits = snr_db >= 12.0
            n_hit = int(np.sum(hits))
            all_hit += n_hit
            all_active += len(slots)
            all_snr_db.extend(snr_db.tolist())
            all_ssb_dbc_hz.extend(ssb_dbc_hz.tolist())

            failed_slots = [int(slots[i]) for i in range(len(slots)) if not hits[i]]
            ch_info["tones_hit_ge12db"] = n_hit
            ch_info["hit_rate_pct"] = round(100.0 * n_hit / max(1, len(slots)), 3)
            ch_info["failed_slots_count"] = len(failed_slots)
            ch_info["failed_slots"] = failed_slots
            ch_info["active_tone_mag"] = pct_triplet(active_mags)
            ch_info["active_tone_snr_vs_dark_db"] = pct_triplet(snr_db)
            ch_info["raw_complex_nsd_dbc_hz"] = pct_triplet(complex_dbc_hz)
            ch_info["raw_ssb_nsd_dbc_hz"] = pct_triplet(ssb_dbc_hz)
            if bg_mags.size > 0:
                ch_info["inactive_bg_mag_rms"] = pct_triplet(bg_mags)

            if mode_name == "single_tone":
                s0 = slots[0]
                m0 = 999 - s0
                own = float(carrier_mag[s0])
                mir = float(mag_rms[m0])
                ch_info["tone_slot"] = s0
                ch_info["tone_rf_mhz"] = slot_to_rf_mhz(s0)
                ch_info["mirror_slot"] = m0
                ch_info["mirror_rf_mhz"] = slot_to_rf_mhz(m0)
                ch_info["mirror_mag"] = round(mir, 2)
                ch_info["mirror_ratio_db"] = round(20.0 * math.log10(max(mir, 1e-6) / max(own, 1e-6)), 2)
                xtalk = {}
                for other_ch in range(N_CH):
                    if other_ch == ch:
                        continue
                    oslot = active_slots_by_ch[other_ch][0]
                    xtalk[str(other_ch)] = round(20.0 * math.log10(max(float(mag_rms[oslot]), 1e-6) / max(own, 1e-6)), 2)
                ch_info["xtalk_db"] = xtalk
                ch_info["worst_xtalk_db"] = max(xtalk.values())

        res["channels"][str(ch)] = ch_info

    # Mode-specific RF acceptance
    if mode_name == "dark_noise":
        rf_ok = all_channels_present and (all_clip == 0) and all(
            res["channels"][str(c)]["all_slots_mag_rms"]["p50"] > 0.0 for c in range(N_CH)
        )
    elif mode_name in ("single_tone", "sparse_multitone"):
        rf_ok = all_channels_present and (all_clip == 0) and (all_hit == all_active) and (all_active > 0)
    else:
        # comb_1000: all 8 channels present, zero clips, >= 80% global hit rate, full failed_slots retained
        rf_ok = all_channels_present and (all_clip == 0) and (all_active > 0) and (100.0 * all_hit / all_active >= 80.0)

    res["overall"] = {
        "all_channels_present": all_channels_present,
        "rf_mode_acceptance_ok": rf_ok,
        "total_clip_samples": all_clip,
        "total_active_tones": all_active,
        "total_tones_hit_ge12db": all_hit,
        "overall_hit_rate_pct": round(100.0 * all_hit / all_active, 3) if all_active > 0 else None,
        "overall_snr_vs_dark_db": pct_triplet(np.array(all_snr_db, dtype=np.float64)) if all_snr_db else None,
        "overall_raw_ssb_nsd_dbc_hz": pct_triplet(np.array(all_ssb_dbc_hz, dtype=np.float64)) if all_ssb_dbc_hz else None,
    }
    return res, dark_rms_out


def verify_mode_transport_and_drain(
    summary: Dict[str, Any],
    *,
    expected_frames: int,
    expected_end_sample_idx: int,
    require_slices: bool = True,
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Strict transport, bounded-window, conservation, slice-hash, and DAC-zero check."""
    errors: List[str] = []
    checks = summary.get("checks") or {}
    recon = summary.get("reconciliation_evidence") or {}
    stop_src = recon.get("stop_source_evidence") or {}
    drain = recon.get("drain_evidence") or {}
    resid = recon.get("residual_evidence") or {}
    ku5p = (summary.get("ku5p_after") or {}).get("ku5p") or {}
    wvt = summary.get("window_vs_tail_drops") or {}
    ver = (summary.get("supervisor_summary") or {}).get("verifier_summary") or {}

    expected_limit_hex = f"0x{0x80000000 | expected_end_sample_idx:08x}"
    stop_limit_hex = (stop_src.get("stop_regs") or {}).get("0x50")
    t510_tx = stop_src.get("t510_tx_packets")
    t510_drop = stop_src.get("t510_fifo_drops")
    br_in = resid.get("ku5p_bridge_in", ku5p.get("bridge_in"))
    br_out = resid.get("ku5p_bridge_out", ku5p.get("bridge_out"))
    br_drop = resid.get("ku5p_bridge_drop", ku5p.get("bridge_drop"))
    br_res = resid.get("bridge_inflight_residual")
    frames_good = wvt.get("frames_good", ver.get("frames_good"))
    dac_zeroed = bool(stop_src.get("stop_dac_ctrl_zeroed"))

    if summary.get("status") != "PASS":
        errors.append(f"capture_status={summary.get('status')}:failed={summary.get('failed_checks')}")
    if checks.get("source_window_verified") is not True:
        errors.append("source_window_verified_false")
    if stop_limit_hex != expected_limit_hex:
        errors.append(f"stop_window_limit_mismatch:got={stop_limit_hex}:exp={expected_limit_hex}")
    if checks.get("ku5p_after_ok") is not True:
        errors.append("ku5p_after_ok_false")
    if checks.get("stop_drain_verified") is not True:
        errors.append("stop_drain_verified_false")
    if not dac_zeroed:
        errors.append("stop_dac_ctrl_not_zeroed")
    if require_slices and checks.get("slices_verified") is not True:
        errors.append("slices_verified_false")
    if not (t510_tx == expected_frames == br_in == br_out == frames_good):
        errors.append(
            f"conservation_mismatch:exp={expected_frames}:t510={t510_tx}:br_in={br_in}:br_out={br_out}:host={frames_good}"
        )
    if t510_drop != 0 or br_drop != 0 or br_res != 0:
        errors.append(f"nonzero_drop_or_residual:t510_drop={t510_drop}:br_drop={br_drop}:res={br_res}")
    if ver.get("first_sample_idx") != 0 or ver.get("last_sample_idx") != expected_end_sample_idx:
        errors.append(
            f"sample_idx_bounds_mismatch:first={ver.get('first_sample_idx')}:last={ver.get('last_sample_idx')}:exp_end={expected_end_sample_idx}"
        )
    rx_diag = stop_src.get("t510_rx_diag") or {}
    if isinstance(rx_diag.get("rx_fec_uncorr"), int) and rx_diag["rx_fec_uncorr"] != 0:
        errors.append(f"t510_rx_fec_uncorr={rx_diag['rx_fec_uncorr']}")
    if isinstance(ku5p.get("fec_uncorr"), int) and ku5p["fec_uncorr"] != 0:
        errors.append(f"ku5p_fec_uncorr={ku5p['fec_uncorr']}")

    audit = {
        "expected_frames": expected_frames,
        "expected_window_limit_hex": expected_limit_hex,
        "stop_window_limit_hex": stop_limit_hex,
        "t510_tx_packets": t510_tx,
        "t510_fifo_drops": t510_drop,
        "ku5p_bridge_in": br_in,
        "ku5p_bridge_out": br_out,
        "ku5p_bridge_drop": br_drop,
        "ku5p_inflight_residual": br_res,
        "host_frames_good": frames_good,
        "first_sample_idx": ver.get("first_sample_idx"),
        "last_sample_idx": ver.get("last_sample_idx"),
        "stop_dac_ctrl_zeroed": dac_zeroed,
        "slices_verified": checks.get("slices_verified"),
        "source_window_verified": checks.get("source_window_verified"),
        "ku5p_after_ok": checks.get("ku5p_after_ok"),
        "stop_drain_verified": checks.get("stop_drain_verified"),
        "drain_stabilized": drain.get("drain_stabilized"),
    }
    return (len(errors) == 0), errors, audit


def run_rf_char_suite(
    *,
    out_dir: Path,
    reader_bin: Path,
    verifier_bin: Path,
    epoch_base: int = 420,
    duration_s: float = 2.0,
    slice_sec: float = 0.5,
    expected_t510_version: int = mc.T510_VERSION_CMAC_DIAG,
    gt_rx_lpm: bool = True,
    live_authorized: bool = False,
    dry_run: bool = False,
    dev_path: str = "/dev/xdma0_c2h_0",
    ku5p_check_py: Optional[Path] = None,
    ku5p_reset_tcl: Optional[str] = None,
    min_vccint_v: float = mc.FORMAL_A3_MIN_VCCINT_V,
    max_temp_c: float = mc.FORMAL_A3_MAX_TEMP_C,
    monitor_interval_s: float = 1.5,
    pause_between_modes_s: float = 3.0,
    modes_spec: Optional[List[Tuple[str, Dict[int, List[int]]]]] = None,
    adapter_factory: Optional[Callable[[str, int, Dict[int, List[int]], int], mc.MultiChLiveBoardAdapter]] = None,
    reader_extra_args_factory: Optional[Callable[[str, int, Dict[int, List[int]]], List[str]]] = None,
    state_dir: Optional[Path] = None,
    numa_node: Optional[int] = 1,
    verifier_cpus: Optional[str] = "28,30",
    drain_poll_timeout_s: float = 100.0,
    drain_poll_interval_s: float = mc.KU5P_WINDOW_PERIOD_S,
) -> Dict[str, Any]:
    """Execute all 4 Stage A3 RF modes with strict bounded-window & conservation checks."""
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    eff_modes = modes_spec if modes_spec is not None else build_default_modes_spec()
    exp_ts = max(1, int(round(duration_s * FS_TOD_HZ)))
    exp_last_sidx = exp_ts - 1
    expected_frames = exp_ts * N_CH
    eff_ku5p_check = ku5p_check_py if ku5p_check_py is not None else mc.DEFAULT_KU5P_CHECK_PY
    eff_ku5p_tcl = ku5p_reset_tcl if ku5p_reset_tcl is not None else str(mc.DEFAULT_KU5P_RESET_TCL)

    full_report: Dict[str, Any] = {
        "utc_started": datetime.now(timezone.utc).isoformat(),
        "scope": "OFFLINE_RF_CHAR_SELF_TEST" if dry_run else "BOARD_RF_CHARACTERIZATION_8T8R",
        "detector_status": "DETECTOR NOT VERIFIED (physical DAC-to-ADC RF loopback only)",
        "t510_version": hex(expected_t510_version),
        "gt_rx_mode": "LPM" if gt_rx_lpm else "DFE",
        "adc_dsa_reg": "0x3B (0 dB)",
        "dac_vop_note": "RFDC default (~20 mA; VOP update bit not toggled)",
        "duration_s_per_mode": duration_s,
        "slice_sec_per_mode": slice_sec,
        "expected_frames_per_mode": expected_frames,
        "expected_sample_idx_range": [0, exp_last_sidx],
        "on_chip_sysmon_guard": {"min_vccint_v": min_vccint_v, "max_temp_c": max_temp_c},
        "modes": {},
    }

    dark_rms_ref: Optional[Dict[int, np.ndarray]] = None
    all_transport_ok = True
    all_rf_ok = True

    for m_idx, (mode_name, slots_map) in enumerate(eff_modes):
        epoch = epoch_base + m_idx
        mode_dir = out_root / f"mode_{m_idx + 1}_{mode_name}"
        mode_dir.mkdir(parents=True, exist_ok=True)

        dac_waveforms: Dict[int, List[int]] = {}
        wf_meta: Dict[str, Any] = {}
        for ch in range(N_CH):
            words, meta = synthesize_multitone_words(slots_map[ch], peak_amp=24000, phase_seed=ch + 1)
            dac_waveforms[ch] = words
            wf_meta[str(ch)] = meta

        if adapter_factory is not None:
            adapter = adapter_factory(mode_name, epoch, dac_waveforms, exp_last_sidx)
        else:
            adapter = mc.MultiChLiveBoardAdapter(
                n_ch=N_CH,
                physical_dac_banks=8,
                rf_loopback_comb=True,
                dac_waveforms=dac_waveforms,
                expected_t510_version=expected_t510_version,
                gt_rx_lpm=gt_rx_lpm,
                ku5p_reset_tcl=eff_ku5p_tcl,
                expected_ku5p_usr_access=mc.DEFAULT_KU5P_USR_ACCESS,
                min_vccint_v=min_vccint_v,
                max_temp_c=max_temp_c,
            )

        if reader_extra_args_factory is not None:
            reader_extra = reader_extra_args_factory(mode_name, epoch, slots_map)
        else:
            reader_extra = [
                "--reader-cpu", "24",
                "--writer-cpu", "26",
                "--watchdog-thread",
                "--mlock",
            ]

        print(f"=== RUNNING MODE {m_idx + 1}/{len(eff_modes)}: {mode_name} (epoch={epoch}, {duration_s}s, exp={expected_frames}) ===", flush=True)
        summary = mc.run_sync_multich(
            tag=f"rfchar-{mode_name}-e{epoch}",
            n_ch=N_CH,
            out_dir=mode_dir,
            dev_path=dev_path,
            reader_bin=Path(reader_bin),
            verifier_bin=Path(verifier_bin),
            epoch=epoch,
            duration_s=duration_s,
            dry_run=dry_run,
            live_authorized=live_authorized,
            state_dir=(state_dir / f"mode_{m_idx + 1}_{mode_name}") if state_dir is not None else None,
            adapter=adapter,
            ku5p_check_py=eff_ku5p_check,
            require_ku5p_check=True,
            monitor_interval_s=monitor_interval_s,
            verifier_cpus=verifier_cpus,
            numa_node=numa_node,
            reader_extra_args=reader_extra,
            slice_sec=slice_sec,
            expected_start_sample_idx=0,
            expected_end_sample_idx=exp_last_sidx,
            physical_dac_banks=8,
            formal_a3=False,
            enforce_source_window=True,
            min_vccint_v=min_vccint_v,
            max_temp_c=max_temp_c,
            allow_tail_frames=0,
            allow_tail_drops=0,
            max_inflight_residual=0,
            auto_tail_drops=False,
            rf_loopback_comb=True,
            drain_poll_timeout_s=drain_poll_timeout_s,
            drain_poll_interval_s=drain_poll_interval_s,
        )

        tr_ok, tr_errs, tr_audit = verify_mode_transport_and_drain(
            summary,
            expected_frames=expected_frames,
            expected_end_sample_idx=exp_last_sidx,
            require_slices=(slice_sec > 0.0),
        )
        if not tr_ok:
            all_transport_ok = False

        start_bin = mode_dir / "slices" / "start.bin"
        rf_analysis = None
        if start_bin.is_file():
            iq_map = load_slice_iq(start_bin, max_ts=min(4096, exp_ts))
            rf_analysis, dark_out = analyze_mode(mode_name, iq_map, slots_map, dark_rms_by_ch=dark_rms_ref)
            if mode_name == "dark_noise":
                dark_rms_ref = dark_out
        rf_ok = bool((rf_analysis or {}).get("overall", {}).get("rf_mode_acceptance_ok"))
        if not rf_ok:
            all_rf_ok = False

        stop_src = (summary.get("reconciliation_evidence") or {}).get("stop_source_evidence") or {}
        ku5p_after = (summary.get("ku5p_after") or {}).get("ku5p") or {}
        mode_pass = tr_ok and rf_ok
        full_report["modes"][mode_name] = {
            "epoch": epoch,
            "mode_status": "PASS" if mode_pass else "FAIL",
            "transport_ok": tr_ok,
            "transport_errors": tr_errs,
            "transport_audit": tr_audit,
            "rf_ok": rf_ok,
            "capture_status": summary.get("status"),
            "failed_checks": summary.get("failed_checks"),
            "abort_reasons": summary.get("abort_reasons"),
            "ku5p_fec_corr": ku5p_after.get("fec_corr"),
            "ku5p_fec_uncorr": ku5p_after.get("fec_uncorr"),
            "t510_rx_diag": stop_src.get("t510_rx_diag"),
            "slices_evidence": summary.get("slices_evidence"),
            "sysmon": summary.get("sysmon_summary"),
            "waveform_meta": wf_meta,
            "rf_analysis": rf_analysis,
        }
        print(
            f"MODE {mode_name}: status={'PASS' if mode_pass else 'FAIL'} "
            f"transport_ok={tr_ok} rf_ok={rf_ok} tr_errs={tr_errs} "
            f"sysmon_max={((summary.get('sysmon_summary') or {}).get('max_temp_c'))}C "
            f"overall={json.dumps((rf_analysis or {}).get('overall'))}",
            flush=True,
        )
        if pause_between_modes_s > 0.0 and (m_idx + 1) < len(eff_modes):
            time.sleep(pause_between_modes_s)

    full_report["utc_finished"] = datetime.now(timezone.utc).isoformat()
    full_report["all_transport_pass"] = all_transport_ok
    full_report["all_rf_pass"] = all_rf_ok
    full_report["all_captures_pass"] = all_transport_ok and all_rf_ok
    out_json = out_root / "a3_rf_char_summary.json"
    out_json.write_text(json.dumps(full_report, indent=2), encoding="utf-8")
    print(f"WRITTEN: {out_json}", flush=True)
    return full_report


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage A3 8-channel physical RF loopback characterization")
    ap.add_argument("--out-dir", required=True, help="Output directory under /home/dingjl/apertureforge/build/")
    ap.add_argument("--reader-bin", required=True)
    ap.add_argument("--verifier-bin", required=True)
    ap.add_argument("--epoch-base", type=int, default=420)
    ap.add_argument("--duration-s", type=float, default=2.0)
    ap.add_argument("--slice-sec", type=float, default=0.5)
    ap.add_argument("--expected-t510-version", default="0xaf510008")
    ap.add_argument("--gt-rx-lpm", action="store_true")
    ap.add_argument("--min-vccint-v", type=float, default=mc.FORMAL_A3_MIN_VCCINT_V)
    ap.add_argument("--max-temp-c", type=float, default=mc.FORMAL_A3_MAX_TEMP_C)
    ap.add_argument("--live-authorized", action="store_true")
    args = ap.parse_args()

    if not args.live_authorized:
        print(json.dumps({"status": "FAIL", "reason": "missing_live_authorized"}))
        return 1

    rep = run_rf_char_suite(
        out_dir=Path(args.out_dir),
        reader_bin=Path(args.reader_bin),
        verifier_bin=Path(args.verifier_bin),
        epoch_base=args.epoch_base,
        duration_s=args.duration_s,
        slice_sec=args.slice_sec,
        expected_t510_version=int(args.expected_t510_version, 0),
        gt_rx_lpm=args.gt_rx_lpm,
        live_authorized=True,
        min_vccint_v=args.min_vccint_v,
        max_temp_c=args.max_temp_c,
    )
    return 0 if rep.get("all_captures_pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
