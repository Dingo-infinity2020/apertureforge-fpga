"""Read-only project status. Separate host state, test record and recovery checklist."""
from .common import BUILD, ROOT, digest, git, now, strict_json
from .host import doctor
from . import suite, stop_probe, guard
from .replay import matches
from .vectors import CASES


def replay_gate(build=BUILD, root=ROOT, channels=4):
    """Never reuse an older success after a failed or interrupted C replay."""
    candidates = sorted(build.glob("cx-d0-replay-*/result.json"),
                        key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in candidates:
        run = path.parent
        data = strict_json(path)
        if data["channels"] != channels or data.get("with_c") is False:
            continue
        source = strict_json(run / "inputs.json")["raw_sha256"]
        if "scripts/af_a0_verify.c" not in source and "with_c" not in data:
            continue
        errors = []
        for key in ("scripts/af_a0_verify.c", "scripts/icd_v12_codec.py", "tools/d0/replay.py",
                    "tools/d0/reference.py", "tools/d0/vectors.py", "tools/d0/supervisor.py"):
            if source.get(key) != digest(root / key) or source[key] != digest(run / "source" / key):
                errors.append("stale replay " + key)
        if data.get("status") != "OFFLINE_PASS" or data.get("failed") != []:
            errors.append(f"replay {data.get('status')} {data.get('failed', [])}")
        rows = data["cases"]
        pairs = {(r["case"], r["implementation"]) for r in rows if r["matched"] is True}
        if len(rows) != len(CASES) * 2 or pairs != {(k, v) for k in CASES for v in ("python", "c")}:
            errors.append("incomplete or mismatched C/Python cases")
        for r in rows:
            key, impl = r["case"], r["implementation"]
            if key not in CASES or impl not in ("c", "python"):
                raise ValueError("unknown replay case")
            folder = run / (key + "-" + impl)
            raw = strict_json(folder / "verifier.stdout")
            job = strict_json(folder / "processes.json")
            if not matches(key, impl, channels, raw, job) or any(
                    r.get("evidence", {}).get(file) != digest(folder / file) for file in
                    ("verifier.stdout", "processes.json", "reader.stderr", "verifier.stderr")):
                errors.append("invalid raw outcome " + folder.name)
        return dict(run=str(run), blockers=errors, observed=data["status"])
    return dict(run=None, blockers=[f"no current {channels}-channel C/Python replay"])


def stop_gate(build=BUILD, root=ROOT):
    paths = list(build.glob("cx-d0-stop-*/result.json"))
    if not paths:
        return dict(run=None, blockers=["missing stop-test"])
    path = max(paths, key=lambda p: p.stat().st_mtime_ns)
    run = path.parent
    record = strict_json(path)
    errors = []
    hashes = strict_json(run / "inputs.json")["raw_sha256"]
    for key in (stop_probe.SOURCE, "tools/d0/stop_probe.py"):
        if hashes.get(key) != digest(root / key) or hashes[key] != digest(run / "source" / key):
            errors.append("stale stop-test " + key)
    rows = record["cases"]
    failed = [row["case"] for row in rows if row["matched"] is not True]
    if ([row["case"] for row in rows] != list(stop_probe.CASES) or failed
            or record["status"] != "OFFLINE_PASS" or record.get("failed") != []):
        errors.append(f"stop-test {record['status']} {failed}")
    else:
        for row in rows:
            key = row["case"]
            raw = strict_json(run / (key + "_summary.json"))
            if (raw.get("status") != "FAIL" or raw["checks"]["safe_stop_executed"] is not row["expected"]
                    or row["expected"] is not (key in ("valid_ctrl", "start_error")
                                               or (key == "second_spawn_error" and bool(row["calls"])))):
                errors.append("stop-test summary mismatch " + key)
    return dict(run=str(run), observed=record["status"], blockers=errors)


def checked(label, call):
    try:
        return call()
    except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError, IndexError) as exc:
        return dict(run=None, blockers=[label + " not verified: " + str(exc)])


def status():
    host = doctor()
    replay = checked("CH4 replay", replay_gate)
    eight = checked("CH8 replay", lambda: replay_gate(channels=8))
    matrix = checked("DMA", suite.gate)
    stop = checked("stop-test", stop_gate)
    guard_result = checked("guard-test", guard.gate)
    reasons = host["blockers"] + matrix["blockers"] + stop["blockers"] + guard_result["blockers"]
    for n, report in ((4, replay), (8, eight)):
        reasons.extend(f"CH{n} {err}" for err in report["blockers"])
    return dict(scope="D0_HOST_AND_A0", checked=now(), commit=git("rev-parse", "HEAD"),
                status="BLOCKED" if reasons else "PREFLIGHT_ONLY", permission_granted=False,
                host=host, replay=replay, replay8=eight, matrix=matrix, stop=stop, guard=guard_result, blockers=reasons,
                hardware_stop="NOT VERIFIED", aio_release=False)
