#!/usr/bin/env python3
"""Offline unit tests for RAM-backed (/dev/shm) capture staging in af_sync_multich.py."""
from __future__ import annotations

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


def _make_dummy_bins(root: Path) -> tuple[Path, Path, Path]:
    dev_p = root / "fake_dev"
    dev_p.write_bytes(b"")
    fake_rdr = root / "af_xdma_sync_read"
    fake_ver = root / "af_a0_verify"
    for fp in (fake_rdr, fake_ver):
        fp.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fp.chmod(0o755)
    return dev_p, fake_rdr, fake_ver


class _BaseDummyAdapter:
    def __init__(self, *, stop_ok: bool = True, unreaped: bool = False) -> None:
        self.trace = []
        self.dac_banks_verified = []
        self.min_vccint_v = 0.82
        self.max_vccint_v = 0.90
        self.max_temp_c = 75.0
        self.vccint_warn_v = 0.825
        self.temp_warn_c = 70.0
        self.sysmon_warnings = []
        self.sysmon_samples = []
        self.monitor_timeout_s = 1.0
        self.grace_s = 0.2
        self.stop_timeout_s = 1.0
        self.cmd_timeout_s = 1.0
        self.source_counter_errors = []
        self.baseline_regs = {}
        self.stop_regs = {}
        self.baseline_called = 0
        self.stop_events: list[str] = []
        self._stop_ok = stop_ok
        self._unreaped = unreaped

    def configure_telemetry(self, *a, **kw): pass
    def read_baseline(self, epoch):
        self.baseline_called += 1
        return {"ok": True, "ctrl_idle": True}
    def reset_ku5p_datapath(self, epoch): return {"ok": True, "skipped": True}
    def prepare_rf0(self, epoch): return {"ok": True, "modified": True}
    def abort_inflight_local_cmd(self): return {"aborted": False}
    def issue_stop_write_and_readback(self, epoch, idle_word, reason):
        self.stop_events.append(str(reason))
        if not self._stop_ok:
            return {"ok": False, "error": "stop_cmd_failed:simulated"}
        return {"ok": True, "ctrl_readback": f"0x{idle_word:08x}", "dac_ctrl_readback": "0x00000000"}
    def has_unreaped_control_child(self): return self._unreaped
    def read_ku5p_after(self, **kwargs): return {"ok": True, "skipped": True}


class TestCaptureStaging(unittest.TestCase):
    def test_setup_and_flush_normal_verifies_sha256_rewrites_paths_and_cleans_stage(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out"
            out_dir.mkdir()

            planned = [("start", 0, 9)]
            info = mc._setup_capture_stage(
                tag="ep466_test",
                planned_slices=planned,
                n_ch=8,
                formal_a3=True,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out_dir,
            )
            self.assertTrue(info["enabled"], info)
            self.assertEqual(info["reason"], "custom_stage_root")
            stage_dir = Path(info["stage_dir"])
            self.assertTrue(stage_dir.is_dir())
            self.assertFalse(info["stage_dir_cleaned"])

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
            self.assertEqual(list(out_dir.iterdir()), [])

            mc._flush_capture_stage(info, out_dir, "ep466_test", sup=sup)

            self.assertTrue(info["flushed"])
            self.assertTrue(info["stage_dir_cleaned"])
            self.assertEqual(info["move_errors"], [])
            self.assertFalse(stage_dir.exists())
            # Verify pre/post SHA-256 recorded and verified for all moved files
            self.assertIn("slices/start.bin", info["file_hashes"])
            fh = info["file_hashes"]["slices/start.bin"]
            self.assertTrue(fh["verified"])
            self.assertEqual(fh["pre_move_sha256"], fh["post_move_sha256"])
            self.assertEqual(fh["size_bytes"], 1024)

            self.assertEqual(sup["reader_log_path"], str(out_dir / "ep466_test_reader.stderr.log"))
            self.assertEqual(sup["host_trace_summary"]["jsonl_path"], str(out_dir / "ep466_test_host_trace.jsonl"))
            self.assertEqual(sup["verifier_summary"]["slices"][0]["path"], str(out_dir / "slices" / "start.bin"))
            self.assertEqual(sup["verifier_summary"]["anomaly_slice"]["path"], str(out_dir / "slices" / "anomaly.bin"))

            persisted_sup = json.loads((out_dir / "ep466_test_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted_sup["reader_log_path"], str(out_dir / "ep466_test_reader.stderr.log"))

            # Idempotent second call
            mc._flush_capture_stage(info, out_dir, "ep466_test", sup=sup)
            self.assertEqual(info["move_errors"], [])

    def test_pre_hardware_rejection_on_insufficient_space_bad_root_and_non_tmpfs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dev_p, fake_rdr, fake_ver = _make_dummy_bins(root)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            state_dir = root / "state"

            # 1. Nonexistent stage root -> rejected BEFORE read_baseline
            ad1 = _BaseDummyAdapter()
            r1 = mc.run_sync_multich(
                tag="rej_missing",
                n_ch=8,
                out_dir=root / "out1",
                dev_path=str(dev_p),
                reader_bin=fake_rdr,
                verifier_bin=fake_ver,
                epoch=801,
                duration_s=1.0,
                dry_run=True,
                state_dir=state_dir,
                adapter=ad1,  # type: ignore[arg-type]
                stage_capture=True,
                stage_capture_root=Path("/nonexistent_stage_root_af_test"),
            )
            self.assertEqual(r1["status"], "FAIL")
            self.assertTrue(any("capture_staging_precheck_failed:stage_root_unavailable" in str(x) for x in r1.get("abort_reasons", [])), r1)
            self.assertEqual(ad1.baseline_called, 0)

            # 2. Insufficient staging space -> rejected BEFORE read_baseline
            ad2 = _BaseDummyAdapter()
            with mock.patch("af_sync_multich.shutil.disk_usage", return_value=mock.Mock(free=1024)):
                r2 = mc.run_sync_multich(
                    tag="rej_small_shm",
                    n_ch=8,
                    out_dir=root / "out2",
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=802,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=ad2,  # type: ignore[arg-type]
                    stage_capture=True,
                    stage_capture_root=stage_root,
                )
            self.assertEqual(r2["status"], "FAIL")
            self.assertTrue(any("insufficient_space" in str(x) for x in r2.get("abort_reasons", [])), r2)
            self.assertEqual(ad2.baseline_called, 0)

            # 3. Insufficient destination disk space -> rejected BEFORE read_baseline
            ad3 = _BaseDummyAdapter()
            def fake_du(p):
                if str(p) == str(stage_root):
                    return mock.Mock(free=100 * 1024**3)
                return mock.Mock(free=1024)
            with mock.patch("af_sync_multich.shutil.disk_usage", side_effect=fake_du):
                r3 = mc.run_sync_multich(
                    tag="rej_small_dest",
                    n_ch=8,
                    out_dir=root / "out3",
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=803,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=ad3,  # type: ignore[arg-type]
                    stage_capture=True,
                    stage_capture_root=stage_root,
                )
            self.assertEqual(r3["status"], "FAIL")
            self.assertTrue(any("insufficient_dest_space" in str(x) for x in r3.get("abort_reasons", [])), r3)
            self.assertEqual(ad3.baseline_called, 0)

            # 4. Non-tmpfs root when require_tmpfs=True -> rejected BEFORE read_baseline
            ad4 = _BaseDummyAdapter()
            with mock.patch("af_sync_multich._get_mount_fstype", return_value="ext4"):
                r4 = mc.run_sync_multich(
                    tag="rej_ext4",
                    n_ch=8,
                    out_dir=root / "out4",
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=804,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=ad4,  # type: ignore[arg-type]
                    stage_capture=True,
                    stage_capture_root=stage_root,
                    require_tmpfs=True,
                )
            self.assertEqual(r4["status"], "FAIL")
            self.assertTrue(any("stage_root_not_tmpfs" in str(x) for x in r4.get("abort_reasons", [])), r4)
            self.assertEqual(ad4.baseline_called, 0)

    def test_existing_target_never_overwritten_and_unmoved_paths_not_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out"
            out_dir.mkdir()
            (out_dir / "existing.log").write_text("KEEP_ORIGINAL\n", encoding="utf-8")

            info = mc._setup_capture_stage(
                tag="t_no_clobber",
                planned_slices=[],
                n_ch=8,
                formal_a3=True,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out_dir,
            )
            stage_dir = Path(info["stage_dir"])
            staged_exist = stage_dir / "existing.log"
            staged_exist.write_text("NEW_STAGED\n", encoding="utf-8")
            staged_ok = stage_dir / "ok.log"
            staged_ok.write_text("OK_DATA\n", encoding="utf-8")
            sup = {
                "reader_log_path": str(staged_exist),
                "verifier_log_path": str(staged_ok),
            }

            mc._flush_capture_stage(info, out_dir, "t_no_clobber", sup=sup)

            # Original destination file untouched; staged file preserved; stage_dir NOT deleted
            self.assertEqual((out_dir / "existing.log").read_text(encoding="utf-8"), "KEEP_ORIGINAL\n")
            self.assertTrue(staged_exist.is_file())
            self.assertTrue(stage_dir.exists())
            self.assertFalse(info["stage_dir_cleaned"])
            self.assertTrue(any("target_exists:existing.log" in e for e in info["move_errors"]))
            # Moved file path rewritten, unmoved file path kept at staged path!
            self.assertEqual(sup["verifier_log_path"], str(out_dir / "ok.log"))
            self.assertEqual(sup["reader_log_path"], str(staged_exist))

    def test_move_error_and_sha256_mismatch_preserve_stage_and_fail_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out"
            out_dir.mkdir()

            # A) Move OSError preserves stage_dir & does not rewrite path
            info1 = mc._setup_capture_stage(
                tag="t_err",
                planned_slices=[],
                n_ch=8,
                formal_a3=True,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out_dir,
            )
            stage_dir1 = Path(info1["stage_dir"])
            p1 = stage_dir1 / "partial.log"
            p1.write_text("data\n", encoding="utf-8")
            sup1 = {"reader_log_path": str(p1)}
            with mock.patch("af_sync_multich.shutil.copy2", side_effect=OSError("ENOSPC simulated")):
                mc._flush_capture_stage(info1, out_dir, "t_err", sup=sup1)
            self.assertTrue(stage_dir1.exists())
            self.assertFalse(info1["stage_dir_cleaned"])
            self.assertEqual(sup1["reader_log_path"], str(p1))
            self.assertIn("ENOSPC simulated", info1["move_errors"][0])

            # B) Post-move SHA-256 mismatch detected & fails verification
            info2 = mc._setup_capture_stage(
                tag="t_hash",
                planned_slices=[],
                n_ch=8,
                formal_a3=True,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out_dir,
            )
            stage_dir2 = Path(info2["stage_dir"])
            p2 = stage_dir2 / "corrupt.bin"
            p2.write_bytes(b"ABCD" * 64)
            sup2 = {"rx_json_path": str(p2)}
            hashes = iter(["a" * 64, "b" * 64])
            mc._flush_capture_stage(info2, out_dir, "t_hash", sup=sup2, hash_fn=lambda _p: next(hashes))
            self.assertTrue(any("sha256_mismatch:corrupt.bin" in e for e in info2["move_errors"]))
            self.assertFalse(info2["file_hashes"]["corrupt.bin"]["verified"])
            self.assertTrue(stage_dir2.exists())
            self.assertEqual(sup2["rx_json_path"], str(p2))

    def test_pre_stream_abort_runs_safe_stop_before_moving_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out_pre_abort"
            state_dir = root / "state"
            dev_p, fake_rdr, fake_ver = _make_dummy_bins(root)
            events: list[str] = []

            class OrderAdapter(_BaseDummyAdapter):
                def issue_stop_write_and_readback(self, epoch, idle_word, reason):
                    events.append(f"safe_stop:{reason}")
                    return super().issue_stop_write_and_readback(epoch, idle_word, reason)

            orig_flush = mc._flush_capture_stage

            def spy_flush(*args, **kwargs):
                events.append("flush_stage")
                return orig_flush(*args, **kwargs)

            def fake_sup(**kwargs):
                cap_dir = Path(kwargs["out_dir"])
                (cap_dir / "pre_abort_reader.stderr.log").write_text("READY missing\n", encoding="utf-8")
                return {
                    "status": "FAIL",
                    "stream_entered": False,
                    "safe_stop_records": [],
                    "checks": {"safe_stop_executed": False},
                    "abort_reasons": ["ready_timeout"],
                    "reader_term": {"returncode": 1, "still_alive": False},
                    "verifier_term": {"returncode": 0, "still_alive": False},
                    "reader_log_path": str(cap_dir / "pre_abort_reader.stderr.log"),
                }

            with (
                mock.patch("af_sync_multich.run_supervised_capture", side_effect=fake_sup),
                mock.patch("af_sync_multich._flush_capture_stage", side_effect=spy_flush),
            ):
                res = mc.run_sync_multich(
                    tag="pre_abort",
                    n_ch=8,
                    out_dir=out_dir,
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=805,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=OrderAdapter(),  # type: ignore[arg-type]
                    stage_capture=True,
                    stage_capture_root=stage_root,
                )

            self.assertEqual(res["status"], "FAIL")
            self.assertGreaterEqual(len(events), 2)
            self.assertEqual(events[0], "safe_stop:pre_stream_abort_cleanup")
            self.assertEqual(events[1], "flush_stage")
            self.assertTrue((out_dir / "pre_abort_reader.stderr.log").is_file())

    def test_unconfirmed_stop_writes_lock_first_and_preserves_staging_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out_unconf"
            state_dir = root / "state"
            dev_p, fake_rdr, fake_ver = _make_dummy_bins(root)
            seen_cap_dirs: list[Path] = []

            def fake_sup(**kwargs):
                cap_dir = Path(kwargs["out_dir"])
                seen_cap_dirs.append(cap_dir)
                (cap_dir / "unconf_reader.stderr.log").write_text("KEEP_IN_STAGE\n", encoding="utf-8")
                raise mc.ManualStopInterrupt("SIGINT")

            with mock.patch("af_sync_multich.run_supervised_capture", side_effect=fake_sup):
                res = mc.run_sync_multich(
                    tag="unconf",
                    n_ch=8,
                    out_dir=out_dir,
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=806,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=_BaseDummyAdapter(stop_ok=False),  # type: ignore[arg-type]
                    stage_capture=True,
                    stage_capture_root=stage_root,
                )

            self.assertEqual(res["status"], "FAIL")
            self.assertTrue(res["restart_inhibited"])
            self.assertTrue((state_dir / "sync_diag_lock.json").is_file())
            self.assertTrue(res["capture_staging"]["preserved_on_unconfirmed_stop"])
            # Staged file MUST remain preserved in stage_dir (NOT deleted, NOT moved)
            self.assertTrue(seen_cap_dirs[0].exists())
            self.assertTrue((seen_cap_dirs[0] / "unconf_reader.stderr.log").is_file())
            self.assertFalse((out_dir / "unconf_reader.stderr.log").exists())

    def test_abort_path_with_confirmed_stop_flushes_staged_evidence_and_cleans_stage(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm_root"
            stage_root.mkdir()
            out_dir = root / "out_abort"
            state_dir = root / "state"
            dev_p, fake_rdr, fake_ver = _make_dummy_bins(root)
            seen_cap_dirs: list[Path] = []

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
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=999,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=_BaseDummyAdapter(stop_ok=True),  # type: ignore[arg-type]
                    formal_a3=False,
                    slice_sec=0.2,
                    stage_capture=True,
                    stage_capture_root=stage_root,
                )

            self.assertEqual(res["status"], "FAIL")
            self.assertFalse(res["restart_inhibited"])
            self.assertEqual(len(seen_cap_dirs), 1)
            self.assertFalse(seen_cap_dirs[0].exists())
            self.assertTrue((out_dir / "abort_test_reader.stderr.log").is_file())
            self.assertEqual(list(stage_root.iterdir()), [])
            self.assertTrue(res["capture_staging"]["stage_dir_cleaned"])

    def test_s1_formal_a3_rejects_disabled_staging_and_disabled_tmpfs_before_hardware(self) -> None:
        """S1: formal_a3 must reject stage_capture=False or require_tmpfs=False before touching hardware."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dev_p, fake_rdr, fake_ver = _make_dummy_bins(root)
            adap1 = _BaseDummyAdapter()
            res1 = mc.run_sync_multich(
                tag="s1_no_stage",
                n_ch=8,
                out_dir=root / "out1",
                dev_path=str(dev_p),
                reader_bin=fake_rdr,
                verifier_bin=fake_ver,
                epoch=469,
                duration_s=1.0,
                dry_run=True,
                state_dir=root / "state1",
                adapter=adap1,  # type: ignore[arg-type]
                formal_a3=True,
                physical_dac_banks=8,
                expected_start_sample_idx=0,
                expected_end_sample_idx=9999,
                min_duration_s=0.5,
                max_duration_s=2.0,
                min_rate_pps=78000.0,
                max_rate_pps=82000.0,
                expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
                stage_capture=False,
            )
            self.assertEqual(res1["status"], "FAIL")
            self.assertIn("formal_a3_cannot_disable_staging", str(res1.get("abort_reasons") or res1.get("reason") or res1))
            self.assertEqual(adap1.trace, [], "Must NOT touch hardware when formal_a3 disables staging")

            # Live formal_a3 rejecting require_tmpfs=False before hardware
            adap2 = _BaseDummyAdapter()
            with mock.patch("af_sync_diag.LIVE_ADAPTER_REVIEWED", True):
                res2 = mc.run_sync_multich(
                    tag="s1_no_tmpfs",
                    n_ch=8,
                    out_dir=root / "out2",
                    dev_path=str(dev_p),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=469,
                    duration_s=1.0,
                    dry_run=False,
                    live_authorized=True,
                    state_dir=root / "state2",
                    adapter=adap2,  # type: ignore[arg-type]
                    formal_a3=True,
                    physical_dac_banks=8,
                    expected_start_sample_idx=0,
                    expected_end_sample_idx=9999,
                    min_duration_s=0.5,
                    max_duration_s=2.0,
                    min_rate_pps=78000.0,
                    max_rate_pps=82000.0,
                    expected_rf_signatures="0:100:25000,1:200:25000,2:300:25000,3:400:25000,4:500:25000,5:600:25000,6:700:25000,7:800:25000",
                    require_tmpfs=False,
                    jtag_lock_path=root / "s1_test.lock",
                )
            self.assertEqual(res2["status"], "FAIL")
            self.assertIn("formal_a3_requires_tmpfs", str(res2.get("abort_reasons") or res2.get("reason") or res2))
            self.assertEqual(adap2.trace, [])

    def test_s2_atomic_copy_verify_preserves_source_on_hash_mismatch_enospc_interrupt_and_records_derived_json_hash(self) -> None:
        """S2: Copy->verify->os.replace->unlink preserves source bytes on failure and records derived JSON hash."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stage_root = root / "shm"
            stage_root.mkdir()
            out_dir = root / "out"
            out_dir.mkdir()

            # 1. Corrupt copy -> source preserved intact, dst NOT published, no leftover temp file
            info1 = mc._setup_capture_stage(
                tag="s2_corrupt",
                planned_slices=[("start", 0, 99)],
                n_ch=8,
                formal_a3=False,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out_dir,
                require_tmpfs=False,
            )
            sd1 = Path(info1["stage_dir"])
            orig_bytes = b"PRICELESS_RAW_SLICE_BYTES_1234567890"
            (sd1 / "slices").mkdir()
            src_slice = sd1 / "slices" / "start.bin"
            src_slice.write_bytes(orig_bytes)

            def corrupt_copy(src: str, dst: str) -> None:
                Path(dst).write_bytes(b"CORRUPTED_BYTES_DIFFERENT_HASH_99999")

            mc._flush_capture_stage(info1, out_dir, "s2_corrupt", sup=None, copy_fn=corrupt_copy)
            self.assertTrue(src_slice.is_file(), "Source file MUST survive hash mismatch")
            self.assertEqual(src_slice.read_bytes(), orig_bytes)
            self.assertFalse((out_dir / "slices" / "start.bin").exists(), "Corrupt file MUST NOT be published")
            self.assertEqual(list((out_dir / "slices").glob(".start.bin.af_stage_tmp*")), [])
            self.assertTrue(any("sha256_mismatch" in e for e in info1["move_errors"]))
            self.assertTrue(info1["file_hashes"]["slices/start.bin"]["source_preserved"])
            self.assertFalse(info1["file_hashes"]["slices/start.bin"]["published"])

            # 2. Simulated ENOSPC & KeyboardInterrupt -> source preserved, no partial dst
            info2 = mc._setup_capture_stage(
                tag="s2_enospc",
                planned_slices=[],
                n_ch=8,
                formal_a3=False,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out_dir,
                require_tmpfs=False,
            )
            sd2 = Path(info2["stage_dir"])
            f_a = sd2 / "a_anom.bin"
            f_a.write_bytes(b"ANOMALY_EVIDENCE")

            def enospc_copy(src: str, dst: str) -> None:
                Path(dst).write_bytes(b"PARTIAL")
                raise OSError(28, "No space left on device")

            mc._flush_capture_stage(info2, out_dir, "s2_enospc", sup=None, copy_fn=enospc_copy)
            self.assertTrue(f_a.is_file())
            self.assertEqual(f_a.read_bytes(), b"ANOMALY_EVIDENCE")
            self.assertFalse((out_dir / "a_anom.bin").exists())
            self.assertTrue(any("ENOSPC" in e or "No space left" in e for e in info2["move_errors"]))

            # 3. Normal flush with summary rewrite -> records derived_json_hashes separately & duplicate flush is no-op
            out3 = root / "out3"
            out3.mkdir()
            info3 = mc._setup_capture_stage(
                tag="s2_ok",
                planned_slices=[],
                n_ch=8,
                formal_a3=False,
                stage_capture=True,
                stage_capture_root=stage_root,
                out_dir=out3,
                require_tmpfs=False,
            )
            sd3 = Path(info3["stage_dir"])
            sup3 = {
                "reader_log_path": str(sd3 / "s2_ok_reader.stderr.log"),
                "verifier_summary": {"anomaly_slice": {"path": str(sd3 / "slices" / "anomaly.bin")}},
            }
            (sd3 / "s2_ok_reader.stderr.log").write_text("OK\n", encoding="utf-8")
            (sd3 / "slices").mkdir()
            (sd3 / "slices" / "anomaly.bin").write_bytes(b"ANOM_OK_1234")
            (sd3 / "s2_ok_summary.json").write_text(json.dumps(sup3), encoding="utf-8")

            mc._flush_capture_stage(info3, out3, "s2_ok", sup=sup3)
            self.assertEqual(info3["move_errors"], [])
            self.assertTrue(info3["stage_dir_cleaned"])
            self.assertIn("s2_ok_summary.json", info3["derived_json_hashes"])
            actual_post_rewrite_sha = mc._sha256_file(out3 / "s2_ok_summary.json")
            self.assertEqual(info3["derived_json_hashes"]["s2_ok_summary.json"]["sha256"], actual_post_rewrite_sha)
            self.assertEqual(sup3["verifier_summary"]["anomaly_slice"]["path"], str(out3 / "slices" / "anomaly.bin"))
            # Duplicate flush must be a clean no-op
            mc._flush_capture_stage(info3, out3, "s2_ok", sup=sup3)
            self.assertEqual(info3["move_errors"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
