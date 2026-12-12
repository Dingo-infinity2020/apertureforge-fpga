#!/usr/bin/env python3
"""Stage A0 Complete Offline Positive & Negative Verification Suite.

Covers:
1. All 5 independent review counterexamples from cx-review-r4-r5-20261212-01/review.zh-CN.md
2. Every single row in docs/kids-continuous-milestones.zh-CN.md §3 A0 table:
   - Normal 8-ch, legal uint32 seq wrap, arbitrary DMA chunk splitting
   - RF0 only, same-timestamp duplicate RF + missing RF, wrong board (stream_id), wrong chan_offset
   - Continuous seq with frozen sample_idx, jumped sample_idx, 1-step channel skew, mixed cfg_epoch
   - Trailing truncated frame, bad header format, mid-packet FIFO-full drop (resync without splicing),
     seq jump, mid-stream reset/restart
   - All-zero payload, frozen payload, swapped known tones / wrong pattern (content fails, transport reported separately)
   - Throttled rate, early EOF, insufficient monotonic duration, unreadable hardware counters (never defaulted to 0)
3. Subprocess exit-code check (0 on PASS, non-zero on FAIL/UNVERIFIED).

Outputs machine-readable JSON report to reports/kids-continuous-a0-verifier-20261212-01.json.
"""
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import host_r5_pcie_tod_rx as rx  # noqa: E402
from icd_v12_codec import (  # noqa: E402
    ArrayTodExpectation,
    FMT_INT16_IQ,
    FMT_INT32_IQ,
    HDR_STRUCT,
    PKT_TYPE_TEST,
)


def make_payload(rf_ch: int, step: int, *, zero: bool = False, frozen: bool = False, swap_rf0_rf1: bool = False) -> bytes:
    iq = np.zeros((1000, 2), dtype="<i4")
    if zero:
        return iq.tobytes()
    tag_ch = (1 - rf_ch) if (swap_rf0_rf1 and rf_ch in (0, 1)) else rf_ch
    val_step = 0 if frozen else step
    bin_idx = 100 + tag_ch * 10
    iq[bin_idx, 0] = 50000 + val_step * 13 + tag_ch * 100
    iq[bin_idx, 1] = -25000 - val_step * 7
    return iq.tobytes()


def tone_signature_validator(rf_ch: int, sample_idx: int, payload_mv: memoryview) -> Optional[str]:
    iq = np.frombuffer(payload_mv, dtype="<i4").reshape(1000, 2)
    expected_bin = 100 + rf_ch * 10
    peak_bin = int(np.argmax(np.abs(iq[:, 0]) + np.abs(iq[:, 1])))
    if peak_bin != expected_bin:
        return f"expected_peak_bin={expected_bin},got={peak_bin}"
    return None


def build_valid_8ch_frames(
    n_steps: int = 32,
    *,
    seq_start: int = 0xFFFFFFFC,
    cfg_epoch: int = 1,
    zero_payload: bool = False,
    frozen_payload: bool = False,
    swap_rf0_rf1: bool = False,
) -> List[bytes]:
    frames = []
    seq = seq_start & 0xFFFFFFFF
    for step in range(n_steps):
        for ch in range(8):
            hdr = HDR_STRUCT.pack(
                0,
                0x0403,
                seq,
                step,
                cfg_epoch,
                ch * 1000,
                1000,
                1,
                FMT_INT32_IQ,
                ch,
                1000,
            )
            seq = (seq + 1) & 0xFFFFFFFF
            frames.append(
                hdr
                + make_payload(
                    ch,
                    step,
                    zero=zero_payload,
                    frozen=frozen_payload,
                    swap_rf0_rf1=swap_rf0_rf1,
                )
            )
    return frames


def split_arbitrary_chunks(raw: bytes, pattern=(17, 113, 4096, 13000, 8032, 333, 25000)) -> List[bytes]:
    chunks = []
    pos = 0
    i = 0
    while pos < len(raw):
        sz = pattern[i % len(pattern)]
        chunks.append(raw[pos : pos + sz])
        pos += sz
        i += 1
    return chunks


def run_review_counterexamples() -> List[Dict[str, Any]]:
    results = []
    expected_map = {
        "control": "PASS",
        "bad timestamp": "FAIL",
        "wrong board": "FAIL",
        "RF0 only": "FAIL",
        "bad seq": "FAIL",
    }
    for case in ("control", "bad timestamp", "wrong board", "RF0 only", "bad seq"):
        frames = []
        for t in range(128):
            for c in range(16):
                sid, seq, sidx = c // 8, t * 8 + c % 8, t
                if case == "bad timestamp":
                    sidx = 0
                if case == "wrong board":
                    sid = 1 - sid
                if case == "RF0 only":
                    if c:
                        continue
                    seq = t
                if case == "bad seq" and t == 50 and c == 0:
                    seq = 1
                frames.append(HDR_STRUCT.pack(sid, 3, seq, sidx, 1, c * 1000, 1000, 1, 2, c, 0) + bytes(8000))
        o = rx.analyze_buffer(b"".join(frames), 0.0128, mode="dual_board_offline")
        passed_check = o["status"] == expected_map[case]
        results.append(
            {
                "case": f"review_counterexample:{case}",
                "expected_status": expected_map[case],
                "actual_status": o["status"],
                "check_passed": passed_check,
                "active_rf_mask": o["active_rf_mask"],
                "rate_pps": o["rate_pps"],
                "failure_reasons": o["failure_reasons"],
                "first_anomaly": o["first_anomaly"],
            }
        )
    return results


def run_a0_matrix() -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []

    def record(name: str, expected_status: str, res: Dict[str, Any], extra_check: Optional[Callable[[Dict[str, Any]], bool]] = None):
        ok = res["status"] == expected_status
        if extra_check is not None:
            ok = ok and bool(extra_check(res))
        cases.append(
            {
                "case": name,
                "expected_status": expected_status,
                "actual_status": res["status"],
                "exit_code_sim": 0 if res["status"] == "PASS" else 1,
                "check_passed": ok,
                "transport_status": res["pillars"]["transport"]["status"],
                "sync_status": res["pillars"]["sync_and_mapping"]["status"],
                "content_status": res["pillars"]["content"]["status"],
                "hw_counters_status": res["pillars"]["hw_counters"]["status"],
                "failure_reasons": res["failure_reasons"],
                "first_anomaly": res["first_anomaly"],
            }
        )

    f_ok = build_valid_8ch_frames(n_steps=32, seq_start=0xFFFFFFFC)
    exp_ok = ArrayTodExpectation.single_board_a(
        expected_cfg_epoch=1,
        expected_total_frames=len(f_ok),
        content_mode="pattern",
        pattern_validator=tone_signature_validator,
    )
    res1 = rx.analyze_chunks(
        split_arbitrary_chunks(b"".join(f_ok)),
        expectation=exp_ok,
        elapsed_s=len(f_ok) / 80000.0,
        hw_counters={"fpga_fifo_drops": 0, "nic_crc_errors": 0},
        require_hw_counters=True,
    )
    record("01_valid_8ch_seq_wrap_arbitrary_chunks", "PASS", res1, lambda r: r["complete_timestamps"] == 32 and r["seq_gaps_b0"] == 0)

    f_rf0 = [
        HDR_STRUCT.pack(0, 0x0403, t, t, 1, 0, 1000, 1, FMT_INT32_IQ, 0, 1000) + make_payload(0, t)
        for t in range(32)
    ]
    res2 = rx.analyze_buffer(b"".join(f_rf0), len(f_rf0) / 80000.0, check_rate=False)
    record("02_rf0_only_missing_channels", "FAIL", res2, lambda r: r["active_rf_mask"] == "0x0001")

    f_dup = []
    seq = 0
    for t in range(16):
        chs = [0, 1, 2, 3, 4, 2, 6, 7] if t == 7 else list(range(8))
        for ch in chs:
            f_dup.append(HDR_STRUCT.pack(0, 0x0403, seq, t, 1, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res3 = rx.analyze_buffer(b"".join(f_dup), len(f_dup) / 80000.0)
    record("03_same_ts_dup_rf_missing_other", "FAIL", res3, lambda r: r["first_anomaly"] is not None and r["first_anomaly"]["sample_idx"] == 7)

    f_wb = []
    seq = 0
    for t in range(16):
        for ch in range(8):
            f_wb.append(HDR_STRUCT.pack(1, 0x0403, seq, t, 1, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res4 = rx.analyze_buffer(b"".join(f_wb), len(f_wb) / 80000.0)
    record("04_wrong_stream_id_board", "FAIL", res4)

    f_off = []
    seq = 0
    for t in range(16):
        for ch in range(8):
            coff = ch * 1000 + (1 if (t == 4 and ch == 3) else 0)
            f_off.append(HDR_STRUCT.pack(0, 0x0403, seq, t, 1, coff, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res5 = rx.analyze_buffer(b"".join(f_off), len(f_off) / 80000.0)
    record("05_wrong_chan_offset", "FAIL", res5, lambda r: r["first_anomaly"]["reason"] == "chan_offset_mismatch")

    f_frz_ts = []
    seq = 0
    for t in range(16):
        for ch in range(8):
            f_frz_ts.append(HDR_STRUCT.pack(0, 0x0403, seq, 0, 1, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res6 = rx.analyze_buffer(b"".join(f_frz_ts), len(f_frz_ts) / 80000.0)
    record("06_frozen_timestamp_continuous_seq", "FAIL", res6, lambda r: r["pillars"]["transport"]["status"] == "PASS" and r["pillars"]["sync_and_mapping"]["status"] == "FAIL")

    f_jmp_ts = []
    seq = 0
    for t in range(16):
        sidx = t if t < 5 else t + 2
        for ch in range(8):
            f_jmp_ts.append(HDR_STRUCT.pack(0, 0x0403, seq, sidx, 1, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res7 = rx.analyze_buffer(b"".join(f_jmp_ts), len(f_jmp_ts) / 80000.0)
    record("07_jumped_timestamp_continuous_seq", "FAIL", res7, lambda r: r["first_anomaly"]["reason"] == "timestamp_jump")

    f_skew = []
    seq = 0
    for t in range(16):
        for ch in range(8):
            sidx = (t + 1) if ch == 7 else t
            f_skew.append(HDR_STRUCT.pack(0, 0x0403, seq, sidx, 1, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res8 = rx.analyze_buffer(b"".join(f_skew), len(f_skew) / 80000.0)
    record("08_channel_skewed_by_1_step", "FAIL", res8, lambda r: r["incomplete_timestamps"] >= 2)

    f_ep = []
    seq = 0
    for t in range(16):
        for ch in range(8):
            ep = 1 if t < 8 else 2
            f_ep.append(HDR_STRUCT.pack(0, 0x0403, seq, t, ep, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res9 = rx.analyze_buffer(b"".join(f_ep), len(f_ep) / 80000.0)
    record("09_mixed_cfg_epoch", "FAIL", res9, lambda r: r["first_anomaly"]["reason"] == "cfg_epoch_mismatch")

    raw_trunc_eof = b"".join(f_ok) + f_ok[0][:3000]
    res10 = rx.analyze_buffer(raw_trunc_eof, len(f_ok) / 80000.0, check_rate=False)
    record("10_trailing_truncated_frame", "FAIL", res10, lambda r: r["trailing_truncated_bytes"] == 3000)

    f_badfmt = list(f_ok)
    f_badfmt[12] = HDR_STRUCT.pack(0, 0x0400 | PKT_TYPE_TEST, 12, 1, 1, 4000, 1000, 1, FMT_INT16_IQ, 4, 1000) + bytes(8000)
    res11 = rx.analyze_buffer(b"".join(f_badfmt), len(f_badfmt) / 80000.0, check_rate=False)
    record("11_bad_header_format", "FAIL", res11, lambda r: r["frames_bad"] >= 1)

    f_mid = build_valid_8ch_frames(n_steps=16, seq_start=0)
    raw_mid = b"".join(f_mid[:20]) + f_mid[20][:4096] + b"".join(f_mid[21:])
    res12 = rx.analyze_chunks(split_arbitrary_chunks(raw_mid), expectation=ArrayTodExpectation.single_board_a(check_rate=False))
    record(
        "12_mid_packet_fifo_full_resync_no_splice",
        "FAIL",
        res12,
        lambda r: (
            r["mid_stream_truncated_events"] == 1
            and r["mid_stream_discarded_bytes"] == 4096
            and r["frames_good"] == len(f_mid) - 1
            and r["resync_events"] == 1
        ),
    )

    f_sjump = []
    seq = 0
    for t in range(16):
        for ch in range(8):
            if t == 6 and ch == 0:
                seq += 5
            f_sjump.append(HDR_STRUCT.pack(0, 0x0403, seq, t, 1, ch * 1000, 1000, 1, FMT_INT32_IQ, ch, 1000) + make_payload(ch, t))
            seq += 1
    res13 = rx.analyze_buffer(b"".join(f_sjump), len(f_sjump) / 80000.0)
    record("13_seq_jump", "FAIL", res13, lambda r: r["seq_gaps_b0"] == 1)

    f_rst = build_valid_8ch_frames(n_steps=8, seq_start=100) + build_valid_8ch_frames(n_steps=8, seq_start=0)
    res14 = rx.analyze_buffer(b"".join(f_rst), len(f_rst) / 80000.0)
    record("14_mid_stream_reset_restart", "FAIL", res14, lambda r: r["seq_gaps_b0"] >= 1)

    f_zero = build_valid_8ch_frames(n_steps=16, seq_start=0, zero_payload=True)
    res15 = rx.analyze_buffer(b"".join(f_zero), len(f_zero) / 80000.0, content_mode="nonzero_nonfrozen")
    record(
        "15_all_zero_payload_content_fail_transport_pass",
        "FAIL",
        res15,
        lambda r: r["pillars"]["transport"]["status"] == "PASS" and r["pillars"]["content"]["status"] == "FAIL",
    )

    f_frz_p = build_valid_8ch_frames(n_steps=16, seq_start=0, frozen_payload=True)
    res16 = rx.analyze_buffer(b"".join(f_frz_p), len(f_frz_p) / 80000.0, content_mode="nonzero_nonfrozen")
    record(
        "16_frozen_payload_content_fail_transport_pass",
        "FAIL",
        res16,
        lambda r: r["pillars"]["transport"]["status"] == "PASS" and r["pillars"]["content"]["status"] == "FAIL",
    )

    f_swap = build_valid_8ch_frames(n_steps=16, seq_start=0, swap_rf0_rf1=True)
    res17 = rx.analyze_buffer(
        b"".join(f_swap),
        len(f_swap) / 80000.0,
        content_mode="pattern",
        pattern_validator=tone_signature_validator,
    )
    record(
        "17_swapped_known_tones_content_fail_transport_pass",
        "FAIL",
        res17,
        lambda r: r["pillars"]["transport"]["status"] == "PASS" and r["pillars"]["content"]["status"] == "FAIL",
    )

    res18 = rx.analyze_buffer(b"".join(f_ok), elapsed_s=len(f_ok) / 40000.0, check_rate=True)
    record("18_throttled_rate_40kpps", "FAIL", res18, lambda r: r["pillars"]["transport"]["status"] == "FAIL")

    res19 = rx.analyze_buffer(
        b"".join(f_ok[:64]),
        elapsed_s=64 / 80000.0,
        expected_total_frames=256,
        min_duration_s=1.0,
    )
    record("19_early_eof_and_short_duration", "FAIL", res19)

    res20 = rx.analyze_buffer(
        b"".join(f_ok),
        elapsed_s=len(f_ok) / 80000.0,
        hw_counters={"fpga_fifo_drops": None, "nic_rx_crc_errors": 0},
        require_hw_counters=True,
    )
    record(
        "20_unreadable_hw_counter_unverified",
        "UNVERIFIED",
        res20,
        lambda r: r["pillars"]["hw_counters"]["status"] == "UNVERIFIED",
    )

    return cases


def main() -> int:
    t0 = time.monotonic()
    review_cases = run_review_counterexamples()
    a0_cases = run_a0_matrix()

    proc_ok = subprocess.run(
        [sys.executable, str(REPO / "scripts/host_r5_pcie_tod_rx.py"), "--self-test"],
        capture_output=True,
        text=True,
    )
    proc_r4_guard = subprocess.run(
        [sys.executable, str(REPO / "scripts/t510_r4_live_verify.py")],
        capture_output=True,
        text=True,
    )
    proc_r4_offline = subprocess.run(
        [sys.executable, str(REPO / "scripts/t510_r4_live_verify.py"), "--offline-self-test"],
        capture_output=True,
        text=True,
    )

    cli_checks = [
        {"cmd": "host_r5_pcie_tod_rx.py --self-test", "expected_rc": 0, "actual_rc": proc_ok.returncode, "check_passed": proc_ok.returncode == 0},
        {"cmd": "t510_r4_live_verify.py (no --live-authorized)", "expected_rc": 2, "actual_rc": proc_r4_guard.returncode, "check_passed": proc_r4_guard.returncode == 2},
        {"cmd": "t510_r4_live_verify.py --offline-self-test", "expected_rc": 0, "actual_rc": proc_r4_offline.returncode, "check_passed": proc_r4_offline.returncode == 0},
    ]

    elapsed_s = time.monotonic() - t0
    all_checks = review_cases + a0_cases + cli_checks
    n_pass = sum(1 for c in all_checks if c["check_passed"])
    n_total = len(all_checks)
    overall = "PASS" if n_pass == n_total else "FAIL"

    report = {
        "stage": "A0_OFFLINE_VERIFIER_SUITE",
        "date": "2026-12-12",
        "overall_status": overall,
        "checks_passed": n_pass,
        "checks_total": n_total,
        "elapsed_monotonic_s": round(elapsed_s, 4),
        "review_counterexamples": review_cases,
        "a0_matrix": a0_cases,
        "cli_exit_code_checks": cli_checks,
    }

    out_path = REPO / "reports/kids-continuous-a0-verifier-20261212-01.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n")

    print(f"A0_VERIFIER_SUITE {overall}: {n_pass}/{n_total} checks passed in {elapsed_s:.3f}s")
    for c in review_cases:
        mark = "OK" if c["check_passed"] else "FAIL"
        print(f"  [{mark}] {c['case']:42s} exp={c['expected_status']:10s} got={c['actual_status']:10s} reasons={c['failure_reasons'][:2]}")
    for c in a0_cases:
        mark = "OK" if c["check_passed"] else "FAIL"
        print(f"  [{mark}] {c['case']:48s} exp={c['expected_status']:10s} got={c['actual_status']:10s} T={c['transport_status']} S={c['sync_status']} C={c['content_status']} HW={c['hw_counters_status']}")
    for c in cli_checks:
        mark = "OK" if c["check_passed"] else "FAIL"
        print(f"  [{mark}] CLI {c['cmd']} rc={c['actual_rc']} (exp {c['expected_rc']})")
    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
