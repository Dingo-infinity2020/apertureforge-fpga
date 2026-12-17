#!/usr/bin/env python3
"""Version-controlled DMA Receive Supervisor (P4 CH4 Recovery + D0 Guard).

Key properties:
- Streams reader stderr and verifier stderr directly to disk files from launch
  (never buffered in a pipe that gets lost on timeout or kernel D-state).
- Waits for a fresh complete READY line matching rx_mode while both children are
  alive before invoking start_stream_cb (never starts stream on dead/silent reader).
- Independently bounds ready, start_stream_cb, monitor_cb, safe_stop_cb, and
  overall wall-clock deadlines; deduplicates safe_stop_cb invocations.
- Validates full 32-bit CTRL readback (epoch[31:16] and zero channel-mask/idle
  low word[15:0]) rejecting floats, booleans, negatives, and out-of-range widths.
- Preserves malformed verifier JSON files untouched and always emits a structured
  summary JSON (including FAIL cases).
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
_HEX_RE = re.compile(r"^0[xX][0-9a-fA-F]+$")
_DEC_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")


def parse_kv_line(line: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for tok in line.strip().split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _safe_int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def classify_reader_host_stalls(
    reader_parsed: Dict[str, Any],
    *,
    stall_threshold_ms: float = 3.0,
    ring_backpressure_occ: int = 512,
) -> Dict[str, Any]:
    gap_events = list(reader_parsed.get("gap_events") or [])
    telem_stalls = list(reader_parsed.get("telem_stalls") or [])
    stats = reader_parsed.get("stats") or {}

    telem_matched_points = reader_parsed.get("telem_matched_points") or {}
    telem_stall_seqs = {
        _safe_int(ts.get("seq0"), -1) + 1
        for ts in telem_stalls
        if _safe_int(ts.get("seq0"), -1) >= 0
    }
    telem_stall_t1s = [_safe_float(ts.get("t1"), -1.0) for ts in telem_stalls]

    inter_read_pause_events: List[Dict[str, Any]] = []
    slow_read_events: List[Dict[str, Any]] = []
    writer_backpressure_events: List[Dict[str, Any]] = []
    seq_gap_missing_total = 0

    for g in gap_events:
        user_gap_ms = _safe_float(g.get("user_gap_ms"), 0.0)
        read_dur_ms = _safe_float(g.get("read_dur_ms"), 0.0)
        gap_ms = _safe_float(g.get("gap_ms"), 0.0)
        ring_occ = _safe_int(g.get("ring_occ"), 0)
        seq_lo = _safe_int(g.get("seq_lo"), -1)
        seq_missing = _safe_int(g.get("seq_missing"), 0)
        writer_stall_ms = _safe_float(g.get("writer_stall_ms"), 0.0)
        t_mono = _safe_float(g.get("t"), -1.0)
        if seq_missing > 0:
            seq_gap_missing_total += seq_missing

        t_enter_f = _safe_float(g.get("t_enter"), -1.0)
        prev_seq = seq_lo - 1
        prev_telem_t = telem_matched_points.get(prev_seq) if prev_seq >= 0 else None
        post_telem = (
            (seq_lo in telem_stall_seqs)
            or any(t_mono >= 0.0 and abs(t_mono - t1) <= 0.005 for t1 in telem_stall_t1s)
            or (
                prev_telem_t is not None
                and t_enter_f >= 0.0
                and abs((t_enter_f - float(prev_telem_t)) * 1000.0 - user_gap_ms) <= 2.0
            )
        )
        ev_brief = {
            "idx": _safe_int(g.get("idx"), -1),
            "kind": g.get("kind"),
            "t_enter": _safe_float(g.get("t_enter"), 0.0),
            "gap_ms": gap_ms,
            "read_dur_ms": read_dur_ms,
            "user_gap_ms": user_gap_ms,
            "ring_occ": ring_occ,
            "seq_lo": seq_lo,
            "seq_missing": seq_missing,
            "post_telem_flush_correlated": post_telem,
        }
        if ring_occ >= ring_backpressure_occ or writer_stall_ms >= stall_threshold_ms:
            writer_backpressure_events.append(ev_brief)
        if user_gap_ms >= stall_threshold_ms and user_gap_ms > read_dur_ms:
            inter_read_pause_events.append(ev_brief)
        elif read_dur_ms >= stall_threshold_ms and read_dur_ms >= user_gap_ms:
            slow_read_events.append(ev_brief)

    overruns = _safe_int(stats.get("overruns"), 0)
    writer_failed = _safe_int(stats.get("writer_failed"), 0)
    ring_hwm = _safe_int(stats.get("ring_hwm"), 0)
    max_user_gap_ms = _safe_float(stats.get("max_user_gap_ms"), 0.0)
    max_read_dur_ms = _safe_float(stats.get("max_read_dur_ms"), 0.0)
    max_gap_ms = _safe_float(stats.get("max_gap_ms"), 0.0)

    has_writer_bp = bool(writer_backpressure_events) or overruns > 0 or writer_failed != 0 or ring_hwm >= ring_backpressure_occ
    has_inter_read = bool(inter_read_pause_events)
    has_slow_read = bool(slow_read_events)

    classes = []
    if has_writer_bp:
        classes.append("writer_backpressure")
    if has_inter_read:
        classes.append("inter_read_pause")
    if has_slow_read:
        classes.append("slow_read")
    if not classes:
        primary_class = "none"
    elif len(classes) == 1:
        primary_class = classes[0]
    else:
        primary_class = "mixed"

    return {
        "primary_host_stall_class": primary_class,
        "detected_classes": classes,
        "stall_threshold_ms": stall_threshold_ms,
        "ring_backpressure_occ": ring_backpressure_occ,
        "inter_read_pause_count": len(inter_read_pause_events),
        "inter_read_pause_post_telem_count": sum(1 for e in inter_read_pause_events if e["post_telem_flush_correlated"]),
        "slow_read_count": len(slow_read_events),
        "writer_backpressure_count": len(writer_backpressure_events),
        "telem_stall_count": len(telem_stalls),
        "seq_gap_missing_total": seq_gap_missing_total,
        "max_user_gap_ms": max_user_gap_ms,
        "max_read_dur_ms": max_read_dur_ms,
        "max_gap_ms": max_gap_ms,
        "ring_hwm": ring_hwm,
        "overruns": overruns,
        "writer_failed": writer_failed,
        "inter_read_pause_events": inter_read_pause_events[:16],
        "slow_read_events": slow_read_events[:16],
        "writer_backpressure_events": writer_backpressure_events[:16],
    }


class HostProcTracer:
    def __init__(self, pid: int, out_jsonl: Path, interval_s: float = 1.0):
        self.pid = int(pid)
        self.out_jsonl = Path(out_jsonl)
        self.interval_s = max(0.05, float(interval_s))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.samples: int = 0
        self.max_nr_dirty: int = 0
        self.max_nr_writeback: int = 0
        self.max_rq_wait_ns: int = 0
        self.wchan_seen: Dict[str, int] = {}

    @staticmethod
    def _read_vmstat() -> Dict[str, int]:
        out: Dict[str, int] = {}
        try:
            for ln in Path("/proc/vmstat").read_text(encoding="utf-8", errors="replace").splitlines():
                parts = ln.split()
                if len(parts) == 2 and parts[0] in ("nr_dirty", "nr_writeback", "nr_dirty_threshold", "nr_dirty_background_threshold"):
                    out[parts[0]] = int(parts[1])
        except Exception:
            pass
        return out

    def _sample_once(self) -> Optional[Dict[str, Any]]:
        p_root = Path(f"/proc/{self.pid}")
        if not p_root.exists():
            return None
        tasks_out: List[Dict[str, Any]] = []
        tdir = p_root / "task"
        try:
            tids = sorted(tdir.iterdir(), key=lambda x: x.name)
        except Exception:
            return None
        for td in tids:
            tid_rec: Dict[str, Any] = {"tid": td.name}
            try:
                ss = (td / "schedstat").read_text(encoding="utf-8", errors="replace").strip().split()
                if len(ss) >= 3:
                    tid_rec["run_ns"] = int(ss[0])
                    tid_rec["rq_wait_ns"] = int(ss[1])
                    tid_rec["slices"] = int(ss[2])
                    if tid_rec["rq_wait_ns"] > self.max_rq_wait_ns:
                        self.max_rq_wait_ns = tid_rec["rq_wait_ns"]
            except Exception:
                pass
            try:
                wc = (td / "wchan").read_text(encoding="utf-8", errors="replace").strip()
                tid_rec["wchan"] = wc
                if wc and wc != "0":
                    self.wchan_seen[wc] = self.wchan_seen.get(wc, 0) + 1
            except Exception:
                pass
            try:
                for ln in (td / "status").read_text(encoding="utf-8", errors="replace").splitlines():
                    if ln.startswith("voluntary_ctxt_switches:"):
                        tid_rec["nvcsw"] = int(ln.split(":", 1)[1].strip())
                    elif ln.startswith("nonvoluntary_ctxt_switches:"):
                        tid_rec["nivcsw"] = int(ln.split(":", 1)[1].strip())
            except Exception:
                pass
            tasks_out.append(tid_rec)
        vm = self._read_vmstat()
        if vm.get("nr_dirty", 0) > self.max_nr_dirty:
            self.max_nr_dirty = vm["nr_dirty"]
        if vm.get("nr_writeback", 0) > self.max_nr_writeback:
            self.max_nr_writeback = vm["nr_writeback"]
        return {
            "t_mono": round(time.monotonic(), 6),
            "pid": self.pid,
            "vmstat": vm,
            "tasks": tasks_out,
        }

    def _run(self) -> None:
        try:
            with self.out_jsonl.open("w", encoding="utf-8") as fh:
                while not self._stop.is_set():
                    rec = self._sample_once()
                    if rec is None:
                        break
                    fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
                    self.samples += 1
                    self._stop.wait(self.interval_s)
        except Exception:
            pass

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name=f"host-trace-{self.pid}", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 0.5) -> Dict[str, Any]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
        return {
            "enabled": True,
            "path": str(self.out_jsonl),
            "samples": self.samples,
            "max_nr_dirty": self.max_nr_dirty,
            "max_nr_writeback": self.max_nr_writeback,
            "max_rq_wait_ns": self.max_rq_wait_ns,
            "wchan_seen": dict(self.wchan_seen),
        }


def parse_reader_log(log_path: Path) -> Dict[str, Any]:
    res: Dict[str, Any] = {
        "ready_line": None,
        "telem_count": 0,
        "telem_last": None,
        "telem_stalls": [],
        "gap_events": [],
        "errors": [],
        "warns": [],
        "stats": {},
        "raw_tail": [],
    }
    if not log_path.exists():
        res["host_stall_classification"] = classify_reader_host_stalls(res)
        return res
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    res["raw_tail"] = lines[-30:]
    prev_telem: Optional[Dict[str, Any]] = None
    telem_points: Dict[int, float] = {}
    for ln in lines:
        if ln.startswith("READY "):
            res["ready_line"] = ln
        elif ln.startswith("TELEM "):
            res["telem_count"] += 1
            cur_t = parse_kv_line(ln)
            if prev_telem is not None:
                t0 = _safe_float(prev_telem.get("t_mono"), -1.0)
                t1 = _safe_float(cur_t.get("t_mono"), -1.0)
                if t0 >= 0.0 and t1 >= 0.0 and (t1 - t0) > 0.65:
                    res["telem_stalls"].append({
                        "t0": t0,
                        "t1": t1,
                        "dt_s": round(t1 - t0, 6),
                        "seq0": _safe_int(prev_telem.get("last_seq"), -1),
                        "seq1": _safe_int(cur_t.get("last_seq"), -1),
                    })
            _seq_cur = _safe_int(cur_t.get("last_seq"), -1)
            _t_cur = _safe_float(cur_t.get("t_mono"), -1.0)
            if _seq_cur >= 0 and _t_cur >= 0.0:
                telem_points[_seq_cur] = _t_cur
            prev_telem = cur_t
            res["telem_last"] = cur_t
        elif ln.startswith("GAP_EVENT "):
            res["gap_events"].append(parse_kv_line(ln))
        elif ln.startswith("ERROR:"):
            res["errors"].append(ln)
        elif ln.startswith("WARN:"):
            res["warns"].append(ln)
        elif ln.startswith("STATS "):
            res["stats"] = parse_kv_line(ln)
    if telem_points and res["gap_events"]:
        needed = {_safe_int(g.get("seq_lo"), -1) - 1 for g in res["gap_events"]}
        matched = {k: v for k, v in telem_points.items() if k in needed}
        if matched:
            res["telem_matched_points"] = matched
    res["host_stall_classification"] = classify_reader_host_stalls(res)
    return res


def terminate_bounded(proc: subprocess.Popen, grace_s: float = 2.0, kill_wait_s: float = 1.5) -> Dict[str, Any]:
    """Bounded termination: SIGTERM -> grace_s -> SIGKILL -> kill_wait_s. Never hangs."""
    info: Dict[str, Any] = {
        "pid": proc.pid,
        "already_exited": proc.poll() is not None,
        "sent_sigterm": False,
        "sent_sigkill": False,
        "still_alive": False,
        "returncode": proc.returncode,
    }
    if proc.poll() is not None:
        info["returncode"] = proc.returncode
        return info
    try:
        proc.send_signal(signal.SIGTERM)
        info["sent_sigterm"] = True
    except ProcessLookupError:
        info["returncode"] = proc.poll()
        return info
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            info["returncode"] = proc.returncode
            return info
        time.sleep(0.02)
    try:
        proc.kill()
        info["sent_sigkill"] = True
    except ProcessLookupError:
        info["returncode"] = proc.poll()
        return info
    kdeadline = time.monotonic() + kill_wait_s
    while time.monotonic() < kdeadline:
        if proc.poll() is not None:
            info["returncode"] = proc.returncode
            return info
        time.sleep(0.02)
    info["still_alive"] = proc.poll() is None
    info["returncode"] = proc.returncode
    return info


def validate_stop_readback(
    readback: Any,
    expected_epoch: int,
    expected_ctrl_low: int = 0x0080,
    expected_ctrl_low_mask: int = 0xFFFF,
) -> Tuple[bool, Optional[str]]:
    if not isinstance(readback, dict):
        return False, "readback_not_dict"
    if readback.get("error"):
        return False, str(readback.get("error"))
    stop_actions = readback.get("stop_actions")
    if isinstance(stop_actions, dict):
        for act_name, act_rec in stop_actions.items():
            if isinstance(act_rec, dict) and act_rec.get("attempted") and not act_rec.get("ok"):
                return False, str(act_rec.get("error") or f"{act_name}_failed")
    raw = readback.get("ctrl_readback")
    if raw is None:
        return False, "missing_ctrl_readback"
    if type(raw) is int:
        val = raw
    elif isinstance(raw, str):
        s = raw.strip()
        try:
            if _HEX_RE.match(s):
                val = int(s, 16)
            elif _DEC_RE.match(s):
                val = int(s, 10)
            else:
                return False, f"invalid_ctrl_readback_str:{raw!r}"
        except (ValueError, OverflowError) as exc:
            return False, f"ctrl_readback_parse_error:{type(exc).__name__}:{raw!r}"
    else:
        return False, f"invalid_ctrl_readback_type:{type(raw).__name__}:{raw!r}"
    if val < 0 or val > 0xFFFFFFFF:
        return False, f"ctrl_readback_out_of_u32_range:0x{val:x}"
    expected_word = ((expected_epoch & 0xFFFF) << 16) | (expected_ctrl_low & 0xFFFF)
    got_epoch = (val >> 16) & 0xFFFF
    if got_epoch != (expected_epoch & 0xFFFF):
        return False, f"ctrl_epoch_mismatch:got={got_epoch},exp={expected_epoch & 0xFFFF}"
    if (val & expected_ctrl_low_mask) != (expected_ctrl_low & expected_ctrl_low_mask):
        return False, f"ctrl_not_idle:val=0x{val:08x},exp=0x{expected_word:08x},mask=0x{expected_ctrl_low_mask:04x}"
    return True, None


def _not_spawned_term() -> Dict[str, Any]:
    return {
        "pid": None,
        "already_exited": True,
        "sent_sigterm": False,
        "sent_sigkill": False,
        "still_alive": False,
        "returncode": None,
    }


def _inspect_complete_ready_line(
    log_path: Path,
    rx_mode: str,
    require_strict_align: bool = False,
) -> Tuple[Optional[str], Optional[str]]:
    """Inspect complete newline-terminated READY lines.

    Returns (valid_line, rejection_reason). Rejects wrong mode, missing
    strict_align, strict_align=0, or strict_align=10 via exact token match.
    """
    if not log_path.exists():
        return None, None
    raw = log_path.read_bytes()
    if b"\n" not in raw:
        return None, None
    complete = raw.rsplit(b"\n", 1)[0].decode("utf-8", errors="replace")
    expected_mode_tok = f"mode={rx_mode}"
    for ln in complete.splitlines():
        s = ln.strip()
        if not s.startswith("READY "):
            continue
        tokens = s.split()[1:]
        kv = {}
        for tok in tokens:
            if "=" in tok:
                k, v = tok.split("=", 1)
                kv[k] = v
        if kv.get("mode") != rx_mode or expected_mode_tok not in tokens:
            return None, f"ready_mode_mismatch:{s}"
        if require_strict_align:
            if kv.get("strict_align") != "1" or "strict_align=1" not in tokens:
                return None, f"ready_strict_align_invalid:{s}"
        return s, None
    return None, None


def run_supervised_capture(
    *,
    tag: str,
    out_dir: Path,
    dev_path: str,
    rx_mode: str,
    verifier_mode: str,
    reader_bin: Path,
    verifier_bin: Path,
    n_ch: int,
    duration_s: float,
    expected_frames: int,
    epoch: int,
    fs_tod_hz: float = 10000.0,
    frame_len: int = 8032,
    content_mode: str = "nonzero_nonfrozen",
    idle_timeout_s: float = 5.0,
    flush_s: float = 0.25,
    telem_s: float = 1.0,
    wall_grace_s: float = 10.0,
    stop_grace_s: float = 2.0,
    stop_cb_timeout_s: float = 3.0,
    cancel_cb_timeout_s: Optional[float] = None,
    ready_timeout_s: Optional[float] = None,
    start_timeout_s: Optional[float] = None,
    monitor_timeout_s: Optional[float] = None,
    expected_ctrl_low: int = 0x0080,
    expected_ctrl_low_mask: int = 0xFFFF,
    allow_offline_noop: Optional[bool] = None,
    require_strict_align: bool = False,
    reader_extra_env: Optional[Dict[str, str]] = None,
    start_stream_cb: Optional[Callable[[], None]] = None,
    cancel_start_cb: Optional[Callable[[], bool]] = None,
    safe_stop_cb: Optional[Callable[[str], Dict[str, Any]]] = None,
    monitor_cb: Optional[Callable[[float], Optional[str]]] = None,
    monitor_interval_s: float = 1.0,
    monitor_max_stale_s: Optional[float] = None,
    manual_stop_event: Optional[threading.Event] = None,
    manual_stop_reason_fn: Optional[Callable[[], Optional[str]]] = None,
    reader_cmd_prefix: Optional[List[str]] = None,
    verifier_cmd_prefix: Optional[List[str]] = None,
    reader_extra_args: Optional[List[str]] = None,
    verifier_extra_args: Optional[List[str]] = None,
    min_duration_s: Optional[float] = None,
    max_duration_s: Optional[float] = None,
    min_rate_pps: Optional[float] = None,
    max_rate_pps: Optional[float] = None,
    expected_start_sample_idx: Optional[int] = None,
    expected_end_sample_idx: Optional[int] = None,
    expected_rf_signatures: Optional[str] = None,
    enable_host_trace: bool = True,
    host_trace_interval_s: float = 1.0,
) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    reader_log = out_dir / f"{tag}_reader.stderr.log"
    verifier_log = out_dir / f"{tag}_verifier.stderr.log"
    rx_json = out_dir / f"{tag}_rx.json"
    summary_json = out_dir / f"{tag}_summary.json"

    # Never read stale verifier output from an earlier run in the same directory.
    try:
        rx_json.unlink()
    except FileNotFoundError:
        pass

    is_live_dev = str(dev_path).startswith("/dev/")
    if allow_offline_noop is None:
        allow_offline_noop = not is_live_dev

    eff_ready_timeout = (
        ready_timeout_s
        if ready_timeout_s is not None
        else min(max(0.2, idle_timeout_s), max(0.3, wall_grace_s * 0.6))
    )
    eff_start_timeout = (
        start_timeout_s
        if start_timeout_s is not None
        else min(max(0.25, wall_grace_s * 0.55), 5.0)
    )
    eff_monitor_timeout = (
        monitor_timeout_s
        if monitor_timeout_s is not None
        else min(max(0.25, monitor_interval_s * 10.0), max(0.25, wall_grace_s * 0.5))
    )
    eff_cancel_timeout = (
        cancel_cb_timeout_s
        if cancel_cb_timeout_s is not None
        else min(stop_cb_timeout_s, 1.0)
    )

    reader_cmd = list(reader_cmd_prefix or []) + [
        str(reader_bin),
        "-l", str(frame_len),
        "--idle-timeout-s", f"{idle_timeout_s:.3f}",
        "--flush-s", f"{flush_s:.3f}",
        "--telem-s", f"{telem_s:.3f}",
    ] + list(reader_extra_args or []) + [
        dev_path,
        f"{duration_s:.3f}",
        str(n_ch),
        f"{fs_tod_hz:.1f}",
    ]

    if verifier_mode == "c":
        verifier_cmd = list(verifier_cmd_prefix or []) + [
            str(verifier_bin),
            "--stdin",
            "--n-ch", str(n_ch),
            "--expected-cfg-epoch", str(epoch),
            "--frames", str(expected_frames),
            "--frame-bytes", str(frame_len),
            "--content-mode", content_mode,
            "--out", str(rx_json),
        ]
        if min_duration_s is not None and min_duration_s > 0.0:
            verifier_cmd.extend(["--min-duration-s", f"{min_duration_s:.6f}"])
        if max_duration_s is not None and max_duration_s > 0.0:
            verifier_cmd.extend(["--max-duration-s", f"{max_duration_s:.6f}"])
        if min_rate_pps is not None and min_rate_pps > 0.0:
            verifier_cmd.extend(["--min-rate-pps", f"{min_rate_pps:.3f}"])
        if max_rate_pps is not None and max_rate_pps > 0.0:
            verifier_cmd.extend(["--max-rate-pps", f"{max_rate_pps:.3f}"])
        if expected_start_sample_idx is not None:
            verifier_cmd.extend(["--expected-start-sample-idx", str(expected_start_sample_idx)])
        if expected_end_sample_idx is not None:
            verifier_cmd.extend(["--expected-end-sample-idx", str(expected_end_sample_idx)])
        if expected_rf_signatures:
            verifier_cmd.extend(["--expected-rf-signatures", str(expected_rf_signatures)])
        if verifier_extra_args:
            verifier_cmd.extend(list(verifier_extra_args))
    else:
        eff_min_dur = f"{min_duration_s:.6f}" if (min_duration_s is not None and min_duration_s > 0.0) else "0.0"
        verifier_cmd = list(verifier_cmd_prefix or []) + [
            sys.executable,
            str(verifier_bin),
            "--stdin",
            "--n-ch", str(n_ch),
            "--expected-cfg-epoch", str(epoch),
            "--frames", str(expected_frames),
            "--min-duration-s", eff_min_dur,
            "--content-mode", content_mode,
            "--out", str(rx_json),
        ]

    env = os.environ.copy()
    if reader_extra_env:
        env.update(reader_extra_env)

    stop_lock = threading.Lock()
    safe_stop_records: List[Dict[str, Any]] = []
    monitor_cancelled_on_normal_stop: List[str] = []

    def invoke_safe_stop(reason: str) -> None:
        with stop_lock:
            if safe_stop_records:
                return
            t0 = time.monotonic()
            rec: Dict[str, Any] = {"reason": reason, "t_mono": round(t0, 6)}
            if safe_stop_cb is not None:
                box: Dict[str, Any] = {}

                def _run_cb() -> None:
                    try:
                        box["readback"] = safe_stop_cb(reason)
                    except Exception as exc:  # noqa: BLE001
                        box["exc"] = exc

                cb_t = threading.Thread(target=_run_cb, daemon=True)
                cb_t.start()
                cb_t.join(timeout=stop_cb_timeout_s)
                if cb_t.is_alive():
                    rec["ok"] = False
                    rec["error"] = f"stop_callback_timeout_{stop_cb_timeout_s:.2f}s"
                    rec["readback"] = None
                elif "exc" in box:
                    rec["ok"] = False
                    rec["error"] = str(box["exc"])
                    rec["readback"] = None
                else:
                    rb = box.get("readback")
                    rec["readback"] = rb
                    valid, err = validate_stop_readback(
                        rb,
                        expected_epoch=epoch,
                        expected_ctrl_low=expected_ctrl_low,
                        expected_ctrl_low_mask=expected_ctrl_low_mask,
                    )
                    rec["ok"] = valid
                    if err:
                        rec["error"] = err
            elif allow_offline_noop:
                rec["ok"] = True
                rec["readback"] = {"mode": "offline_noop"}
            else:
                rec["ok"] = False
                rec["error"] = "missing_safe_stop_cb"
                rec["readback"] = None
            rec["elapsed_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
            safe_stop_records.append(rec)

    abort_event = threading.Event()
    abort_reasons: List[str] = []
    mon_stop = threading.Event()
    t_run_start = time.monotonic()
    deadline = t_run_start + duration_s + wall_grace_s
    monitor_alive_at_exit = False
    start_alive_at_exit = False
    reader_ready_seen = False
    restart_inhibited = False
    cancel_start_record: Optional[Dict[str, Any]] = None
    monitor_poll_timestamps: List[float] = []
    monitor_poll_durations_s: List[float] = []
    monitor_intervals_s: List[float] = []
    last_valid_monitor_t: float = t_run_start
    max_gap_without_valid_s: float = 0.0
    fault_detected_t: Optional[float] = None
    fault_to_stop_confirmed_s: Optional[float] = None
    monitor_timing_lock = threading.Lock()

    def _manual_stop_sig() -> Optional[str]:
        if manual_stop_event is not None and manual_stop_event.is_set():
            sig = None
            if manual_stop_reason_fn is not None:
                try:
                    sig = manual_stop_reason_fn()
                except Exception:  # noqa: BLE001
                    sig = None
            return str(sig or "SIGNAL")
        return None

    def _record_fault_stop_timing(t_detect: float) -> None:
        nonlocal fault_detected_t, fault_to_stop_confirmed_s
        t_done = time.monotonic()
        with monitor_timing_lock:
            if fault_detected_t is None:
                fault_detected_t = t_detect
            if safe_stop_records and all(r.get("ok") for r in safe_stop_records):
                fault_to_stop_confirmed_s = round(max(0.0, t_done - fault_detected_t), 6)

    def mon_loop() -> None:
        nonlocal monitor_alive_at_exit, last_valid_monitor_t, max_gap_without_valid_s
        if monitor_cb is None:
            return
        with monitor_timing_lock:
            last_valid_monitor_t = time.monotonic()
        while not mon_stop.wait(monitor_interval_s):
            if abort_event.is_set():
                break
            box: Dict[str, Any] = {}
            poll_t0 = time.monotonic()
            elapsed_now = poll_t0 - t_run_start

            def _run_mon() -> None:
                try:
                    box["res"] = monitor_cb(elapsed_now)
                except Exception as exc:  # noqa: BLE001
                    box["exc"] = exc

            m_t = threading.Thread(target=_run_mon, daemon=True)
            m_t.start()
            m_t.join(timeout=eff_monitor_timeout)
            if m_t.is_alive():
                t_det = time.monotonic()
                monitor_alive_at_exit = True
                abort_reasons.append(f"monitor_timeout_{eff_monitor_timeout:.2f}s")
                invoke_safe_stop("monitor_timeout")
                _record_fault_stop_timing(t_det)
                abort_event.set()
                break
            if "exc" in box:
                t_det = time.monotonic()
                mon_exc = box["exc"]
                abort_reasons.append(f"monitor_exception:{mon_exc}")
                invoke_safe_stop(f"monitor_exception:{mon_exc}")
                _record_fault_stop_timing(t_det)
                abort_event.set()
                break
            err = box.get("res")
            if err:
                err_s = str(err)
                is_normal_stop_cancel = (
                    mon_stop.is_set()
                    and (not abort_reasons)
                    and ("timed_out=False" in err_s)
                    and ("rc=-15" in err_s or "rc=-9" in err_s)
                )
                if is_normal_stop_cancel:
                    monitor_cancelled_on_normal_stop.append(err_s)
                    break
                t_det = time.monotonic()
                abort_reasons.append(f"monitor_abort:{err}")
                invoke_safe_stop(f"monitor_abort:{err}")
                _record_fault_stop_timing(t_det)
                abort_event.set()
                break
            poll_t1 = time.monotonic()
            with monitor_timing_lock:
                gap_s = poll_t1 - last_valid_monitor_t
                if gap_s > max_gap_without_valid_s:
                    max_gap_without_valid_s = gap_s
                if monitor_poll_timestamps:
                    monitor_intervals_s.append(round(poll_t1 - monitor_poll_timestamps[-1], 6))
                monitor_poll_timestamps.append(poll_t1)
                monitor_poll_durations_s.append(round(poll_t1 - poll_t0, 6))
                last_valid_monitor_t = poll_t1

    mon_thread = threading.Thread(target=mon_loop, daemon=True)
    timed_out_supervisor = False
    host_trace_summary: Dict[str, Any] = {"enabled": False}
    reader_term = _not_spawned_term()
    verifier_term = _not_spawned_term()
    p_reader: Optional[subprocess.Popen] = None
    p_verifier: Optional[subprocess.Popen] = None
    mon_started = False
    stream_entered = False

    if is_live_dev and (safe_stop_cb is None or monitor_cb is None):
        abort_reasons.append("missing_live_callbacks")
    else:
        with reader_log.open("w", encoding="utf-8") as r_err_fh, verifier_log.open("w", encoding="utf-8") as v_err_fh:
            try:
                try:
                    p_reader = subprocess.Popen(
                        reader_cmd,
                        stdout=subprocess.PIPE,
                        stderr=r_err_fh,
                        env=env,
                    )
                except Exception as exc:  # noqa: BLE001
                    abort_reasons.append(f"reader_spawn_error:{type(exc).__name__}:{exc}")
                    p_reader = None

                host_tracer: Optional[HostProcTracer] = None
                if p_reader is not None and enable_host_trace and isinstance(getattr(p_reader, "pid", None), int) and p_reader.pid > 0:
                    host_tracer = HostProcTracer(
                        p_reader.pid,
                        out_dir / f"{tag}_host_trace.jsonl",
                        interval_s=host_trace_interval_s,
                    )
                    host_tracer.start()

                if p_reader is not None:
                    try:
                        p_verifier = subprocess.Popen(
                            verifier_cmd,
                            stdin=p_reader.stdout,
                            stdout=subprocess.DEVNULL,
                            stderr=v_err_fh,
                        )
                    except Exception as exc:  # noqa: BLE001
                        abort_reasons.append(f"verifier_spawn_error:{type(exc).__name__}:{exc}")
                        p_verifier = None
                    finally:
                        if p_reader.stdout is not None:
                            try:
                                p_reader.stdout.close()
                            except Exception:  # noqa: BLE001
                                pass

                if p_reader is not None and p_verifier is not None:
                    # Wait for fresh READY line matching rx_mode (and strict_align=1 when required) while both children are alive
                    eff_strict_ready = bool(
                        require_strict_align
                        or (rx_mode == "sync" and (reader_extra_env or {}).get("AF_SYNC_STRICT_ALIGN") == "1")
                    )
                    ready_deadline = min(deadline, time.monotonic() + eff_ready_timeout)
                    while True:
                        r_rc = p_reader.poll()
                        v_rc = p_verifier.poll()
                        ready_ok_ln, ready_reject = _inspect_complete_ready_line(
                            reader_log, rx_mode, require_strict_align=eff_strict_ready
                        )
                        if ready_reject is not None:
                            abort_reasons.append(ready_reject)
                            break
                        if ready_ok_ln is not None:
                            if r_rc is not None:
                                abort_reasons.append(f"reader_exited_before_start(rc={r_rc})")
                            elif v_rc is not None:
                                abort_reasons.append(f"verifier_exited_before_start(rc={v_rc})")
                            else:
                                reader_ready_seen = True
                            break
                        if r_rc is not None:
                            abort_reasons.append(f"reader_exited_before_ready(rc={r_rc})")
                            break
                        if v_rc is not None:
                            abort_reasons.append(f"verifier_exited_before_ready(rc={v_rc})")
                            break
                        msig = _manual_stop_sig()
                        if msig is not None:
                            abort_reasons.append(f"manual_stop_{msig}_before_start")
                            break
                        if time.monotonic() >= ready_deadline:
                            abort_reasons.append(f"reader_ready_timeout_{eff_ready_timeout:.2f}s")
                            break
                        time.sleep(0.01)

                    if reader_ready_seen and not abort_reasons:
                        msig = _manual_stop_sig()
                        if msig is not None:
                            abort_reasons.append(f"manual_stop_{msig}_before_start")

                    if reader_ready_seen and not abort_reasons:
                        stream_entered = True
                        if start_stream_cb is not None:
                            sbox: Dict[str, Any] = {}

                            def _run_start() -> None:
                                try:
                                    start_stream_cb()
                                except Exception as exc:  # noqa: BLE001
                                    sbox["exc"] = exc

                            s_t = threading.Thread(target=_run_start, daemon=True)
                            s_t.start()
                            rem_start = min(eff_start_timeout, max(0.05, deadline - time.monotonic()))
                            start_deadline = time.monotonic() + rem_start
                            manual_during_start: Optional[str] = None
                            while s_t.is_alive():
                                msig = _manual_stop_sig()
                                if msig is not None:
                                    manual_during_start = msig
                                    break
                                rem_now = start_deadline - time.monotonic()
                                if rem_now <= 0.0:
                                    break
                                s_t.join(timeout=min(0.02, rem_now))
                            if s_t.is_alive():
                                if manual_during_start is not None:
                                    abort_reasons.append(f"manual_stop_{manual_during_start}_during_start_stream")
                                else:
                                    start_alive_at_exit = True
                                    abort_reasons.append(f"start_stream_timeout_{rem_start:.2f}s")
                                ct0 = time.monotonic()
                                c_confirmed = False
                                if cancel_start_cb is not None:
                                    cbox: Dict[str, Any] = {}

                                    def _run_cancel() -> None:
                                        try:
                                            cbox["res"] = cancel_start_cb()
                                        except Exception as exc:  # noqa: BLE001
                                            cbox["exc"] = exc

                                    c_t = threading.Thread(target=_run_cancel, daemon=True)
                                    c_t.start()
                                    c_t.join(timeout=eff_cancel_timeout)
                                    if c_t.is_alive():
                                        c_err = f"cancel_start_timeout_{eff_cancel_timeout:.2f}s"
                                        abort_reasons.append(c_err)
                                        cancel_start_record = {
                                            "attempted": True,
                                            "confirmed": False,
                                            "error": c_err,
                                            "elapsed_ms": round((time.monotonic() - ct0) * 1000.0, 2),
                                        }
                                    elif "exc" in cbox:
                                        cexc = cbox["exc"]
                                        c_err = f"cancel_start_error:{type(cexc).__name__}:{cexc}"
                                        abort_reasons.append(c_err)
                                        cancel_start_record = {
                                            "attempted": True,
                                            "confirmed": False,
                                            "error": c_err,
                                            "elapsed_ms": round((time.monotonic() - ct0) * 1000.0, 2),
                                        }
                                    elif cbox.get("res") is True:
                                        c_confirmed = True
                                        cancel_start_record = {
                                            "attempted": True,
                                            "confirmed": True,
                                            "error": None,
                                            "elapsed_ms": round((time.monotonic() - ct0) * 1000.0, 2),
                                        }
                                    else:
                                        cres = cbox.get("res")
                                        c_err = f"cancel_start_unconfirmed:{cres!r}"
                                        abort_reasons.append(c_err)
                                        cancel_start_record = {
                                            "attempted": True,
                                            "confirmed": False,
                                            "error": c_err,
                                            "elapsed_ms": round((time.monotonic() - ct0) * 1000.0, 2),
                                        }
                                else:
                                    c_err = "cancel_start_missing"
                                    abort_reasons.append(c_err)
                                    cancel_start_record = {
                                        "attempted": False,
                                        "confirmed": False,
                                        "error": c_err,
                                        "elapsed_ms": 0.0,
                                    }
                                if manual_during_start is not None:
                                    s_t.join(timeout=min(0.5, eff_cancel_timeout))
                                    if s_t.is_alive():
                                        start_alive_at_exit = True
                                        restart_inhibited = True
                                    t_det = time.monotonic()
                                    invoke_safe_stop(f"manual_stop_{manual_during_start}_during_start_stream")
                                    _record_fault_stop_timing(t_det)
                                else:
                                    if not c_confirmed:
                                        restart_inhibited = True
                                    invoke_safe_stop("start_stream_timeout")
                            elif "exc" in sbox:
                                exc = sbox["exc"]
                                abort_reasons.append(f"start_stream_error:{type(exc).__name__}:{exc}")
                                invoke_safe_stop("start_stream_error")

                    if reader_ready_seen and not abort_reasons:
                        mon_thread.start()
                        mon_started = True

                        reader_exited_at: Optional[float] = None
                        verifier_exited_at: Optional[float] = None

                        while True:
                            now = time.monotonic()
                            r_rc = p_reader.poll()
                            v_rc = p_verifier.poll()

                            if r_rc is not None and reader_exited_at is None:
                                reader_exited_at = now
                            if v_rc is not None and verifier_exited_at is None:
                                verifier_exited_at = now

                            if r_rc is not None and v_rc is not None:
                                break

                            if abort_event.is_set():
                                break

                            msig = _manual_stop_sig()
                            if msig is not None:
                                t_det = time.monotonic()
                                abort_reasons.append(f"manual_stop_{msig}_during_capture")
                                mon_stop.set()
                                abort_event.set()
                                invoke_safe_stop(f"manual_stop_{msig}_during_capture")
                                _record_fault_stop_timing(t_det)
                                break

                            if mon_started and monitor_cb is not None and monitor_max_stale_s is not None and monitor_max_stale_s > 0.0:
                                with monitor_timing_lock:
                                    stale_s = now - last_valid_monitor_t
                                if stale_s > monitor_max_stale_s:
                                    with monitor_timing_lock:
                                        if stale_s > max_gap_without_valid_s:
                                            max_gap_without_valid_s = stale_s
                                    abort_reasons.append(
                                        f"monitor_stale:{stale_s:.3f}s>max_{monitor_max_stale_s:.3f}s"
                                    )
                                    invoke_safe_stop("monitor_stale")
                                    _record_fault_stop_timing(now)
                                    abort_event.set()
                                    break

                            if now >= deadline:
                                timed_out_supervisor = True
                                abort_reasons.append(f"supervisor_wall_timeout_{duration_s + wall_grace_s:.2f}s")
                                invoke_safe_stop("supervisor_wall_timeout")
                                break

                            if v_rc is not None and r_rc is None and verifier_exited_at is not None:
                                if (now - verifier_exited_at) > stop_grace_s:
                                    abort_reasons.append(f"reader_hung_after_verifier_exit(v_rc={v_rc})")
                                    invoke_safe_stop("reader_hung_after_verifier_exit")
                                    break

                            if r_rc is not None and v_rc is None and reader_exited_at is not None:
                                if (now - reader_exited_at) > stop_grace_s:
                                    abort_reasons.append(f"verifier_hung_after_reader_exit(r_rc={r_rc})")
                                    invoke_safe_stop("verifier_hung_after_reader_exit")
                                    break

                            time.sleep(0.02)
            except BaseException as exc:
                t_det = time.monotonic()
                sig_label = getattr(exc, "sig_name", None) or (
                    "SIGINT" if isinstance(exc, KeyboardInterrupt) else type(exc).__name__
                )
                abort_reasons.append(f"manual_stop_{sig_label}_interrupt")
                mon_stop.set()
                abort_event.set()
                if stream_entered and not safe_stop_records:
                    invoke_safe_stop(f"manual_stop_{sig_label}_interrupt")
                    _record_fault_stop_timing(t_det)
            finally:
                mon_stop.set()
                if mon_started:
                    mon_thread.join(timeout=0.05)
                if (stream_entered or (safe_stop_cb is None and allow_offline_noop)) and not safe_stop_records:
                    invoke_safe_stop("normal_finish" if stream_entered else "pre_start_abort")
                if mon_started:
                    mon_thread.join(timeout=0.5)
                if host_tracer is not None:
                    host_trace_summary = host_tracer.stop(timeout_s=0.5)
                if p_reader is not None:
                    reader_term = terminate_bounded(p_reader, grace_s=stop_grace_s, kill_wait_s=1.0)
                if p_verifier is not None:
                    verifier_term = terminate_bounded(p_verifier, grace_s=stop_grace_s, kill_wait_s=1.0)
                if mon_started:
                    mon_thread.join(timeout=min(0.5, stop_grace_s + 0.1))
                    if mon_thread.is_alive():
                        monitor_alive_at_exit = True
                        if not any("monitor" in r for r in abort_reasons):
                            abort_reasons.append("monitor_thread_alive_at_exit")

    wall_elapsed_s = round(time.monotonic() - t_run_start, 4)
    reader_parsed = parse_reader_log(reader_log)
    rstats = reader_parsed["stats"]

    rx_summary: Dict[str, Any] = {}
    rx_json_error: Optional[str] = None
    rx_raw_snippet: Optional[str] = None
    if rx_json.exists():
        raw_text = rx_json.read_text(encoding="utf-8", errors="replace")
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                rx_summary = parsed
            else:
                rx_json_error = f"verifier_json_not_object:{type(parsed).__name__}"
                rx_raw_snippet = raw_text[:256]
        except Exception as exc:  # noqa: BLE001
            rx_json_error = f"verifier_json_decode_error:{type(exc).__name__}:{exc}"
            rx_raw_snippet = raw_text[:256]
    if rx_json_error is not None:
        abort_reasons.append(rx_json_error)

    checks = {
        "reader_ready": reader_ready_seen,
        "no_supervisor_abort": len(abort_reasons) == 0,
        "no_supervisor_timeout": not timed_out_supervisor,
        "no_stuck_callbacks": (not start_alive_at_exit) and (not monitor_alive_at_exit),
        "reader_exited_cleanly": (p_reader is not None) and (not reader_term["still_alive"]) and (reader_term["returncode"] == 0),
        "verifier_exited_cleanly": (p_verifier is not None) and (not verifier_term["still_alive"]) and (verifier_term["returncode"] == 0),
        "verifier_json_valid": rx_json_error is None,
        "reader_stats_present": len(rstats) > 0,
        "reader_reached_end": rstats.get("reached_end") == "1",
        "reader_inflight_zero": rstats.get("inflight_at_exit") == "0",
        "reader_no_timeout": rstats.get("timed_out") == "0",
        "reader_overruns_zero": rstats.get("overruns") == "0",
        "reader_bad_len_zero": rstats.get("bad_len") == "0",
        "verifier_status_pass": rx_summary.get("status") == "PASS",
        "verifier_frames_exact": rx_summary.get("frames_good") == expected_frames,
        "verifier_frames_bad_zero": rx_summary.get("frames_bad") == 0,
        "verifier_seq_gaps_zero": (rx_summary.get("seq_gaps_b0", rx_summary.get("seq_gaps", {}).get("0", -1)) == 0),
        "verifier_incomplete_ts_zero": rx_summary.get("incomplete_timestamps") == 0,
        "safe_stop_executed": len(safe_stop_records) > 0 and all(r.get("ok") for r in safe_stop_records) and (not restart_inhibited),
    }
    overall_pass = all(checks.values())

    with monitor_timing_lock:
        _intervals_sorted = sorted(monitor_intervals_s)
        _poll_durs = list(monitor_poll_durations_s)
        monitor_timing = {
            "configured_interval_s": monitor_interval_s,
            "max_stale_s": monitor_max_stale_s,
            "eff_monitor_timeout_s": eff_monitor_timeout,
            "valid_polls": len(monitor_poll_timestamps),
            "actual_interval_min_s": _intervals_sorted[0] if _intervals_sorted else None,
            "actual_interval_median_s": _intervals_sorted[len(_intervals_sorted) // 2] if _intervals_sorted else None,
            "actual_interval_max_s": _intervals_sorted[-1] if _intervals_sorted else None,
            "actual_interval_mean_s": round(sum(_intervals_sorted) / len(_intervals_sorted), 6) if _intervals_sorted else None,
            "poll_duration_max_s": max(_poll_durs) if _poll_durs else None,
            "max_gap_without_valid_reading_s": round(max_gap_without_valid_s, 6) if (monitor_poll_timestamps or max_gap_without_valid_s > 0.0) else None,
            "fault_to_stop_confirmed_s": fault_to_stop_confirmed_s,
        }

    summary = {
        "tag": tag,
        "status": "PASS" if overall_pass else "FAIL",
        "rx_mode": rx_mode,
        "verifier_mode": verifier_mode,
        "dev_path": dev_path,
        "n_ch": n_ch,
        "duration_s": duration_s,
        "expected_frames": expected_frames,
        "epoch": epoch,
        "wall_elapsed_s": wall_elapsed_s,
        "checks": checks,
        "failed_checks": [k for k, v in checks.items() if not v],
        "abort_reasons": abort_reasons,
        "monitor_timing": monitor_timing,
        "reader_cmd": reader_cmd,
        "verifier_cmd": verifier_cmd,
        "reader_term": reader_term,
        "verifier_term": verifier_term,
        "stream_entered": stream_entered,
        "restart_inhibited": restart_inhibited,
        "cancel_start_record": cancel_start_record,
        "safe_stop_records": safe_stop_records,
        "monitor_cancelled_on_normal_stop": monitor_cancelled_on_normal_stop,
        "reader_log_path": str(reader_log),
        "verifier_log_path": str(verifier_log),
        "rx_json_path": str(rx_json),
        "rx_json_error": rx_json_error,
        "rx_raw_snippet": rx_raw_snippet,
        "reader_parsed": reader_parsed,
        "host_stall_classification": reader_parsed.get("host_stall_classification"),
        "host_trace_summary": host_trace_summary,
        "verifier_summary": rx_summary,
    }
    summary_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="ApertureForge DMA Receive Supervisor")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dev", required=True)
    ap.add_argument("--rx-mode", choices=["sync", "aio"], default="sync")
    ap.add_argument("--verifier", choices=["c", "python"], default="c")
    ap.add_argument("--reader-bin", required=True)
    ap.add_argument("--verifier-bin", required=True)
    ap.add_argument("--n-ch", type=int, required=True)
    ap.add_argument("--duration-s", type=float, required=True)
    ap.add_argument("--expected-frames", type=int, required=True)
    ap.add_argument("--epoch", type=int, default=1)
    ap.add_argument("--fs-tod-hz", type=float, default=10000.0)
    ap.add_argument("--frame-len", type=int, default=8032)
    ap.add_argument("--content-mode", default="nonzero_nonfrozen")
    ap.add_argument("--idle-timeout-s", type=float, default=5.0)
    ap.add_argument("--flush-s", type=float, default=0.25)
    ap.add_argument("--telem-s", type=float, default=1.0)
    ap.add_argument("--wall-grace-s", type=float, default=10.0)
    ap.add_argument("--stop-grace-s", type=float, default=2.0)
    args = ap.parse_args()

    s = run_supervised_capture(
        tag=args.tag,
        out_dir=Path(args.out_dir),
        dev_path=args.dev,
        rx_mode=args.rx_mode,
        verifier_mode=args.verifier,
        reader_bin=Path(args.reader_bin),
        verifier_bin=Path(args.verifier_bin),
        n_ch=args.n_ch,
        duration_s=args.duration_s,
        expected_frames=args.expected_frames,
        epoch=args.epoch,
        fs_tod_hz=args.fs_tod_hz,
        frame_len=args.frame_len,
        content_mode=args.content_mode,
        idle_timeout_s=args.idle_timeout_s,
        flush_s=args.flush_s,
        telem_s=args.telem_s,
        wall_grace_s=args.wall_grace_s,
        stop_grace_s=args.stop_grace_s,
    )
    print(json.dumps({"tag": s["tag"], "status": s["status"], "failed_checks": s["failed_checks"]}))
    return 0 if s["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
