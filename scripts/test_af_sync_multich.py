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


def make_fake_xsdb(path: Path) -> None:
    path.write_text(
        """#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path

state_p = Path(os.environ["MCH_XSDB_STATE"])
ledger_p = Path(os.environ["MCH_XSDB_LEDGER"])
fault = os.environ.get("MCH_XSDB_FAULT", "ok")
tcl = Path(sys.argv[1]).read_text(encoding="utf-8")

st = json.loads(state_p.read_text()) if state_p.exists() else {"ctrl": 0x000F0080, "poll_n": 0}
writes = []
for line in tcl.splitlines():
    m = re.match(r"\\s*mwr\\s+(0x[0-9a-fA-F]+)\\s+(0x[0-9a-fA-F]+)", line)
    if m:
        addr, val = int(m.group(1), 16), int(m.group(2), 16)
        if addr == 0x80080000:
            st["ctrl"] = val
            writes.append(f"0x{val:08x}")
            with ledger_p.open("a") as f:
                f.write(json.dumps({"event": "ctrl_mwr", "val": f"0x{val:08x}"}) + "\\n")

state_p.write_text(json.dumps(st))
t_raw = 0x9D60   # ~32.87 C
v_raw = 0x4866   # ~0.8484 V
if fault == "overtemp" and (st["ctrl"] & 0x0008):
    t_raw = 0xC800  # ~117 C -> must abort!
elif fault == "undervolt" and (st["ctrl"] & 0x0008):
    v_raw = 0x3800  # ~0.656 V -> must abort!

print(f"80080000:   {st['ctrl']:08X}")
print("80080004:   00000000")
print("80080008:   0249F0A6")
print("8008000C:   AF510004")
print("80080020:   00000100")
print("80080024:   00000000")
print("80080028:   00000007")
print("8008002C:   00000100")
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
import os, sys
if os.environ.get("MCH_VIVADO_FAULT") == "fail":
    print("USR_ACCESS=0x00000000")
    sys.exit(1)
print("JSON_START")
print("USR_ACCESS=0xaf000014")
print("OUT:vio_cmd=0618c00")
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

    passed = sum(1 for r in results if r["passed"])
    print(f"\nMULTICH OFFLINE SUMMARY: {passed}/{len(results)} PASS -> {run_dir}")
    (run_dir / "summary.json").write_text(json.dumps({
        "passed": passed, "total": len(results), "results": results,
        "utc_finished": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
