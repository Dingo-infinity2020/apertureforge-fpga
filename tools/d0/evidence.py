"""Independent 10 kHz single-board window audit. Never promotes a hardware stage."""
import math
import re

from .common import digest, strict_json

WINDOWS = {1: (60, 300), 2: (300,), 3: (600,), 4: (60, 600), 5: (300,),
           6: (60, 300), 7: (300,), 8: (60, 600, 1800)}
CHECKS = """no_safety_abort xdma_rc_zero xdma_reached_end xdma_inflight_zero xdma_no_timeout
rx_rc_zero rx_status_pass rx_frames_exact rx_frames_bad_zero rx_seq_gaps_zero rx_incomplete_ts_zero
t510_fifo_drops_zero ku5p_rsfec_uncorr_zero ku5p_cmac_bad_fcs_zero ku5p_r5_bad_frames_zero
ku5p_r5_seq_gap_zero ku5p_tx_rx_match safe_state_confirmed""".split()


def same(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, list):
        return len(actual) == len(expected) and all(same(a, b) for a, b in zip(actual, expected))
    if isinstance(actual, dict):
        return actual.keys() == expected.keys() and all(same(actual[k], expected[k]) for k in actual)
    return actual == expected


def check_window(summary, rx, channels, seconds, epoch):
    """Durations and masks come from the requested test, not the observed stream."""
    s = summary
    if (not all(type(n) is int for n in (channels, seconds, epoch)) or channels not in WINDOWS
            or seconds not in WINDOWS[channels] or not 0 < epoch < 65536):
        raise ValueError("not a planned 10 kHz test window or invalid epoch")
    ticks = seconds * 10000
    frames = channels * ticks
    size = frames * 8032
    mask = (1 << channels) - 1
    errors = []
    notes = []

    def check(label, ok):
        if not ok:
            errors.append(label)

    def fields(data, section, **expected):
        for key, value in expected.items():
            check(section + "." + key, key in data and same(data[key], value))

    def counter(d, k):
        x = d[k]
        if type(x) is not int or x < 0:
            raise ValueError(f"invalid counter {k}")
        return x

    def elapsed(value):
        if isinstance(value, bool):
            raise ValueError("boolean time")
        value = float(value)
        return math.isfinite(value) and seconds * 0.98 <= value <= seconds / 0.95

    fields(s, "summary", status="PASS", n_ch=channels, expected_frames=frames, epoch=epoch)
    check("duration", type(s["duration_requested_s"]) in (int, float)
          and s["duration_requested_s"] == seconds)
    fields(rx, "rx", status="PASS", failure_reasons=[], first_anomaly=None,
           bytes_received=size, frames_total=frames, frames_good=frames, frames_b0=frames,
           complete_timestamps=ticks, locked_cfg_epoch=epoch, active_rf_channels=channels,
           expected_rf_mask=f"0x{mask:04x}", active_rf_mask=f"0x{mask:04x}",
           rf_ch_counts=[ticks] * channels + [0] * (16 - channels))
    zeros = """frames_b1 frames_bad seq_gaps_b0 seq_gaps_b1 incomplete_timestamps
    leading_discarded_bytes mid_stream_truncated_events mid_stream_discarded_bytes
    trailing_truncated_bytes resync_events""".split()
    fields(rx, "rx", **dict.fromkeys(zeros, 0))
    for pillar in ("transport", "sync_and_mapping", "content"):
        fields(rx["pillars"][pillar], pillar, status="PASS", reasons=[])
    fields(rx["xdma_read_stats"], "rx.ring", ring_overruns=0)
    if counter(rx["xdma_read_stats"], "ring_backpressure_events"):
        notes.append("consumer_backpressure")
    duration = rx["t_end_monotonic"] - rx["t_start_monotonic"]
    check("clock", elapsed(duration) and abs(rx["elapsed_s"] - duration) < 0.000002)
    check("rate", duration > 0 and abs(rx["rate_pps"] - frames / duration) < 0.02)
    fields(s, "capture", abort_reason=[], xdma_rc=0, rx_rc=0, rx_status="PASS",
           rx_failure_reasons=[], rx_first_anomaly=None, rx_frames_good=frames,
           rx_seq_gaps_b0=0, rx_frames_bad=0, rx_complete_timestamps=ticks,
           rx_incomplete_timestamps=0, rx_rf_ch_counts=rx["rf_ch_counts"],
           rx_active_rf_mask=rx["active_rf_mask"], rx_elapsed_s=rx["elapsed_s"])
    check("checks", all(s["checks"].get(k) is True for k in CHECKS)
          and all(v is True for v in s["checks"].values()))
    stats = s["xdma_stats"]
    fields(stats, "xdma", good=str(frames), bytes_written=str(size), reached_end="1",
           io_destroyed="1", stop_reason="target_reached", **dict.fromkeys(
               "bad_len overruns timed_out writer_failed submit_failed signaled inflight_at_exit".split(), "0"))
    check("reader_clock", elapsed(float(stats["t_end"]) - float(stats["t_start"])))
    lines = [line for line in s["xdma_stderr"].splitlines() if line.startswith("STATS ")]
    check("reader_log", len(lines) == 1 and dict(item.split("=", 1) for item in lines[0].split()[1:]) == stats
          and not re.search(r"^(ERROR|WARN):", s["xdma_stderr"], re.M))
    fields(s["t510_post"], "stop", ctrl=hex((epoch << 16) | 0x80), cmac_stat="0x7", version="0xaf510004")
    check("dsp_mask", int(s["dsp_mask"], 16) == mask)
    check("monitor_missing", isinstance(s["sysmon_series"], list) and len(s["sysmon_series"]) > 0)
    for row in s["sysmon_series"]:
        fields(row, "monitor", cmac_stat="0x7", version="0xaf510004")
        check("telemetry", all(type(row[k]) in (int, float) and math.isfinite(row[k])
                               for k in ("temp_c", "vccint_v", "rfclk_mhz")))
    rec = s["reconcile"]
    pairs = {"t510": {"tx_pkts": "tx_pkts", "fifo_drops": "fifo_drops"},
             "ku5p": {"udp_rx_ok": "udp_rx_ok", "br_in_frames": "br_in_frames",
                      "br_out_frames": "br_out_frames", "br_drop_frames": "br_drop_frames",
                      "r5_frames_b0": "r5_frames_b0", "r5_bad_frames": "r5_bad_frames",
                      "r5_seq_gap_b0": "r5_seq_gap_b0", "cmac_bad_fcs_cnt": "cmac_bad_fcs",
                      "udp_err_sum": "udp_err_sum", "rsfec_corr_cw_cnt": "rsfec_corr",
                      "rsfec_uncorr_cw_cnt": "rsfec_uncorr"}}
    for board, keys in pairs.items():
        before, after = s[board + "_pre"], s[board + "_post"]
        for key, alias in keys.items():
            name = board + "_" + alias + "_delta"
            if key == "br_drop_frames":
                name += "_post_close"
            delta = counter(after, key) - counter(before, key)
            check(name, counter(rec, name) == delta)
            if key in ("fifo_drops", "cmac_bad_fcs_cnt", "udp_err_sum", "rsfec_uncorr_cw_cnt",
                       "r5_bad_frames", "r5_seq_gap_b0"):
                check("nonzero " + name, delta == 0 and before[key] == 0)
    tx = rec["t510_tx_pkts_delta"]
    out = rec["ku5p_br_out_frames_delta"]
    dropped = rec["ku5p_br_drop_frames_delta_post_close"]
    check("bridge", tx == rec["ku5p_udp_rx_ok_delta"] == rec["ku5p_br_in_frames_delta"]
          and out == rec["ku5p_r5_frames_b0_delta"] and out >= frames
          and 0 <= tx - out - dropped <= 130)
    if dropped:
        notes.append(f"post_close_bridge_drop_delta={dropped}, timing not independently localized")
    return errors, notes


def audit(directory, channels, seconds, epoch):
    tag = f"ch{channels}_{seconds}s"
    files = {suffix: directory / (tag + suffix) for suffix in ("_rx.json", "_summary.json", ".log")}
    result = dict(scope="P3_P4_LEGACY_WINDOW_ONLY", tag=tag, epoch=epoch,
                  expected_frames=channels * seconds * 10000,
                  release=False, board_status="NOT VERIFIED", notes=[], reasons=[])
    try:
        result["sha256"] = {k: digest(p) for k, p in files.items() if p.is_file()}
        if ".log" in result["sha256"] and re.search(r"TimeoutExpired|Traceback |FAILED CHECKS",
                                                      files[".log"].read_text()):
            result["reasons"].append("run log has failure/timeout")
        if ".log" not in result["sha256"] or not files[".log"].stat().st_size:
            result["reasons"].append("missing or empty run log")
        if not {"_rx.json", "_summary.json"} <= result["sha256"].keys():
            result["reasons"].append("missing paired receiver and run summaries")
        else:
            s, rx = (strict_json(files[k]) for k in ("_summary.json", "_rx.json"))
            if s["tag"] != tag:
                raise ValueError("wrong run tag")
            errors, notes = check_window(s, rx, channels, seconds, epoch)
            result["reasons"].extend(errors)
            result["notes"].extend(notes)
            result["observed_frames"] = rx["frames_good"]
            if any(digest(files[k]) != sha for k, sha in result["sha256"].items()):
                result["reasons"].append("evidence changed during check")
    except (OSError, KeyError, ValueError, TypeError, OverflowError, IndexError) as exc:
        result["reasons"].append(f"missing/invalid evidence: {exc}")
    result["status"] = "BLOCKED" if result["reasons"] else "WINDOW_CONSISTENT"
    return result
