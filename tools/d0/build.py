"""Prepare reviewed Vivado inputs. Never launch Vivado or update a previous run."""
from pathlib import Path
import math
import os
import re

from .common import BUILD, ROOT, digest, freeze, new_run, save, strict_json

VIVADO = Path("/opt/amd/vivado-2025.1/2025.1/Vivado/bin/vivado")
PS = "tcl/T510_zynqmp_config.tcl"
PS_SHA = "b4adedd21e04834f04ed76303ff1be77bb634908d89e415494b7cf6e82523703"
VENDOR = BUILD / "cx-t510-r4-lp-20261214-02/source" / PS
# Pin the input grammar. Re-review dependencies on Tcl changes, never eval Tcl here.
TARGETS = {
    "t510-r4": ("t510_r4_lp_build", "d9fc7e7ae4a2663c01f946345559a80df79e7410ed6d6264183d92e932a1b7db",
                "t510_r4", "T510_R4_CANDIDATE_READY"),
    "t510-b1": ("t510_b1_build", "c19ba415d8d1dc9bcf1ef5e20b8cad67f2bc0653ae06ce603980b810ff4d274d",
                "t510_b1", "T510_B1_CANDIDATE_READY"),
    "ku5p-r5-b1": ("board_r5_array_tod_build", "05d4597b46af00ce2f4b5b720c9c47f62015c690aa884ad94cd76acddbaa611f",
                   "af_board_r5_array_tod", "AF_R5_ARRAY_TOD_CANDIDATE_READY")
}
ROMS = ["ddc_fast32_490khz", "ddc_win300", "nco_lut1024", "tw1024", "tw128", "tw2048",
        *(f"res_cfg_lane{i}" for i in range(8)), *(f"pfb_tap{i}" for i in range(4))]


def inputs(target, source=ROOT, vendor=None):
    script, sha, _, _ = TARGETS[target]
    entry = f"tcl/{script}.tcl"
    if digest(source / entry) != sha:
        raise ValueError(f"review changed Tcl dependencies: {entry}")
    text = (source / entry).read_text()
    names = re.search(r"foreach name \{([\w ]+)\}", text)[1].split()
    paths = [entry, *(f"rtl/{name}.sv" for name in names)]
    for folder, name in re.findall(r"\[file join \$source (\w+) ([\w.]+)\]", text):
        paths.append(f"{folder}/{name}")
    if target.startswith("t510"):
        paths.extend(f"rtl/r3_rom/{name}.mem" for name in ROMS)
        if PS not in paths:
            raise ValueError("missing PS Tcl reference")
    result = {name: source / name for name in paths}
    if vendor and PS in result:
        result[PS] = Path(vendor)
    return result


def validate(files):
    issues = []
    for name, file in files.items():
        if not file.is_file() or file.is_symlink() or not file.stat().st_size:
            issues.append(f"missing/empty/linked: {name}")
            continue
        if name == PS and digest(file) != PS_SHA:
            issues.append("PS Tcl hash mismatch")
        if name.endswith((".sv", ".v")):
            text = file.read_text()
            if re.search(r'^\s*' + chr(96) + r'include\b', text, re.M):
                issues.append(f"review new include: {name}")
            for mem in re.findall(r'"/?([\w.-]+\.mem)"', text):
                if "rtl/r3_rom/" + mem not in files:
                    issues.append(f"unlisted ROM {mem} in {name}")
    return issues


def prepare(target):
    files = inputs(target, vendor=VENDOR)
    issues = validate(files)
    if not VIVADO.is_file() or not os.access(VIVADO, os.X_OK):
        issues.append("Vivado 2025.1 executable missing")
    if issues:
        return dict(status="BLOCKED", reasons=issues)
    run = new_run("prepare-" + target)
    frozen = freeze(run, files)
    copies = inputs(target, run / "source")
    if validate(copies) or any(digest(files[k]) != frozen["raw_sha256"][k] for k in files):
        raise ValueError("input changed during freeze")
    entry = "tcl/" + TARGETS[target][0] + ".tcl"
    args = [str(VIVADO), "-mode", "batch", "-nojournal", "-log", "build.log", "-source",
            str(run / "source" / entry), "-tclargs", str(run)]
    if target == "ku5p-r5-b1":
        args.append("1")  # ENABLE_FAST_IQ
    report = dict(status="PREPARED", target=target, workdir=str(run),
                  inputs=len(files), argv=args, vivado="NOT RUN", permission_granted=False)
    save(run / "plan.json", report)
    return report


def inspect(target, run):
    """Check existing evidence, never infer a board or timing sign-off."""
    _, _, top, marker = TARGETS[target]
    files = inputs(target, run / "source")
    problems = validate(files)
    manifest = run / "inputs.json"
    if manifest.exists():
        prior = strict_json(manifest)["raw_sha256"]
        if digest(run / "source_snapshot.json") != strict_json(manifest)["snapshot_sha256"]:
            problems.append("snapshot changed")
    else:
        prior = strict_json(run / "source_snapshot.json")["source_sha256"]
    missing = sorted(set(files) - set(prior))
    if missing:
        problems.append(f"{len(missing)} inputs missing from original hashes")
    for name, path in files.items():
        if path.is_file() and name in prior and digest(path) != prior[name]:
            problems.append(f"hash mismatch: {name}")
    log = (run / "build.log").read_text(errors="replace") if (run / "build.log").is_file() else ""
    if marker not in log.splitlines() or "# Vivado v2025.1 " not in log or re.search("^ERROR:", log, re.M):
        problems.append("missing terminal marker/version or log error")
    if target == "ku5p-r5-b1" and not re.search(r"^# Command line .* -tclargs .+ 1\s*$", log, re.M):
        problems.append("ENABLE_FAST_IQ not confirmed")
    reports = run / "reports"
    artifacts = [run / (top + ".bit"), run / (top + (".ltx" if target.startswith("ku5p") else ".xsa")),
                 *(reports / (k + ".rpt") for k in ("timing", "drc", "cdc", "power", "utilization", "clocks", "io"))]
    hashes = {}
    for path in artifacts:
        if path.is_file() and path.stat().st_size:
            hashes[str(path.relative_to(run))] = digest(path)
        else:
            problems.append("missing artifact: " + path.name)
    timing = (reports / "timing.rpt").read_text(errors="replace") if "reports/timing.rpt" in hashes else ""
    drc = (reports / "drc.rpt").read_text(errors="replace") if "reports/drc.rpt" in hashes else ""
    if "Design State : Fully Routed" not in drc or "REPORT SUMMARY" not in drc or re.search(
            r"\|\s*(Error|Critical Warning)\s*\|", drc, re.I):
        problems.append("DRC missing, not routed or severe finding")
    slack = {}
    row = re.search(r"WNS\(ns\)[^\n]+WHS\(ns\)[^\n]+WPWS\(ns\)[^\n]*\n[ -]+\n([^\n]+)", timing)
    if row:
        cols = row[1].split()
        if len(cols) == 12:
            slack = {name: float(cols[i]) for i, name in [(0, "WNS"), (4, "WHS"), (8, "WPWS")]}
            if any(int(cols[i]) for i in (2, 6, 10)):
                problems.append("failing endpoints")
    if not slack or not all(math.isfinite(v) and v >= 0 for v in slack.values()):
        problems.append("negative or unknown slack")
    return dict(status="BLOCKED" if problems else "EVIDENCE_ONLY", target=target, run=str(run),
                inputs=len(files), missing_hashes=missing, slack_ns=slack, artifact_sha256=hashes,
                critical_log_lines=len(re.findall("^CRITICAL WARNING:", log, re.M)),
                reasons=problems, requires_review=["CDC", "unconstrained", "warnings", "source provenance"])
