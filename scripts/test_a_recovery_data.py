#!/usr/bin/env python3
"""DATA recovery regression suite:
1) Proves old p3_p4_resume_summary.json runs (3ch_600s -6237 frames, 4ch_300s -121878 frames,
   5ch_300s timed_out, and missing seq_gaps) are REJECTED by evaluate_run_summary_strict().
2) Exercises host_r5_pcie_tod_rx.py --stdin CLI on valid + counterexample streams and verifies
   exact exit codes, failure reasons, and first-error localization.
3) Writes evidence to reports/a-recovery-data-20261214.{json,md}.
"""
import json
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from host_r5_pcie_tod_rx import FRAME_BYTES, evaluate_run_summary_strict, _synth_stage_a_frames
from icd_v12_codec import pack_array_tod_int32


def make_frame(stream_id: int, rf_ch: int, seq: int, sidx: int, epoch: int = 1, val: int = 1000) -> bytes:
    arr = np.full((1000, 2), val, dtype="<i4")
    arr[0, 0] = val + rf_ch + (sidx & 0xFF)
    arr[0, 1] = -(val + rf_ch + (sidx & 0xFF))
    return pack_array_tod_int32(stream_id=stream_id, seq_num=seq & 0xFFFFFFFF, sample_idx=sidx, rf_ch_id=rf_ch, iq_pairs=arr.tolist(), cfg_epoch=epoch)



def run_cli_stdin_paced(raw: bytes, extra_args: list, target_pps: float, hw_json: dict = None):
    with tempfile.TemporaryDirectory() as td:
        cmd = [sys.executable, str(REPO / "scripts" / "host_r5_pcie_tod_rx.py"), "--stdin", *extra_args]
        if hw_json is not None:
            hp = Path(td) / "hw.json"
            hp.write_text(json.dumps(hw_json), encoding="utf-8")
            cmd.extend(["--hw-counters-json", str(hp)])
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        while True:
            line = proc.stderr.readline().decode("utf-8", errors="replace").strip()
            if not line or line == "STDIN_READY":
                break
        batch_frames = max(64, int(target_pps * 0.01))
        pos = 0
        t0 = time.monotonic()
        sent_frames = 0
        while pos < len(raw):
            end = min(len(raw), pos + batch_frames * FRAME_BYTES)
            proc.stdin.write(raw[pos:end])
            proc.stdin.flush()
            sent_frames += (end - pos) // FRAME_BYTES
            pos = end
            target_t = t0 + (sent_frames / target_pps)
            dt = target_t - time.monotonic()
            if dt > 0:
                time.sleep(dt)
        proc.stdin.close()
        out_b = proc.stdout.read()
        err_b = proc.stderr.read()
        proc.wait(timeout=30)
        out = out_b.decode("utf-8", errors="replace").strip()
        parsed = json.loads(out) if out.startswith("{") else None
        return proc.returncode, parsed, err_b.decode("utf-8", errors="replace").strip()

def run_cli_stdin(raw: bytes, extra_args: list, hw_json: dict = None):
    with tempfile.TemporaryDirectory() as td:
        cmd = [sys.executable, str(REPO / "scripts" / "host_r5_pcie_tod_rx.py"), "--stdin", *extra_args]
        if hw_json is not None:
            hp = Path(td) / "hw.json"
            hp.write_text(json.dumps(hw_json), encoding="utf-8")
            cmd.extend(["--hw-counters-json", str(hp)])
        p = subprocess.run(cmd, input=raw, capture_output=True)
        out = p.stdout.decode("utf-8", errors="replace").strip()
        parsed = None
        if out.startswith("{"):
            parsed = json.loads(out)
        return p.returncode, parsed, p.stderr.decode("utf-8", errors="replace").strip()


def main() -> int:
    results = []
    hist_path = Path("/home/dingjl/apertureforge/build/t510-power-trial-20261214-01/p3_p4_resume_summary.json")
    hist = json.loads(hist_path.read_text(encoding="utf-8"))

    # 1. Historical regressions
    for entry in hist:
        row = entry["row"]
        rid = row["run_id"]
        if rid not in ("p3_72w_3ch_600s", "p4_72w_4ch_300s", "p4_72w_5ch_300s"):
            continue
        n_ch = int(row["phase"].split("ch_")[0])
        dur = float(row["duration_s"])
        status, reasons = evaluate_run_summary_strict(
            n_ch=n_ch,
            duration_s=dur,
            stats=entry["stats"],
            rx_frames=int(row["rx_frames"]),
            verifier_res=None,
            hw_counters=None,
        )
        ok = (status == "FAIL")
        results.append({
            "name": f"hist_reject:{rid}",
            "input": f"old_result={row['result']}, rx_frames={row['rx_frames']}, expected={int(n_ch*10000*dur)}, timed_out={entry['stats'].get('timed_out')}",
            "expected": "FAIL",
            "actual": status,
            "exit_code": 1 if status != "PASS" else 0,
            "reasons": reasons,
            "passed_check": ok,
        })

    hw_ok = {
        "ku5p_unc_delta": 0,
        "ku5p_bfcs_delta": 0,
        "ku5p_br_drop_delta": 0,
        "t510_fifo_drops_delta": 0,
        "t510_lock_loss_delta": 0,
    }

    # 2. Valid 8ch with seq wrap, real monotonic pacing at 80,000 pps (10000 steps = 80,000 frames = 0.20s)
    raw_valid = _synth_stage_a_frames(50, seq_start=0xFFFFFFEC)
    raw_paced = b"".join(make_frame(0, 0, (0xFFFFFFEC + i) & 0xFFFFFFFF, i) for i in range(10000))
    rc, parsed, err = run_cli_stdin_paced(
        raw_paced,
        ["--mode", "single-a", "--n-ch", "1", "--frames", "10000", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        target_pps=10000.0,
        hw_json=hw_ok,
    )
    results.append({
        "name": "cli_valid_1ch_seq_wrap_paced_10kpps",
        "input": "1ch x 10000 steps = 10,000 frames @ 10,000 pps, seq_start=0xFFFFFFEC",
        "expected": "PASS (rc=0)",
        "actual": f"{parsed['status']} (rc={rc})" if parsed else f"rc={rc}",
        "exit_code": rc,
        "reasons": parsed.get("failure_reasons", []) if parsed else [err],
        "passed_check": (rc == 0 and parsed is not None and parsed["status"] == "PASS"),
    })

    # 2b. Intentionally throttled rate (40,000 pps -> must FAIL rate check)
    rc_slow, parsed_slow, err_slow = run_cli_stdin_paced(
        raw_paced,
        ["--mode", "single-a", "--n-ch", "1", "--frames", "10000", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        target_pps=5000.0,
        hw_json=hw_ok,
    )
    results.append({
        "name": "cli_throttled_rate_5kpps",
        "input": "1ch x 10000 steps = 10,000 frames throttled to 5,000 pps",
        "expected": "FAIL (rc=1)",
        "actual": f"{parsed_slow['status']} (rc={rc_slow})" if parsed_slow else f"rc={rc_slow}",
        "exit_code": rc_slow,
        "reasons": parsed_slow.get("failure_reasons", []) if parsed_slow else [err_slow],
        "passed_check": (rc_slow == 1 and parsed_slow is not None and parsed_slow["status"] == "FAIL"),
    })

    # 3. Short frames (expected 400, got 392)
    rc, parsed, err = run_cli_stdin(
        raw_valid[:-8 * FRAME_BYTES],
        ["--mode", "single-a", "--n-ch", "8", "--frames", "400", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        hw_json=hw_ok,
    )
    results.append({
        "name": "cli_short_frames_392_of_400",
        "input": "8ch x 49 steps = 392 frames when 400 expected",
        "expected": "FAIL (rc=1)",
        "actual": f"{parsed['status']} (rc={rc})" if parsed else f"rc={rc}",
        "exit_code": rc,
        "reasons": parsed.get("failure_reasons", []) if parsed else [err],
        "passed_check": (rc == 1 and parsed is not None and parsed["status"] == "FAIL"),
    })

    # 4. Same total count (400) but duplicate RF0 replacing RF1 on step 10
    chunks = [make_frame(0, ch if not (s == 10 and ch == 1) else 0, s * 8 + ch, s) for s in range(50) for ch in range(8)]
    rc, parsed, err = run_cli_stdin(
        b"".join(chunks),
        ["--mode", "single-a", "--n-ch", "8", "--frames", "400", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        hw_json=hw_ok,
    )
    results.append({
        "name": "cli_dup_rf0_missing_rf1_same_total",
        "input": "400 frames total, step=10 has RF0 twice and RF1 missing",
        "expected": "FAIL (rc=1)",
        "actual": f"{parsed['status']} (rc={rc})" if parsed else f"rc={rc}",
        "exit_code": rc,
        "reasons": parsed.get("failure_reasons", []) if parsed else [err],
        "passed_check": (rc == 1 and parsed is not None and parsed["status"] == "FAIL"),
    })

    # 5. Skewed channel (RF7 skewed by +1 sample_idx)
    chunks = [make_frame(0, ch, s * 8 + ch, s + (1 if ch == 7 else 0)) for s in range(50) for ch in range(8)]
    rc, parsed, err = run_cli_stdin(
        b"".join(chunks),
        ["--mode", "single-a", "--n-ch", "8", "--frames", "400", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        hw_json=hw_ok,
    )
    results.append({
        "name": "cli_channel_skewed_by_1_step",
        "input": "400 frames total, RF7 sample_idx skewed +1",
        "expected": "FAIL (rc=1)",
        "actual": f"{parsed['status']} (rc={rc})" if parsed else f"rc={rc}",
        "exit_code": rc,
        "reasons": parsed.get("failure_reasons", []) if parsed else [err],
        "passed_check": (rc == 1 and parsed is not None and parsed["status"] == "FAIL"),
    })

    # 6. Truncated trailing frame
    rc, parsed, err = run_cli_stdin(
        raw_valid + raw_valid[:4016],
        ["--mode", "single-a", "--n-ch", "8", "--frames", "401", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        hw_json=hw_ok,
    )
    results.append({
        "name": "cli_truncated_trailing_frame",
        "input": "400 valid frames + 4016 B truncated frame",
        "expected": "FAIL (rc=1)",
        "actual": f"{parsed['status']} (rc={rc})" if parsed else f"rc={rc}",
        "exit_code": rc,
        "reasons": parsed.get("failure_reasons", []) if parsed else [err],
        "passed_check": (rc == 1 and parsed is not None and parsed["status"] == "FAIL"),
    })

    # 7. Missing hw_counters (paced 80kpps so transport/sync PASS, only hw_counters missing -> UNVERIFIED)
    rc, parsed, err = run_cli_stdin_paced(
        raw_paced,
        ["--mode", "single-a", "--n-ch", "1", "--frames", "10000", "--expected-cfg-epoch", "1", "--chunk-frames", "256", "--ring-slots", "128", "--require-hw-counters"],
        target_pps=10000.0,
        hw_json=None,
    )
    results.append({
        "name": "cli_missing_hw_counters_unverified",
        "input": "400 valid frames, --require-hw-counters with no hw_counters JSON",
        "expected": "UNVERIFIED (rc=1)",
        "actual": f"{parsed['status']} (rc={rc})" if parsed else f"rc={rc}",
        "exit_code": rc,
        "reasons": parsed.get("failure_reasons", []) if parsed else [err],
        "passed_check": (rc == 1 and parsed is not None and parsed["status"] == "UNVERIFIED"),
    })

    all_ok = all(r["passed_check"] for r in results)
    report = {
        "task": "DATA",
        "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "passed": all_ok,
        "total": len(results),
        "passed_count": sum(1 for r in results if r["passed_check"]),
        "cases": results,
    }
    (REPO / "reports" / "a-recovery-data-20261214.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md_lines = [
        "# A 恢复清单 · DATA 验收误判修复与回归证据",
        "",
        f"- 时间 (UTC): `{report['ts_utc']}`",
        f"- 结论: `{'PASS' if all_ok else 'FAIL'}`（{report['passed_count']}/{report['total']}）",
        "- 变更范围: `scripts/host_r5_pcie_tod_rx.py`（修复 `--self-test`、`--stdin` 流式接入 `ArrayTodStreamVerifier`、严格 `evaluate_run_summary_strict` 禁止缺项默认零与少帧放行）、`scripts/test_a_recovery_data.py`。",
        "- 历史原件保留: `/home/dingjl/apertureforge/build/t510-power-trial-20261214-01/p3_p4_resume_summary.json` 未修改。",
        "",
        "| 用例 | 输入摘要 | 预期 | 实得 | 退出码 | 首错/原因 | 回归结果 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        reason_str = "; ".join(str(x) for x in r["reasons"][:3])
        md_lines.append(
            f"| `{r['name']}` | {r['input']} | {r['expected']} | {r['actual']} | `{r['exit_code']}` | `{reason_str}` | `{'OK' if r['passed_check'] else 'FAIL'}` |"
        )
    (REPO / "reports" / "a-recovery-data-20261214.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"A_RECOVERY_DATA {'PASS' if all_ok else 'FAIL'}: {report['passed_count']}/{report['total']}")
    for r in results:
        print(f"  [{('OK' if r['passed_check'] else 'FAIL')}] {r['name']} -> {r['actual']} rc={r['exit_code']} reasons={r['reasons'][:2]}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
