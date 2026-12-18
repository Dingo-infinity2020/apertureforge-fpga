#!/usr/bin/env python3
"""Offline regression suite for:
  1. 600s thermal-diagnostic entry RF excitation (--rf-loopback-comb, 8x16384-word single-tone
     waveforms matching Epoch 450, slots 100..800, source window 0x805B8D7F, sample 0..5,999,999,
     48,000,000 frames / 6,000,000 8-ch epochs, start/mid/end 5s slices).
  2. Manual stop (SIGINT / Ctrl+C and SIGTERM) across prepare, start_stream, and capture phases,
     covering both in-flight control command and stop-readback failure, verifying CTRL idle,
     DAC_CTRL=0, no late restart command, child reaping, restart lock on unconfirmed stop, and
     never passing on manual stop.
  3. Frozen launch-script pre-device rejection gates (missing auth, existing out_dir, missing
     signoff, hash mismatch, stale D0) verifying zero device access before exit.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import af_sync_diag as diag  # noqa: E402
import af_sync_multich as mc  # noqa: E402

DEFAULT_OUT_ROOT = Path("/home/dingjl/apertureforge/build/gem-600s-entry-manual-stop-20261217-02")
DEFAULT_FROZEN_CAND = Path("/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01")
EPOCH_460 = 460
EXPECTED_WINDOW_WORD = 0x805B8D7F  # 0x80000000 | 5999999


def _write_exec(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_fake_xsdb(script_path: Path) -> Path:
    """Stateful fake xsdb subprocess that simulates T510 0xAF510008 registers + DAC BRAM."""
    code = r'''#!/usr/bin/env python3
import json, os, re, struct, sys, time
from pathlib import Path

state_file = Path(os.environ["AF_FAKE_XSDB_STATE"])
tcl_path = Path(sys.argv[1])
tcl = tcl_path.read_text(encoding="utf-8")

def load_state():
    return json.loads(state_file.read_text(encoding="utf-8"))

def save_state(st):
    tmp = state_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    os.replace(tmp, state_file)

st = load_state()
st.setdefault("cmds", [])
st.setdefault("pids", [])
st["pids"].append(os.getpid())

# Classify operation from tcl filename / content
fname = tcl_path.name
op = "unknown"
for tag in [
    "read_baseline", "prepare_global_reset", "prepare_gt_eq", "prepare_capture_window",
    "prepare_dac_bank", "prepare_ch", "start_stream", "monitor_poll",
    "pre_stop_read", "safe_stop_ctrl", "safe_stop_dac",
]:
    if tag in fname:
        op = tag
        break

# Optional trigger signal BEFORE/DURING op
sig_op = st.get("signal_on_op")
sig_num = st.get("signal_num")
sig_mode = st.get("signal_mode", "after_write")  # "inflight_sleep" | "after_write"
target_pid = st.get("target_pid")

if sig_op and sig_op in fname and not st.get("signal_fired"):
    if sig_mode == "inflight_sleep":
        st["signal_fired"] = True
        st["inflight_pid"] = os.getpid()
        st["cmds"].append({"op": fname, "pid": os.getpid(), "phase": "entered_inflight"})
        save_state(st)
        os.kill(int(target_pid), int(sig_num))
        # Simulate slow JTAG command that would write late if not killed
        time.sleep(3.0)
        st = load_state()
        st["late_write_after_kill"] = True
        save_state(st)
        sys.exit(0)

# Fail stop readback if configured
if st.get("fail_stop_readback") and ("safe_stop_ctrl" in fname or "safe_stop_dac" in fname):
    st["cmds"].append({"op": fname, "pid": os.getpid(), "phase": "fail_stop_readback"})
    save_state(st)
    sys.stderr.write("SIMULATED_STOP_READBACK_FAIL\n")
    sys.exit(1)

regs = {int(k): int(v) for k, v in st["regs"].items()}
dac_banks = st.setdefault("dac_banks", {})

# Track whether a stop already occurred to detect any late start write
stop_seen = bool(st.get("stop_seen", False))
if "start_stream" in fname and stop_seen:
    st["late_start_after_stop"] = True

# Process mwr and dow commands
for line in tcl.splitlines():
    line = line.strip()
    m_dow = re.match(r"^dow\s+-data\s+(\S+)\s+(0x[0-9a-fA-F]+)$", line)
    if m_dow:
        bin_p = Path(m_dow.group(1))
        raw = bin_p.read_bytes()
        n_words = len(raw) // 4
        words = list(struct.unpack(f"<{n_words}I", raw)) if n_words else []
        bank = regs.get(0x38, 0)
        dac_banks[str(bank)] = {
            "n_words": n_words,
            "first16": words[:16],
            "last4": words[-4:] if len(words) >= 4 else words,
            "sha256_len": len(raw),
        }
        continue
    m_wr = re.match(r"^mwr\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)$", line)
    if m_wr:
        addr = int(m_wr.group(1), 16)
        val = int(m_wr.group(2), 16)
        off = addr - 0x80080000
        if 0 <= off < 0x100:
            regs[off] = val
            if off == 0x00 and (val & 0x9) != 0:
                if st.get("stop_seen"):
                    st["late_start_after_stop"] = True
                st["stream_started"] = True
                if st.get("add_pkts_on_start"):
                    regs[0x20] = regs.get(0x20, 0) + int(st["add_pkts_on_start"])
        elif 65536 <= off < 131072:
            bank = regs.get(0x38, 0)
            idx = (off - 65536) // 4
            b = dac_banks.setdefault(str(bank), {"n_words": 0, "first16": []})
            while len(b["first16"]) <= idx:
                b["first16"].append(0)
            b["first16"][idx] = val
            b["n_words"] = max(b["n_words"], idx + 1)

if "safe_stop_ctrl" in fname or "safe_stop_dac" in fname:
    st["stop_seen"] = True

st["regs"] = {str(k): int(v) for k, v in regs.items()}
st["cmds"].append({"op": fname, "pid": os.getpid(), "ctrl": f"0x{regs.get(0, 0):08x}", "dac_ctrl": f"0x{regs.get(0x34, 0):08x}"})
save_state(st)

# Emit outputs matching TCL puts commands
for line in tcl.splitlines():
    s = line.strip()
    if s == 'puts "POST_STOP_REGS_BEGIN"' or s == 'puts "POST_DAC_REGS_BEGIN"' or s == 'puts "PRE_STOP_REGS_BEGIN"':
        print(s.split('"')[1])
    elif s == 'puts "POST_STOP_REGS_END"' or s == 'puts "POST_DAC_REGS_END"' or s == 'puts "PRE_STOP_REGS_END"':
        print(s.split('"')[1])
    elif "T510_CTRL=0x%08x" in s:
        print(f"T510_CTRL=0x{regs.get(0, 0):08x}")
    elif "SYSMON_T_RAW=" in s:
        print("SYSMON_T_RAW=0xa375")
    elif "SYSMON_V_RAW=" in s:
        print("SYSMON_V_RAW=0x4847")
    elif "SYSMON_VA_RAW=" in s:
        print("SYSMON_VA_RAW=0x983c")
    elif "SYSMON_VB_RAW=" in s:
        print("SYSMON_VB_RAW=0x4847")
    else:
        m_rd = re.match(r"^puts \[mrd (0x[0-9a-fA-F]+) (\d+)\]$", s)
        if m_rd:
            base = int(m_rd.group(1), 16)
            cnt = int(m_rd.group(2))
            if base == 0x80090000:
                bank = regs.get(0x38, 0)
                f16 = dac_banks.get(str(bank), {}).get("first16", [0] * cnt)
                for i in range(cnt):
                    v = f16[i] if i < len(f16) else 0
                    print(f"{base + i*4:08X}:   {v:08X}")
            else:
                for i in range(cnt):
                    off = (base - 0x80080000) + i * 4
                    v = regs.get(off, 0)
                    print(f"{base + i*4:08X}:   {v:08X}")

# Optional signal AFTER write completed (e.g. right after prepare_ch0_clk)
if sig_op and sig_op in fname and sig_mode == "after_write" and not st.get("signal_fired"):
    st = load_state()
    st["signal_fired"] = True
    save_state(st)
    os.kill(int(target_pid), int(sig_num))
'''
    return _write_exec(script_path, code)


def _make_fake_reader(script_path: Path) -> Path:
    code = r'''#!/usr/bin/env python3
import os, signal, sys, time
running = True
def _stop(_s, _f):
    global running
    running = False
signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)
sys.stderr.write("READY mode=sync strict_align=1 frame_len=8032\n")
sys.stderr.flush()
mode = os.environ.get("AF_FAKE_READER_MODE", "fast")
if mode == "hold":
    t0 = time.monotonic()
    while running and (time.monotonic() - t0) < 15.0:
        time.sleep(0.05)
    sys.stderr.write("STATS good=0 bytes_written=0 seq_gaps=0 overruns=0\n")
    sys.stderr.flush()
    sys.exit(0)
else:
    time.sleep(0.05)
    sys.stderr.write("STATS good=48000000 bytes_written=385536000000 seq_gaps=0 overruns=0\n")
    sys.stderr.flush()
    sys.exit(0)
'''
    return _write_exec(script_path, code)


def _make_fake_verifier(script_path: Path) -> Path:
    code = r'''#!/usr/bin/env python3
import json, os, signal, sys, time
from pathlib import Path

running = True
def _stop(_s, _f):
    global running
    running = False
signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)

args = sys.argv[1:]
json_out = None
slice_dir = None
slice_ranges = None
rf_sigs = None
for i, a in enumerate(args):
    if a == "--json-out" and i + 1 < len(args):
        json_out = Path(args[i + 1])
    elif a == "--slice-dir" and i + 1 < len(args):
        slice_dir = Path(args[i + 1])
    elif a == "--slice-ranges" and i + 1 < len(args):
        slice_ranges = args[i + 1]
    elif a == "--expected-rf-signatures" and i + 1 < len(args):
        rf_sigs = args[i + 1]

mode = os.environ.get("AF_FAKE_READER_MODE", "fast")
if mode == "hold":
    t0 = time.monotonic()
    while running and (time.monotonic() - t0) < 15.0:
        time.sleep(0.05)
    sys.exit(0)

if slice_dir is not None and slice_ranges:
    slice_dir.mkdir(parents=True, exist_ok=True)
    for item in slice_ranges.split(","):
        nm = item.split(":")[0]
        (slice_dir / f"{nm}.bin").write_bytes(b"\x00" * 64)

if json_out is not None:
    payload = {
        "frames_good": 48000000,
        "frames_bad": 0,
        "seq_gaps_b0": 0,
        "epoch_mismatches": 0,
        "rf_id_mismatches": 0,
        "stream_id_mismatches": 0,
        "sample_idx_start": 0,
        "sample_idx_end": 5999999,
        "complete_epochs": 6000000,
        "duration_s": 600.0,
        "rate_pps": 80000.0,
        "throughput_mb_s": 642.56,
        "rf_signatures_ok": True,
        "rf_signatures_arg": rf_sigs,
        "slice_ranges_arg": slice_ranges,
        "status": "PASS",
    }
    json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
sys.exit(0)
'''
    return _write_exec(script_path, code)


def _make_fake_ku5p_check(script_path: Path) -> Path:
    code = r"""#!/usr/bin/env python3
import json, sys
print(json.dumps({
    "ok": True,
    "ku5p": {
        "usr_access": "0xaf000016",
        "rx_pkts": 48000000,
        "tx_pkts": 48000000,
        "drops": 0,
        "crc_err": 0,
        "uncorr_fec": 0,
        "locks": "0x00000007",
    },
}))
sys.exit(0)
"""
    return _write_exec(script_path, code)


def _base_t510_regs(epoch: int = EPOCH_460) -> Dict[str, int]:
    return {
        str(0x00): (epoch << 16) | 0x0080,
        str(0x04): 0x00000000,
        str(0x08): 38400000,
        str(0x0C): 0xAF510008,
        str(0x20): 0,
        str(0x24): 0,
        str(0x28): 0x00000007,
        str(0x2C): 0,
        str(0x34): 0x00000000,
        str(0x38): 0x00000000,
        str(0x3C): 0x08080001,
        str(0x48): 0x00000008,
        str(0x4C): 0x00000000,
        str(0x50): 0x00000000,
        str(0x54): 0x00000000,
        str(0x58): 0x00000000,
        str(0x5C): 0x020040FF,
        str(0x60): 0x00000000,
        str(0x64): 0x00000001,
    }


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        # Check zombie state on Linux
        stat_p = Path(f"/proc/{pid}/stat")
        if stat_p.exists() and " Z " in stat_p.read_text(encoding="utf-8", errors="ignore"):
            return False
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _parse_frozen_launch_args(script_path: Path) -> List[str]:
    text = script_path.read_text(encoding="utf-8")
    # Join backslash-continued lines for exec python3 ...
    lines: List[str] = []
    collecting = False
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("exec python3 "):
            collecting = True
        if collecting:
            if s.endswith("\\"):
                lines.append(s[:-1].strip())
            else:
                lines.append(s)
                break
    cmd_str = " ".join(lines)
    assert cmd_str, f"exec python3 line not found in {script_path}"
    return shlex.split(cmd_str)


def run_part1_entry_rf_regression(out_root: Path, frozen_script: Path) -> Dict[str, Any]:
    case_dir = out_root / "01_entry_600s_rf_comb_regression"
    case_dir.mkdir(parents=True, exist_ok=True)
    argv = _parse_frozen_launch_args(frozen_script)
    assert "--rf-loopback-comb" in argv, "frozen script missing --rf-loopback-comb"
    assert "--reject-existing-out-dir" in argv, "frozen script missing --reject-existing-out-dir"
    assert "--formal-a3" in argv
    assert "--enforce-source-window" in argv
    assert "--gt-rx-lpm" in argv
    epoch_arg = argv[argv.index("--epoch") + 1]
    assert epoch_arg == "$EPOCH" or (epoch_arg.isdigit() and int(epoch_arg) >= 460), (
        f"unexpected --epoch arg in frozen script: {epoch_arg}"
    )
    assert float(argv[argv.index("--duration-s") + 1]) == 600.0
    assert argv[argv.index("--physical-dac-banks") + 1] == "8"
    assert argv[argv.index("--expected-start-sample-idx") + 1] == "0"
    assert argv[argv.index("--expected-end-sample-idx") + 1] == "5999999"
    assert float(argv[argv.index("--slice-sec") + 1]) == 5.0
    exp_sigs = "0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000"
    assert argv[argv.index("--expected-rf-signatures") + 1] == exp_sigs

    fake_xsdb = _make_fake_xsdb(case_dir / "fake_xsdb.py")
    fake_reader = _make_fake_reader(case_dir / "mock_sync_reader.py")
    fake_verifier = _make_fake_verifier(case_dir / "mock_verifier.py")
    fake_ku5p = _make_fake_ku5p_check(case_dir / "fake_ku5p_check.py")
    state_file = case_dir / "xsdb_state.json"
    state_file.write_text(json.dumps({"regs": _base_t510_regs(EPOCH_460), "add_pkts_on_start": 48000000}), encoding="utf-8")

    run_out = case_dir / "run_out"
    state_dir = case_dir / "state"
    env_backup = dict(os.environ)
    try:
        os.environ["AF_FAKE_XSDB_STATE"] = str(state_file)
        os.environ["AF_FAKE_READER_MODE"] = "fast"
        adapter = mc.MultiChLiveBoardAdapter(
            n_ch=8,
            xsdb_bin=str(fake_xsdb),
            ku5p_reset_tcl=None,
            physical_dac_banks=8,
            expected_t510_version=0xAF510008,
            rf_loopback_comb=True,
            gt_rx_lpm=True,
            ch_settle_ms=1,
            cmd_timeout_s=5.0,
            stop_timeout_s=5.0,
            monitor_timeout_s=2.0,
            grace_s=0.3,
        )
        res = mc.run_sync_multich(
            tag="af-sync-8t8r-600s-offline-regression",
            n_ch=8,
            out_dir=run_out,
            dev_path=str(case_dir / "fake_dev"),
            reader_bin=fake_reader,
            verifier_bin=fake_verifier,
            epoch=EPOCH_460,
            duration_s=600.0,
            dry_run=True,
            live_authorized=True,
            adapter=adapter,
            state_dir=state_dir,
            slice_sec=5.0,
            min_duration_s=582.0,
            max_duration_s=618.0,
            min_rate_pps=78000.0,
            max_rate_pps=82000.0,
            expected_start_sample_idx=0,
            expected_end_sample_idx=5999999,
            expected_rf_signatures=exp_sigs,
            physical_dac_banks=8,
            formal_a3=True,
            enforce_source_window=True,
            ku5p_check_py=fake_ku5p,
            rf_loopback_comb=True,
            reject_existing_out_dir=True,
            monitor_interval_s=0.5,
            monitor_max_stale_s=15.0,
        )
    finally:
        os.environ.clear()
        os.environ.update(env_backup)

    st = json.loads(state_file.read_text(encoding="utf-8"))
    dac_banks = st.get("dac_banks", {})
    assert len(dac_banks) == 8, f"expected 8 DAC banks, got {len(dac_banks)}"
    for ch in range(8):
        exp_words = mc.build_rf_loopback_tone_words(ch)
        binfo = dac_banks[str(ch)]
        assert binfo["n_words"] == 16384, f"ch{ch} n_words={binfo['n_words']} != 16384"
        assert binfo["first16"] == list(exp_words[:16]), f"ch{ch} first16 mismatch"
        assert binfo["last4"] == list(exp_words[-4:]), f"ch{ch} last4 mismatch"
    assert adapter.dac_banks_verified == list(range(8)), f"dac_banks_verified={adapter.dac_banks_verified}"
    win_reg = int(st["regs"][str(0x50)])
    assert win_reg == EXPECTED_WINDOW_WORD, f"window reg=0x{win_reg:08x} != 0x{EXPECTED_WINDOW_WORD:08x}"
    assert res["expected_frames"] == 48_000_000
    slices = mc.build_a3_slice_ranges(expected_frames=48_000_000, n_ch=8, slice_sec=5.0, start_sample_idx=0)
    assert slices == [("start", 0, 49999), ("mid", 2975000, 3024999), ("end", 5950000, 5999999)], f"slices={slices}"
    assert (run_out / "slices/start.bin").exists() and (run_out / "slices/mid.bin").exists() and (run_out / "slices/end.bin").exists()
    assert int(st["regs"][str(0x00)]) == ((EPOCH_460 << 16) | 0x0080)
    assert int(st["regs"][str(0x34)]) == 0
    return {
        "case": "01_entry_600s_rf_comb_regression",
        "pass": True,
        "dac_banks_count": len(dac_banks),
        "dac_words_per_bank": 16384,
        "source_window_reg": f"0x{win_reg:08x}",
        "expected_frames": res["expected_frames"],
        "expected_epochs": 6_000_000,
        "slices": slices,
        "rf_signatures": exp_sigs,
        "ctrl_final": f"0x{int(st['regs'][str(0x00)]):08x}",
        "dac_ctrl_final": f"0x{int(st['regs'][str(0x34)]):08x}",
    }


def _run_manual_stop_case(
    out_root: Path,
    case_name: str,
    *,
    sig: int,
    signal_on_op: str,
    signal_mode: str,
    fail_stop_readback: bool = False,
    capture_signal_delay_s: Optional[float] = None,
    signal_at_handoff: bool = False,
) -> Dict[str, Any]:
    case_dir = out_root / case_name
    case_dir.mkdir(parents=True, exist_ok=True)
    fake_xsdb = _make_fake_xsdb(case_dir / "fake_xsdb.py")
    fake_reader = _make_fake_reader(case_dir / "mock_sync_reader.py")
    fake_verifier = _make_fake_verifier(case_dir / "mock_verifier.py")
    fake_ku5p = _make_fake_ku5p_check(case_dir / "fake_ku5p_check.py")
    state_file = case_dir / "xsdb_state.json"
    init_state: Dict[str, Any] = {
        "regs": _base_t510_regs(EPOCH_460),
        "signal_on_op": signal_on_op if capture_signal_delay_s is None else None,
        "signal_num": int(sig),
        "signal_mode": signal_mode,
        "target_pid": os.getpid(),
        "fail_stop_readback": fail_stop_readback,
    }
    state_file.write_text(json.dumps(init_state), encoding="utf-8")

    run_out = case_dir / "run_out"
    state_dir = case_dir / "state"
    lock_file = state_dir / "sync_diag_lock.json"

    timer: Optional[threading.Timer] = None
    if capture_signal_delay_s is not None:
        timer = threading.Timer(capture_signal_delay_s, lambda: os.kill(os.getpid(), sig))
        timer.daemon = True
        timer.start()

    env_backup = dict(os.environ)
    try:
        os.environ["AF_FAKE_XSDB_STATE"] = str(state_file)
        os.environ["AF_FAKE_READER_MODE"] = "hold"
        adapter = mc.MultiChLiveBoardAdapter(
            n_ch=8,
            xsdb_bin=str(fake_xsdb),
            ku5p_reset_tcl=None,
            physical_dac_banks=8,
            expected_t510_version=0xAF510008,
            rf_loopback_comb=False,
            gt_rx_lpm=True,
            ch_settle_ms=1,
            cmd_timeout_s=4.0,
            stop_timeout_s=3.0,
            monitor_timeout_s=2.0,
            grace_s=0.3,
        )
        def signal_during_slice_setup(*args, **kwargs):
            state = json.loads(state_file.read_text(encoding="utf-8"))
            assert state["regs"][str(0x34)] == 0xff, "handoff must follow the full DAC ramp"
            os.kill(os.getpid(), sig)
            return plan_slices(*args, **kwargs)

        plan_slices = mc.build_a3_slice_ranges
        with patch.object(
            mc, "build_a3_slice_ranges",
            signal_during_slice_setup if signal_at_handoff else plan_slices,
        ):
            res = mc.run_sync_multich(
                tag=case_name,
                n_ch=8,
                out_dir=run_out,
                dev_path=str(case_dir / "fake_dev"),
                reader_bin=fake_reader,
                verifier_bin=fake_verifier,
                epoch=EPOCH_460,
                duration_s=10.0,
                dry_run=True,
                live_authorized=True,
                adapter=adapter,
                state_dir=state_dir,
                physical_dac_banks=8,
                formal_a3=True,
                enforce_source_window=True,
                ku5p_check_py=fake_ku5p,
                min_duration_s=9.0,
                max_duration_s=11.0,
                min_rate_pps=78000.0,
                max_rate_pps=82000.0,
                expected_start_sample_idx=0,
                expected_end_sample_idx=99999,
                expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
                monitor_interval_s=0.15,
                monitor_max_stale_s=10.0,
                stop_grace_s=0.5,
            )
    finally:
        if timer is not None:
            timer.cancel()
        os.environ.clear()
        os.environ.update(env_backup)

    # Give OS a moment to reap exited processes, then check all spawned fake_xsdb PIDs
    time.sleep(0.1)
    st = json.loads(state_file.read_text(encoding="utf-8"))
    alive_pids = [p for p in st.get("pids", []) if _pid_alive(int(p))]
    ctrl_val = int(st["regs"][str(0x00)])
    dac_val = int(st["regs"][str(0x34)])
    late_start = bool(st.get("late_start_after_stop", False))
    late_write_after_kill = bool(st.get("late_write_after_kill", False))
    lock_exists = lock_file.exists()

    assert res.get("status") != "PASS", f"{case_name}: must NOT pass on manual stop"
    reason_blob = json.dumps({"reason": res.get("reason"), "abort_reasons": res.get("abort_reasons")})
    assert "manual_stop_" in reason_blob, f"{case_name}: expected manual_stop_ in reason/abort_reasons, got {reason_blob}"
    if capture_signal_delay_s is None and not signal_at_handoff:
        assert st.get("signal_fired") is True, f"{case_name}: signal never fired on {signal_on_op}! cmds={[c['op'] for c in st.get('cmds', [])]}"
    if fail_stop_readback:
        assert any(c.get("phase") == "fail_stop_readback" for c in st.get("cmds", [])), f"{case_name}: safe_stop was never invoked!"
    else:
        assert st.get("stop_seen") is True, f"{case_name}: safe_stop was never invoked!"
    assert not late_start, f"{case_name}: late start detected after stop!"
    assert not late_write_after_kill, f"{case_name}: killed inflight cmd wrote late!"
    assert not alive_pids, f"{case_name}: unreaped control child pids={alive_pids}"
    assert not adapter.has_unreaped_control_child(), f"{case_name}: adapter reports unreaped control child"

    if fail_stop_readback:
        assert res.get("restart_inhibited") is True, f"{case_name}: expected restart_inhibited=True"
        assert lock_exists, f"{case_name}: expected sync_diag_lock.json to exist"
    else:
        assert (ctrl_val & diag.CTRL_ACTIVE_BITS_MASK) == 0, f"{case_name}: CTRL not idle: 0x{ctrl_val:08x}"
        assert dac_val == 0, f"{case_name}: DAC_CTRL not zero: 0x{dac_val:08x}"
        assert res.get("restart_inhibited") is False, f"{case_name}: unexpected restart_inhibited=True"
        assert not lock_exists, f"{case_name}: unexpected lockfile on confirmed stop"

    if signal_at_handoff:
        assert res.get("manual_stop_phase") == "capture"
        assert res.get("supervisor_summary") is None
        assert not any(c["op"] == "start_stream" for c in st.get("cmds", []))

    return {
        "case": case_name,
        "pass": True,
        "signal": "SIGINT" if sig == signal.SIGINT else "SIGTERM",
        "status": res.get("status"),
        "reason": res.get("reason") or res.get("abort_reasons"),
        "ctrl_final": f"0x{ctrl_val:08x}",
        "dac_ctrl_final": f"0x{dac_val:08x}",
        "restart_inhibited": res.get("restart_inhibited"),
        "lock_exists": lock_exists,
        "late_start_after_stop": late_start,
        "late_write_after_kill": late_write_after_kill,
        "alive_control_pids": alive_pids,
    }


def run_part3_predevice_gates(out_root: Path, frozen_cand: Path) -> List[Dict[str, Any]]:
    frozen_script = frozen_cand / "field/capture_600s_thermal_diag.sh"
    results: List[Dict[str, Any]] = []

    def _invoke(
        name: str,
        env_overrides: Dict[str, Optional[str]],
        out_dir: Path,
        extra_args: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        # Sentinel dir to verify python3 / device is NEVER invoked
        sentinel = out_root / f"{name}_device_touched.flag"
        sentinel.unlink(missing_ok=True)
        env = dict(os.environ)
        env["AF_OUT_DIR"] = str(out_dir)
        env["AF_TEST_TOUCH_SENTINEL"] = str(sentinel)
        for k, v in env_overrides.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        p = subprocess.run(
            ["bash", str(frozen_script), *(extra_args or [])],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert p.returncode != 0, f"{name}: expected non-zero exit, got 0\nstdout={p.stdout}\nstderr={p.stderr}"
        assert not sentinel.exists(), f"{name}: device/python was touched before gate!"
        return {
            "case": name,
            "pass": True,
            "returncode": p.returncode,
            "device_touched": sentinel.exists(),
            "stderr_tail": (p.stderr or p.stdout).strip().splitlines()[-1] if (p.stderr or p.stdout).strip() else "",
        }

    # 1. Missing auth
    results.append(_invoke(
        "pre_01_missing_auth",
        {"LIVE_THERMAL_DIAG_AUTHORIZED": None, "AF_SIGNOFF_CAND_DIR": str(frozen_cand)},
        out_root / "pre_01_out_should_not_exist",
    ))

    # 2. Existing out_dir
    ex_dir = out_root / "pre_02_existing_dir"
    ex_dir.mkdir(parents=True, exist_ok=True)
    results.append(_invoke(
        "pre_02_existing_out_dir",
        {"LIVE_THERMAL_DIAG_AUTHORIZED": "1", "AF_SIGNOFF_CAND_DIR": str(frozen_cand)},
        ex_dir,
    ))

    # 3. Missing signoff
    no_signoff = Path("/home/dingjl/apertureforge/build") / f"gem-neg-nosignoff-{os.getpid()}"
    no_signoff.mkdir(parents=True, exist_ok=True)
    try:
        results.append(_invoke(
            "pre_03_missing_signoff",
            {"LIVE_THERMAL_DIAG_AUTHORIZED": "1", "AF_SIGNOFF_CAND_DIR": str(no_signoff)},
            out_root / "pre_03_out_should_not_exist",
        ))
    finally:
        shutil.rmtree(no_signoff, ignore_errors=True)

    # 4. Hash mismatch (tampered host_sources hash in copied candidate)
    bad_hash_cand = Path("/home/dingjl/apertureforge/build") / f"gem-neg-badhash-{os.getpid()}"
    shutil.copytree(frozen_cand, bad_hash_cand, symlinks=True)
    try:
        sf = bad_hash_cand / "a3-short-signoff.json"
        data = json.loads(sf.read_text(encoding="utf-8"))
        data["host_sources"]["scripts/af_sync_multich.py"] = "0" * 64
        sf.write_text(json.dumps(data, indent=2), encoding="utf-8")
        results.append(_invoke(
            "pre_04_hash_mismatch",
            {"LIVE_THERMAL_DIAG_AUTHORIZED": "1", "AF_SIGNOFF_CAND_DIR": str(bad_hash_cand)},
            out_root / "pre_04_out_should_not_exist",
        ))
    finally:
        shutil.rmtree(bad_hash_cand, ignore_errors=True)

    # 5. Stale D0 (invoke frozen script pointing AF_PREFLIGHT_CMD to a wrapper that simulates stale D0 via af.py on mutated copy)
    # Better: create a minimal temp copy of repo's af_dma_supervisor.py? No—never touch real repo!
    # Instead test actual `agent-brief.mjs` D0 gate with a simulated stale D0 status via a tiny node probe AND via frozen script
    # pointing to a temp worktree/copy of repo where af_dma_supervisor.py has 1 extra comment line so real `af.py status` reports D0 stale!
    stale_repo = Path(tempfile.mkdtemp(prefix="af_stale_d0_wt_"))
    shutil.rmtree(stale_repo)
    subprocess.run(
        ["git", "-C", str(REPO_ROOT), "worktree", "add", "--detach", str(stale_repo), "HEAD"],
        check=True, capture_output=True, text=True,
    )
    try:
        sup_f = stale_repo / "scripts/af_dma_supervisor.py"
        sup_f.write_text(sup_f.read_text(encoding="utf-8") + "\n# synthetic_stale_d0_probe\n", encoding="utf-8")
        # Also test with matching signoff host_sources so failure is strictly from D0 stale (not host_sources hash)
        stale_cand = Path("/home/dingjl/apertureforge/build") / f"gem-neg-staled0-{os.getpid()}"
        shutil.copytree(frozen_cand, stale_cand, symlinks=True)
        try:
            import hashlib as _hl
            sf = stale_cand / "a3-short-signoff.json"
            sdata = json.loads(sf.read_text(encoding="utf-8"))
            for rel in list(sdata.get("host_sources", {}).keys()):
                target_f = stale_repo / rel
                if not target_f.exists() and (REPO_ROOT / rel).exists():
                    target_f.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(REPO_ROOT / rel, target_f)
                sdata["host_sources"][rel] = _hl.sha256(target_f.read_bytes()).hexdigest()
            sf.write_text(json.dumps(sdata, indent=2), encoding="utf-8")
            results.append(_invoke(
                "pre_05_d0_stale",
                {
                    "LIVE_THERMAL_DIAG_AUTHORIZED": "1",
                    "AF_SIGNOFF_CAND_DIR": str(stale_cand),
                    "AF_REPO_ROOT": str(stale_repo),
                },
                out_root / "pre_05_out_should_not_exist",
            ))
        finally:
            shutil.rmtree(stale_cand, ignore_errors=True)
    finally:
        subprocess.run(
            ["git", "-C", str(REPO_ROOT), "worktree", "remove", "--force", str(stale_repo)],
            capture_output=True, text=True,
        )

    # 6. S1: Frozen launcher rejects --no-stage-capture override before touching hardware
    results.append(_invoke(
        "pre_06_reject_no_stage_capture",
        {"LIVE_THERMAL_DIAG_AUTHORIZED": "1", "AF_SIGNOFF_CAND_DIR": str(frozen_cand)},
        out_root / "pre_06_out_should_not_exist",
        extra_args=["--no-stage-capture"],
    ))

    # 7. S1: Frozen launcher rejects arbitrary threshold override (--min-vccint-v 0.5)
    results.append(_invoke(
        "pre_07_reject_override_vccint",
        {"LIVE_THERMAL_DIAG_AUTHORIZED": "1", "AF_SIGNOFF_CAND_DIR": str(frozen_cand)},
        out_root / "pre_07_out_should_not_exist",
        extra_args=["--min-vccint-v", "0.5"],
    ))

    return results


def main() -> int:
    out_root = Path(os.environ.get("AF_TEST_OUT_ROOT", str(DEFAULT_OUT_ROOT)))
    frozen_cand = Path(os.environ.get("AF_FROZEN_CAND", str(DEFAULT_FROZEN_CAND)))
    frozen_script = frozen_cand / "field/capture_600s_thermal_diag.sh"
    out_root.mkdir(parents=True, exist_ok=True)

    results: List[Dict[str, Any]] = []

    # Part 1: 600s entry RF comb regression
    r1 = run_part1_entry_rf_regression(out_root, frozen_script)
    results.append(r1)
    print(f"[PASS] {r1['case']} (8x{r1['dac_words_per_bank']}w, win={r1['source_window_reg']})")

    # Part 2: Manual stop matrix (8 cases)
    manual_specs = [
        ("02_sigint_prepare_after_ch0", signal.SIGINT, "prepare_ch0_clk", "after_write", False, None),
        ("03_sigterm_prepare_inflight_cmd", signal.SIGTERM, "prepare_ch1_clk", "inflight_sleep", False, None),
        ("04_sigint_prepare_stop_readback_fail", signal.SIGINT, "prepare_ch0_clk", "after_write", True, None),
        ("05_sigint_start_stream_inflight_cmd", signal.SIGINT, "start_stream", "inflight_sleep", False, None),
        ("06_sigterm_start_stream_stop_readback_fail", signal.SIGTERM, "start_stream", "inflight_sleep", True, None),
        ("07_sigint_capture_inflight_monitor_cmd", signal.SIGINT, "monitor_poll", "inflight_sleep", False, None),
        ("08_sigterm_capture_normal_stop", signal.SIGTERM, "", "after_write", False, 1.2),
        ("09_sigterm_capture_stop_readback_fail", signal.SIGTERM, "", "after_write", True, 1.2),
    ]
    for name, sig, op, mode, fail_rb, cap_delay in manual_specs:
        r = _run_manual_stop_case(
            out_root, name, sig=sig, signal_on_op=op, signal_mode=mode,
            fail_stop_readback=fail_rb, capture_signal_delay_s=cap_delay,
        )
        results.append(r)
        print(f"[PASS] {name}: sig={r['signal']} ctrl={r['ctrl_final']} dac={r['dac_ctrl_final']} lock={r['lock_exists']}")

    for sig, fail_readback in ((signal.SIGINT, False), (signal.SIGTERM, False), (signal.SIGTERM, True)):
        name = f"handoff_{sig.name.lower()}_{'unconfirmed' if fail_readback else 'confirmed'}"
        r = _run_manual_stop_case(
            out_root, name, sig=sig, signal_on_op="", signal_mode="after_write",
            signal_at_handoff=True, fail_stop_readback=fail_readback,
        )
        results.append(r)
        print(f"[PASS] {name}: ctrl={r['ctrl_final']} dac={r['dac_ctrl_final']} lock={r['lock_exists']}")

    # Part 3: Frozen launch script pre-device rejection gates (5 cases)
    p3_res = run_part3_predevice_gates(out_root, frozen_cand)
    for r in p3_res:
        results.append(r)
        print(f"[PASS] {r['case']}: rc={r['returncode']} device_touched={r['device_touched']}")

    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r.get("pass")),
        "failed": sum(1 for r in results if not r.get("pass")),
        "frozen_cand": str(frozen_cand),
        "cases": results,
    }
    (out_root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"ALL_DONE: {summary['passed']}/{summary['total']} PASS -> {out_root / 'summary.json'}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
