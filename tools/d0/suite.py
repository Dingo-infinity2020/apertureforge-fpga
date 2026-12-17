"""Isolate the reviewed Gemini mock suite. No device arguments, no shared outputs."""
import os
import signal
import subprocess
import sys

from .common import ROOT, BUILD, digest, freeze, new_run, now, save, strict_json
from .dma import audit_dma

FIXTURE = "scripts/test_dma_rx_offline.py"
FIXTURE_SHA = "27ed6bde548c9033cd48f063426204c9ac945d125d75fe0b040dcc310346d677"
SOURCES = [FIXTURE, "scripts/af_dma_supervisor.py", "scripts/af_xdma_sync_read.c",
           "scripts/af_xdma_read.c", "scripts/af_a0_verify.c", "scripts/icd_v12_codec.py",
           "scripts/host_r5_pcie_tod_rx.py"]


def isolate(run):
    """Only relocate the two shared paths in the reviewed external copy."""
    fixture = run / "source" / FIXTURE
    if digest(fixture) != FIXTURE_SHA:
        raise ValueError("changed DMA fixture, review paths and mock-only execution before updating pin")
    text = fixture.read_text()
    for old, new in (
        ('Path("/home/dingjl/apertureforge/build/a-recovery-dma-offline-20261214-01")', f"Path({str(run)!r})"),
        ('Path(f"/dev/shm/af_bench_{label}.bin")', 'OUT_BASE / f"af_bench_{label}.bin"'),
    ):
        if text.count(old) != 1:
            raise ValueError("expected exactly one output path")
        text = text.replace(old, new)
    runner = fixture.with_name("d0_isolated_mock.py")
    with runner.open("x") as f:
        f.write(text)
    return runner


def artifacts(run):
    paths = [run / "offline_dma_test_results.json", run / "source/scripts/d0_isolated_mock.py",
             *run.glob("bench_*.json"), *run.glob("supervisor_cases/*.json"),
             *run.glob("supervisor_cases/*.stderr.log"), *run.glob("bin/*")]
    return {str(p.relative_to(run)): digest(p) for p in paths if p.is_file()}


def execute():
    run = new_run("dma")
    report = dict(status="RUNNING", scope="OFFLINE_ONLY", started=now(), run=str(run), release=False)
    dest = run / "result.json"
    save(dest, report)
    try:
        freeze(run, {k: ROOT / k for k in SOURCES})
        runner = isolate(run)
        env = dict(os.environ, TMPDIR=str(run), PYTHONDONTWRITEBYTECODE="1",
                   OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        with (run / "stdout").open("xb") as out, (run / "stderr").open("xb") as err:
            proc = subprocess.Popen([sys.executable, "-B", "-I", str(runner)], cwd=run,
                                    env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                    start_new_session=True)
            try:
                report["rc"] = proc.wait(timeout=150)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=2)
                raise
        report["audit"] = audit_dma(run)
        report["sha256"] = artifacts(run)
        report["status"] = report["audit"]["status"] if report["rc"] == 0 else "FAIL"
    except (ValueError, TypeError, OSError, KeyError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        report.update(status="ERROR", error=repr(exc))
    report["ended"] = now()
    save(dest, report)
    return {k: v for k, v in report.items() if k != "sha256"}


def gate(build=BUILD, root=ROOT):
    candidates = list(build.glob("cx-d0-dma-*/result.json"))
    if not candidates:
        return dict(run=None, blockers=["missing frozen DMA matrix"])
    path = max(candidates, key=lambda p: p.stat().st_mtime_ns)
    run = path.parent
    data = strict_json(path)
    reasons = []
    if data["status"] != "OFFLINE_PASS" or data.get("rc") != 0:
        reasons.append("DMA mock " + data["status"])
    else:
        hashes = strict_json(run / "inputs.json")["raw_sha256"]
        for key in SOURCES + ["tools/d0/suite.py", "tools/d0/dma.py"]:
            if hashes.get(key) != digest(root / key) or hashes[key] != digest(run / "source" / key):
                reasons.append("stale DMA matrix " + key)
        if data["sha256"] != artifacts(run):
            reasons.append("DMA evidence changed")
        audit = audit_dma(run)
        reasons.extend(audit["reasons"])
        if audit != data["audit"]:
            reasons.append("different DMA analysis")
    return dict(run=str(run), observed=data["status"], blockers=reasons,
                aio_risks=data.get("audit", {}).get("aio_risks", []))
