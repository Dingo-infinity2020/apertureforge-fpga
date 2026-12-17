"""Run the same vectors against frozen Python and candidate C implementations."""
import os
import subprocess
import sys

from .common import ROOT, digest, freeze, new_run, now, save, strict_json
from .evidence import same
from .supervisor import pipe_run
from .vectors import CASES, STEPS, EPOCH


FAILURE = {
    "foreign_board": ("unexpected_stream", "board_rf_mapping", "bad_stream", "frames_bad", "stream_id"),
    "lost": ("incomplete_timestamps", "seq_gaps"),
    "duplicate": ("duplicate_rf_in_ts", "timestamp_dup_rf"),
    "epoch": ("cfg_epoch",), "offset": ("chan_offset",), "sequence": ("seq_gaps",),
    "time_jump": ("timestamp_jump",), "zero": ("zero_payload", "all_zero"),
    "frozen": ("frozen_payload",), "truncated": ("trailing_",), "format": ("bad_header", "frames_bad"),
}


def matches(case, impl, channels, rx, proc):
    positive = case == "valid_wrap"
    exit_codes = {"reader": 0, "verifier": 0 if positive else 1}
    if (not same(proc["rc"], exit_codes) or proc["unreaped"] != []
            or proc["issue"] != (None if positive else "worker_error")
            or proc["status"] != ("EXITED" if positive else "ERROR")
            or rx["status"] != ("PASS" if positive else "FAIL")):
        return False
    if not positive:
        reasons = rx["failure_reasons"]
        return (isinstance(reasons, list) and all(isinstance(v, str) for v in reasons)
                and any(word in v for v in reasons for word in FAILURE[case]))
    frames = channels * STEPS
    result = dict(frames_good=frames, frames_bad=0, complete_timestamps=STEPS,
                  seq_gaps_b0=0, seq_gaps_b1=0, incomplete_timestamps=0,
                  active_rf_mask=hex_mask(channels), expected_rf_mask=hex_mask(channels),
                  failure_reasons=[], first_anomaly=None)
    if impl == "c":
        result.update(total_bytes=8032 * frames, trailing_bytes=0,
                      rf_ch_counts={str(i): STEPS for i in range(channels)})
    else:
        result.update(bytes_received=8032 * frames, trailing_truncated_bytes=0,
                      rf_ch_counts=[STEPS] * channels + [0] * (16 - channels), locked_cfg_epoch=EPOCH)
    return all(k in rx and same(rx[k], v) for k, v in result.items())


def replay(use_c, channels):
    run = new_run("replay")
    paths = ["scripts/icd_v12_codec.py"]
    if use_c:
        paths.append("scripts/af_a0_verify.c")
    report = dict(scope="OFFLINE_ONLY", status="RUNNING", run=str(run), channels=channels, with_c=use_c,
                  cases=[], started=now(), release=False)
    dest = run / "result.json"
    save(dest, report)
    try:
        snapshot = freeze(run, {k: ROOT / k for k in paths})
        report["implementation"] = {k: snapshot["raw_sha256"][k] for k in paths}
        src = run / "source"
        python = [sys.executable, "-B", "-I"]
        frames = channels * STEPS
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        checks = {"python": python + [str(src / "tools/d0/reference.py"),
                                      str(channels), str(frames), str(EPOCH)]}
        if use_c:
            binary = run / "verify"
            cmd = ["gcc", "-O2", "-Wall", "-Wextra", str(src / paths[1]), "-lm", "-o", str(binary)]
            report["compile"] = cmd
            with (run / "compile.log").open("xb") as log:
                subprocess.run(cmd, cwd=run, stdout=log, stderr=log, check=True, timeout=30)
            report["binary_sha256"] = digest(binary)
            checks["c"] = [str(binary), "--stdin", "--n-ch", str(channels),
                           "--expected-cfg-epoch", str(EPOCH), "--frames", str(frames)]
        for case in CASES:
            for impl, cmd in checks.items():
                folder = run / (case + "-" + impl)
                producer = python + [str(src / "tools/d0/vectors.py"), case, str(channels)]
                proc = pipe_run(folder, producer, cmd, timeout=8, env=env)
                expected = "PASS" if case == "valid_wrap" else "FAIL"
                result = {"case": case, "implementation": impl, "expected": expected,
                          "matched": False, "rc": proc["rc"]}
                try:
                    rx = strict_json(folder / "verifier.stdout")
                    result["observed"] = rx["status"]
                    result["first_anomaly"] = rx.get("first_anomaly")
                    result["matched"] = matches(case, impl, channels, rx, proc)
                    result["evidence"] = {file: digest(folder / file)
                                          for file in ("verifier.stdout", "processes.json", "reader.stderr", "verifier.stderr")}
                except (OSError, KeyError, ValueError, TypeError) as exc:
                    result["parse_error"] = str(exc)
                report["cases"].append(result)
                save(dest, report)
        report["failed"] = [r["case"] + "/" + r["implementation"] for r in report["cases"]
                            if not r["matched"]]
        report["status"] = "FAIL" if report["failed"] else "OFFLINE_PASS"
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        report.update(status="ERROR", error=repr(exc))
    report["ended"] = now()
    save(dest, report)
    return {k: v for k, v in report.items() if k != "cases"} | {"tests": len(report["cases"])}


def hex_mask(channels):
    return f"0x{(1 << channels) - 1:04x}"
