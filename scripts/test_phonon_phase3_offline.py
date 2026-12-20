#!/usr/bin/env python3
"""
Phase 3 (P1 + P6) Offline Unit & Counterexample Test Suite for ApertureForge 2x128 Phonon Readout.
"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import phonon_2x128_live_verify as lv  # noqa: E402
from phonon_1msps_model import CLASS_FAST_GLITCH, CLASS_PHONON_BURST, CLASS_SINGLE_EVENT  # noqa: E402
from run_phonon_stream_xsim import _u, make_hdr_beat  # noqa: E402


def _make_base_vio(n_pkts: int = 1000, n_chans: int = 128, tsteps: int = 4) -> dict:
    return {
        "lnk": 1, "aln": 1, "bfcs": 0, "unc": 0, "uerr": 0,
        "uok": n_pkts, "br_in": n_pkts, "br_out": n_pkts, "br_drop": 0,
        "ph_pkts": n_pkts, "ph_samp": (n_pkts * n_chans * tsteps) & 0xFFFFFFFF,
        "ph_bad": 0, "ph_drop": 0, "seq_gaps": 0, "dup_pkts": 0,
        "ooo_pkts": 0, "overload": 0, "raw_tee_drops": 0,
        "ph_cfg": 258, "ph_trig": 10,
    }


def _pack_hw_event(ch_id: int, line_id: int, ev_class: int, trig_idx: int, peak_val: int, burst_id: int = 0) -> bytes:
    w0 = 0xAF20 | ((ev_class & 0xFF) << 16) | ((line_id & 0x3) << 24) | ((ch_id & 0xFFFF) << 32) | ((burst_id & 0xFFFF) << 48)
    w1 = trig_idx & 0xFFFFFFFFFFFFFFFF
    w2 = (peak_val & 0xFFFFFFFF) | ((4 & 0xFFFF) << 32) | ((0 & 0xFFFF) << 48)
    w3 = (8 & 0xFF) | ((20 & 0xFF) << 8) | ((15 & 0xFF) << 16) | (((trig_idx + 8) & ((1 << 40) - 1)) << 24)
    return struct.pack("<4Q", w0, w1, w2, w3)


class TestPhase3Offline(unittest.TestCase):
    def test_u32_wrap_and_u64_pair(self) -> None:
        self.assertEqual(lv.u32_delta(5, 0xFFFFFFFC), 9)
        self.assertEqual(lv.u64_pair(0x12345678, 0x00000003), (3 << 32) | 0x12345678)
        # Simulate 2 full 32-bit wraps
        samples = [0xFFFF0000, 0x00010000, 0x80000000, 0xFFFF0000, 0x00001000]
        expected = 0x20000 + 0x7FFF0000 + 0x7FFF0000 + 0x11000
        self.assertEqual(lv.unwrap_u32_series(samples), expected)

    def test_exact_conservation_pass_and_counterexamples(self) -> None:
        vio = _make_base_vio(n_pkts=10000, n_chans=128)
        ok, errs = lv.reconcile_window_counts(
            t510_d_l0=5000, t510_d_l1=5000, t510_d_udp=10000, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=vio, n_chans_per_pkt=128, expected_cfg_writes=258, host_ev_count=10,
        )
        self.assertTrue(ok, f"Expected PASS, got {errs}")

        # Counterexample 1: Zero packets must NEVER pass
        ok0, errs0 = lv.reconcile_window_counts(
            t510_d_l0=0, t510_d_l1=0, t510_d_udp=0, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=_make_base_vio(n_pkts=0), n_chans_per_pkt=128,
        )
        self.assertFalse(ok0)
        self.assertTrue(any("zero_t510_udp_packets" in e for e in errs0))

        # Counterexample 2: In-window loss (1 packet missing between T510 TX and KU5P RX)
        ok_loss, errs_loss = lv.reconcile_window_counts(
            t510_d_l0=5001, t510_d_l1=5000, t510_d_udp=10001, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=vio, n_chans_per_pkt=128, allow_tail_drain=0,
        )
        self.assertFalse(ok_loss)
        self.assertTrue(any("tx_vs_rx_udp_mismatch" in e for e in errs_loss))

        # Same 1-pkt diff passes ONLY when explicitly allowed as tail drain with zero in-window errors
        ok_tail, errs_tail = lv.reconcile_window_counts(
            t510_d_l0=5001, t510_d_l1=5000, t510_d_udp=10001, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=vio, n_chans_per_pkt=128, allow_tail_drain=2,
        )
        self.assertTrue(ok_tail, f"Tail drain allowance failed: {errs_tail}")

        # Counterexample 3: Abnormal stop (safe_off_ok=False) & manual_stop=True
        ok_abn, errs_abn = lv.reconcile_window_counts(
            t510_d_l0=5000, t510_d_l1=5000, t510_d_udp=10000, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=vio, n_chans_per_pkt=128, safe_off_ok=False, manual_stop=True,
        )
        self.assertFalse(ok_abn)
        self.assertTrue(any("safe_off_verification_failed" in e for e in errs_abn))
        self.assertTrue(any("manual_stop_requested" in e for e in errs_abn))

        # Counterexample 4: seq_gaps / overload / raw_tee_drops / post_drain_extra_events
        vio_bad = dict(vio)
        vio_bad["seq_gaps"] = 1
        vio_bad["overload"] = 2
        vio_bad["raw_tee_drops"] = 1
        ok_bad, errs_bad = lv.reconcile_window_counts(
            t510_d_l0=5000, t510_d_l1=5000, t510_d_udp=10000, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=vio_bad, n_chans_per_pkt=128, raw_tee_enabled=True, post_drain_extra_events=1,
        )
        self.assertFalse(ok_bad)
        for token in ("ku5p_seq_gaps=1", "ku5p_overload=2", "ku5p_raw_tee_drops=1", "post_drain_extra_events=1"):
            self.assertTrue(any(token in e for e in errs_bad), f"Missing {token} in {errs_bad}")

        # Counterexample 5: 32-bit wrap on ph_samp (e.g. 600s run @ 2x128 -> 300M pkts, 153.6B samples)
        big_pkts = 10_000_000
        vio_wrap = _make_base_vio(n_pkts=big_pkts, n_chans=128)  # 5.12e9 samples wraps 32-bit!
        ok_w, errs_w = lv.reconcile_window_counts(
            t510_d_l0=big_pkts // 2, t510_d_l1=big_pkts // 2, t510_d_udp=big_pkts,
            t510_drops=0, t510_cmac_stat=0x7, ku5p_vio=vio_wrap, n_chans_per_pkt=128,
        )
        self.assertTrue(ok_w, f"32-bit wrap reconciliation failed: {errs_w}")

    def test_guardrail_thermal_vccint_and_stale(self) -> None:
        g = lv.GuardrailState()
        ok, msg = g.update(45.0, 0.850, 44.0, 100.0)
        self.assertTrue(ok and msg is None)

        # Single dip < 0.823 V allowed with warning; second consecutive dip ABORTS
        ok1, _ = g.update(71.0, 0.822, 65.0, 105.0)
        self.assertTrue(ok1)
        self.assertTrue(any("pl_temp_warn" in w for w in g.warnings))
        ok2, msg2 = g.update(71.5, 0.822, 66.0, 110.0)
        self.assertFalse(ok2)
        self.assertIn("pl_vccint_sustained_abort", msg2 or "")

        # Immediate PL temp >= 75 C abort
        g2 = lv.GuardrailState()
        ok_t, msg_t = g2.update(75.0, 0.850, 60.0, 10.0)
        self.assertFalse(ok_t)
        self.assertIn("pl_temp_abort", msg_t or "")

        # Stale telemetry > 15 s abort
        g3 = lv.GuardrailState()
        self.assertTrue(g3.update(40.0, 0.850, 40.0, 10.0)[0])
        ok_s, msg_s = g3.check_stale(26.0)
        self.assertFalse(ok_s)
        self.assertIn("telemetry_stale", msg_s or "")

    def test_burst_id_monotonicity(self) -> None:
        good = [
            {"ev_class": CLASS_SINGLE_EVENT, "burst_id": 0},
            {"ev_class": CLASS_PHONON_BURST, "burst_id": 1},
            {"ev_class": CLASS_PHONON_BURST, "burst_id": 1},
            {"ev_class": CLASS_FAST_GLITCH, "burst_id": 0},
            {"ev_class": CLASS_PHONON_BURST, "burst_id": 2},
        ]
        self.assertTrue(lv.verify_burst_ids(good)[0])

        bad = [
            {"ev_class": CLASS_PHONON_BURST, "burst_id": 2},
            {"ev_class": CLASS_PHONON_BURST, "burst_id": 1},
            {"ev_class": CLASS_SINGLE_EVENT, "burst_id": 3},
        ]
        ok, errs = lv.verify_burst_ids(bad)
        self.assertFalse(ok)
        self.assertEqual(len(errs), 2)

    def test_c2h_dual_demux_and_1to1_waveform_pairing(self) -> None:
        demux = lv.C2hDualDemuxer(pre_us=64, post_us=256)
        n_chans = 4
        tsteps = 4
        # Stream 400 us of Line 0 FAST_IQ (100 packets) and interleave 1 hardware event at trig_idx=120 on ch=2
        for pkt_idx in range(100):
            t_base = pkt_idx * tsteps
            hdr = lv.beat256_to_bytes(
                make_hdr_beat(
                    flags=0x0004, stream_id=0, cfg_epoch=2, seq_num=pkt_idx,
                    base_idx=t_base, chan_offset=0, n_chans=n_chans, n_tsteps=tsteps,
                )
            )
            payload = bytearray()
            flat = []
            for dt in range(tsteps):
                sidx = t_base + dt
                for ch in range(n_chans):
                    # Encode exact traceable (I, Q) = (sidx*10 + ch, -sidx*10 - ch)
                    flat.append((sidx * 10 + ch, -(sidx * 10 + ch)))
            for b in range(len(flat) // 4):
                w = 0
                for s in range(4):
                    ii, qq = flat[b * 4 + s]
                    w |= _u(ii, 32) << (s * 64)
                    w |= _u(qq, 32) << (s * 64 + 32)
                payload.extend(lv.beat256_to_bytes(w))
            demux.feed_bytes(hdr + bytes(payload))
            if pkt_idx == 35:  # Inject hardware event right after t=140 us
                demux.feed_bytes(_pack_hw_event(ch_id=2, line_id=0, ev_class=CLASS_PHONON_BURST, trig_idx=120, peak_val=55000, burst_id=1))

        demux.flush_pending()
        self.assertEqual(demux.fast_iq_pkts, 100)
        self.assertEqual(len(demux.hw_events), 1)
        self.assertEqual(demux.unknown_beats, 0)
        self.assertEqual(len(demux.paired_records), 1)
        rec = demux.paired_records[0]
        self.assertEqual(rec["n_samples"], 320)  # 64 pre + 256 post
        self.assertEqual(rec["sample_indices"][0], 120 - 64)
        self.assertEqual(rec["sample_indices"][-1], 120 + 255)
        self.assertEqual(rec["i_raw"][64], 120 * 10 + 2)
        self.assertEqual(rec["q_raw"][64], -(120 * 10 + 2))

    def test_bringup_tcl_legal_vop_and_cal_mode1(self) -> None:
        tcl = (REPO_ROOT / "tcl/t510_phonon_2x128_bringup.tcl").read_text(encoding="utf-8")
        self.assertIn("0xAF510030", tcl)
        self.assertIn("CAL_MODE1", tcl)
        self.assertIn("PLL1", tcl)
        self.assertIn("PLL2", tcl)
        self.assertIn("0xFFA50C00", tcl)
        self.assertIn("0xFFA50C04", tcl)
        self.assertIn("code != 425", tcl)
        self.assertNotIn("foreach code {600 800 1020}", tcl)

    def test_c2h_sync_dump_no_aio_and_no_tmp_aio_refs(self) -> None:
        sync_c = (REPO_ROOT / "scripts/c2h_sync_dump.c").read_text(encoding="utf-8")
        ab_py = (REPO_ROOT / "scripts/run_phonon_npu_ab_test.py").read_text(encoding="utf-8")
        for forbidden in ("io_setup", "io_submit", "io_getevents", "aio_abi.h", "af_c2h_aio_dump"):
            self.assertNotIn(forbidden, sync_c, f"Forbidden AIO token {forbidden} in c2h_sync_dump.c")
            self.assertNotIn(forbidden, ab_py, f"Forbidden AIO token {forbidden} in run_phonon_npu_ab_test.py")
        for required in ("O_RDONLY | O_TRUNC", "posix_memalign", "mlockall", "sigaction", "sa.sa_flags = 0"):
            self.assertIn(required, sync_c)

    def test_c2h_sync_dump_fifo_sigterm_immediate_exit(self) -> None:
        import os
        import subprocess
        import tempfile
        import time
        import run_phonon_npu_ab_test as ab

        bin_path = ab.ensure_c2h_sync_dump_bin()
        with tempfile.TemporaryDirectory(prefix="af_c2h_sync_test_") as td:
            fifo_path = Path(td) / "mock_c2h.fifo"
            out_path = Path(td) / "out.bin"
            os.mkfifo(fifo_path)

            proc = subprocess.Popen(
                [str(bin_path), str(fifo_path), str(out_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            # Open write-end so reader unblocks open(), receives 4096 B, then blocks on next read()
            wfd = os.open(str(fifo_path), os.O_WRONLY)
            try:
                payload = bytes(range(256)) * 16  # 4096 B
                os.write(wfd, payload)
                time.sleep(0.1)
                t0 = time.monotonic()
                proc.terminate()
                rc = proc.wait(timeout=1.5)
                dt = time.monotonic() - t0
            finally:
                os.close(wfd)

            self.assertEqual(rc, 0, f"Expected clean exit rc=0 on SIGTERM, got {rc}")
            self.assertLess(dt, 0.5, f"SIGTERM exit took too long ({dt:.3f}s), read() may have hung")
            self.assertEqual(out_path.read_bytes(), payload)

    def test_vio_mode_field_decoupling(self) -> None:
        # Mode 1: raw_tee mode (ring_snap_en=0, npu_en=0) -> raw_tee_drops & epoch_sw active
        d_raw = lv.decode_vio_mode_fields({"raw_tee_drops": 12, "epoch_sw": 3}, ring_snap_en=False, npu_en=False)
        self.assertEqual(d_raw["ring_snap_en"], 0)
        self.assertEqual(d_raw["npu_en"], 0)
        self.assertEqual(d_raw["raw_tee_drops"], 12)
        self.assertEqual(d_raw["ph_snaps_emitted"], 0)
        self.assertEqual(d_raw["epoch_sw"], 3)
        self.assertEqual(d_raw["npu_inferences"], 0)

        # Mode 2: ring_snap + NPU mode (ring_snap_en=1, npu_en=1) -> ph_snaps_emitted & npu_inferences active
        d_npu = lv.decode_vio_mode_fields({"raw_tee_drops": 1240, "epoch_sw": 1240}, ring_snap_en=True, npu_en=True)
        self.assertEqual(d_npu["ring_snap_en"], 1)
        self.assertEqual(d_npu["npu_en"], 1)
        self.assertEqual(d_npu["ph_snaps_emitted"], 1240)
        self.assertEqual(d_npu["raw_tee_drops"], 0)
        self.assertEqual(d_npu["npu_inferences"], 1240)
        self.assertEqual(d_npu["epoch_sw"], 0)

        # Mode 3: ring_snap without NPU -> ph_snaps_emitted active, epoch_sw active
        d_ring = lv.decode_vio_mode_fields({"raw_tee_drops": 1208, "epoch_sw": 2}, ring_snap_en=True, npu_en=False)
        self.assertEqual(d_ring["ph_snaps_emitted"], 1208)
        self.assertEqual(d_ring["raw_tee_drops"], 0)
        self.assertEqual(d_ring["npu_inferences"], 0)
        self.assertEqual(d_ring["epoch_sw"], 2)

        # Reconcile in ring_snap mode must NOT treat ph_snaps_emitted as raw_tee_drops failure
        vio_ring = _make_base_vio(n_pkts=1000, n_chans=16)
        vio_ring.update({"ring_snap_en": 1, "npu_en": 1, "ph_snaps_emitted": 10, "raw_tee_drops": 0, "npu_inferences": 10, "epoch_sw": 0})
        ok_r, errs_r = lv.reconcile_window_counts(
            t510_d_l0=500, t510_d_l1=500, t510_d_udp=1000, t510_drops=0, t510_cmac_stat=0x7,
            ku5p_vio=vio_ring, n_chans_per_pkt=16, raw_tee_enabled=False,
        )
        self.assertTrue(ok_r, f"Ring snap mode reconcile failed: {errs_r}")

        # Verify ku5p_phonon_program_vio.tcl outputs all explicit decoupled fields
        vio_tcl = (REPO_ROOT / "tcl/ku5p_phonon_program_vio.tcl").read_text(encoding="utf-8")
        for tok in ("ring_snap_en=%d", "npu_en=%d", "ph_snaps_emitted=%u", "npu_inferences=%u"):
            self.assertIn(tok, vio_tcl)


if __name__ == "__main__":
    unittest.main()
