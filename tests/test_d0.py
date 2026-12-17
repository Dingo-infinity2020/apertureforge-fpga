"""Run on 81 with python3 -B -m unittest discover -s tests -p test_d0.py -v."""
from copy import deepcopy
import json
import os
import signal
import stat
from types import SimpleNamespace
import struct
import sys
import unittest

from tools.d0 import build, common, dma, evidence, guard, host, replay, status, suite, vectors
from tools.d0.supervisor import pipe_run

HISTORY = common.BUILD / "a-recovery-ch-20261214-01"


class Contracts(unittest.TestCase):
    def test_strict_payload(self):
        for channels in (1, 4, 8):
            n, raw = guard.payload(f"strict_{channels}ch")
            self.assertEqual(n, channels)
            self.assertEqual(len(raw), 128512 * n)
            for i in range(16 * n):
                hdr = struct.unpack_from("<HHIQHHHHHHI", raw, i * 8032)
                self.assertEqual((hdr[0], hdr[2], hdr[3], hdr[4], hdr[5], hdr[9]),
                                 (0, (i - 4) % 2**32, i // n, 15, 1000 * (i % n), i % n))
        self.assertEqual(len(set(guard.CASES)), 19)

    def test_delayed_writer(self):
        events = [dict(event="start", ready=True), dict(event="cancel", acknowledged=True),
                  dict(event="stop", elapsed=.4), dict(event="attempt", released=True, revoked=True),
                  dict(event="start_return"), dict(event="returned"),
                  dict(event="observed", finished=True, running=False)]
        summary = dict(abort_reasons=["start_stream_timeout"],
                       safe_stop_records=[{"readback": {"ctrl_readback": "0x000F0080"}}],
                       checks={"safe_stop_executed": True})
        check = guard.delayed_errors
        self.assertFalse(check("late_start", events, summary))
        for fault in (events[1:], events[:-1], events + [dict(event="write_enable")],
                      events[:1] + events[2:3] + events[1:2] + events[3:],
                      events[:-1] + [dict(event="observed", finished=False, running=False)]):
            self.assertTrue(check("late_start", fault, summary))
        events[1]["acknowledged"] = False
        self.assertTrue(check("cancel_error", events, summary))
        summary.update(restart_inhibited=True, checks={"safe_stop_executed": False})
        self.assertTrue(check("cancel_error", events, summary))
        summary["abort_reasons"].append("cancel_failed")
        self.assertFalse(check("cancel_error", events, summary))

    def test_host(self):
        data = dict(vendor="0x10ee", device="0x9038", driver="xdma", endpoint=host.BDF,
                    kernel="6.14.0-29-generic", module=host.MODULE, parameters=host.SLOTS,
                    initstate="live", refcnt=0, readers=[], boot_id="example")
        self.assertFalse(host.blockers(data))
        for case in (dict(module=None), dict(parameters={}), dict(refcnt=1),
                     dict(boot_id=""), dict(endpoint="wrong"),
                     dict(readers=[dict(comm="af_xdma_read", pid=123, state="D", wait="exit_aio")])):
            self.assertTrue(host.blockers(data | case))

    def test_maintenance_check(self):
        old = "9c0e74b8-b193-4525-9aad-bc836aedeed7"
        self.assertFalse(host.changed_boot(old, "cabda739-6682-466c-96be-69727f3c834c"))
        for current in (None, "", "abc", old, old.upper(), "0" * 32):
            self.assertTrue(host.changed_boot(old, current))
        node = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(238, 36))
        self.assertEqual(host.check_node(node, "238:36"), "238:36")
        with self.assertRaises(ValueError):
            host.check_node(node, "238:37")
        node.st_mode = stat.S_IFREG
        with self.assertRaises(ValueError):
            host.check_node(node, "238:36")

    def test_buildid(self):
        note = struct.pack("<III", 4, 20, 3) + b"GNU\0" + bytes.fromhex(host.MODULE["build_id"])
        self.assertEqual(host.module_id(note), host.MODULE["build_id"])
        with self.assertRaises(ValueError):
            host.module_id(note[:-1])

    def test_sources(self):
        for target, count in (("t510-r4", 36), ("t510-b1", 36), ("ku5p-r5-b1", 19)):
            sources = build.inputs(target, vendor=build.VENDOR)
            self.assertEqual(len(sources), count)
            if target.startswith("t510"):
                self.assertEqual(sum(k.endswith(".mem") for k in sources), 18)
                self.assertEqual(sources.pop(build.PS), build.VENDOR)
            self.assertEqual(build.validate(sources), [])

    def test_frames(self):
        for n in (2, 4, 8):
            frames = list(vectors.generate("valid_wrap", n))
            self.assertEqual(len(frames), 16 * n)
            self.assertTrue(all(len(b) == 8032 for b in frames))
            self.assertEqual([struct.unpack_from("<I", b, 4)[0] for b in frames[3:5]], [2**32 - 1, 0])
            self.assertTrue(all(b[:2] == b"\x01\0" for b in vectors.generate("foreign_board", n)))
            self.assertEqual(len(list(vectors.generate("lost", n))), 16 * n - 1)
            self.assertEqual(len(list(vectors.generate("truncated", n))[-1]), 8032 - 17)

    def test_negative_requires_specific_error(self):
        proc = dict(rc={"reader": 0, "verifier": 1}, unreaped=[], issue="worker_error", status="ERROR")
        raw = dict(status="FAIL", failure_reasons=["wrong_error"])
        self.assertFalse(replay.matches("foreign_board", "c", 4, raw, proc))
        raw["failure_reasons"] = ["unexpected_stream_errors=64"]
        self.assertTrue(replay.matches("foreign_board", "c", 4, raw, proc))
        self.assertFalse(replay.matches("foreign_board", "c", 4, raw, proc | {"issue": "timeout"}))
        self.assertFalse(replay.matches("foreign_board", "c", 4, raw, proc | {"unreaped": ["reader"]}))

    def test_matrix_boolean_and_negative_evidence(self):
        rows = [{"case": k, "pass": True} for k in dma.CASES]
        self.assertTrue(dma.verify_cases(rows, dma.CASES))
        self.assertFalse(dma.verify_cases(rows[:-1], dma.CASES))
        self.assertFalse(dma.verify_cases(rows + [rows[0]], dma.CASES))
        rows[0]["pass"] = 1
        self.assertFalse(dma.verify_cases(rows, dma.CASES))
        sample = dict(reader_parsed={"stats": {"stop_reason": "wrong"}}, abort_reasons=[], wall_elapsed_s=1)
        self.assertFalse(dma.fault_seen("c3_sync_no_data", sample))


@unittest.skipUnless(HISTORY.is_dir(), "legacy evidence on 81")
class Windows(unittest.TestCase):
    def test_history(self):
        for n, seconds, epoch in [(1, 300, 11), (2, 300, 12), (3, 600, 13), (4, 60, 14)]:
            r = evidence.audit(HISTORY, n, seconds, epoch)
            self.assertEqual(r["status"], "WINDOW_CONSISTENT", r)
            self.assertFalse(r["release"])
        bad = evidence.audit(HISTORY, 4, 600, 15)
        self.assertEqual(bad["status"], "BLOCKED")
        self.assertIn("run log has failure/timeout", bad["reasons"])
        self.assertEqual(evidence.audit(HISTORY, 4, 60, 15)["status"], "BLOCKED")

    def test_mutations(self):
        summary = common.strict_json(HISTORY / "ch4_60s_summary.json")
        rx = common.strict_json(HISTORY / "ch4_60s_rx.json")
        for change in (lambda s, r: r.pop("seq_gaps_b0"),
                       lambda s, r: r.update(frames_bad=False),
                       lambda s, r: r.update(complete_timestamps=599999),
                       lambda s, r: r.update(frames_good=2399999),
                       lambda s, r: r.update(active_rf_mask="0x0007"),
                       lambda s, r: r["rf_ch_counts"].__setitem__(1, 0),
                       lambda s, r: s.update(epoch=15),
                       lambda s, r: s["checks"].clear(),
                       lambda s, r: s["xdma_stats"].update(timed_out="1"),
                       lambda s, r: s["t510_post"].update(ctrl="0x0"),
                       lambda s, r: s["ku5p_post"].update(r5_seq_gap_b0=1),
                       lambda s, r: s.update(xdma_stderr=""),
                       lambda s, r: s.update(rx_rc=1)):
            a, b = deepcopy(summary), deepcopy(rx)
            change(a, b)
            self.assertTrue(evidence.check_window(a, b, 4, 60, 14)[0])

    def test_original_build_missing_hashes(self):
        r = build.inspect("t510-r4", common.BUILD / "cx-t510-r4-lp-20261214-02")
        self.assertEqual(r["status"], "BLOCKED")
        self.assertEqual(len(r["missing_hashes"]), 29)


@unittest.skipUnless(common.BUILD.is_dir(), "external run root required")
class OfflineJobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_dir = common.new_run("tests")
        common.freeze(cls.run_dir, {"tests/test_d0.py": common.ROOT / "tests/test_d0.py"})
        print("D0 tests", cls.run_dir, flush=True)

    def command(self, code):
        return [sys.executable, "-I", "-B", "-c", code]

    def test_logs_and_unique_directory(self):
        folder = self.run_dir / "logs"
        a = self.command("import sys; sys.stderr.write('x'*300000); print('ok')")
        b = self.command("import sys; sys.stderr.write('verify'); print(input())")
        result = pipe_run(folder, a, b, timeout=3)
        self.assertEqual(result["status"], "EXITED")
        self.assertEqual((folder / "reader.stderr").stat().st_size, 300000)
        self.assertEqual((folder / "verifier.stderr").read_text(), "verify")
        self.assertEqual((folder / "verifier.stdout").read_text(), "ok\n")
        with self.assertRaises(FileExistsError):
            pipe_run(folder, a, b, timeout=1)

    def test_100_offline_cycles(self):
        # Verify 100 start/stop cycles with tiny synthetic workers, never DMA.
        a = self.command("print('sample')")
        b = self.command("import sys; sys.exit(0 if input() == 'sample' else 1)")
        for i in range(100):
            job = pipe_run(self.run_dir / f"cycle-{i}", a, b, timeout=3)
            self.assertEqual(job["status"], "EXITED")
            self.assertEqual(job["rc"], {"reader": 0, "verifier": 0})
            self.assertEqual(job["unreaped"], [])

    def test_stuck(self):
        a = self.command("import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)")
        b = self.command("import sys; sys.stdin.read()")
        result = pipe_run(self.run_dir / "stall", a, b, timeout=.6, grace=.15)
        self.assertEqual(result["issue"], "timeout")
        self.assertEqual(result["rc"]["reader"], -signal.SIGKILL)
        self.assertFalse(result["unreaped"])
        self.assertLess(result["elapsed_s"], 3)

    def test_broken_consumer(self):
        a = self.command("import time; time.sleep(30)")
        for i, b in enumerate((self.command("exit(2)"), ["./missing"])):
            job = pipe_run(self.run_dir / f"fail{i}", a, b, timeout=3)
            self.assertEqual(job["status"], "ERROR")
            self.assertFalse(job["unreaped"])
            self.assertLess(job["elapsed_s"], 2)

    def test_ambiguous_json(self):
        p = self.run_dir / "bad.json"
        for raw in ('{"ok":1,"ok":0}', '{"ok": NaN}', '{"ok": Infinity}'):
            p.write_text(raw)
            with self.assertRaises(ValueError):
                common.strict_json(p)

    def test_strict_counter_and_bytes(self):
        folder = self.run_dir / "strict_fixture"
        folder.mkdir()
        log = folder / "stderr"
        ready = "READY mode=sync read_sz=131072 strict_align=1\n"
        stats = ("STATS good=16 bytes_written=128512 stop_reason=target_reached reached_end=1 "
                 "bad_len=0 short_reads=0 neg_reads=0 seq_gaps=0 overruns=0 timed_out=0 "
                 "read_err=0 writer_failed=0 signaled=0 inflight_at_exit=0 first_err=none")
        log.write_text(ready + "D0_CHUNK index=0 bytes=128512\n" + stats)
        raw = guard.payload("strict_1ch")[1]
        (folder / "stdout").write_bytes(raw)
        self.assertEqual(guard.sync_errors(folder, "strict_1ch", {"rc": 0}), [])
        (folder / "stdout").write_bytes(bytes(len(raw)))
        self.assertTrue(guard.sync_errors(folder, "strict_1ch", {"rc": 0}))
        log.write_text(ready + "D0_CHUNK index=0 bytes=4096\n" + stats.replace("short_reads=0", "short_reads=1"))
        self.assertTrue(guard.sync_errors(folder, "strict_first", {"rc": 1}))
        log.write_text(log.read_text().replace("bad_len=0", "bad_len=1").replace("first_err=none", "first_err=unaligned_read"))
        self.assertFalse(guard.sync_errors(folder, "strict_first", {"rc": 1}))

    def test_no_ready_and_partial_json(self):
        folder = self.run_dir / "mock_control"
        folder.mkdir()
        events = [dict(event="start", ready=False), dict(event="stop", elapsed=.2), dict(event="returned", elapsed=.3)]
        events[0]["elapsed"] = 0
        (folder / "events").write_text("\n".join(map(json.dumps, events)))
        job = {"rc": 0}
        (folder / "reader_dead_reader.stderr.log").write_text("ERROR: synthetic init failure")
        s = dict(tag="reader_dead", reader_term={"still_alive": False}, verifier_term={"still_alive": False},
                 status="FAIL", failed_checks=["reader_failed"], checks={"safe_stop_executed": True},
                 abort_reasons=["reader_exited"])
        common.save(folder / "reader_dead_summary.json", s)
        self.assertIn("started without READY", guard.control_errors(folder, "reader_dead", job))
        self.assertTrue(guard.control_errors(folder, "broken_json", job))
        (folder / "broken_json_rx.json").write_text('{"status":')
        common.save(folder / "broken_json_summary.json", s | dict(tag="broken_json", abort_reasons=["rx_json_decode"]))
        self.assertFalse(guard.control_errors(folder, "broken_json", job))

    def test_guard_gate_incomplete(self):
        base = self.run_dir / "guard_cases"
        base.mkdir()
        self.assertTrue(guard.gate(base)["blockers"])
        run = base / "cx-d0-guard-20261215-120000-test"
        run.mkdir()
        common.freeze(run, {key: common.ROOT / key for key in guard.SOURCES})
        record = dict(scope=guard.SCOPE, status="RUNNING", run=str(run), release=False, cases=[])
        common.save(run / "result.json", record)
        self.assertTrue(guard.gate(base)["blockers"])
        for key in ("strict", "helper", "verifier", "compile.json"):
            (run / key).write_text("fixture")
        common.save(run / "result.json", record | dict(status="OFFLINE_PASS", failed=[]))
        self.assertIn("incomplete guard-test", guard.gate(base)["blockers"])
        (run / "source" / guard.SOURCES[0]).write_text("changed")
        self.assertIn("stale guard-test " + guard.SOURCES[0], guard.gate(base)["blockers"])

    def test_stale_and_unfinished_runs(self):
        self.assertTrue(status.replay_gate(self.run_dir)["blockers"])
        self.assertTrue(suite.gate(self.run_dir)["blockers"])
        run = self.run_dir / "cx-d0-dma-1"
        run.mkdir()
        common.save(run / "result.json", {"status": "RUNNING"})
        self.assertTrue(suite.gate(self.run_dir)["blockers"])
        run = self.run_dir / "cx-d0-replay-1"
        run.mkdir()
        common.save(run / "inputs.json", {"raw_sha256": {"scripts/af_a0_verify.c": "old"}})
        common.save(run / "result.json", {"status": "FAIL", "channels": 4, "cases": []})
        reasons = status.replay_gate(self.run_dir)["blockers"]
        self.assertTrue(any("stale" in s for s in reasons))
        self.assertTrue(any("incomplete" in s for s in reasons))
