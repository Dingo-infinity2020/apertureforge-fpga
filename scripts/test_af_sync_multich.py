#!/usr/bin/env python3
"""Offline verification suite for scripts/af_sync_multich.py (1-CH, 4-CH, 8-CH)."""
import json
import os
import struct
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import af_sync_multich as mch  # noqa: E402

MAINT_DIR = Path("/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf")
VERIFIER_BIN = MAINT_DIR / "af_a0_verify"
import subprocess as _sp


def make_icd_frame(seq: int, sample_idx: int, rf_ch: int, epoch: int) -> bytes:
    """Build one valid 8,032-byte ICD v1.2 single-board frame."""
    n_tones = 1000
    hdr = struct.pack(
        "<HHIQHHHHHHI",
        0,                      # stream_id (single-board)
        3,                      # flags: PKT_TYPE_ARRAY_TOD = 3
        seq & 0xFFFFFFFF,       # seq_num
        sample_idx,             # sample_idx
        epoch & 0xFFFF,         # cfg_epoch
        rf_ch * n_tones,        # chan_offset
        n_tones,                # n_chans = 1000
        1,                      # n_time_steps = 1
        2,                      # sample_fmt = FMT_INT32_IQ
        rf_ch,                  # rf_ch_id
        0,                      # pps_sec
    )
    assert len(hdr) == 32
    val = ((seq + 1) * 17 + (rf_ch + 1) * 31) & 0x7FFF
    payload = struct.pack("<ii", val, -val) * n_tones
    return hdr + payload




def make_a3_icd_frame(seq: int, sample_idx: int, rf_ch: int, epoch: int, *, sig_ch: int = -1) -> bytes:
    """Build one valid 8,032-byte ICD v1.2 frame with a distinct per-channel tone peak at slot (sig_ch+1)*10."""
    n_tones = 1000
    hdr = struct.pack(
        "<HHIQHHHHHHI",
        0, 3, seq & 0xFFFFFFFF, sample_idx, epoch & 0xFFFF,
        rf_ch * n_tones, n_tones, 1, 2, rf_ch, 0,
    )
    eff_ch = rf_ch if sig_ch < 0 else sig_ch
    own_slot = (eff_ch + 1) * 10
    bg = ((seq + 1) * 13 + (rf_ch + 1) * 7) & 0xFF
    peak = 20000 + ((seq * 19 + rf_ch * 101) & 0xFFF)
    words = []
    for s in range(n_tones):
        if s == own_slot:
            words.append(struct.pack("<ii", peak, -peak // 2))
        else:
            words.append(struct.pack("<ii", bg + (s & 0xF), -(bg + (s & 0xF))))
    return hdr + b"".join(words)


def start_a3_fifo_writer(
    fifo: Path,
    n_ch: int,
    n_ts: int,
    epoch: int,
    *,
    start_sidx: int = 0,
    swap_ch01: bool = False,
    pace_s: float = 0.0,
    delay_s: float = 0.15,
) -> threading.Thread:
    os.mkfifo(fifo)
    def _run():
        with open(fifo, "wb") as f:
            time.sleep(delay_s)
            seq = 0
            for idx in range(n_ts):
                sidx = start_sidx + idx
                for ch in range(n_ch):
                    sig_ch = (1 - ch) if (swap_ch01 and ch in (0, 1)) else ch
                    f.write(make_a3_icd_frame(seq, sidx, ch, epoch, sig_ch=sig_ch))
                    seq += 1
                f.flush()
                if pace_s > 0.0 and idx + 1 < n_ts:
                    time.sleep(pace_s)
    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return t


def make_fake_xsdb(path: Path) -> None:
    path.write_text(
        """#!/usr/bin/env python3
import json, os, re, sys, time
from pathlib import Path

state_p = Path(os.environ["MCH_XSDB_STATE"])
ledger_p = Path(os.environ["MCH_XSDB_LEDGER"])
fault = os.environ.get("MCH_XSDB_FAULT", "ok")
ver = int(os.environ.get("MCH_XSDB_VERSION", "0xaf510004"), 16)
cap = int(os.environ.get("MCH_XSDB_CAP_INFO", "0x08080001"), 16)
tx_frames = int(os.environ.get("MCH_XSDB_TX_FRAMES", "0"))
tail_frames = int(os.environ.get("MCH_XSDB_TAIL_FRAMES", "0"))
omit_pre_stop = os.environ.get("MCH_XSDB_OMIT_PRE_STOP", "0") == "1"
pre_stop_err = os.environ.get("MCH_XSDB_PRE_STOP_ERR", "0") == "1"
pre_stop_sleep_s = float(os.environ.get("MCH_XSDB_PRE_STOP_SLEEP_S", "0"))
pre_stop_epoch_ov = os.environ.get("MCH_XSDB_PRE_STOP_EPOCH", "")
pre_stop_ctrl_low_ov = os.environ.get("MCH_XSDB_PRE_STOP_CTRL_LOW", "")
stop_fail = os.environ.get("MCH_XSDB_STOP_FAIL", "0") == "1"
stop_ctrl_fail = os.environ.get("MCH_XSDB_STOP_CTRL_FAIL", "0") == "1"
stop_dac_fail = os.environ.get("MCH_XSDB_STOP_DAC_FAIL", "0") == "1"
mon_sleep_s = float(os.environ.get("MCH_XSDB_MON_SLEEP_S", "0"))
tcl = Path(sys.argv[1]).read_text(encoding="utf-8")

st = json.loads(state_p.read_text()) if state_p.exists() else {
    "ctrl": 0x000F0080, "dac_ctrl": 0x00000000, "dac_bank": 0, "banks": {}, "tx_pkts": 0x100, "poll_n": 0
}
has_pre_stop_marker = "PRE_STOP_REGS_BEGIN" in tcl
has_post_stop_marker = "POST_STOP_REGS_BEGIN" in tcl

csr_read = re.search(r"mrd\\s+0x80080000\\s+(\\d+)", tcl)
csr_words = int(csr_read.group(1)) if csr_read else 21

def print_csr(line):
    offset = int(line.split(":")[0], 16) - 0x80080000
    if offset < 4 * csr_words:
        print(line)

def _print_regs(ctrl_v, tx_v, dac_v, bank_v):
    print_csr(f"80080000:   {ctrl_v:08X}")
    print_csr("80080004:   00000000")
    print_csr("80080008:   0249F0A6")
    print_csr(f"8008000C:   {ver:08X}")
    print_csr(f"80080020:   {tx_v:08X}")
    print_csr("80080024:   00000000")
    print_csr("80080028:   00000007")
    print_csr(f"8008002C:   {tx_v:08X}")
    print_csr(f"80080034:   {dac_v:08X}")
    print_csr(f"80080038:   {bank_v:08X}")
    print_csr(f"8008003C:   {cap:08X}")
    if ver >= 0xaf510007:
        print_csr(f"80080050:   {st.get('capture_limit', 0):08X}")
    if fault != "missing_fault_regs":
        lfs_out = st.get("link_fault_stat", 0x00000008)
        sidx_out = st.get("fault_first_sidx", 0x00000000)
        print_csr(f"80080048:   {lfs_out:08X}")
        print_csr(f"8008004C:   {sidx_out:08X}")

has_post_dac_marker = "POST_DAC_REGS_BEGIN" in tcl
if has_pre_stop_marker:
    if pre_stop_err:
        print("TCL_ERROR: pre_stop mrd failed", file=sys.stderr)
        sys.exit(1)
    if pre_stop_sleep_s > 0:
        time.sleep(pre_stop_sleep_s)
    if not omit_pre_stop:
        hi_pre = (int(pre_stop_epoch_ov) << 16) if pre_stop_epoch_ov else (st["ctrl"] & 0xFFFF0000)
        lo_pre = (int(pre_stop_ctrl_low_ov, 16) & 0xFFFF) if pre_stop_ctrl_low_ov else (st["ctrl"] & 0xFFFF)
        ctrl_pre = hi_pre | lo_pre
        print("PRE_STOP_REGS_BEGIN")
        _print_regs(ctrl_pre, st.get("tx_pkts", 0x100), st.get("dac_ctrl", 0), st["dac_bank"])
        print("PRE_STOP_REGS_END")
    sys.exit(0)
if (stop_fail or stop_ctrl_fail) and has_post_stop_marker:
    print("TCL_ERROR: safe_stop_ctrl mwr failed", file=sys.stderr)
    sys.exit(1)
if (stop_fail or stop_dac_fail) and has_post_dac_marker:
    print("TCL_ERROR: safe_stop_dac mwr failed", file=sys.stderr)
    sys.exit(1)
if mon_sleep_s > 0 and ("mwr " not in tcl) and ("SYSMON_T_RAW" in tcl) and (not has_post_stop_marker) and (not has_post_dac_marker):
    time.sleep(mon_sleep_s)

mrd_page_cnt = None
mrd_bank = False
for line in tcl.splitlines():
    m = re.match(r"\\s*mwr\\s+(0x[0-9a-fA-F]+)\\s+(0x[0-9a-fA-F]+)", line)
    if m:
        addr, val = int(m.group(1), 16), int(m.group(2), 16)
        if addr == 0x80080000:
            was_running = (st["ctrl"] & 0x0009) == 0x0009
            st["ctrl"] = val
            if (val & 0x0009) == 0x0009 and tx_frames > 0:
                st["tx_pkts"] = 0x100 + tx_frames
            elif was_running and (val & 0x0008) == 0 and tail_frames > 0:
                st["tx_pkts"] = st.get("tx_pkts", 0x100) + tail_frames
            with ledger_p.open("a") as f:
                f.write(json.dumps({"event": "ctrl_mwr", "val": f"0x{val:08x}"}) + "\\n")
        elif addr == 0x80080034:
            if fault == "stop_dac_ctrl_nonzero" and val == 0 and st.get("dac_ctrl", 0) != 0:
                pass
            else:
                st["dac_ctrl"] = val & 0xFFFF
            with ledger_p.open("a") as f:
                f.write(json.dumps({"event": "dac_ctrl_mwr", "val": f"0x{st['dac_ctrl']:08x}"}) + "\\n")
        elif addr == 0x80080050:
            if fault != "capture_limit_write_ignored":
                st["capture_limit"] = val
        elif addr == 0x80080038:
            st["dac_bank"] = val & 0x7
        elif 0x80090000 <= addr < 0x800A0000:
            b = str(st["dac_bank"])
            st["banks"].setdefault(b, {})[str(addr - 0x80090000)] = val
    m2 = re.search(r"mrd\\s+0x80080038\\s+1", line)
    if m2:
        mrd_bank = True
    m3 = re.search(r"mrd\\s+0x80090000\\s+(\\d+)", line)
    if m3:
        mrd_page_cnt = int(m3.group(1))

state_p.write_text(json.dumps(st))
t_raw = 0x9D60   # ~32.87 C
v_raw = 0x4866   # ~0.8484 V
if fault == "overtemp" and (st["ctrl"] & 0x0008):
    t_raw = 0xC800  # ~117 C -> must abort!
elif fault == "undervolt" and (st["ctrl"] & 0x0008):
    v_raw = 0x3800  # ~0.656 V -> must abort!

dac_ctrl_out = st.get("dac_ctrl", 0)
if fault == "dac_ctrl_mismatch" and dac_ctrl_out != 0:
    dac_ctrl_out = 0x00000001 if dac_ctrl_out != 1 else 0x00000002

bank_out = (st["dac_bank"] ^ 1) if fault == "wrong_bank_rb" else st["dac_bank"]
if has_post_stop_marker:
    print("POST_STOP_REGS_BEGIN")
elif has_post_dac_marker:
    print("POST_DAC_REGS_BEGIN")
_print_regs(st["ctrl"], st.get("tx_pkts", 0x100), dac_ctrl_out, bank_out)
if has_post_stop_marker:
    print("POST_STOP_REGS_END")
elif has_post_dac_marker:
    print("POST_DAC_REGS_END")
if mrd_bank:
    print(f"80080038:   {bank_out:08X}")
if mrd_page_cnt is not None:
    b_map = st["banks"].get(str(st["dac_bank"]), {})
    for idx in range(mrd_page_cnt):
        w = b_map.get(str(idx * 4), 0)
        if fault == "corrupt_dac_rb" and st["dac_bank"] == 3 and idx == 2:
            w ^= 0xDEADBEEF
        print(f"{0x80090000 + idx * 4:08X}:   {w:08X}")
if fault != "missing_sysmon":
    print(f"SYSMON_T_RAW={t_raw:08x}")
    print(f"SYSMON_V_RAW={v_raw:08x}")
print(f"T510_CTRL=0x{st['ctrl']:08x}")
""",
        encoding="utf-8",
    )
    path.chmod(0o755)


def make_fake_vivado(path: Path) -> None:
    path.write_text(
        """#!/usr/bin/env python3
import os, sys, time
fault = os.environ.get("MCH_VIVADO_FAULT", "ok")
if fault == "fail":
    print("USR_ACCESS=0x00000000")
    sys.exit(1)
usr = "0xaf000014" if fault == "wrong_usr" else os.environ.get("MCH_VIVADO_USR", "0xaf000016")
frames = int(os.environ.get("MCH_VIVADO_FRAMES", "100000"))
print("JSON_START")
print(f"USR_ACCESS={usr}")
print("OUT:vio_cmd=0618c00")
print(f"IN:status_word={(int(time.monotonic() * 10) & 255) << 4 | 1:08x}")
print("IN:snap_data_sys_1=f00fffff")
if fault != "bad_conservation":
    print(f"IN:snap_data_sys_2={frames:08x}")
fcs_err = 2 if fault == "nonzero_err" else 0
print(f"IN:snap_data_sys_8={fcs_err:08x}")
print("IN:snap_data_sys_9=00000000")
print("IN:snap_data_sys_10=00000000")
if fault == "bad_conservation":
    print(f"IN:snap_data_sys_2={4800:08x}")
    print(f"IN:snap_data_sys_13={4600:08x}")
    print(f"IN:snap_data_sys={50:08x}")
    print(f"IN:snap_pcie_sys_1={4500:08x}")
elif fault == "unexplained_residual":
    print(f"IN:snap_data_sys_13={frames:08x}")
    print(f"IN:snap_data_sys={5:08x}")
    print(f"IN:snap_pcie_sys_1={max(0, frames - 10):08x}")
else:
    if fault != "missing_counter":
        print(f"IN:snap_data_sys_13={frames:08x}")
    print("IN:snap_data_sys=00000000")
    print(f"IN:snap_pcie_sys_1={frames:08x}")
print("IN:snap_pcie_sys_11=00000000")
print("IN:snap_pcie_sys_12=00ff0000")
print("JSON_END")
""",
        encoding="utf-8",
    )
    path.chmod(0o755)


def start_fifo_writer(fifo: Path, n_ch: int, n_ts: int, epoch: int, delay_s: float = 0.25) -> threading.Thread:
    os.mkfifo(fifo)
    def _run():
        with open(fifo, "wb") as f:
            time.sleep(delay_s)
            seq = 0
            for ts in range(n_ts):
                for ch in range(n_ch):
                    f.write(make_icd_frame(seq, ts, ch, epoch))
                    seq += 1
            f.flush()
    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return t


def main() -> int:
    run_dir = Path(tempfile.mkdtemp(prefix="af-sync-multich-offline-", dir="/home/dingjl/apertureforge/build"))
    READER_BIN = run_dir / "af_xdma_sync_read_mock"
    _sp.run([
        "gcc", "-O2", "-Wall", "-Wextra", "-pthread", "-DAF_TEST_MOCK_SYNC",
        str(REPO_ROOT / "scripts/af_xdma_sync_read.c"), "-o", str(READER_BIN), "-lm",
    ], check=True)
    fake_xsdb = run_dir / "fake_xsdb"
    fake_vivado = run_dir / "fake_vivado"
    dummy_tcl = run_dir / "ku5p_vio_helper.tcl"
    make_fake_xsdb(fake_xsdb)
    make_fake_vivado(fake_vivado)
    dummy_tcl.write_text("# dummy\n", encoding="utf-8")



    results = []
    def rec(name: str, ok: bool, detail: dict):
        results.append({"case": name, "passed": ok, "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    # Cases 1-3: 1-CH, 4-CH, 8-CH full sequential ramp + capture + zero post-LUT dsp_rst
    for n_ch in (1, 4, 8):
        cdir = run_dir / f"case_{n_ch}ch"
        cdir.mkdir()
        ledger = cdir / "ledger.jsonl"
        os.environ["MCH_XSDB_STATE"] = str(cdir / "state.json")
        os.environ["MCH_XSDB_LEDGER"] = str(ledger)
        os.environ["MCH_XSDB_FAULT"] = "ok"
        os.environ["MCH_VIVADO_FAULT"] = "ok"

        epoch = 15 + n_ch
        n_ts = 100
        duration_s = n_ts / 10000.0
        fifo = cdir / "c2h.fifo"
        ft = start_fifo_writer(fifo, n_ch=n_ch, n_ts=n_ts, epoch=epoch)

        ad = mch.MultiChLiveBoardAdapter(
            n_ch=n_ch,
            xsdb_bin=str(fake_xsdb),
            vivado_bin=str(fake_vivado),
            ku5p_reset_tcl=str(dummy_tcl),
            cmd_timeout_s=5.0,
            stop_timeout_s=3.0,
            monitor_timeout_s=2.0,
            ch_settle_ms=10,
        )
        res = mch.run_sync_multich(
            tag=f"offline_{n_ch}ch",
            n_ch=n_ch,
            out_dir=cdir,
            state_dir=cdir / "state",
            dev_path=str(fifo),
            reader_bin=READER_BIN,
            verifier_bin=VERIFIER_BIN,
            epoch=epoch,
            duration_s=duration_s,
            dry_run=True,
            adapter=ad,
            monitor_interval_s=0.05,
        )
        ft.join(timeout=2.0)

        writes = [json.loads(ln)["val"] for ln in ledger.read_text().splitlines() if ln.strip()]
        # Expected CTRL sequence:
        # 0x{ep}0090 -> 0x{ep}0080 -> 0x{ep}0180 -> ... -> 0x{ep}{full_mask}80 -> 0x{ep}{full_mask}89 -> 0x{ep}0080
        exp_seq = [f"0x{(epoch << 16) | 0x0090:08x}", f"0x{(epoch << 16) | 0x0080:08x}"]
        for ch in range(n_ch):
            cm = (1 << (ch + 1)) - 1
            exp_seq.append(f"0x{(epoch << 16) | (cm << 8) | 0x80:08x}")
        full_mask = (1 << n_ch) - 1
        exp_seq.append(f"0x{(epoch << 16) | (full_mask << 8) | 0x89:08x}")
        exp_seq.append(f"0x{(epoch << 16) | 0x0080:08x}")

        no_post_lut_rst = all((int(w, 16) & 0x10) == 0 for w in writes[1:])
        ops = [e["op"] for e in res["adapter_trace"]]
        ok = (
            res["status"] == "PASS"
            and writes == exp_seq
            and no_post_lut_rst
            and ops.index("read_baseline") < ops.index("ku5p_dp_reset") < ops.index("prepare_global_reset")
            and res["hardware_scope_note"]["claims_full_physical_8t8r"] is False
            and res["sysmon_summary"]["count"] >= 2
        )
        rec(f"multich_{n_ch}ch_sequential_ramp_and_verify", ok, {
            "status": res["status"],
            "writes_match": writes == exp_seq,
            "no_post_lut_rst": no_post_lut_rst,
            "sysmon": res["sysmon_summary"],
            "failed": res["failed_checks"],
        })

    # Case 4: SYSMON overtemp during live stream triggers automatic safe stop & FAIL
    c4 = run_dir / "case_overtemp"
    c4.mkdir()
    os.environ["MCH_XSDB_STATE"] = str(c4 / "state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c4 / "ledger.jsonl")
    os.environ["MCH_XSDB_FAULT"] = "overtemp"
    os.environ["MCH_VIVADO_FAULT"] = "ok"
    fifo4 = c4 / "c2h.fifo"
    os.mkfifo(fifo4)
    stop_ev4 = threading.Event()
    def _slow_feed():
        try:
            with open(fifo4, "wb") as f:
                seq = 0
                ts = 0
                while not stop_ev4.is_set() and ts < 200:
                    for ch in range(4):
                        f.write(make_icd_frame(seq, ts, ch, 15))
                        seq += 1
                    f.flush()
                    ts += 1
                    time.sleep(0.05)
        except OSError:
            pass
    ft4 = threading.Thread(target=_slow_feed, daemon=True)
    ft4.start()
    ad4 = mch.MultiChLiveBoardAdapter(
        n_ch=4, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), cmd_timeout_s=5.0, stop_timeout_s=3.0,
        monitor_timeout_s=2.0, ch_settle_ms=5,
    )
    res4 = mch.run_sync_multich(
        tag="overtemp_4ch", n_ch=4, out_dir=c4, state_dir=c4 / "state",
        dev_path=str(fifo4), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=15, duration_s=5.0, dry_run=True, adapter=ad4, monitor_interval_s=0.05,
        wall_grace_s=2.0,
    )
    stop_ev4.set()
    ok4 = (
        res4["status"] == "FAIL"
        and any("sysmon_temp_out_of_range" in a for a in res4["abort_reasons"])
        and res4["checks"].get("safe_stop_executed") is True
    )
    rec("sysmon_overtemp_triggers_auto_safe_stop", ok4, {
        "status": res4["status"],
        "abort_reasons": res4["abort_reasons"],
        "safe_stop": res4["checks"].get("safe_stop_executed"),
    })

    # Case 5: KU5P reset failure aborts with ZERO T510 register writes
    c5 = run_dir / "case_ku5p_fail"
    c5.mkdir()
    ledger5 = c5 / "ledger.jsonl"
    os.environ["MCH_XSDB_STATE"] = str(c5 / "state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(ledger5)
    os.environ["MCH_XSDB_FAULT"] = "ok"
    os.environ["MCH_VIVADO_FAULT"] = "fail"
    ad5 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), cmd_timeout_s=5.0, stop_timeout_s=3.0,
        monitor_timeout_s=2.0, ch_settle_ms=5,
    )
    res5 = mch.run_sync_multich(
        tag="ku5p_fail_8ch", n_ch=8, out_dir=c5, state_dir=c5 / "state",
        dev_path=str(c5 / "unused.fifo"), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=15, duration_s=1.0, dry_run=True, adapter=ad5,
    )
    writes5 = ledger5.read_text().splitlines() if ledger5.exists() else []
    ok5 = (
        res5["status"] == "FAIL"
        and any("ku5p_dp_reset_failed" in a for a in res5["abort_reasons"])
        and len(writes5) == 0
    )
    rec("ku5p_reset_fail_zero_t510_writes", ok5, {
        "status": res5["status"],
        "abort_reasons": res5["abort_reasons"],
        "t510_writes": len(writes5),
    })

    # Case 6: CLI pre-flight rejections (missing --live-authorized & invalid-reader) emit valid JSON, zero KeyError
    c6 = run_dir / "case_cli_reject"
    c6.mkdir()
    p_noauth = _sp.run([
        sys.executable, str(SCRIPT_DIR / "af_sync_multich.py"),
        "--tag", "cli_noauth", "--n-ch", "8", "--out-dir", str(c6),
        "--dev", str(c6 / "unused.fifo"), "--reader-bin", str(READER_BIN),
        "--verifier-bin", str(VERIFIER_BIN), "--epoch", "15", "--duration-s", "1.0",
    ], capture_output=True, text=True, timeout=15)
    p_badbin = _sp.run([
        sys.executable, str(SCRIPT_DIR / "af_sync_multich.py"),
        "--tag", "cli_badbin", "--n-ch", "8", "--out-dir", str(c6),
        "--dev", str(c6 / "unused.fifo"), "--reader-bin", str(c6 / "af_xdma_read"),
        "--verifier-bin", str(VERIFIER_BIN), "--epoch", "15", "--duration-s", "1.0",
        "--dry-run",
    ], capture_output=True, text=True, timeout=15)
    j_noauth = json.loads(p_noauth.stdout) if p_noauth.stdout.strip() else {}
    j_badbin = json.loads(p_badbin.stdout) if p_badbin.stdout.strip() else {}
    ok6 = (
        p_noauth.returncode == 1
        and j_noauth.get("status") == "FAIL"
        and any("live_mode_refused_missing_authorization" in r for r in j_noauth.get("abort_reasons", []))
        and "KeyError" not in p_noauth.stderr
        and p_badbin.returncode == 1
        and j_badbin.get("status") == "FAIL"
        and "KeyError" not in p_badbin.stderr
    )
    rec("cli_preflight_reject_clean_json_no_keyerror", ok6, {
        "noauth_rc": p_noauth.returncode,
        "noauth_reasons": j_noauth.get("abort_reasons"),
        "badbin_rc": p_badbin.returncode,
        "badbin_reasons": j_badbin.get("abort_reasons"),
    })

    # Case 7: prepare_rf0() exception restores IDLE cleanly via safe_stop and does NOT lock
    c7 = run_dir / "case_prep_exc"
    c7.mkdir()
    ledger7 = c7 / "ledger.jsonl"
    os.environ["MCH_XSDB_STATE"] = str(c7 / "state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(ledger7)
    os.environ["MCH_XSDB_FAULT"] = "ok"
    os.environ["MCH_VIVADO_FAULT"] = "ok"

    class _PrepCrashAdapter(mch.MultiChLiveBoardAdapter):
        def prepare_rf0(self, epoch: int):
            # Simulate partial board modification followed by unexpected exception
            self._run_xsdb_cmd("partial_write", f"mwr 0x{mch.diag.T510_REG_BASE:08X} 0x{(epoch << 16) | 0x0180:08X}", timeout_s=3.0)
            raise RuntimeError("injected_prepare_crash")

    ad7 = _PrepCrashAdapter(
        n_ch=4, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), cmd_timeout_s=5.0, stop_timeout_s=3.0,
        monitor_timeout_s=2.0, ch_settle_ms=5,
    )
    res7 = mch.run_sync_multich(
        tag="prep_exc_4ch", n_ch=4, out_dir=c7, state_dir=c7 / "state",
        dev_path=str(c7 / "unused.fifo"), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=15, duration_s=1.0, dry_run=True, adapter=ad7,
    )
    writes7 = [json.loads(ln)["val"] for ln in ledger7.read_text().splitlines() if ln.strip()]
    ok7 = (
        res7["status"] == "FAIL"
        and any("prepare_channels_exception:RuntimeError:injected_prepare_crash" in r for r in res7.get("abort_reasons", []))
        and len(writes7) == 2
        and writes7[-1] == "0x000f0080"
        and res7.get("restart_inhibited") is False
        and not (c7 / "state" / "sync_diag_lock.json").exists()
    )
    rec("prepare_exception_restores_idle_cleanly", ok7, {
        "status": res7["status"],
        "writes": writes7,
        "restart_inhibited": res7.get("restart_inhibited"),
        "abort_reasons": res7.get("abort_reasons"),
    })

    # Case 8: Unconfirmed cleanup stop locks next start
    c8 = run_dir / "case_unconfirmed_stop_lock"
    c8.mkdir()
    os.environ["MCH_XSDB_STATE"] = str(c8 / "state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c8 / "ledger.jsonl")
    os.environ["MCH_XSDB_FAULT"] = "ok"
    os.environ["MCH_VIVADO_FAULT"] = "ok"

    class _StopFailAdapter(mch.MultiChLiveBoardAdapter):
        def prepare_rf0(self, epoch: int):
            return {"ok": False, "modified": True, "error": "injected_prep_fail"}
        def issue_stop_write_and_readback(self, epoch: int, idle_word: int, reason: str):
            return {"ctrl_readback": None, "error": "injected_stop_readback_lost"}

    ad8 = _StopFailAdapter(
        n_ch=4, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), cmd_timeout_s=5.0, stop_timeout_s=3.0,
        monitor_timeout_s=2.0, ch_settle_ms=5,
    )
    res8a = mch.run_sync_multich(
        tag="stop_fail_first", n_ch=4, out_dir=c8, state_dir=c8 / "state",
        dev_path=str(c8 / "unused.fifo"), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=15, duration_s=1.0, dry_run=True, adapter=ad8,
    )
    res8b = mch.run_sync_multich(
        tag="stop_fail_second", n_ch=4, out_dir=c8, state_dir=c8 / "state",
        dev_path=str(c8 / "unused.fifo"), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=15, duration_s=1.0, dry_run=True, adapter=ad8,
    )
    ok8 = (
        res8a["status"] == "FAIL"
        and res8a.get("restart_inhibited") is True
        and (c8 / "state" / "sync_diag_lock.json").exists()
        and res8b["status"] == "FAIL"
        and any("restart_inhibited_lock_active" in r for r in res8b.get("abort_reasons", []))
    )
    rec("unconfirmed_stop_locks_next_start", ok8, {
        "first_inhibit": res8a.get("restart_inhibited"),
        "lock_exists": (c8 / "state" / "sync_diag_lock.json").exists(),
        "second_reasons": res8b.get("abort_reasons"),
    })

    # Case 9: Unreaped child (reader_term.still_alive=True) locks next start
    c9 = run_dir / "case_unreaped_still_alive"
    c9.mkdir()
    os.environ["MCH_XSDB_STATE"] = str(c9 / "state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c9 / "ledger.jsonl")
    os.environ["MCH_XSDB_FAULT"] = "ok"
    os.environ["MCH_VIVADO_FAULT"] = "ok"
    ad9 = mch.MultiChLiveBoardAdapter(
        n_ch=2, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), cmd_timeout_s=5.0, stop_timeout_s=3.0,
        monitor_timeout_s=2.0, ch_settle_ms=5,
    )
    orig_sup = mch.run_supervised_capture
    def _fake_sup_still_alive(**kwargs):
        return {
            "status": "FAIL",
            "stream_entered": True,
            "restart_inhibited": False,
            "checks": {"safe_stop_executed": True},
            "abort_reasons": ["injected_still_alive"],
            "safe_stop_records": [{"ok": True}],
            "reader_term": {"still_alive": True, "returncode": None},
            "verifier_term": {"still_alive": False, "returncode": 0},
            "verifier_summary": {},
        }
    mch.run_supervised_capture = _fake_sup_still_alive
    try:
        res9a = mch.run_sync_multich(
            tag="still_alive_first", n_ch=2, out_dir=c9, state_dir=c9 / "state",
            dev_path=str(c9 / "unused.fifo"), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
            epoch=15, duration_s=1.0, dry_run=True, adapter=ad9,
        )
        res9b = mch.run_sync_multich(
            tag="still_alive_second", n_ch=2, out_dir=c9, state_dir=c9 / "state",
            dev_path=str(c9 / "unused.fifo"), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
            epoch=15, duration_s=1.0, dry_run=True, adapter=ad9,
        )
    finally:
        mch.run_supervised_capture = orig_sup
    ok9 = (
        res9a["status"] == "FAIL"
        and res9a["checks"].get("no_unreaped_child") is False
        and res9a.get("restart_inhibited") is True
        and (c9 / "state" / "sync_diag_lock.json").exists()
        and any("restart_inhibited_lock_active" in r for r in res9b.get("abort_reasons", []))
    )
    rec("unreaped_reader_still_alive_locks_next_start", ok9, {
        "no_unreaped_child": res9a["checks"].get("no_unreaped_child"),
        "restart_inhibited": res9a.get("restart_inhibited"),
        "second_reasons": res9b.get("abort_reasons"),
    })

    # Case 10 & 11: writer_thread and watchdog_thread pthread_create failures must NOT emit READY and must exit cleanly
    for kind in ("writer", "watchdog"):
        ck = run_dir / f"case_pthread_fail_{kind}"
        ck.mkdir()
        dummy_in = ck / "dummy.bin"
        dummy_in.write_bytes(b"\x00" * 8032)
        envk = os.environ.copy()
        envk["AF_TEST_FAIL_PTHREAD_CREATE"] = kind
        cmdk = [str(READER_BIN), "--idle-timeout-s", "1.0", "--flush-s", "0.0"]
        if kind == "watchdog":
            cmdk.append("--watchdog-thread")
        cmdk.extend([str(dummy_in), "0.1", "1", "10000.0"])
        pk = _sp.run(cmdk, env=envk, capture_output=True, text=True, timeout=10)
        ok_k = (
            pk.returncode != 0
            and "READY " not in pk.stderr
            and f"ERROR: pthread_create {kind}_thread failed" in pk.stderr
        )
        rec(f"reader_pthread_create_{kind}_fail_no_ready", ok_k, {
            "rc": pk.returncode,
            "has_ready": "READY " in pk.stderr,
            "stderr_tail": pk.stderr.strip().splitlines()[-1:] if pk.stderr.strip() else [],
        })


    # === A3 Acceptance Gate Strict Pass + Counterexamples (Cases 12..18) ===
    a3_sigs = ",".join(f"{c}:{(c + 1) * 10}:10000" for c in range(8))
    ku5p_chk_path = SCRIPT_DIR / "ku5p_vio_check.py"

    # Case 12: A3 8-CH strict PASS (start/end sample_idx, monotonic duration/rate, per-ch RF signatures, KU5P 0xaf000016)
    c12 = run_dir / "case12_a3_strict_pass"
    c12.mkdir()
    fifo12 = c12 / "stream.fifo"
    t12 = start_a3_fifo_writer(fifo12, 8, 50, 21, start_sidx=0, pace_s=0.004, delay_s=0.1)
    ad12 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
        physical_dac_banks=8,
    )
    os.environ["MCH_XSDB_STATE"] = str(c12 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c12 / "xsdb_ledger.jsonl")
    os.environ["MCH_XSDB_FAULT"] = "ok"
    os.environ["MCH_XSDB_VERSION"] = "0xaf510005"
    os.environ["MCH_XSDB_TX_FRAMES"] = "400"
    os.environ["MCH_VIVADO_FAULT"] = "ok"
    os.environ["MCH_VIVADO_FRAMES"] = "400"
    res12 = mch.run_sync_multich(
        tag="a3_strict_8ch_pass", n_ch=8, out_dir=c12, state_dir=c12 / "state",
        dev_path=str(fifo12), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=21, duration_s=0.005, dry_run=True, adapter=ad12,
        ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
        min_duration_s=0.10, max_duration_s=5.0, min_rate_pps=50.0, max_rate_pps=20000.0,
        expected_start_sample_idx=0, expected_end_sample_idx=49,
        expected_rf_signatures=a3_sigs, physical_dac_banks=8,
    )
    t12.join(timeout=5)
    os.environ["MCH_XSDB_VERSION"] = "0xaf510004"
    os.environ["MCH_XSDB_TX_FRAMES"] = "0"
    v12 = (res12.get("supervisor_summary") or {}).get("verifier_summary") or {}
    ok12 = (
        res12["status"] == "PASS"
        and v12.get("frames_good") == 400
        and v12.get("first_sample_idx") == 0
        and v12.get("last_sample_idx") == 49
        and v12.get("rf_stimulus_checked") == 400
        and v12.get("rf_stimulus_failures") == 0
        and res12["checks"].get("ku5p_after_ok") is True
        and res12["hardware_scope_note"].get("claims_full_physical_8t8r") is True
    )
    rec("a3_8ch_strict_pass_all_gates", ok12, {
        "status": res12["status"], "frames_good": v12.get("frames_good"),
        "rf_checked": v12.get("rf_stimulus_checked"), "ku5p_after": res12.get("ku5p_after"),
    })

    # Case 13: A3 Counterexample - swapped RF channels (Ch0 <-> Ch1) MUST FAIL
    c13 = run_dir / "case13_a3_swapped_rf"
    c13.mkdir()
    fifo13 = c13 / "stream.fifo"
    t13 = start_a3_fifo_writer(fifo13, 8, 20, 22, start_sidx=0, swap_ch01=True, pace_s=0.002, delay_s=0.1)
    ad13 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
    )
    os.environ["MCH_XSDB_STATE"] = str(c13 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c13 / "xsdb_ledger.jsonl")
    res13 = mch.run_sync_multich(
        tag="a3_swapped_rf", n_ch=8, out_dir=c13, state_dir=c13 / "state",
        dev_path=str(fifo13), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=22, duration_s=0.002, dry_run=True, adapter=ad13,
        ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
        expected_start_sample_idx=0, expected_end_sample_idx=19,
        expected_rf_signatures=a3_sigs, physical_dac_banks=8,
    )
    t13.join(timeout=5)
    v13 = (res13.get("supervisor_summary") or {}).get("verifier_summary") or {}
    ok13 = res13["status"] == "FAIL" and (v13.get("rf_stimulus_failures") or 0) > 0
    rec("a3_counterexample_swapped_rf_channels", ok13, {
        "status": res13["status"], "rf_failures": v13.get("rf_stimulus_failures"),
        "first_anomaly": v13.get("first_anomaly"),
    })

    # Case 14: A3 Counterexample - shifted start sample_idx (7 instead of 0) MUST FAIL
    c14 = run_dir / "case14_a3_shifted_start"
    c14.mkdir()
    fifo14 = c14 / "stream.fifo"
    t14 = start_a3_fifo_writer(fifo14, 8, 20, 23, start_sidx=7, pace_s=0.002, delay_s=0.1)
    ad14 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
    )
    os.environ["MCH_XSDB_STATE"] = str(c14 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c14 / "xsdb_ledger.jsonl")
    res14 = mch.run_sync_multich(
        tag="a3_shifted_start", n_ch=8, out_dir=c14, state_dir=c14 / "state",
        dev_path=str(fifo14), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=23, duration_s=0.002, dry_run=True, adapter=ad14,
        ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
        expected_start_sample_idx=0, expected_end_sample_idx=19,
        expected_rf_signatures=a3_sigs, physical_dac_banks=8,
    )
    t14.join(timeout=5)
    v14 = (res14.get("supervisor_summary") or {}).get("verifier_summary") or {}
    ok14 = (
        res14["status"] == "FAIL"
        and any("first_sample_idx=7!=expected=0" in r for r in v14.get("failure_reasons", []))
    )
    rec("a3_counterexample_shifted_start_sample_idx", ok14, {
        "status": res14["status"], "reasons": v14.get("failure_reasons"),
    })

    # Case 15: A3 Counterexample - short/fast replay MUST FAIL monotonic duration & rate checks
    c15 = run_dir / "case15_a3_short_fast_replay"
    c15.mkdir()
    fifo15 = c15 / "stream.fifo"
    t15 = start_a3_fifo_writer(fifo15, 8, 20, 24, start_sidx=0, pace_s=0.0, delay_s=0.05)
    ad15 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
    )
    os.environ["MCH_XSDB_STATE"] = str(c15 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c15 / "xsdb_ledger.jsonl")
    res15 = mch.run_sync_multich(
        tag="a3_short_fast", n_ch=8, out_dir=c15, state_dir=c15 / "state",
        dev_path=str(fifo15), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=24, duration_s=0.002, dry_run=True, adapter=ad15,
        ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
        min_duration_s=0.50, max_rate_pps=1000.0,
        expected_start_sample_idx=0, expected_end_sample_idx=19,
        expected_rf_signatures=a3_sigs, physical_dac_banks=8,
    )
    t15.join(timeout=5)
    v15 = (res15.get("supervisor_summary") or {}).get("verifier_summary") or {}
    ok15 = (
        res15["status"] == "FAIL"
        and any("elapsed_s=" in r and "min_duration_s" in r for r in v15.get("failure_reasons", []))
    )
    rec("a3_counterexample_short_fast_replay", ok15, {
        "status": res15["status"], "elapsed_s": v15.get("elapsed_s"),
        "reasons": v15.get("failure_reasons"),
    })

    # Case 16: A3 Counterexample - missing KU5P checker MUST FAIL
    c16 = run_dir / "case16_a3_missing_checker"
    c16.mkdir()
    fifo16 = c16 / "stream.fifo"
    t16 = start_a3_fifo_writer(fifo16, 8, 10, 25, start_sidx=0, pace_s=0.002, delay_s=0.05)
    ad16 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
    )
    os.environ["MCH_XSDB_STATE"] = str(c16 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c16 / "xsdb_ledger.jsonl")
    res16 = mch.run_sync_multich(
        tag="a3_missing_checker", n_ch=8, out_dir=c16, state_dir=c16 / "state",
        dev_path=str(fifo16), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=25, duration_s=0.001, dry_run=True, adapter=ad16,
        ku5p_check_py=c16 / "nonexistent_checker.py", require_ku5p_check=True,
    )
    t16.join(timeout=5)
    ok16 = (
        res16["status"] == "FAIL"
        and res16["checks"].get("ku5p_after_ok") is False
        and "ku5p_check_py_missing" in str((res16.get("ku5p_after") or {}).get("error", ""))
    )
    rec("a3_counterexample_missing_ku5p_checker", ok16, {
        "status": res16["status"], "ku5p_after": res16.get("ku5p_after"),
    })

    # Case 17: A3 Counterexample - wrong KU5P firmware ID (0xaf000014 vs 0xaf000016) MUST FAIL
    c17 = run_dir / "case17_a3_wrong_fw_id"
    c17.mkdir()
    fifo17 = c17 / "stream.fifo"
    t17 = start_a3_fifo_writer(fifo17, 8, 10, 26, start_sidx=0, pace_s=0.002, delay_s=0.05)
    ad17 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
    )
    os.environ["MCH_XSDB_STATE"] = str(c17 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c17 / "xsdb_ledger.jsonl")
    os.environ["MCH_VIVADO_FAULT"] = "wrong_usr"
    res17 = mch.run_sync_multich(
        tag="a3_wrong_fw", n_ch=8, out_dir=c17, state_dir=c17 / "state",
        dev_path=str(fifo17), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=26, duration_s=0.001, dry_run=True, adapter=ad17,
        ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
    )
    t17.join(timeout=5)
    os.environ["MCH_VIVADO_FAULT"] = "ok"
    import ku5p_vio_check as kvc
    post_fw_rejected = False
    try:
        kvc.check("JSON_START\nUSR_ACCESS=0xaf000014\nOUT:vio_cmd=0618c00\nJSON_END\n", expected_usr_access="0xaf000016")
    except ValueError as exc:
        post_fw_rejected = "unexpected USR_ACCESS" in str(exc)
    ok17 = (
        res17["status"] == "FAIL"
        and any("ku5p_usr_access_mismatch" in r or "ku5p_dp_reset_failed" in r for r in res17.get("abort_reasons", []))
        and post_fw_rejected
    )
    rec("a3_counterexample_wrong_ku5p_firmware_id", ok17, {
        "status": res17["status"], "abort_reasons": res17.get("abort_reasons"),
        "post_fw_rejected": post_fw_rejected,
    })

    # Case 18: A3 Counterexample - missing KU5P hardware counter (bridge_in) MUST FAIL
    c18 = run_dir / "case18_a3_missing_counter"
    c18.mkdir()
    fifo18 = c18 / "stream.fifo"
    t18 = start_a3_fifo_writer(fifo18, 8, 10, 27, start_sidx=0, pace_s=0.002, delay_s=0.05)
    ad18 = mch.MultiChLiveBoardAdapter(
        n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
        ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
    )
    os.environ["MCH_XSDB_STATE"] = str(c18 / "xsdb_state.json")
    os.environ["MCH_XSDB_LEDGER"] = str(c18 / "xsdb_ledger.jsonl")
    os.environ["MCH_VIVADO_FAULT"] = "missing_counter"
    res18 = mch.run_sync_multich(
        tag="a3_missing_cnt", n_ch=8, out_dir=c18, state_dir=c18 / "state",
        dev_path=str(fifo18), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=27, duration_s=0.001, dry_run=True, adapter=ad18,
        ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
    )
    t18.join(timeout=5)
    os.environ["MCH_VIVADO_FAULT"] = "ok"
    ok18 = (
        res18["status"] == "FAIL"
        and res18["checks"].get("ku5p_after_ok") is False
        and "missing required KU5P hardware counter" in str((res18.get("ku5p_after") or {}).get("error", ""))
    )
    rec("a3_counterexample_missing_ku5p_counters", ok18, {
        "status": res18["status"], "ku5p_after": res18.get("ku5p_after"),
    })

    # -------------------------------------------------------------------------
    # Cases 19..26: 8T8R 0xAF510005 / CAP_INFO=0x08080001 / DAC_BANK / DAC_CTRL
    # -------------------------------------------------------------------------
    def _run_8t8r_case(
        cname: str,
        *,
        xsdb_ver: str = "0xaf510005",
        cap_info: str = "0x08080001",
        xsdb_fault: str = "ok",
        vivado_fault: str = "ok",
        dac_waveforms=None,
        formal_a3: bool = False,
        rf_sigs: str = a3_sigs,
        n_ts: int = 50,
        start_sidx: int = 0,
        min_dur: float = 0.05,
        max_rate: float = 20000.0,
        vivado_frames: int = 400,
        tx_frames: int = 400,
    ):
        cdir = run_dir / cname
        cdir.mkdir(exist_ok=True)
        fifo = cdir / "stream.fifo"
        t = start_a3_fifo_writer(fifo, 8, n_ts, 31, start_sidx=start_sidx, pace_s=0.002, delay_s=0.05)
        ad = mch.MultiChLiveBoardAdapter(
            n_ch=8, xsdb_bin=str(fake_xsdb), vivado_bin=str(fake_vivado),
            ku5p_reset_tcl=str(dummy_tcl), expected_ku5p_usr_access="0xaf000016",
            physical_dac_banks=8, dac_waveforms=dac_waveforms,
        )
        os.environ["MCH_XSDB_STATE"] = str(cdir / "xsdb_state.json")
        os.environ["MCH_XSDB_LEDGER"] = str(cdir / "xsdb_ledger.jsonl")
        os.environ["MCH_XSDB_VERSION"] = xsdb_ver
        os.environ["MCH_XSDB_CAP_INFO"] = cap_info
        os.environ["MCH_XSDB_FAULT"] = xsdb_fault
        os.environ["MCH_XSDB_TX_FRAMES"] = str(tx_frames)
        os.environ["MCH_VIVADO_FAULT"] = vivado_fault
        os.environ["MCH_VIVADO_FRAMES"] = str(vivado_frames)
        try:
            res = mch.run_sync_multich(
                tag=cname, n_ch=8, out_dir=cdir, state_dir=cdir / "state",
                dev_path=str(fifo), reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=31, duration_s=0.005, dry_run=True, adapter=ad,
                ku5p_check_py=ku5p_chk_path, require_ku5p_check=True,
                min_duration_s=min_dur, max_duration_s=5.0, min_rate_pps=50.0, max_rate_pps=max_rate,
                expected_start_sample_idx=0, expected_end_sample_idx=n_ts - 1,
                expected_rf_signatures=rf_sigs, physical_dac_banks=8, formal_a3=formal_a3,
            )
        finally:
            t.join(timeout=5)
            os.environ["MCH_XSDB_VERSION"] = "0xaf510004"
            os.environ["MCH_XSDB_CAP_INFO"] = "0x08080001"
            os.environ["MCH_XSDB_FAULT"] = "ok"
            os.environ["MCH_XSDB_TX_FRAMES"] = "0"
            os.environ["MCH_VIVADO_FAULT"] = "ok"
        return res, cdir

    res19, c19 = _run_8t8r_case("case19_8t8r_full_pass", formal_a3=True)
    ledger19 = [json.loads(x) for x in (c19 / "xsdb_ledger.jsonl").read_text().splitlines() if x.strip()]
    dac_ctrls19 = [e["val"] for e in ledger19 if e["event"] == "dac_ctrl_mwr"]
    ok19 = (
        res19["status"] == "PASS"
        and res19["hardware_scope_note"]["dac_banks_verified"] == list(range(8))
        and res19["checks"].get("stop_dac_ctrl_zeroed") is True
        and res19["checks"].get("formal_a3_rf_signatures_ok") is True
        and "0x000000ff" in dac_ctrls19
        and dac_ctrls19[-1] == "0x00000000"
    )
    rec("8t8r_full_dac_load_ramp_play_stop_pass", ok19, {
        "status": res19["status"], "dac_banks": res19["hardware_scope_note"].get("dac_banks_verified"),
        "dac_ctrls": dac_ctrls19, "failed_checks": res19.get("failed_checks"),
    })

    res20, _ = _run_8t8r_case("case20_8t8r_wrong_ver", xsdb_ver="0xaf510004")
    rec("8t8r_counterexample_wrong_version_0xaf510004", (
        res20["status"] == "FAIL" and any("unexpected_t510_version" in r for r in res20.get("abort_reasons", []))
    ), {"status": res20["status"], "abort_reasons": res20.get("abort_reasons")})

    res21, _ = _run_8t8r_case("case21_8t8r_wrong_cap", cap_info="0x02080001")
    rec("8t8r_counterexample_wrong_cap_info", (
        res21["status"] == "FAIL" and any("unexpected_t510_cap_info" in r for r in res21.get("abort_reasons", []))
    ), {"status": res21["status"], "abort_reasons": res21.get("abort_reasons")})

    partial_wf = {ch: mch.build_dac_bank_waveform(ch) for ch in range(8) if ch != 5}
    res22, _ = _run_8t8r_case("case22_8t8r_missing_wf", dac_waveforms=partial_wf)
    rec("8t8r_counterexample_missing_dac_waveform", (
        res22["status"] == "FAIL" and any("missing_dac_waveform:ch=5" in r for r in res22.get("abort_reasons", []))
    ), {"status": res22["status"], "abort_reasons": res22.get("abort_reasons")})

    res23, _ = _run_8t8r_case("case23_8t8r_wrong_bank_rb", xsdb_fault="wrong_bank_rb")
    rec("8t8r_counterexample_wrong_dac_bank_readback", (
        res23["status"] == "FAIL" and any("dac_bank0_sel_mismatch" in r for r in res23.get("abort_reasons", []))
    ), {"status": res23["status"], "abort_reasons": res23.get("abort_reasons")})

    res24, _ = _run_8t8r_case("case24_8t8r_corrupt_rb", xsdb_fault="corrupt_dac_rb")
    rec("8t8r_counterexample_corrupt_dac_readback", (
        res24["status"] == "FAIL" and any("dac_bank3_readback_mismatch" in r for r in res24.get("abort_reasons", []))
    ), {"status": res24["status"], "abort_reasons": res24.get("abort_reasons")})

    res25, _ = _run_8t8r_case("case25_8t8r_dac_ctrl_mismatch", xsdb_fault="dac_ctrl_mismatch")
    rec("8t8r_counterexample_dac_ctrl_mask_mismatch", (
        res25["status"] == "FAIL" and any("prepare_ch0_dac_ctrl_mismatch" in r for r in res25.get("abort_reasons", []))
    ), {"status": res25["status"], "abort_reasons": res25.get("abort_reasons")})

    res26, _ = _run_8t8r_case("case26_8t8r_stop_dac_nonzero", xsdb_fault="stop_dac_ctrl_nonzero")
    rec("8t8r_counterexample_stop_dac_ctrl_nonzero", (
        res26["status"] == "FAIL" and res26["checks"].get("stop_dac_ctrl_zeroed") is False and res26["restart_inhibited"] is True
    ), {"status": res26["status"], "checks": res26.get("checks"), "restart_inhibited": res26["restart_inhibited"]})

    # Cases 27..29: Formal A3 8-channel RF signature completeness & uniqueness
    res27, _ = _run_8t8r_case("case27_formal_a3_only_rf0", formal_a3=True, rf_sigs="0:10:500")
    rec("formal_a3_counterexample_only_rf0_signature", (
        res27["status"] == "FAIL" and any("formal_a3_incomplete_rf_signatures" in r for r in res27.get("abort_reasons", []))
    ), {"status": res27["status"], "abort_reasons": res27.get("abort_reasons")})

    dup_slot_sigs = "0:10:500,1:10:500,2:30:500,3:40:500,4:50:500,5:60:500,6:70:500,7:80:500"
    res28, _ = _run_8t8r_case("case28_formal_a3_dup_slot", formal_a3=True, rf_sigs=dup_slot_sigs)
    dup_bin_cp = _sp.run(
        [str(VERIFIER_BIN), "--file", "/dev/null", "--n-ch", "8", "--expected-rf-signatures", dup_slot_sigs],
        capture_output=True, text=True,
    )
    rec("formal_a3_counterexample_ambiguous_duplicate_slot", (
        res28["status"] == "FAIL"
        and any("formal_a3_ambiguous_or_duplicate_slot" in r for r in res28.get("abort_reasons", []))
        and dup_bin_cp.returncode == 2
    ), {"status": res28["status"], "abort_reasons": res28.get("abort_reasons"), "c_rc": dup_bin_cp.returncode})

    # Cases 30..31: Same-window counter conservation (reproducing 4800/4600/4500/50/4000)
    import ku5p_vio_check as kvc
    bad_4800 = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4800, "bridge_in": 4600, "bridge_out": 4500, "bridge_drop": 50,
    }, frames_good=4000, expected_frames=4000)
    res30, _ = _run_8t8r_case("case30_conservation_4800_4600_4500_50", formal_a3=True, vivado_fault="bad_conservation")
    rec("conservation_counterexample_4800_4600_4500_50_4000", (
        (not bad_4800["ok"])
        and any("udp_vs_bridge_in_mismatch" in e for e in bad_4800["errors"])
        and any("bridge_conservation_mismatch" in e for e in bad_4800["errors"])
        and any("unexplained_bridge_out_vs_host" in e for e in bad_4800["errors"])
        and res30["status"] == "FAIL"
        and res30["checks"].get("ku5p_after_ok") is False and "ku5p_counter_check_failed" in str((res30.get("ku5p_after") or {}).get("error", ""))
    ), {"unit_errors": bad_4800["errors"], "e2e_ku5p_error": (res30.get("ku5p_after") or {}).get("error")})

    pos_exact = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4000, "bridge_in": 4000, "bridge_out": 4000, "bridge_drop": 0, "bad_frames_and_rf_mask": 0x00FF0000,
    }, frames_good=4000, expected_frames=4000, t510_tx_packets=4000, t510_fifo_drops=0, xdma_frames=4000, formal_a3=True, stop_drain_verified=True)
    pos_tail = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4020, "bridge_in": 4020, "bridge_out": 4012, "bridge_drop": 8, "bad_frames_and_rf_mask": 0x00FF0000,
    }, frames_good=4000, expected_frames=4000, t510_tx_packets=4020, t510_fifo_drops=0, xdma_frames=4000, formal_a3=True, stop_drain_verified=True, allow_tail_frames=16, allow_tail_drops=16)
    neg_missing_t510 = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4000, "bridge_in": 4000, "bridge_out": 4000, "bridge_drop": 0,
    }, frames_good=4000, expected_frames=4000, formal_a3=True, stop_drain_verified=True)
    res31_err, _ = _run_8t8r_case("case31_nonzero_err", formal_a3=True, vivado_fault="nonzero_err")
    res31_res, _ = _run_8t8r_case("case31_unexplained_res", formal_a3=True, vivado_fault="unexplained_residual")
    rec("conservation_pos_tail_and_neg_missing_nonzero_residual", (
        pos_exact["ok"] and pos_tail["ok"]
        and (not neg_missing_t510["ok"])
        and res31_err["status"] == "FAIL"
        and res31_res["status"] == "FAIL"
    ), {
        "pos_exact": pos_exact["ok"], "pos_tail": pos_tail["ok"],
        "neg_missing_t510": neg_missing_t510["errors"],
        "err_ku5p": (res31_err.get("ku5p_after") or {}).get("error"),
        "res_ku5p": (res31_res.get("ku5p_after") or {}).get("error"),
    })


    # Case 32: Self-logged sysmon_live.jsonl telemetry + 0xAF510006 fault registers
    telem_file = run_dir / "case19_8t8r_full_pass" / "sysmon_live.jsonl"
    telem_lines = [json.loads(ln) for ln in telem_file.read_text().splitlines() if ln.strip()] if telem_file.exists() else []
    rec("task2_sysmon_live_jsonl_recorded", (
        len(telem_lines) >= 2
        and all("tag" in x and "epoch" in x and "t_mono_s" in x and "ku5p_granularity" in x for x in telem_lines)
        and any("temp_c" in (x.get("sysmon") or {}) for x in telem_lines)
    ), {"count": len(telem_lines), "stages": [x.get("stage") for x in telem_lines[:5]]})

    # Case 33: Monitor timeout + verbatim error + bounded stop + DAC_CTRL=0 + child reaped
    from unittest import mock as _mock
    c33_dir = run_dir / "case33_monitor_timeout"
    c33_dir.mkdir(parents=True, exist_ok=True)
    adap33 = mch.MultiChLiveBoardAdapter(
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
        ku5p_reset_tcl=str(run_dir / "mock_ku5p.tcl"),
    )
    def _mock_xsdb_timeout(name, tcl, timeout_s=5.0, **kwargs):
        if name == "monitor_poll":
            return {"rc": 124, "timed_out": True, "still_alive": False, "stdout": "", "stderr": "XSDB_TIMEOUT_VERBATIM_ERR", "elapsed_ms": 500.0}
        if name == "read_baseline":
            return {"rc": 0, "timed_out": False, "still_alive": False, "stdout": "80080000: 00000000 00000000 00000000 AF510006 00000000 00000000 00000000 00000000 00000000 00000000 00000007 00000000 00000000 00000000 00000000 08080001 00000000 00000000 00000008 00000000\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n", "stderr": "", "elapsed_ms": 5.0}
        if name == "safe_stop":
            return {"rc": 0, "timed_out": False, "still_alive": False, "stdout": "80080000: 00010000 00000000 00000000 AF510006 00000000 00000000 00000000 00000000 00000000 00000000 00000007 00000000 00000000 00000000 00000000 08080001 00000000 00000000 00000008 00000000\nT510_CTRL=0x00010080\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n", "stderr": "", "elapsed_ms": 5.0}
        return {"rc": 0, "timed_out": False, "still_alive": False, "stdout": "80080000: 00010001 00000000 00000000 AF510006 00000000 00000000 00000000 00000000 00000000 00000000 00000007 00000000 00000000 00000000 00000000 08080001 00000000 00000000 00000008 00000000\nT510_CTRL=0x00010001\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n", "stderr": "", "elapsed_ms": 5.0}
    adap33._run_xsdb_cmd = _mock_xsdb_timeout
    adap33.configure_telemetry(c33_dir / "sysmon_live.jsonl", tag="c33", epoch=1)
    mon_err33 = adap33.read_monitor_status(0.5)
    t33_lines = [json.loads(ln) for ln in (c33_dir / "sysmon_live.jsonl").read_text().splitlines() if ln.strip()]
    rec("task2_monitor_timeout_verbatim_logged", (
        mon_err33 is not None and "timed_out=True" in mon_err33
        and any("XSDB_TIMEOUT_VERBATIM_ERR" in str(x.get("raw_stderr", "")) for x in t33_lines)
    ), {"mon_err": mon_err33, "telem": t33_lines})

    # Case 34: Monitor exception -> verbatim logged + exception propagated
    def _mock_xsdb_exc(name, tcl, timeout_s=5.0, **kwargs):
        raise RuntimeError("XSDB_SOCKET_CRASH_VERBATIM")
    adap33._run_xsdb_cmd = _mock_xsdb_exc
    exc_caught = False
    try:
        adap33.read_monitor_status(1.0)
    except RuntimeError:
        exc_caught = True
    t33_after = [json.loads(ln) for ln in (c33_dir / "sysmon_live.jsonl").read_text().splitlines() if ln.strip()]
    rec("task2_monitor_exception_verbatim_logged", (
        exc_caught and any("XSDB_SOCKET_CRASH_VERBATIM" in str(x.get("raw_error", "")) for x in t33_after)
    ), {"exc_caught": exc_caught})

    # Case 35: CLI --rf-loopback-comb passthrough
    with _mock.patch.object(mch, "run_sync_multich", return_value={"status": "PASS", "tag": "cli_comb", "n_ch": 8}) as m_run:
        with _mock.patch.object(sys, "argv", [
            "af_sync_multich.py", "--tag", "cli_comb", "--n-ch", "8", "--out-dir", str(run_dir / "cli_comb"),
            "--epoch", "1", "--duration-s", "0.2", "--dry-run", "--rf-loopback-comb", "--physical-dac-banks", "8",
        ]):
            rc_cli = mch.main()
        called_adap = m_run.call_args.kwargs.get("adapter")
        called_comb = m_run.call_args.kwargs.get("rf_loopback_comb")
    rec("task3_cli_rf_loopback_comb_passthrough", (
        rc_cli == 0 and called_comb is True and getattr(called_adap, "rf_loopback_comb", False) is True
    ), {"called_comb": called_comb, "adapter_comb": getattr(called_adap, "rf_loopback_comb", None)})

    # Case 36: Formal A3 rejects non-8ch / 2-bank physical mode
    ok_2ch, err_2ch, _ = mch.validate_formal_a3_config(
        n_ch=2, expected_frames=4000, min_duration_s=0.1, max_duration_s=1.0,
        min_rate_pps=10000.0, max_rate_pps=30000.0, expected_start_sample_idx=0,
        expected_end_sample_idx=1999, expected_rf_signatures="0:100:500,1:200:500",
        require_ku5p_check=True, physical_dac_banks=8,
    )
    ok_2bk, err_2bk, _ = mch.validate_formal_a3_config(
        n_ch=8, expected_frames=16000, min_duration_s=0.1, max_duration_s=1.0,
        min_rate_pps=70000.0, max_rate_pps=90000.0, expected_start_sample_idx=0,
        expected_end_sample_idx=1999, expected_rf_signatures=a3_sigs,
        require_ku5p_check=True, physical_dac_banks=2,
    )
    rec("task3_formal_a3_requires_8ch_and_8_dac_banks", (
        (not ok_2ch) and "requires_8ch" in str(err_2ch)
        and (not ok_2bk) and "requires_8_physical_dac_banks" in str(err_2bk)
    ), {"err_2ch": err_2ch, "err_2bk": err_2bk})

    # Case 37: KU5P bad_frames != 0 counterexample & missing XDMA count & missing drain boundary
    neg_bad_frames = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4000, "bridge_in": 4000, "bridge_out": 4000, "bridge_drop": 0,
        "bad_frames_and_rf_mask": 0x00FF0003,
    }, frames_good=4000, expected_frames=4000, t510_tx_packets=4000, t510_fifo_drops=0, xdma_frames=4000, formal_a3=True, stop_drain_verified=True, expected_rf_mask=0x00FF)
    neg_xdma_missing = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4000, "bridge_in": 4000, "bridge_out": 4000, "bridge_drop": 0,
        "bad_frames_and_rf_mask": 0x00FF0000,
    }, frames_good=4000, expected_frames=4000, t510_tx_packets=4000, t510_fifo_drops=0, xdma_frames=None, formal_a3=True, stop_drain_verified=True)
    neg_undrained = kvc.validate_post_run_counters({
        "fcs_and_udp_errors": 0, "fec_uncorr": 0, "seq_gap": 0,
        "udp_rx_ok": 4000, "bridge_in": 4000, "bridge_out": 4000, "bridge_drop": 0,
        "bad_frames_and_rf_mask": 0x00FF0000,
    }, frames_good=4000, expected_frames=4000, t510_tx_packets=4000, t510_fifo_drops=0, xdma_frames=4000, formal_a3=True, stop_drain_verified=False)
    rec("task3_counterexamples_bad_frames_xdma_missing_undrained", (
        (not neg_bad_frames["ok"]) and any("nonzero_bad_frames:3" in e for e in neg_bad_frames["errors"])
        and (not neg_xdma_missing["ok"]) and any("missing_boundary:xdma_frames" in e for e in neg_xdma_missing["errors"])
        and (not neg_undrained["ok"]) and any("missing_boundary:stop_drain_unverified" in e for e in neg_undrained["errors"])
    ), {"bad_frames": neg_bad_frames["errors"], "xdma_missing": neg_xdma_missing["errors"], "undrained": neg_undrained["errors"]})

    # Case 38: Old verifier bypass (missing rf_signature_per_ch) rejected in formal_a3
    c38_dir = run_dir / "case38_old_verifier_bypass"
    c38_dir.mkdir(parents=True, exist_ok=True)
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 16000, "frames_bad": 0},
        "reader_parsed": {"stats": {"good": 16000}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.5,
    }):
        adap38 = _mock.MagicMock()
        adap38.read_baseline.return_value = {"ok": True}
        adap38.reset_ku5p_datapath.return_value = {"ok": True}
        adap38.prepare_rf0.return_value = {"ok": True, "modified": True}
        adap38.has_unreaped_control_child.return_value = False
        adap38.baseline_regs = {0x20: 0, 0x24: 0}
        adap38.pre_start_regs = {0x20: 0, 0x24: 0}
        adap38.stop_regs = {0x20: 16000, 0x24: 0}
        adap38.stop_timeout_s = 2.0; adap38.cmd_timeout_s = 2.0; adap38.monitor_timeout_s = 2.0; adap38.grace_s = 0.5
        adap38.sysmon_samples = []; adap38.dac_banks_verified = list(range(8)); adap38.trace = []
        adap38.read_ku5p_after.return_value = {"ok": True, "ku5p": {"bridge_in": 16000, "bridge_out": 16000, "bridge_drop": 0}}
        res38 = mch.run_sync_multich(
            tag="case38", n_ch=8, out_dir=c38_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
            epoch=1, duration_s=0.2, dry_run=True, adapter=adap38, physical_dac_banks=8, formal_a3=True,
            min_duration_s=0.1, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
            expected_start_sample_idx=0, expected_end_sample_idx=1999,
            expected_rf_signatures=a3_sigs,
        )
    rec("task3_old_verifier_bypass_rejected", (
        res38["status"] == "FAIL" and res38["checks"].get("formal_a3_rf_signatures_ok") is False
    ), {"status": res38["status"], "failed_checks": res38.get("failed_checks")})

    # Case 39: Early abort uncovered_duration_s > 0 & non-negative tail_drops + reconciliation_evidence
    c39_dir = run_dir / "case39_early_abort_tail_nonneg"
    c39_dir.mkdir(parents=True, exist_ok=True)
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "FAIL", "stream_entered": True, "abort_reasons": ["monitor_temp_abort"],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 8000, "frames_bad": 0},
        "reader_parsed": {"stats": {"good": 8000}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.5,
    }):
        adap39 = _mock.MagicMock()
        adap39.read_baseline.return_value = {"ok": True}
        adap39.reset_ku5p_datapath.return_value = {"ok": True}
        adap39.prepare_rf0.return_value = {"ok": True, "modified": True}
        adap39.has_unreaped_control_child.return_value = False
        adap39.baseline_regs = {0x20: 0, 0x24: 0}
        adap39.pre_start_regs = {0x20: 0, 0x24: 0}
        adap39.stop_regs = {0x20: 8200, 0x24: 0}
        adap39.stop_timeout_s = 2.0; adap39.cmd_timeout_s = 2.0; adap39.monitor_timeout_s = 2.0; adap39.grace_s = 0.5
        adap39.sysmon_samples = []; adap39.dac_banks_verified = list(range(8)); adap39.trace = []
        adap39.read_ku5p_after.return_value = {"ok": True, "ku5p": {"bridge_in": 8200, "bridge_out": 8000, "bridge_drop": 200}}
        res39 = mch.run_sync_multich(
            tag="case39", n_ch=8, out_dir=c39_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
            epoch=1, duration_s=0.2, dry_run=True, adapter=adap39, physical_dac_banks=8, formal_a3=False, require_ku5p_check=True,
        )
    wvt39 = res39.get("window_vs_tail_drops") or {}
    rec_ev39 = res39.get("reconciliation_evidence") or {}
    rec("task3_early_abort_uncovered_duration_and_nonneg_tail", (
        wvt39.get("early_abort") is True
        and (wvt39.get("uncovered_duration_s") or 0) > 0
        and wvt39.get("tail_drop_attribution_status") == "unknown"
        and wvt39.get("estimated_post_stop_tail_drops") is None
        and wvt39.get("unattributable_drops") == 200
        and wvt39.get("early_stop_uncovered_frames") == 7800
        and "stop_source_evidence" in rec_ev39
        and "drain_evidence" in rec_ev39
        and "residual_evidence" in rec_ev39
    ), {"wvt": wvt39, "rec_ev_keys": list(rec_ev39.keys())})

    # Case 40: Formal A3 full conservation positive (aligned source cutoff + XDMA + KU5P raw counters + 8 RF sigs + boundaries)
    c40_dir = run_dir / "case40_formal_a3_full_conservation_pass"
    c40_dir.mkdir(parents=True, exist_ok=True)
    c40_ku5p_stdout = "\n".join([
        "JSON_START",
        "USR_ACCESS=0xaf000016",
        "OUT:vio_cmd=0618c00",
        "IN:status_word=00000001",
        "IN:snap_data_sys_1=f00fffff",
        "IN:snap_data_sys_2=00003e80",
        "IN:snap_data_sys_8=00000000",
        "IN:snap_data_sys_9=00000000",
        "IN:snap_data_sys_10=00000000",
        "IN:snap_data_sys_13=00003e80",
        "IN:snap_data_sys=00000000",
        "IN:snap_pcie_sys_1=00003e80",
        "IN:snap_pcie_sys_11=00000000",
        "IN:snap_pcie_sys_12=00ff0000",
        "JSON_END",
    ])
    c40_per_ch = {str(c): {"checked": 2000, "failures": 0} for c in range(8)}
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 16000, "frames_bad": 0, "rf_signature_per_ch": c40_per_ch},
        "reader_parsed": {"stats": {"good": 16000}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.4,
    }):
        adap40 = mch.MultiChLiveBoardAdapter(
            xsdb_bin="true", hw_url="x", t510_serial="x",
            n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
            vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
        )
        adap40.baseline_regs = {0x0C: 0xAF510006, 0x20: 100, 0x24: 0, 0x48: 0x00000008, 0x4C: 0}
        adap40.pre_start_regs = dict(adap40.baseline_regs)
        adap40.stop_regs = {0x0C: 0xAF510006, 0x20: 16100, 0x24: 0, 0x34: 0, 0x38: 0, 0x3C: 0x08080001, 0x48: 0x00000008, 0x4C: 0}
        with _mock.patch.object(adap40, "read_baseline", return_value={"ok": True}), \
             _mock.patch.object(adap40, "reset_ku5p_datapath", return_value={"ok": True}), \
             _mock.patch.object(adap40, "prepare_rf0", return_value={"ok": True, "modified": True}), \
             _mock.patch.object(adap40, "has_unreaped_control_child", return_value=False), \
             _mock.patch.object(mch.diag, "run_bounded_control_cmd", side_effect=lambda *args, **kw: {
                 "rc": 0, "timed_out": False, "still_alive": False,
                 "stdout": c40_ku5p_stdout.replace("IN:status_word=00000001", f"IN:status_word={(int(time.monotonic() * 10) & 255) << 4 | 1:08x}"),
                 "stderr": "", "elapsed_ms": 5.0}):
            res40 = mch.run_sync_multich(
                tag="case40", n_ch=8, out_dir=c40_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=1, duration_s=0.2, dry_run=True, adapter=adap40, physical_dac_banks=8, formal_a3=True,
                ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                min_duration_s=0.1, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
                expected_start_sample_idx=0, expected_end_sample_idx=1999,
                expected_rf_signatures=a3_sigs,
            )
    rec("formal_a3_full_conservation_positive", (
        res40["status"] == "PASS"
        and res40["checks"].get("stop_drain_verified") is True
        and res40["checks"].get("ku5p_after_ok") is True
        and res40["checks"].get("t510_fault_regs_ok") is True
        and "stop_source_evidence" in (res40.get("reconciliation_evidence") or {})
        and "drain_evidence" in (res40.get("reconciliation_evidence") or {})
        and "residual_evidence" in (res40.get("reconciliation_evidence") or {})
    ), {"status": res40["status"], "failed": res40.get("failed_checks")})

    # Case 41: Old KU5P parser (check() only, no validate_post_run_counters) rejected
    c41_dir = run_dir / "case41_old_ku5p_parser_rejected"
    c41_dir.mkdir(parents=True, exist_ok=True)
    old_parser = c41_dir / "old_ku5p_check.py"
    old_parser.write_text("def check(stdout, expected_usr_access=None):\n    return {'usr_access': '0xaf000016', 'bridge_in': 16000, 'bridge_out': 16000, 'bridge_drop': 0}\n", encoding="utf-8")
    adap41 = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
        vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
    )
    with _mock.patch.object(mch.diag, "run_bounded_control_cmd", return_value={"rc": 0, "timed_out": False, "still_alive": False, "stdout": c40_ku5p_stdout, "stderr": "", "elapsed_ms": 5.0}):
        res41 = adap41.read_ku5p_after(
            old_parser, require_checker=True, formal_a3=True,
            frames_good=16000, expected_frames=16000, t510_tx_packets=16000, t510_fifo_drops=0,
            xdma_frames=16000, stop_drain_verified=True, expected_rf_mask=0x00FF,
        )
    rec("formal_a3_old_ku5p_parser_check_only_rejected", (
        res41.get("ok") is False and "ku5p_counter_validator_missing" in str(res41.get("error", ""))
    ), res41)

    # Case 42: 500 bridge drops + missing boundary (stop_elapsed_s=None) + auto_tail_drops=True rejected
    c42_dir = run_dir / "case42_500_drops_missing_boundary_auto_tail_rejected"
    c42_dir.mkdir(parents=True, exist_ok=True)
    c42_ku5p_stdout = c40_ku5p_stdout.replace("IN:snap_data_sys_2=00003e80", "IN:snap_data_sys_2=00004074").replace("IN:snap_data_sys_13=00003e80", "IN:snap_data_sys_13=00004074").replace("IN:snap_data_sys=00000000", "IN:snap_data_sys=000001f4")
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 16000, "frames_bad": 0, "rf_signature_per_ch": c40_per_ch},
        "reader_parsed": {"stats": {"good": 16000}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": None,
    }):
        adap42 = mch.MultiChLiveBoardAdapter(
            xsdb_bin="true", hw_url="x", t510_serial="x",
            n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
            vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
        )
        adap42.baseline_regs = {0x0C: 0xAF510006, 0x20: 0, 0x24: 0, 0x48: 0x00000008, 0x4C: 0}
        adap42.pre_start_regs = dict(adap42.baseline_regs)
        adap42.stop_regs = {0x0C: 0xAF510006, 0x20: 16500, 0x24: 0, 0x34: 0, 0x38: 0, 0x3C: 0x08080001, 0x48: 0x00000008, 0x4C: 0}
        with _mock.patch.object(adap42, "read_baseline", return_value={"ok": True}), \
             _mock.patch.object(adap42, "reset_ku5p_datapath", return_value={"ok": True}), \
             _mock.patch.object(adap42, "prepare_rf0", return_value={"ok": True, "modified": True}), \
             _mock.patch.object(adap42, "has_unreaped_control_child", return_value=False), \
             _mock.patch.object(mch.diag, "run_bounded_control_cmd", return_value={"rc": 0, "timed_out": False, "still_alive": False, "stdout": c42_ku5p_stdout, "stderr": "", "elapsed_ms": 5.0}):
            res42 = mch.run_sync_multich(
                tag="case42", n_ch=8, out_dir=c42_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=1, duration_s=0.2, dry_run=True, adapter=adap42, physical_dac_banks=8, formal_a3=True, auto_tail_drops=True,
                ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                min_duration_s=0.1, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
                expected_start_sample_idx=0, expected_end_sample_idx=1999,
                expected_rf_signatures=a3_sigs,
            )
    rec("formal_a3_500_drops_missing_boundary_auto_tail_rejected", (
        res42["status"] == "FAIL"
        and res42["checks"].get("stop_drain_verified") is False
        and res42["checks"].get("ku5p_after_ok") is False
    ), {"status": res42["status"], "failed": res42.get("failed_checks"), "ku5p_err": (res42.get("ku5p_after") or {}).get("error")})

    # Case 43: Missing independent XDMA count rejected
    c43_dir = run_dir / "case43_missing_xdma_count_rejected"
    c43_dir.mkdir(parents=True, exist_ok=True)
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 16000, "frames_bad": 0, "rf_signature_per_ch": c40_per_ch},
        "reader_parsed": {"stats": {}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.4,
    }):
        adap43 = mch.MultiChLiveBoardAdapter(
            xsdb_bin="true", hw_url="x", t510_serial="x",
            n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
            vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
        )
        adap43.baseline_regs = {0x0C: 0xAF510006, 0x20: 0, 0x24: 0, 0x48: 0x00000008, 0x4C: 0}
        adap43.pre_start_regs = dict(adap43.baseline_regs)
        adap43.stop_regs = {0x0C: 0xAF510006, 0x20: 16000, 0x24: 0, 0x34: 0, 0x38: 0, 0x3C: 0x08080001, 0x48: 0x00000008, 0x4C: 0}
        with _mock.patch.object(adap43, "read_baseline", return_value={"ok": True}), \
             _mock.patch.object(adap43, "reset_ku5p_datapath", return_value={"ok": True}), \
             _mock.patch.object(adap43, "prepare_rf0", return_value={"ok": True, "modified": True}), \
             _mock.patch.object(adap43, "has_unreaped_control_child", return_value=False), \
             _mock.patch.object(mch.diag, "run_bounded_control_cmd", return_value={"rc": 0, "timed_out": False, "still_alive": False, "stdout": c40_ku5p_stdout, "stderr": "", "elapsed_ms": 5.0}):
            res43 = mch.run_sync_multich(
                tag="case43", n_ch=8, out_dir=c43_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=1, duration_s=0.2, dry_run=True, adapter=adap43, physical_dac_banks=8, formal_a3=True,
                ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                min_duration_s=0.1, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
                expected_start_sample_idx=0, expected_end_sample_idx=1999,
                expected_rf_signatures=a3_sigs,
            )
    rec("formal_a3_missing_xdma_count_rejected", (
        res43["status"] == "FAIL"
        and res43["checks"].get("stop_drain_verified") is False
        and "missing_boundary:xdma_frames" in str((res43.get("ku5p_after") or {}).get("error", ""))
    ), {"status": res43["status"], "ku5p_err": (res43.get("ku5p_after") or {}).get("error")})

    # Case 44: Unexplained residual rejected
    c44_dir = run_dir / "case44_unexplained_residual_rejected"
    c44_dir.mkdir(parents=True, exist_ok=True)
    c44_ku5p_stdout = c40_ku5p_stdout.replace("IN:snap_data_sys_2=00003e80", "IN:snap_data_sys_2=00003eb2").replace("IN:snap_data_sys_13=00003e80", "IN:snap_data_sys_13=00003eb2")
    with _mock.patch.object(mch.diag, "run_bounded_control_cmd", return_value={"rc": 0, "timed_out": False, "still_alive": False, "stdout": c44_ku5p_stdout, "stderr": "", "elapsed_ms": 5.0}):
        res44 = adap41.read_ku5p_after(
            Path(__file__).resolve().parent / "ku5p_vio_check.py", require_checker=True, formal_a3=True,
            frames_good=16000, expected_frames=16000, t510_tx_packets=16050, t510_fifo_drops=0,
            xdma_frames=16000, stop_drain_verified=True, max_inflight_residual=0, expected_rf_mask=0x00FF,
        )
    rec("formal_a3_unexplained_residual_rejected", (
        res44.get("ok") is False and "bridge_conservation_mismatch" in str(res44.get("error", ""))
    ), res44)

    # Case 45: Early abort distinguishes uncovered duration from in-window missing frames
    c45_dir = run_dir / "case45_early_abort_distinguishes_uncovered_vs_missing"
    c45_dir.mkdir(parents=True, exist_ok=True)
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "FAIL", "stream_entered": True, "abort_reasons": ["monitor_fault"],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 8000, "frames_bad": 0},
        "reader_parsed": {"stats": {"good": 8000}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.4,
    }):
        adap45 = _mock.MagicMock()
        adap45.read_baseline.return_value = {"ok": True}
        adap45.reset_ku5p_datapath.return_value = {"ok": True}
        adap45.prepare_rf0.return_value = {"ok": True, "modified": True}
        adap45.has_unreaped_control_child.return_value = False
        adap45.telemetry_errors = []
        adap45.expected_version = 0xAF510006
        adap45.baseline_regs = {0x0C: 0xAF510006, 0x20: 0, 0x24: 0, 0x48: 0x00000008, 0x4C: 0}
        adap45.pre_start_regs = dict(adap45.baseline_regs)
        adap45.stop_regs = {0x0C: 0xAF510006, 0x20: 8200, 0x24: 0, 0x48: 0x00000008, 0x4C: 0}
        adap45.stop_timeout_s = 2.0; adap45.cmd_timeout_s = 2.0; adap45.monitor_timeout_s = 2.0; adap45.grace_s = 0.5
        adap45.sysmon_samples = []; adap45.dac_banks_verified = list(range(8)); adap45.trace = []
        adap45.read_ku5p_after.return_value = {"ok": False, "error": "early_abort"}
        res45 = mch.run_sync_multich(
            tag="case45", n_ch=8, out_dir=c45_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
            epoch=1, duration_s=0.2, dry_run=True, adapter=adap45, physical_dac_banks=8, formal_a3=False, require_ku5p_check=True,
        )
    wvt45 = res45.get("window_vs_tail_drops") or {}
    rec("formal_a3_early_abort_distinguishes_uncovered_vs_missing", (
        wvt45.get("uncovered_frames") == 7800
        and wvt45.get("in_window_missing_frames") == 200
        and (wvt45.get("uncovered_duration_s") or 0) > 0
    ), wvt45)

    # Case 46: 0xAF510006 latched fault after link recovery rejected (even with good frames/RF sigs)
    c46_dir = run_dir / "case46_latched_fault_after_link_recovery_rejected"
    c46_dir.mkdir(parents=True, exist_ok=True)
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 16000, "frames_bad": 0, "rf_signature_per_ch": c40_per_ch},
        "reader_parsed": {"stats": {"good": 16000}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.4,
    }):
        adap46 = mch.MultiChLiveBoardAdapter(
            xsdb_bin="true", hw_url="x", t510_serial="x",
            n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
            vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
        )
        adap46.baseline_regs = {0x0C: 0xAF510006, 0x20: 0, 0x24: 0, 0x48: 0x00000008, 0x4C: 0}
        adap46.pre_start_regs = dict(adap46.baseline_regs)
        adap46.stop_regs = {0x0C: 0xAF510006, 0x20: 16000, 0x24: 0, 0x34: 0, 0x38: 0, 0x3C: 0x08080001, 0x48: 0x00010009, 0x4C: 1234}
        with _mock.patch.object(adap46, "read_baseline", return_value={"ok": True}), \
             _mock.patch.object(adap46, "reset_ku5p_datapath", return_value={"ok": True}), \
             _mock.patch.object(adap46, "prepare_rf0", return_value={"ok": True, "modified": True}), \
             _mock.patch.object(adap46, "has_unreaped_control_child", return_value=False), \
             _mock.patch.object(mch.diag, "run_bounded_control_cmd", return_value={"rc": 0, "timed_out": False, "still_alive": False, "stdout": c40_ku5p_stdout, "stderr": "", "elapsed_ms": 5.0}):
            res46 = mch.run_sync_multich(
                tag="case46", n_ch=8, out_dir=c46_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=1, duration_s=0.2, dry_run=True, adapter=adap46, physical_dac_banks=8, formal_a3=True,
                ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                min_duration_s=0.1, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
                expected_start_sample_idx=0, expected_end_sample_idx=1999,
                expected_rf_signatures=a3_sigs,
            )
    rec("v6_latched_fault_after_link_recovery_rejected", (
        res46["status"] == "FAIL" and res46["checks"].get("t510_fault_regs_ok") is False
    ), {"status": res46["status"], "failed": res46.get("failed_checks")})

    # Case 47: Missing SYSMON or missing 0x48/0x4C rejected
    adap47 = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
    )
    def _mrd_lines(words):
        return "\n".join(f"{0x80080000 + i*4:08X}: {w:08X}" for i, w in enumerate(words))
    w20 = [0,0,0x0249F0A6,0xAF510006,0,0,0,0,0,0,7,0,0,0,0,0x08080001,0,0,8,0]
    w16 = w20[:16]
    with _mock.patch.object(adap47, "_run_xsdb_cmd", return_value={
        "rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 5.0,
        "stdout": _mrd_lines(w20) + "\n",
    }):
        r47_sysmon = adap47.read_baseline(1)
    with _mock.patch.object(adap47, "_run_xsdb_cmd", return_value={
        "rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 5.0,
        "stdout": _mrd_lines(w16) + "\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n",
    }):
        r47_regs = adap47.read_baseline(1)
    rec("v6_missing_sysmon_or_fault_regs_rejected", (
        r47_sysmon.get("ok") is False and "sysmon_missing" in str(r47_sysmon.get("error", ""))
        and r47_regs.get("ok") is False and "missing_8t8r_fault_registers" in str(r47_regs.get("error", ""))
    ), {"sysmon_err": r47_sysmon.get("error"), "regs_err": r47_regs.get("error")})

    # Case 48: Unwritable sysmon_live.jsonl rejected
    c48_dir = run_dir / "case48_telemetry_unwritable_rejected"
    c48_dir.mkdir(parents=True, exist_ok=True)
    (c48_dir / "sysmon_live.jsonl").mkdir(exist_ok=True)  # directory at file path -> IsADirectoryError (OSError)
    res48 = mch.run_sync_multich(
        tag="case48", n_ch=8, out_dir=c48_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
        epoch=1, duration_s=0.1, dry_run=True, physical_dac_banks=8,
    )
    rec("telemetry_unwritable_rejected", (
        res48["status"] == "FAIL" and "telemetry_unwritable" in str(res48.get("abort_reasons", []))
    ), {"status": res48["status"], "reasons": res48.get("abort_reasons")})

    # Case 49: Monitor timeout -> bounded stop + DAC_CTRL=0 + reap, and unconfirmed stop keeps restart lock
    c49_dir = run_dir / "case49_monitor_timeout_bounded_stop_and_lock"
    c49_dir.mkdir(parents=True, exist_ok=True)
    adap49 = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
    )
    adap49.configure_telemetry(c49_dir / "sysmon_live.jsonl", tag="case49", epoch=1)
    with _mock.patch.object(adap49, "_run_xsdb_cmd", return_value={
        "rc": 124, "timed_out": True, "still_alive": False, "stdout": "", "stderr": "xsdb timeout", "elapsed_ms": 2000.0,
    }):
        mon49_err = adap49.read_monitor_status(0.5)
    with _mock.patch.object(adap49, "_run_xsdb_cmd", return_value={
        "rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 25.0,
        "stdout": _mrd_lines([0x00010080] + w20[1:]) + "\nT510_CTRL=0x00010080\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n",
    }):
        stop49_ok = adap49.issue_stop_write_and_readback(1, 0x00010080, "monitor_timeout")
    rec("monitor_timeout_bounded_stop_dac_zero_and_0x48_0x4C_read", (
        "monitor_cmd_failed:rc=124:timed_out=True" in str(mon49_err)
        and stop49_ok.get("dac_ctrl_readback") == "0x00000000"
        and (0x48 in adap49.stop_regs) and (0x4C in adap49.stop_regs)
    ), {"mon_err": mon49_err, "stop_rb": stop49_ok.get("dac_ctrl_readback"), "has_48_4C": (0x48 in adap49.stop_regs and 0x4C in adap49.stop_regs)})

    # Case 50: Codex 500-frame counterexample (xdma=400, verifier=400, bridge_in=900, bridge_out=400, bridge_drop=500, stop_elapsed_s=0.02, no split-window boundary) MUST FAIL
    c50_dir = run_dir / "case50_codex_500_drop_counterexample"
    c50_dir.mkdir(parents=True, exist_ok=True)
    c50_ku5p_stdout = "\n".join([
        "JSON_START",
        "USR_ACCESS=0xaf000016",
        "OUT:vio_cmd=0618c00",
        "IN:status_word=00000001",
        "IN:snap_data_sys_1=f00fffff",
        "IN:snap_data_sys_2=00000384",
        "IN:snap_data_sys_8=00000000",
        "IN:snap_data_sys_9=00000000",
        "IN:snap_data_sys_10=00000000",
        "IN:snap_data_sys_13=00000384",
        "IN:snap_data_sys=000001f4",
        "IN:snap_pcie_sys_1=00000190",
        "IN:snap_pcie_sys_11=00000000",
        "IN:snap_pcie_sys_12=00ff0000",
        "JSON_END",
    ])
    c50_per_ch = {str(c): {"checked": 50, "failures": 0} for c in range(8)}
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 400, "frames_bad": 0, "rf_signature_per_ch": c50_per_ch},
        "reader_parsed": {"stats": {"good": 400}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.02,
    }):
        adap50 = mch.MultiChLiveBoardAdapter(
            xsdb_bin="true", hw_url="x", t510_serial="x",
            n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
            vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
        )
        adap50.baseline_regs = {0x0C: 0xAF510006, 0x20: 0, 0x24: 0, 0x2C: 0, 0x48: 0x00000008, 0x4C: 0}
        adap50.pre_start_regs = dict(adap50.baseline_regs)
        adap50.stop_regs = {0x0C: 0xAF510006, 0x20: 900, 0x24: 0, 0x2C: 900, 0x34: 0, 0x38: 0, 0x3C: 0x08080001, 0x48: 0x00000008, 0x4C: 0}
        with _mock.patch.object(adap50, "read_baseline", return_value={"ok": True}), \
             _mock.patch.object(adap50, "reset_ku5p_datapath", return_value={"ok": True}), \
             _mock.patch.object(adap50, "prepare_rf0", return_value={"ok": True, "modified": True}), \
             _mock.patch.object(adap50, "has_unreaped_control_child", return_value=False), \
             _mock.patch.object(mch.diag, "run_bounded_control_cmd", return_value={"rc": 0, "timed_out": False, "still_alive": False, "stdout": c50_ku5p_stdout, "stderr": "", "elapsed_ms": 5.0}):
            res50 = mch.run_sync_multich(
                tag="case50", n_ch=8, out_dir=c50_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=1, duration_s=0.005, dry_run=True, adapter=adap50, physical_dac_banks=8, formal_a3=True,
                auto_tail_drops=True,
                ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                min_duration_s=0.001, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
                expected_start_sample_idx=0, expected_end_sample_idx=49,
                expected_rf_signatures=a3_sigs,
            )
    rec("codex_500_drop_counterexample_rejected", (
        res50["status"] == "FAIL"
        and res50["checks"].get("ku5p_after_ok") is False
        and "unexplained_bridge_drop:500:allow=0" in str(res50.get("ku5p_after", {}).get("error", ""))
        and res50["reconciliation_evidence"]["science_window_cutoff"]["split_window_boundary_verified"] is False
    ), {"status": res50["status"], "ku5p_err": res50.get("ku5p_after", {}).get("error")})

    # Case 51: Split-window boundary-evidenced tail-drop positive (pre_stop=400, total=432, bridge_drop=32) MUST PASS
    c51_dir = run_dir / "case51_split_window_tail_drop_positive"
    c51_dir.mkdir(parents=True, exist_ok=True)
    c51_ku5p_stdout = "\n".join([
        "JSON_START",
        "USR_ACCESS=0xaf000016",
        "OUT:vio_cmd=0618c00",
        "IN:status_word=00000001",
        "IN:snap_data_sys_1=f00fffff",
        "IN:snap_data_sys_2=000001b0",
        "IN:snap_data_sys_8=00000000",
        "IN:snap_data_sys_9=00000000",
        "IN:snap_data_sys_10=00000000",
        "IN:snap_data_sys_13=000001b0",
        "IN:snap_data_sys=00000020",
        "IN:snap_pcie_sys_1=00000190",
        "IN:snap_pcie_sys_11=00000000",
        "IN:snap_pcie_sys_12=00ff0000",
        "JSON_END",
    ])
    with _mock.patch.object(mch, "run_supervised_capture", return_value={
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x00010080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"frames_good": 400, "frames_bad": 0, "first_sample_idx": 0, "last_sample_idx": 49, "rf_signature_per_ch": c50_per_ch},
        "reader_parsed": {"stats": {"good": 400}},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "pre_stop_t510_tx_packets": 400,
        "stop_elapsed_s": 0.02,
    }):
        adap51 = mch.MultiChLiveBoardAdapter(
            xsdb_bin="true", hw_url="x", t510_serial="x",
            n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
            vivado_bin="true", ku5p_reset_tcl="ku5p_vio_helper.tcl",
        )
        adap51.baseline_regs = {0x0C: 0xAF510006, 0x20: 0, 0x24: 0, 0x2C: 0, 0x48: 0x00000008, 0x4C: 0}
        adap51.pre_start_regs = dict(adap51.baseline_regs)
        adap51.stop_regs = {0x0C: 0xAF510006, 0x20: 432, 0x24: 0, 0x2C: 432, 0x34: 0, 0x38: 0, 0x3C: 0x08080001, 0x48: 0x00000008, 0x4C: 0}
        with _mock.patch.object(adap51, "read_baseline", return_value={"ok": True}), \
             _mock.patch.object(adap51, "reset_ku5p_datapath", return_value={"ok": True}), \
             _mock.patch.object(adap51, "prepare_rf0", return_value={"ok": True, "modified": True}), \
             _mock.patch.object(adap51, "has_unreaped_control_child", return_value=False), \
             _mock.patch.object(mch.diag, "run_bounded_control_cmd", side_effect=lambda *args, **kwargs: {
                 "rc": 0, "timed_out": False, "still_alive": False,
                 "stdout": c51_ku5p_stdout.replace("00000001", f"{((int(time.monotonic() * 10) & 255) << 4 | 1):08x}", 1),
                 "stderr": "", "elapsed_ms": 5.0,
             }):
            res51 = mch.run_sync_multich(
                tag="case51", n_ch=8, out_dir=c51_dir, dev_path="/dev/null", reader_bin=READER_BIN, verifier_bin=VERIFIER_BIN,
                epoch=1, duration_s=0.005, dry_run=True, adapter=adap51, physical_dac_banks=8, formal_a3=True,
                auto_tail_drops=True,
                ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                min_duration_s=0.001, max_duration_s=1.0, min_rate_pps=70000.0, max_rate_pps=90000.0,
                expected_start_sample_idx=0, expected_end_sample_idx=49,
                expected_rf_signatures=a3_sigs,
            )
    rec("split_window_tail_drop_evidenced_positive", (
        res51["status"] == "PASS"
        and res51["reconciliation_evidence"]["science_window_cutoff"]["split_window_boundary_verified"] is True
        and res51["reconciliation_evidence"]["science_window_cutoff"]["post_stop_tail_tx_packets"] == 32
        and res51["reconciliation_evidence"]["residual_evidence"]["ku5p_granularity"] == "end_of_run"
    ), {"status": res51["status"], "failed": res51.get("failed_checks")})

    # Case 52: XSDB rc=0 missing 0x20/0x24/0x2C -> sysmon_live.jsonl marks missing + raw_stdout + window rejected
    c52_dir = run_dir / "case52_xsdb_missing_source_counters"
    c52_dir.mkdir(parents=True, exist_ok=True)
    adap52 = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
    )
    adap52.configure_telemetry(c52_dir / "sysmon_live.jsonl", tag="case52", epoch=1)
    # Build mrd stdout omitting 0x20, 0x24, 0x2C
    mrd_omit = "\n".join(
        f"{0x80080000 + i*4:08X}: {w:08X}"
        for i, w in enumerate(w20)
        if i * 4 not in (0x20, 0x24, 0x2C)
    ) + "\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n"
    with _mock.patch.object(adap52, "_run_xsdb_cmd", return_value={
        "rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 5.0,
        "stdout": mrd_omit,
    }):
        b52 = adap52.read_baseline(1)
        m52 = adap52.read_monitor_status(0.25)
    tel_lines52 = [json.loads(line) for line in (c52_dir / "sysmon_live.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rec("xsdb_rc0_missing_0x20_0x24_0x2C_marked_and_rejected", (
        b52.get("ok") is False
        and "missing_source_counters:0x20,0x24,0x2c" in str(b52.get("error", ""))
        and "missing_source_counters:0x20,0x24,0x2c" in str(m52)
        and len(tel_lines52) == 2
        and all(
            t.get("ok") is False
            and t.get("source_counters_valid") is False
            and t.get("missing_source_counters") == ["0x20", "0x24", "0x2c"]
            and "SYSMON_T_RAW=0000a000" in str(t.get("raw_stdout", ""))
            for t in tel_lines52
        )
    ), {"b52_err": b52.get("error"), "m52": m52, "tel_count": len(tel_lines52)})

    # Case 53: Real run_supervised_capture with offline mock reader/verifier + mock adapter (normal, monitor_timeout, stop_timeout)
    c53_dir = run_dir / "case53_real_supervisor_offline_mocks"
    c53_dir.mkdir(parents=True, exist_ok=True)
    mock_rdr = c53_dir / "mock_reader.py"
    mock_ver = c53_dir / "mock_verifier.py"
    mock_rdr.write_text(
        "#!/usr/bin/env python3\n"
        "import signal, sys, time\n"
        "stop_req = False\n"
        "def _h(s, f):\n"
        "    global stop_req\n"
        "    stop_req = True\n"
        "signal.signal(signal.SIGTERM, _h)\n"
        "sys.stderr.write('READY mode=sync strict_align=1\\n')\n"
        "sys.stderr.flush()\n"
        "t0 = time.monotonic()\n"
        "while not stop_req and (time.monotonic() - t0) < 0.25:\n"
        "    time.sleep(0.02)\n"
        "sys.stderr.write('STATS reached_end=1 inflight_at_exit=0 timed_out=0 overruns=0 bad_len=0 good=400 bytes_written=1603200\\n')\n"
        "sys.stderr.flush()\n",
        encoding="utf-8",
    )
    mock_ver.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "out_p = sys.argv[sys.argv.index('--out') + 1]\n"
        "sys.stdin.buffer.read()\n"
        "with open(out_p, 'w') as f:\n"
        "    json.dump({'status':'PASS','frames_good':400,'frames_bad':0,'bytes_read':400*4008,'seq_gap':0,'seq_gaps_b0':0,'seq_gaps':{'0':0},'incomplete_timestamps':0,'first_sample_idx':0,'last_sample_idx':49}, f)\n",
        encoding="utf-8",
    )
    mock_rdr.chmod(0o755)
    mock_ver.chmod(0o755)

    def _run_sup_53(sub_dir, adap_obj, dur_s):
        sub_dir.mkdir(parents=True, exist_ok=True)
        ctrl = mch.diag.SyncDiagController(adap_obj, epoch=1)
        with _mock.patch.object(ctrl, "start_stream", return_value=None):
            return mch.run_supervised_capture(
                tag=sub_dir.name, out_dir=sub_dir, dev_path="/dev/null",
                rx_mode="sync", verifier_mode="c",
                reader_bin=mock_rdr, verifier_bin=mock_ver,
                n_ch=8, duration_s=dur_s, expected_frames=400, epoch=1,
                fs_tod_hz=mch.diag.FIXED_FS_TOD_HZ, frame_len=mch.diag.FIXED_FRAME_BYTES,
                content_mode="nonzero_nonfrozen", idle_timeout_s=2.0, flush_s=0.0,
                telem_s=0.05, wall_grace_s=2.0, stop_grace_s=1.0,
                stop_cb_timeout_s=1.0, cancel_cb_timeout_s=0.5,
                start_timeout_s=2.0, monitor_timeout_s=0.5,
                expected_ctrl_low=mch.diag.CTRL_IDLE_LOW,
                expected_ctrl_low_mask=mch.diag.CTRL_LOW_MASK,
                allow_offline_noop=False,
                start_stream_cb=ctrl.start_stream,
                cancel_start_cb=ctrl.cancel_start,
                safe_stop_cb=ctrl.safe_stop,
                monitor_cb=ctrl.monitor,
                monitor_interval_s=0.05,
            )

    # 53a: Normal supervised run
    c53a_dir = c53_dir / "normal"
    adap53a = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
    )
    adap53a.configure_telemetry(c53a_dir / "sysmon_live.jsonl", tag="c53a", epoch=1)
    stop_calls_53a = []
    def _mock_xsdb_53a(name, tcl, timeout_s=10.0, **kwargs):
        if name in ("safe_stop", "safe_stop_ctrl"):
            stop_calls_53a.append(name)
            return {"rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 15.0,
                    "stdout": _mrd_lines([0x00010080] + w20[1:]) + "\nT510_CTRL=0x00010080\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n"}
        return {"rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 5.0,
                "stdout": _mrd_lines(w20) + "\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n"}
    with _mock.patch.object(adap53a, "_run_xsdb_cmd", side_effect=_mock_xsdb_53a):
        sup53a = _run_sup_53(c53a_dir, adap53a, 0.15)

    # 53b: Monitor timeout -> single bounded stop + DAC_CTRL=0 + child reaped
    c53b_dir = c53_dir / "mon_timeout"
    adap53b = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
    )
    adap53b.configure_telemetry(c53b_dir / "sysmon_live.jsonl", tag="c53b", epoch=1)
    stop_calls_53b = []
    def _mock_xsdb_53b(name, tcl, timeout_s=10.0, **kwargs):
        if name == "monitor_poll":
            return {"rc": 124, "timed_out": True, "still_alive": False, "stdout": "", "stderr": "mon timeout", "elapsed_ms": 500.0}
        if name in ("safe_stop", "safe_stop_ctrl"):
            stop_calls_53b.append(name)
            return {"rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 15.0,
                    "stdout": _mrd_lines([0x00010080] + w20[1:]) + "\nT510_CTRL=0x00010080\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n"}
        return {"rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 5.0,
                "stdout": _mrd_lines(w20) + "\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n"}
    with _mock.patch.object(adap53b, "_run_xsdb_cmd", side_effect=_mock_xsdb_53b):
        sup53b = _run_sup_53(c53b_dir, adap53b, 0.3)

    # 53c: Stop timeout -> restart_inhibited + lock file written
    c53c_dir = c53_dir / "stop_timeout"
    adap53c = mch.MultiChLiveBoardAdapter(
        xsdb_bin="true", hw_url="x", t510_serial="x",
        n_ch=8, physical_dac_banks=8, expected_t510_version=0xAF510006,
    )
    adap53c.configure_telemetry(c53c_dir / "sysmon_live.jsonl", tag="c53c", epoch=1)
    stop_calls_53c = []
    def _mock_xsdb_53c(name, tcl, timeout_s=10.0, **kwargs):
        if name in ("safe_stop", "safe_stop_ctrl"):
            stop_calls_53c.append(name)
            return {"rc": 124, "timed_out": True, "still_alive": False, "stderr": "stop timeout", "elapsed_ms": 1000.0}
        return {"rc": 0, "timed_out": False, "still_alive": False, "stderr": "", "elapsed_ms": 5.0,
                "stdout": _mrd_lines(w20) + "\nSYSMON_T_RAW=0000a000\nSYSMON_V_RAW=00004800\n"}
    with _mock.patch.object(adap53c, "_run_xsdb_cmd", side_effect=_mock_xsdb_53c):
        sup53c = _run_sup_53(c53c_dir, adap53c, 0.15)
    rec("real_supervisor_normal_monitor_timeout_and_stop_timeout", (
        sup53a["status"] == "PASS" and len(stop_calls_53a) == 1
        and not sup53a["reader_term"]["still_alive"] and not sup53a["verifier_term"]["still_alive"]
        and sup53b["status"] == "FAIL" and len(stop_calls_53b) == 1
        and sup53b["safe_stop_records"][0]["readback"]["dac_ctrl_readback"] == "0x00000000"
        and not sup53b["reader_term"]["still_alive"] and not sup53b["verifier_term"]["still_alive"]
        and sup53c["status"] == "FAIL" and len(stop_calls_53c) == 1
        and sup53c["checks"].get("safe_stop_executed") is False
    ), {
        "53a": (sup53a["status"], len(stop_calls_53a)),
        "53b": (sup53b["status"], len(stop_calls_53b), sup53b.get("abort_reasons")),
        "53c": (sup53c["status"], len(stop_calls_53c), sup53c.get("restart_inhibited"), (c53c_dir / "restart.lock").is_file()),
    })

    # Cases 54-56: Real formal A3 entrypoint (run_sync_multich + real supervisor + offline FIFO + real C reader/verifier + fake_xsdb)
    def _run_real_closure_case(case_name, *, tail_frames, bridge_in, bridge_out, bridge_drop, omit_pre_stop=False, extra_env=None, monitor_interval_s=2.0, pace_s=0.0, ku_stdout_seq=None, drain_poll_timeout_s=1.5, version=0xAF510006):
        cdir = run_dir / case_name
        cdir.mkdir(parents=True, exist_ok=True)
        fifo_p = cdir / "xdma.fifo"
        st_p = cdir / "xsdb_state.json"
        led_p = cdir / "xsdb_ledger.jsonl"
        ku_stdout = "\n".join([
            "JSON_START",
            "USR_ACCESS=0xaf000016",
            "OUT:vio_cmd=0618c00",
            "IN:status_word=00000001",
            "IN:snap_data_sys_1=f00fffff",
            f"IN:snap_data_sys_2={bridge_in:08x}",
            "IN:snap_data_sys_8=00000000",
            "IN:snap_data_sys_9=00000000",
            "IN:snap_data_sys_10=00000000",
            f"IN:snap_data_sys_13={bridge_in:08x}",
            f"IN:snap_data_sys={bridge_drop:08x}",
            f"IN:snap_pcie_sys_1={bridge_out:08x}",
            "IN:snap_pcie_sys_11=00000000",
            "IN:snap_pcie_sys_12=00ff0000",
            "JSON_END",
        ])
        env_patch = {
            "MCH_XSDB_STATE": str(st_p),
            "MCH_XSDB_LEDGER": str(led_p),
            "MCH_XSDB_FAULT": "ok",
            "MCH_XSDB_VERSION": f"{version:#x}",
            "MCH_XSDB_CAP_INFO": "0x08080001",
            "MCH_XSDB_TX_FRAMES": "400",
            "MCH_XSDB_TAIL_FRAMES": str(tail_frames),
            "MCH_XSDB_OMIT_PRE_STOP": "1" if omit_pre_stop else "0",
            "MCH_XSDB_PRE_STOP_ERR": "0",
            "MCH_XSDB_PRE_STOP_SLEEP_S": "0",
            "MCH_XSDB_PRE_STOP_EPOCH": "",
            "MCH_XSDB_STOP_FAIL": "0",
            "MCH_XSDB_MON_SLEEP_S": "0",
            "MCH_XSDB_PRE_STOP_CTRL_LOW": "",
            "MCH_XSDB_STOP_CTRL_FAIL": "0",
            "MCH_XSDB_STOP_DAC_FAIL": "0",
        }
        if extra_env:
            env_patch.update(extra_env)
        w_t = start_a3_fifo_writer(fifo_p, 8, 50, epoch=1, pace_s=pace_s, delay_s=0.15)
        _orig_rbc = mch.diag.run_bounded_control_cmd
        _ku_idx = {"i": 0}
        def _rbc_side_effect(cmd, *args, **kwargs):
            cmd_str = " ".join(str(x) for x in cmd)
            if str(dummy_tcl) in cmd_str and "read" in cmd_str:
                if ku_stdout_seq:
                    out_s = ku_stdout_seq[min(_ku_idx["i"], len(ku_stdout_seq) - 1)]
                else:
                    out_s = ku_stdout
                _ku_idx["i"] += 1
                if not env_patch.get("MCH_KU_STALE_WINDOW"):
                    seq = (_ku_idx["i"] & 255) << 4 | 1
                    out_s = out_s.replace("IN:status_word=00000001", f"IN:status_word={seq:08x}")
                if env_patch.get("MCH_KU_LATE_READ"):
                    time.sleep(float(kwargs["timeout_s"]) + 1.0)
                return {"rc": 0, "timed_out": False, "still_alive": False, "stdout": out_s, "stderr": "", "elapsed_ms": 5.0}
            return _orig_rbc(cmd, *args, **kwargs)
        try:
            adapter = mch.MultiChLiveBoardAdapter(
                n_ch=8,
                xsdb_bin=str(fake_xsdb),
                hw_url="sim",
                t510_serial="sim",
                physical_dac_banks=8,
                expected_t510_version=version,
                program_tables=False,
                ch_settle_ms=1,
                vivado_bin="true",
                ku5p_reset_tcl=str(dummy_tcl),
                rf_loopback_comb=True,
            )
            with _mock.patch.dict(os.environ, env_patch), \
                 _mock.patch.object(mch, "run_host_doctor_check", return_value={"ok": True, "host": {"status": "HOST_IDLE"}}), \
                 _mock.patch.object(mch, "capture_host_snapshot", return_value={"utc": "offline", "mock": True}), \
                 _mock.patch.object(mch.diag, "derive_device_state_dir", return_value=cdir), \
                 _mock.patch.object(adapter, "reset_ku5p_datapath", return_value={"ok": True}), \
                 _mock.patch.object(mch.diag, "run_bounded_control_cmd", side_effect=_rbc_side_effect):
                res = mch.run_sync_multich(
                    tag=case_name,
                    n_ch=8,
                    out_dir=cdir,
                    dev_path=str(fifo_p),
                    reader_bin=READER_BIN,
                    verifier_bin=VERIFIER_BIN,
                    epoch=1,
                    duration_s=0.005,
                    dry_run=False,
                    live_authorized=True,
                    state_dir=cdir,
                    adapter=adapter,
                    physical_dac_banks=8,
                    ku5p_check_py=Path(__file__).resolve().parent / "ku5p_vio_check.py",
                    monitor_interval_s=monitor_interval_s,
                    formal_a3=True,
                    auto_tail_drops=True,
                    rf_loopback_comb=True,
                    min_duration_s=0.001,
                    max_duration_s=2.0,
                    min_rate_pps=100.0,
                    max_rate_pps=10000000.0,
                    expected_start_sample_idx=0,
                    expected_end_sample_idx=49,
                    expected_rf_signatures=a3_sigs,
                    drain_poll_timeout_s=drain_poll_timeout_s,
                    drain_poll_interval_s=0.02,
                )
        finally:
            w_t.join(timeout=2.0)
        return res

    # Case 54: Real-path lossless positive (400 frames, 0 tail) -> PASS
    res54 = _run_real_closure_case("case54_real_closure_lossless_400", tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0)
    sc54 = (res54.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    rec("real_closure_lossless_400_positive", (
        res54["status"] == "PASS"
        and res54["checks"].get("stop_source_confirmed") is True
        and res54["checks"].get("stop_drain_verified") is True
        and sc54.get("pre_stop_tx_source") == "xsdb_pre_stop_regs"
        and sc54.get("pre_stop_t510_tx_packets") == 400
        and sc54.get("post_stop_tail_tx_packets") == 0
        and sc54.get("verifier_first_sample_idx") == 0
        and sc54.get("verifier_last_sample_idx") == 49
    ), {"status": res54["status"], "failed": res54.get("failed_checks"), "sc": sc54})

    # Case 55a: Real-path 32-frame evidenced tail (400 science + 32 tail = 432, bridge_drop=32) -> PASS
    res55a = _run_real_closure_case("case55a_real_closure_32_tail_evidenced", tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32, omit_pre_stop=False)
    sc55a = (res55a.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    rec("real_closure_32_tail_evidenced_positive", (
        res55a["status"] == "PASS"
        and res55a["checks"].get("stop_source_confirmed") is True
        and res55a["checks"].get("stop_drain_verified") is True
        and sc55a.get("pre_stop_tx_source") == "xsdb_pre_stop_regs"
        and sc55a.get("pre_stop_t510_tx_packets") == 400
        and sc55a.get("post_stop_tail_tx_packets") == 32
        and sc55a.get("split_window_boundary_verified") is True
    ), {"status": res55a["status"], "failed": res55a.get("failed_checks"), "sc": sc55a})

    # Case 55b: Same 32-frame tail WITHOUT pre-stop boundary readback -> FAIL
    res55b = _run_real_closure_case("case55b_real_closure_32_tail_missing_boundary", tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32, omit_pre_stop=True)
    sc55b = (res55b.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    rec("real_closure_32_tail_missing_boundary_rejected", (
        res55b["status"] == "FAIL"
        and res55b["checks"].get("ku5p_after_ok") is False
        and sc55b.get("pre_stop_tx_source") == "missing"
        and sc55b.get("split_window_boundary_verified") is False
        and "unexplained_bridge_drop:32:allow=0" in str((res55b.get("ku5p_after") or {}).get("error", ""))
    ), {"status": res55b["status"], "ku5p_err": (res55b.get("ku5p_after") or {}).get("error"), "sc": sc55b})

    # Case 56: Real-path 500-frame unlocalized drop (400 science, bridge_in=900, bridge_out=400, bridge_drop=500, no boundary) -> FAIL
    res56 = _run_real_closure_case("case56_real_closure_500_drop_unlocalized", tail_frames=500, bridge_in=900, bridge_out=400, bridge_drop=500, omit_pre_stop=True)
    sc56 = (res56.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    rec("real_closure_500_drop_unlocalized_rejected", (
        res56["status"] == "FAIL"
        and res56["checks"].get("ku5p_after_ok") is False
        and sc56.get("pre_stop_tx_source") == "missing"
        and sc56.get("split_window_boundary_verified") is False
        and "unexplained_bridge_drop:500:allow=0" in str((res56.get("ku5p_after") or {}).get("error", ""))
    ), {"status": res56["status"], "ku5p_err": (res56.get("ku5p_after") or {}).get("error"), "sc": sc56})

    # Case 57: Wrong epoch in pre_stop_regs must reject tail attribution even if count matches 400
    res57 = _run_real_closure_case(
        "case57_real_closure_wrong_epoch",
        tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32,
        extra_env={"MCH_XSDB_PRE_STOP_EPOCH": "0"},
    )
    sc57 = (res57.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    ok57 = (
        res57["status"] == "FAIL"
        and sc57.get("split_window_boundary_verified") is False
        and sc57.get("pre_stop_tx_source") == "invalid_epoch_or_state"
        and "unexplained_bridge_drop:32" in str((res57.get("ku5p_after") or {}).get("error") or "")
    )
    rec("real_closure_wrong_epoch_rejected", ok57, {
        "status": res57["status"],
        "src": sc57.get("pre_stop_tx_source"),
        "err": sc57.get("pre_stop_boundary_error"),
        "ku5p_err": (res57.get("ku5p_after") or {}).get("error"),
    })

    # Case 58a: pre_stop mrd Tcl error still executes safe_stop + DAC_CTRL=0 + clean reap
    res58a = _run_real_closure_case(
        "case58a_real_closure_pre_stop_err",
        tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32,
        extra_env={"MCH_XSDB_PRE_STOP_ERR": "1"},
    )
    st58a = json.loads((run_dir / "case58a_real_closure_pre_stop_err" / "xsdb_state.json").read_text())
    ok58a = (
        res58a["status"] == "FAIL"
        and res58a["checks"].get("safe_stop_executed") is True
        and res58a["checks"].get("stop_source_confirmed") is True
        and res58a["checks"].get("stop_dac_ctrl_zeroed") is True
        and res58a["checks"].get("no_unreaped_child") is True
        and res58a["checks"].get("not_restart_inhibited") is True
        and st58a.get("ctrl") == 0x00010080
        and st58a.get("dac_ctrl") == 0
    )
    rec("real_closure_pre_stop_err_still_safe_stops", ok58a, {
        "status": res58a["status"], "ctrl": hex(st58a.get("ctrl", -1)), "dac_ctrl": st58a.get("dac_ctrl"),
        "stop_ok": res58a["checks"].get("stop_source_confirmed"),
    })

    # Case 58b: pre_stop read timeout still executes safe_stop + DAC_CTRL=0 + clean reap
    res58b = _run_real_closure_case(
        "case58b_real_closure_pre_stop_timeout",
        tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32,
        extra_env={"MCH_XSDB_PRE_STOP_SLEEP_S": "5.0"},
    )
    st58b = json.loads((run_dir / "case58b_real_closure_pre_stop_timeout" / "xsdb_state.json").read_text())
    ok58b = (
        res58b["status"] == "FAIL"
        and res58b["checks"].get("safe_stop_executed") is True
        and res58b["checks"].get("stop_source_confirmed") is True
        and res58b["checks"].get("stop_dac_ctrl_zeroed") is True
        and res58b["checks"].get("no_unreaped_child") is True
        and st58b.get("ctrl") == 0x00010080
        and st58b.get("dac_ctrl") == 0
    )
    rec("real_closure_pre_stop_timeout_still_safe_stops", ok58b, {
        "status": res58b["status"], "ctrl": hex(st58b.get("ctrl", -1)), "dac_ctrl": st58b.get("dac_ctrl"),
        "stop_ok": res58b["checks"].get("stop_source_confirmed"),
    })

    # Case 58c: safe_stop command failure locks restart
    res58c = _run_real_closure_case(
        "case58c_real_closure_stop_fail_lock",
        tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0,
        extra_env={"MCH_XSDB_STOP_FAIL": "1"},
    )
    ok58c = (
        res58c["status"] == "FAIL"
        and res58c["checks"].get("safe_stop_executed") is False
        and res58c["checks"].get("not_restart_inhibited") is False
        and (run_dir / "case58c_real_closure_stop_fail_lock" / "sync_diag_lock.json").exists()
    )
    rec("real_closure_stop_fail_locks_restart", ok58c, {
        "status": res58c["status"], "not_inhibited": res58c["checks"].get("not_restart_inhibited"),
        "lock_exists": (run_dir / "case58c_real_closure_stop_fail_lock" / "sync_diag_lock.json").exists(),
    })

    # Case 58d: monitor busy holding JTAG at stop is reclaimed and safe_stop executes cleanly
    res58d = _run_real_closure_case(
        "case58d_real_closure_monitor_busy_reclaimed",
        tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0,
        extra_env={"MCH_XSDB_MON_SLEEP_S": "5.0"},
        monitor_interval_s=0.05, pace_s=0.005,
    )
    st58d = json.loads((run_dir / "case58d_real_closure_monitor_busy_reclaimed" / "xsdb_state.json").read_text())
    ok58d = (
        res58d["status"] == "PASS"
        and res58d["checks"].get("safe_stop_executed") is True
        and res58d["checks"].get("stop_source_confirmed") is True
        and res58d["checks"].get("stop_dac_ctrl_zeroed") is True
        and res58d["checks"].get("no_unreaped_child") is True
        and res58d["checks"].get("not_restart_inhibited") is True
        and bool((res58d.get("supervisor_summary") or {}).get("monitor_cancelled_on_normal_stop"))
        and st58d.get("ctrl") == 0x00010080
        and st58d.get("dac_ctrl") == 0
    )
    rec("real_closure_monitor_busy_reclaimed_and_safe_stops", ok58d, {
        "status": res58d["status"], "ctrl": hex(st58d.get("ctrl", -1)), "dac_ctrl": st58d.get("dac_ctrl"),
        "stop_ok": res58d["checks"].get("stop_source_confirmed"),
        "reaped": res58d["checks"].get("no_unreaped_child"),
    })

    # Case 59: lossless zero-tail path without pre_stop_regs passes via explicit full-chain conservation evidence
    res59 = _run_real_closure_case(
        "case59_real_closure_lossless_omit_pre_stop",
        tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0, omit_pre_stop=True,
    )
    sc59 = (res59.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    zt59 = sc59.get("zero_tail_lossless_conservation_evidence") or {}
    ok59 = (
        res59["status"] == "PASS"
        and sc59.get("split_window_boundary_verified") is False
        and zt59.get("used") is True
        and zt59.get("stop_drain_verified") is True
    )
    rec("real_closure_lossless_omit_pre_stop_conservation", ok59, {
        "status": res59["status"], "zt": zt59,
    })

    # Case 57b: Same epoch but CTRL[3]==0 (TX disabled, e.g. 0x0001ff81) must reject tail attribution
    res57b = _run_real_closure_case(
        "case57b_real_closure_tx_disabled_0x0001ff81",
        tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32,
        extra_env={"MCH_XSDB_PRE_STOP_CTRL_LOW": "0xff81"},
    )
    sc57b = (res57b.get("reconciliation_evidence") or {}).get("science_window_cutoff") or {}
    ok57b = (
        res57b["status"] == "FAIL"
        and sc57b.get("pre_stop_tx_en") is False
        and sc57b.get("pre_stop_dac_en") is True
        and sc57b.get("pre_stop_tx_source") == "invalid_epoch_or_state"
        and sc57b.get("split_window_boundary_verified") is False
        and "unexplained_bridge_drop:32" in str((res57b.get("ku5p_after") or {}).get("error") or "")
    )
    rec("real_closure_tx_disabled_0x0001ff81_rejected", ok57b, {
        "status": res57b["status"], "ctrl": sc57b.get("pre_stop_ctrl"),
        "tx_en": sc57b.get("pre_stop_tx_en"), "src": sc57b.get("pre_stop_tx_source"),
    })

    # Case 58e: CTRL stop fails while DAC_CTRL=0 still executes independently and restart locks
    res58e = _run_real_closure_case(
        "case58e_real_closure_ctrl_fail_dac_still_zeroed",
        tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0,
        extra_env={"MCH_XSDB_STOP_CTRL_FAIL": "1"},
    )
    st58e = json.loads((run_dir / "case58e_real_closure_ctrl_fail_dac_still_zeroed" / "xsdb_state.json").read_text())
    sse58e = (res58e.get("reconciliation_evidence") or {}).get("stop_source_evidence") or {}
    sa58e = sse58e.get("stop_actions") or {}
    ok58e = (
        res58e["status"] == "FAIL"
        and res58e["checks"].get("safe_stop_executed") is False
        and res58e["checks"].get("not_restart_inhibited") is False
        and (sa58e.get("ctrl_stop") or {}).get("ok") is False
        and (sa58e.get("dac_stop") or {}).get("ok") is True
        and st58e.get("dac_ctrl") == 0
        and (run_dir / "case58e_real_closure_ctrl_fail_dac_still_zeroed" / "sync_diag_lock.json").exists()
    )
    rec("real_closure_ctrl_fail_dac_still_zeroed_and_locked", ok58e, {
        "status": res58e["status"], "sa": sa58e, "dac_ctrl": st58e.get("dac_ctrl"),
    })

    # Case 58f: DAC_CTRL=0 fails while CTRL stop succeeds and restart locks
    res58f = _run_real_closure_case(
        "case58f_real_closure_dac_fail_ctrl_stopped_and_locked",
        tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0,
        extra_env={"MCH_XSDB_STOP_DAC_FAIL": "1"},
    )
    st58f = json.loads((run_dir / "case58f_real_closure_dac_fail_ctrl_stopped_and_locked" / "xsdb_state.json").read_text())
    sse58f = (res58f.get("reconciliation_evidence") or {}).get("stop_source_evidence") or {}
    sa58f = sse58f.get("stop_actions") or {}
    ok58f = (
        res58f["status"] == "FAIL"
        and res58f["checks"].get("safe_stop_executed") is False
        and res58f["checks"].get("not_restart_inhibited") is False
        and (sa58f.get("ctrl_stop") or {}).get("ok") is True
        and (sa58f.get("dac_stop") or {}).get("ok") is False
        and st58f.get("ctrl") == 0x00010080
        and (run_dir / "case58f_real_closure_dac_fail_ctrl_stopped_and_locked" / "sync_diag_lock.json").exists()
    )
    rec("real_closure_dac_fail_ctrl_stopped_and_locked", ok58f, {
        "status": res58f["status"], "sa": sa58f, "ctrl": hex(st58f.get("ctrl", -1)),
    })

    def _mk_ku_out(bi, bo, bd):
        return "\n".join([
            "JSON_START",
            "USR_ACCESS=0xaf000016",
            "OUT:vio_cmd=0618c00",
            "IN:status_word=00000001",
            "IN:snap_data_sys_1=f00fffff",
            f"IN:snap_data_sys_2={bi:08x}",
            "IN:snap_data_sys_8=00000000",
            "IN:snap_data_sys_9=00000000",
            "IN:snap_data_sys_10=00000000",
            f"IN:snap_data_sys_13={bi:08x}",
            f"IN:snap_data_sys={bd:08x}",
            f"IN:snap_pcie_sys_1={bo:08x}",
            "IN:snap_pcie_sys_11=00000000",
            "IN:snap_pcie_sys_12=00ff0000",
            "JSON_END",
        ])

    # Case 60a: Post-stop residual present on poll 1 (432 in, 400 out, 20 drop -> res=12), then drains to 32 drop, res=0, stabilized -> PASS
    res60a = _run_real_closure_case(
        "case60a_real_closure_residual_then_drains",
        tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32,
        ku_stdout_seq=[_mk_ku_out(432, 400, 20), _mk_ku_out(432, 400, 32), _mk_ku_out(432, 400, 32)],
        drain_poll_timeout_s=1.5,
    )
    de60a = (res60a.get("reconciliation_evidence") or {}).get("drain_evidence") or {}
    ok60a = (
        res60a["status"] == "PASS"
        and res60a["checks"].get("stop_drain_verified") is True
        and de60a.get("drain_stabilized") is True
        and de60a.get("drain_poll_count") == 3
        and de60a["drain_polls"][0].get("bridge_inflight_residual") == 12
        and de60a["drain_polls"][-1].get("bridge_inflight_residual") == 0
    )
    rec("real_closure_residual_then_drains_pass", ok60a, {
        "status": res60a["status"], "polls": de60a.get("drain_polls"),
    })

    # Case 60b: Post-stop residual never drains before timeout -> FAIL
    res60b = _run_real_closure_case(
        "case60b_real_closure_residual_timeout",
        tail_frames=32, bridge_in=432, bridge_out=400, bridge_drop=32,
        ku_stdout_seq=[_mk_ku_out(432, 400, 20)],
        drain_poll_timeout_s=0.95,
    )
    de60b = (res60b.get("reconciliation_evidence") or {}).get("drain_evidence") or {}
    ok60b = (
        res60b["status"] == "FAIL"
        and res60b["checks"].get("stop_drain_verified") is False
        and res60b["checks"].get("ku5p_after_ok") is False
        and de60b.get("drain_stabilized") is False
        and (de60b.get("drain_poll_count") or 0) >= 2
    )
    rec("real_closure_residual_timeout_rejected", ok60b, {
        "status": res60b["status"], "poll_count": de60b.get("drain_poll_count"),
        "ku5p_err": (res60b.get("ku5p_after") or {}).get("error"),
    })

    stale = _run_real_closure_case(
        "stale_ku5p_window", tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0,
        extra_env={"MCH_KU_STALE_WINDOW": "1"}, drain_poll_timeout_s=0.9,
    )
    stale_evidence = stale["reconciliation_evidence"]["drain_evidence"]
    rec("reject_repeated_hardware_snapshot", stale["status"] == "FAIL"
        and not stale_evidence["drain_stabilized"]
        and stale_evidence["drain_poll_count"] > 1, stale_evidence["drain_polls"])

    late = _run_real_closure_case(
        "late_ku5p_window", tail_frames=0, bridge_in=400, bridge_out=400, bridge_drop=0,
        extra_env={"MCH_KU_LATE_READ": "1"}, drain_poll_timeout_s=0.9,
    )
    rec("reject_transport_result_after_deadline", late["status"] == "FAIL"
        and late["ku5p_after"].get("error") == "ku5p_drain_deadline", late["failed_checks"])

    # The armed source must return the programmed inclusive last sample
    # and must emit exactly the science window, even if old tail rules pass.
    bounded = _run_real_closure_case(
        "bounded_firmware_exact_window", tail_frames=0, bridge_in=400, bridge_out=400,
        bridge_drop=0, version=0xAF510007,
    )
    limit_state = json.loads((run_dir / "bounded_firmware_exact_window" / "xsdb_state.json").read_text())
    rec("bounded_firmware_programs_inclusive_limit", bounded["status"] == "PASS"
        and bounded["checks"].get("source_window_verified") is True
        and limit_state.get("capture_limit") == 0x80000031, bounded["failed_checks"])
    excess = _run_real_closure_case(
        "bounded_firmware_tail_rejected", tail_frames=32, bridge_in=432, bridge_out=400,
        bridge_drop=32, version=0xAF510007,
    )
    rec("bounded_firmware_rejects_excess_source_frames", excess["status"] == "FAIL"
        and excess["checks"].get("source_window_verified") is False, excess["failed_checks"])
    bad_limit = _run_real_closure_case(
        "bounded_firmware_ignored_limit", tail_frames=0, bridge_in=400, bridge_out=400,
        bridge_drop=0, version=0xAF510007, extra_env={"MCH_XSDB_FAULT": "capture_limit_write_ignored"},
    )
    rec("bounded_firmware_rejects_failed_readback", bad_limit["status"] == "FAIL"
        and not bad_limit["checks"].get("source_window_verified"), bad_limit["failed_checks"])

    passed = sum(1 for r in results if r["passed"])
    print(f"\nMULTICH OFFLINE SUMMARY: {passed}/{len(results)} PASS -> {run_dir}")
    (run_dir / "summary.json").write_text(json.dumps({
        "passed": passed, "total": len(results), "results": results,
        "utc_finished": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
