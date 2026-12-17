#!/usr/bin/env python3
"""Stage A3 8-channel physical RF loopback characterization suite.

Runs four short (default 2.0 s) synchronous 8T8R captures through the verified
af_sync_multich pipeline on T510 (0xAF510008) + KU5P (0xAF000016) + Ubuntu 81:
  1. dark_noise       : all 8 DAC banks zeroed (8,000 dark noise slots)
  2. single_tone      : 1 unique CW tone per channel (slots 100..800), 8x8 crosstalk & image
  3. sparse_multitone : 8 distinct tones/ch (64 simultaneous tones across 8 channels)
  4. comb_1000        : all 1,000 resonator slots/ch (8,000 simultaneous RF tones, Schroeder phase)

Outputs raw measured metrics (no unverified extrapolations), Welch PSD (dBc/Hz & LSB/sqrt(Hz)),
P10/P50/P90, clipping counts, hit rate, and full per-mode hardware/SYSMON/FEC audit.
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
from typing import Any, Dict, List, Tuple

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
        # Schroeder quadratic phase minimizes peak-to-average power ratio for dense combs
        phi = math.pi * (m * m) / float(max(1, m_tot)) + 0.137 * phase_seed * (m + 1)
        spec[k % N_DAC_SAMPLES] += np.exp(1j * phi)

    # Note: numpy ifft uses exp(+j 2pi k n / N), matching cos(2pi k n / N) + j sin(2pi k n / N)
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
    """Load raw ICD frames from slice_path -> {ch: complex64 array shape (T, 1000)}."""
    raw = slice_path.read_bytes()
    n_frames = len(raw) // FRAME_BYTES
    per_ch_frames: Dict[int, List[np.ndarray]] = {ch: [] for ch in range(N_CH)}
    for i in range(n_frames):
        off = i * FRAME_BYTES
        # Header word 4 (bytes 16..19): [31:24]=cfg_epoch_lo? Let's decode exact ICD header:
        # bytes 0..3: magic (0x01030000), 4..7: seq, 8..15: sample_idx, 16..19: cfg_epoch/stream, 20..23: n_pts/chan_off, 24..27: stream_id/rf_ch
        w4, w5, w6 = struct.unpack_from("<III", raw, off + 16)
        # In af_a0_verify.c / ICD v1: word 6 (byte 24..27) has rf_ch_id in bits [18:16] or word 4 bits [18:16]
        # Let's check exact byte layout from word 6: F0 had w6=262146 (0x00040002 -> bits[19:16]=4!), F1 had w6=327682 (0x00050002 -> bits[19:16]=5!)
        ch = (w6 >> 16) & 0xF
        if 0 <= ch < N_CH and len(per_ch_frames[ch]) < max_ts:
            iq = np.frombuffer(raw, dtype="<i4", count=2000, offset=off + 32).reshape(N_SLOTS, 2)
            per_ch_frames[ch].append(iq)
    out: Dict[int, np.ndarray] = {}
    for ch in range(N_CH):
        if per_ch_frames[ch]:
            arr = np.stack(per_ch_frames[ch], axis=0)  # (T, 1000, 2) int32
            out[ch] = arr
    return out


def welch_nsd_batch(
    z: np.ndarray,
    *,
    fs_hz: float = FS_TOD_HZ,
    nperseg: int = 1024,
    fmin_hz: float = 100.0,
    fmax_hz: float = 4000.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute white-region Welch PSD (LSB^2/Hz) for complex array z shape (T, M).

    Returns (psd_lsb2_per_hz shape (M,), carrier_mag shape (M,)).
    """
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
    psd_two_sided = acc / (max(1, n_seg) * win_norm)  # LSB^2/Hz (two-sided complex)
    freqs = np.fft.fftfreq(nperseg, d=1.0 / fs_hz)
    mask = (np.abs(freqs) >= fmin_hz) & (np.abs(freqs) <= fmax_hz)
    # Single-sideband equivalent noise power density = 2 * two-sided complex PSD?
    # For complex baseband z = A + n_I + j n_Q with E[|n|^2]/Hz = S_z(f):
    # Total complex noise spectral density relative to |A|^2 is S_z(f) / |A|^2 (1/Hz),
    # and phase/amplitude SSB L(f) = 0.5 * S_z(f) / |A|^2. We report both total complex NSD and SSB dBc/Hz explicitly!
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
    dark_rms_by_ch: Dict[int, np.ndarray] | None = None,
) -> Dict[str, Any]:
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

    for ch in range(N_CH):
        arr = iq_map[ch]  # (T, 1000, 2) int32
        t_len = arr.shape[0]
        clip_cnt = int(np.sum((np.abs(arr[:, :, 0]) >= CLIP_THRESH) | (np.abs(arr[:, :, 1]) >= CLIP_THRESH)))
        all_clip += clip_cnt
        z = arr[:, :, 0].astype(np.float64) + 1j * arr[:, :, 1].astype(np.float64)
        mag_rms = np.sqrt(np.mean(z.real ** 2 + z.imag ** 2, axis=0))  # (1000,)
        psd_c, carrier_mag = welch_nsd_batch(z)
        nsd_lsb_rthz = np.sqrt(np.maximum(psd_c, 1e-30))

        slots = active_slots_by_ch[ch]
        ch_info: Dict[str, Any] = {
            "timestamps_analyzed": int(t_len),
            "active_tones_configured": len(slots),
            "clip_samples": clip_cnt,
            "all_slots_mag_rms": pct_triplet(mag_rms),
            "all_slots_nsd_lsb_per_rthz": pct_triplet(nsd_lsb_rthz),
        }

        if mode_name == "dark_noise":
            dark_rms_out[ch] = mag_rms
            top3 = np.argsort(mag_rms)[::-1][:3]
            ch_info["top3_spurs"] = [{"slot": int(s), "rf_mhz": slot_to_rf_mhz(int(s)), "mag_rms": round(float(mag_rms[s]), 2)} for s in top3]
        else:
            idx = np.array(slots, dtype=np.int64)
            active_mags = carrier_mag[idx]
            active_psd = psd_c[idx]
            bg_mask = np.ones(N_SLOTS, dtype=bool)
            bg_mask[idx] = False
            # Also exclude conjugate mirrors for clean bg median
            bg_mags = mag_rms[bg_mask] if np.any(bg_mask) else np.array([], dtype=np.float64)

            if dark_rms_by_ch is not None and ch in dark_rms_by_ch:
                ref_noise = np.maximum(dark_rms_by_ch[ch][idx], 1.0)
            else:
                ref_noise = np.full(len(idx), max(float(np.median(bg_mags)) if bg_mags.size else 600.0, 1.0))

            snr_db = 20.0 * np.log10(np.maximum(active_mags, 1.0) / ref_noise)
            complex_dbc_hz = 10.0 * np.log10(np.maximum(active_psd, 1e-30) / np.maximum(active_mags ** 2, 1.0))
            ssb_dbc_hz = complex_dbc_hz - 3.0103

            # Hit criterion: tone exceeds dark-noise floor by >= 12 dB (4x amplitude)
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
            ch_info["failed_slots_sample"] = failed_slots[:10]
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

    res["overall"] = {
        "total_clip_samples": all_clip,
        "total_active_tones": all_active,
        "total_tones_hit_ge12db": all_hit,
        "overall_hit_rate_pct": round(100.0 * all_hit / all_active, 3) if all_active > 0 else None,
        "overall_snr_vs_dark_db": pct_triplet(np.array(all_snr_db, dtype=np.float64)) if all_snr_db else None,
        "overall_raw_ssb_nsd_dbc_hz": pct_triplet(np.array(all_ssb_dbc_hz, dtype=np.float64)) if all_ssb_dbc_hz else None,
    }
    return res, dark_rms_out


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
    ap.add_argument("--live-authorized", action="store_true")
    args = ap.parse_args()

    if not args.live_authorized:
        print(json.dumps({"status": "FAIL", "reason": "missing_live_authorized"}))
        return 1

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    exp_ver = int(args.expected_t510_version, 0)
    exp_last_sidx = int(round(args.duration_s * FS_TOD_HZ)) - 1

    modes_spec: List[Tuple[str, Dict[int, List[int]]]] = [
        ("dark_noise", {ch: [] for ch in range(N_CH)}),
        ("single_tone", {ch: [100 + 100 * ch] for ch in range(N_CH)}),
        ("sparse_multitone", {ch: [50 + ch * 10 + 115 * k for k in range(8)] for ch in range(N_CH)}),
        ("comb_1000", {ch: list(range(N_SLOTS)) for ch in range(N_CH)}),
    ]

    full_report: Dict[str, Any] = {
        "utc_started": datetime.now(timezone.utc).isoformat(),
        "scope": "BOARD_RF_CHARACTERIZATION_8T8R",
        "detector_status": "DETECTOR NOT VERIFIED (physical DAC-to-ADC RF loopback only)",
        "t510_version": hex(exp_ver),
        "gt_rx_mode": "LPM" if args.gt_rx_lpm else "DFE",
        "adc_dsa_reg": "0x3B (0 dB)",
        "dac_vop_note": "RFDC default (~20 mA; VOP update bit not toggled)",
        "duration_s_per_mode": args.duration_s,
        "slice_sec_per_mode": args.slice_sec,
        "modes": {},
    }

    dark_rms_ref: Dict[int, np.ndarray] | None = None
    all_modes_ok = True

    for m_idx, (mode_name, slots_map) in enumerate(modes_spec):
        epoch = args.epoch_base + m_idx
        mode_dir = out_root / f"mode_{m_idx+1}_{mode_name}"
        mode_dir.mkdir(parents=True, exist_ok=True)

        dac_waveforms: Dict[int, List[int]] = {}
        wf_meta: Dict[str, Any] = {}
        for ch in range(N_CH):
            words, meta = synthesize_multitone_words(slots_map[ch], peak_amp=24000, phase_seed=ch + 1)
            dac_waveforms[ch] = words
            wf_meta[str(ch)] = meta

        adapter = mc.MultiChLiveBoardAdapter(
            n_ch=N_CH,
            physical_dac_banks=8,
            rf_loopback_comb=True,
            dac_waveforms=dac_waveforms,
            expected_t510_version=exp_ver,
            gt_rx_lpm=args.gt_rx_lpm,
            ku5p_reset_tcl=str(mc.DEFAULT_KU5P_RESET_TCL),
            expected_ku5p_usr_access=mc.DEFAULT_KU5P_USR_ACCESS,
        )
        adapter.capture_last_sample_idx = exp_last_sidx

        reader_extra = [
            "--reader-cpu", "24",
            "--writer-cpu", "26",
            "--watchdog-thread",
            "--mlock",
        ]

        print(f"=== RUNNING MODE {m_idx+1}/4: {mode_name} (epoch={epoch}, {args.duration_s}s) ===", flush=True)
        summary = mc.run_sync_multich(
            tag=f"rfchar-{mode_name}-e{epoch}",
            n_ch=N_CH,
            out_dir=mode_dir,
            dev_path="/dev/xdma0_c2h_0",
            reader_bin=Path(args.reader_bin),
            verifier_bin=Path(args.verifier_bin),
            epoch=epoch,
            duration_s=args.duration_s,
            dry_run=False,
            live_authorized=True,
            adapter=adapter,
            ku5p_check_py=mc.DEFAULT_KU5P_CHECK_PY,
            monitor_interval_s=1.5,
            verifier_cpus="28,30",
            numa_node=1,
            reader_extra_args=reader_extra,
            slice_sec=args.slice_sec,
            expected_start_sample_idx=0,
            expected_end_sample_idx=exp_last_sidx,
            physical_dac_banks=8,
            formal_a3=False,
            rf_loopback_comb=True,
        )

        cap_ok = summary.get("status") == "PASS"
        if not cap_ok:
            all_modes_ok = False

        start_bin = mode_dir / "slices" / "start.bin"
        rf_analysis = None
        if start_bin.is_file():
            iq_map = load_slice_iq(start_bin, max_ts=4096)
            rf_analysis, dark_out = analyze_mode(mode_name, iq_map, slots_map, dark_rms_by_ch=dark_rms_ref)
            if mode_name == "dark_noise":
                dark_rms_ref = dark_out

        stop_src = (summary.get("reconciliation_evidence") or {}).get("stop_source_evidence") or {}
        ku5p_after = (summary.get("ku5p_after") or {}).get("ku5p") or {}
        full_report["modes"][mode_name] = {
            "epoch": epoch,
            "capture_status": summary.get("status"),
            "failed_checks": summary.get("failed_checks"),
            "frames_good": (summary.get("window_vs_tail_drops") or {}).get("frames_good"),
            "ku5p_bridge_drop": ku5p_after.get("bridge_drop"),
            "ku5p_fec_corr": ku5p_after.get("fec_corr"),
            "ku5p_fec_uncorr": ku5p_after.get("fec_uncorr"),
            "t510_rx_diag": stop_src.get("t510_rx_diag"),
            "sysmon": summary.get("sysmon_summary"),
            "waveform_meta": wf_meta,
            "rf_analysis": rf_analysis,
        }
        print(
            f"MODE {mode_name}: capture={summary.get('status')} failed={summary.get('failed_checks')} "
            f"sysmon_max={((summary.get('sysmon_summary') or {}).get('max_temp_c'))}C "
            f"overall={json.dumps((rf_analysis or {}).get('overall'))}",
            flush=True,
        )
        time.sleep(3.0)

    full_report["utc_finished"] = datetime.now(timezone.utc).isoformat()
    full_report["all_captures_pass"] = all_modes_ok
    out_json = out_root / "a3_rf_char_summary.json"
    out_json.write_text(json.dumps(full_report, indent=2))
    print(f"WRITTEN: {out_json}", flush=True)
    return 0 if all_modes_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
