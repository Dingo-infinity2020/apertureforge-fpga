#!/usr/bin/env python3
"""Formal-entry offline guard & negative-case test suite seeded with Epoch 450 real readbacks.

Exercises `af_sync_multich.run_sync_multich()` (formal_a3=True, physical_dac_banks=8,
expected_t510_version=0xAF510008, gt_rx_lpm=True) with real `af_sync_reader` and
`af_stream_verifier` binaries and a mock `xsdb` emitting authentic Epoch 450 register
dumps (from `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/sysmon_live_epoch450.jsonl`).

Covers:
  1. normal_pass_regression (including baseline-constant 0x5c bit[25] gt_txbuf_err=True)
  2. missing_0x58_uncorr_fec (capture-time monitor)
  3. missing_0x5c_rx_diag (capture-time monitor)
  4. lpm_regressed_to_dfe (capture-time monitor: 0x5c bit[14]=0 while gt_rx_lpm=True)
  5. telemetry_timeout (capture-time monitor exceeds monitor_timeout_s)
  6. telemetry_stale (capture-time monitor stalls beyond monitor_max_stale_s)
  7. temp_oob (capture-time monitor temp > 75.0 C)
  8. vccint_oob (capture-time monitor VCCINT < 0.820 V)
  9. link_unlock (capture-time monitor align_lost_sticky=1 / cmac_rx_aligned=0)
 10. uncorr_fec_increment (capture-time monitor 0x58 increments 0 -> 2)
 11. final_readback_only_lpm_dfe (anomaly only on stop readback)
 12. final_readback_only_missing_0x58 (anomaly only on stop readback)
 13. final_readback_only_uncorr_fec (anomaly only on stop readback)
 14. final_readback_only_vccint_oob (anomaly only on stop readback)
 15. unconfirmed_stop_locks_restart (capture-time fault + stop readback failure -> restart.lock)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import af_sync_multich as mc  # noqa: E402
import test_a3_rf_char_and_guards as base_t  # noqa: E402

DEFAULT_OUT_DIR = Path("/home/dingjl/apertureforge/build/gem-guards-epoch450-20261217-01")
READER_BIN = base_t.READER_MOCK
VERIFIER_BIN = base_t.VERIFIER_BIN

# Authentic Epoch 450 (af-sync-8t8r-300s-20261217-01) readback fixture values
EPOCH450_FIXTURE = {
    "source": "/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/sysmon_live_epoch450.jsonl",
    "version": 0xAF510008,
    "cap_info": 0x08080001,
    "cmac_stat_ok": 0x00000007,
    "link_fault_stat_ok": 0x00000008,
    "rx_diag_stat_ok": 0x020040FF,  # live.gt_rxlpmen=1 (bit14), sticky.gt_txbuf_err=1 (bit25)
    "gt_eq_ctrl_lpm": 0x00000001,
    "rfclk_raw": 0x0249F14E,
    "baseline_t_raw": 0x00009DC8,   # 33.68 C
    "baseline_v_raw": 0x00004851,   # 0.8475 V
    "monitor_t_raw": 0x0000AE3A,    # 66.40 C (epoch 450 peak)
    "monitor_v_raw": 0x00004665,    # 0.8249 V (epoch 450 late-run)
    "stop_t_raw": 0x0000A9DD,       # 57.71 C
    "stop_v_raw": 0x0000483E,       # 0.8466 V
}


def write_epoch450_mock_xsdb(path: Path, *, epoch: int, tx_frames: int, fault_cfg: Dict[str, Any]) -> Path:
    st_path = path.with_suffix(".state.json")
    cfg = {
        "epoch": epoch,
        "tx_frames": tx_frames,
        "base_udp": 17737008,
        "version": EPOCH450_FIXTURE["version"],
        "cap_info": EPOCH450_FIXTURE["cap_info"],
        "cmac_stat": EPOCH450_FIXTURE["cmac_stat_ok"],
        "link_fault_stat": EPOCH450_FIXTURE["link_fault_stat_ok"],
        "rx_diag_stat": EPOCH450_FIXTURE["rx_diag_stat_ok"],
        "gt_eq_ctrl": EPOCH450_FIXTURE["gt_eq_ctrl_lpm"],
        "rfclk_raw": EPOCH450_FIXTURE["rfclk_raw"],
        "baseline_t_raw": EPOCH450_FIXTURE["baseline_t_raw"],
        "baseline_v_raw": EPOCH450_FIXTURE["baseline_v_raw"],
        "monitor_t_raw": EPOCH450_FIXTURE["monitor_t_raw"],
        "monitor_v_raw": EPOCH450_FIXTURE["monitor_v_raw"],
        "stop_t_raw": EPOCH450_FIXTURE["stop_t_raw"],
        "stop_v_raw": EPOCH450_FIXTURE["stop_v_raw"],
        # Fault injection knobs
        "mon_omit_regs": [],
        "mon_override_regs": {},
        "mon_sleep_s": 0.0,
        "mon_t_raw": None,
        "mon_v_raw": None,
        "stop_omit_regs": [],
        "stop_override_regs": {},
        "stop_t_raw_override": None,
        "stop_v_raw_override": None,
        "stop_fail_rc": 0,
    }
    cfg.update(fault_cfg)
    script = f"""#!/usr/bin/env python3
import json, re, sys, time
from pathlib import Path

cfg = {cfg!r}
st_path = Path({str(st_path)!r})
if st_path.exists():
    st = json.loads(st_path.read_text())
else:
    st = {{
        "ctrl": (cfg["epoch"] << 16) | 0x0080,
        "dac_ctrl": 0x00000000,
        "dac_bank": 0x00000007,
        "window_limit": 0x00000000,
        "gt_eq_ctrl": cfg["gt_eq_ctrl"],
        "pkts": 0,
        "started": False,
        "mon_calls": 0,
    }}

tcl = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 and Path(sys.argv[1]).exists() else ""

for line in tcl.splitlines():
    m = re.search(r"mwr\\s+0x([0-9A-Fa-f]+)\\s+0x([0-9A-Fa-f]+)", line)
    if not m:
        continue
    addr = int(m.group(1), 16)
    val = int(m.group(2), 16)
    off = addr - 0x80080000
    if off == 0x00:
        st["ctrl"] = val
        if (val & 0x1) != 0:
            st["started"] = True
            st["pkts"] = cfg["tx_frames"]
    elif off == 0x34:
        st["dac_ctrl"] = val
    elif off == 0x38:
        st["dac_bank"] = val
    elif off == 0x50:
        st["window_limit"] = val
    elif off == 0x64:
        st["gt_eq_ctrl"] = val & 0xFFFFFFF9
    elif 0x10000 <= off < 0x20000:
        bk = str(st["dac_bank"])
        st.setdefault("dac_pages", {{}}).setdefault(bk, {{}})[str(off - 0x10000)] = val
for line in tcl.splitlines():
    m_dow = re.search(r"dow\\s+-data\\s+(\\S+)\\s+0x([0-9A-Fa-f]+)", line)
    if m_dow:
        raw = Path(m_dow.group(1)).read_bytes()
        bk = str(st["dac_bank"])
        pg = st.setdefault("dac_pages", {{}}).setdefault(bk, {{}})
        import struct as _s
        for i in range(min(32, len(raw) // 4)):
            pg[str(i * 4)] = _s.unpack_from("<I", raw, i * 4)[0]

is_post_ctrl = "POST_STOP_REGS_BEGIN" in tcl
is_post_dac = "POST_DAC_REGS_BEGIN" in tcl
is_pre_stop = "PRE_STOP_REGS_BEGIN" in tcl
is_stop = is_post_ctrl or is_post_dac
is_monitor = ("SYSMON_T_RAW" in tcl) and (not is_stop) and st["started"]

if is_stop and cfg["stop_fail_rc"] != 0:
    st_path.write_text(json.dumps(st))
    sys.stderr.write("MOCK_STOP_JTAG_ERROR: DAP unavailable\\n")
    sys.exit(cfg["stop_fail_rc"])

if is_monitor:
    st["mon_calls"] += 1
    if cfg["mon_sleep_s"] > 0:
        time.sleep(cfg["mon_sleep_s"])

def make_reg_map(stage: str):
    running = (st["ctrl"] & 0x1) != 0
    regs = {{
        0x00: st["ctrl"],
        0x04: 0x0000FF00 if running else 0x00000000,
        0x08: cfg["rfclk_raw"],
        0x0C: cfg["version"],
        0x10: 0,
        0x14: 0,
        0x18: 0,
        0x1C: 0,
        0x20: st["pkts"],
        0x24: 0,
        0x28: cfg["cmac_stat"],
        0x2C: cfg["base_udp"] + st["pkts"],
        0x30: 0,
        0x34: st["dac_ctrl"],
        0x38: st["dac_bank"],
        0x3C: cfg["cap_info"],
        0x40: 0,
        0x44: 0,
        0x48: cfg["link_fault_stat"],
        0x4C: 0,
        0x50: st["window_limit"],
        0x54: 0,
        0x58: 0,
        0x5C: cfg["rx_diag_stat"],
        0x60: 0,
        0x64: st["gt_eq_ctrl"],
    }}
    if stage == "monitor":
        for k, v in cfg["mon_override_regs"].items():
            regs[int(k, 0) if isinstance(k, str) else int(k)] = int(v)
        for k in cfg["mon_omit_regs"]:
            regs.pop(int(k, 0) if isinstance(k, str) else int(k), None)
    elif stage == "stop":
        for k, v in cfg["stop_override_regs"].items():
            regs[int(k, 0) if isinstance(k, str) else int(k)] = int(v)
        for k in cfg["stop_omit_regs"]:
            regs.pop(int(k, 0) if isinstance(k, str) else int(k), None)
    return regs

def dump_regs(start_addr: int, count: int, stage: str):
    if 0x80090000 <= start_addr < 0x800A0000:
        bk = str(st["dac_bank"])
        pg = st.get("dac_pages", {{}}).get(bk, {{}})
        for i in range(count):
            a = start_addr + i * 4
            v = pg.get(str(a - 0x80090000), 0)
            print(f"{{a:08X}}:   {{v:08X}}")
        return
    regs = make_reg_map(stage)
    for i in range(count):
        a = start_addr + i * 4
        off = a - 0x80080000
        if off in regs:
            print(f"{{a:08X}}:   {{regs[off]:08X}}")

if is_pre_stop:
    print("PRE_STOP_REGS_BEGIN")
    dump_regs(0x80080000, 26, "pre_stop")
    print("PRE_STOP_REGS_END")
elif is_post_ctrl:
    print("POST_STOP_REGS_BEGIN")
    dump_regs(0x80080000, 26, "stop")
    print("POST_STOP_REGS_END")
    print(f"T510_CTRL=0x{{st['ctrl']:08x}}")
elif is_post_dac:
    print("POST_DAC_REGS_BEGIN")
    dump_regs(0x80080000, 26, "stop")
    print("POST_DAC_REGS_END")
    tr = cfg["stop_t_raw_override"] if cfg["stop_t_raw_override"] is not None else cfg["stop_t_raw"]
    vr = cfg["stop_v_raw_override"] if cfg["stop_v_raw_override"] is not None else cfg["stop_v_raw"]
    print(f"SYSMON_T_RAW={{tr:08x}}")
    print(f"SYSMON_V_RAW={{vr:08x}}")
else:
    stage = "monitor" if is_monitor else "baseline"
    for line in tcl.splitlines():
        m_rd = re.search(r"mrd\\s+(?:-value\\s+)?0x([0-9A-Fa-f]+)(?:\\s+(\\d+))?", line)
        if m_rd:
            dump_regs(int(m_rd.group(1), 16), int(m_rd.group(2) or "1"), stage)
    if "T510_CTRL=" in tcl:
        print(f"T510_CTRL=0x{{st['ctrl']:08x}}")
    if "SYSMON_T_RAW" in tcl:
        if is_monitor:
            tr = cfg["mon_t_raw"] if cfg["mon_t_raw"] is not None else cfg["monitor_t_raw"]
            vr = cfg["mon_v_raw"] if cfg["mon_v_raw"] is not None else cfg["monitor_v_raw"]
        else:
            tr = cfg["baseline_t_raw"]
            vr = cfg["baseline_v_raw"]
        print(f"SYSMON_T_RAW={{tr:08x}}")
        print(f"SYSMON_V_RAW={{vr:08x}}")

st_path.write_text(json.dumps(st))
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def write_slow_reader_wrapper(path: Path, *, stream_file: Path, pace_s: float, finish_cleanly: bool) -> Path:
    """Sync mock reader emitting READY, dripping frames slowly for monitor coverage, then STATS."""
    script = f"""#!/usr/bin/env python3
import signal, sys, time
from pathlib import Path

stop_flag = False
def _h(signum, frame):
    global stop_flag
    stop_flag = True

signal.signal(signal.SIGTERM, _h)
signal.signal(signal.SIGINT, _h)

raw = Path({str(stream_file)!r}).read_bytes()
n_frames = len(raw) // 8032
sys.stderr.write("READY mode=sync read_sz=128512 strict_align=1\\n")
sys.stderr.flush()

chunk = 8032 * 16
n_chunks = max(1, (len(raw) + chunk - 1) // chunk)
delay = ({pace_s} / n_chunks) if {pace_s} > 0 else 0.0
off = 0
reads = 0
while not stop_flag and off < len(raw):
    if delay > 0:
        t0 = time.monotonic()
        while not stop_flag and (time.monotonic() - t0) < delay:
            time.sleep(0.01)
    if stop_flag:
        break
    try:
        sys.stdout.buffer.write(raw[off:off + chunk])
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        break
    off += chunk
    reads += 1

if not {finish_cleanly}:
    while not stop_flag:
        time.sleep(0.02)

reached_end = 1 if (off >= len(raw) and not stop_flag) else 0
sys.stderr.write(
    f"STATS mode=sync reads={{reads}} good={{off // 8032}} bytes_written={{off}} bytes={{off}} frames={{off // 8032}} "
    f"reached_end={{reached_end}} inflight_at_exit=0 timed_out=0 overruns=0 bad_len=0 xdma_frames={{off // 8032}} "
    f"max_gap_ms=0.500 max_read_dur_ms=0.400 max_user_gap_ms=0.050 ring_hwm=16\\n"
)
sys.stderr.flush()
sys.exit(0)
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def run_case(
    base_dir: Path,
    case_name: str,
    *,
    epoch: int,
    fault_cfg: Dict[str, Any],
    pace_s: float = 0.0,
    finish_cleanly: bool = False,
    monitor_interval_s: float = 0.12,
    monitor_timeout_s: float = 1.0,
    monitor_max_stale_s: Optional[float] = 2.0,
    duration_s: float = 0.008,
    n_ts: int = 80,
) -> Dict[str, Any]:
    cdir = base_dir / case_name
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    exp_frames = n_ts * 8
    stream_file = cdir / "stream.bin"
    slots_by_ch = {ch: [256 + ch * 64] for ch in range(8)}
    base_t.write_rf_stream(stream_file, epoch=epoch, n_ts=n_ts, slots_by_ch=slots_by_ch, seed=450 + epoch)

    xsdb_mock = write_epoch450_mock_xsdb(cdir / "mock_xsdb.py", epoch=epoch, tx_frames=exp_frames, fault_cfg=fault_cfg)
    vivado_mock = base_t.write_fake_vivado(cdir / "mock_vivado.py", bridge_in=exp_frames, bridge_out=exp_frames, bridge_drop=0)
    ku5p_check = base_t.KU5P_CHECK_PY

    reader_exec = write_slow_reader_wrapper(cdir / "af_xdma_sync_read_slow_mock", stream_file=stream_file, pace_s=pace_s, finish_cleanly=finish_cleanly)

    adapter = mc.MultiChLiveBoardAdapter(
        n_ch=8,
        xsdb_bin=str(xsdb_mock),
        vivado_bin=str(vivado_mock),
        ku5p_reset_tcl=REPO_ROOT / "tcl" / "ku5p_vio_helper.tcl",
        expected_ku5p_usr_access="0xaf000016",
        physical_dac_banks=8,
        expected_t510_version=0xAF510008,
        rf_loopback_comb=True,
        gt_rx_lpm=True,
        monitor_timeout_s=monitor_timeout_s,
        cmd_timeout_s=2.0,
        stop_timeout_s=2.0,
    )
    state_dir = cdir / "state"
    out_dir = cdir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    sig_str = ",".join(f"{ch}:{256 + ch * 64}:1000" for ch in range(8))

    res = mc.run_sync_multich(
        tag=case_name,
        n_ch=8,
        out_dir=out_dir,
        dev_path=str(stream_file),
        reader_bin=reader_exec,
        verifier_bin=VERIFIER_BIN,
        epoch=epoch,
        duration_s=duration_s,
        dry_run=True,
        live_authorized=False,
        state_dir=state_dir,
        adapter=adapter,
        ku5p_check_py=ku5p_check,
        idle_timeout_s=2.0,
        wall_grace_s=4.0,
        stop_grace_s=2.0,
        monitor_interval_s=monitor_interval_s,
        monitor_max_stale_s=monitor_max_stale_s,
        slice_sec=0.004,
        min_duration_s=0.0001,
        max_duration_s=10.0,
        min_rate_pps=10.0,
        max_rate_pps=1e9,
        expected_start_sample_idx=0,
        expected_end_sample_idx=n_ts - 1,
        expected_rf_signatures=sig_str,
        physical_dac_banks=8,
        formal_a3=True,
        enforce_source_window=True,
        min_vccint_v=0.820,
        max_vccint_v=0.900,
        max_temp_c=75.0,
        vccint_warn_v=0.825,
        temp_warn_c=70.0,
        rf_loopback_comb=True,
    )
    sup = res.get("supervisor_summary") or {}
    st_file = xsdb_mock.with_suffix(".state.json")
    hw_state = json.loads(st_file.read_text()) if st_file.exists() else {}
    return {
        "case": case_name,
        "status": res.get("status"),
        "failed_checks": res.get("failed_checks"),
        "abort_reasons": res.get("abort_reasons"),
        "restart_inhibited": res.get("restart_inhibited"),
        "restart_lock_exists": (state_dir / "sync_diag_lock.json").exists(),
        "ctrl_final_hex": f"0x{hw_state.get('ctrl', -1):08x}" if "ctrl" in hw_state else None,
        "ctrl_idle": ((hw_state.get("ctrl", 1) & 0xF) == 0) if "ctrl" in hw_state else False,
        "dac_ctrl_final_hex": f"0x{hw_state.get('dac_ctrl', -1):08x}" if "dac_ctrl" in hw_state else None,
        "dac_ctrl_zero": ((hw_state.get("dac_ctrl", 1) & 0xFFFF) == 0) if "dac_ctrl" in hw_state else False,
        "reader_reaped": (sup.get("reader_term") is not None and not bool((sup.get("reader_term") or {}).get("still_alive", True))),
        "verifier_reaped": (sup.get("verifier_term") is not None and not bool((sup.get("verifier_term") or {}).get("still_alive", True))),
        "monitor_timing": res.get("monitor_timing"),
        "t510_rx_diag_stop": (adapter.stop_regs.get(0x5C) is not None and mc.decode_t510_rx_diag(adapter.stop_regs)),
        "checks": res.get("checks"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = ap.parse_args()
    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    verdicts: List[Dict[str, Any]] = []

    def check(name: str, cond: bool, info: Dict[str, Any]) -> None:
        tag = "PASS" if cond else "FAIL"
        print(
            f"[{tag}] {name}: status={info['status']} ctrl_idle={info['ctrl_idle']} "
            f"dac_zero={info['dac_ctrl_zero']} reaped=({info['reader_reaped']},{info['verifier_reaped']}) "
            f"lock={info['restart_lock_exists']} abort={info['abort_reasons']} failed={info['failed_checks']}",
            flush=True,
        )
        verdicts.append({"case": name, "passed": bool(cond), "info": info})

    # 1. Normal-path regression with authentic Epoch 450 readbacks (including 0x5c=0x020040ff sticky gt_txbuf_err)
    r1 = run_case(out_root, "01_normal_pass_regression", finish_cleanly=True, epoch=460, fault_cfg={}, pace_s=0.45, monitor_interval_s=0.10, monitor_max_stale_s=2.0)
    mt1 = r1["monitor_timing"] or {}
    diag1 = r1["t510_rx_diag_stop"] or {}
    c1_ok = (
        r1["status"] == "PASS"
        and r1["ctrl_idle"] and r1["dac_ctrl_zero"]
        and r1["reader_reaped"] and r1["verifier_reaped"]
        and not r1["restart_lock_exists"]
        and (mt1.get("valid_polls") or 0) >= 2
        and (diag1.get("sticky") or {}).get("gt_txbuf_err") is True
        and "txbuf_sticky_note" in diag1
    )
    check("01_normal_pass_regression", c1_ok, r1)

    # 2. Missing 0x58 uncorrectable FEC count during capture
    r2 = run_case(out_root, "02_missing_0x58_uncorr_fec", epoch=461, fault_cfg={"mon_omit_regs": [0x58]}, pace_s=1.2)
    c2_ok = (
        r2["status"] == "FAIL"
        and any("missing_t510_rx_fec_uncorr_0x58" in a for a in r2["abort_reasons"])
        and r2["ctrl_idle"] and r2["dac_ctrl_zero"]
        and r2["reader_reaped"] and r2["verifier_reaped"]
        and not r2["restart_lock_exists"]
        and (r2["monitor_timing"] or {}).get("fault_to_stop_confirmed_s") is not None
    )
    check("02_missing_0x58_uncorr_fec", c2_ok, r2)

    # 3. Missing 0x5c diagnostic word during capture
    r3 = run_case(out_root, "03_missing_0x5c_rx_diag", epoch=462, fault_cfg={"mon_omit_regs": [0x5C]}, pace_s=1.2)
    c3_ok = (
        r3["status"] == "FAIL"
        and any("missing_t510_rx_diag_stat_0x5c" in a for a in r3["abort_reasons"])
        and r3["ctrl_idle"] and r3["dac_ctrl_zero"]
        and r3["reader_reaped"] and r3["verifier_reaped"]
        and not r3["restart_lock_exists"]
    )
    check("03_missing_0x5c_rx_diag", c3_ok, r3)

    # 4. LPM readback regressed to DFE (0x5c bit 14 cleared -> 0x020000ff)
    r4 = run_case(out_root, "04_lpm_regressed_to_dfe", epoch=463, fault_cfg={"mon_override_regs": {"0x5c": 0x020000FF}}, pace_s=1.2)
    c4_ok = (
        r4["status"] == "FAIL"
        and any("t510_gt_rx_lpm_regressed_to_dfe" in a for a in r4["abort_reasons"])
        and r4["ctrl_idle"] and r4["dac_ctrl_zero"]
        and r4["reader_reaped"] and r4["verifier_reaped"]
        and not r4["restart_lock_exists"]
    )
    check("04_lpm_regressed_to_dfe", c4_ok, r4)

    # 5. Critical telemetry timeout (monitor poll hangs beyond monitor_timeout_s)
    r5 = run_case(out_root, "05_telemetry_timeout", epoch=464, fault_cfg={"mon_sleep_s": 1.2}, pace_s=1.5, monitor_interval_s=0.10, monitor_timeout_s=0.35, monitor_max_stale_s=5.0)
    c5_ok = (
        r5["status"] == "FAIL"
        and any(("monitor_timeout" in a or "timed_out=True" in a) for a in r5["abort_reasons"])
        and r5["ctrl_idle"] and r5["dac_ctrl_zero"]
        and r5["reader_reaped"] and r5["verifier_reaped"]
        and not r5["restart_lock_exists"]
    )
    check("05_telemetry_timeout", c5_ok, r5)

    # 6. Critical telemetry stale (monitor poll stalls beyond monitor_max_stale_s while under monitor_timeout_s)
    r6 = run_case(out_root, "06_telemetry_stale", epoch=465, fault_cfg={"mon_sleep_s": 1.5}, pace_s=2.0, monitor_interval_s=0.10, monitor_timeout_s=3.0, monitor_max_stale_s=0.45)
    c6_ok = (
        r6["status"] == "FAIL"
        and any("monitor_stale:" in a for a in r6["abort_reasons"])
        and r6["ctrl_idle"] and r6["dac_ctrl_zero"]
        and r6["reader_reaped"] and r6["verifier_reaped"]
        and not r6["restart_lock_exists"]
        and (r6["monitor_timing"] or {}).get("fault_to_stop_confirmed_s") is not None
    )
    check("06_telemetry_stale", c6_ok, r6)

    # 7. Temperature out of bounds (> 75.0 C: 0xB300 ~= 75.95 C)
    r7 = run_case(out_root, "07_temp_oob", epoch=466, fault_cfg={"mon_t_raw": 0x0000B300}, pace_s=1.2)
    c7_ok = (
        r7["status"] == "FAIL"
        and any("sysmon_temp_out_of_range" in a for a in r7["abort_reasons"])
        and r7["ctrl_idle"] and r7["dac_ctrl_zero"]
        and r7["reader_reaped"] and r7["verifier_reaped"]
        and not r7["restart_lock_exists"]
    )
    check("07_temp_oob", c7_ok, r7)

    # 8. VCCINT out of bounds (< 0.820 V: 0x45C0 ~= 0.8174 V)
    r8 = run_case(out_root, "08_vccint_oob", epoch=467, fault_cfg={"mon_v_raw": 0x000045C0}, pace_s=1.2)
    c8_ok = (
        r8["status"] == "FAIL"
        and any("sysmon_vccint_out_of_range" in a for a in r8["abort_reasons"])
        and r8["ctrl_idle"] and r8["dac_ctrl_zero"]
        and r8["reader_reaped"] and r8["verifier_reaped"]
        and not r8["restart_lock_exists"]
    )
    check("08_vccint_oob", c8_ok, r8)

    # 9. Loss of lock (align_lost_sticky=1, cmac_rx_aligned=0, align_lost_cnt=1)
    r9 = run_case(out_root, "09_link_unlock", epoch=468, fault_cfg={"mon_override_regs": {"0x48": 0x00010001, "0x5c": 0x024040F0}}, pace_s=1.2)
    c9_ok = (
        r9["status"] == "FAIL"
        and any("t510_latched_fault" in a for a in r9["abort_reasons"])
        and r9["ctrl_idle"] and r9["dac_ctrl_zero"]
        and r9["reader_reaped"] and r9["verifier_reaped"]
        and not r9["restart_lock_exists"]
    )
    check("09_link_unlock", c9_ok, r9)

    # 10. Uncorrectable FEC increment (0x58: 0 -> 2)
    r10 = run_case(out_root, "10_uncorr_fec_increment", epoch=469, fault_cfg={"mon_override_regs": {"0x58": 2}}, pace_s=1.2)
    c10_ok = (
        r10["status"] == "FAIL"
        and any("t510_rx_fec_uncorr_nonzero:2:delta=2" in a for a in r10["abort_reasons"])
        and r10["ctrl_idle"] and r10["dac_ctrl_zero"]
        and r10["reader_reaped"] and r10["verifier_reaped"]
        and not r10["restart_lock_exists"]
    )
    check("10_uncorr_fec_increment", c10_ok, r10)

    # 11. Final-readback-only anomaly: LPM -> DFE only on stop readback
    r11 = run_case(out_root, "11_final_readback_only_lpm_dfe", finish_cleanly=True, epoch=470, fault_cfg={"stop_override_regs": {"0x5c": 0x020000FF}}, pace_s=0.35)
    c11_ok = (
        r11["status"] == "FAIL"
        and not r11["abort_reasons"]
        and r11["failed_checks"] == ["t510_fault_regs_ok"]
        and r11["ctrl_idle"] and r11["dac_ctrl_zero"]
        and r11["reader_reaped"] and r11["verifier_reaped"]
        and not r11["restart_lock_exists"]
    )
    check("11_final_readback_only_lpm_dfe", c11_ok, r11)

    # 12. Final-readback-only anomaly: missing 0x58 only on stop readback
    r12 = run_case(out_root, "12_final_readback_only_missing_0x58", finish_cleanly=True, epoch=471, fault_cfg={"stop_omit_regs": [0x58]}, pace_s=0.35)
    c12_ok = (
        r12["status"] == "FAIL"
        and not r12["abort_reasons"]
        and r12["failed_checks"] == ["t510_fault_regs_ok"]
        and r12["ctrl_idle"] and r12["dac_ctrl_zero"]
        and r12["reader_reaped"] and r12["verifier_reaped"]
        and not r12["restart_lock_exists"]
    )
    check("12_final_readback_only_missing_0x58", c12_ok, r12)

    # 13. Final-readback-only anomaly: uncorr FEC=3 only on stop readback
    r13 = run_case(out_root, "13_final_readback_only_uncorr_fec", finish_cleanly=True, epoch=472, fault_cfg={"stop_override_regs": {"0x58": 3}}, pace_s=0.35)
    c13_ok = (
        r13["status"] == "FAIL"
        and not r13["abort_reasons"]
        and r13["failed_checks"] == ["t510_fault_regs_ok"]
        and r13["ctrl_idle"] and r13["dac_ctrl_zero"]
        and r13["reader_reaped"] and r13["verifier_reaped"]
        and not r13["restart_lock_exists"]
    )
    check("13_final_readback_only_uncorr_fec", c13_ok, r13)

    # 14. Final-readback-only anomaly: VCCINT < 0.820 V only on stop readback
    r14 = run_case(out_root, "14_final_readback_only_vccint_oob", finish_cleanly=True, epoch=473, fault_cfg={"stop_v_raw_override": 0x000045C0}, pace_s=0.35)
    c14_ok = (
        r14["status"] == "FAIL"
        and not r14["abort_reasons"]
        and r14["failed_checks"] == ["sysmon_ok"]
        and r14["ctrl_idle"] and r14["dac_ctrl_zero"]
        and r14["reader_reaped"] and r14["verifier_reaped"]
        and not r14["restart_lock_exists"]
    )
    check("14_final_readback_only_vccint_oob", c14_ok, r14)

    # 15. Unconfirmed stop must lock restart (restart.lock created)
    r15 = run_case(out_root, "15_unconfirmed_stop_locks_restart", epoch=474, fault_cfg={"mon_override_regs": {"0x58": 1}, "stop_fail_rc": 1}, pace_s=1.2)
    c15_ok = (
        r15["status"] == "FAIL"
        and r15["restart_inhibited"] is True
        and r15["restart_lock_exists"] is True
        and r15["reader_reaped"] and r15["verifier_reaped"]
    )
    check("15_unconfirmed_stop_locks_restart", c15_ok, r15)

    n_pass = sum(1 for v in verdicts if v["passed"])
    summary = {
        "scope": "OFFLINE",
        "fixture": EPOCH450_FIXTURE,
        "total": len(verdicts),
        "passed": n_pass,
        "status": "PASS" if n_pass == len(verdicts) else "FAIL",
        "cases": verdicts,
    }
    (out_root / "epoch450_guards_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"\nEPOCH450 FORMAL-ENTRY GUARDS SUMMARY: {n_pass}/{len(verdicts)} PASS -> {out_root}")
    return 0 if n_pass == len(verdicts) else 1


if __name__ == "__main__":
    sys.exit(main())
