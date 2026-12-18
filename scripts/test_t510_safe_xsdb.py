#!/usr/bin/env python3
"""Offline unit & simulated-subprocess tests for scripts/t510_safe_xsdb.py."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import t510_safe_xsdb as safe  # noqa: E402
import af_sync_multich as mc  # noqa: E402


class TestT510SafeXsdb(unittest.TestCase):
    def test_blocks_unmapped_0xB001400C_before_xsdb(self) -> None:
        bad_tcl = "connect -url tcp:127.0.0.1:3146\nmrd -value 0xB001400C\n"
        res = safe.run_safe_xsdb(bad_tcl, skip_ps_check=True, dry_run=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["stage"], "address_whitelist")
        self.assertTrue(any("0xB001400C" in e for e in res["errors"]))

    def test_blocks_all_five_codex_reproduced_bypasses(self) -> None:
        bypasses = [
            ("semicolon_unmapped_mrd", "mrd 0x80080000 1; mrd 0xB001400C", False),
            ("semicolon_mwr_in_ro", "mrd 0x80080000 1; mwr 0x80080000 0x1", False),
            ("source_unchecked_tcl", "source /tmp/unchecked.tcl", False),
            ("fpga_unchecked_bit", "fpga -file /tmp/unchecked.bit", False),
            ("connect_wrong_port_3121", "connect -url tcp:127.0.0.1:3121", False),
        ]
        for label, tcl, allow_w in bypasses:
            with self.subTest(bypass=label):
                ok, errs, _ = safe.validate_tcl_addresses(tcl, allow_writes=allow_w, expected_port=3146)
                self.assertFalse(ok, f"Bypass {label} unexpectedly passed!")
                self.assertTrue(errs, f"Bypass {label} returned no errors")

    def test_blocks_unaligned_cross_window_and_out_of_range_counts(self) -> None:
        ok1, errs1, _ = safe.validate_tcl_addresses("mrd 0x80080002 1")
        self.assertFalse(ok1)
        self.assertTrue(errs1)
        # Spill past PL engine end (0x800FFFFC)
        ok2, errs2, _ = safe.validate_tcl_addresses("mrd 0x800FFFF8 4")
        self.assertFalse(ok2)
        self.assertTrue(errs2)
        # Spill across RFDC end (0x8003FFFC)
        ok3, errs3, _ = safe.validate_tcl_addresses("mrd 0x8003FFF8 4")
        self.assertFalse(ok3)
        self.assertTrue(errs3)

    def test_blocks_writes_in_readonly_mode_and_dynamic_expr(self) -> None:
        ok_w, errs_w, _ = safe.validate_tcl_addresses("mwr 0x80080000 0x01000080", allow_writes=False)
        self.assertFalse(ok_w)
        self.assertTrue(any("read-only" in e for e in errs_w))

        ok_w2, errs_w2, _ = safe.validate_tcl_addresses("mwr 0x80080000 0x01000080", allow_writes=True)
        self.assertTrue(ok_w2, errs_w2)

        ok_dyn, errs_dyn, _ = safe.validate_tcl_addresses("mrd [expr {$base + 0x0C}]")
        self.assertFalse(ok_dyn)
        self.assertTrue(errs_dyn)

    def test_builtin_status_and_rfdc_dump_100pct_whitelisted(self) -> None:
        for name, tcl in [
            ("status", safe.build_status_tcl()),
            ("rfdc-dump", safe.build_rfdc_dump_tcl()),
        ]:
            ok, errs, addrs = safe.validate_tcl_addresses(tcl, allow_writes=False)
            self.assertTrue(ok, f"{name} failed whitelist: {errs}")
            self.assertGreater(len(addrs), 0)
        # Ensure rfdc-dump covers all 4 ADC tiles x 4 sub-blocks (B0..B3)
        dump_tcl = safe.build_rfdc_dump_tcl()
        for t in range(4):
            for b in range(4):
                self.assertIn(f"ADC_T{t}_B{b}_NYQ", dump_tcl)
                self.assertIn(f"ADC_T{t}_B{b}_CALMODE", dump_tcl)

    def test_process_hygiene_rejects_stray_3121_and_concurrent_xsdb(self) -> None:
        ps_ok = "  9746 /opt/amd/vivado-2025.1/bin/hw_server -s tcp::3146 -d\n"
        ok, errs, _ = safe.check_jtag_process_hygiene(ps_ok, expected_port=3146)
        self.assertTrue(ok, errs)

        ps_stray = (
            "  9746 /opt/amd/vivado-2025.1/bin/hw_server -s tcp::3146 -d\n"
            "  9999 /opt/amd/vivado-2025.1/bin/hw_server -s tcp::3121 -d\n"
        )
        ok2, errs2, _ = safe.check_jtag_process_hygiene(ps_stray, expected_port=3146)
        self.assertFalse(ok2)
        self.assertTrue(any("stray hw_server" in e for e in errs2))

        ps_conc = (
            "  9746 /opt/amd/vivado-2025.1/bin/hw_server -s tcp::3146 -d\n"
            " 12345 /opt/amd/vivado-2025.1/bin/xsdb /tmp/other.tcl\n"
        )
        ok3, errs3, _ = safe.check_jtag_process_hygiene(ps_conc, expected_port=3146)
        self.assertFalse(ok3)
        self.assertTrue(any("concurrent xsdb" in e for e in errs3))

    def test_approved_bringup_hash_pinning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tcl_p = root / "bringup.tcl"
            bit_p = root / "top.bit"
            tcl_p.write_text("puts OK\n", encoding="utf-8")
            bit_p.write_bytes(b"FAKEBITSTREAM")
            good_tcl_sha = hashlib.sha256(tcl_p.read_bytes()).hexdigest()
            good_bit_sha = hashlib.sha256(bit_p.read_bytes()).hexdigest()
            lock_p = root / "jtag.lock"

            # Wrong script hash rejected
            r_bad_tcl = safe.run_approved_bringup(
                bringup_tcl=tcl_p,
                bit_file=bit_p,
                expected_script_sha256="0" * 64,
                expected_bit_sha256=good_bit_sha,
                lock_path=str(lock_p),
                skip_ps_check=True,
                dry_run=True,
            )
            self.assertFalse(r_bad_tcl["ok"])
            self.assertEqual(r_bad_tcl["stage"], "bringup_verify")

            # Wrong bit hash rejected
            r_bad_bit = safe.run_approved_bringup(
                bringup_tcl=tcl_p,
                bit_file=bit_p,
                expected_script_sha256=good_tcl_sha,
                expected_bit_sha256="f" * 64,
                lock_path=str(lock_p),
                skip_ps_check=True,
                dry_run=True,
            )
            self.assertFalse(r_bad_bit["ok"])
            self.assertEqual(r_bad_bit["stage"], "bringup_verify")

            # Matching hashes succeed in dry_run
            r_ok = safe.run_approved_bringup(
                bringup_tcl=tcl_p,
                bit_file=bit_p,
                expected_script_sha256=good_tcl_sha,
                expected_bit_sha256=good_bit_sha,
                lock_path=str(lock_p),
                skip_ps_check=True,
                dry_run=True,
            )
            self.assertTrue(r_ok["ok"], r_ok)
            self.assertEqual(r_ok["stage"], "dry_run")

    def test_jtag_flock_serializes_callers_and_subprocess_mutex(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lock_p = root / "af_jtag_test.lock"
            # Spawn a background Python subprocess that acquires the same flock via acquire_jtag_lock
            holder_code = (
                "import sys, time; "
                f"sys.path.insert(0, {str(SCRIPT_DIR)!r}); "
                "import t510_safe_xsdb as s; "
                f"h = s.acquire_jtag_lock(lock_path={str(lock_p)!r}, owner='sim_holder'); "
                "print('LOCKED', flush=True); "
                "time.sleep(5)"
            )
            proc = subprocess.Popen(
                [sys.executable, "-c", holder_code],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                assert proc.stdout is not None
                line = proc.stdout.readline().strip()
                self.assertEqual(line, "LOCKED")

                # 1. t510_safe_xsdb helper query must fail while lock is held
                res_helper = safe.run_safe_xsdb(
                    safe.build_status_tcl(),
                    lock_path=lock_p,
                    lock_timeout_s=0.1,
                    skip_ps_check=True,
                    dry_run=True,
                )
                self.assertFalse(res_helper["ok"])
                self.assertEqual(res_helper["stage"], "jtag_lock")

                # 2. af_sync_multich formal entry must reject BEFORE touching hardware
                out_dir = root / "out_busy"
                state_dir = root / "state_busy"
                fake_rdr = root / "af_xdma_sync_read"
                fake_ver = root / "af_a0_verify"
                for fp in (fake_rdr, fake_ver):
                    fp.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                    fp.chmod(0o755)
                (root / "fake_dev").write_bytes(b"")

                baseline_called = []

                class TrackAdapter:
                    def read_baseline(self, epoch):
                        baseline_called.append(epoch)
                        return {"ok": True}

                res_mc = mc.run_sync_multich(
                    tag="jtag_busy_test",
                    n_ch=8,
                    out_dir=out_dir,
                    dev_path=str(root / "fake_dev"),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=701,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=TrackAdapter(),  # type: ignore[arg-type]
                    jtag_lock_path=lock_p,
                )
                self.assertEqual(res_mc["status"], "FAIL")
                self.assertTrue(any("jtag_lock_busy" in str(x) for x in res_mc.get("abort_reasons", [])), res_mc)
                self.assertEqual(baseline_called, [], "Hardware baseline was touched despite busy JTAG lock!")
            finally:
                proc.terminate()
                proc.wait(timeout=5)

            # 3. After holder exits, lock can be acquired cleanly again
            with safe.jtag_flock(lock_path=lock_p, timeout_s=0.5):
                pass

    def test_capture_holds_global_jtag_lock_blocks_helper_and_releases_on_stop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lock_p = root / "af_jtag_cap.lock"
            out_dir = root / "out_cap"
            state_dir = root / "state_cap"
            stage_root = root / "shm_cap"
            stage_root.mkdir()
            (root / "fake_dev").write_bytes(b"")
            fake_rdr = root / "af_xdma_sync_read"
            fake_ver = root / "af_a0_verify"
            for fp in (fake_rdr, fake_ver):
                fp.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                fp.chmod(0o755)

            helper_results = []
            stop_calls = []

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
                    self.grace_s = 0.2
                    self.stop_timeout_s = 1.0
                    self.cmd_timeout_s = 1.0
                    self.source_counter_errors = []
                def configure_telemetry(self, *a, **kw): pass
                def read_baseline(self, epoch): return {"ok": True}
                def reset_ku5p_datapath(self, epoch): return {"ok": True, "skipped": True}
                def prepare_rf0(self, epoch): return {"ok": True, "modified": True}
                def abort_inflight_local_cmd(self): return {"aborted": False}
                def issue_stop_write_and_readback(self, epoch, idle_word, reason):
                    stop_calls.append(reason)
                    return {"ok": True, "ctrl_readback": f"0x{idle_word:08x}", "dac_ctrl_readback": "0x00000000"}
                def has_unreaped_control_child(self): return False

            def fake_sup(**kwargs):
                # While capture is running, invoke t510_safe_xsdb in a child subprocess sharing lock_p
                env = dict(os.environ)
                env["AF_JTAG_LOCK_PATH"] = str(lock_p)
                cp = subprocess.run(
                    [sys.executable, str(SCRIPT_DIR / "t510_safe_xsdb.py"), "--dry-run", "status"],
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=10,
                )
                helper_results.append((cp.returncode, cp.stdout))
                # Trigger manual stop (simulating Ctrl+C) — safe_stop must succeed without self-locking!
                raise mc.ManualStopInterrupt("SIGINT")

            with mock.patch("af_sync_multich.run_supervised_capture", side_effect=fake_sup):
                res = mc.run_sync_multich(
                    tag="cap_lock_test",
                    n_ch=8,
                    out_dir=out_dir,
                    dev_path=str(root / "fake_dev"),
                    reader_bin=fake_rdr,
                    verifier_bin=fake_ver,
                    epoch=702,
                    duration_s=1.0,
                    dry_run=True,
                    state_dir=state_dir,
                    adapter=DummyAdapter(),  # type: ignore[arg-type]
                    stage_capture=True,
                    stage_capture_root=stage_root,
                    jtag_lock_path=lock_p,
                )

            self.assertEqual(res["status"], "FAIL")
            self.assertTrue(res["checks"]["safe_stop_executed"])
            self.assertEqual(len(stop_calls), 1)
            self.assertEqual(len(helper_results), 1)
            rc_h, out_h = helper_results[0]
            self.assertNotEqual(rc_h, 0, "External helper must be rejected while capture holds JTAG lock")
            payload_h = json.loads(out_h)
            self.assertEqual(payload_h["stage"], "jtag_lock")

            # After capture exits cleanly, external helper succeeds!
            env = dict(os.environ)
            env["AF_JTAG_LOCK_PATH"] = str(lock_p)
            cp_after = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "t510_safe_xsdb.py"), "--dry-run", "status"],
                capture_output=True,
                text=True,
                env=env,
                timeout=10,
            )
            self.assertEqual(cp_after.returncode, 0, cp_after.stdout + cp_after.stderr)

    def test_unreaped_child_keeps_jtag_lock_held(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lock_p = Path(td) / "unreaped.lock"
            h = safe.acquire_jtag_lock(lock_path=str(lock_p), owner="test_unreaped")
            try:
                self.assertFalse(h.release(keep_held_if_unreaped=True, child_pid=999999))
                self.assertTrue(h.poisoned)
                # Lock must remain held in-process!
                with self.assertRaises(TimeoutError):
                    safe.acquire_jtag_lock(lock_path=str(lock_p), timeout_s=0.05, owner="second_caller")
                # Persistent fault lock file must also exist
                fl = safe.read_jtag_fault_lock(str(lock_p))
                self.assertIsNotNone(fl)
                self.assertEqual(fl["child_pid"], 999999)
            finally:
                h.release(keep_held_if_unreaped=False)
                safe.clear_jtag_fault_lock(str(lock_p))

    def test_s3_persistent_fault_lock_survives_parent_exit_and_blocks_next_process(self) -> None:
        """S3: Even after a parent exits (OS releases flock), persistent fault lock blocks next process until cleared."""
        with tempfile.TemporaryDirectory() as td:
            lock_p = Path(td) / "cross_proc.lock"
            env = dict(os.environ)
            env["AF_JTAG_LOCK_PATH"] = str(lock_p)

            # Parent process 1 acquires lock, marks unreaped child, and EXITS (OS releases flock)
            parent_code = (
                "import sys; sys.path.insert(0, 'scripts'); import t510_safe_xsdb as s; "
                "h = s.acquire_jtag_lock(owner='parent1'); "
                "h.release(keep_held_if_unreaped=True, child_pid=424242); "
                "sys.exit(0)"
            )
            cp1 = subprocess.run([sys.executable, "-c", parent_code], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(cp1.returncode, 0, cp1.stderr)
            self.assertTrue(safe.get_jtag_fault_lock_path(str(lock_p)).is_file())

            # Process 2 (helper status) MUST be rejected with stage=jtag_fault_lock even though parent1 exited!
            cp2 = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "t510_safe_xsdb.py"), "--dry-run", "status"],
                capture_output=True,
                text=True,
                env=env,
                timeout=10,
            )
            self.assertNotEqual(cp2.returncode, 0)
            payload2 = json.loads(cp2.stdout)
            self.assertEqual(payload2["stage"], "jtag_fault_lock")
            self.assertEqual(payload2["fault_lock"]["child_pid"], 424242)

            # Process 3 (fault-status reports locked; clear-fault-lock unlocks; then status succeeds)
            cp_st = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "t510_safe_xsdb.py"), "fault-status"],
                capture_output=True,
                text=True,
                env=env,
                timeout=10,
            )
            self.assertEqual(cp_st.returncode, 1)
            cp_clr = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "t510_safe_xsdb.py"), "clear-fault-lock"],
                capture_output=True,
                text=True,
                env=env,
                timeout=10,
            )
            self.assertEqual(cp_clr.returncode, 0)
            cp_ok = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "t510_safe_xsdb.py"), "--dry-run", "status"],
                capture_output=True,
                text=True,
                env=env,
                timeout=10,
            )
            self.assertEqual(cp_ok.returncode, 0, cp_ok.stdout + cp_ok.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
