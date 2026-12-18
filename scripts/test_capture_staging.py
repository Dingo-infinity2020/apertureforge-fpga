#!/usr/bin/env python3
"""Offline unit tests for RAM-backed (/dev/shm) capture staging in af_sync_multich.py."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import af_sync_multich as mc  # noqa: E402


class TestCaptureStaging(unittest.TestCase):
    def test_setup_and_flush_normal_rewrites_paths_and_cleans_stage(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out"
            out_dir.mkdir()

            # Small planned slice so disk_usage check passes on any temp fs
            planned = [("start", 0, 9)]
            info = mc._setup_capture_stage(
                tag="ep466_test",
                planned_slices=planned,
                n_ch=8,
                formal_a3=True,
                stage_capture=True,
                stage_capture_root=stage_root,
            )
            self.assertTrue(info["enabled"], info)
            self.assertEqual(info["reason"], "custom_stage_root")
            stage_dir = Path(info["stage_dir"])
            self.assertTrue(stage_dir.is_dir())
            self.assertFalse(info["stage_dir_cleaned"])

            # Simulate capture-time artifacts written inside stage_dir
            (stage_dir / "slices").mkdir()
            slice_p = stage_dir / "slices" / "start.bin"
            slice_p.write_bytes(b"\x5a" * 1024)
            anom_p = stage_dir / "slices" / "anomaly.bin"
            anom_p.write_bytes(b"\xa5" * 256)
            rdr_p = stage_dir / "ep466_test_reader.stderr.log"
            rdr_p.write_text("TELEM ok\n", encoding="utf-8")
            ver_p = stage_dir / "ep466_test_verifier.stderr.log"
            ver_p.write_text("VER ok\n", encoding="utf-8")
            rx_p = stage_dir / "ep466_test_rx.json"
            rx_p.write_text("{\"status\": \"PASS\"}\n", encoding="utf-8")
            ht_p = stage_dir / "ep466_test_host_trace.jsonl"
            ht_p.write_text("{\"max_nr_dirty\": 0}\n", encoding="utf-8")
            sup_p = stage_dir / "ep466_test_summary.json"
            sup = {
                "status": "PASS",
                "reader_log_path": str(rdr_p),
                "verifier_log_path": str(ver_p),
                "rx_json_path": str(rx_p),
                "host_trace_summary": {"jsonl_path": str(ht_p)},
                "verifier_summary": {
                    "slices": [{"name": "start", "path": str(slice_p)}],
                    "anomaly_slice": {"path": str(anom_p)},
                },
            }
            sup_p.write_text(json.dumps(sup), encoding="utf-8")

            # Verify out_dir has ZERO capture artifacts before flush
            self.assertEqual(list(out_dir.iterdir()), [])

            mc._flush_capture_stage(info, out_dir, "ep466_test", sup=sup)

            self.assertTrue(info["flushed"])
            self.assertTrue(info["stage_dir_cleaned"])
            self.assertEqual(info["move_errors"], [])
            self.assertFalse(stage_dir.exists())

            # All files persisted under out_dir
            self.assertTrue((out_dir / "slices" / "start.bin").is_file())
            self.assertTrue((out_dir / "slices" / "anomaly.bin").is_file())
            self.assertTrue((out_dir / "ep466_test_reader.stderr.log").is_file())
            self.assertTrue((out_dir / "ep466_test_host_trace.jsonl").is_file())
            self.assertTrue((out_dir / "ep466_test_summary.json").is_file())

            # All paths in sup and persisted summary.json rewritten to out_dir
            self.assertEqual(sup["reader_log_path"], str(out_dir / "ep466_test_reader.stderr.log"))
            self.assertEqual(sup["host_trace_summary"]["jsonl_path"], str(out_dir / "ep466_test_host_trace.jsonl"))
            self.assertEqual(sup["verifier_summary"]["slices"][0]["path"], str(out_dir / "slices" / "start.bin"))
            self.assertEqual(sup["verifier_summary"]["anomaly_slice"]["path"], str(out_dir / "slices" / "anomaly.bin"))

            persisted_sup = json.loads((out_dir / "ep466_test_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted_sup["reader_log_path"], str(out_dir / "ep466_test_reader.stderr.log"))

            # Idempotent second call does nothing
            mc._flush_capture_stage(info, out_dir, "ep466_test", sup=sup)
            self.assertEqual(info["move_errors"], [])

    def test_unavailable_root_and_disabled_fallback(self) -> None:
        info_off = mc._setup_capture_stage(
            tag="t_off",
            planned_slices=[("start", 0, 9)],
            n_ch=8,
            formal_a3=True,
            stage_capture=False,
            stage_capture_root=None,
        )
        self.assertFalse(info_off["enabled"])
        self.assertEqual(info_off["reason"], "disabled_or_not_needed")

        info_missing = mc._setup_capture_stage(
            tag="t_miss",
            planned_slices=[("start", 0, 9)],
            n_ch=8,
            formal_a3=True,
            stage_capture=True,
            stage_capture_root=Path("/nonexistent_stage_root_af_test"),
        )
        self.assertFalse(info_missing["enabled"])
        self.assertTrue(info_missing["reason"].startswith("stage_root_unavailable:"))

    def test_insufficient_space_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_usage = mock.Mock(free=1024)  # 1 KiB free
            with mock.patch("af_sync_multich.shutil.disk_usage", return_value=fake_usage):
                info = mc._setup_capture_stage(
                    tag="t_small",
                    planned_slices=[("start", 0, 9)],
                    n_ch=8,
                    formal_a3=True,
                    stage_capture=True,
                    stage_capture_root=root,
                )
            self.assertFalse(info["enabled"])
            self.assertTrue(info["reason"].startswith("insufficient_space:"))

    def test_move_error_records_failure_and_keeps_stage_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out"
            out_dir.mkdir()
            info = mc._setup_capture_stage(
                tag="t_err",
                planned_slices=[],
                n_ch=8,
                formal_a3=True,
                stage_capture=True,
                stage_capture_root=stage_root,
            )
            self.assertTrue(info["enabled"])
            stage_dir = Path(info["stage_dir"])
            (stage_dir / "partial.log").write_text("data\n", encoding="utf-8")

            with mock.patch("af_sync_multich.shutil.move", side_effect=OSError("ENOSPC simulated")):
                mc._flush_capture_stage(info, out_dir, "t_err", sup=None)

            self.assertTrue(info["flushed"])
            self.assertTrue(len(info["move_errors"]) >= 1)
            self.assertIn("ENOSPC simulated", info["move_errors"][0])
            # Do NOT delete staged data when move failed!
            self.assertTrue(stage_dir.exists())
            self.assertFalse(info["stage_dir_cleaned"])

    def test_abort_path_flushes_staged_evidence_and_cleans_stage(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out_abort"
            state_dir = root / "state"
            (root / "fake_dev").write_bytes(b"")
            fake_rdr = root / "af_xdma_sync_read"
            fake_ver = root / "af_a0_verify"
            for fp in (fake_rdr, fake_ver):
                fp.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                fp.chmod(0o755)

            class DummyAdapter:
                def __init__(self) -> None:
                    self.trace = []
                    self.dac_banks_verified = []
                    self.min_vccint_v = 0.82
                    self.max_vccint_v = 0.90
                    self.max_temp_c = 75.0
                    self.vccint_warn_v = 0.825
                    self.temp_warn_c = 70.0
                    self.sysmon_warnings = []
                    self.monitor_timeout_s = 1.0
                    self.grace_s = 0.5
                    self.stop_timeout_s = 1.0
                    self.start_timeout_s = 1.0
                    self.cmd_timeout_s = 1.0
                    self.source_counter_errors = []
                    self.enforce_source_window = False
                    self.source_window_samples = None
                    self.source_window_readback = None
                def configure_telemetry(self, *a, **kw): pass
                def configure_thresholds(self, *a, **kw): pass
                def configure_source_window(self, *a, **kw): pass
                def read_baseline(self, epoch): return {"ok": True, "ctrl_idle": True}
                def reset_ku5p_datapath(self, epoch): return {"ok": True, "skipped": True}
                def stop_stream(self, epoch, reason): return True, None
                def check_baseline(self): return True, None
                def check_idle_after_stop(self): return True, None
                def configure_stop_check(self, *a, **kw): pass
                def prepare_rf0(self, epoch): return {"ok": True, "modified": True}
                def start_stream(self, epoch): return True, None
                def cancel_start(self, epoch): return True, None
                def safe_stop(self, epoch, reason): return True, None
                def read_monitor_status(self, elapsed_s): return None
                def has_unreaped_control_child(self): return False
                def finalize_telemetry(self): return {}

            seen_cap_dirs = []
            def fake_sup(**kwargs):
                cap_dir = Path(kwargs["out_dir"])
                seen_cap_dirs.append(cap_dir)
                (cap_dir / "abort_test_reader.stderr.log").write_text("TELEM before abort\n", encoding="utf-8")
                raise mc.ManualStopInterrupt("SIGINT")

            with mock.patch("af_sync_multich.run_supervised_capture", side_effect=fake_sup):
                res = mc.run_sync_multich(
                    tag="abort_test",
                    n_ch=8,
                    out_dir=out_dir,
                    dev_path=str(root / "fake_dev"),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=999,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=DummyAdapter(),
                    formal_a3=False,
                    slice_sec=0.2,
                    stage_capture=True,
                    stage_capture_root=stage_root,
                )

            self.assertEqual(res["status"], "FAIL")
            self.assertEqual(len(seen_cap_dirs), 1, f"res={res}")
            self.assertTrue(str(seen_cap_dirs[0]).startswith(str(stage_root)))
            # Staged dir must be gone and partial log moved to out_dir
            self.assertFalse(seen_cap_dirs[0].exists())
            self.assertTrue((out_dir / "abort_test_reader.stderr.log").is_file())
            self.assertEqual(list(stage_root.iterdir()), [])
            self.assertTrue(res["capture_staging"]["stage_dir_cleaned"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
