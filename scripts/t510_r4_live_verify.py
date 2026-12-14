#!/usr/bin/env python3
"""Stage A / R4 Live 8-RF-Channel (8,000-Resonator) Verification (AF510004).

Hardened for Milestone A0 & A1 (docs/kids-continuous-milestones.zh-CN.md):
- Never writes LUTs before enabling per-channel BUFGCE clocks (avoids silent LUT loss).
- Staggered per-channel bring-up: enable ch0..ch7 incrementally (0x01 -> 0x03 -> ... -> 0xFF),
  verify RFCLK/version/lock at each step, program per-channel distinguishable frequency grids
  only after each channel clock is active, then unify acquisition start.
- Uses strict ArrayTodStreamVerifier (stream 0, RF 0..7, mask 0x00ff, seq_gaps=0, sample_idx
  continuity, cfg_epoch consistency, real monotonic clock rate/duration, unreadable counters
  reported as UNKNOWN/UNVERIFIED instead of 0).
- Refuses to touch live JTAG/hardware unless --live-authorized is explicitly passed.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import icd_v12_codec  # noqa: E402
from icd_v12_codec import ArrayTodExpectation, ArrayTodStreamVerifier  # noqa: E402

XSDB = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/xsdb"
HW_URL = "tcp:localhost:3146"
T510_SERIAL = "210279736335A"
HOST_IP = "10.100.1.1"
FPGA_IP = "10.100.1.11"
UDP_PORT = 40001
NIC = "enp23s0f1np1"

FS_ADC = 3072.0e6
F_NCO = 2304.0e6
N_DAC = 16384
DF_DAC = FS_ADC / N_DAC  # 187.5 kHz exact
FS_PFB = 3.0e6


def build_1000_grid(k_shift: int = 0):
    ks = np.round(np.linspace(-3988, 3988, 1000)).astype(int) + k_shift
    assert len(np.unique(ks)) == 1000
    f_rf = F_NCO + ks * DF_DAC
    f_alias = FS_ADC - f_rf
    bins = np.round(f_alias / 1.5e6).astype(int)
    f_off = f_alias - bins * 1.5e6
    steps = np.round(-f_off / FS_PFB * (1 << 24)).astype(int) & 0xFFFFFF
    return ks, f_rf, f_alias, bins, f_off, steps


def synth_comb(ks: np.ndarray, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    spec = np.zeros(N_DAC, dtype=np.complex128)
    idx = np.arange(len(ks), dtype=np.float64)
    phases = np.pi * (idx ** 2) / len(ks) + rng.uniform(0, 0.01, len(ks))
    for m, k in enumerate(ks):
        spec[int(k) % N_DAC] = np.exp(1j * phases[m])
    return np.fft.ifft(spec) * N_DAC


def run_xsdb(tcl_body: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
        tf.write(f"""connect -url {HW_URL}
targets -set -filter {{name =~ "PSU" && jtag_cable_serial =~ "*{T510_SERIAL}*"}}
configparams force-mem-access 1
{tcl_body}
""")
        p = tf.name
    try:
        return subprocess.check_output([XSDB, p], text=True, stderr=subprocess.STDOUT)
    finally:
        os.unlink(p)


def write_dac_bram(base_addr: int, iq_complex: np.ndarray) -> None:
    assert len(iq_complex) == N_DAC
    peak = max(np.max(np.abs(iq_complex.real)), np.max(np.abs(iq_complex.imag)), 1e-12)
    scale = 28000.0 / peak
    i16 = np.clip(np.round(iq_complex.real * scale), -32767, 32767).astype("<i2")
    q16 = np.clip(np.round(iq_complex.imag * scale), -32767, 32767).astype("<i2")
    inter = np.empty(2 * N_DAC, dtype="<i2")
    inter[0::2] = i16
    inter[1::2] = q16
    with tempfile.NamedTemporaryFile("wb", suffix=".bin", delete=False) as bf:
        bf.write(inter.tobytes())
        bpath = bf.name
    try:
        run_xsdb(f"dow -data {bpath} 0x{base_addr:08X}")
    finally:
        os.unlink(bpath)


def program_resonators(bins, steps, ch_sel: int) -> None:
    """Program 1,000 resonator bins/steps to an ALREADY clock-enabled channel."""
    lines = []
    for idx in range(1000):
        addr_w = ((ch_sel & 0xF) << 26) | ((int(bins[idx]) & 0x3FF) << 16) | (idx & 0x3FF)
        step_w = int(steps[idx]) & 0xFFFFFF
        lines.append(f"mwr 0x80080010 0x{addr_w:08X}")
        lines.append(f"mwr 0x80080014 0x{step_w:08X}")
    run_xsdb("\n".join(lines))


def read_regs() -> Optional[Dict[int, int]]:
    """Read engine registers. Returns None if unreadable (never defaults to 0)."""
    try:
        out = run_xsdb("puts [mrd 0x80080000 16]")
    except Exception:
        return None
    vals: Dict[int, int] = {}
    for line in out.splitlines():
        if ":" in line:
            parts = line.split(":")
            try:
                addr = int(parts[0].strip(), 16)
                val = int(parts[1].strip().split()[0], 16)
                vals[addr - 0x80080000] = val
            except Exception:
                pass
    return vals if vals else None


def read_nic_counters() -> Optional[Dict[str, int]]:
    """Read NIC counters via ethtool. Returns None if unreadable (never defaults to 0)."""
    try:
        out = subprocess.check_output(["ethtool", "-S", NIC], text=True, stderr=subprocess.STDOUT)
    except Exception:
        return None
    res: Dict[str, int] = {}
    for line in out.splitlines():
        if any(k in line for k in ("rx_crc_errors_phy", "rx_packets_phy", "rx_bytes_phy", "rx_out_of_buffer", "rx_corrected_bits_phy", "rx_pcs_symbol_err_phy")):
            k, v = line.split(":", 1)
            res[k.strip()] = int(v.strip())
    return res if "rx_crc_errors_phy" in res else None


def capture_udp(target_pkts: int, timeout_s: float) -> Tuple[List[bytes], float, float, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 64 * 1024 * 1024)
    sock.bind((HOST_IP, UDP_PORT))
    sock.settimeout(0.05)
    # Prime UFW/conntrack state so return UDP packets from FPGA_IP:40001 are accepted
    sock.sendto(b"PRIME_R4", (FPGA_IP, UDP_PORT))
    t_flush = time.monotonic() + 0.05
    while time.monotonic() < t_flush:
        try:
            sock.recv(9000)
        except socket.timeout:
            break
    sock.settimeout(0.5)
    pkts: List[bytes] = []
    bad_len_pkts = 0
    t_start = time.monotonic()
    while len(pkts) < target_pkts and (time.monotonic() - t_start) < timeout_s:
        try:
            data = sock.recv(9000)
            if len(data) == 8032:
                pkts.append(data)
            else:
                bad_len_pkts += 1
        except socket.timeout:
            break
    t_end = time.monotonic()
    sock.close()
    return pkts, t_start, t_end, bad_len_pkts


def stream_capture_and_verify(
    *,
    duration_s: float,
    n_ch: int,
    expected_cfg_epoch: int,
    nf_med: Optional[Dict[int, float]] = None,
    analog_loopback_channels: Tuple[int, ...] = (0, 1),
    rf_stat_max_pkts_per_ch: int = 500,
    on_ready_cb=None,
) -> Tuple[ArrayTodStreamVerifier, float, float, int, Dict[str, Any]]:
    """Zero-GIL C recvmmsg feeder piped into online A0 streaming verifier (constant RAM)."""
    helper = REPO / "scripts" / "af_udp_recvmmsg"
    if not helper.exists():
        raise RuntimeError(f"Missing C helper {helper}; compile scripts/af_udp_recvmmsg.c first")

    exp = ArrayTodExpectation(
        expected_stream_ids=(0,),
        expected_rf_channels=tuple(range(n_ch)),
        sample_idx_step=1,
        expected_cfg_epoch=expected_cfg_epoch,
        min_duration_s=duration_s * 0.95,
        check_rate=True,
    )
    verifier = ArrayTodStreamVerifier(exp)
    ch_counts = {c: 0 for c in range(8)}
    ch_sum = {c: np.zeros(1000, dtype=np.complex128) for c in range(8)}
    ch_abs = {c: np.zeros(1000, dtype=np.float64) for c in range(8)}
    unpack_hdr = icd_v12_codec.HDR_STRUCT.unpack_from

    proc = subprocess.Popen(
        [str(helper), HOST_IP, FPGA_IP, str(UDP_PORT), f"{duration_s:.3f}", str(n_ch), "1" if on_ready_cb else "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=4 * 1024 * 1024,
    )
    if on_ready_cb is not None:
        time.sleep(0.08)
        on_ready_cb()
    assert proc.stdout is not None and proc.stderr is not None
    FRAME = 8032
    CHUNK_FRAMES = 64
    rem = b""
    while True:
        chunk = proc.stdout.read(FRAME * CHUNK_FRAMES)
        if not chunk:
            break
        if rem:
            chunk = rem + chunk
            rem = b""
        n_full = len(chunk) // FRAME
        end_off = n_full * FRAME
        if end_off < len(chunk):
            rem = chunk[end_off:]
        mv = memoryview(chunk)
        for i in range(n_full):
            frame = mv[i * FRAME : (i + 1) * FRAME]
            verifier.feed(frame)
            ch = unpack_hdr(frame, 0)[9]
            if ch < n_ch:
                ch_counts[ch] += 1
                if ch_counts[ch] <= rf_stat_max_pkts_per_ch:
                    iq = np.frombuffer(frame[32:], dtype="<i4").reshape(1000, 2)
                    cpx = iq[:, 0].astype(np.float64) + 1j * iq[:, 1].astype(np.float64)
                    ch_sum[ch] += cpx
                    ch_abs[ch] += np.abs(cpx)

    stderr_txt = proc.stderr.read().decode("utf-8", errors="replace")
    proc.wait()
    t_start = t_end = 0.0
    bad_len = 0
    for line in stderr_txt.splitlines():
        if line.startswith("STATS "):
            for tok in line.split()[1:]:
                k, v = tok.split("=", 1)
                if k == "t_start":
                    t_start = float(v)
                elif k == "t_end":
                    t_end = float(v)
                elif k == "bad_len":
                    bad_len = int(v)

    rf_channels: Dict[str, Any] = {}
    for c in range(n_ch):
        n = max(min(ch_counts[c], rf_stat_max_pkts_per_ch), 1)
        mean_abs = ch_abs[c] / n
        coh_abs = np.abs(ch_sum[c]) / n
        nf_val = nf_med.get(c, 0.0) if nf_med else 0.0
        snr_db = 20.0 * np.log10(np.maximum(mean_abs, 1.0) / max(nf_val, 1.0)) if nf_val > 0 else np.zeros(1000)
        rf_channels[f"rf_ch{c}"] = {
            "packets": ch_counts[c],
            "noise_floor_med": round(nf_val, 2),
            "median_snr_db": round(float(np.median(snr_db)), 2) if nf_val > 0 else None,
            "min_snr_db": round(float(np.min(snr_db)), 2) if nf_val > 0 else None,
            "max_snr_db": round(float(np.max(snr_db)), 2) if nf_val > 0 else None,
            "coherence_median": round(float(np.median(coh_abs / np.maximum(mean_abs, 1.0))), 4) if ch_counts[c] else 0.0,
            "loopback_attached": c in analog_loopback_channels,
        }
    return verifier, t_start, t_end, bad_len, rf_channels

def evaluate_udp_capture(
    pkts: List[bytes],
    *,
    t_start: float,
    t_end: float,
    bad_len_pkts: int = 0,
    expected_cfg_epoch: Optional[int] = None,
    min_duration_s: float = 0.0,
    check_rate: bool = True,
    hw_counters: Optional[Dict[str, Any]] = None,
    require_hw_counters: bool = True,
    nf_med: Optional[Dict[int, float]] = None,
    analog_loopback_channels: Tuple[int, ...] = (0, 1),
    n_ch: int = 8,
    rf_stat_max_pkts_per_ch: int = 500,
) -> Dict[str, Any]:
    """Verify UDP packets using the strict A0 three-pillar verifier + separate RF quality summary."""
    exp = ArrayTodExpectation(
        expected_stream_ids=(0,),
        expected_rf_channels=tuple(range(n_ch)),
        sample_idx_step=1,
        expected_cfg_epoch=expected_cfg_epoch,
        min_duration_s=min_duration_s,
        check_rate=check_rate,
    )
    verifier = ArrayTodStreamVerifier(exp)
    for p in pkts:
        verifier.feed(p)

    counters_merged = dict(hw_counters) if hw_counters is not None else None
    if counters_merged is not None:
        counters_merged["udp_bad_len_pkts"] = bad_len_pkts

    core = verifier.finalize(
        t_start_monotonic=t_start,
        t_end_monotonic=t_end,
        hw_counters=counters_merged,
        require_hw_counters=require_hw_counters,
    )

    # Separate RF analog quality calculation (never conflated with 8-ch digital transport)
    ch_counts = {c: 0 for c in range(8)}
    ch_sum = {c: np.zeros(1000, dtype=np.complex128) for c in range(8)}
    ch_abs = {c: np.zeros(1000, dtype=np.float64) for c in range(8)}
    for p in pkts:
        if len(p) != 8032:
            continue
        hdr = icd_v12_codec.parse_header(p)
        ch = hdr["rf_ch_id"]
        if 0 <= ch < n_ch:
            ch_counts[ch] += 1
            if ch_counts[ch] <= rf_stat_max_pkts_per_ch:
                iq = np.frombuffer(p[32:], dtype="<i4").reshape(1000, 2)
                cpx = iq[:, 0].astype(np.float64) + 1j * iq[:, 1].astype(np.float64)
                ch_sum[ch] += cpx
                ch_abs[ch] += np.abs(cpx)

    rf_channels: Dict[str, Any] = {}
    for c in range(n_ch):
        n = max(min(ch_counts[c], rf_stat_max_pkts_per_ch), 1)
        mean_abs = ch_abs[c] / n
        coh_abs = np.abs(ch_sum[c]) / n
        nf_val = nf_med.get(c, 0.0) if nf_med else 0.0
        snr_db = 20.0 * np.log10(np.maximum(mean_abs, 1.0) / max(nf_val, 1.0)) if nf_val > 0 else np.zeros(1000)
        rf_channels[f"rf_ch{c}"] = {
            "packets": ch_counts[c],
            "analog_loopback_attached": c in analog_loopback_channels,
            "noise_floor_median": round(nf_val, 2) if nf_med else None,
            "signal_median": round(float(np.median(mean_abs)), 2),
            "coherent_median": round(float(np.median(coh_abs)), 2),
            "snr_p10_db": round(float(np.percentile(snr_db, 10)), 2) if nf_val > 0 else None,
            "snr_p50_db": round(float(np.percentile(snr_db, 50)), 2) if nf_val > 0 else None,
            "snr_p90_db": round(float(np.percentile(snr_db, 90)), 2) if nf_val > 0 else None,
            "tones_gt_20db": int(np.sum(snr_db > 20.0)) if nf_val > 0 else None,
        }

    core["rf_quality"] = {
        "analog_loopback_channels": list(analog_loopback_channels),
        "real_resonators_attached": 0,
        "detector_status": "DETECTOR NOT VERIFIED",
        "channels": rf_channels,
    }
    return core


def run_offline_self_test() -> int:
    """Offline check of evaluate_udp_capture (both valid 8-ch PASS and unreadable-counter UNVERIFIED)."""
    pkts = []
    seq = 0
    for step in range(16):
        for ch in range(8):
            iq = [(1000 + ch * 10 + step, -500)] * 1000
            pkts.append(icd_v12_codec.pack_array_tod_int32(0, seq, step, ch, iq, cfg_epoch=2))
            seq += 1
    t0 = time.monotonic()
    t1 = t0 + (len(pkts) / 80000.0)
    res_ok = evaluate_udp_capture(
        pkts,
        t_start=t0,
        t_end=t1,
        expected_cfg_epoch=2,
        hw_counters={"fpga_fifo_drops_delta": 0, "nic_rx_crc_errors_delta": 0},
        require_hw_counters=True,
    )
    assert res_ok["status"] == "PASS", f"Expected PASS, got {res_ok}"

    res_unreadable = evaluate_udp_capture(
        pkts,
        t_start=t0,
        t_end=t1,
        expected_cfg_epoch=2,
        hw_counters={"fpga_fifo_drops_delta": None, "nic_rx_crc_errors_delta": 0},
        require_hw_counters=True,
    )
    assert res_unreadable["status"] == "UNVERIFIED", f"Expected UNVERIFIED, got {res_unreadable}"
    print("T510_R4_VERIFY_OFFLINE_SELF_TEST PASS (valid=PASS, unreadable_counter=UNVERIFIED)")
    return 0


def main() -> int:
    global NIC
    ap = argparse.ArgumentParser(description="Stage A / R4 T510 Staggered Bring-Up & Live Verifier")
    ap.add_argument("--offline-self-test", action="store_true", help="Run offline verifier self-test without touching hardware")
    ap.add_argument("--live-authorized", action="store_true", help="Explicit guard required before accessing T510 JTAG/hardware")
    ap.add_argument("--duration-s", type=float, default=60.0, help="Live capture duration in seconds (default 60s for A1)")
    ap.add_argument("--n-ch", type=int, default=8, choices=range(1, 9), help="Active RF channels ch0..ch(N-1); default 8. Subset runs are explicitly flagged.")
    ap.add_argument("--nic", default=NIC, help=f"NIC interface name (default {NIC})")
    ap.add_argument("--out", default="", help="Optional JSON report path")
    args = ap.parse_args()
    NIC = args.nic

    if args.offline_self_test:
        return run_offline_self_test()

    if not args.live_authorized:
        print(
            "BLOCKED: Refusing to touch T510 hardware without --live-authorized. "
            "Per docs/kids-continuous-milestones.zh-CN.md A0/A1, verify offline first and confirm hardware authorization.",
            file=sys.stderr,
        )
        return 2

    regs0 = read_regs()
    if regs0 is None:
        print("FAIL: Cannot read T510 engine registers via XSDB", file=sys.stderr)
        return 1
    ver = regs0.get(0x0C, 0)
    rfclk_mhz = regs0.get(0x08, 0) / 1e5
    init_ctrl = regs0.get(0x00, 0)
    print(f"Initial state: VERSION=0x{ver:08X}, RFCLK={rfclk_mhz:.3f} MHz, CTRL=0x{init_ctrl:08X}, CMAC=0x{regs0.get(0x28,0):02X}")
    if ver != 0xAF510004:
        print(f"FAIL: Expected VERSION=0xAF510004, got 0x{ver:08X}", file=sys.stderr)
        return 1

    # Upload DAC combs while DSP channels are still gated off
    ks0, _, _, bins0, _, steps0 = build_1000_grid(k_shift=0)
    ks1, _, _, bins1, _, steps1 = build_1000_grid(k_shift=1)
    write_dac_bram(0x80090000, synth_comb(ks0, seed=42))
    write_dac_bram(0x800A0000, synth_comb(ks1, seed=99))

    # A1 Staggered Bring-Up: global reset while ch_mask=0 (all BUFGCEs off), then enable ch0..ch(n_ch-1) one by one
    n_ch = args.n_ch
    run_xsdb("mwr 0x80080000 0x00010010")  # epoch=1, ch_mask=0x00, dsp_rst=1, tx_en=0
    time.sleep(0.05)
    run_xsdb("mwr 0x80080000 0x00010000")  # epoch=1, ch_mask=0x00, dsp_rst=0, tx_en=0
    time.sleep(0.05)
    mask = 0
    for ch in range(n_ch):
        mask |= 1 << ch
        ctrl_w = (1 << 16) | (mask << 8) | 0x00  # epoch=1, tx_en=0, dac_en=0, dsp_rst=0
        run_xsdb(f"mwr 0x80080000 0x{ctrl_w:08X}")
        time.sleep(0.25)
        r_chk = read_regs()
        if r_chk is None or r_chk.get(0x0C, 0) != 0xAF510004:
            print(f"FAIL: Lost T510 register access after enabling ch{ch} (mask=0x{mask:02X})", file=sys.stderr)
            return 1
        clk_chk = r_chk.get(0x08, 0) / 1e5
        if not (383.0 <= clk_chk <= 385.0):
            print(f"FAIL: RFCLK out of range ({clk_chk:.3f} MHz) after enabling ch{ch}", file=sys.stderr)
            return 1
        # Program channel LUT ONLY after this channel's BUFGCE clock is enabled & out of reset
        if ch == 1:
            program_resonators(bins1, steps1, ch_sel=1)
        else:
            program_resonators(bins0, steps0, ch_sel=ch)
        print(f"  ch{ch} enabled (mask=0x{mask:02X}), RFCLK={clk_chk:.3f} MHz, LUT programmed.")

    # Noise-floor baseline (DAC off, TX on, epoch=1)
    ctrl_nf = (1 << 16) | (mask << 8) | 0x08
    run_xsdb(f"mwr 0x80080000 0x{ctrl_nf:08X}")
    time.sleep(0.2)
    nf_pkts, _, _, _ = capture_udp(target_pkts=n_ch * 1000, timeout_s=1.5)
    nf_mag: Dict[int, List[np.ndarray]] = {c: [] for c in range(n_ch)}
    for p in nf_pkts:
        hdr = icd_v12_codec.parse_header(p)
        ch = hdr["rf_ch_id"]
        if 0 <= ch < n_ch:
            iq = np.frombuffer(p[32:], dtype="<i4").reshape(1000, 2)
            nf_mag[ch].append(np.abs(iq[:, 0].astype(np.float64) + 1j * iq[:, 1].astype(np.float64)))
    nf_med = {c: float(np.median(np.mean(nf_mag[c], axis=0))) if nf_mag[c] else 0.0 for c in range(n_ch)}

    # Synchronous-start live stream WITHOUT asserting dsp_rst=1 (keeps staggered BUFGCE ch_ce_q=1)
    ctrl_pause = (2 << 16) | (mask << 8) | 0x01  # dsp_rst=0, tx_en=0, dac_en=1
    run_xsdb(f"mwr 0x80080000 0x{ctrl_pause:08X}")
    time.sleep(0.1)
    ctrl_live = (2 << 16) | (mask << 8) | 0x09   # dsp_rst=0, tx_en=1, dac_en=1
    run_xsdb(f"mwr 0x80080000 0x{ctrl_live:08X}")
    time.sleep(0.25)  # let xsdb exit completely before capture so CPU is idle
    nic0 = read_nic_counters()
    r_pre = read_regs()
    try:
        verifier, t_start, t_end, bad_len, rf_channels = stream_capture_and_verify(
            duration_s=args.duration_s,
            n_ch=n_ch,
            expected_cfg_epoch=2,
            nf_med=nf_med,
        )
    finally:
        r_post = read_regs()
        nic1 = read_nic_counters()
        ctrl_stop = (2 << 16) | (mask << 8) | 0x01
        run_xsdb(f"mwr 0x80080000 0x{ctrl_stop:08X}")

    fpga_drops = (r_post[0x24] - r_pre[0x24]) if (r_pre and r_post and 0x24 in r_pre and 0x24 in r_post) else None
    crc_delta = (
        (nic1["rx_crc_errors_phy"] - nic0["rx_crc_errors_phy"])
        if (nic0 and nic1 and "rx_crc_errors_phy" in nic0 and "rx_crc_errors_phy" in nic1)
        else None
    )
    report = verifier.finalize(
        t_start_monotonic=t_start,
        t_end_monotonic=t_end,
        hw_counters={"fpga_fifo_drops_delta": fpga_drops, "nic_rx_crc_errors_delta": crc_delta, "udp_bad_len_pkts": bad_len},
        require_hw_counters=True,
    )
    report["rf_analog_quality"] = rf_channels
    report["rf_analog_note"] = (
        f"Only analog loopback channels (0, 1) carry live RF combs; "
        f"transport/sync verification covers active channels 0..{n_ch-1}."
    )
    if nic0 and nic1:
        report["nic_interface"] = NIC
        report["nic_fec_pre"] = {k: nic0.get(k) for k in ("rx_packets_phy", "rx_bytes_phy", "rx_crc_errors_phy", "rx_corrected_bits_phy", "rx_pcs_symbol_err_phy", "rx_out_of_buffer")}
        report["nic_fec_post"] = {k: nic1.get(k) for k in ("rx_packets_phy", "rx_bytes_phy", "rx_crc_errors_phy", "rx_corrected_bits_phy", "rx_pcs_symbol_err_phy", "rx_out_of_buffer")}
        report["nic_fec_delta"] = {k: (nic1[k] - nic0[k]) if (k in nic0 and k in nic1) else None for k in ("rx_packets_phy", "rx_bytes_phy", "rx_crc_errors_phy", "rx_corrected_bits_phy", "rx_pcs_symbol_err_phy", "rx_out_of_buffer")}
    report["version"] = f"0x{ver:08X}"
    report["active_channels_requested"] = n_ch
    report["subset_mode"] = n_ch < 8
    if n_ch < 8:
        report["full_8ch_status"] = "BLOCKED_BY_36W_PSU_CH5_OCP"
        report["subset_note"] = f"Subset verification ({n_ch}/8 RF ch, mask=0x{mask:02X}); NOT equivalent to full 8-ch Stage A pass."
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
