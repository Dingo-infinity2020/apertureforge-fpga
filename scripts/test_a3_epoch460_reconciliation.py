#!/usr/bin/env python3
"""Independent Epoch-460 reconciliation, RF threshold, host-stall classification,
and runtime loss-of-lock counterexample suite through the formal run_sync_multich entry.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import af_dma_supervisor as sup_mod
import af_sync_multich as mch

E460_READER_LOG = Path(
    "/home/dingjl/apertureforge/build/cx-thermal-600s-epoch460-20261217-RlcyQQ/"
    "af-sync-8t8r-600s-thermal-diag-epoch460_reader.stderr.log"
)


def _rf_sig_map(ch3_fail: bool = False, per_ch_frames: int = 2000) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for c in range(8):
        out[str(c)] = {
            "slot": (c + 1) * 100,
            "min_mag": 25000.0,
            "checked": per_ch_frames,
            "failures": per_ch_frames if (ch3_fail and c == 3) else 0,
        }
    return out


class _StubAdapter:
    def __init__(
        self,
        *,
        epoch: int = 460,
        pre_stop_tx: Optional[int] = None,
        stop_tx: int = 16000,
        stop_drops: int = 0,
        stop_fault_reg: int = 0x00000008,
        stop_rx_uncorr: int = 0,
        ku5p_after: Optional[Dict[str, Any]] = None,
        monitor_fn=None,
    ) -> None:
        self.expected_version = 0xAF510008
        self.cmd_timeout_s = 2.0
        self.stop_timeout_s = 2.0
        self.monitor_timeout_s = 2.0
        self.grace_s = 0.2
        self.gt_rx_lpm = True
        self.min_vccint_v = 0.820
        self.max_vccint_v = 0.900
        self.max_temp_c = 75.0
        self.vccint_warn_v = 0.825
        self.temp_warn_c = 70.0
        self.telemetry_errors: List[str] = []
        self.sysmon_samples: List[Dict[str, Any]] = [
            {"t_s": 1.0, "stage": "monitor", "temp_c": 67.31, "vccint_v": 0.8242},
        ]
        self.dac_banks_verified = list(range(8))
        self.trace: List[Dict[str, Any]] = []
        self.source_window_expected = 0x800007CF
        self.source_window_readback = 0x800007CF
        self.baseline_regs = {0x0C: 0xAF510008, 0x20: 0, 0x24: 0, 0x2C: 0, 0x50: 0, 0x48: 0x00000008, 0x4C: 0, 0x54: 0, 0x58: 0, 0x5C: 0x020040FF, 0x64: 1}
        self.pre_start_regs = dict(self.baseline_regs)
        if pre_stop_tx is not None:
            self.pre_stop_regs = {
                0x00: ((epoch & 0xFFFF) << 16) | 0xFF89,
                0x0C: 0xAF510008,
                0x20: pre_stop_tx,
                0x24: 0,
                0x34: 0x000000FF,
                0x48: 0x00000008,
                0x4C: 0,
                0x58: 0,
                0x5C: 0x020040FF,
                0x64: 1,
            }
        else:
            self.pre_stop_regs = {}
        self.stop_regs = {
            0x00: ((epoch & 0xFFFF) << 16) | 0x0080,
            0x0C: 0xAF510008,
            0x20: stop_tx,
            0x24: stop_drops,
            0x2C: stop_tx,
            0x50: 0x80000000 | (5999999 if stop_tx > 100000 else 1999),
            0x34: 0x00000000,
            0x48: stop_fault_reg,
            0x4C: 3526842 if (stop_fault_reg & 1) else 0,
            0x54: 0,
            0x58: stop_rx_uncorr,
            0x5C: 0x03D540FF if (stop_fault_reg & 1) else 0x020040FF,
            0x60: 1204758 if (stop_fault_reg & 1) else 0,
            0x64: 1,
        }
        self.stop_action_records = {
            "stop_stream": {"attempted": True, "ok": True},
            "zero_dac": {"attempted": True, "ok": True},
        }
        self._ku5p_after = ku5p_after or {
            "ok": True,
            "ku5p": {
                "usr_access": "0xaf000016",
                "udp_rx_ok": stop_tx,
                "fcs_and_udp_errors": 0,
                "fec_corr": 0,
                "fec_uncorr": 0,
                "bridge_in": stop_tx,
                "bridge_drop": 0,
                "bridge_out": stop_tx,
                "seq_gap": 0,
                "bad_frames": 0,
                "active_rf_mask": 0xFF,
            },
            "conservation": {
                "bridge_inflight_residual": 0,
                "bridge_out_vs_host_tail": 0,
            },
        }
        self._monitor_fn = monitor_fn
        self.stop_called = False
        self.zero_dac_called = False
        self._ku5p_poll_idx = 0

    def configure_telemetry(self, *args: Any, **kwargs: Any) -> None:
        pass

    def has_unreaped_control_child(self, *args: Any, **kwargs: Any) -> bool:
        return False

    def abort_inflight_local_cmd(self, *args: Any, **kwargs: Any) -> None:
        return None

    def issue_start_write(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"ok": True, "rc": 0, "error": None}

    def issue_stop_write_and_readback(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self.stop_called = True
        self.zero_dac_called = True
        return {
            "ok": True,
            "rc": 0,
            "error": None,
            "ctrl": self.stop_regs.get(0x00, 0x0080),
            "ctrl_readback": f"0x{self.stop_regs.get(0x00, 0x0080):08x}",
            "ctrl_idle": True,
            "dac_ctrl": 0,
            "dac_ctrl_readback": "0x00000000",
            "dac_ctrl_zero": True,
            "regs": dict(self.stop_regs),
            "readback": {"ctrl_idle": True, "dac_ctrl_zero": True, "regs": dict(self.stop_regs)},
        }

    def read_monitor_status(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        if self._monitor_fn is not None:
            return self._monitor_fn(*args, **kwargs)
        return {"ok": True, "error": None, "temp_c": 67.31, "vccint_v": 0.8242, "regs": dict(self.baseline_regs)}

    def read_baseline(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"ok": True, "version": "0xaf510008", "rfclk_mhz": 384.002, "cmac_stat": "0x00000007"}

    def reset_ku5p_datapath(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"ok": True, "usr_access": "0xaf000016"}

    def prepare_rf0(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"ok": True}

    def start_stream(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"ok": True}

    def write_enable(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"ok": True}

    def write_stop(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self.stop_called = True
        return {"ok": True, "ctrl_readback": f"0x{self.stop_regs.get(0x00, 0x0080):08x}", "dac_ctrl_readback": "0x00000000", "readback": {"ctrl_idle": True, "dac_ctrl_zero": True, "regs": dict(self.stop_regs)}}

    def monitor_poll(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        if self._monitor_fn is not None:
            return self._monitor_fn(*args, **kwargs)
        return {"ok": True, "error": None, "temp_c": 67.31, "vccint_v": 0.8242}

    def stop_stream(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self.stop_called = True
        return {"ok": True, "drain_stabilized": True, "readback": {"ctrl_idle": True, "dac_ctrl_zero": True, "regs": dict(self.stop_regs)}}

    def zero_dac(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self.zero_dac_called = True
        return {"ok": True}

    def monitor_capture(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        if self._monitor_fn is not None:
            return self._monitor_fn(*args, **kwargs)
        return {"ok": True, "temp_c": 67.31, "vccint_v": 0.8242}

    def read_ku5p_after(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self._ku5p_poll_idx += 1
        res = json.loads(json.dumps(self._ku5p_after))
        if isinstance(res.get("ku5p"), dict):
            res["ku5p"]["status"] = ((self._ku5p_poll_idx & 0xFF) << 4) | 0x1
        return res


def _make_mock_adapter(**kwargs: Any) -> _StubAdapter:
    return _StubAdapter(**kwargs)


def _make_fake_binaries(bin_dir: Path) -> tuple[Path, Path]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake_reader = bin_dir / "af_xdma_sync_reader"
    fake_reader.write_text(
        "#!/usr/bin/env python3\n"
        "import os, signal, sys, time\n"
        "stop = False\n"
        "def _h(s, f):\n"
        "    global stop; stop = True\n"
        "signal.signal(signal.SIGTERM, _h)\n"
        "signal.signal(signal.SIGINT, _h)\n"
        "mode = os.environ.get(\"AF_FAKE_STALL_MODE\", \"normal\")\n"
        "sys.stderr.write(\"READY mode=sync read_sz=131072 strict_align=1 wd_thread=1 mlock=1 reader_cpu=24 writer_cpu=26\\n\")\n"
        "sys.stderr.flush()\n"
        "t0 = time.monotonic()\n"
        "dur = float(os.environ.get(\"AF_FAKE_SLEEP_S\", \"0.25\"))\n"
        "while not stop and (time.monotonic() - t0) < dur:\n"
        "    time.sleep(0.02)\n"
        "if mode == \"inter_read_pause\":\n"
        "    sys.stderr.write(\"TELEM mode=sync t_mono=100.000000 submitted=100 completed=100 inflight=0 ring_hwm=64 last_seq=1599 seq_gaps=0 first_err=none\\n\")\n"
        "    sys.stderr.write(\"TELEM mode=sync t_mono=102.494148 submitted=101 completed=101 inflight=0 ring_hwm=64 last_seq=1615 seq_gaps=0 first_err=none\\n\")\n"
        "    sys.stderr.write(\"GAP_EVENT idx=0 kind=slow_read t_enter=102.493952 t=102.494148 gap_ms=2494.148 read_dur_ms=0.196 user_gap_ms=2493.952 cpu_before=24 cpu_after=24 seq_lo=1600 seq_hi=1615 seq_missing=0 ring_occ=16 nvcsw=100 nivcsw=1 bytes=128512\\n\")\n"
        "    sys.stderr.write(\"GAP_EVENT idx=1 kind=seq_gap t_enter=102.496000 t=102.496070 gap_ms=0.100 read_dur_ms=0.070 user_gap_ms=0.030 cpu_before=24 cpu_after=24 seq_lo=1615 seq_hi=2116 seq_missing=500 ring_occ=64 nvcsw=102 nivcsw=1 bytes=128512\\n\")\n"
        "    sys.stderr.write(\"STATS mode=sync t_start=100.0 t_end=103.0 good=15500 reads=1000 submitted=1000 completed=1000 bad_len=0 short_reads=0 flush_unaligned=0 neg_reads=0 seq_gaps=1 overruns=0 ring_hwm=64 max_gap_ms=2494.148 max_read_dur_ms=0.196 max_user_gap_ms=2493.952 reached_end=0 writer_failed=0 timed_out=0 read_err=0 inflight_at_exit=0 stop_reason=signal first_err=seq_gap\\n\")\n"
        "elif mode == \"slow_read\":\n"
        "    sys.stderr.write(\"GAP_EVENT idx=0 kind=slow_read t_enter=100.100000 t=100.104457 gap_ms=4.483 read_dur_ms=4.457 user_gap_ms=0.026 cpu_before=24 cpu_after=24 seq_lo=1600 seq_hi=1615 seq_missing=0 ring_occ=16 nvcsw=100 nivcsw=1 bytes=128512\\n\")\n"
        "    sys.stderr.write(\"STATS mode=sync t_start=100.0 t_end=100.2 good=16000 reads=1000 submitted=1000 completed=1000 bad_len=0 short_reads=0 flush_unaligned=0 neg_reads=0 seq_gaps=0 overruns=0 ring_hwm=32 max_gap_ms=4.483 max_read_dur_ms=4.457 max_user_gap_ms=0.026 reached_end=1 writer_failed=0 timed_out=0 read_err=0 inflight_at_exit=0 stop_reason=target_reached first_err=none\\n\")\n"
        "elif mode == \"writer_backpressure\":\n"
        "    sys.stderr.write(\"GAP_EVENT idx=0 kind=seq_gap t_enter=100.100000 t=100.100100 gap_ms=0.120 read_dur_ms=0.080 user_gap_ms=0.040 cpu_before=24 cpu_after=24 seq_lo=1600 seq_hi=1606 seq_missing=5 ring_occ=1024 nvcsw=100 nivcsw=1 bytes=128512\\n\")\n"
        "    sys.stderr.write(\"STATS mode=sync t_start=100.0 t_end=100.2 good=15995 reads=1000 submitted=1000 completed=1000 bad_len=0 short_reads=0 flush_unaligned=0 neg_reads=0 seq_gaps=1 overruns=5 ring_hwm=2048 max_gap_ms=0.120 max_read_dur_ms=0.080 max_user_gap_ms=0.040 reached_end=0 writer_failed=0 timed_out=0 read_err=0 inflight_at_exit=0 stop_reason=overrun first_err=ring_overrun\\n\")\n"
        "else:\n"
        "    sys.stderr.write(\"STATS mode=sync t_start=100.0 t_end=100.2 good=16000 reads=1000 submitted=1000 completed=1000 bad_len=0 short_reads=0 flush_unaligned=0 neg_reads=0 seq_gaps=0 overruns=0 ring_hwm=32 max_gap_ms=0.200 max_read_dur_ms=0.150 max_user_gap_ms=0.050 reached_end=1 writer_failed=0 timed_out=0 read_err=0 inflight_at_exit=0 stop_reason=target_reached first_err=none\\n\")\n"
        "sys.stderr.flush()\n"
        "sys.exit(0 if mode in (\"normal\", \"slow_read\") else 1)\n",
        encoding="utf-8",
    )
    fake_reader.chmod(0o755)

    fake_verifier = bin_dir / "af_sync_verifier"
    fake_verifier.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "out_json = None\n"
        "args = sys.argv[1:]\n"
        "for i, a in enumerate(args):\n"
        "    if a in (\"--out\", \"--json-out\") and i + 1 < len(args):\n"
        "        out_json = args[i + 1]\n"
        "sys.stdin.read()\n"
        "mode = os.environ.get(\"AF_FAKE_STALL_MODE\", \"normal\")\n"
        "fg = 16000 if mode in (\"normal\", \"slow_read\") else (15500 if mode == \"inter_read_pause\" else 15995)\n"
        "sg = 0 if mode in (\"normal\", \"slow_read\") else 1\n"
        "payload = {\n"
        "    \"status\": \"PASS\" if mode in (\"normal\", \"slow_read\") else \"FAIL\",\n"
        "    \"frames_good\": fg, \"frames_bad\": 0, \"seq_gaps_b0\": sg, \"incomplete_timestamps\": 0,\n"
        "    \"first_sample_idx\": 0, \"last_sample_idx\": 1999,\n"
        "    \"rf_signature_per_ch\": {str(c): {\"slot\": (c+1)*100, \"min_mag\": 25000.0, \"checked\": 2000, \"failures\": 0} for c in range(8)},\n"
        "}\n"
        "if out_json:\n"
        "    with open(out_json, \"w\", encoding=\"utf-8\") as fh:\n"
        "        json.dump(payload, fh)\n"
        "sys.exit(0 if payload[\"status\"] == \"PASS\" else 1)\n",
        encoding="utf-8",
    )
    fake_verifier.chmod(0o755)
    return fake_reader, fake_verifier


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    fake_reader, fake_verifier = _make_fake_binaries(out_root / "bin")

    results: List[Dict[str, Any]] = []

    def rec(name: str, ok: bool, detail: Dict[str, Any]) -> None:
        results.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"[{"PASS" if ok else "FAIL"}] {name}: {json.dumps(detail, ensure_ascii=False)[:260]}")

    # ------------------------------------------------------------------
    # Case 1: Normal lossless PASS
    # ------------------------------------------------------------------
    c1_dir = out_root / "01_normal_lossless_pass"
    adap1 = _make_mock_adapter(epoch=461, pre_stop_tx=16000, stop_tx=16000)
    sup1 = {
        "status": "PASS", "stream_entered": True, "abort_reasons": [],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x01cd0080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {"status": "PASS", "frames_good": 16000, "frames_bad": 0, "seq_gaps_b0": 0, "incomplete_timestamps": 0, "first_sample_idx": 0, "last_sample_idx": 1999, "rf_signature_per_ch": _rf_sig_map(False, 2000)},
        "reader_parsed": {"stats": {"good": "16000", "overruns": "0", "ring_hwm": "64"}, "gap_events": []},
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "stop_elapsed_s": 0.3,
    }
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup1):
        r1 = mch.run_sync_multich(
            tag="c01", n_ch=8, out_dir=c1_dir, state_dir=c1_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=461, duration_s=0.2, dry_run=True, adapter=adap1,
            physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
            expected_start_sample_idx=0, expected_end_sample_idx=1999, min_duration_s=0.05, max_duration_s=10.0, min_rate_pps=1000.0, max_rate_pps=200000.0, expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
        )
    w1 = r1.get("window_vs_tail_drops") or {}
    ok1 = (
        r1.get("status") == "PASS"
        and w1.get("tail_drop_attribution_status") == "verified_zero"
        and w1.get("estimated_post_stop_tail_drops") == 0
        and w1.get("confirmed_mid_capture_drops") == 0
        and w1.get("unattributable_drops") == 0
        and w1.get("early_stop_uncovered_frames") == 0
    )
    rec("01_normal_lossless_pass", ok1, {"status": r1.get("status"), "wvt": w1})

    # ------------------------------------------------------------------
    # Case 2: 32 frames provable post-stop tail (with split boundary) + sensitivity check
    # ------------------------------------------------------------------
    c2_dir = out_root / "02_provable_32_post_stop_tail"
    ku2 = {
        "ok": True,
        "ku5p": {"usr_access": "0xaf000016", "udp_rx_ok": 16032, "fcs_and_udp_errors": 0, "fec_corr": 0, "fec_uncorr": 0, "bridge_in": 16032, "bridge_drop": 32, "bridge_out": 16000, "seq_gap": 0, "bad_frames": 0, "active_rf_mask": 0xFF},
        "conservation": {"bridge_inflight_residual": 0, "bridge_out_vs_host_tail": 0},
    }
    adap2 = _make_mock_adapter(epoch=462, pre_stop_tx=16000, stop_tx=16032, ku5p_after=ku2)
    sup2 = json.loads(json.dumps(sup1))
    sup2["safe_stop_records"] = [{"readback": {"ctrl_readback": "0x01ce0080", "dac_ctrl_readback": "0x00000000"}}]
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup2):
        r2 = mch.run_sync_multich(
            tag="c02", n_ch=8, out_dir=c2_dir, state_dir=c2_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=462, duration_s=0.2, dry_run=True, adapter=adap2,
            physical_dac_banks=8, formal_a3=False, require_ku5p_check=True,
        )
    w2 = r2.get("window_vs_tail_drops") or {}
    # Sensitivity: without split boundary, the exact same 32 drops MUST become unknown!
    c2b_dir = out_root / "02b_no_boundary_32_unknown"
    adap2b = _make_mock_adapter(epoch=462, pre_stop_tx=None, stop_tx=16032, ku5p_after=ku2)
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup2):
        r2b = mch.run_sync_multich(
            tag="c02b", n_ch=8, out_dir=c2b_dir, state_dir=c2b_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=462, duration_s=0.2, dry_run=True, adapter=adap2b,
            physical_dac_banks=8, formal_a3=False, require_ku5p_check=True,
        )
    w2b = r2b.get("window_vs_tail_drops") or {}
    ok2 = (
        w2.get("tail_drop_attribution_status") == "verified_split_boundary"
        and w2.get("verified_post_stop_tail_drops") == 32
        and w2.get("estimated_post_stop_tail_drops") == 32
        and w2.get("unattributable_drops") == 0
        and w2b.get("tail_drop_attribution_status") == "unknown"
        and w2b.get("estimated_post_stop_tail_drops") is None
        and w2b.get("unattributable_drops") == 32
    )
    rec("02_provable_32_post_stop_tail", ok2, {"with_boundary": w2, "without_boundary_status": w2b.get("tail_drop_attribution_status"), "without_boundary_est": w2b.get("estimated_post_stop_tail_drops")})

    # ------------------------------------------------------------------
    # Case 3: 500 frames unattributable (no boundary, no seq_gap proof)
    # ------------------------------------------------------------------
    c3_dir = out_root / "03_unattributable_500_frames"
    ku3 = {
        "ok": False,
        "ku5p": {"usr_access": "0xaf000016", "udp_rx_ok": 16000, "fcs_and_udp_errors": 0, "fec_corr": 0, "fec_uncorr": 0, "bridge_in": 16000, "bridge_drop": 500, "bridge_out": 15500, "seq_gap": 0, "bad_frames": 0, "active_rf_mask": 0xFF},
        "conservation": {"bridge_inflight_residual": 0, "bridge_out_vs_host_tail": 0},
        "error": "unexplained_bridge_drop:500",
    }
    adap3 = _make_mock_adapter(epoch=463, pre_stop_tx=None, stop_tx=16000, ku5p_after=ku3)
    sup3 = json.loads(json.dumps(sup1))
    sup3["status"] = "FAIL"
    sup3["verifier_summary"]["status"] = "FAIL"
    sup3["verifier_summary"]["frames_good"] = 15500
    sup3["safe_stop_records"] = [{"readback": {"ctrl_readback": "0x01cf0080", "dac_ctrl_readback": "0x00000000"}}]
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup3):
        r3 = mch.run_sync_multich(
            tag="c03", n_ch=8, out_dir=c3_dir, state_dir=c3_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=463, duration_s=0.2, dry_run=True, adapter=adap3,
            physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
            expected_start_sample_idx=0, expected_end_sample_idx=1999, min_duration_s=0.05, max_duration_s=10.0, min_rate_pps=1000.0, max_rate_pps=200000.0, expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
        )
    w3 = r3.get("window_vs_tail_drops") or {}
    ok3 = (
        r3.get("status") == "FAIL"
        and w3.get("tail_drop_attribution_status") == "unknown"
        and w3.get("estimated_post_stop_tail_drops") is None
        and w3.get("confirmed_mid_capture_drops") == 0
        and w3.get("unattributable_drops") == 500
    )
    rec("03_unattributable_500_frames", ok3, {"status": r3.get("status"), "wvt": w3})

    # ------------------------------------------------------------------
    # Case 4: Epoch 460 exact early-stop reconciliation (parsing real frozen E460 reader log!)
    # ------------------------------------------------------------------
    c4_dir = out_root / "04_epoch460_early_stop_reconciliation"
    e460_parsed = sup_mod.parse_reader_log(E460_READER_LOG)
    ku4 = {
        "ok": False,
        "ku5p": {
            "usr_access": "0xaf000016", "udp_rx_ok": 28760568, "fcs_and_udp_errors": 7,
            "fec_corr": 0, "fec_uncorr": 3, "bridge_in": 28760561, "bridge_drop": 212656,
            "bridge_out": 28547905, "seq_gap": 12, "bad_frames": 0, "active_rf_mask": 0xFF,
        },
        "conservation": {"bridge_inflight_residual": 0, "bridge_out_vs_host_tail": 0},
        "error": "ku5p_counter_check_failed:epoch460_fixture",
    }
    adap4 = _make_mock_adapter(
        epoch=460, pre_stop_tx=None, stop_tx=28760568, stop_drops=264,
        stop_fault_reg=0x0001000D, stop_rx_uncorr=7, ku5p_after=ku4,
    )
    sup4 = {
        "status": "FAIL", "stream_entered": True,
        "abort_reasons": ["monitor_abort:t510_latched_fault:0x0001000d:align_lost=True:dp_rst=False:new_cnt=1:first_sidx=3526842"],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x01cc0080", "dac_ctrl_readback": "0x00000000"}}],
        "verifier_summary": {
            "status": "FAIL", "frames_good": 28547905, "frames_bad": 0, "seq_gaps_b0": 12,
            "incomplete_timestamps": 8, "first_sample_idx": 0, "last_sample_idx": 3595103,
            "first_anomaly": "frame=3: rf_stimulus_mismatch ch=3 slot=400 own_mag=21878.6 min=25000.0",
            "rf_signature_per_ch": _rf_sig_map(True, 3568487),
        },
        "reader_parsed": e460_parsed,
        "host_stall_classification": e460_parsed.get("host_stall_classification"),
        "reader_term": {"returncode": 1, "still_alive": False},
        "verifier_term": {"returncode": 1, "still_alive": False},
        "stop_elapsed_s": 5.2188,
    }
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup4):
        r4 = mch.run_sync_multich(
            tag="c04_e460", n_ch=8, out_dir=c4_dir, state_dir=c4_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=460, duration_s=600.0, dry_run=True, adapter=adap4,
            physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
            expected_start_sample_idx=0, expected_end_sample_idx=5999999, min_duration_s=100.0, max_duration_s=1000.0, min_rate_pps=1000.0, max_rate_pps=200000.0, expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
        )
    w4 = r4.get("window_vs_tail_drops") or {}
    hs4 = r4.get("host_stall_classification") or {}
    ok4 = (
        r4.get("status") == "FAIL"
        and w4.get("tail_drop_attribution_status") == "unknown"
        and w4.get("estimated_post_stop_tail_drops") is None
        and w4.get("in_window_missing_frames") == 212663
        and w4.get("confirmed_mid_capture_drops") == 212663
        and w4.get("unattributable_drops") == 0
        and w4.get("early_stop_uncovered_frames") == 19239432
        and hs4.get("inter_read_pause_count") == 4
        and hs4.get("inter_read_pause_post_telem_count") == 4
        and hs4.get("slow_read_count") == 2
        and hs4.get("writer_backpressure_count") == 0
        and r4.get("checks", {}).get("stop_ctrl_idle") is True
        and r4.get("checks", {}).get("stop_dac_ctrl_zeroed") is True
    )
    rec("04_epoch460_early_stop_reconciliation", ok4, {"wvt": w4, "hs_counts": {k: hs4.get(k) for k in ["primary_host_stall_class", "inter_read_pause_count", "inter_read_pause_post_telem_count", "slow_read_count", "writer_backpressure_count", "seq_gap_missing_total"]}})

    # ------------------------------------------------------------------
    # Case 5: Channel 4 (ch=3, slot 400) below 25,000 threshold (zero drops)
    # ------------------------------------------------------------------
    c5_dir = out_root / "05_ch3_rf_below_25000"
    adap5 = _make_mock_adapter(epoch=465, pre_stop_tx=16000, stop_tx=16000)
    sup5 = json.loads(json.dumps(sup1))
    sup5["status"] = "FAIL"
    sup5["verifier_summary"]["status"] = "FAIL"
    sup5["verifier_summary"]["first_anomaly"] = "frame=3: rf_stimulus_mismatch ch=3 slot=400 own_mag=21878.6 min=25000.0"
    sup5["verifier_summary"]["rf_signature_per_ch"] = _rf_sig_map(True, 2000)
    sup5["safe_stop_records"] = [{"readback": {"ctrl_readback": "0x01d10080", "dac_ctrl_readback": "0x00000000"}}]
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup5):
        r5 = mch.run_sync_multich(
            tag="c05", n_ch=8, out_dir=c5_dir, state_dir=c5_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=465, duration_s=0.2, dry_run=True, adapter=adap5,
            physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
            expected_start_sample_idx=0, expected_end_sample_idx=1999, min_duration_s=0.05, max_duration_s=10.0, min_rate_pps=1000.0, max_rate_pps=200000.0, expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
        )
    ok5 = (
        r5.get("status") == "FAIL"
        and r5.get("checks", {}).get("formal_a3_rf_signatures_ok") is False
        and "formal_a3_rf_signatures_ok" in (r5.get("failed_checks") or [])
        and "ch=3 slot=400" in str((r5.get("supervisor_summary") or {}).get("verifier_summary", {}).get("first_anomaly", ""))
    )
    rec("05_ch3_rf_below_25000_threshold", ok5, {"status": r5.get("status"), "failed_checks": r5.get("failed_checks")})

    # ------------------------------------------------------------------
    # Case 6a/6b/6c: Real formal entry + HostProcTracer offline injection distinguishing
    # inter_read_pause vs slow_read vs writer_backpressure
    # ------------------------------------------------------------------
    for sub_id, mode_name, exp_cls, exp_status in [
        ("06a_host_stall_inter_read_pause", "inter_read_pause", "inter_read_pause", "FAIL"),
        ("06b_host_stall_slow_read", "slow_read", "slow_read", "PASS"),
        ("06c_host_stall_writer_backpressure", "writer_backpressure", "writer_backpressure", "FAIL"),
    ]:
        c6_dir = out_root / sub_id
        ku6_drop = 0 if mode_name == "slow_read" else (500 if mode_name == "inter_read_pause" else 5)
        ku6_out = 16000 - ku6_drop
        ku6 = {
            "ok": (ku6_drop == 0),
            "ku5p": {"usr_access": "0xaf000016", "udp_rx_ok": 16000, "fcs_and_udp_errors": 0, "fec_corr": 0, "fec_uncorr": 0, "bridge_in": 16000, "bridge_drop": ku6_drop, "bridge_out": ku6_out, "seq_gap": 0 if ku6_drop == 0 else 1, "bad_frames": 0, "active_rf_mask": 0xFF},
            "conservation": {"bridge_inflight_residual": 0, "bridge_out_vs_host_tail": 0},
        }
        adap6 = _make_mock_adapter(epoch=466, pre_stop_tx=16000 if ku6_drop == 0 else None, stop_tx=16000, ku5p_after=ku6)
        old_env = os.environ.get("AF_FAKE_STALL_MODE")
        os.environ["AF_FAKE_STALL_MODE"] = mode_name
        try:
            r6 = mch.run_sync_multich(
                tag=sub_id, n_ch=8, out_dir=c6_dir, state_dir=c6_dir / "state", dev_path="/dev/null",
                reader_bin=fake_reader, verifier_bin=fake_verifier,
                epoch=466, duration_s=0.2, dry_run=True, adapter=adap6,
                physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
                expected_start_sample_idx=0, expected_end_sample_idx=1999, min_duration_s=0.05, max_duration_s=10.0, min_rate_pps=1000.0, max_rate_pps=200000.0, expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
                
            )
        finally:
            if old_env is None:
                os.environ.pop("AF_FAKE_STALL_MODE", None)
            else:
                os.environ["AF_FAKE_STALL_MODE"] = old_env
        hs6 = r6.get("host_stall_classification") or {}
        ht6 = r6.get("host_trace_summary") or {}
        ok6 = (
            r6.get("status") == exp_status
            and hs6.get("primary_host_stall_class") == exp_cls
            and ht6.get("enabled") is True
            and (ht6.get("samples") or 0) >= 1
            and Path(ht6.get("path", "")).is_file()
        )
        rec(sub_id, ok6, {"status": r6.get("status"), "primary_class": hs6.get("primary_host_stall_class"), "trace_samples": ht6.get("samples"), "wvt_status": (r6.get("window_vs_tail_drops") or {}).get("tail_drop_attribution_status")})

    # ------------------------------------------------------------------
    # Case 7: Runtime loss-of-lock triggers safe stop through real supervisor
    # ------------------------------------------------------------------
    c7_dir = out_root / "07_runtime_loss_of_lock_safe_stop"
    adap7 = _make_mock_adapter(epoch=467, pre_stop_tx=None, stop_tx=12000, stop_drops=264, stop_fault_reg=0x0001000D, stop_rx_uncorr=7)
    poll_calls = {"n": 0}
    def _mon_poll(*args, **kwargs):
        poll_calls["n"] += 1
        if poll_calls["n"] >= 1:
            return {"ok": False, "error": "t510_latched_fault:0x0001000d:align_lost=True:dp_rst=False:new_cnt=1:first_sidx=3526842"}
        return {"ok": True, "error": None}
    adap7._monitor_fn = _mon_poll
    os.environ["AF_FAKE_STALL_MODE"] = "normal"
    os.environ["AF_FAKE_SLEEP_S"] = "3.0"
    try:
        r7 = mch.run_sync_multich(
            tag="c07_lol", n_ch=8, out_dir=c7_dir, state_dir=c7_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=467, duration_s=0.2, dry_run=True, adapter=adap7,
            physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
            expected_start_sample_idx=0, expected_end_sample_idx=1999, min_duration_s=0.05, max_duration_s=10.0, min_rate_pps=1000.0, max_rate_pps=200000.0, expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
            monitor_interval_s=0.05,
            
        )
    finally:
        os.environ.pop("AF_FAKE_STALL_MODE", None)
        os.environ.pop("AF_FAKE_SLEEP_S", None)
    ok7 = (
        r7.get("status") == "FAIL"
        and any("t510_latched_fault" in str(x) for x in (r7.get("abort_reasons") or []))
        and r7.get("checks", {}).get("safe_stop_executed") is True
        and r7.get("checks", {}).get("stop_source_confirmed") is True
        and r7.get("checks", {}).get("t510_fault_regs_ok") is False
        and r7.get("checks", {}).get("stop_dac_ctrl_zeroed") is True
        and r7.get("checks", {}).get("t510_fault_regs_ok") is False
        and r7.get("restart_inhibited") is False
        and (r7.get("supervisor_summary") or {}).get("reader_term", {}).get("still_alive") is False
        and (r7.get("supervisor_summary") or {}).get("verifier_term", {}).get("still_alive") is False
    )
    rec("07_runtime_loss_of_lock_safe_stop", ok7, {"status": r7.get("status"), "aborts": r7.get("abort_reasons"), "stop_source_confirmed": r7.get("checks", {}).get("stop_source_confirmed"), "t510_fault_regs_ok": r7.get("checks", {}).get("t510_fault_regs_ok"), "stop_dac_zero": r7.get("checks", {}).get("stop_dac_ctrl_zeroed")})

    # ------------------------------------------------------------------
    # Case 8 (S4): Real Epoch 468 source-drop window accounting counterexample
    #   expected=48,000,000, last_sample_idx=5,579,956 -> sample_based_uncovered=3,360,344
    #   source_fifo_drops=240, source_tx_packets=44,639,416, ku5p_fcs_and_udp_errors=4
    #   frames_good=44,639,412 -> generated_but_lost=244, sent_packet_uncovered=3,360,584
    #   244 + 3,360,344 == 3,360,588 == 48,000,000 - 44,639,412 (no double-counting!)
    # ------------------------------------------------------------------
    c8_dir = out_root / "08_epoch468_source_drop_reconciliation"
    c8_dir.mkdir(parents=True, exist_ok=True)
    ku_after_468 = {
        "ok": False,
        "ku5p": {
            "usr_access": "0xaf000016",
            "udp_rx_ok": 44639412,
            "fcs_and_udp_errors": 4,
            "fec_corr": 0,
            "fec_uncorr": 3,
            "bridge_in": 44639412,
            "bridge_out": 44639412,
            "bridge_drop": 0,
            "seq_gap": 0,
            "bad_frames": 0,
            "active_rf_mask": 0x00FF,
        },
        "conservation": {
            "bridge_inflight_residual": 0,
            "bridge_out_vs_host_tail": 0,
        },
        "error": "ku5p_counter_check_failed:epoch468_fixture",
    }
    adap8 = _make_mock_adapter(
        epoch=468,
        pre_stop_tx=None,
        stop_tx=44639416,
        stop_drops=240,
        stop_fault_reg=0x0001000D,
        stop_rx_uncorr=7,
        ku5p_after=ku_after_468,
    )
    sup_468 = {
        "status": "FAIL",
        "stream_entered": True,
        "abort_reasons": ["monitor_abort:t510_latched_fault:0x0001000d:align_lost=True:first_sidx=5510222"],
        "checks": {"safe_stop_executed": True, "safe_stop_confirmed": True, "stop_ctrl_idle": True},
        "safe_stop_records": [{"readback": {"ctrl_readback": "0x01d40080", "dac_ctrl_readback": "0x00000000"}}],
        "reader_term": {"returncode": 0, "still_alive": False},
        "verifier_term": {"returncode": 0, "still_alive": False},
        "reader_parsed": {"frames_written": 44639412, "max_gap_ms": 3430.388},
        "verifier_summary": {
            "status": "FAIL",
            "frames_good": 44639412,
            "frames_bad": 0,
            "first_sample_idx": 0,
            "last_sample_idx": 5579956,
            "rf_signature_per_ch": _rf_sig_map(True, 5579926),
        },
    }
    (c8_dir / "stage_root").mkdir(parents=True, exist_ok=True)
    with mock.patch.object(mch, "run_supervised_capture", return_value=sup_468):
        r8 = mch.run_sync_multich(
            tag="c08_epoch468", n_ch=8, out_dir=c8_dir, state_dir=c8_dir / "state", dev_path="/dev/null",
            reader_bin=fake_reader, verifier_bin=fake_verifier,
            epoch=468, duration_s=600.0, dry_run=True, adapter=adap8,
            physical_dac_banks=8, formal_a3=True, require_ku5p_check=True,
            expected_start_sample_idx=0, expected_end_sample_idx=5999999,
            min_duration_s=582.0, max_duration_s=618.0, min_rate_pps=78000.0, max_rate_pps=82000.0,
            expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
            stage_capture=True, stage_capture_root=c8_dir / "stage_root",
        )
    wvt8 = r8.get("window_vs_tail_drops") or {}
    ok8 = (
        r8.get("status") == "FAIL"
        and wvt8.get("source_fifo_drops") == 240
        and wvt8.get("in_window_missing_frames") == 4
        and wvt8.get("generated_but_lost_frames") == 244
        and wvt8.get("sent_packet_uncovered_frames") == 3360584
        and wvt8.get("sample_based_uncovered_frames") == 3360344
        and wvt8.get("total_missing_from_expected_frames") == 3360588
        and wvt8.get("source_drop_accounting_balanced") is True
        and wvt8.get("tail_drop_attribution_status") == "unknown"
    )
    rec("08_epoch468_source_drop_reconciliation", ok8, {
        "source_fifo_drops": wvt8.get("source_fifo_drops"),
        "in_window_missing_frames": wvt8.get("in_window_missing_frames"),
        "generated_but_lost_frames": wvt8.get("generated_but_lost_frames"),
        "sent_packet_uncovered_frames": wvt8.get("sent_packet_uncovered_frames"),
        "sample_based_uncovered_frames": wvt8.get("sample_based_uncovered_frames"),
        "total_missing_from_expected_frames": wvt8.get("total_missing_from_expected_frames"),
        "source_drop_accounting_balanced": wvt8.get("source_drop_accounting_balanced"),
        "tail_drop_attribution_status": wvt8.get("tail_drop_attribution_status"),
    })

    passed = sum(1 for x in results if x["ok"])
    summary = {"total": len(results), "passed": passed, "failed": len(results) - passed, "cases": results}
    (out_root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"SUMMARY: {passed}/{len(results)} PASS -> {out_root / 'summary.json'}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
