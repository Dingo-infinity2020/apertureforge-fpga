#!/usr/bin/env python3
"""Standalone Offline Verification & Fault-Injection Suite for DMA Receive Path.

Covers Codex P4 review offline requirements (strictly offline, no board hardware):
  Suite A: C verifier (af_a0_verify) vs Python reference (icd_v12_codec) parity & A0 counter-examples
  Suite B: 40k pps (4-ch) & 80k pps (8-ch) sustained throughput benchmark (C vs Python)
  Suite C: Production supervisor (af_dma_supervisor.py) 11-case offline fault-injection matrix
           covering sync + aio paths: normal, no_data, single_slot_late, out_of_order,
           short_submit, downstream_stalled, monitor_disconnect, stuck_child_no_exit,
           sync_unaligned_short_read.

Note: Offline mock tests validate userspace logic, ordering, logging, and bounded supervision;
they do NOT prove real kernel xdma.ko exit_aio recovery.
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from af_dma_supervisor import run_supervised_capture  # noqa: E402
from icd_v12_codec import (  # noqa: E402
    ArrayTodExpectation,
    ArrayTodStreamVerifier,
    HDR_STRUCT,
    PKT_TYPE_ARRAY_TOD,
    FMT_INT32_IQ,
    FLAG_CLK_LOCKED,
)

OUT_BASE = Path("/home/dingjl/apertureforge/build/a-recovery-dma-offline-20261214-01")
BIN_DIR = OUT_BASE / "bin"
FRAME_BYTES = 8032
N_CHANS = 1000


def make_frame(
    seq: int,
    sidx: int,
    rf_ch: int,
    *,
    epoch: int = 15,
    pps_sec: int = 1,
    stream_id: int = 0,
    zero_payload: bool = False,
    frozen_seed: int = -1,
    bad_flags: bool = False,
) -> bytes:
    flags = (0 if bad_flags else PKT_TYPE_ARRAY_TOD) | FLAG_CLK_LOCKED
    hdr = HDR_STRUCT.pack(
        stream_id,
        flags,
        seq & 0xFFFFFFFF,
        sidx,
        epoch,
        rf_ch * N_CHANS,
        N_CHANS,
        1,
        FMT_INT32_IQ,
        rf_ch,
        pps_sec,
    )
    if zero_payload:
        payload = bytes(8000)
    else:
        val = frozen_seed if frozen_seed >= 0 else ((seq * 131 + rf_ch * 17 + 1) & 0x7FFFFFFF)
        word = struct.pack("<II", val, (val ^ 0x5A5A5A5A) & 0x7FFFFFFF)
        payload = word * 1000
    return hdr + payload


def build_stream(n_epochs: int, n_ch: int, *, epoch: int = 15, start_sidx: int = 100) -> bytearray:
    buf = bytearray()
    seq = 0
    for e in range(n_epochs):
        sidx = start_sidx + e
        for c in range(n_ch):
            buf.extend(make_frame(seq, sidx, c, epoch=epoch))
            seq += 1
    return buf


def compile_binaries() -> Dict[str, Path]:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    targets = {
        "verify_c": (["gcc", "-O3", "-Wall", "-Wextra", str(REPO_ROOT / "scripts/af_a0_verify.c"), "-lm", "-o", str(BIN_DIR / "af_a0_verify")], BIN_DIR / "af_a0_verify"),
        "sync_prod": (["gcc", "-O2", "-Wall", "-Wextra", "-pthread", str(REPO_ROOT / "scripts/af_xdma_sync_read.c"), "-lm", "-o", str(BIN_DIR / "af_xdma_sync_read")], BIN_DIR / "af_xdma_sync_read"),
        "sync_mock": (["gcc", "-O2", "-Wall", "-Wextra", "-pthread", "-DAF_TEST_MOCK_SYNC", str(REPO_ROOT / "scripts/af_xdma_sync_read.c"), "-lm", "-o", str(BIN_DIR / "af_xdma_sync_read_mock")], BIN_DIR / "af_xdma_sync_read_mock"),
        "aio_prod": (["gcc", "-O2", "-Wall", "-Wextra", "-pthread", str(REPO_ROOT / "scripts/af_xdma_read.c"), "-lm", "-o", str(BIN_DIR / "af_xdma_read")], BIN_DIR / "af_xdma_read"),
        "aio_mock": (["gcc", "-O2", "-Wall", "-Wextra", "-pthread", "-DAF_TEST_MOCK_AIO", str(REPO_ROOT / "scripts/af_xdma_read.c"), "-lm", "-o", str(BIN_DIR / "af_xdma_read_mock")], BIN_DIR / "af_xdma_read_mock"),
    }
    paths: Dict[str, Path] = {}
    for name, (cmd, outp) in targets.items():
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"Compile failed for {name}:\n{r.stderr}")
        paths[name] = outp
    return paths


def run_c_verify(verify_bin: Path, raw: bytes, n_ch: int, epoch: int, expected_frames: int) -> Dict[str, Any]:
    with tempfile.NamedTemporaryFile(delete=False) as tf_in, tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tf_out:
        tf_in.write(raw)
        in_p, out_p = tf_in.name, tf_out.name
    try:
        r = subprocess.run(
            [
                str(verify_bin),
                "--file", in_p,
                "--n-ch", str(n_ch),
                "--expected-cfg-epoch", str(epoch),
                "--frames", str(expected_frames),
                "--content-mode", "nonzero_nonfrozen",
                "--out", out_p,
            ],
            capture_output=True, text=True, timeout=30.0
        )
        data = json.loads(Path(out_p).read_text(encoding="utf-8"))
        data["_rc"] = r.returncode
        return data
    finally:
        for p in (in_p, out_p):
            try:
                os.unlink(p)
            except OSError:
                pass


def run_py_verify(raw: bytes, n_ch: int, epoch: int) -> Dict[str, Any]:
    exp = ArrayTodExpectation(
        expected_rf_channels=tuple(range(n_ch)),
        expected_stream_ids=(0,),
        expected_cfg_epoch=epoch,
        content_mode="nonzero_nonfrozen",
        min_duration_s=0.0,
        check_rate=False,
    )
    v = ArrayTodStreamVerifier(exp)
    v.feed(memoryview(raw))
    return v.finalize()


def suite_a_parity_and_counterexamples(verify_bin: Path) -> List[Dict[str, Any]]:
    results = []
    for n_ch in (1, 4, 8):
        raw = bytes(build_stream(20, n_ch, epoch=15))
        c_res = run_c_verify(verify_bin, raw, n_ch, 15, 20 * n_ch)
        p_res = run_py_verify(raw, n_ch, 15)
        ok = (
            c_res["status"] == "PASS"
            and p_res["status"] == "PASS"
            and c_res["frames_good"] == p_res["frames_good"] == 20 * n_ch
            and c_res["complete_timestamps"] == p_res["complete_timestamps"] == 20
        )
        results.append({"case": f"parity_valid_{n_ch}ch", "pass": ok, "c_status": c_res["status"], "py_status": p_res["status"], "frames": c_res["frames_good"]})

    # 2a. seq_gap
    b = bytearray()
    seq = 0
    for e in range(10):
        for c in range(4):
            if e == 5 and c == 2:
                seq += 3
            b.extend(make_frame(seq, 100 + e, c, epoch=15))
            seq += 1
    c_r, p_r = run_c_verify(verify_bin, bytes(b), 4, 15, 40), run_py_verify(bytes(b), 4, 15)
    results.append({"case": "counter_seq_gap", "pass": c_r["status"] == "FAIL" and p_r["status"] == "FAIL" and c_r["seq_gaps_b0"] == 1, "c_reasons": c_r["failure_reasons"], "py_reasons": p_r["failure_reasons"]})

    # 2b. missing_rf_incomplete_ts
    b = bytearray()
    seq = 0
    for e in range(10):
        for c in range(4):
            if e == 4 and c == 3:
                continue
            b.extend(make_frame(seq, 100 + e, c, epoch=15))
            seq += 1
    c_r, p_r = run_c_verify(verify_bin, bytes(b), 4, 15, 40), run_py_verify(bytes(b), 4, 15)
    results.append({"case": "counter_missing_rf", "pass": c_r["status"] == "FAIL" and p_r["status"] == "FAIL" and c_r["incomplete_timestamps"] == 1, "c_reasons": c_r["failure_reasons"], "py_reasons": p_r["failure_reasons"]})

    # 2c. timestamp_jump
    b = bytearray()
    seq = 0
    for e in range(10):
        sidx = 100 + e + (5 if e >= 6 else 0)
        for c in range(4):
            b.extend(make_frame(seq, sidx, c, epoch=15))
            seq += 1
    c_r, p_r = run_c_verify(verify_bin, bytes(b), 4, 15, 40), run_py_verify(bytes(b), 4, 15)
    results.append({"case": "counter_ts_jump", "pass": c_r["status"] == "FAIL" and p_r["status"] == "FAIL" and c_r["timestamp_jump_errors"] == 1, "c_reasons": c_r["failure_reasons"], "py_reasons": p_r["failure_reasons"]})

    # 2d. cfg_epoch_mismatch
    raw = bytes(build_stream(10, 4, epoch=14))
    c_r, p_r = run_c_verify(verify_bin, raw, 4, 15, 40), run_py_verify(raw, 4, 15)
    results.append({"case": "counter_cfg_epoch", "pass": c_r["status"] == "FAIL" and p_r["status"] == "FAIL" and c_r["cfg_epoch_mismatches"] == 40, "c_reasons": c_r["failure_reasons"], "py_reasons": p_r["failure_reasons"]})

    # 2e. zero_payload
    b = bytearray()
    seq = 0
    for e in range(10):
        for c in range(4):
            b.extend(make_frame(seq, 100 + e, c, epoch=15, zero_payload=(e == 3 and c == 1)))
            seq += 1
    c_r, p_r = run_c_verify(verify_bin, bytes(b), 4, 15, 40), run_py_verify(bytes(b), 4, 15)
    results.append({"case": "counter_zero_payload", "pass": c_r["status"] == "FAIL" and p_r["status"] == "FAIL" and c_r["zero_payload_frames"] == 1, "c_reasons": c_r["failure_reasons"], "py_reasons": p_r["failure_reasons"]})

    # 2f. frozen_payload
    b = bytearray()
    seq = 0
    for e in range(10):
        for c in range(4):
            b.extend(make_frame(seq, 100 + e, c, epoch=15, frozen_seed=(77777 if c == 0 else -1)))
            seq += 1
    c_r, p_r = run_c_verify(verify_bin, bytes(b), 4, 15, 40), run_py_verify(bytes(b), 4, 15)
    results.append({"case": "counter_frozen_payload", "pass": c_r["status"] == "FAIL" and p_r["status"] == "FAIL" and c_r["frozen_payload_frames"] >= 1, "c_reasons": c_r["failure_reasons"], "py_reasons": p_r["failure_reasons"]})

    return results


def suite_b_throughput_benchmark(verify_bin: Path) -> Dict[str, Any]:
    bench: Dict[str, Any] = {}
    gen_c = BIN_DIR / "af_gen_stream"
    if not gen_c.exists():
        gen_src = OUT_BASE / "af_gen_stream.c"
        gen_src.write_text(
            "#include <stdint.h>\n"
            "#include <stdio.h>\n"
            "#include <stdlib.h>\n"
            "#include <string.h>\n"
            "typedef struct __attribute__((packed)) {\n"
            "    uint16_t stream_id, flags; uint32_t seq_num; uint64_t sample_idx;\n"
            "    uint16_t cfg_epoch, chan_offset, n_chans, n_time_steps, sample_fmt, rf_ch_id;\n"
            "    uint32_t pps_sec;\n"
            "} hdr_t;\n"
            "int main(int argc, char **argv) {\n"
            "    (void)argc;\n"
            "    int n_ch = atoi(argv[1]);\n"
            "    uint64_t n_epochs = strtoull(argv[2], NULL, 10);\n"
            "    FILE *f = fopen(argv[3], \"wb\");\n"
            "    static uint8_t frame[8032];\n"
            "    uint32_t seq = 0;\n"
            "    for (uint64_t e = 0; e < n_epochs; e++) {\n"
            "        for (int c = 0; c < n_ch; c++) {\n"
            "            hdr_t h = {0, 0x0403, seq, 100 + e, 15, (uint16_t)(c * 1000), 1000, 1, 2, (uint16_t)c, 1};\n"
            "            memcpy(frame, &h, 32);\n"
            "            uint32_t v = (seq * 131U + (uint32_t)c * 17U + 1U);\n"
            "            uint32_t *p = (uint32_t *)(frame + 32);\n"
            "            p[0] = v; p[1] = v ^ 0x5A5A5A5AU; p[1999] = v + 7U;\n"
            "            fwrite(frame, 1, 8032, f);\n"
            "            seq++;\n"
            "        }\n"
            "    }\n"
            "    fclose(f);\n"
            "    return 0;\n"
            "}\n",
            encoding="utf-8",
        )
        subprocess.run(["gcc", "-O3", str(gen_src), "-o", str(gen_c)], check=True)

    for label, n_ch, n_epochs in [("c_4ch_40k", 4, 10000), ("c_8ch_80k", 8, 10000)]:
        n_frames = n_ch * n_epochs
        tmp_path = Path(f"/dev/shm/af_bench_{label}.bin")
        subprocess.run([str(gen_c), str(n_ch), str(n_epochs), str(tmp_path)], check=True)
        out_j = OUT_BASE / f"bench_{label}.json"
        t0 = time.monotonic()
        subprocess.run(
            [str(verify_bin), "--file", str(tmp_path), "--n-ch", str(n_ch), "--expected-cfg-epoch", "15",
             "--frames", str(n_frames), "--content-mode", "nonzero_nonfrozen", "--out", str(out_j)],
            capture_output=True, text=True, check=True
        )
        dt = time.monotonic() - t0
        jd = json.loads(out_j.read_text(encoding="utf-8"))
        bench[label] = {
            "status": jd["status"],
            "frames": jd["frames_good"],
            "wall_s": round(dt, 4),
            "sustained_pps": round(n_frames / dt, 1),
            "sustained_mb_s": round((n_frames * 8032) / (1024 * 1024) / dt, 1),
            "meets_target_2x": (n_frames / dt) >= (n_ch * 10000.0 * 2.0),
        }
        if label == "c_4ch_40k":
            t0p = time.monotonic()
            out_py = OUT_BASE / "bench_py_4ch_40k.json"
            with tmp_path.open("rb") as fh:
                rp = subprocess.run(
                    [sys.executable, str(REPO_ROOT / "scripts/host_r5_pcie_tod_rx.py"),
                     "--stdin", "--n-ch", "4", "--expected-cfg-epoch", "15",
                     "--frames", str(n_frames), "--min-duration-s", "0.0",
                     "--content-mode", "nonzero_nonfrozen", "--out", str(out_py)],
                    stdin=fh, capture_output=True, text=True
                )
            dtp = time.monotonic() - t0p
            jdp = json.loads(out_py.read_text(encoding="utf-8")) if out_py.exists() else {}
            bench["py_4ch_40k"] = {
                "rc": rp.returncode,
                "status": jdp.get("status"),
                "frames": jdp.get("frames_good"),
                "wall_s": round(dtp, 4),
                "sustained_pps": round(n_frames / dtp, 1),
                "sustained_mb_s": round((n_frames * 8032) / (1024 * 1024) / dtp, 1),
            }
        try:
            tmp_path.unlink()
        except OSError:
            pass
    return bench


def spawn_fifo_feeder(fifo_path: Path, payload: bytes, *, chunk_bytes: int = 128512, delay_s: float = 0.0, hold_open_s: float = 0.0) -> threading.Thread:
    def _run() -> None:
        try:
            fd = os.open(str(fifo_path), os.O_WRONLY)
        except OSError:
            return
        try:
            off = 0
            n = len(payload)
            while off < n:
                end = min(n, off + chunk_bytes)
                try:
                    w = os.write(fd, payload[off:end])
                    if w <= 0:
                        break
                    off += w
                except BrokenPipeError:
                    break
                if delay_s > 0:
                    time.sleep(delay_s)
            if hold_open_s > 0:
                time.sleep(hold_open_s)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return t


def suite_c_supervisor_matrix(bins: Dict[str, Path]) -> List[Dict[str, Any]]:
    cases = []
    work_dir = OUT_BASE / "supervisor_cases"
    work_dir.mkdir(parents=True, exist_ok=True)

    n_ch = 4
    dur_s = 0.05
    exp_frames = 2000
    stream_2800 = bytes(build_stream(1000, n_ch, epoch=15))

    def make_fifo(name: str) -> Path:
        fp = work_dir / f"{name}.fifo"
        if fp.exists():
            fp.unlink()
        os.mkfifo(str(fp))
        return fp

    # 1. sync_normal_pass
    fp = make_fifo("sync_normal")
    t = spawn_fifo_feeder(fp, stream_2800, chunk_bytes=128512, hold_open_s=0.3)
    s = run_supervised_capture(
        tag="c1_sync_normal", out_dir=work_dir, dev_path=str(fp),
        rx_mode="sync", verifier_mode="c", reader_bin=bins["sync_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=1.0, flush_s=0.0, telem_s=0.02, wall_grace_s=5.0,
    )
    t.join(timeout=2.0)
    cases.append({"case": "sync_normal_pass", "pass": s["status"] == "PASS" and Path(s["reader_log_path"]).exists(), "status": s["status"], "failed": s["failed_checks"]})

    # 2. aio_normal_pass
    fp = make_fifo("aio_normal")
    t = spawn_fifo_feeder(fp, stream_2800, chunk_bytes=128512, hold_open_s=0.3)
    s = run_supervised_capture(
        tag="c2_aio_normal", out_dir=work_dir, dev_path=str(fp),
        rx_mode="aio", verifier_mode="c", reader_bin=bins["aio_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=1.0, flush_s=0.0, telem_s=0.02, wall_grace_s=5.0,
        reader_extra_env={"AF_MOCK_MODE": "normal"},
    )
    t.join(timeout=2.0)
    cases.append({"case": "aio_normal_pass", "pass": s["status"] == "PASS" and s["reader_parsed"]["stats"].get("inflight_at_exit") == "0", "status": s["status"], "failed": s["failed_checks"]})

    # 3. sync_no_data_timeout
    fp = make_fifo("sync_nodata")
    t = spawn_fifo_feeder(fp, b"", hold_open_s=3.0)
    s = run_supervised_capture(
        tag="c3_sync_no_data", out_dir=work_dir, dev_path=str(fp),
        rx_mode="sync", verifier_mode="c", reader_bin=bins["sync_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=0.5, flush_s=0.0, telem_s=0.2, wall_grace_s=4.0,
    )
    ok = s["status"] == "FAIL" and s["wall_elapsed_s"] < 4.5 and s["reader_parsed"]["stats"].get("stop_reason") == "upstream_timeout"
    cases.append({"case": "sync_no_data_timeout", "pass": ok, "status": s["status"], "wall_s": s["wall_elapsed_s"], "stop_reason": s["reader_parsed"]["stats"].get("stop_reason")})

    # 4. aio_no_data_timeout
    fp = make_fifo("aio_nodata")
    t = spawn_fifo_feeder(fp, b"", hold_open_s=3.0)
    s = run_supervised_capture(
        tag="c4_aio_no_data", out_dir=work_dir, dev_path=str(fp),
        rx_mode="aio", verifier_mode="c", reader_bin=bins["aio_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=0.5, flush_s=0.0, telem_s=0.2, wall_grace_s=4.0,
        reader_extra_env={"AF_MOCK_MODE": "no_data"},
    )
    ok = s["status"] == "FAIL" and s["wall_elapsed_s"] < 4.5 and s["reader_parsed"]["stats"].get("stop_reason") == "upstream_timeout"
    cases.append({"case": "aio_no_data_timeout", "pass": ok, "status": s["status"], "wall_s": s["wall_elapsed_s"], "stop_reason": s["reader_parsed"]["stats"].get("stop_reason")})

    # 5. aio_single_slot_late
    fp = make_fifo("aio_late")
    t = spawn_fifo_feeder(fp, stream_2800, chunk_bytes=128512, hold_open_s=0.5)
    s = run_supervised_capture(
        tag="c5_aio_late_slot", out_dir=work_dir, dev_path=str(fp),
        rx_mode="aio", verifier_mode="c", reader_bin=bins["aio_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=1.0, flush_s=0.0, telem_s=0.02, wall_grace_s=5.0,
        reader_extra_env={"AF_MOCK_MODE": "late_slot"},
    )
    t.join(timeout=2.0)
    oldest = float(s["reader_parsed"]["stats"].get("max_oldest_req_ms", "0"))
    ok = s["status"] == "PASS" and oldest >= 40.0 and s["verifier_summary"].get("seq_gaps_b0") == 0
    cases.append({"case": "aio_single_slot_late", "pass": ok, "status": s["status"], "max_oldest_req_ms": oldest})

    # 6. aio_out_of_order
    fp = make_fifo("aio_ooo")
    t = spawn_fifo_feeder(fp, stream_2800, chunk_bytes=128512, hold_open_s=0.5)
    s = run_supervised_capture(
        tag="c6_aio_ooo", out_dir=work_dir, dev_path=str(fp),
        rx_mode="aio", verifier_mode="c", reader_bin=bins["aio_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=1.0, flush_s=0.0, telem_s=0.02, wall_grace_s=5.0,
        reader_extra_env={"AF_MOCK_MODE": "ooo"},
    )
    t.join(timeout=2.0)
    ooo = int(s["reader_parsed"]["stats"].get("ooo_events", "0"))
    ok = s["status"] == "PASS" and ooo > 0 and s["verifier_summary"].get("seq_gaps_b0") == 0
    cases.append({"case": "aio_out_of_order", "pass": ok, "status": s["status"], "ooo_events": ooo})

    # 7. aio_short_submit
    fp = make_fifo("aio_short_sub")
    t = spawn_fifo_feeder(fp, stream_2800, chunk_bytes=128512, hold_open_s=0.5)
    s = run_supervised_capture(
        tag="c7_aio_short_submit", out_dir=work_dir, dev_path=str(fp),
        rx_mode="aio", verifier_mode="c", reader_bin=bins["aio_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=0.5, flush_s=0.0, telem_s=0.2, wall_grace_s=4.0,
        reader_extra_env={"AF_MOCK_MODE": "short_submit"},
    )
    ok = s["status"] == "FAIL" and s["reader_parsed"]["stats"].get("stop_reason") == "submit_failed"
    cases.append({"case": "aio_short_submit", "pass": ok, "status": s["status"], "stop_reason": s["reader_parsed"]["stats"].get("stop_reason")})

    # 8. downstream_stalled
    fp = make_fifo("downstream_stall")
    t = spawn_fifo_feeder(fp, stream_2800, chunk_bytes=128512, hold_open_s=1.0)
    stall_v = work_dir / "stalled_verifier.py"
    stall_v.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    s = run_supervised_capture(
        tag="c8_downstream_stalled", out_dir=work_dir, dev_path=str(fp),
        rx_mode="sync", verifier_mode="python", reader_bin=bins["sync_mock"], verifier_bin=stall_v,
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=0.5, flush_s=0.0, telem_s=0.2, wall_grace_s=1.5, stop_grace_s=0.5,
    )
    ok = s["status"] == "FAIL" and s["wall_elapsed_s"] < 4.5 and len(s["safe_stop_records"]) >= 1
    cases.append({"case": "downstream_stalled", "pass": ok, "status": s["status"], "wall_s": s["wall_elapsed_s"], "abort": s["abort_reasons"]})

    # 9. monitor_disconnect
    fp = make_fifo("mon_disc")
    t = spawn_fifo_feeder(fp, b"", hold_open_s=5.0)
    stop_called = []
    def _mon_fail(el: float) -> str:
        raise RuntimeError("xsdb_jtag_disconnected")
    def _safe_stop(reason: str) -> Dict[str, Any]:
        stop_called.append(reason)
        return {"ctrl_readback": "0x000F0080"}
    s = run_supervised_capture(
        tag="c9_monitor_disconnect", out_dir=work_dir, dev_path=str(fp),
        rx_mode="sync", verifier_mode="c", reader_bin=bins["sync_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=3.0, flush_s=0.0, telem_s=0.2, wall_grace_s=5.0, stop_grace_s=0.5,
        monitor_cb=_mon_fail, monitor_interval_s=0.2, safe_stop_cb=_safe_stop,
    )
    ok = s["status"] == "FAIL" and s["wall_elapsed_s"] < 3.0 and any("monitor_exception" in r for r in stop_called)
    cases.append({"case": "monitor_disconnect", "pass": ok, "status": s["status"], "wall_s": s["wall_elapsed_s"], "stop_called": stop_called})

    # 10. stuck_child_no_exit
    fp = make_fifo("stuck_child")
    t = spawn_fifo_feeder(fp, stream_2800[:128512 * 5], chunk_bytes=128512, hold_open_s=3.0)
    s = run_supervised_capture(
        tag="c10_stuck_child", out_dir=work_dir, dev_path=str(fp),
        rx_mode="aio", verifier_mode="c", reader_bin=bins["aio_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=0.4, flush_s=0.0, telem_s=0.2, wall_grace_s=2.0, stop_grace_s=0.4,
        reader_extra_env={"AF_MOCK_MODE": "hang_exit", "AF_MOCK_STALL_AFTER": "2"},
    )
    ok = (
        s["status"] == "FAIL"
        and s["wall_elapsed_s"] < 6.0
        and s["reader_term"]["sent_sigkill"] is True
        and Path(s["reader_log_path"]).stat().st_size > 0
    )
    cases.append({"case": "stuck_child_no_exit", "pass": ok, "status": s["status"], "wall_s": s["wall_elapsed_s"], "sent_sigkill": s["reader_term"]["sent_sigkill"]})

    # 11. sync_unaligned_short_read
    fp = make_fifo("sync_short")
    t = spawn_fifo_feeder(fp, stream_2800[:8032 * 4] + b"\x00" * 4096, chunk_bytes=8032 * 4 + 4096, hold_open_s=0.2)
    s = run_supervised_capture(
        tag="c11_sync_short_read", out_dir=work_dir, dev_path=str(fp),
        rx_mode="sync", verifier_mode="c", reader_bin=bins["sync_mock"], verifier_bin=bins["verify_c"],
        n_ch=n_ch, duration_s=dur_s, expected_frames=exp_frames, epoch=15,
        idle_timeout_s=0.5, flush_s=0.0, telem_s=0.2, wall_grace_s=3.0,
        reader_extra_env={"AF_SYNC_STRICT_ALIGN": "1"},
    )
    ok = s["status"] == "FAIL" and int(s["reader_parsed"]["stats"].get("short_reads", "0")) >= 1
    cases.append({"case": "sync_unaligned_short_read", "pass": ok, "status": s["status"], "short_reads": s["reader_parsed"]["stats"].get("short_reads")})

    return cases


def main() -> int:
    OUT_BASE.mkdir(parents=True, exist_ok=True)
    bins = compile_binaries()
    a_res = suite_a_parity_and_counterexamples(bins["verify_c"])
    b_res = suite_b_throughput_benchmark(bins["verify_c"])
    c_res = suite_c_supervisor_matrix(bins)

    all_pass = (
        all(x["pass"] for x in a_res)
        and b_res["c_4ch_40k"]["status"] == "PASS"
        and b_res["c_8ch_80k"]["status"] == "PASS"
        and b_res["c_4ch_40k"]["meets_target_2x"]
        and b_res["c_8ch_80k"]["meets_target_2x"]
        and all(x["pass"] for x in c_res)
    )
    report = {
        "scope": "OFFLINE_ONLY",
        "overall_status": "PASS" if all_pass else "FAIL",
        "utc_finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "suite_a_parity_and_counterexamples": a_res,
        "suite_b_throughput_benchmark": b_res,
        "suite_c_supervisor_matrix": c_res,
    }
    out_json = OUT_BASE / "offline_dma_test_results.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
