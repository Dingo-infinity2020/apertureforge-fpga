#!/usr/bin/env python3
"""
Phase 2.2 Live-Board Verification Tool for ApertureForge 2x128 @ 1.000 MS/s Phonon Readout:
  - Subcommand `ku5p-program`: Program KU5P volatile SRAM (AF000020) and dump VIO telemetry.
  - Subcommand `ku5p-vio`: Read KU5P VIO telemetry (or reset counters).
  - Subcommand `ku5p-hil`: Stream 0xC002/0xC003/0xC001 config + golden 2x128 @ 1.000 MS/s FAST_IQ
    frames over /dev/xdma0_h2c_0 into live KU5P silicon and verify 100% bit-exact 0xAF20 hardware
    events read back from /dev/xdma0_c2h_0.
  - Subcommand `t510-bringup`: Program T510 (AF510020) and run 2T2R RFDC/LMK bringup safely under
    the shared JTAG flock (/tmp/af_jtag_3146.lock), verifying rf_clk=384.000 MHz & CMAC alignment.
  - Subcommand `t510-stream`: Progressive 2x16 -> 2x64 -> 2x128 @ 1.000 MS/s live-board streaming
    check (T510 -> 100GbE -> KU5P), with mandatory safe-off in `finally`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import select
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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
from run_phonon_stream_xsim import _u, make_hdr_beat  # noqa: E402
from run_phonon_xsim import decode_hw_event  # noqa: E402
from t510_safe_xsdb import (  # noqa: E402
    DEFAULT_HW_URL,
    DEFAULT_XSDB,
    jtag_flock,
    read_jtag_fault_lock,
    run_safe_xsdb,
)

VIVADO_BIN = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/vivado"
DEFAULT_KU5P_BUILD = Path("/home/dingjl/apertureforge/build/ku5p-phonon-2x128-20261218-02")
DEFAULT_T510_BUILD = Path("/home/dingjl/apertureforge/build/t510-phonon-2x128-20261218-06")


def beat256_to_bytes(val: int) -> bytes:
    return (val & ((1 << 256) - 1)).to_bytes(32, byteorder="little", signed=False)


def bytes_to_beat256(b: bytes) -> int:
    assert len(b) == 32
    return int.from_bytes(b, byteorder="little", signed=False)


def run_ku5p_vio(build_dir: Path, action: str, hw_url: str = DEFAULT_HW_URL) -> Tuple[int, str, Dict[str, str]]:
    bit = build_dir / "af_board_core100g_pcie_phonon.bit"
    ltx = build_dir / "af_board_core100g_pcie_phonon.ltx"
    tcl = REPO_ROOT / "tcl/ku5p_phonon_program_vio.tcl"
    cmd = [
        VIVADO_BIN,
        "-mode",
        "batch",
        "-notrace",
        "-nojournal",
        "-nolog",
        "-source",
        str(tcl),
        "-tclargs",
        hw_url,
        str(bit),
        str(ltx),
        action,
    ]
    with jtag_flock(owner=f"ku5p_vio:{action}"):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    parsed: Dict[str, str] = {}
    for line in out.splitlines():
        if line.startswith("USR_ACCESS="):
            parsed["USR_ACCESS"] = line.split("=", 1)[1].strip()
        if line.startswith("VIO_"):
            for tok in line.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    parsed[k] = v
    return proc.returncode, out, parsed


def build_hil_packets() -> Tuple[List[bytes], List[dict]]:
    """Build 0xC002/0xC003/0xC001 config packets + golden 2x128 @ 1.000 MS/s FAST_IQ packets."""
    n_per_line = 128
    n_samples = 1100  # Extra 100 us quiet tail so final cluster drains naturally via timeout
    tsteps_per_pkt = 4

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

    packets: List[bytes] = []

    # 1. Control Frame 0xC002 (16-tap FIR)
    fir_word = 0
    for k, c in enumerate(fir_coeffs):
        fir_word |= _u(c, 16) << (k * 16)
    packets.append(beat256_to_bytes(make_hdr_beat(flags=0xC002)) + beat256_to_bytes(fir_word))

    # 2. Control Frame 0xC003 (trigger & coincidence)
    coinc_word = (
        _u(16, 8)
        | (_u(80, 8) << 8)
        | (_u(20, 16) << 16)
        | (_u(3, 8) << 32)
        | (_u(2, 8) << 40)
    )
    packets.append(beat256_to_bytes(make_hdr_beat(flags=0xC003)) + beat256_to_bytes(coinc_word))

    # 3. Control Frame 0xC001 (256 per-channel cal beats; bit[7]=line_id, bit[6:0]=local ch)
    buf = bytearray(beat256_to_bytes(make_hdr_beat(flags=0xC001)))
    for c in channels:
        w = (
            _u(c.ch_id, 16)
            | (_u(c.cos_q15, 16) << 16)
            | (_u(c.sin_q15, 16) << 32)
            | (_u(c.i0, 32) << 64)
            | (_u(c.q0, 32) << 96)
            | (_u(c.threshold, 32) << 128)
        )
        buf.extend(beat256_to_bytes(w))
    packets.append(bytes(buf))

    # 4. Counterexample: Legacy Stage-A packet (flags=0x0003) -> must increment ph_bad by 1
    packets.append(
        beat256_to_bytes(make_hdr_beat(flags=0x0003, n_chans=1000, n_tsteps=1))
        + beat256_to_bytes(0xDEADBEEF)
    )

    # 5. Interleaved 2-line FAST_IQ int32 packets (flags=0x0004)
    seq = 0
    for t_base in range(0, n_samples, tsteps_per_pkt):
        for line_id in (0, 1):
            ch_off = line_id * n_per_line
            pbuf = bytearray(
                beat256_to_bytes(
                    make_hdr_beat(
                        flags=0x0004,
                        stream_id=line_id,
                        cfg_epoch=1,
                        seq_num=seq,
                        base_idx=t_base,
                        chan_offset=ch_off,
                        n_chans=n_per_line,
                        n_tsteps=tsteps_per_pkt,
                    )
                )
            )
            seq += 1
            flat_iq = []
            for dt in range(tsteps_per_pkt):
                sidx = t_base + dt
                for ch_id in range(ch_off, ch_off + n_per_line):
                    flat_iq.append(iq[ch_id][sidx])
            for b in range(len(flat_iq) // 4):
                w = 0
                for s in range(4):
                    ii, qq = flat_iq[b * 4 + s]
                    w |= _u(ii, 32) << (s * 64)
                    w |= _u(qq, 32) << (s * 64 + 32)
                pbuf.extend(beat256_to_bytes(w))
            packets.append(bytes(pbuf))

    ref_dicts = [
        {
            "ch_id": e.ch_id,
            "line_id": e.line_id,
            "ev_class": e.ev_class,
            "trig_idx": e.trig_idx,
            "peak_idx": e.peak_idx,
            "peak_val": e.peak_val,
            "rise_us": e.rise_us,
            "width_us": e.width_us,
            "raw_width_us": e.raw_width_us,
            "coinc_hits": e.coinc_hits,
            "dt_us": e.dt_from_first_us,
            "sat": int(e.saturated),
        }
        for e in ref_events
    ]
    return packets, ref_dicts


def cmd_ku5p_hil(args: argparse.Namespace) -> int:
    build_dir = Path(args.ku5p_build)
    if args.reprogram:
        rc, out, vio = run_ku5p_vio(build_dir, "program_pcie", args.hw_url)
        print(f"[KU5P program_pcie] rc={rc} USR_ACCESS={vio.get('USR_ACCESS')} lnk={vio.get('lnk')} rstn={vio.get('rstn')}")
        if rc != 0:
            print(out[-2000:])
            return rc
    else:
        rc, out, vio = run_ku5p_vio(build_dir, "phonon_reset", args.hw_url)
        print(f"[KU5P phonon_reset] rc={rc} USR_ACCESS={vio.get('USR_ACCESS')} lnk={vio.get('lnk')} rstn={vio.get('rstn')}")
        if rc != 0:
            print(out[-2000:])
            return rc

    packets, ref_events = build_hil_packets()
    expected_n = len(ref_events)
    print(f"[HIL] Built {len(packets)} AXI-Stream packets, expecting {expected_n} 0xAF20 hardware events.")

    rx_events: List[dict] = []
    rx_err: List[str] = []
    stop_evt = threading.Event()

    def reader_thread() -> None:
        try:
            fd_c2h = os.open("/dev/xdma0_c2h_0", os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            rx_err.append(f"open c2h failed: {exc}")
            return
        try:
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline and len(rx_events) < expected_n:
                r, _, _ = select.select([fd_c2h], [], [], 0.2)
                if not r:
                    if stop_evt.is_set() and time.monotonic() > deadline - (args.timeout - 2.0):
                        break
                    continue
                try:
                    data = os.read(fd_c2h, 4096)
                except BlockingIOError:
                    continue
                if not data:
                    continue
                for off in range(0, len(data), 32):
                    chunk = data[off : off + 32]
                    if len(chunk) == 32:
                        rx_events.append(decode_hw_event(f"{bytes_to_beat256(chunk):064x}"))
        except Exception as exc:  # noqa: BLE001
            rx_err.append(f"c2h read failed: {exc}")
        finally:
            os.close(fd_c2h)

    t_rx = threading.Thread(target=reader_thread, daemon=True)
    t_rx.start()
    time.sleep(0.1)

    t0 = time.monotonic()
    try:
        fd_h2c = os.open("/dev/xdma0_h2c_0", os.O_WRONLY)
    except OSError as exc:
        print(f"[HIL ERROR] Cannot open /dev/xdma0_h2c_0: {exc}")
        return 2
    try:
        for p in packets:
            view = memoryview(p)
            sent = 0
            while sent < len(p):
                n = os.write(fd_h2c, view[sent:])
                if n <= 0:
                    raise OSError("short write to xdma0_h2c_0")
                sent += n
    finally:
        os.close(fd_h2c)
    t_tx_ms = (time.monotonic() - t0) * 1000.0
    stop_evt.set()
    t_rx.join(timeout=args.timeout + 1.0)

    rc_v, _, vio_post = run_ku5p_vio(build_dir, "read", args.hw_url)
    print(f"[HIL TX] Sent {len(packets)} packets in {t_tx_ms:.2f} ms")
    print(f"[KU5P VIO POST] rc={rc_v} {json.dumps(vio_post, sort_keys=True)}")
    if rx_err:
        print(f"[HIL RX ERROR] {rx_err}")
        return 3

    print(f"[HIL RX] Received {len(rx_events)} / {expected_n} events:")
    mismatches = 0
    for i in range(max(len(rx_events), expected_n)):
        got = rx_events[i] if i < len(rx_events) else None
        ref = ref_events[i] if i < len(ref_events) else None
        if got is None or ref is None:
            mismatches += 1
            print(f"  [{i}] COUNT MISMATCH got={got} ref={ref}")
            continue
        ok = (
            got["magic"] == 0xAF20
            and got["ch_id"] == ref["ch_id"]
            and got["line_id"] == ref["line_id"]
            and got["ev_class"] == ref["ev_class"]
            and got["trig_idx"] == ref["trig_idx"]
            and got["peak_idx"] == ref["peak_idx"]
            and got["peak_val"] == ref["peak_val"]
            and got["rise_us"] == ref["rise_us"]
            and got["width_us"] == ref["width_us"]
            and got["raw_width_us"] == ref["raw_width_us"]
            and got["coinc_hits"] == ref["coinc_hits"]
            and got["dt_from_first_us"] == ref["dt_us"]
            and int(got["saturated"]) == ref["sat"]
        )
        tag = "OK" if ok else "MISMATCH"
        if not ok:
            mismatches += 1
        print(
            f"  [{i:02d}] {tag} ch={got['ch_id']:3d} L{got['line_id']} "
            f"{CLASS_NAMES.get(got['ev_class'], str(got['ev_class'])):12s} "
            f"trig={got['trig_idx']:4d} peak={got['peak_val']:7d} hits={got['coinc_hits']} dt={got['dt_from_first_us']}us"
        )

    if mismatches == 0 and len(rx_events) == expected_n:
        print(f"KU5P_LIVE_SILICON_HIL_PASS ({expected_n}/{expected_n} bit-exact 0xAF20 events)")
        return 0
    print(f"KU5P_LIVE_SILICON_HIL_FAIL (mismatches={mismatches}, rx={len(rx_events)}, exp={expected_n})")
    return 1


def cmd_t510_bringup(args: argparse.Namespace) -> int:
    fl = read_jtag_fault_lock()
    if fl is not None:
        print(f"[BLOCKED] JTAG fault lock active: {fl}")
        return 4
    build_dir = Path(args.t510_build)
    bit = build_dir / "t510_phonon_2x128.bit"
    xsa = build_dir / "t510_phonon_2x128.xsa"
    psu_init = build_dir / "psu_init.tcl"
    if not psu_init.exists():
        with zipfile.ZipFile(xsa, "r") as zf:
            zf.extract("psu_init.tcl", path=build_dir)
    tcl = REPO_ROOT / "tcl/t510_phonon_2x128_bringup.tcl"
    cmd = [DEFAULT_XSDB, str(tcl), str(build_dir)]
    with jtag_flock(owner="t510_phonon_bringup"):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    return proc.returncode


def _parse_xsdb_mrd(stdout: str) -> Dict[int, int]:
    regs: Dict[int, int] = {}
    for line in stdout.splitlines():
        m = re.match(r"\s*([0-9A-Fa-f]+):\s+([0-9A-Fa-f]+)", line)
        if m:
            regs[int(m.group(1), 16)] = int(m.group(2), 16)
    return regs


def _sysmon_raw_to_c(raw16: int) -> float:
    return (raw16 & 0xFFFF) * 509.3140064 / 65536.0 - 280.2308787


def _t510_read_regs(hw_url: str, owner: str = "t510_phonon_status") -> Dict[int, int]:
    tcl_text = "\n".join([
        f"connect -url {hw_url}",
        'targets -set -filter {name =~ "PSU"}',
        "configparams force-mem-access 1",
        "puts [mrd 0x80080000 16]",
        "puts [mrd 0xFFA50800 4]",
    ])
    res = run_safe_xsdb(tcl_text, allow_writes=False, owner=owner)
    if not res.get("ok", False):
        raise RuntimeError(f"T510 read failed: {res.get('errors')} {res.get('stderr')}")
    return _parse_xsdb_mrd(str(res.get("stdout", "")))


def _t510_write_ctrl(hw_url: str, val: int, owner: str = "t510_phonon_ctrl") -> Dict[int, int]:
    tcl_text = "\n".join([
        f"connect -url {hw_url}",
        'targets -set -filter {name =~ "PSU"}',
        "configparams force-mem-access 1",
        f"mwr 0x80080000 0x{val:08X}",
        "after 50",
        "puts [mrd 0x80080000 16]",
        "puts [mrd 0xFFA50800 4]",
    ])
    res = run_safe_xsdb(tcl_text, allow_writes=True, owner=owner)
    if not res.get("ok", False):
        raise RuntimeError(f"T510 write failed: {res.get('errors')} {res.get('stderr')}")
    return _parse_xsdb_mrd(str(res.get("stdout", "")))


def cmd_t510_status(args: argparse.Namespace) -> int:
    regs = _t510_read_regs(args.hw_url, owner="t510_phonon_status")
    temp_c = _sysmon_raw_to_c(regs.get(0xFFA50800, 0))
    summary = {
        "ctrl": f"0x{regs.get(0x80080000, 0):08X}",
        "rfclk_100ms": regs.get(0x80080008, 0),
        "version": f"0x{regs.get(0x8008000C, 0):08X}",
        "r3_pkts": regs.get(0x80080020, 0),
        "r3_drops": regs.get(0x80080024, 0),
        "cmac_stat": f"0x{regs.get(0x80080028, 0):08X}",
        "cmac_tx_udp": regs.get(0x8008002C, 0),
        "sat_cnt": regs.get(0x80080030, 0),
        "die_temp_c": round(temp_c, 2),
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


def cmd_t510_safe_off(args: argparse.Namespace) -> int:
    regs = _t510_write_ctrl(args.hw_url, 0x00000000, owner="t510_phonon_safe_off")
    temp_c = _sysmon_raw_to_c(regs.get(0xFFA50800, 0))
    ctrl = regs.get(0x80080000, 0xFFFFFFFF)
    print(f"T510_SAFE_OFF ctrl=0x{ctrl:08X} die_temp_c={temp_c:.2f}")
    return 0 if ctrl == 0 else 1


def cmd_t510_stream(args: argparse.Namespace) -> int:
    stages = [
        ("2x16", 16, 0x00010788, args.short_sec),
        ("2x64", 64, 0x00020B88, args.short_sec),
        ("2x128", 128, 0x00030388, args.full_sec),
    ]
    ku5p_build = Path(args.ku5p_build)
    results = []
    all_ok = True
    try:
        for name, n_tones, ctrl_word, dur_s in stages:
            # Reset KU5P counters cleanly before each stage
            rc, out, vio0 = run_ku5p_vio(ku5p_build, "phonon_reset", args.hw_url)
            if rc != 0:
                print(f"[{name}] KU5P reset failed: {out[-500:]}")
                all_ok = False
                break
            # Pulse DSP reset with target mask, then enable live streaming
            _t510_write_ctrl(args.hw_url, (ctrl_word & ~0x00000008) | 0x00000010, owner=f"t510_rst_{name}")
            r_start = _t510_write_ctrl(args.hw_url, ctrl_word, owner=f"t510_start_{name}")
            t0 = time.monotonic()
            time.sleep(dur_s)
            r_end = _t510_read_regs(args.hw_url, owner=f"t510_end_{name}")
            elapsed = time.monotonic() - t0
            # Stop TX briefly between stages so KU5P VIO snapshot is clean & atomic
            _t510_write_ctrl(args.hw_url, 0x00000000, owner=f"t510_pause_{name}")
            rc2, out2, vio1 = run_ku5p_vio(ku5p_build, "read", args.hw_url)

            d_t510_pkts = (r_end.get(0x80080020, 0) - r_start.get(0x80080020, 0)) & 0xFFFFFFFF
            d_t510_udp = (r_end.get(0x8008002C, 0) - r_start.get(0x8008002C, 0)) & 0xFFFFFFFF
            t510_drops = r_end.get(0x80080024, 0)
            cmac_stat = r_end.get(0x80080028, 0)
            temp_c = _sysmon_raw_to_c(r_end.get(0xFFA50800, 0))

            uok = int(vio1.get("uok", "0"))
            uerr = int(vio1.get("uerr", "0"))
            bfcs = int(vio1.get("bfcs", "0"))
            unc = int(vio1.get("unc", "0"))
            br_in = int(vio1.get("br_in", "0"))
            br_out = int(vio1.get("br_out", "0"))
            br_drop = int(vio1.get("br_drop", "0"))
            ph_pkts = int(vio1.get("ph_pkts", "0"))
            ph_samp = int(vio1.get("ph_samp", "0"))
            ph_bad = int(vio1.get("ph_bad", "0"))
            ph_drop = int(vio1.get("ph_drop", "0"))
            lnk = int(vio1.get("lnk", "0"))
            aln = int(vio1.get("aln", "0"))

            stage_ok = (
                rc2 == 0
                and (cmac_stat & 0x7) == 0x7
                and t510_drops == 0
                and lnk == 1
                and aln == 1
                and bfcs == 0
                and unc == 0
                and uerr == 0
                and br_drop == 0
                and ph_bad == 0
                and ph_drop == 0
                and ph_pkts > 0
                and ph_samp > 0
            )
            if not stage_ok:
                all_ok = False

            rec = {
                "stage": name,
                "n_tones_per_line": n_tones,
                "elapsed_s": round(elapsed, 3),
                "t510_d_pkts": d_t510_pkts,
                "t510_d_udp": d_t510_udp,
                "t510_drops": t510_drops,
                "t510_cmac_stat": f"0x{cmac_stat:08X}",
                "t510_temp_c": round(temp_c, 2),
                "ku5p_lnk": lnk,
                "ku5p_aln": aln,
                "ku5p_bfcs": bfcs,
                "ku5p_unc": unc,
                "ku5p_uok": uok,
                "ku5p_uerr": uerr,
                "ku5p_br_in": br_in,
                "ku5p_br_out": br_out,
                "ku5p_br_drop": br_drop,
                "ku5p_ph_pkts": ph_pkts,
                "ku5p_ph_samp": ph_samp,
                "ku5p_ph_bad": ph_bad,
                "ku5p_ph_drop": ph_drop,
                "ku5p_ph_trig": int(vio1.get("ph_trig", "0")),
                "ku5p_ev_single": int(vio1.get("ev_single", "0")),
                "ku5p_ev_burst": int(vio1.get("ev_burst", "0")),
                "ku5p_ev_glitch": int(vio1.get("ev_glitch", "0")),
                "ok": stage_ok,
            }
            results.append(rec)
            print(f"[STAGE {name}] {json.dumps(rec, sort_keys=True)}")
            if not stage_ok:
                break
    finally:
        try:
            r_off = _t510_write_ctrl(args.hw_url, 0x00000000, owner="t510_phonon_finally_off")
            t_off = _sysmon_raw_to_c(r_off.get(0xFFA50800, 0))
            print(f"[FINALLY SAFE_OFF] ctrl=0x{r_off.get(0x80080000, 0xFFFFFFFF):08X} die_temp_c={t_off:.2f}")
        except Exception as exc:
            print(f"[FINALLY SAFE_OFF ERROR] {exc}", file=sys.stderr)
            all_ok = False
    print("T510_KU5P_LIVE_STREAM_PASS" if all_ok else "T510_KU5P_LIVE_STREAM_FAIL")
    return 0 if all_ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="ApertureForge Phase 2.2 Live-Board 2x128 Phonon Verifier")
    ap.add_argument("--hw-url", default=DEFAULT_HW_URL)
    ap.add_argument("--ku5p-build", default=str(DEFAULT_KU5P_BUILD))
    ap.add_argument("--t510-build", default=str(DEFAULT_T510_BUILD))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_kp = sub.add_parser("ku5p-program")
    p_kp.add_argument("--action", default="program_pcie", choices=["program_pcie", "phonon_reset", "pcie_lpbk", "read"])

    p_hil = sub.add_parser("ku5p-hil")
    p_hil.add_argument("--reprogram", action="store_true", help="Reprogram KU5P SRAM first (requires PCIe rescan afterward)")
    p_hil.add_argument("--timeout", type=float, default=8.0)

    sub.add_parser("t510-bringup")
    sub.add_parser("t510-status")
    sub.add_parser("t510-safe-off")
    p_st = sub.add_parser("t510-stream")
    p_st.add_argument("--short-sec", type=float, default=5.0)
    p_st.add_argument("--full-sec", type=float, default=15.0)

    args = ap.parse_args()
    if args.cmd == "ku5p-program":
        rc, out, vio = run_ku5p_vio(Path(args.ku5p_build), args.action, args.hw_url)
        print(f"rc={rc} {json.dumps(vio, sort_keys=True)}")
        if rc != 0:
            print(out[-2000:])
        return rc
    if args.cmd == "ku5p-hil":
        return cmd_ku5p_hil(args)
    if args.cmd == "t510-bringup":
        return cmd_t510_bringup(args)
    if args.cmd == "t510-status":
        return cmd_t510_status(args)
    if args.cmd == "t510-safe-off":
        return cmd_t510_safe_off(args)
    if args.cmd == "t510-stream":
        return cmd_t510_stream(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
