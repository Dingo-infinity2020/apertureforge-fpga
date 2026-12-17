"""Independent single-channel diagnosis checks using synthetic children only."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

# Isolated workers load only the frozen project copy.
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(SOURCE_ROOT))

from tools.d0.common import ROOT, freeze, new_run, now, save, strict_json
from tools.d0.guard import payload

SOURCES = ("scripts/af_dma_supervisor.py", "scripts/af_sync_diag.py", "scripts/af_a0_verify.c")
CASES = (
    "normal_rf0",
    "strict_zero",
    "strict_missing",
    "strict_wrong_token",
    "wrong_mode",
    "wrong_stop_blocks_reopen",
    "cancel_before_wake",
    "start_ack_failed",
    "stop_with_busy_writer",
)
FIELD_CASES = (
    "prep_reader_failed",
    "prep_partial_table",
    "prep_active_baseline",
    "stop_slow_ack",
    "stop_command_timeout",
)
ALL_CASES = CASES + FIELD_CASES
FIELD_FIXTURE = "tools/d0/sync_diag_field_fixture.py"
READER = """
import os
from pathlib import Path
import sys
import time

p = Path(os.environ["AF_PROBE_WORK"])
if os.environ.get("AF_PROBE_FIELD_CASE") == "prep_reader_failed":
    print("probe: reader initialization failed", file=sys.stderr, flush=True)
    sys.exit(2)
print(os.environ["AF_PROBE_READY"], file=sys.stderr, flush=True)
deadline = time.monotonic() + 2
while not (p / "started").is_file():
    if time.monotonic() >= deadline:
        sys.exit(9)
    time.sleep(.01)
raw = (p / "frames").read_bytes()
sys.stdout.buffer.write(raw)
sys.stdout.buffer.flush()
print(
    "STATS mode=sync t_start=10.0 t_end=10.0016 good=16 reads=1 submitted=1 "
    "completed=1 bad_len=0 short_reads=0 neg_reads=0 seq_gaps=0 overruns=0 "
    "ring_hwm=16 min_b=128512 max_b=128512 avg_b=128512.0 max_gap_ms=0 "
    "bytes_written=128512 reached_end=1 writer_failed=0 timed_out=0 read_err=0 "
    "last_errno=0 signaled=0 sig=0 inflight_at_exit=0 stop_reason=target_reached first_err=none",
    file=sys.stderr,
    flush=True,
)
"""
READY_FAULTS = {
    "strict_zero": "READY mode=sync read_sz=131072 strict_align=0",
    "strict_missing": "READY mode=sync read_sz=131072",
    "strict_wrong_token": "READY mode=sync read_sz=131072 strict_align=10",
    "wrong_mode": "READY mode=aio read_sz=131072 strict_align=1",
}


def capture_case(diag, folder, case):
    state = folder / "state"
    ready = READY_FAULTS.get(case, "READY mode=sync read_sz=131072 strict_align=1")
    _, frames = payload("strict_1ch")

    def capture(idx):
        run = folder / f"capture-{idx}"
        run.mkdir()
        (run / "frames").write_bytes(frames)

        class Board(diag.MockBoardAdapter):
            def issue_start_write(self, epoch, word, mark_dispatched):
                result = super().issue_start_write(epoch, word, mark_dispatched)
                (run / "started").touch(exist_ok=False)
                if case == "start_ack_failed":
                    return result | {"ok": False, "reason": "synthetic start ACK failure"}
                return result

        mock = Board(fault_mode="wrong_ctrl_readback" if case == "wrong_stop_blocks_reopen" else "normal")
        result = diag.run_sync_diag(
            tag="probe",
            out_dir=run,
            state_dir=state,
            dry_run=True,
            dev_path=str(run / "synthetic_input"),
            reader_bin=folder.parent / "af_probe_sync_reader",
            verifier_bin=folder.parent / "af_a0_verify",
            adapter=mock,
            duration_s=.0016,
            ready_timeout_s=.55,
            monitor_interval_s=.02,
            reader_extra_env={"AF_PROBE_WORK": str(run), "AF_PROBE_READY": ready},
        )
        return {
            "status": result["status"],
            "writes": [e["ctrl"] for e in mock.trace if e["op"].startswith("write_enable")],
            "stopped": result["checks"].get("safe_stop_executed"),
            "full_stop_readback": [
                e.get("readback") for e in mock.trace if e["op"] == "write_stop"
            ],
            "rejected_before_spawn": result["rejected_before_spawn"],
            "restart_inhibited": result["restart_inhibited"],
            "frames_good": (result.get("supervisor_summary") or {}).get("verifier_summary", {}).get("frames_good"),
            "abort_reasons": result["abort_reasons"],
        }

    first = capture(1)
    rows = [first]
    if case == "normal_rf0":
        passed = (
            first["status"] == "PASS"
            and first["writes"] == ["0x000f0189"]
            and first["stopped"] is True
            and first["full_stop_readback"] == ["0x000f0080"]
            and first["frames_good"] == 16
            and first["restart_inhibited"] is False
        )
    elif case in READY_FAULTS:
        passed = first["status"] == "FAIL" and not first["writes"]
    elif case == "wrong_stop_blocks_reopen":
        second = capture(2)
        rows.append(second)
        passed = (
            len(first["writes"]) == 1 and first["status"] == "FAIL"
            and first["stopped"] is False and first["restart_inhibited"] is True
            and second["status"] == "FAIL" and second["rejected_before_spawn"] is True
            and not second["writes"]
        )
    else:
        passed = (
            len(first["writes"]) == 1 and first["status"] == "FAIL"
            and any("start" in str(reason).lower() for reason in first["abort_reasons"])
            and (first["stopped"] is True or first["restart_inhibited"] is True)
        )
    return passed, {"ready_sent": ready, "captures": rows}


class WakeBeforeCancel(threading.Event):
    """Schedule the start worker immediately after it gets the cancellation wake-up."""

    def __init__(self, writer_lock):
        super().__init__()
        self.writer_lock = writer_lock
        self.waiting = threading.Event()
        self.start_finished = threading.Event()

    def wait(self, timeout=None):
        self.waiting.set()
        return super().wait(timeout)

    def set(self):
        super().set()
        if not self.writer_lock.locked() and not self.start_finished.wait(1):
            raise RuntimeError("start worker did not finish on injected wake-up")


def cancel_case(diag):
    mock = diag.MockBoardAdapter()
    controller = diag.SyncDiagController(mock, 15, pre_dispatch_delay_s=2)
    gate = WakeBeforeCancel(controller._write_lock)
    controller._pre_wait_ev = gate
    errors = []

    def start():
        try:
            controller.start_stream()
        except Exception as exc:
            errors.append(repr(exc))
        finally:
            gate.start_finished.set()

    thread = threading.Thread(target=start, daemon=True)
    thread.start()
    if not gate.waiting.wait(1):
        raise RuntimeError("pre-dispatch fixture did not arm")
    confirmation = controller.cancel_start()
    thread.join(1)
    return (
        confirmation is True and not thread.is_alive() and mock.dispatched_count == 0 and not errors,
        {"confirmed": confirmation, "writes": mock.dispatched_count, "worker_errors": errors,
         "events": controller.events, "trace": mock.trace},
    )


def busy_writer_case(diag):
    start_entered, release = threading.Event(), threading.Event()

    class BusyBoard(diag.MockBoardAdapter):
        def issue_start_write(self, epoch, word, mark_dispatched):
            mark_dispatched()
            start_entered.set()
            if not release.wait(2):
                raise RuntimeError("fixture writer held too long")
            return {"ok": True}

        def abort_inflight_local_cmd(self):
            self._rec("abort_unconfirmed")
            return {"killed_local_cmd": False}

    mock = BusyBoard()
    ctrl = diag.SyncDiagController(mock, 15)
    thread = threading.Thread(target=ctrl.start_stream, daemon=True)
    thread.start()
    if not start_entered.wait(1):
        release.set()
        raise RuntimeError("busy writer fixture did not arm")
    stopped_word = {}
    stop_error = None
    start = time.monotonic()
    try:
        stopped_word = ctrl.safe_stop("writer_busy_probe")
    except Exception as exc:
        stop_error = repr(exc)
    finally:
        still_running = thread.is_alive()
        release.set()
        thread.join(1)
    elapsed = time.monotonic() - start
    valid, _ = diag.validate_stop_readback(stopped_word, 15)
    write_count = sum(e["op"] == "write_stop" for e in mock.trace)
    return (still_running and not valid and write_count == 0 and elapsed < 1.5,
            {"valid_idle": valid, "write_stop_count": write_count, "elapsed_s": elapsed,
             "writer_busy": still_running, "stop_error": stop_error, "trace": mock.trace})


def read_field_ledger(work):
    ledger = work / "xsdb.jsonl"
    return [json.loads(line) for line in ledger.read_text().splitlines()] if ledger.is_file() else []


def fixture_groups(work, helper):
    pids = {row["pid"] for row in read_field_ledger(work) if row["event"] == "begin"}
    groups = []
    for pid in sorted(pids):
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            if os.fsencode(helper) in args and os.getpgid(pid) == pid:
                groups.append(pid)
        except (FileNotFoundError, ProcessLookupError):
            pass
    return groups


def field_case(diag, folder, case):
    # Follow the default timing configuration of the current CLI. Only the
    # executable and input are substituted, and dry-run never opens a device.
    _, frames = payload("strict_1ch")
    (folder / "frames").write_bytes(frames)
    ctrl_file = folder / "simulated_ctrl"
    start_ctrl = 0x000F0189 if case == "prep_active_baseline" else 0x000F0080
    ctrl_file.write_text(f"{start_ctrl:08x}")
    os.environ.update(AF_PROBE_WORK=str(folder), AF_PROBE_FIELD_CASE=case)
    helper = folder.parent / "fake_xsdb"
    state = folder / "state"
    adapter = diag.LiveBoardAdapter(xsdb_bin=str(helper))
    t0 = time.monotonic()
    result = diag.run_sync_diag(
        tag="field_probe",
        out_dir=folder / "capture",
        state_dir=state,
        dry_run=True,
        dev_path=str(folder / "synthetic_input"),
        reader_bin=folder.parent / "af_probe_sync_reader",
        verifier_bin=folder.parent / "af_a0_verify",
        adapter=adapter,
        duration_s=.0016,
        reader_extra_env={
            "AF_PROBE_WORK": str(folder),
            "AF_PROBE_READY": "READY mode=sync read_sz=131072 strict_align=1",
        },
    )
    elapsed = time.monotonic() - t0
    stopped = (result.get("checks") or {}).get("safe_stop_executed")
    inhibited = result.get("restart_inhibited")
    status = result.get("status")
    abort_reasons = result.get("abort_reasons", [])
    lock_active = (state / "sync_diag_lock.json").is_file()
    rb_at_return = int(ctrl_file.read_text(), 16)
    ledger_at_return = read_field_ledger(folder)
    writes = [row["value"] for row in ledger_at_return
              if row["event"] == "write" and row["addr"] == 0x80080000]
    groups_at_return = fixture_groups(folder, helper)

    # Give our own fake command a bounded opportunity to finish, preserving any
    # late write as evidence. Cleanup targets only the unique fixture's groups.
    finish_by = time.monotonic() + 4.5
    groups = groups_at_return
    while groups and time.monotonic() < finish_by:
        time.sleep(.05)
        groups = fixture_groups(folder, helper)
    for pid in groups:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    writes_after_return = [row["value"] for row in read_field_ledger(folder)[len(ledger_at_return):]
                           if row["event"] == "write" and row["addr"] == 0x80080000]

    capture = result.get("supervisor_summary") or {}
    stop_records = capture.get("safe_stop_records") or result.get("safe_stop_records") or []
    verified_idle = stopped is True and rb_at_return == 0x000F0080
    if case == "prep_active_baseline":
        passed = status == "FAIL" and not writes and result.get("rejected_before_spawn") is True
    elif case in ("prep_reader_failed", "prep_partial_table"):
        # The known-good stop fixture returns its full idle word. A successful
        # cleanup must occur despite the failed capture or failed table write.
        rtl_prepared = any((word & 0x100) and not (word & 0x8) for word in writes)
        no_stream = not any(word & 0x8 for word in writes)
        stopped_after_prepare = rtl_prepared and writes[-1:] == [0x000F0080] and verified_idle
        # An entry point that checks READY before preparing has nothing to unwind.
        failed_before_prepare = (
            case == "prep_reader_failed" and not writes
            and not any(row["event"] == "write" for row in ledger_at_return)
            and rb_at_return == start_ctrl
        )
        passed = (
            status == "FAIL" and no_stream and not lock_active
            and (stopped_after_prepare or failed_before_prepare)
        )
    elif case == "stop_slow_ack":
        passed = status == "PASS" and 0x000F0189 in writes and verified_idle and not lock_active
    else:
        timeout_injected = any(row["event"] == "stop_wait" for row in ledger_at_return)
        passed = (
            status == "FAIL" and 0x000F0189 in writes and stopped is False
            and inhibited is True and lock_active and timeout_injected
            and rb_at_return == 0x000F0189
        )
    passed = passed and not groups_at_return and not writes_after_return
    return passed, {
        "status": status, "stopped": stopped, "elapsed_s": elapsed,
        "original_ctrl": hex(start_ctrl), "ctrl_at_return": hex(rb_at_return),
        "ctrl_writes_at_return": [hex(word) for word in writes],
        "late_ctrl_writes": [hex(word) for word in writes_after_return],
        "command_groups_at_return": groups_at_return, "cleanup_groups": groups,
        "lock_active": lock_active, "restart_inhibited": inhibited,
        "abort_reasons": abort_reasons, "stop_records": stop_records,
    }


def worker(case):
    run = SOURCE_ROOT.parent
    folder = Path.cwd()
    if (SOURCE_ROOT.name != "source" or not run.name.startswith("cx-d0-sync-probe-")
            or folder != run / case or not (run / "inputs.json").is_file()):
        raise RuntimeError("worker requires a fresh frozen offline run")
    sys.path.insert(0, str(SOURCE_ROOT / "scripts"))
    import af_sync_diag as diag

    if case == "cancel_before_wake":
        passed, raw = cancel_case(diag)
    elif case == "stop_with_busy_writer":
        passed, raw = busy_writer_case(diag)
    elif case in FIELD_CASES:
        passed, raw = field_case(diag, folder, case)
    else:
        passed, raw = capture_case(diag, folder, case)
    save(Path("observation.json"), {"case": case, "passed": passed, "observation": raw})


def execute():
    run = new_run("sync-probe")
    result = dict(scope="D0_OFFLINE_SYNC_DIAG_PROBE", status="RUNNING", release=False,
                  run=str(run), started=now(), cases=[])
    output = run / "result.json"
    save(output, result)
    freeze(run, {k: ROOT / k for k in SOURCES})
    synthetic_reader = run / "af_probe_sync_reader"
    synthetic_reader.write_text(f"#!{sys.executable} -IB\n" + READER)
    synthetic_reader.chmod(0o700)
    fixture = run / "fake_xsdb"
    fixture.write_text(f"#!{sys.executable} -IB\n" + (run / "source" / FIELD_FIXTURE).read_text())
    fixture.chmod(0o700)
    compile_cmd = ["gcc", "-O2", "-Wall", "-Wextra", str(run / "source" / SOURCES[-1]),
                   "-lm", "-o", str(run / "af_a0_verify")]
    save(run / "compile.json", compile_cmd)
    with (run / "compile.log").open("xb") as log:
        subprocess.run(compile_cmd, stdout=log, stderr=log, check=True, timeout=20)

    for case in ALL_CASES:
        folder = run / case
        folder.mkdir()
        argv = [sys.executable, "-IB", str(run / "source/tools/d0/sync_diag_probe.py"), case]
        timeout = False
        with (folder / "stdout").open("xb") as out, (folder / "stderr").open("xb") as err:
            proc = subprocess.Popen(argv, cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                    start_new_session=True)
            try:
                rc = proc.wait(timeout=18 if case in FIELD_CASES else 8)
            except subprocess.TimeoutExpired:
                timeout = True
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    leftover = True
                except ProcessLookupError:
                    leftover = False
                rc = proc.wait(timeout=2)
        save(folder / "job.json", {"argv": argv, "rc": rc, "timeout": timeout,
                                   "leftover_process_group": leftover})
        evidence = folder / "observation.json"
        observed = strict_json(evidence) if evidence.is_file() else {}
        passed = (
            rc == 0 and not timeout and not leftover
            and observed.get("case") == case and observed.get("passed") is True
        )
        result["cases"].append({"case": case, "passed": passed, "rc": rc,
                                "timeout": timeout, "leftover_process_group": leftover})
        save(output, result)
    result["passed"] = sum(row["passed"] for row in result["cases"])
    result["required"] = len(ALL_CASES)
    result["status"] = "OFFLINE_PASS" if result["passed"] == len(ALL_CASES) else "FAIL"
    result["ended"] = now()
    save(output, result)
    return result


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in ALL_CASES:
        # Workers run from the frozen copy with Python's isolated import paths.
        worker(sys.argv[1])
    elif len(sys.argv) == 1:
        result = execute()
        print(json.dumps(result, indent=2))
        sys.exit(0 if result["status"] == "OFFLINE_PASS" else 3)
    else:
        sys.exit("invalid arguments")
