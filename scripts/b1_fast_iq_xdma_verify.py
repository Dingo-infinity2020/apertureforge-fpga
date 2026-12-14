#!/usr/bin/env python3
"""Stage B1 End-to-End 1 MS/s Fast-IQ Hardware Verification (T510 -> 100GbE -> KU5P -> XDMA).

Scope (strictly per Codex & milestone acceptance):
  - Tests 1 MS/s (dec_factor = 3) ONLY across 1, 2, 3, and 4 active tones on single RF line.
  - 100 kS/s (dec_factor = 30) is NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE and excluded.
  - Pre-arms af_xdma_read (-l pkt_len) and waits for READY before enabling T510 TX.
  - Always writes safe-off (CTRL=0) in finally and verifies readback.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from typing import Dict, List, Tuple

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from af_dual_mode_decode import ProtocolError, parse_header
from t510_r4_live_verify import (
    FS_PFB,
    build_1000_grid,
    run_xsdb,
    synth_comb,
    write_dac_bram,
)

BASE_ADDR = 0x80080000
REG_CTRL = BASE_ADDR + 0x00
REG_RFCLK = BASE_ADDR + 0x08
REG_VERSION = BASE_ADDR + 0x0C
REG_B1_CFG_ADDR = BASE_ADDR + 0x10
REG_B1_CFG_STEP = BASE_ADDR + 0x14
REG_B1_CFG = BASE_ADDR + 0x18
REG_B1_STAT_PKT = BASE_ADDR + 0x20
REG_B1_STAT_DRP = BASE_ADDR + 0x24
REG_CMAC_STAT = BASE_ADDR + 0x28
REG_CMAC_TX_UDP = BASE_ADDR + 0x2C
REG_B1_STAT_SAT = BASE_ADDR + 0x30
REG_B1_STAT_PPS = BASE_ADDR + 0x34

FS_B1 = 1_000_000.0
DEC_FACTOR = 3
N_TIME_STEPS = 128
OUTPUT_INT32_CLIP_THRESH = 1 << 30


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return h.hexdigest()


def build_ctrl(epoch: int, dsp_rst: int = 0, tx_en: int = 0, dac_dc_cw_en: int = 0, dac_play_en: int = 0) -> int:
    return (
        ((epoch & 0xFFFF) << 16)
        | ((dsp_rst & 1) << 4)
        | ((tx_en & 1) << 3)
        | ((dac_dc_cw_en & 1) << 2)
        | (dac_play_en & 1)
    )


def read_t510_telemetry() -> Dict[str, int]:
    regs = {
        "ctrl": REG_CTRL,
        "rfclk": REG_RFCLK,
        "version": REG_VERSION,
        "b1_cfg": REG_B1_CFG,
        "b1_stat_pkt": REG_B1_STAT_PKT,
        "b1_stat_drp": REG_B1_STAT_DRP,
        "cmac_stat": REG_CMAC_STAT,
        "cmac_tx_udp": REG_CMAC_TX_UDP,
        "b1_stat_sat": REG_B1_STAT_SAT,
        "b1_stat_pps": REG_B1_STAT_PPS,
    }
    lines = [
        f'puts [format "REG_{k}=0x%08x" [lindex [mrd -value 0x{addr:08X} 1] 0]]'
        for k, addr in regs.items()
    ]
    out = run_xsdb("\n".join(lines))
    res: Dict[str, int] = {}
    for k in regs:
        m = re.search(rf"REG_{k}=0x([0-9a-fA-F]+)", out)
        res[k] = int(m.group(1), 16) if m else -1
    return res


def set_ctrl_seq(vals: List[Tuple[int, int]]) -> int:
    lines = []
    for v, dly_ms in vals:
        lines.append(f"mwr 0x{REG_CTRL:08X} 0x{v:08X}")
        if dly_ms > 0:
            lines.append(f"after {dly_ms}")
    lines.append(f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{REG_CTRL:08X} 1] 0]]')
    out = run_xsdb("\n".join(lines))
    m = re.search(r"T510_CTRL=0x([0-9a-fA-F]+)", out)
    return int(m.group(1), 16) if m else -1


def program_b1_tones(n_tones: int, bins: List[int], steps: List[int], dec_factor: int = DEC_FACTOR) -> None:
    assert 1 <= n_tones <= 4
    lines = [f"mwr 0x{REG_B1_CFG:08X} 0x{(((dec_factor & 0xFF) << 8) | (n_tones & 0x7)):08X}"]
    for tid in range(n_tones):
        addr_val = ((int(bins[tid]) & 0x3FF) << 16) | (tid & 0x3)
        step_val = int(steps[tid]) & 0xFFFFFF
        lines.append(f"mwr 0x{REG_B1_CFG_ADDR:08X} 0x{addr_val:08X}")
        lines.append(f"mwr 0x{REG_B1_CFG_STEP:08X} 0x{step_val:08X}")
    run_xsdb("\n".join(lines))


def parse_stats_line(lines: List[str]) -> Dict[str, float]:
    for ln in reversed(lines):
        if ln.startswith("STATS "):
            d: Dict[str, float] = {}
            for tok in ln.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    d[k] = float(v) if ("." in v) else int(v)
            return d
    return {}


def capture_b1_xdma(
    dev: str,
    reader_bin: str,
    duration_s: float,
    n_tones: int,
    epoch: int,
    dac_play_en: int = 1,
) -> Tuple[bytes, Dict]:
    pkt_len = 32 + n_tones * N_TIME_STEPS * 8
    ctrl_idle = build_ctrl(epoch, dsp_rst=0, tx_en=0, dac_play_en=dac_play_en)
    ctrl_rst = build_ctrl(epoch, dsp_rst=1, tx_en=0, dac_play_en=dac_play_en)
    ctrl_tx = build_ctrl(epoch, dsp_rst=0, tx_en=1, dac_play_en=dac_play_en)
    ctrl_safe_off = build_ctrl(epoch, dsp_rst=0, tx_en=0, dac_play_en=0)

    raw_chunks: List[bytes] = []
    stderr_lines: List[str] = []
    ready_evt = threading.Event()
    reader_rc = -1
    safe_off_rb = -1

    def stderr_reader(pipe):
        for raw in iter(pipe.readline, b""):
            ln = raw.decode("utf-8", errors="replace").strip()
            stderr_lines.append(ln)
            if ln.startswith("READY "):
                ready_evt.set()

    proc = None
    try:
        set_ctrl_seq([(ctrl_idle, 20)])
        proc = subprocess.Popen(
            ["taskset", "-c", "2,3", reader_bin, "-l", str(pkt_len), dev, f"{duration_s:.3f}", "1", f"{FS_B1:.1f}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        t_err = threading.Thread(target=stderr_reader, args=(proc.stderr,), daemon=True)
        t_err.start()
        if not ready_evt.wait(timeout=5.0):
            raise RuntimeError("af_xdma_read did not emit READY within 5s")

        set_ctrl_seq([(ctrl_rst, 10), (ctrl_tx, 0)])

        while True:
            chunk = proc.stdout.read(1048576)
            if not chunk:
                break
            raw_chunks.append(chunk)

        proc.wait(timeout=15.0)
        t_err.join(timeout=2.0)
        reader_rc = proc.returncode
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        safe_off_rb = set_ctrl_seq([(ctrl_safe_off, 10)])

    raw = b"".join(raw_chunks)
    stats = parse_stats_line(stderr_lines)
    meta = {
        "pkt_len": pkt_len,
        "reader_rc": reader_rc,
        "stats": stats,
        "stderr_tail": stderr_lines[-10:],
        "safe_off_readback": f"0x{safe_off_rb:08x}",
        "safe_off_ok": (safe_off_rb & 0x1F) == 0,
    }
    return raw, meta


def analyze_b1_stream(raw: bytes, n_tones: int, expected_epoch: int, expected_freqs_hz: List[float]) -> Dict:
    pkt_len = 32 + n_tones * N_TIME_STEPS * 8
    if len(raw) == 0 or (len(raw) % pkt_len) != 0:
        return {"status": "FAIL", "reason": f"bad raw byte len {len(raw)} vs pkt_len={pkt_len}"}

    n_pkts = len(raw) // pkt_len
    iq_tones = [np.empty(n_pkts * N_TIME_STEPS, dtype=np.complex128) for _ in range(n_tones)]
    seq_gaps = 0
    sidx_gaps = 0
    bad_hdrs = 0
    prev_seq = None
    prev_sidx = None
    max_abs_iq = 0
    clip_samples = 0

    mv = memoryview(raw)
    for i in range(n_pkts):
        off = i * pkt_len
        try:
            hdr = parse_header(mv[off : off + 32], strict_stage_a=False)
        except ProtocolError as exc:
            print(f"BAD_HDR_PROTO pkt={i}/{n_pkts} err={exc} hex={bytes(mv[off:off+32]).hex()}")
            bad_hdrs += 1
            continue
        if not hdr.is_stage_b or hdr.n_chans != n_tones or hdr.dec_factor != DEC_FACTOR or hdr.cfg_epoch != expected_epoch:
            print(f"BAD_HDR_MISMATCH pkt={i}/{n_pkts} hdr={hdr} exp_epoch={expected_epoch} exp_nt={n_tones}")
            bad_hdrs += 1
        if prev_seq is not None and ((hdr.seq_num - prev_seq) & 0xFFFFFFFF) != 1:
            seq_gaps += 1
        if prev_sidx is not None and (hdr.sample_idx - prev_sidx) != N_TIME_STEPS:
            sidx_gaps += 1
        prev_seq = hdr.seq_num
        prev_sidx = hdr.sample_idx

        arr = np.frombuffer(mv[off + 32 : off + pkt_len], dtype="<i4").reshape(N_TIME_STEPS, n_tones, 2)
        cur_max = int(np.max(np.abs(arr)))
        if cur_max > max_abs_iq:
            max_abs_iq = cur_max
        clip_samples += int(np.sum(np.abs(arr) >= OUTPUT_INT32_CLIP_THRESH))

        s0 = i * N_TIME_STEPS
        s1 = s0 + N_TIME_STEPS
        for tid in range(n_tones):
            iq_tones[tid][s0:s1] = arr[:, tid, 0].astype(np.float64) + 1j * arr[:, tid, 1].astype(np.float64)

    tone_metrics = []
    all_pass = True
    for tid in range(n_tones):
        z = iq_tones[tid][64:]
        n_fft = min(65536, len(z))
        win = np.hanning(n_fft)
        spec = np.fft.fft(z[:n_fft] * win) / np.sum(win)
        freqs = np.fft.fftfreq(n_fft, d=1.0 / FS_B1)
        pwr = np.abs(spec) ** 2 + 1e-30
        pk_idx = int(np.argmax(pwr))
        pk_freq = float(freqs[pk_idx])
        pk_pwr = float(pwr[pk_idx])

        mask = np.ones(n_fft, dtype=bool)
        for d in range(-5, 6):
            mask[(pk_idx + d) % n_fft] = False
        med_noise = float(np.median(pwr[mask]))
        enbw_hz = 1.5 * (FS_B1 / n_fft)
        snr_db_hz = float(10.0 * np.log10(pk_pwr / max(med_noise / enbw_hz, 1e-30)))
        snr_bin_db = float(10.0 * np.log10(pk_pwr / max(med_noise, 1e-30)))
        freq_err_hz = float(abs(pk_freq - expected_freqs_hz[tid]))
        tone_ok = (freq_err_hz < 500.0) and (snr_bin_db > 45.0)
        if not tone_ok:
            all_pass = False
        tone_metrics.append({
            "tone_id": tid,
            "expected_freq_hz": expected_freqs_hz[tid],
            "measured_peak_freq_hz": round(pk_freq, 2),
            "freq_err_hz": round(freq_err_hz, 2),
            "snr_bin_db": round(snr_bin_db, 2),
            "snr_dbc_hz": round(snr_db_hz, 2),
            "mean_mag": round(float(np.mean(np.abs(z))), 1),
            "pass": tone_ok,
        })

    transport_ok = (bad_hdrs == 0) and (seq_gaps == 0) and (sidx_gaps == 0) and (n_pkts >= 5000)
    status = "PASS" if (transport_ok and all_pass and clip_samples == 0) else "FAIL"
    return {
        "status": status,
        "n_pkts": n_pkts,
        "n_samples_per_tone": n_pkts * N_TIME_STEPS,
        "bad_hdrs": bad_hdrs,
        "seq_gaps": seq_gaps,
        "sidx_gaps": sidx_gaps,
        "max_abs_iq": max_abs_iq,
        "clip_samples": clip_samples,
        "tones": tone_metrics,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default="/dev/xdma0_c2h_0")
    ap.add_argument("--reader", default="scripts/af_xdma_read")
    ap.add_argument("--duration", type=float, default=1.0)
    ap.add_argument("--out", default="reports/kids-stage-b1-1msps-20261214-01.json")
    ap.add_argument("--live-authorized", action="store_true")
    args = ap.parse_args()

    if not args.live_authorized:
        print("Refusing live hardware test without --live-authorized", file=sys.stderr)
        return 2

    t0 = read_t510_telemetry()
    assert t0["version"] == 0xAF51B101, f"Unexpected T510 VERSION=0x{t0['version']:08x}"

    ks_all, _, _, bins_all, f_off_all, steps_all = build_1000_grid()
    pick_idxs = [100, 350, 650, 900]
    ks = ks_all[pick_idxs]
    bins = [int(bins_all[i]) for i in pick_idxs]
    steps = [int(steps_all[i]) for i in pick_idxs]

    iq_dac = synth_comb(ks, seed=42)
    iq_dac = iq_dac * (0.20 * 32767.0 / np.max(np.abs(iq_dac)))
    write_dac_bram(0x80090000, iq_dac)

    cases = []
    overall_pass = True

    for idx, n_tones in enumerate([1, 2, 3, 4], start=1):
        epoch = 10 + idx
        program_b1_tones(n_tones, bins[:n_tones], steps[:n_tones], dec_factor=DEC_FACTOR)
        raw, meta = capture_b1_xdma(args.dev, args.reader, args.duration, n_tones, epoch, dac_play_en=1)
        telem = read_t510_telemetry()
        res = analyze_b1_stream(raw, n_tones, epoch, [0.0] * n_tones)
        aio = meta["stats"]
        aio_ok = (
            meta["reader_rc"] == 0
            and meta["safe_off_ok"]
            and aio.get("bad_len", 1) == 0
            and aio.get("overruns", 1) == 0
            and aio.get("reached_end", 0) == 1
        )
        case_ok = aio_ok and (res["status"] == "PASS")
        if not case_ok:
            overall_pass = False
        cases.append({
            "name": f"1msps_{n_tones}tone_centered",
            "n_tones": n_tones,
            "dec_factor": DEC_FACTOR,
            "sample_rate_hz": FS_B1,
            "bins": bins[:n_tones],
            "steps": steps[:n_tones],
            "t510_telemetry": telem,
            "xdma_meta": meta,
            "analysis": res,
            "pass": case_ok,
        })
        print(f"[CASE {cases[-1]['name']}] pass={case_ok} pkts={res.get('n_pkts')} snrs={[t['snr_bin_db'] for t in res.get('tones', [])]}")

    epoch = 20
    shift_hz = 100_000.0
    shifted_step = (int(round((-f_off_all[pick_idxs[0]] + shift_hz) / FS_PFB * (1 << 24)))) & 0xFFFFFF
    program_b1_tones(1, [bins[0]], [shifted_step], dec_factor=DEC_FACTOR)
    raw, meta = capture_b1_xdma(args.dev, args.reader, args.duration, 1, epoch, dac_play_en=1)
    telem = read_t510_telemetry()
    res = analyze_b1_stream(raw, 1, epoch, [shift_hz])
    aio = meta["stats"]
    aio_ok = (
        meta["reader_rc"] == 0
        and meta["safe_off_ok"]
        and aio.get("bad_len", 1) == 0
        and aio.get("overruns", 1) == 0
        and aio.get("reached_end", 0) == 1
    )
    case_ok = aio_ok and (res["status"] == "PASS")
    if not case_ok:
        overall_pass = False
    cases.append({
        "name": "1msps_1tone_plus100khz_nco_offset",
        "n_tones": 1,
        "dec_factor": DEC_FACTOR,
        "sample_rate_hz": FS_B1,
        "bins": [bins[0]],
        "steps": [shifted_step],
        "t510_telemetry": telem,
        "xdma_meta": meta,
        "analysis": res,
        "pass": case_ok,
    })
    print(f"[CASE {cases[-1]['name']}] pass={case_ok} peak={res.get('tones', [{}])[0].get('measured_peak_freq_hz')} snr={res.get('tones', [{}])[0].get('snr_bin_db')}")

    report = {
        "stage": "B1",
        "scope": "1 MS/s (dec_factor=3) ONLY; 100 kS/s excluded (NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE)",
        "t510_bitstream": "/home/dingjl/apertureforge/build/cx-t510-b1-20261214-01/t510_b1.bit",
        "t510_bitstream_sha256": file_sha256("/home/dingjl/apertureforge/build/cx-t510-b1-20261214-01/t510_b1.bit"),
        "ku5p_bitstream": "/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit",
        "ku5p_bitstream_sha256": file_sha256("/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit"),
        "initial_t510_telemetry": t0,
        "overall_status": "PASS" if overall_pass else "FAIL",
        "cases": cases,
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(report, f, indent=2)
    print(f"OVERALL_STATUS={report['overall_status']} REPORT={args.out}")
    return 0 if overall_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
