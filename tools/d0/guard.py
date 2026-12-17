"""D0 pre-board regression. No device command, live callback or physical I/O."""
import json
import os
import signal
import subprocess as sp
import sys

from .common import BUILD, ROOT, digest, freeze, new_run, now, save, strict_json
from .evidence import same
from .vectors import generate

CONTROL = ("valid_ready", "mask_one", "mask_all", "wrong_epoch", "fraction", "invalid_width",
           "reader_dead", "reader_silent", "start_blocked", "monitor_blocked", "broken_json")
SYNC = ("strict_1ch", "strict_4ch", "strict_8ch", "strict_first", "strict_middle")
LATE = ("late_start", "cancel_error")
CASES = CONTROL + SYNC + LATE + ("padded_wrong",)
SOURCES = ("scripts/af_dma_supervisor.py", "scripts/af_xdma_sync_read.c", "scripts/af_a0_verify.c",
           "tools/d0/sync_chunks.c")
CHECKERS = ("tools/d0/guard.py", "tools/d0/guard_child.py", "tools/d0/guard_worker.py",
            "tools/d0/vectors.py", "tools/d0/common.py", "tools/d0/evidence.py")
SCOPE = "D0_OFFLINE_GUARD_V3"


def prepare(run):
    src = run / "source"
    helper = run / "helper"
    with helper.open("xb") as f:
        f.write(f"#!{sys.executable} -IB\n".encode())
        f.write((src / "tools/d0/guard_child.py").read_bytes())
    helper.chmod(0o700)
    gcc = ["gcc", "-O2", "-Wall", "-Wextra"]
    commands = [gcc + [str(src / SOURCES[2]), "-lm", "-o", "verifier"],
                gcc + ["-DAF_TEST_MOCK_SYNC", "-pthread", str(src / SOURCES[1]),
                       str(src / SOURCES[3]), "-Wl,--wrap=read,--wrap=__read_chk", "-lm", "-o", "strict"]]
    save(run / "compile.json", commands)
    with (run / "compile.log").open("xb") as log:
        for cmd in commands:
            sp.run(cmd, cwd=run, stdout=log, stderr=log, timeout=30, check=True)


def payload(case):
    n = {"strict_1ch": 1, "strict_8ch": 8}.get(case, 4)
    frames = list(generate("valid_wrap", max(2, n)))
    if n == 1:
        # A single RF channel, with its own contiguous wrapping sequence.
        frames = [b[:4] + ((i - 4) % 2**32).to_bytes(4, "little") + b[8:]
                  for i, b in enumerate(frames[::2])]
    return n, b"".join(frames)


def launch(run, case):
    folder = run / case
    folder.mkdir()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", AF_SYNC_STRICT_ALIGN="1", D0_BAD_BATCH="-1")
    if case in SYNC:
        n, raw = payload(case)
        batch = {"strict_first": 0, "strict_middle": 1}.get(case, -1)
        if batch >= 0:
            at = batch * 16 * 8032
            raw = raw[:at] + bytes(4096) + raw[at:]
        env["D0_BAD_BATCH"] = str(batch)
        with (folder / "stream").open("xb") as out:
            out.write(raw)
        cmd = [str(run / "strict"), "-l", "8032", "--flush-s", "0", "--idle-timeout-s", "0.5",
               str(folder / "stream"), "0.0016", str(n), "10000"]
    else:
        cmd = [sys.executable, "-IB", str(run / "source/tools/d0/guard_worker.py"), case]
    job = dict(argv=cmd, timeout=False, started=now(), bad_batch=env["D0_BAD_BATCH"])
    with (folder / "stdout").open("xb") as out, (folder / "stderr").open("xb") as err:
        p = sp.Popen(cmd, stdin=sp.DEVNULL, stdout=out, stderr=err, cwd=folder,
                     env=env, start_new_session=True)
        try:
            job["rc"] = p.wait(timeout=5)
        except (sp.TimeoutExpired, KeyboardInterrupt) as exc:
            job["timeout"] = True
            if isinstance(exc, KeyboardInterrupt):
                raise
        finally:
            try:
                # Terminate only members left in this private offline test group.
                os.killpg(p.pid, signal.SIGKILL)
                job["leftover_group"] = True
            except ProcessLookupError:
                job["leftover_group"] = False
            job["rc"] = p.wait(timeout=2)
    save(folder / "job.json", job | {"ended": now()})


def sync_errors(folder, case, job):
    n, raw = payload(case)
    lines = (folder / "stderr").read_text().splitlines()
    chunks = [int(s.split("bytes=")[1]) for s in lines if s.startswith("D0_CHUNK ")]
    stats = [s for s in lines if s.startswith("STATS ")]
    if len(stats) != 1 or not any(s.startswith("READY mode=sync ") and "strict_align=1" in s for s in lines):
        return ["strict reader READY or STATS missing"]
    values = dict(pair.split("=", 1) for pair in stats[0].split()[1:])
    data = (folder / "stdout").read_bytes()
    if case in ("strict_first", "strict_middle"):
        pos = int(case == "strict_middle")
        if chunks[:pos + 1] != [128512] * pos + [4096]:
            return ["bad chunk not injected"]
        if (job["rc"] != 1 or int(values["short_reads"]) < 1 or int(values["bad_len"]) < 1
                or values.get("first_err", "none") == "none"):
            return ["misaligned completion not explicitly rejected"]
        return []
    if (job["rc"] != 0 or chunks != [128512] * n or data != raw or values["good"] != str(n * 16)
            or values["bytes_written"] != str(len(raw)) or values["stop_reason"] != "target_reached"
            or values["reached_end"] != "1" or not all(values[k] == "0" for k in (
                "bad_len", "short_reads", "neg_reads", "seq_gaps", "overruns", "timed_out",
                "read_err", "writer_failed", "signaled", "inflight_at_exit"))):
        return ["strict byte stream, boundaries or counters differ"]
    return []


def summary_indicates_reader_problem(folder, case):
    path = folder / (case + "_summary.json")
    if not path.is_file():
        return False
    raw = strict_json(path)
    return any(any(k in str(s).lower() for k in ("reader", "ready", "startup")) for s in
               raw["abort_reasons"] + raw["failed_checks"])


def delayed_errors(case, events, summary):
    errors = []
    trace = [e["event"] for e in events]
    ordered = ("start", "cancel", "stop", "attempt", "start_return", "observed")
    if (any(trace.count(k) != 1 for k in ordered + ("returned",))
            or [k for k in trace if k in ordered] != list(ordered)):
        errors.append("missing or unordered cancellation, stop or delayed attempt")
    if "write_enable" in trace:
        errors.append("late enable reached simulated writer")
    points = {e["event"]: e for e in events}
    confirmed = case == "late_start"
    if (points.get("start", {}).get("ready") is not True
            or points.get("cancel", {}).get("acknowledged") is not confirmed
            or points.get("attempt", {}).get("released") is not True
            or points.get("attempt", {}).get("revoked") is not True
            or points.get("observed", {}).get("finished") is not True
            or points.get("observed", {}).get("running") is not False):
        errors.append("invalid writer or fault evidence")
    if "stop" not in points or points["stop"]["elapsed"] > 1.8:
        errors.append("stop not initiated in time")
    reasons = " ".join(map(str, summary["abort_reasons"])).lower()
    if "start" not in reasons or "timeout" not in reasons:
        errors.append("missing startup timeout")
    records = summary["safe_stop_records"]
    if len(records) != 1 or records[0].get("readback") != {"ctrl_readback": "0x000F0080"}:
        errors.append("idle sample missing")
    if not confirmed:
        if (summary["checks"]["safe_stop_executed"] is not False or "cancel" not in reasons
                or summary.get("restart_inhibited") is not True):
            errors.append("unconfirmed cancellation must inhibit restart and invalidate stop")
    return errors


def control_errors(folder, case, job):
    errors = []
    events = [json.loads(s) for s in (folder / "events").read_text().splitlines()]
    starts = [e for e in events if e["event"] == "start"]
    stops = [e for e in events if e["event"] == "stop"]
    names = [e["event"] for e in events]
    pre = case in ("reader_dead", "reader_silent")
    if job["rc"] != 0 or "returned" not in names:
        errors.append("supervisor did not return normally")
    if not events or events[-1]["elapsed"] > 2.8:
        errors.append("supervision exceeded test budget")
    if pre:
        if not summary_indicates_reader_problem(folder, case):
            errors.append("missing readiness or reader failure evidence")
        if starts:
            errors.append("started without READY")
    elif len(starts) != 1 or len(stops) != 1:
        errors.append("expected one start and one stop")
    elif stops[0]["elapsed"] < starts[0]["elapsed"]:
        errors.append("stop before start")
    if case == "valid_ready" and (not starts or starts[0]["ready"] is not True
                                  or "monitor_return" not in names):
        errors.append("start preceded READY or monitor absent")
    if pre:
        reader = (folder / (case + "_reader.stderr.log")).read_text()
        marker = "synthetic init failure" if case == "reader_dead" else "D0 silent reader"
        if marker not in reader or "READY mode" in reader:
            errors.append("reader failure not exercised")
    path = folder / (case + "_summary.json")
    if not path.is_file():
        return errors + ["missing failure/terminal summary"]
    summary = strict_json(path)
    flag = summary["checks"]["safe_stop_executed"]
    if summary["tag"] != case or any(summary[k]["still_alive"] is not False
                                     for k in ("reader_term", "verifier_term")):
        errors.append("wrong tag or child not reaped")
    if case == "valid_ready":
        rx = strict_json(folder / (case + "_rx.json"))
        if (summary["status"] != "PASS" or flag is not True or rx["frames_good"] != 64
                or rx["complete_timestamps"] != 16 or rx["status"] != "PASS"):
            errors.append("healthy control did not pass")
    elif summary["status"] != "FAIL" or not summary["failed_checks"]:
        errors.append("fault accepted")
    if case in LATE:
        return errors + delayed_errors(case, events, summary)
    if not pre and case not in ("start_blocked", "monitor_blocked", "broken_json"):
        if not same(summary["verifier_summary"], strict_json(folder / (case + "_rx.json"))):
            errors.append("RX summary mismatch")
        if not same(summary["verifier_summary"].get("frames_good"), 64) or summary["verifier_summary"]["status"] != "PASS":
            errors.append("invalid data in control fixture")
    controls = {"mask_one": "0x000F0180", "mask_all": "0x000FFF80", "wrong_epoch": "0x000E0080",
                "fraction": 983168.5, "padded_wrong": "000983424", "invalid_width": "0x1000F0080"}
    if case in controls:
        if not same(summary["safe_stop_records"][0].get("readback"), {"ctrl_readback": controls[case]}):
            errors.append("raw CTRL not retained")
        if flag is not False or not summary["safe_stop_records"] or summary["safe_stop_records"][0]["ok"] is not False:
            errors.append("invalid CTRL accepted")
    if case in ("start_blocked", "monitor_blocked"):
        if case == "monitor_blocked" and "monitor" not in names:
            errors.append("monitor not exercised")
        if case == "start_blocked" and stops and "start_return" in names and names.index("start_return") < names.index("stop"):
            errors.append("stop waited for blocked start")
        if not stops or stops[0]["elapsed"] > 1.8:
            errors.append("stop not initiated in time")
        if not any(case.split("_")[0] in str(s).lower() for s in
                   summary["abort_reasons"] + summary["failed_checks"]):
            errors.append("blocked callback not diagnosed")
    if case == "broken_json":
        raw = folder / (case + "_rx.json")
        if not raw.exists() or raw.read_bytes() != b'{"status":':
            errors.append("malformed input not retained")
        if not any(any(k in str(s).lower() for k in ("json", "parse", "decode")) for s in
                   summary["abort_reasons"] + summary["failed_checks"]):
            errors.append("malformed JSON not diagnosed")
    return errors


def evaluate(run, case):
    folder = run / case
    job = strict_json(folder / "job.json")
    errors = []
    if type(job["rc"]) is not int or job["leftover_group"] is not False or job["timeout"] is not False:
        errors.append("outer watchdog or leftover process")
    try:
        errors += (sync_errors if case in SYNC else control_errors)(folder, case, job)
    except (TypeError, OSError, ValueError, KeyError, IndexError, AttributeError) as exc:
        errors.append(f"invalid evidence: {exc}")
    hashes = {p.name: digest(p) for p in folder.iterdir() if p.is_file() and not p.is_symlink()}
    return dict(case=case, matched=not errors, errors=errors, hashes=hashes)


def execute():
    run = new_run("guard")
    report = dict(scope=SCOPE, run=str(run), status="RUNNING", started=now(), release=False, cases=[])
    dest = run / "result.json"
    save(dest, report)
    try:
        freeze(run, {k: ROOT / k for k in SOURCES})
        prepare(run)
        report["artifacts"] = {k: digest(run / k) for k in ("helper", "verifier", "strict", "compile.json")}
        for case in CASES:
            launch(run, case)
            report["cases"].append(evaluate(run, case))
            save(dest, report)
        report["failed"] = [r["case"] for r in report["cases"] if not r["matched"]]
        report["status"] = "FAIL" if report["failed"] else "OFFLINE_PASS"
    except (OSError, ValueError, sp.SubprocessError, KeyboardInterrupt) as exc:
        report.update(status="ERROR", error=repr(exc))
    report["ended"] = now()
    save(dest, report)
    return {k: v for k, v in report.items() if k != "cases"} | {
        "total": len(report["cases"]), "issues": {r["case"]: r["errors"] for r in report["cases"]
                                                 if not r["matched"]}}


def gate(build=BUILD, root=ROOT):
    paths = list(build.glob("cx-d0-guard-*"))
    if not paths:
        return dict(run=None, blockers=["missing guard-test"])
    # Use creation label, so editing an older report cannot make it current.
    run = max(paths, key=lambda p: (p.name.rsplit("-", 1)[0], p.stat().st_mtime_ns))
    record = strict_json(run / "result.json")
    errors = []
    if (record["scope"] != SCOPE or record["release"] is not False or record["run"] != str(run)
            or record["status"] != "OFFLINE_PASS" or record.get("failed") != []):
        errors.append(f"guard-test {record['status']} {record.get('failed', [])}")
    manifest = strict_json(run / "inputs.json")
    if digest(run / "source_snapshot.json") != manifest["snapshot_sha256"]:
        errors.append("guard snapshot changed")
    for key in SOURCES + CHECKERS:
        sha = manifest["raw_sha256"][key]
        if sha != digest(root / key) or sha != digest(run / "source" / key):
            errors.append("stale guard-test " + key)
    if record["status"] in ("RUNNING", "ERROR"):
        return dict(run=str(run), observed=record["status"], blockers=errors, passed=0, required=len(CASES))
    for key in ("helper", "verifier", "strict", "compile.json"):
        if record.get("artifacts", {}).get(key) != digest(run / key):
            errors.append("changed guard artifact " + key)
    if [r["case"] for r in record["cases"]] != list(CASES):
        errors.append("incomplete guard-test")
    else:
        for key, row in zip(CASES, record["cases"]):
            actual = evaluate(run, key)
            if not same(row, actual) or (not actual["matched"] and key not in record.get("failed", [])):
                errors.append("guard evidence mismatch " + key)
    return dict(run=str(run), observed=record["status"], blockers=errors,
                passed=sum(r["matched"] is True for r in record["cases"]), required=len(CASES))
