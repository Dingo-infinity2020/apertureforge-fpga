#!/usr/bin/env python3
"""Offline unit tests for scripts/t510_safe_xsdb.py (anti-DAP-0x30000021 guardrails)."""
from __future__ import annotations

import fcntl
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import t510_safe_xsdb as safe


class TestT510SafeXsdb(unittest.TestCase):
    def test_blocks_unmapped_0xB001400C_before_xsdb(self) -> None:
        bad_tcl = "connect -url tcp:127.0.0.1:3146\nmrd -value 0xB001400C\n"
        res = safe.run_safe_xsdb(bad_tcl, skip_ps_check=True, dry_run=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["stage"], "address_whitelist")
        self.assertTrue(any("0xB001400C" in e for e in res["errors"]))

    def test_blocks_unaligned_and_out_of_range_counts(self) -> None:
        ok1, errs1, _ = safe.validate_tcl_addresses("mrd 0x80080002 1")
        self.assertFalse(ok1)
        self.assertTrue(errs1)
        # Spill past PL engine end (0x800FFFFC)
        ok2, errs2, _ = safe.validate_tcl_addresses("mrd 0x800FFFF8 4")
        self.assertFalse(ok2)
        self.assertTrue(errs2)

    def test_blocks_writes_in_readonly_mode_and_dynamic_expr(self) -> None:
        ok_w, errs_w, _ = safe.validate_tcl_addresses("mwr 0x80080000 0x01000080", allow_writes=False)
        self.assertFalse(ok_w)
        self.assertTrue(any("blocked in read-only mode" in e for e in errs_w))

        ok_w2, errs_w2, _ = safe.validate_tcl_addresses("mwr 0x80080000 0x01000080", allow_writes=True)
        self.assertTrue(ok_w2, errs_w2)

        ok_dyn, errs_dyn, _ = safe.validate_tcl_addresses("mrd [expr {$base + 0x0C}]")
        self.assertFalse(ok_dyn)
        self.assertTrue(any("non-literal" in e for e in errs_dyn))

    def test_builtin_status_and_rfdc_dump_100pct_whitelisted(self) -> None:
        for name, tcl in [
            ("status", safe.build_status_tcl()),
            ("rfdc-dump", safe.build_rfdc_dump_tcl()),
        ]:
            ok, errs, addrs = safe.validate_tcl_addresses(tcl, allow_writes=False)
            self.assertTrue(ok, f"{name} failed whitelist: {errs}")
            self.assertGreater(len(addrs), 0)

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

    def test_jtag_flock_serializes_callers(self) -> None:
        with tempfile.NamedTemporaryFile(delete=False) as tf:
            lock_path = tf.name
        try:
            fd = os.open(lock_path, os.O_RDWR)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                with self.assertRaises(TimeoutError):
                    with safe.jtag_flock(lock_path=lock_path, timeout_s=0.15):
                        pass
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
            # Once released, lock succeeds cleanly
            with safe.jtag_flock(lock_path=lock_path, timeout_s=0.5):
                pass
        finally:
            os.unlink(lock_path)


if __name__ == "__main__":
    unittest.main()
