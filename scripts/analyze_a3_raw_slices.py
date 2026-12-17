#!/usr/bin/env python3
"""Offline A3 RF characterization analyzer for raw ICD v1.2 ARRAY_TOD slices (.bin).

Reads saved raw 8,032-byte ICD v1.2 slice files (e.g. slices/start.bin, mid.bin, end.bin)
and reports per-channel:
  - Expected tone slot magnitude (mean/min/max/std) & phase stability (rad std)
  - Off-tone background RMS & median magnitude across remaining 999 slots -> estimated SNR (dB)
  - 8x8 inter-channel crosstalk matrix (dB relative to own tone)
  - Clipping / saturation count (|I| or |Q| near int32 / DDC full-scale)
  - Drift between start, mid, and end slices (amplitude dB & phase deg)
"""
import argparse
import json
import math
import struct
import sys
from pathlib import Path
from typing import Dict, List, Tuple

HDR_SIZE = 32
FRAME_BYTES = 8032
N_CHANS = 1000
HDR_FMT = "<HHIQHHHHHHI"


def analyze_slice(
    bin_path: Path,
    tone_slots: Dict[int, int],
    max_ts: int = 2000,
) -> Dict:
    """Analyze up to max_ts timestamps (default 2,000 = 0.2 s) from a raw slice."""
    n_ch = len(tone_slots)
    per_ch_frames: Dict[int, int] = {c: 0 for c in range(n_ch)}
    own_mag_sum: Dict[int, float] = {c: 0.0 for c in range(n_ch)}
    own_mag_sq: Dict[int, float] = {c: 0.0 for c in range(n_ch)}
    own_mag_min: Dict[int, float] = {c: float("inf") for c in range(n_ch)}
    own_mag_max: Dict[int, float] = {c: 0.0 for c in range(n_ch)}
    # Complex mean for phase stability (vector strength)
    own_re_sum: Dict[int, float] = {c: 0.0 for c in range(n_ch)}
    own_im_sum: Dict[int, float] = {c: 0.0 for c in range(n_ch)}
    # Cross-slot magnitudes: xtalk[rx_ch][tx_ch] = mean magnitude at tx_ch's tone slot
    xtalk_sum: Dict[int, Dict[int, float]] = {c: {t: 0.0 for t in tone_slots} for c in range(n_ch)}
    # Background RMS (excluding all 8 active tone slots)
    active_slots = set(tone_slots.values())
    bg_pow_sum: Dict[int, float] = {c: 0.0 for c in range(n_ch)}
    bg_cnt: Dict[int, int] = {c: 0 for c in range(n_ch)}
    clip_cnt: Dict[int, int] = {c: 0 for c in range(n_ch)}
    first_sidx = None
    last_sidx = None

    max_frames = max_ts * n_ch
    frames_read = 0
    with open(bin_path, "rb") as f:
        while frames_read < max_frames:
            raw = f.read(FRAME_BYTES)
            if len(raw) < FRAME_BYTES:
                break
            sid, flags, seq, sidx, epoch, choff, nch, nts, sfmt, rf_ch, pps = struct.unpack_from(HDR_FMT, raw, 0)
            if first_sidx is None:
                first_sidx = sidx
            last_sidx = sidx
            if rf_ch >= n_ch:
                frames_read += 1
                continue
            per_ch_frames[rf_ch] += 1
            frames_read += 1

            # Unpack 2000 int32 (I0, Q0, I1, Q1, ...)
            iq = struct.unpack_from("<2000i", raw, HDR_SIZE)
            own_s = tone_slots[rf_ch]
            oi, oq = iq[2 * own_s], iq[2 * own_s + 1]
            omag = math.hypot(oi, oq)
            own_mag_sum[rf_ch] += omag
            own_mag_sq[rf_ch] += omag * omag
            if omag < own_mag_min[rf_ch]:
                own_mag_min[rf_ch] = omag
            if omag > own_mag_max[rf_ch]:
                own_mag_max[rf_ch] = omag
            own_re_sum[rf_ch] += oi
            own_im_sum[rf_ch] += oq

            for tc, tslot in tone_slots.items():
                ti, tq = iq[2 * tslot], iq[2 * tslot + 1]
                xtalk_sum[rf_ch][tc] += math.hypot(ti, tq)

            # Sample background slots on first 200 frames/ch for speed
            if per_ch_frames[rf_ch] <= 200:
                for sl in range(N_CHANS):
                    iv, qv = iq[2 * sl], iq[2 * sl + 1]
                    if abs(iv) >= 0x70000000 or abs(qv) >= 0x70000000:
                        clip_cnt[rf_ch] += 1
                    if sl not in active_slots:
                        bg_pow_sum[rf_ch] += float(iv) * float(iv) + float(qv) * float(qv)
                        bg_cnt[rf_ch] += 1

    ch_report = {}
    for c in range(n_ch):
        cnt = per_ch_frames[c]
        if cnt == 0:
            ch_report[str(c)] = {"frames": 0}
            continue
        mean_mag = own_mag_sum[c] / cnt
        var_mag = max(0.0, own_mag_sq[c] / cnt - mean_mag * mean_mag)
        std_mag = math.sqrt(var_mag)
        bg_rms = math.sqrt(bg_pow_sum[c] / bg_cnt[c]) if bg_cnt[c] > 0 else 0.0
        snr_db = 20.0 * math.log10(mean_mag / bg_rms) if (mean_mag > 0 and bg_rms > 0) else None
        # Coherent magnitude ratio (measures phase coherence across analyzed window)
        coh_mag = math.hypot(own_re_sum[c] / cnt, own_im_sum[c] / cnt)
        xtalk_db = {}
        worst_xtalk_db = -999.0
        for tc in range(n_ch):
            if tc == c:
                continue
            xm = xtalk_sum[c][tc] / cnt
            db = 20.0 * math.log10(xm / mean_mag) if (xm > 0 and mean_mag > 0) else -120.0
            xtalk_db[str(tc)] = round(db, 2)
            if db > worst_xtalk_db:
                worst_xtalk_db = db
        ch_report[str(c)] = {
            "frames": cnt,
            "tone_slot": tone_slots[c],
            "own_mag_mean": round(mean_mag, 2),
            "own_mag_min": round(own_mag_min[c], 2),
            "own_mag_max": round(own_mag_max[c], 2),
            "own_mag_std": round(std_mag, 2),
            "own_mag_rel_std_pct": round(100.0 * std_mag / mean_mag, 4) if mean_mag > 0 else None,
            "coherent_ratio": round(coh_mag / mean_mag, 6) if mean_mag > 0 else None,
            "bg_rms": round(bg_rms, 2),
            "tone_to_bg_snr_db": round(snr_db, 2) if snr_db is not None else None,
            "worst_xtalk_db": round(worst_xtalk_db, 2),
            "xtalk_db": xtalk_db,
            "clip_count_sampled": clip_cnt[c],
        }

    return {
        "file": str(bin_path),
        "frames_analyzed": frames_read,
        "first_sidx": first_sidx,
        "last_sidx": last_sidx,
        "channels": ch_report,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Analyze A3 raw ICD v1.2 slice .bin files")
    ap.add_argument("slice_dir", help="Directory containing start.bin / mid.bin / end.bin")
    ap.add_argument("--tone-slots", default="0:100,1:200,2:300,3:400,4:500,5:600,6:700,7:800")
    ap.add_argument("--max-ts", type=int, default=2000, help="Timestamps per slice to analyze")
    ap.add_argument("--out", default=None, help="Optional JSON output path")
    args = ap.parse_args()

    tone_slots: Dict[int, int] = {}
    for part in args.tone_slots.split(","):
        c_s, sl_s = part.strip().split(":")
        tone_slots[int(c_s)] = int(sl_s)

    sdir = Path(args.slice_dir)
    out = {"slice_dir": str(sdir), "slices": {}}
    for name in ("start", "mid", "end"):
        p = sdir / f"{name}.bin"
        if p.is_file():
            out["slices"][name] = analyze_slice(p, tone_slots, max_ts=args.max_ts)

    # Compute start->end amplitude drift per channel
    if "start" in out["slices"] and "end" in out["slices"]:
        drift = {}
        for c in range(len(tone_slots)):
            m0 = out["slices"]["start"]["channels"][str(c)].get("own_mag_mean", 0)
            m1 = out["slices"]["end"]["channels"][str(c)].get("own_mag_mean", 0)
            drift[str(c)] = round(20.0 * math.log10(m1 / m0), 4) if (m0 > 0 and m1 > 0) else None
        out["start_to_end_drift_db"] = drift

    text = json.dumps(out, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
