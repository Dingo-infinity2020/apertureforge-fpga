#!/usr/bin/env python3
"""Offline verification suite for scripts/af_sync_diag.py (DIAG_STOP_1CH).

Compiles real af_xdma_sync_read.c (-DAF_TEST_MOCK_SYNC) and af_a0_verify.c into a
brand-new external run directory under /home/dingjl/apertureforge/build/af-sync-diag-offline-<ts>
and executes 22 deterministic offline test cases covering:
- MockBoardAdapter normal 1-CH capture, explicit reopen, AIO/live rejection,
  late-start revocation vs post-dispatch lockout, cancel error/timeout lockout,
  monitor disconnect & monitor-blocked non-interference, wrong/padded CTRL readback,
  unreaped child lockout, and CLI dry-run smoke.
- Real LiveBoardAdapter driven by a substitute external command process (fake_xsdb):
  full R4 register & 1,000-tone RF0 table sequence (0x000f0180 -> 1,000 tones ->
  0x000f0191 -> 0x000f0189 -> monitor -> 0x000f0080), bad output / non-zero exit /
  version / RFCLK / CMAC faults, subprocess group timeout & SIGKILL reaping,
  wrong stop readback locking across different out_dirs and separate OS processes,
  concurrent process mutex exclusion, unhandled exception lockout, strict READY
  0-write checks, and clean explicit reopen via LiveBoardAdapter.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import af_sync_diag  # noqa: E402
from af_sync_diag import (  # noqa: E402
    FIXED_FRAME_BYTES,
    FIXED_FS_TOD_HZ,
    FIXED_N_CH,
    FIXED_N_TONES,
    LiveBoardAdapter,
    MockBoardAdapter,
    SyncDiagController,
    run_bounded_control_cmd,
    run_sync_diag,
)

BUILD_PARENT = Path("/home/dingjl/apertureforge/build")

FAKE_XSDB_SCRIPT = r'''#!/usr/bin/env python3
"""Substitute external xsdb command process for offline LiveBoardAdapter verification."""
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

STATE_FILE = Path(os.environ["FAKE_XSDB_STATE"])
LEDGER_FILE = Path(os.environ["FAKE_XSDB_LEDGER"])
FAULT = os.environ.get("FAKE_XSDB_FAULT", "ok")


def load_state():
    if STATE_FILE.is_file():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {
        "ctrl": 0x000F0080,
        "status": 0x00000001,
        "rfclk": 38400000,
        "version": 0xAF510004,
        "pkts": 1000,
        "drops": 0,
        "cmac_stat": 0x00000007,
        "cmac_tx_udp": 1000,
        "tones_written": 0,
    }


def save_state(st):
    STATE_FILE.write_text(json.dumps(st), encoding="utf-8")


def append_ledger(entry):
    with LEDGER_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def main():
    if len(sys.argv) < 2:
        print("usage: fake_xsdb <tcl_file>", file=sys.stderr)
        return 2
    tcl_path = Path(sys.argv[1])
    tcl_text = tcl_path.read_text(encoding="utf-8")
    st = load_state()

    writes = []
    tone_writes = 0
    for line in tcl_text.splitlines():
        s = line.strip()
        m = re.match(r"^mwr\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)$", s)
        if m:
            addr = int(m.group(1), 16)
            val = int(m.group(2), 16)
            writes.append((f"0x{addr:08x}", f"0x{val:08x}"))
            if addr == 0x80080000:
                st["ctrl"] = val
            elif addr == 0x80080014:
                tone_writes += 1
                st["tones_written"] += 1

    append_ledger({
        "pid": os.getpid(),
        "argv": sys.argv,
        "fault": FAULT,
        "ctrl_writes": [v for a, v in writes if a == "0x80080000"],
        "tone_writes": tone_writes,
        "has_connect": "connect -url " in tcl_text,
        "has_target_filter": 'targets -set -filter {name =~ "PSU"' in tcl_text,
    })

    is_stop_cmd = any(a == "0x80080000" and v.lower().endswith("0080") for a, v in writes) and ("T510_CTRL=" in tcl_text)
    if FAULT == "active_baseline" and not STATE_FILE.is_file():
        st["ctrl"] = 0x000F0189
    if FAULT == "table_fail" and tone_writes > 0:
        save_state(st)
        print("ERROR: simulated table write failure mid-prepare", file=sys.stderr)
        return 5
    if FAULT == "slow_stop_065s" and is_stop_cmd:
        time.sleep(0.65)
    if FAULT == "stop_timeout" and is_stop_cmd:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        time.sleep(30)
        return 0
    if FAULT == "timeout_hang":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        # Spawn a child sleeper in the same process group to verify killpg reaping
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        time.sleep(30)
        return 0
    if FAULT == "nonzero_rc":
        print("ERROR: simulated JTAG cable disconnect", file=sys.stderr)
        return 7
    if FAULT == "bad_output":
        print("GARBAGE_UNPARSEABLE_OUTPUT_12345")
        return 0
    if FAULT == "wrong_version":
        st["version"] = 0xDEADBEEF
    elif FAULT == "bad_rfclk":
        st["rfclk"] = 10000000  # 100 MHz out of range
    elif FAULT == "cmac_down":
        st["cmac_stat"] = 0x00000000

    save_state(st)

    if "mrd 0x80080000 16" in tcl_text:
        regs = {
            0x00: st["ctrl"],
            0x04: st["status"],
            0x08: st["rfclk"],
            0x0C: st["version"],
            0x20: st["pkts"],
            0x24: st["drops"],
            0x28: st["cmac_stat"],
            0x2C: st["cmac_tx_udp"],
        }
        for off in range(0, 64, 4):
            print(f"{0x80080000 + off:08X}:   {regs.get(off, 0):08X}")

    if "T510_CTRL=" in tcl_text:
        ctrl_out = st["ctrl"]
        # Inject wrong stop readback only when idle (0x0080) was requested
        if FAULT == "wrong_stop_ctrl" and (ctrl_out & 0xFFFF) == 0x0080:
            ctrl_out = (ctrl_out & 0xFFFF0000) | 0x0189
        elif FAULT == "start_ack_mismatch" and (ctrl_out & 0xFFFF) == 0x0189:
            ctrl_out = (ctrl_out & 0xFFFF0000) | 0x0180
        print(f"T510_CTRL=0x{ctrl_out:08x}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def make_a0_frame_bytes(seq: int, epoch: int, n_tones: int = FIXED_N_TONES) -> bytes:
    """Pack a single 8032-byte ICD v1.2 ARRAY_TOD A0 frame matching af_a0_verify.c."""
    hdr = struct.pack(
        "<HHIQHHHHHHI",
        0,                  # stream_id (single-board)
        3,                  # flags: PKT_TYPE_ARRAY_TOD = 3
        seq & 0xFFFFFFFF,   # seq_num
        seq,                # sample_idx
        epoch & 0xFFFF,     # cfg_epoch
        0,                  # chan_offset (rf_ch_id * n_chans)
        n_tones,            # n_chans = 1000
        1,                  # n_time_steps = 1
        2,                  # sample_fmt = FMT_INT32_IQ
        0,                  # rf_ch_id = 0
        0,                  # pps_sec
    )
    assert len(hdr) == 32
    base_i = ((seq + 1) * 17) & 0x7FFF
    base_q = ((seq + 1) * 31) & 0x7FFF
    blk = bytearray()
    for t in range(10):
        vi = base_i + t + 1
        vq = -(base_q + t + 1)
        blk.extend(struct.pack("<ii", vi, vq))
    payload = bytes(blk) * (n_tones // 10)
    assert len(payload) == 8000
    return hdr + payload


def compile_binaries(bin_dir: Path) -> Tuple[Path, Path, Path]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    reader_bin = bin_dir / "af_xdma_sync_read"
    verifier_bin = bin_dir / "af_a0_verify"
    fake_xsdb = bin_dir / "fake_xsdb"
    subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", "-DAF_TEST_MOCK_SYNC",
         str(REPO_ROOT / "scripts/af_xdma_sync_read.c"), "-o", str(reader_bin), "-lm"],
        check=True,
    )
    subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra",
         str(REPO_ROOT / "scripts/af_a0_verify.c"), "-o", str(verifier_bin), "-lm"],
        check=True,
    )
    fake_xsdb.write_text(FAKE_XSDB_SCRIPT, encoding="utf-8")
    fake_xsdb.chmod(0o755)
    return reader_bin, verifier_bin, fake_xsdb


class FifoStreamer:
    """Feeds valid A0 frames into a named FIFO once opened by af_xdma_sync_read."""

    def __init__(
        self,
        fifo_path: Path,
        n_frames: int,
        epoch: int,
        pace_s: float = 0.0,
        hold_open_s: float = 0.0,
        start_delay_s: float = 0.12,
    ) -> None:
        self.fifo_path = fifo_path
        self.n_frames = n_frames
        self.epoch = epoch
        self.pace_s = pace_s
        self.hold_open_s = hold_open_s
        self.start_delay_s = start_delay_s
        self.stop_ev = threading.Event()
        self.error: Optional[str] = None
        self.frames_written = 0
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self.fifo_path.exists():
            self.fifo_path.unlink()
        os.mkfifo(self.fifo_path)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        fd = -1
        try:
            while not self.stop_ev.is_set():
                try:
                    fd = os.open(str(self.fifo_path), os.O_WRONLY | os.O_NONBLOCK)
                    break
                except OSError:
                    time.sleep(0.01)
            if fd < 0:
                return
            flags = fcntl.fcntl(fd, fcntl.F_GETFL)
            fcntl.fcntl(fd, fcntl.F_SETFL, flags & ~os.O_NONBLOCK)

            if self.start_delay_s > 0.0 and self.n_frames > 0:
                if self.stop_ev.wait(self.start_delay_s):
                    return
            for seq in range(self.n_frames):
                if self.stop_ev.is_set():
                    break
                frame = make_a0_frame_bytes(seq, self.epoch)
                view = memoryview(frame)
                sent = 0
                while sent < len(frame):
                    if self.stop_ev.is_set():
                        break
                    try:
                        n = os.write(fd, view[sent:])
                        if n <= 0:
                            break
                        sent += n
                    except BrokenPipeError:
                        return
                self.frames_written += 1
                if self.pace_s > 0.0:
                    if self.stop_ev.wait(self.pace_s):
                        break
            if self.hold_open_s > 0.0:
                self.stop_ev.wait(self.hold_open_s)
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def stop(self) -> None:
        self.stop_ev.set()
        if self.thread is not None:
            self.thread.join(timeout=2.0)


def run_all_cases(run_dir: Path) -> Dict[str, Any]:
    bin_dir = run_dir / "bin"
    reader_bin, verifier_bin, fake_xsdb = compile_binaries(bin_dir)

    results: List[Dict[str, Any]] = []

    def record(name: str, passed: bool, detail: Dict[str, Any]) -> None:
        results.append({"case": name, "passed": bool(passed), "detail": detail})
        status_str = "PASS" if passed else "FAIL"
        print(f"[{status_str}] {name}")
        if not passed:
            print("  detail:", json.dumps(detail, indent=2)[:1000])

    # 1. normal_1ch_pass
    c1_dir = run_dir / "01_normal_1ch_pass"
    fifo1 = c1_dir / "c2h.fifo"
    c1_dir.mkdir(parents=True, exist_ok=True)
    st1 = FifoStreamer(fifo1, n_frames=100, epoch=15)
    st1.start()
    try:
        r1 = run_sync_diag(
            tag="normal_1ch",
            out_dir=c1_dir,
            state_dir=c1_dir / "state",
            dry_run=True,
            dev_path=str(fifo1),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            idle_timeout_s=2.0,
        )
    finally:
        st1.stop()
    en1 = [e["ctrl"] for e in r1["adapter_trace"] if e["op"] == "write_enable"]
    ok1 = (
        r1["status"] == "PASS"
        and en1 == ["0x000f0189"]
        and r1["checks"].get("ready_strict_align_verified") is True
        and r1["checks"].get("safe_stop_executed") is True
        and r1["checks"].get("no_unreaped_child") is True
        and r1["restart_inhibited"] is False
        and r1["lock_file_active"] is False
    )
    record("normal_1ch_pass", ok1, {"status": r1["status"], "writes": en1, "failed_checks": r1["failed_checks"]})

    # 2. explicit_reopen_pass
    c2_dir = run_dir / "02_explicit_reopen_pass"
    c2_state = c2_dir / "state"
    c2_dir.mkdir(parents=True, exist_ok=True)
    reopen_ok = True
    reopen_info = []
    for idx, ep in enumerate([15, 16], start=1):
        fifo = c2_dir / f"c2h_s{idx}.fifo"
        st = FifoStreamer(fifo, n_frames=100, epoch=ep)
        st.start()
        try:
            rr = run_sync_diag(
                tag=f"reopen_s{idx}",
                out_dir=c2_dir / f"s{idx}",
                state_dir=c2_state,
                dry_run=True,
                dev_path=str(fifo),
                reader_bin=reader_bin,
                verifier_bin=verifier_bin,
                epoch=ep,
                duration_s=0.01,
                idle_timeout_s=2.0,
            )
        finally:
            st.stop()
        reopen_info.append({"session": idx, "epoch": ep, "status": rr["status"], "failed": rr["failed_checks"]})
        if rr["status"] != "PASS" or rr["lock_file_active"]:
            reopen_ok = False
    record("explicit_reopen_pass", reopen_ok, {"sessions": reopen_info})

    # 3. reject_aio_mode
    c3_dir = run_dir / "03_reject_aio"
    r3a = run_sync_diag(
        tag="reject_aio_mode",
        out_dir=c3_dir / "a",
        state_dir=c3_dir / "state_a",
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        rx_mode="aio",
        duration_s=0.01,
    )
    r3b = run_sync_diag(
        tag="reject_aio_bin",
        out_dir=c3_dir / "b",
        state_dir=c3_dir / "state_b",
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=REPO_ROOT / "scripts/af_xdma_read",
        verifier_bin=verifier_bin,
        rx_mode="sync",
        duration_s=0.01,
    )
    ok3 = (
        r3a["status"] == "FAIL" and r3a["rejected_before_spawn"] is True
        and r3b["status"] == "FAIL" and r3b["rejected_before_spawn"] is True
    )
    record("reject_aio_mode", ok3, {"a": r3a["abort_reasons"], "b": r3b["abort_reasons"]})

    # 4. reject_live_default_and_unreviewed
    c4_dir = run_dir / "04_reject_live"
    r4a = run_sync_diag(
        tag="reject_live_unauth",
        out_dir=c4_dir / "a",
        state_dir=c4_dir / "state_a",
        dry_run=False,
        live_authorized=False,
        dev_path="/dev/xdma0_c2h_0",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        duration_s=0.01,
    )
    _orig_live_reviewed = af_sync_diag.LIVE_ADAPTER_REVIEWED
    af_sync_diag.LIVE_ADAPTER_REVIEWED = False
    try:
        r4b = run_sync_diag(
            tag="reject_live_unreviewed",
            out_dir=c4_dir / "b",
            state_dir=c4_dir / "state_b",
            dry_run=False,
            live_authorized=True,
            dev_path="/dev/xdma0_c2h_0",
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            duration_s=0.01,
        )
    finally:
        af_sync_diag.LIVE_ADAPTER_REVIEWED = _orig_live_reviewed
    ok4 = (
        r4a["status"] == "FAIL" and r4a["rejected_before_spawn"] is True
        and "live_mode_refused_missing_authorization" in r4a["abort_reasons"]
        and r4b["status"] == "FAIL" and r4b["rejected_before_spawn"] is True
        and "live_adapter_disabled_pending_codex_review" in r4b["abort_reasons"]
    )
    record("reject_live_default_and_unreviewed", ok4, {"a": r4a["abort_reasons"], "b": r4b["abort_reasons"]})

    # 5. late_start_revoked_before_dispatch
    c5_dir = run_dir / "05_late_start_revoked"
    fifo5 = c5_dir / "c2h.fifo"
    c5_dir.mkdir(parents=True, exist_ok=True)
    st5 = FifoStreamer(fifo5, n_frames=0, epoch=15, hold_open_s=2.0)
    st5.start()
    ad5 = MockBoardAdapter(fault_mode="normal", epoch=15)
    ctl5 = SyncDiagController(ad5, epoch=15, pre_dispatch_delay_s=0.6)
    try:
        r5 = run_sync_diag(
            tag="late_revoked",
            out_dir=c5_dir,
            state_dir=c5_dir / "state",
            dry_run=True,
            dev_path=str(fifo5),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            start_timeout_s=0.1,
            cancel_cb_timeout_s=0.4,
            controller=ctl5,
        )
    finally:
        st5.stop()
    ok5 = (
        r5["status"] == "FAIL"
        and ad5.dispatched_count == 0
        and r5["restart_inhibited"] is False
        and r5["lock_file_active"] is False
        and r5["checks"].get("safe_stop_executed") is True
    )
    record("late_start_revoked_before_dispatch", ok5, {
        "dispatched": ad5.dispatched_count,
        "restart_inhibited": r5["restart_inhibited"],
        "safe_stop_executed": r5["checks"].get("safe_stop_executed"),
    })

    # 6. late_start_already_dispatched_locks
    c6_dir = run_dir / "06_late_start_dispatched_locks"
    c6_state = c6_dir / "state"
    fifo6 = c6_dir / "c2h.fifo"
    c6_dir.mkdir(parents=True, exist_ok=True)
    st6 = FifoStreamer(fifo6, n_frames=0, epoch=15, hold_open_s=2.0)
    st6.start()
    ad6 = MockBoardAdapter(fault_mode="late_start_already_dispatched", epoch=15, delay_s=1.0)
    ctl6 = SyncDiagController(ad6, epoch=15)
    try:
        r6 = run_sync_diag(
            tag="late_dispatched",
            out_dir=c6_dir,
            state_dir=c6_state,
            dry_run=True,
            dev_path=str(fifo6),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            start_timeout_s=0.1,
            cancel_cb_timeout_s=0.4,
            controller=ctl6,
        )
    finally:
        st6.stop()
    ok6 = (
        r6["status"] == "FAIL"
        and ad6.dispatched_count == 1
        and r6["restart_inhibited"] is True
        and r6["lock_file_active"] is True
        and r6["checks"].get("safe_stop_executed") is False
    )
    record("late_start_already_dispatched_locks", ok6, {"dispatched": ad6.dispatched_count, "lock": r6["lock_file_active"]})

    # 7. lock_blocks_next_invocation
    c7_dir = run_dir / "07_lock_blocks_next"
    r7 = run_sync_diag(
        tag="blocked_by_lock",
        out_dir=c7_dir,
        state_dir=c6_state,
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        epoch=15,
        duration_s=0.01,
    )
    ok7 = (
        r7["status"] == "FAIL"
        and r7["rejected_before_spawn"] is True
        and r7["restart_inhibited"] is True
        and "restart_inhibited_lock_active" in r7["abort_reasons"]
    )
    record("lock_blocks_next_invocation", ok7, {"abort_reasons": r7["abort_reasons"]})

    # 8. cancel_error_locks
    c8_dir = run_dir / "08_cancel_error_locks"
    fifo8 = c8_dir / "c2h.fifo"
    c8_dir.mkdir(parents=True, exist_ok=True)
    st8 = FifoStreamer(fifo8, n_frames=0, epoch=15, hold_open_s=2.0)
    st8.start()
    ad8 = MockBoardAdapter(fault_mode="normal", epoch=15)
    ctl8 = SyncDiagController(ad8, epoch=15, pre_dispatch_delay_s=0.6, cancel_fault="raise")
    try:
        r8 = run_sync_diag(
            tag="cancel_error",
            out_dir=c8_dir,
            state_dir=c8_dir / "state",
            dry_run=True,
            dev_path=str(fifo8),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            start_timeout_s=0.1,
            cancel_cb_timeout_s=0.4,
            controller=ctl8,
        )
    finally:
        st8.stop()
    ok8 = (
        r8["status"] == "FAIL"
        and r8["restart_inhibited"] is True
        and r8["lock_file_active"] is True
        and r8["checks"].get("safe_stop_executed") is False
    )
    record("cancel_error_locks", ok8, {"restart_inhibited": r8["restart_inhibited"], "lock": r8["lock_file_active"]})

    # 9. cancel_blocked_locks
    c9_dir = run_dir / "09_cancel_blocked_locks"
    fifo9 = c9_dir / "c2h.fifo"
    c9_dir.mkdir(parents=True, exist_ok=True)
    st9 = FifoStreamer(fifo9, n_frames=0, epoch=15, hold_open_s=2.0)
    st9.start()
    ad9 = MockBoardAdapter(fault_mode="normal", epoch=15)
    ctl9 = SyncDiagController(ad9, epoch=15, pre_dispatch_delay_s=0.6, cancel_fault="block", cancel_block_s=0.8)
    try:
        r9 = run_sync_diag(
            tag="cancel_blocked",
            out_dir=c9_dir,
            state_dir=c9_dir / "state",
            dry_run=True,
            dev_path=str(fifo9),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            start_timeout_s=0.1,
            cancel_cb_timeout_s=0.12,
            controller=ctl9,
        )
    finally:
        st9.stop()
    ok9 = (
        r9["status"] == "FAIL"
        and r9["restart_inhibited"] is True
        and r9["lock_file_active"] is True
        and r9["checks"].get("safe_stop_executed") is False
    )
    record("cancel_blocked_locks", ok9, {"restart_inhibited": r9["restart_inhibited"], "lock": r9["lock_file_active"]})

    # 10. monitor_disconnect_stops
    c10_dir = run_dir / "10_monitor_disconnect"
    fifo10 = c10_dir / "c2h.fifo"
    c10_dir.mkdir(parents=True, exist_ok=True)
    st10 = FifoStreamer(fifo10, n_frames=500, epoch=15, pace_s=0.01)
    st10.start()
    ad10 = MockBoardAdapter(fault_mode="monitor_disconnect", epoch=15)
    ctl10 = SyncDiagController(ad10, epoch=15)
    try:
        r10 = run_sync_diag(
            tag="monitor_disconnect",
            out_dir=c10_dir,
            state_dir=c10_dir / "state",
            dry_run=True,
            dev_path=str(fifo10),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.05,
            monitor_interval_s=0.02,
            controller=ctl10,
        )
    finally:
        st10.stop()
    ok10 = (
        r10["status"] == "FAIL"
        and r10["checks"].get("safe_stop_executed") is True
        and r10["checks"].get("no_unreaped_child") is True
        and r10["restart_inhibited"] is False
    )
    record("monitor_disconnect_stops", ok10, {"safe_stop": r10["checks"].get("safe_stop_executed")})

    # 11. monitor_blocked_does_not_block_stop
    c11_dir = run_dir / "11_monitor_blocked"
    fifo11 = c11_dir / "c2h.fifo"
    c11_dir.mkdir(parents=True, exist_ok=True)
    st11 = FifoStreamer(fifo11, n_frames=500, epoch=15, pace_s=0.01)
    st11.start()
    ad11 = MockBoardAdapter(fault_mode="monitor_blocked", epoch=15, delay_s=1.5)
    ctl11 = SyncDiagController(ad11, epoch=15)
    t11 = time.monotonic()
    try:
        r11 = run_sync_diag(
            tag="monitor_blocked",
            out_dir=c11_dir,
            state_dir=c11_dir / "state",
            dry_run=True,
            dev_path=str(fifo11),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.05,
            monitor_interval_s=0.02,
            monitor_timeout_s=0.15,
            stop_cb_timeout_s=0.4,
            controller=ctl11,
        )
    finally:
        st11.stop()
    dt11 = time.monotonic() - t11
    ok11 = (
        r11["status"] == "FAIL"
        and r11["checks"].get("safe_stop_executed") is True
        and dt11 < 1.2
    )
    record("monitor_blocked_does_not_block_stop", ok11, {"elapsed_s": round(dt11, 3), "safe_stop": r11["checks"].get("safe_stop_executed")})

    # 12. wrong_ctrl_readback_fails_and_locks
    c12_dir = run_dir / "12_wrong_ctrl_readback"
    c12_dir.mkdir(parents=True, exist_ok=True)
    sub12_ok = True
    sub12_info = {}
    for sub_name, ad_kwargs in [
        ("wrong_bits", {"fault_mode": "wrong_ctrl_readback", "epoch": 15}),
        ("padded_decimal", {"fault_mode": "normal", "epoch": 15, "override_stop_ctrl": "000983168"}),
    ]:
        sub_dir = c12_dir / sub_name
        sub_dir.mkdir(parents=True, exist_ok=True)
        fifo = sub_dir / "c2h.fifo"
        st = FifoStreamer(fifo, n_frames=100, epoch=15)
        st.start()
        ad = MockBoardAdapter(**ad_kwargs)
        ctl = SyncDiagController(ad, epoch=15)
        try:
            rr = run_sync_diag(
                tag=sub_name,
                out_dir=sub_dir,
                state_dir=sub_dir / "state",
                dry_run=True,
                dev_path=str(fifo),
                reader_bin=reader_bin,
                verifier_bin=verifier_bin,
                epoch=15,
                duration_s=0.01,
                controller=ctl,
            )
        finally:
            st.stop()
        sub12_info[sub_name] = {
            "status": rr["status"],
            "safe_stop_executed": rr["checks"].get("safe_stop_executed"),
            "restart_inhibited": rr["restart_inhibited"],
            "lock_file_active": rr["lock_file_active"],
        }
        if (
            rr["status"] != "FAIL"
            or rr["checks"].get("safe_stop_executed") is not False
            or rr["restart_inhibited"] is not True
            or rr["lock_file_active"] is not True
        ):
            sub12_ok = False
    record("wrong_ctrl_readback_fails_and_locks", sub12_ok, sub12_info)

    # 13. unreaped_child_detected_and_locks
    c13_dir = run_dir / "13_unreaped_child"
    c13_state = c13_dir / "state"
    orig_sup = af_sync_diag.run_supervised_capture

    def _fake_unreaped_sup(**kwargs: Any) -> Dict[str, Any]:
        return {
            "status": "FAIL",
            "stream_entered": True,
            "restart_inhibited": False,
            "abort_reasons": ["reader_timeout"],
            "checks": {"safe_stop_executed": True},
            "reader_parsed": {"ready_line": "READY mode=sync strict_align=1"},
            "reader_term": {"still_alive": True, "rc": None},
            "verifier_term": {"still_alive": False, "rc": 0},
        }

    af_sync_diag.run_supervised_capture = _fake_unreaped_sup
    try:
        r13 = run_sync_diag(
            tag="unreaped_child",
            out_dir=c13_dir,
            state_dir=c13_state,
            dry_run=True,
            dev_path="/nonexistent",
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
        )
    finally:
        af_sync_diag.run_supervised_capture = orig_sup
    cmd_rec = run_bounded_control_cmd([sys.executable, "-c", "import time; time.sleep(10)"], timeout_s=0.1, grace_s=0.1)
    ok13 = (
        r13["status"] == "FAIL"
        and r13["checks"].get("no_unreaped_child") is False
        and r13["restart_inhibited"] is True
        and r13["lock_file_active"] is True
        and cmd_rec["timed_out"] is True
        and cmd_rec["still_alive"] is False
    )
    record("unreaped_child_detected_and_locks", ok13, {"r13_failed": r13["failed_checks"], "lock": r13["lock_file_active"]})

    # 14. cli_dry_run_smoke
    c14_dir = run_dir / "14_cli_smoke"
    c14_dir.mkdir(parents=True, exist_ok=True)
    fifo14 = c14_dir / "c2h.fifo"
    st14 = FifoStreamer(fifo14, n_frames=100, epoch=15)
    st14.start()
    try:
        cp14 = subprocess.run(
            [
                sys.executable, "-B", str(REPO_ROOT / "scripts/af_sync_diag.py"),
                "--dry-run", "--tag", "cli_smoke",
                "--out-dir", str(c14_dir), "--state-dir", str(c14_dir / "state"),
                "--dev", str(fifo14), "--reader-bin", str(reader_bin),
                "--verifier-bin", str(verifier_bin), "--epoch", "15", "--duration-s", "0.01",
            ],
            capture_output=True, text=True, timeout=15,
        )
    finally:
        st14.stop()
    ok14 = (
        cp14.returncode == 0
        and (c14_dir / "cli_smoke_prestart.json").is_file()
        and (c14_dir / "cli_smoke_diag_summary.json").is_file()
    )
    record("cli_dry_run_smoke", ok14, {"rc": cp14.returncode, "stdout": cp14.stdout.strip()})

    # 15. live_adapter_full_r4_sequence (REAL LiveBoardAdapter driven by fake_xsdb!)
    c15_dir = run_dir / "15_live_adapter_full_r4"
    c15_dir.mkdir(parents=True, exist_ok=True)
    fifo15 = c15_dir / "c2h.fifo"
    ledger15 = c15_dir / "xsdb_ledger.jsonl"
    state15 = c15_dir / "xsdb_state.json"
    os.environ["FAKE_XSDB_STATE"] = str(state15)
    os.environ["FAKE_XSDB_LEDGER"] = str(ledger15)
    os.environ["FAKE_XSDB_FAULT"] = "ok"
    st15 = FifoStreamer(fifo15, n_frames=100, epoch=15, start_delay_s=0.25)
    st15.start()
    ad15 = LiveBoardAdapter(xsdb_bin=str(fake_xsdb), cmd_timeout_s=5.0, stop_timeout_s=3.0, monitor_timeout_s=2.0)
    try:
        r15 = run_sync_diag(
            tag="live_r4_ok",
            out_dir=c15_dir,
            state_dir=c15_dir / "state",
            dry_run=True,
            dev_path=str(fifo15),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            adapter=ad15,
        )
    finally:
        st15.stop()
    ledger_rows15 = [json.loads(ln) for ln in ledger15.read_text(encoding="utf-8").splitlines() if ln.strip()]
    all_ctrl_writes15 = [w for row in ledger_rows15 for w in row["ctrl_writes"]]
    total_tones15 = sum(row["tone_writes"] for row in ledger_rows15)
    ok15 = (
        r15["status"] == "PASS"
        and all(row["has_connect"] and row["has_target_filter"] for row in ledger_rows15)
        and total_tones15 == 1000
        and all_ctrl_writes15 == ["0x000f0090", "0x000f0080", "0x000f0180", "0x000f0189", "0x000f0080"]
        and r15["checks"].get("safe_stop_executed") is True
        and r15["checks"].get("no_unreaped_child") is True
        and r15["restart_inhibited"] is False
    )
    record("live_adapter_full_r4_sequence", ok15, {
        "status": r15["status"],
        "ctrl_writes": all_ctrl_writes15,
        "tones_written": total_tones15,
        "cmd_count": len(ledger_rows15),
        "failed_checks": r15["failed_checks"],
    })

    # 16. live_adapter_baseline_and_bad_output_faults
    c16_dir = run_dir / "16_live_adapter_faults"
    c16_dir.mkdir(parents=True, exist_ok=True)
    ok16 = True
    info16 = {}
    for flt in ("bad_output", "nonzero_rc", "wrong_version", "bad_rfclk", "cmac_down"):
        sub = c16_dir / flt
        sub.mkdir(parents=True, exist_ok=True)
        os.environ["FAKE_XSDB_STATE"] = str(sub / "xsdb_state.json")
        os.environ["FAKE_XSDB_LEDGER"] = str(sub / "xsdb_ledger.jsonl")
        os.environ["FAKE_XSDB_FAULT"] = flt
        ad = LiveBoardAdapter(xsdb_bin=str(fake_xsdb), cmd_timeout_s=2.0)
        rr = run_sync_diag(
            tag=f"live_flt_{flt}",
            out_dir=sub,
            state_dir=sub / "state",
            dry_run=True,
            dev_path="/nonexistent",
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            adapter=ad,
        )
        info16[flt] = {"status": rr["status"], "rejected": rr["rejected_before_spawn"], "abort": rr["abort_reasons"]}
        if rr["status"] != "FAIL" or rr["rejected_before_spawn"] is not True:
            ok16 = False
    record("live_adapter_baseline_and_bad_output_faults", ok16, info16)

    # 17. live_adapter_timeout_and_reap (SIGTERM-ignoring fake_xsdb + child sleeper reaped by SIGKILL)
    c17_dir = run_dir / "17_live_adapter_timeout_reap"
    c17_dir.mkdir(parents=True, exist_ok=True)
    os.environ["FAKE_XSDB_STATE"] = str(c17_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(c17_dir / "xsdb_ledger.jsonl")
    os.environ["FAKE_XSDB_FAULT"] = "timeout_hang"
    ad17 = LiveBoardAdapter(xsdb_bin=str(fake_xsdb), cmd_timeout_s=0.15, grace_s=0.15)
    t17 = time.monotonic()
    r17 = run_sync_diag(
        tag="live_timeout_reap",
        out_dir=c17_dir,
        state_dir=c17_dir / "state",
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        epoch=15,
        duration_s=0.01,
        adapter=ad17,
    )
    dt17 = time.monotonic() - t17
    rec17 = ad17.cmd_records[0] if ad17.cmd_records else {}
    pg_gone = False
    if rec17.get("pid"):
        try:
            os.killpg(rec17["pid"], 0)
            pg_gone = False
        except ProcessLookupError:
            pg_gone = True
    ok17 = (
        r17["status"] == "FAIL"
        and r17["rejected_before_spawn"] is True
        and rec17.get("timed_out") is True
        and rec17.get("killed") is True
        and rec17.get("still_alive") is False
        and pg_gone is True
        and dt17 < 2.0
    )
    record("live_adapter_timeout_and_reap", ok17, {
        "timed_out": rec17.get("timed_out"),
        "killed": rec17.get("killed"),
        "still_alive": rec17.get("still_alive"),
        "pg_gone": pg_gone,
        "elapsed_s": round(dt17, 3),
    })

    # 18. live_adapter_wrong_stop_ctrl_locks_across_outdirs_and_processes
    c18_dir = run_dir / "18_live_wrong_stop_cross_proc"
    c18_out1 = c18_dir / "out_dir_1"
    c18_out2 = c18_dir / "out_dir_2"
    c18_dev_state = c18_dir / "device_state"
    c18_out1.mkdir(parents=True, exist_ok=True)
    c18_out2.mkdir(parents=True, exist_ok=True)
    fifo18 = c18_dir / "c2h.fifo"
    os.environ["FAKE_XSDB_STATE"] = str(c18_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(c18_dir / "xsdb_ledger.jsonl")
    os.environ["FAKE_XSDB_FAULT"] = "wrong_stop_ctrl"
    st18 = FifoStreamer(fifo18, n_frames=100, epoch=15, start_delay_s=0.25)
    st18.start()
    ad18 = LiveBoardAdapter(xsdb_bin=str(fake_xsdb), cmd_timeout_s=5.0, stop_timeout_s=3.0)
    try:
        r18a = run_sync_diag(
            tag="live_wrong_stop_1",
            out_dir=c18_out1,
            state_dir=c18_dev_state,
            dry_run=True,
            dev_path=str(fifo18),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            start_timeout_s=3.0,
            stop_cb_timeout_s=3.0,
            adapter=ad18,
        )
    finally:
        st18.stop()
    # Second invocation from a SEPARATE OS PROCESS with a DIFFERENT out_dir!
    cp18b = subprocess.run(
        [
            sys.executable, "-B", str(REPO_ROOT / "scripts/af_sync_diag.py"),
            "--dry-run", "--tag", "live_wrong_stop_2",
            "--out-dir", str(c18_out2),
            "--state-dir", str(c18_dev_state),
            "--dev", str(fifo18),
            "--reader-bin", str(reader_bin),
            "--verifier-bin", str(verifier_bin),
            "--epoch", "15", "--duration-s", "0.01",
        ],
        capture_output=True, text=True, timeout=10,
    )
    r18b = json.loads((c18_out2 / "live_wrong_stop_2_diag_summary.json").read_text(encoding="utf-8"))
    ok18 = (
        r18a["status"] == "FAIL"
        and r18a["checks"].get("safe_stop_executed") is False
        and r18a["restart_inhibited"] is True
        and r18a["lock_file_active"] is True
        and cp18b.returncode == 1
        and r18b["rejected_before_spawn"] is True
        and r18b["restart_inhibited"] is True
        and "restart_inhibited_lock_active" in r18b["abort_reasons"]
    )
    record("live_adapter_wrong_stop_ctrl_locks_across_outdirs_and_processes", ok18, {
        "run1_lock": r18a["lock_file_active"],
        "run2_rc": cp18b.returncode,
        "run2_rejected": r18b["rejected_before_spawn"],
        "run2_abort": r18b["abort_reasons"],
    })

    # 19. concurrent_invocation_mutex_exclusion (two OS processes racing on same device state_dir)
    c19_dir = run_dir / "19_concurrent_mutex"
    c19_out1 = c19_dir / "proc1"
    c19_out2 = c19_dir / "proc2"
    c19_state = c19_dir / "device_state"
    c19_out1.mkdir(parents=True, exist_ok=True)
    c19_out2.mkdir(parents=True, exist_ok=True)
    fifo19 = c19_dir / "c2h.fifo"
    st19 = FifoStreamer(fifo19, n_frames=100, epoch=15, pace_s=0.005, start_delay_s=0.2)
    st19.start()
    try:
        p19a = subprocess.Popen(
            [
                sys.executable, "-B", str(REPO_ROOT / "scripts/af_sync_diag.py"),
                "--dry-run", "--tag", "conc_a",
                "--out-dir", str(c19_out1), "--state-dir", str(c19_state),
                "--dev", str(fifo19), "--reader-bin", str(reader_bin),
                "--verifier-bin", str(verifier_bin), "--epoch", "15", "--duration-s", "0.01",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        # Wait until proc1 creates and locks sync_diag.mutex
        deadline19 = time.monotonic() + 2.0
        while not (c19_state / "sync_diag.mutex").exists() and time.monotonic() < deadline19:
            time.sleep(0.01)
        time.sleep(0.05)
        cp19b = subprocess.run(
            [
                sys.executable, "-B", str(REPO_ROOT / "scripts/af_sync_diag.py"),
                "--dry-run", "--tag", "conc_b",
                "--out-dir", str(c19_out2), "--state-dir", str(c19_state),
                "--dev", str(fifo19), "--reader-bin", str(reader_bin),
                "--verifier-bin", str(verifier_bin), "--epoch", "15", "--duration-s", "0.01",
            ],
            capture_output=True, text=True, timeout=10,
        )
        p19a.communicate(timeout=10)
    finally:
        st19.stop()
    r19a = json.loads((c19_out1 / "conc_a_diag_summary.json").read_text(encoding="utf-8"))
    r19b = json.loads((c19_out2 / "conc_b_diag_summary.json").read_text(encoding="utf-8"))
    ok19 = (
        p19a.returncode == 0 and r19a["status"] == "PASS"
        and cp19b.returncode == 1 and r19b["rejected_before_spawn"] is True
        and "concurrent_session_active" in r19b["abort_reasons"]
    )
    record("concurrent_invocation_mutex_exclusion", ok19, {
        "p1_rc": p19a.returncode, "p1_status": r19a["status"],
        "p2_rc": cp19b.returncode, "p2_abort": r19b["abort_reasons"],
    })

    # 20. unhandled_exception_after_start_locks
    c20_dir = run_dir / "20_unhandled_exc_locks"
    c20_state = c20_dir / "device_state"
    c20_out1 = c20_dir / "out1"
    c20_out2 = c20_dir / "out2"
    orig_sup20 = af_sync_diag.run_supervised_capture

    def _boom_after_start(**kwargs: Any) -> Dict[str, Any]:
        kwargs["start_stream_cb"]()
        raise RuntimeError("injected_supervisor_crash_after_start")

    af_sync_diag.run_supervised_capture = _boom_after_start
    caught20 = None
    try:
        run_sync_diag(
            tag="boom1",
            out_dir=c20_out1,
            state_dir=c20_state,
            dry_run=True,
            dev_path="/nonexistent",
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
        )
    except RuntimeError as exc:
        caught20 = str(exc)
    finally:
        af_sync_diag.run_supervised_capture = orig_sup20

    r20b = run_sync_diag(
        tag="after_boom",
        out_dir=c20_out2,
        state_dir=c20_state,
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        epoch=15,
        duration_s=0.01,
    )
    ok20 = (
        caught20 == "injected_supervisor_crash_after_start"
        and r20b["status"] == "FAIL"
        and r20b["rejected_before_spawn"] is True
        and r20b["restart_inhibited"] is True
        and "restart_inhibited_lock_active" in r20b["abort_reasons"]
    )
    record("unhandled_exception_after_start_locks", ok20, {"caught": caught20, "next_abort": r20b["abort_reasons"]})

    # 21. strict_ready_variants_zero_writes
    c21_dir = run_dir / "21_strict_ready_zero_writes"
    c21_dir.mkdir(parents=True, exist_ok=True)
    fake_reader21 = c21_dir / "mock_sync_ready_reader"
    fake_reader21.write_text(
        f"#!{sys.executable}\nimport os, sys, time\n"
        "print(os.environ['TEST_READY_LINE'], file=sys.stderr, flush=True)\n"
        "time.sleep(1.5)\n",
        encoding="utf-8",
    )
    fake_reader21.chmod(0o755)
    ok21 = True
    info21 = {}
    for vname, rline in [
        ("strict_0", "READY mode=sync read_sz=131072 strict_align=0"),
        ("strict_missing", "READY mode=sync read_sz=131072"),
        ("strict_10", "READY mode=sync read_sz=131072 strict_align=10"),
        ("wrong_mode", "READY mode=aio read_sz=131072 strict_align=1"),
    ]:
        sub = c21_dir / vname
        ad = MockBoardAdapter(fault_mode="normal", epoch=15)
        rr = run_sync_diag(
            tag=vname,
            out_dir=sub,
            state_dir=sub / "state",
            dry_run=True,
            dev_path="/nonexistent",
            reader_bin=fake_reader21,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            ready_timeout_s=0.4,
            adapter=ad,
            reader_extra_env={"TEST_READY_LINE": rline},
        )
        info21[vname] = {"status": rr["status"], "writes": ad.dispatched_count, "abort": rr["abort_reasons"]}
        if rr["status"] != "FAIL" or ad.dispatched_count != 0:
            ok21 = False
    record("strict_ready_variants_zero_writes", ok21, info21)

    # 22. live_adapter_explicit_reopen_after_clean_stop
    c22_dir = run_dir / "22_live_adapter_reopen"
    c22_dir.mkdir(parents=True, exist_ok=True)
    c22_state = c22_dir / "device_state"
    os.environ["FAKE_XSDB_STATE"] = str(c22_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(c22_dir / "xsdb_ledger.jsonl")
    os.environ["FAKE_XSDB_FAULT"] = "ok"
    ok22 = True
    info22 = []
    for idx, ep in enumerate([15, 16], start=1):
        sub = c22_dir / f"out_{idx}"
        sub.mkdir(parents=True, exist_ok=True)
        fifo = c22_dir / f"c2h_{idx}.fifo"
        st = FifoStreamer(fifo, n_frames=100, epoch=ep, start_delay_s=0.25)
        st.start()
        ad = LiveBoardAdapter(xsdb_bin=str(fake_xsdb), cmd_timeout_s=5.0, stop_timeout_s=3.0)
        try:
            rr = run_sync_diag(
                tag=f"live_reopen_{idx}",
                out_dir=sub,
                state_dir=c22_state,
                dry_run=True,
                dev_path=str(fifo),
                reader_bin=reader_bin,
                verifier_bin=verifier_bin,
                epoch=ep,
                duration_s=0.01,
                start_timeout_s=3.0,
                stop_cb_timeout_s=3.0,
                adapter=ad,
            )
        finally:
            st.stop()
        info22.append({"session": idx, "epoch": ep, "status": rr["status"], "lock": rr["lock_file_active"]})
        if rr["status"] != "PASS" or rr["lock_file_active"]:
            ok22 = False
    record("live_adapter_explicit_reopen_after_clean_stop", ok22, {"sessions": info22})

    # 23. default_config_active_baseline_zero_writes
    c23_dir = run_dir / "23_active_baseline_zero_writes"
    c23_dir.mkdir(parents=True, exist_ok=True)
    ledger23 = c23_dir / "xsdb_ledger.jsonl"
    os.environ["FAKE_XSDB_STATE"] = str(c23_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(ledger23)
    os.environ["FAKE_XSDB_FAULT"] = "active_baseline"
    ad23 = LiveBoardAdapter(xsdb_bin=str(fake_xsdb))
    r23 = run_sync_diag(
        tag="active_bl",
        out_dir=c23_dir,
        state_dir=c23_dir / "state",
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        epoch=15,
        duration_s=0.01,
        adapter=ad23,
    )
    rows23 = [json.loads(ln) for ln in ledger23.read_text(encoding="utf-8").splitlines() if ln.strip()]
    writes23 = [w for row in rows23 for w in row["ctrl_writes"]]
    ok23 = r23["status"] == "FAIL" and r23["rejected_before_spawn"] is True and len(writes23) == 0
    record("default_config_active_baseline_zero_writes", ok23, {"writes": writes23, "abort": r23["abort_reasons"]})

    # 24. default_config_prep_failure_cleanup_and_reopen
    c24_dir = run_dir / "24_prep_fail_cleanup_reopen"
    c24_state = c24_dir / "device_state"
    c24_dir.mkdir(parents=True, exist_ok=True)
    ledger24 = c24_dir / "xsdb_ledger.jsonl"
    os.environ["FAKE_XSDB_STATE"] = str(c24_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(ledger24)
    os.environ["FAKE_XSDB_FAULT"] = "table_fail"
    ad24a = LiveBoardAdapter(xsdb_bin=str(fake_xsdb))
    r24a = run_sync_diag(
        tag="prep_fail",
        out_dir=c24_dir / "run1",
        state_dir=c24_state,
        dry_run=True,
        dev_path="/nonexistent",
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        epoch=15,
        duration_s=0.01,
        adapter=ad24a,
    )
    rows24a = [json.loads(ln) for ln in ledger24.read_text(encoding="utf-8").splitlines() if ln.strip()]
    writes24a = [w for row in rows24a for w in row["ctrl_writes"]]
    # Now reopen cleanly with FAULT=ok on the SAME state_dir!
    os.environ["FAKE_XSDB_FAULT"] = "ok"
    fifo24 = c24_dir / "c2h.fifo"
    st24 = FifoStreamer(fifo24, n_frames=100, epoch=15, start_delay_s=0.25)
    st24.start()
    ad24b = LiveBoardAdapter(xsdb_bin=str(fake_xsdb))
    try:
        r24b = run_sync_diag(
            tag="prep_reopen",
            out_dir=c24_dir / "run2",
            state_dir=c24_state,
            dry_run=True,
            dev_path=str(fifo24),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            adapter=ad24b,
        )
    finally:
        st24.stop()
    ok24 = (
        r24a["status"] == "FAIL"
        and r24a["checks"].get("safe_stop_executed") is True
        and r24a["restart_inhibited"] is False
        and writes24a[-1:] == ["0x000f0080"]
        and r24b["status"] == "PASS"
    )
    record("default_config_prep_failure_cleanup_and_reopen", ok24, {
        "run1_writes": writes24a,
        "run1_stop": r24a["checks"].get("safe_stop_executed"),
        "run2_status": r24b["status"],
    })

    # 25. default_config_slow_stop_065s_passes
    c25_dir = run_dir / "25_slow_stop_065s"
    c25_dir.mkdir(parents=True, exist_ok=True)
    fifo25 = c25_dir / "c2h.fifo"
    os.environ["FAKE_XSDB_STATE"] = str(c25_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(c25_dir / "xsdb_ledger.jsonl")
    os.environ["FAKE_XSDB_FAULT"] = "slow_stop_065s"
    st25 = FifoStreamer(fifo25, n_frames=100, epoch=15, start_delay_s=0.25)
    st25.start()
    ad25 = LiveBoardAdapter(xsdb_bin=str(fake_xsdb))
    try:
        r25 = run_sync_diag(
            tag="slow_stop_065",
            out_dir=c25_dir,
            state_dir=c25_dir / "state",
            dry_run=True,
            dev_path=str(fifo25),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            adapter=ad25,
        )
    finally:
        st25.stop()
    ok25 = (
        r25["status"] == "PASS"
        and r25["checks"].get("safe_stop_executed") is True
        and r25["restart_inhibited"] is False
        and r25["lock_file_active"] is False
    )
    record("default_config_slow_stop_065s_passes", ok25, {
        "status": r25["status"],
        "safe_stop": r25["checks"].get("safe_stop_executed"),
        "lock": r25["lock_file_active"],
    })

    # 26. default_config_stop_timeout_reaps_and_locks_device (state_dir=None -> physical device binding!)
    c26_dir = run_dir / "26_stop_timeout_device_lock"
    c26_out1 = c26_dir / "out1"
    c26_out2 = c26_dir / "out2"
    c26_out1.mkdir(parents=True, exist_ok=True)
    c26_out2.mkdir(parents=True, exist_ok=True)
    fifo26 = c26_dir / "c2h.fifo"
    ledger26 = c26_dir / "xsdb_ledger.jsonl"
    os.environ["FAKE_XSDB_STATE"] = str(c26_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(ledger26)
    os.environ["FAKE_XSDB_FAULT"] = "stop_timeout"
    st26 = FifoStreamer(fifo26, n_frames=100, epoch=15, start_delay_s=0.25)
    st26.start()
    ad26 = LiveBoardAdapter(xsdb_bin=str(fake_xsdb), stop_timeout_s=0.6, grace_s=0.15)
    dev_state_26 = af_sync_diag.derive_device_state_dir(str(fifo26))
    try:
        try:
            r26a = run_sync_diag(
                tag="stop_to_1",
                out_dir=c26_out1,
                state_dir=None,
                dry_run=True,
                dev_path=str(fifo26),
                reader_bin=reader_bin,
                verifier_bin=verifier_bin,
                epoch=15,
                duration_s=0.01,
                adapter=ad26,
            )
        finally:
            st26.stop()
        ledger_len_at_return = len(ledger26.read_text(encoding="utf-8").splitlines())
        time.sleep(0.35)
        ledger_len_after_wait = len(ledger26.read_text(encoding="utf-8").splitlines())
        # Separate OS process with DIFFERENT out_dir and NO --state-dir -> must hit same device lock!
        cp26b = subprocess.run(
            [
                sys.executable, "-B", str(REPO_ROOT / "scripts/af_sync_diag.py"),
                "--dry-run", "--tag", "stop_to_2",
                "--out-dir", str(c26_out2),
                "--dev", str(fifo26),
                "--reader-bin", str(reader_bin),
                "--verifier-bin", str(verifier_bin),
                "--epoch", "15", "--duration-s", "0.01",
            ],
            capture_output=True, text=True, timeout=10,
        )
        r26b = json.loads((c26_out2 / "stop_to_2_diag_summary.json").read_text(encoding="utf-8"))
        ok26 = (
            r26a["status"] == "FAIL"
            and r26a["checks"].get("safe_stop_executed") is False
            and r26a["restart_inhibited"] is True
            and r26a["lock_file_active"] is True
            and ledger_len_at_return == ledger_len_after_wait
            and cp26b.returncode == 1
            and r26b["rejected_before_spawn"] is True
            and "restart_inhibited_lock_active" in r26b["abort_reasons"]
        )
        record("default_config_stop_timeout_reaps_and_locks_device", ok26, {
            "run1_inhibited": r26a["restart_inhibited"],
            "no_late_writes": ledger_len_at_return == ledger_len_after_wait,
            "run2_rc": cp26b.returncode,
            "run2_abort": r26b["abort_reasons"],
        })
    finally:
        if dev_state_26.exists():
            shutil.rmtree(dev_state_26, ignore_errors=True)

    # 27. live_adapter_ku5p_dp_reset_pass: KU5P FIFO reset runs after idle baseline and before T510 prepare_rf0
    c27_dir = run_dir / "27_ku5p_dp_reset_pass"
    c27_dir.mkdir(parents=True, exist_ok=True)
    fake_vivado_27 = c27_dir / "fake_vivado"
    fake_vivado_27.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        "mode = os.environ.get(\"FAKE_VIVADO_MODE\", \"ok\")\n"
        "if mode == \"fail\":\n"
        "    print(\"USR_ACCESS=0x00000000\")\n"
        "    sys.exit(1)\n"
        "print(\"JSON_START\")\n"
        "print(\"USR_ACCESS=0xaf000014\")\n"
        "print(\"OUT:vio_cmd=0618c00\")\n"
        "print(\"JSON_END\")\n",
        encoding="utf-8",
    )
    fake_vivado_27.chmod(0o755)
    dummy_tcl_27 = c27_dir / "ku5p_vio_helper.tcl"
    dummy_tcl_27.write_text("# dummy tcl\n", encoding="utf-8")

    fifo27 = c27_dir / "c2h.fifo"
    os.environ["FAKE_XSDB_STATE"] = str(c27_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(c27_dir / "xsdb_ledger.jsonl")
    os.environ["FAKE_XSDB_FAULT"] = "ok"
    os.environ["FAKE_VIVADO_MODE"] = "ok"
    st27 = FifoStreamer(fifo27, n_frames=100, epoch=15, start_delay_s=0.25)
    st27.start()
    ad27 = LiveBoardAdapter(
        xsdb_bin=str(fake_xsdb),
        vivado_bin=str(fake_vivado_27),
        ku5p_reset_tcl=str(dummy_tcl_27),
        ku5p_vio_cmd="0618c00",
        cmd_timeout_s=5.0,
        stop_timeout_s=3.0,
        monitor_timeout_s=2.0,
    )
    try:
        r27 = run_sync_diag(
            tag="ku5p_reset_pass",
            out_dir=c27_dir,
            state_dir=c27_dir / "state",
            dry_run=True,
            dev_path=str(fifo27),
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            epoch=15,
            duration_s=0.01,
            adapter=ad27,
        )
    finally:
        st27.stop()
    ops27 = [e["op"] for e in r27.get("adapter_trace", [])]
    ok27 = (
        r27["status"] == "PASS"
        and "read_baseline" in ops27
        and "ku5p_dp_reset" in ops27
        and "prepare_rf0_clk" in ops27
        and ops27.index("read_baseline") < ops27.index("ku5p_dp_reset") < ops27.index("prepare_rf0_clk")
    )
    record("live_adapter_ku5p_dp_reset_pass", ok27, {"status": r27["status"], "ops": ops27})

    # 28. live_adapter_ku5p_dp_reset_fail_zero_t510_writes: KU5P reset failure aborts before ANY T510 write
    c28_dir = run_dir / "28_ku5p_dp_reset_fail"
    c28_dir.mkdir(parents=True, exist_ok=True)
    ledger28 = c28_dir / "xsdb_ledger.jsonl"
    os.environ["FAKE_XSDB_STATE"] = str(c28_dir / "xsdb_state.json")
    os.environ["FAKE_XSDB_LEDGER"] = str(ledger28)
    os.environ["FAKE_XSDB_FAULT"] = "ok"
    os.environ["FAKE_VIVADO_MODE"] = "fail"
    ad28 = LiveBoardAdapter(
        xsdb_bin=str(fake_xsdb),
        vivado_bin=str(fake_vivado_27),
        ku5p_reset_tcl=str(dummy_tcl_27),
        ku5p_vio_cmd="0618c00",
        cmd_timeout_s=5.0,
        stop_timeout_s=3.0,
        monitor_timeout_s=2.0,
    )
    r28 = run_sync_diag(
        tag="ku5p_reset_fail",
        out_dir=c28_dir,
        state_dir=c28_dir / "state",
        dry_run=True,
        dev_path=str(c28_dir / "unused.fifo"),
        reader_bin=reader_bin,
        verifier_bin=verifier_bin,
        epoch=15,
        duration_s=0.01,
        adapter=ad28,
    )
    writes28 = [
        json.loads(line)
        for line in ledger28.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line).get("event") == "mwr"
    ] if ledger28.exists() else []
    ok28 = (
        r28["status"] == "FAIL"
        and r28["rejected_before_spawn"] is True
        and r28["restart_inhibited"] is False
        and any("ku5p_dp_reset_failed" in a for a in r28["abort_reasons"])
        and len(writes28) == 0
    )
    record("live_adapter_ku5p_dp_reset_fail_zero_t510_writes", ok28, {
        "status": r28["status"],
        "abort_reasons": r28["abort_reasons"],
        "t510_writes": len(writes28),
    })

    passed_count = sum(1 for r in results if r["passed"])
    summary = {
        "suite": "test_af_sync_diag",
        "mode": "OFFLINE_SIMULATION_AND_SUBSTITUTE_CMD_ONLY",
        "board_run": False,
        "utc_finished": datetime.now(timezone.utc).isoformat(),
        "run_dir": str(run_dir),
        "passed": passed_count,
        "total": len(results),
        "all_passed": passed_count == len(results),
        "source_hashes": {
            "scripts/af_dma_supervisor.py": sha256_file(REPO_ROOT / "scripts/af_dma_supervisor.py"),
            "scripts/af_sync_diag.py": sha256_file(REPO_ROOT / "scripts/af_sync_diag.py"),
            "scripts/test_af_sync_diag.py": sha256_file(REPO_ROOT / "scripts/test_af_sync_diag.py"),
            "scripts/af_xdma_sync_read.c": sha256_file(REPO_ROOT / "scripts/af_xdma_sync_read.c"),
            "scripts/af_a0_verify.c": sha256_file(REPO_ROOT / "scripts/af_a0_verify.c"),
        },
        "results": results,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline tests for scripts/af_sync_diag.py")
    ap.add_argument("--out-dir", default=None, help="Brand-new output directory")
    args = ap.parse_args()
    if args.out_dir:
        run_dir = Path(args.out_dir)
    else:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_dir = BUILD_PARENT / f"af-sync-diag-offline-{ts}"
    if run_dir.exists() and any(run_dir.iterdir()):
        print(f"ERROR: refusing to reuse non-empty directory: {run_dir}", file=sys.stderr)
        return 2
    run_dir.mkdir(parents=True, exist_ok=True)
    # Freeze actual source files used for this run
    src_snap = run_dir / "source_snapshot"
    src_snap.mkdir(parents=True, exist_ok=True)
    for rel in (
        "scripts/af_dma_supervisor.py",
        "scripts/af_sync_diag.py",
        "scripts/test_af_sync_diag.py",
        "scripts/af_xdma_sync_read.c",
        "scripts/af_a0_verify.c",
    ):
        shutil.copy2(REPO_ROOT / rel, src_snap / Path(rel).name)
    summary = run_all_cases(run_dir)
    print(f"\nSUMMARY: {summary['passed']}/{summary['total']} OFFLINE_PASS -> {run_dir}")
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
