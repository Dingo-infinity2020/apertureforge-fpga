"""Independent audit of Gemini's offline DMA test matrix. Never authorize hardware."""
from .common import strict_json, digest
from .evidence import same

NORMAL = ("c1_sync_normal", "c2_aio_normal", "c5_aio_late_slot", "c6_aio_ooo")
NEGATIVE = ("c3_sync_no_data", "c4_aio_no_data", "c7_aio_short_submit",
            "c8_downstream_stalled", "c9_monitor_disconnect", "c10_stuck_child", "c11_sync_short_read")
CASES = {"sync_normal_pass", "aio_normal_pass", "sync_no_data_timeout", "aio_no_data_timeout",
         "aio_single_slot_late", "aio_out_of_order", "aio_short_submit", "downstream_stalled",
         "monitor_disconnect", "stuck_child_no_exit", "sync_unaligned_short_read"}
PARITY = {"parity_valid_1ch", "parity_valid_4ch", "parity_valid_8ch", "counter_seq_gap",
          "counter_missing_rf", "counter_ts_jump", "counter_cfg_epoch", "counter_zero_payload",
          "counter_frozen_payload"}


def verify_cases(rows, required):
    names = [row["case"] for row in rows]
    return (len(names) == len(set(names)) and set(names) >= required
            and all(row["pass"] is True for row in rows))


def normal(data, rx):
    stats = data["reader_parsed"]["stats"]
    count = int(data["duration_s"] * 10000)
    n = data["n_ch"]
    frames = n * count
    return (type(n) is int and n == 4 and count > 0 and frames == data["expected_frames"]
            and not data["failed_checks"] and data["checks"]
            and all(v is True for v in data["checks"].values()) and not data["abort_reasons"]
            and all(same(data[k]["returncode"], 0) for k in ("reader_term", "verifier_term"))
            and stats["good"] == str(frames) and stats["bytes_written"] == str(frames * 8032)
            and stats["reached_end"] == "1" and stats["stop_reason"] == "target_reached"
            and all(stats[k] == "0" for k in ("timed_out","bad_len","overruns","inflight_at_exit"))
            and rx["status"] == "PASS" and rx["first_anomaly"] is None and not rx["failure_reasons"]
            and same(rx["frames_good"], frames) and same(rx["complete_timestamps"], count)
            and same(rx["total_bytes"], frames * 8032)
            and same(rx["rf_ch_counts"], {str(i): count for i in range(n)})
            and all(same(rx[k], 0) for k in ("frames_bad", "seq_gaps_b0", "seq_gaps_b1",
                "trailing_bytes", "incomplete_timestamps", "duplicate_rf_in_ts", "timestamp_jump_errors",
                "missing_rf_total", "cfg_epoch_mismatches", "bad_chan_offset", "zero_payload_frames",
                "frozen_payload_frames")))


def fault_seen(tag, data):
    stats = data["reader_parsed"]["stats"]
    abort = data["abort_reasons"]
    wall = data["wall_elapsed_s"]
    if tag in ("c3_sync_no_data", "c4_aio_no_data"):
        return stats["stop_reason"] == "upstream_timeout" and 0 < wall < 4.5
    if tag == "c7_aio_short_submit":
        return stats["stop_reason"] == "submit_failed" and int(stats["partial_submits"]) > 0
    if tag == "c8_downstream_stalled":
        return any(a.startswith("supervisor_wall_timeout") for a in abort) and 0 < wall < 4.5
    if tag == "c9_monitor_disconnect":
        return any(r["reason"].startswith("monitor_exception") for r in data["safe_stop_records"]) and 0 < wall < 3
    if tag == "c10_stuck_child":
        return data["reader_term"]["sent_sigkill"] is True and 0 < wall < 6
    if tag == "c11_sync_short_read":
        return int(stats["short_reads"]) > 0
    return False


def audit_dma(folder):
    path = folder / "offline_dma_test_results.json"
    report = strict_json(path)
    reasons = []
    risks = []
    if report["scope"] != "OFFLINE_ONLY" or report["overall_status"] != "PASS":
        reasons.append("overall result not OFFLINE_ONLY PASS")
    for key, required in [("suite_a_parity_and_counterexamples", PARITY),
                          ("suite_c_supervisor_matrix", CASES)]:
        if not verify_cases(report[key], required):
            reasons.append(key + " missing/duplicate/failed " +
                           str([r["case"] for r in report[key] if r.get("pass") is not True]))
    for key, rate in (("c_4ch_40k", 40000), ("c_8ch_80k", 80000)):
        bench = report["suite_b_throughput_benchmark"][key]
        raw = strict_json(folder / ("bench_" + key + ".json"))
        if (raw["status"] != "PASS" or raw["frames_good"] != rate or raw["total_bytes"] != rate * 8032
                or raw["complete_timestamps"] != 10000 or raw["failure_reasons"] != []):
            reasons.append("raw benchmark: " + key)
        if (bench["status"] != "PASS" or bench["meets_target_2x"] is not True
                or not (bench["frames"] == rate and 0 < bench["wall_s"] <= 0.5)):
            reasons.append("benchmark: " + key)
    folder = folder / "supervisor_cases"
    for tag in NORMAL + NEGATIVE:
        try:
            data = strict_json(folder / (tag + "_summary.json"))
            stats = data["reader_parsed"]["stats"]
            log = folder / (tag + "_reader.stderr.log")
            if not log.is_file() or not (folder / (tag + "_verifier.stderr.log")).is_file():
                reasons.append(tag + ": missing log")
            elif stats:
                lines = [s for s in log.read_text().splitlines() if s.startswith("STATS ")]
                if len(lines) != 1 or dict(p.split("=", 1) for p in lines[0].split()[1:]) != stats:
                    reasons.append(tag + ": STATS mismatch")
            if data["rx_mode"] == "aio" and (stats.get("inflight_at_exit") != "0"
                                                or stats.get("io_destroyed") != "1"):
                risks.append(f"{tag} inflight={stats.get('inflight_at_exit')} destroyed={stats.get('io_destroyed')}")
                if tag in NORMAL:
                    reasons.append(tag + ": normal AIO did not drain")
            if tag == "c5_aio_late_slot" and not float(stats["max_oldest_req_ms"]) >= 40:
                reasons.append(tag + ": no late slot observed")
            if tag == "c6_aio_ooo" and int(stats["ooo_events"]) <= 0:
                reasons.append(tag + ": no reorder observed")
            if (data["tag"] != tag or data["status"] != ("PASS" if tag in NORMAL else "FAIL")
                    or any(data[k]["still_alive"] is not False for k in ("reader_term","verifier_term"))
                    or not data["safe_stop_records"] or not all(r["ok"] is True for r in data["safe_stop_records"])):
                reasons.append(f"{tag}: outcome or stop inconsistent, "
                               + str(data.get("verifier_summary", {}).get("first_anomaly")))
                continue
            if tag in NORMAL:
                rx = strict_json(folder / (tag + "_rx.json"))
                if not same(rx, data["verifier_summary"]) or not normal(data, rx):
                    reasons.append(tag + ": data or rc mismatch")
            elif not data["failed_checks"] or not fault_seen(tag, data):
                reasons.append(tag + ": fault not detected")
        except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
            reasons.append(f"{tag}: incomplete evidence: {exc}")
    return dict(scope="OFFLINE_MATRIX_ONLY", report_sha256=digest(path), aio_risks=risks,
                status="BLOCKED" if reasons else "OFFLINE_PASS", reasons=reasons, release=False)
