#!/usr/bin/env python3
"""Offline verification suite for:
  - Item 2: Stage A3 4-mode RF characterization bounded source window (0x50),
            exact conservation, slice SHA-256, DAC-zeroed stop, and counterexamples
            (missing/misread window, excess post-window TX, non-zero KU5P residual).
  - Item 3: Hardened Stage A3 thermal/VCCINT/missing-telemetry/link-unlock/uncorr-FEC
            auto-abort & safe-stop counterexamples.

Calls the exact production `run_rf_char_suite()` and `run_sync_multich()` entrypoints
against the frozen C binaries (`af_xdma_sync_read_mock`, `af_a0_verify`) and real
`scripts/ku5p_vio_check.py`.
"""
from __future__ import annotations

import json
import os
import stat
import struct
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import af_a3_rf_char as rfc  # noqa: E402
import af_sync_multich as mc  # noqa: E402

HOST_BUILD = Path("/home/dingjl/apertureforge/build/agy-sync-host-20261217-03")
READER_MOCK = HOST_BUILD / "af_xdma_sync_read_mock"
VERIFIER_BIN = HOST_BUILD / "af_a0_verify"
KU5P_CHECK_PY = SCRIPT_DIR / "ku5p_vio_check.py"


def write_rf_stream(
    out_path: Path,
    *,
    epoch: int,
    n_ts: int,
    slots_by_ch: Dict[int, List[int]],
    noise_sigma: float = 400.0,
    tone_amp: float = 120000.0,
    seed: int = 2026,
) -> None:
    """Write valid 8-channel ICD v1.2 stream with mode-matching synthetic IQ."""
    rng = np.random.default_rng(seed)
    seq = 0
    with out_path.open("wb") as fh:
        for sidx in range(n_ts):
            for ch in range(8):
                hdr = struct.pack(
                    "<HHIQHHHHHHI",
                    0, 3, seq & 0xFFFFFFFF, sidx, epoch & 0xFFFF,
                    ch * 1000, 1000, 1, 2, ch, 0,
                )
                iq = rng.normal(0.0, noise_sigma, size=(1000, 2)).astype(np.int32)
                # Ensure nonzero nonfrozen background even at small scales
                iq[:, 0] += ((seq + ch + 1) & 0x1F) + 10
                iq[:, 1] -= ((seq + ch + 1) & 0x1F) + 10
                slots = slots_by_ch.get(ch) or []
                if slots:
                    amp = tone_amp if len(slots) <= 8 else max(25000.0, tone_amp / 4.0)
                    idx = np.array(slots, dtype=np.int64)
                    iq[idx, 0] += int(amp)
                    iq[idx, 1] += int(amp // 3)
                fh.write(hdr)
                fh.write(iq.astype("<i4", copy=False).tobytes())
                seq += 1


def write_fake_xsdb(
    path: Path,
    *,
    state_file: Path,
    version: int = 0xAF510008,
    tx_packets: int = 640,
    fault_mode: str = "",
    t_raw: int = 0x9D60,   # ~32.87 C
    v_raw: int = 0x4866,   # ~0.8484 V
    monitor_t_raw: Optional[int] = None,
    monitor_v_raw: Optional[int] = None,
    monitor_missing_sysmon: bool = False,
    monitor_link_unlock: bool = False,
    monitor_fec_uncorr: int = 0,
) -> Path:
    """Create deterministic mock xsdb supporting 0xAF510008 (0x00..0x64) + PL SYSMON."""
    cfg = {
        "version": version,
        "tx_packets": tx_packets,
        "fault_mode": fault_mode,
        "t_raw": t_raw,
        "v_raw": v_raw,
        "monitor_t_raw": t_raw if monitor_t_raw is None else monitor_t_raw,
        "monitor_v_raw": v_raw if monitor_v_raw is None else monitor_v_raw,
        "monitor_missing_sysmon": monitor_missing_sysmon,
        "monitor_link_unlock": monitor_link_unlock,
        "monitor_fec_uncorr": monitor_fec_uncorr,
    }
    cfg_file = path.with_suffix(".cfg.json")
    cfg_file.write_text(json.dumps(cfg))
    script = f"""#!/usr/bin/env python3
import json, re, sys
from pathlib import Path

cfg = json.loads(Path({str(cfg_file)!r}).read_text())
st_path = Path({str(state_file)!r})
if st_path.exists():
    st = json.loads(st_path.read_text())
else:
    st = {{
        "ctrl": 0x00010080,
        "dac_ctrl": 0,
        "dac_bank": 0,
        "window_limit": 0,
        "gt_eq": 0,
        "started": False,
        "stopped": False,
        "monitor_calls": 0,
        "dac_pages": {{}}, "reg10": 0x1C0E03E7, "reg14": 0x00400000, "cfg_wr_cnt": 0,
    }}

tcl = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 and Path(sys.argv[1]).is_file() else ""
fault = cfg["fault_mode"]

for line in tcl.splitlines():
    s = line.strip()
    m = re.match(r"^mwr\\s+0x([0-9A-Fa-f]+)\\s+0x([0-9A-Fa-f]+)", s)
    if m:
        addr = int(m.group(1), 16)
        val = int(m.group(2), 16)
        if addr == 0x80080000:
            st["ctrl"] = val
            if (val & 0x9) == 0x9:
                st["started"] = True
            elif st["started"] and (val & 0x9) == 0:
                st["stopped"] = True
        elif addr == 0x80080010:
            st["reg10"] = val
            st["cfg_wr_cnt"] += 1
        elif addr == 0x80080014:
            st["reg14"] = val
        elif addr == 0x80080034:
            st["dac_ctrl"] = val
        elif addr == 0x80080038:
            st["dac_bank"] = val
        elif addr == 0x80080050:
            if fault != "capture_limit_write_ignored":
                st["window_limit"] = val
        elif addr == 0x80080064:
            st["gt_eq"] = val & 0xFFFFFFF9
        elif 0x80090000 <= addr < 0x800A0000:
            bk = str(st["dac_bank"])
            st["dac_pages"].setdefault(bk, {{}})[str(addr - 0x80090000)] = val
        continue
    m_dow = re.match(r"^dow\\s+-data\\s+(\\S+)\\s+0x([0-9A-Fa-f]+)", s)
    if m_dow:
        raw = Path(m_dow.group(1)).read_bytes()
        bk = str(st["dac_bank"])
        pg = st["dac_pages"].setdefault(bk, {{}})
        import struct as _s
        for i in range(min(32, len(raw) // 4)):
            pg[str(i * 4)] = _s.unpack_from("<I", raw, i * 4)[0]
        continue

is_monitor = ("PRE_STOP" not in tcl and "POST_STOP" not in tcl and "POST_DAC" not in tcl and st["started"] and not st["stopped"] and "mrd 0x80080000 26" in tcl)
if is_monitor:
    st["monitor_calls"] += 1

def dump_regs(base, count):
    ver = cfg["version"]
    txp = cfg["tx_packets"] if (st["started"] or st["stopped"]) else 0
    lfs = 0x00000008
    fec_u = 0
    if is_monitor and cfg["monitor_link_unlock"]:
        lfs = 0x00010001  # align_lost_sticky=1, cmac_rx_aligned=0, cnt=1
    if is_monitor and cfg["monitor_fec_uncorr"] > 0:
        fec_u = cfg["monitor_fec_uncorr"]
    reg_map = {{
        0x00: st["ctrl"],
        0x04: 0x0000FF00 if (st["ctrl"] & 0xFF00) else 0,
        0x08: 0x0249F14E,
        0x0C: ver,
        0x10: st["reg10"],
        0x14: st["reg14"],
        0x18: 0,
        0x1C: 0,
        0x20: txp,
        0x24: 0,
        0x28: 0x00000007 if not (is_monitor and cfg["monitor_link_unlock"]) else 0x00000006,
        0x2C: txp,
        0x30: 1,
        0x34: st["dac_ctrl"],
        0x38: st["dac_bank"],
        0x3C: 0x08080001,
        0x40: st["cfg_wr_cnt"],
        0x44: 0,
        0x48: lfs,
        0x4C: 0,
        0x50: st["window_limit"],
        0x54: 0,
        0x58: fec_u,
        0x5C: 0x020040FF if (st["gt_eq"] & 1) else 0x020000FF,
        0x60: 0,
        0x64: st["gt_eq"],
    }}
    for i in range(count):
        addr = base + i * 4
        if base == 0x80080000:
            v = reg_map.get(i * 4, 0)
        elif base == 0x80090000:
            v = st["dac_pages"].get(str(st["dac_bank"]), {{}}).get(str(i * 4), 0)
        elif addr == 0x80080038:
            v = st["dac_bank"]
        elif addr == 0x80080050:
            v = st["window_limit"]
        elif addr == 0x80080064:
            v = st["gt_eq"]
        else:
            v = reg_map.get(addr - 0x80080000, 0)
        print(f"{{addr:08X}}:   {{v:08X}}")

if "PRE_STOP_REGS_BEGIN" in tcl:
    print("PRE_STOP_REGS_BEGIN")
    dump_regs(0x80080000, 26)
    print("PRE_STOP_REGS_END")
elif "POST_STOP_REGS_BEGIN" in tcl:
    print("POST_STOP_REGS_BEGIN")
    dump_regs(0x80080000, 26)
    print("POST_STOP_REGS_END")
    print(f"T510_CTRL=0x{{st['ctrl']:08x}}")
elif "POST_DAC_REGS_BEGIN" in tcl:
    print("POST_DAC_REGS_BEGIN")
    dump_regs(0x80080000, 26)
    print("POST_DAC_REGS_END")
    print(f"SYSMON_T_RAW={{cfg['t_raw']:08x}}")
    print(f"SYSMON_V_RAW={{cfg['v_raw']:08x}}")
    print(f"T510_DAC_CTRL=0x{{st['dac_ctrl']:08x}}")
else:
    for line in tcl.splitlines():
        m_rd = re.search(r"mrd\\s+(?:-value\\s+)?0x([0-9A-Fa-f]+)(?:\\s+(\\d+))?", line)
        if m_rd:
            dump_regs(int(m_rd.group(1), 16), int(m_rd.group(2) or "1"))
    if "T510_CTRL=" in tcl:
        print(f"T510_CTRL=0x{{st['ctrl']:08x}}")
    if "SYSMON_T_RAW" in tcl:
        if not (is_monitor and cfg["monitor_missing_sysmon"]):
            tr = cfg["monitor_t_raw"] if is_monitor else cfg["t_raw"]
            vr = cfg["monitor_v_raw"] if is_monitor else cfg["v_raw"]
            print(f"SYSMON_T_RAW={{tr:08x}}")
            print(f"SYSMON_V_RAW={{vr:08x}}")
        else:
            print(f"SYSMON_T_RAW={{cfg['t_raw']:08x}}")
            # Intentionally omit SYSMON_V_RAW to trigger missing telemetry abort

st_path.write_text(json.dumps(st))
"""
    path.write_text(script)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def write_fake_vivado(
    path: Path,
    *,
    bridge_in: int = 640,
    bridge_out: int = 640,
    bridge_drop: int = 0,
    udp_rx_ok: Optional[int] = None,
) -> Path:
    """Create deterministic mock vivado VIO helper outputting advancing window_id."""
    win_file = path.with_suffix(".win")
    udp_v = bridge_in if udp_rx_ok is None else udp_rx_ok
    script = f"""#!/usr/bin/env python3
import sys
from pathlib import Path
mode = sys.argv[sys.argv.index("-tclargs") + 1] if "-tclargs" in sys.argv else "read"
wf = Path({str(win_file)!r})
w = int(wf.read_text()) if wf.exists() else 0
w += 1
wf.write_text(str(w))
status = 0xFC83000F | ((w & 0xFF) << 4)
is_set = (mode == "set")
bi = 0 if is_set else {bridge_in}
bo = 0 if is_set else {bridge_out}
bd = 0 if is_set else {bridge_drop}
ur = 0 if is_set else {udp_v}
print("JSON_START")
print("USR_ACCESS=0xaf000016")
print(f"IN:status_word={{status:08x}}")
print("IN:snap_data_sys_1=f00fffff")
print(f"IN:snap_data_sys_2={{ur:08x}}")
print("IN:snap_data_sys_8=00000000")
print("IN:snap_data_sys_9=00000000")
print("IN:snap_data_sys_10=00000000")
print(f"IN:snap_data_sys_13={{bi:08x}}")
print(f"IN:snap_data_sys={{bd:08x}}")
print(f"IN:snap_pcie_sys_1={{bo:08x}}")
print("IN:snap_pcie_sys_11=00000000")
print("IN:snap_pcie_sys_12=00ff0000")
print("OUT:vio_cmd=0618c00")
print("JSON_END")
"""
    path.write_text(script)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def main() -> int:
    run_dir = Path(tempfile.mkdtemp(prefix="agy-a3-rfchar-guards-offline-", dir="/home/dingjl/apertureforge/build"))
    results: List[Dict[str, Any]] = []

    def rec(name: str, passed: bool, detail: Any) -> None:
        tag = "PASS" if passed else "FAIL"
        print(f"[{tag}] {name}: {detail}", flush=True)
        results.append({"name": name, "passed": bool(passed), "detail": detail})

    # =========================================================================
    # ITEM 2: 4-mode RF char via exact production `run_rf_char_suite()`
    # =========================================================================
    n_ts = 80  # 0.008 s -> 640 frames/mode (sample_idx 0..79, slice_sec=0.004 -> 40 ts/slice)
    dur_s = n_ts / 10000.0
    slice_s = 0.004
    exp_frames = n_ts * 8

    # Test 1: All 4 modes normal PASS
    c1_dir = run_dir / "case1_rfchar_4modes_pass"
    c1_dir.mkdir()
    modes = rfc.build_default_modes_spec()
    stream_files: Dict[str, Path] = {}
    for m_idx, (mname, smap) in enumerate(modes):
        sf = c1_dir / f"stream_{mname}.bin"
        write_rf_stream(sf, epoch=500 + m_idx, n_ts=n_ts, slots_by_ch=smap, seed=100 + m_idx)
        stream_files[mname] = sf

    def make_pass_adapter(mname: str, epoch: int, dmap: Dict[int, List[int]], last_sidx: int) -> mc.MultiChLiveBoardAdapter:
        mdir = c1_dir / f"shim_{mname}"
        mdir.mkdir(exist_ok=True)
        xs = write_fake_xsdb(mdir / "xsdb", state_file=mdir / "st.json", version=0xAF510008, tx_packets=exp_frames)
        vv = write_fake_vivado(mdir / "vivado", bridge_in=exp_frames, bridge_out=exp_frames, bridge_drop=0)
        tcl = mdir / "ku5p.tcl"
        tcl.write_text("# mock")
        return mc.MultiChLiveBoardAdapter(
            n_ch=8, xsdb_bin=str(xs), vivado_bin=str(vv), ku5p_reset_tcl=str(tcl),
            physical_dac_banks=8, rf_loopback_comb=True, dac_waveforms=dmap,
            expected_t510_version=0xAF510008, gt_rx_lpm=True, ch_settle_ms=1,
        )

    # Run per-mode with its matching stream file by passing dev_path via single-mode or wrapper:
    # Even better: run_rf_char_suite takes a single dev_path, so for 4 distinct streams let's pass a tiny
    # reader wrapper OR test each mode stream! Actually, run_rf_char_suite calls reader_bin with dev_path.
    # Let's build a 5-line mock reader shim that picks stream_<mode>.bin from tag!
    mux_reader = c1_dir / "af_xdma_sync_read_mode_mock"
    mux_reader.write_text(f"""#!/usr/bin/env python3
import os, subprocess, sys, tempfile, threading
from pathlib import Path
args = list(sys.argv[1:])
mode_sf = None
for i, a in enumerate(args):
    if a == "--mock-stream-file" and i + 1 < len(args):
        mode_sf = args[i + 1]
        del args[i:i+2]
        break
# Find dev arg (either placeholder.bin or direct .bin file)
dev_idx = None
for i, a in enumerate(args):
    if a.endswith(".bin"):
        dev_idx = i
        if mode_sf is None:
            mode_sf = a
        break
assert mode_sf is not None and dev_idx is not None
tdir = tempfile.mkdtemp(prefix="af_fifo_")
fifo = os.path.join(tdir, "dev.fifo")
os.mkfifo(fifo)
args[dev_idx] = fifo
def feed():
    data = Path(mode_sf).read_bytes()
    with open(fifo, "wb", buffering=0) as wf:
        for off in range(0, len(data), 8032):
            try:
                wf.write(data[off:off+8032])
            except BrokenPipeError:
                break
th = threading.Thread(target=feed, daemon=True)
th.start()
rc = subprocess.call([{str(READER_MOCK)!r}] + args)
th.join(timeout=2.0)
try:
    os.unlink(fifo); os.rmdir(tdir)
except OSError:
    pass
sys.exit(rc)
""")
    mux_reader.chmod(mux_reader.stat().st_mode | stat.S_IXUSR)
    placeholder = c1_dir / "placeholder.bin"
    placeholder.write_bytes(b"")

    rep1 = rfc.run_rf_char_suite(
        out_dir=c1_dir / "suite_out",
        reader_bin=mux_reader,
        verifier_bin=VERIFIER_BIN,
        epoch_base=500,
        duration_s=dur_s,
        slice_sec=slice_s,
        expected_t510_version=0xAF510008,
        gt_rx_lpm=True,
        live_authorized=False,
        dry_run=True,
        dev_path=str(placeholder),
        ku5p_check_py=KU5P_CHECK_PY,
        monitor_interval_s=0.2,
        pause_between_modes_s=0.0,
        adapter_factory=make_pass_adapter,
        reader_extra_args_factory=lambda mname, ep, smap: ["--mock-stream-file", str(stream_files[mname])],
        state_dir=c1_dir / "state",
        numa_node=None,
        verifier_cpus=None,
        drain_poll_timeout_s=2.0,
        drain_poll_interval_s=0.05,
    )
    ok1 = (
        rep1["all_captures_pass"] is True
        and rep1["all_transport_pass"] is True
        and rep1["all_rf_pass"] is True
        and all(
            rep1["modes"][m]["transport_audit"]["stop_window_limit_hex"] == f"0x{0x80000000 | (n_ts - 1):08x}"
            and rep1["modes"][m]["transport_audit"]["t510_tx_packets"] == exp_frames
            and rep1["modes"][m]["transport_audit"]["ku5p_bridge_in"] == exp_frames
            and rep1["modes"][m]["transport_audit"]["ku5p_bridge_out"] == exp_frames
            and rep1["modes"][m]["transport_audit"]["ku5p_bridge_drop"] == 0
            and rep1["modes"][m]["transport_audit"]["ku5p_inflight_residual"] == 0
            and rep1["modes"][m]["transport_audit"]["stop_dac_ctrl_zeroed"] is True
            and rep1["modes"][m]["transport_audit"]["slices_verified"] is True
            for m, _ in modes
        )
    )
    rec("rf_char_4modes_normal_pass", ok1, {
        m: {
            "status": rep1["modes"][m]["mode_status"],
            "limit": rep1["modes"][m]["transport_audit"]["stop_window_limit_hex"],
            "tx_in_out_host": [
                rep1["modes"][m]["transport_audit"]["t510_tx_packets"],
                rep1["modes"][m]["transport_audit"]["ku5p_bridge_in"],
                rep1["modes"][m]["transport_audit"]["ku5p_bridge_out"],
                rep1["modes"][m]["transport_audit"]["host_frames_good"],
            ],
            "hit_pct": (rep1["modes"][m]["rf_analysis"] or {}).get("overall", {}).get("overall_hit_rate_pct"),
        }
        for m, _ in modes
    })

    # Helper for single-mode RF char counterexamples via exact same `run_rf_char_suite`
    single_mode_spec = [("single_tone", {ch: [100 + 100 * ch] for ch in range(8)})]

    # Test 2a: Window limit write ignored / misread -> MUST FAIL
    c2a_dir = run_dir / "case2a_window_misread"
    c2a_dir.mkdir()
    sf2 = c2a_dir / "s.bin"
    write_rf_stream(sf2, epoch=510, n_ts=n_ts, slots_by_ch=single_mode_spec[0][1])

    def adap_2a(mname, ep, dmap, ls):
        xs = write_fake_xsdb(c2a_dir / "xsdb", state_file=c2a_dir / "st.json", version=0xAF510008, tx_packets=exp_frames, fault_mode="capture_limit_write_ignored")
        vv = write_fake_vivado(c2a_dir / "vivado", bridge_in=exp_frames, bridge_out=exp_frames, bridge_drop=0)
        tcl = c2a_dir / "ku5p.tcl"; tcl.write_text("# mock")
        return mc.MultiChLiveBoardAdapter(n_ch=8, xsdb_bin=str(xs), vivado_bin=str(vv), ku5p_reset_tcl=str(tcl),
                                          physical_dac_banks=8, rf_loopback_comb=True, dac_waveforms=dmap,
                                          expected_t510_version=0xAF510008, gt_rx_lpm=True, ch_settle_ms=1)

    rep2a = rfc.run_rf_char_suite(
        out_dir=c2a_dir / "out", reader_bin=mux_reader, verifier_bin=VERIFIER_BIN,
        epoch_base=510, duration_s=dur_s, slice_sec=slice_s, expected_t510_version=0xAF510008,
        dry_run=True, dev_path=str(sf2), ku5p_check_py=KU5P_CHECK_PY, pause_between_modes_s=0.0,
        modes_spec=single_mode_spec, adapter_factory=adap_2a, reader_extra_args_factory=lambda *_: [],
        state_dir=c2a_dir / "state", numa_node=None, verifier_cpus=None, drain_poll_timeout_s=1.5, drain_poll_interval_s=0.05,
    )
    ok2a = (not rep2a["all_captures_pass"]) and any("capture_window_readback_failed" in str(r) for r in (rep2a["modes"]["single_tone"]["abort_reasons"] or []))
    rec("rf_char_rejects_window_limit_misread", ok2a, rep2a["modes"]["single_tone"]["abort_reasons"])

    # Test 2b: Non-window firmware (0xAF510006) -> MUST FAIL
    c2b_dir = run_dir / "case2b_window_unsupported_fw"
    c2b_dir.mkdir()
    def adap_2b(mname, ep, dmap, ls):
        xs = write_fake_xsdb(c2b_dir / "xsdb", state_file=c2b_dir / "st.json", version=0xAF510006, tx_packets=exp_frames)
        vv = write_fake_vivado(c2b_dir / "vivado", bridge_in=exp_frames, bridge_out=exp_frames, bridge_drop=0)
        tcl = c2b_dir / "ku5p.tcl"; tcl.write_text("# mock")
        return mc.MultiChLiveBoardAdapter(n_ch=8, xsdb_bin=str(xs), vivado_bin=str(vv), ku5p_reset_tcl=str(tcl),
                                          physical_dac_banks=8, rf_loopback_comb=True, dac_waveforms=dmap,
                                          expected_t510_version=0xAF510006, ch_settle_ms=1)

    rep2b = rfc.run_rf_char_suite(
        out_dir=c2b_dir / "out", reader_bin=mux_reader, verifier_bin=VERIFIER_BIN,
        epoch_base=511, duration_s=dur_s, slice_sec=slice_s, expected_t510_version=0xAF510006,
        dry_run=True, dev_path=str(sf2), ku5p_check_py=KU5P_CHECK_PY, pause_between_modes_s=0.0,
        modes_spec=single_mode_spec, adapter_factory=adap_2b, reader_extra_args_factory=lambda *_: [],
        state_dir=c2b_dir / "state", numa_node=None, verifier_cpus=None, drain_poll_timeout_s=1.5, drain_poll_interval_s=0.05,
    )
    ok2b = (not rep2b["all_captures_pass"]) and any("capture_window_unsupported_firmware" in str(r) for r in (rep2b["modes"]["single_tone"]["abort_reasons"] or []))
    rec("rf_char_rejects_missing_window_firmware", ok2b, rep2b["modes"]["single_tone"]["abort_reasons"])

    # Test 3: Source transmits excess packets past window -> MUST FAIL
    c3_dir = run_dir / "case3_excess_tx"
    c3_dir.mkdir()
    sf3 = c3_dir / "s.bin"
    write_rf_stream(sf3, epoch=512, n_ts=n_ts, slots_by_ch=single_mode_spec[0][1])

    def adap_3(mname, ep, dmap, ls):
        xs = write_fake_xsdb(c3_dir / "xsdb", state_file=c3_dir / "st.json", version=0xAF510008, tx_packets=exp_frames + 64)
        vv = write_fake_vivado(c3_dir / "vivado", bridge_in=exp_frames + 64, bridge_out=exp_frames, bridge_drop=64)
        tcl = c3_dir / "ku5p.tcl"; tcl.write_text("# mock")
        return mc.MultiChLiveBoardAdapter(n_ch=8, xsdb_bin=str(xs), vivado_bin=str(vv), ku5p_reset_tcl=str(tcl),
                                          physical_dac_banks=8, rf_loopback_comb=True, dac_waveforms=dmap,
                                          expected_t510_version=0xAF510008, gt_rx_lpm=True, ch_settle_ms=1)

    rep3 = rfc.run_rf_char_suite(
        out_dir=c3_dir / "out", reader_bin=mux_reader, verifier_bin=VERIFIER_BIN,
        epoch_base=512, duration_s=dur_s, slice_sec=slice_s, expected_t510_version=0xAF510008,
        dry_run=True, dev_path=str(sf3), ku5p_check_py=KU5P_CHECK_PY, pause_between_modes_s=0.0,
        modes_spec=single_mode_spec, adapter_factory=adap_3, reader_extra_args_factory=lambda *_: [],
        state_dir=c3_dir / "state", numa_node=None, verifier_cpus=None, drain_poll_timeout_s=1.5, drain_poll_interval_s=0.05,
    )
    m3 = rep3["modes"]["single_tone"]
    ok3 = (not rep3["all_captures_pass"]) and (m3["transport_audit"]["source_window_verified"] is False)
    rec("rf_char_rejects_excess_tx_past_window", ok3, {"tr_errs": m3["transport_errors"], "failed": m3["failed_checks"]})

    # Test 4: Non-zero KU5P inflight residual (like historical 358 frames) -> MUST FAIL
    c4_dir = run_dir / "case4_nonzero_residual"
    c4_dir.mkdir()
    sf4 = c4_dir / "s.bin"
    write_rf_stream(sf4, epoch=513, n_ts=n_ts, slots_by_ch=single_mode_spec[0][1])

    def adap_4(mname, ep, dmap, ls):
        xs = write_fake_xsdb(c4_dir / "xsdb", state_file=c4_dir / "st.json", version=0xAF510008, tx_packets=exp_frames + 358)
        vv = write_fake_vivado(c4_dir / "vivado", bridge_in=exp_frames + 358, bridge_out=exp_frames, bridge_drop=0)
        tcl = c4_dir / "ku5p.tcl"; tcl.write_text("# mock")
        return mc.MultiChLiveBoardAdapter(n_ch=8, xsdb_bin=str(xs), vivado_bin=str(vv), ku5p_reset_tcl=str(tcl),
                                          physical_dac_banks=8, rf_loopback_comb=True, dac_waveforms=dmap,
                                          expected_t510_version=0xAF510008, gt_rx_lpm=True, ch_settle_ms=1)

    rep4 = rfc.run_rf_char_suite(
        out_dir=c4_dir / "out", reader_bin=mux_reader, verifier_bin=VERIFIER_BIN,
        epoch_base=513, duration_s=dur_s, slice_sec=slice_s, expected_t510_version=0xAF510008,
        dry_run=True, dev_path=str(sf4), ku5p_check_py=KU5P_CHECK_PY, pause_between_modes_s=0.0,
        modes_spec=single_mode_spec, adapter_factory=adap_4, reader_extra_args_factory=lambda *_: [],
        state_dir=c4_dir / "state", numa_node=None, verifier_cpus=None, drain_poll_timeout_s=0.5, drain_poll_interval_s=0.05,
    )
    m4 = rep4["modes"]["single_tone"]
    ok4 = (not rep4["all_captures_pass"]) and (m4["transport_audit"]["stop_drain_verified"] is False) and (m4["transport_audit"]["ku5p_after_ok"] is False)
    rec("rf_char_rejects_nonzero_ku5p_residual", ok4, {"tr_errs": m4["transport_errors"], "failed": m4["failed_checks"]})

    # =========================================================================
    # ITEM 3: Hardened VCCINT (0.820V), Temp (75C), Missing SYSMON, Link Unlock,
    #         and Uncorrected FEC auto-abort & safe-stop counterexamples
    # =========================================================================
    def run_guard_case(cname: str, **xsdb_kw: Any) -> Dict[str, Any]:
        gdir = run_dir / cname
        gdir.mkdir()
        # Use a slow-paced mock FIFO/stream via a tiny reader that emits slowly enough for monitor_interval_s=0.05 to fire!
        g_stream = gdir / "g.bin"
        write_rf_stream(g_stream, epoch=600, n_ts=40, slots_by_ch=single_mode_spec[0][1])
        slow_reader = gdir / "af_xdma_sync_read_slow_mock"
        slow_reader.write_text(f"""#!/usr/bin/env python3
import signal, sys, time
from pathlib import Path
stop = False
def h(s, f):
    global stop
    stop = True
signal.signal(signal.SIGTERM, h)
signal.signal(signal.SIGINT, h)
sys.stderr.write("READY mode=sync read_sz=128512 strict_align=1\\n")
sys.stderr.flush()
raw = Path({str(g_stream)!r}).read_bytes()
# Drip 8 frames every 0.04s so monitor poll fires mid-run
chunk = 8032 * 8
off = 0
while not stop and off < len(raw):
    try:
        sys.stdout.buffer.write(raw[off:off+chunk])
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        break
    off += chunk
    time.sleep(0.06)
while not stop:
    time.sleep(0.05)
""")
        slow_reader.chmod(slow_reader.stat().st_mode | stat.S_IXUSR)
        xs = write_fake_xsdb(gdir / "xsdb", state_file=gdir / "st.json", version=0xAF510008, tx_packets=320, **xsdb_kw)
        vv = write_fake_vivado(gdir / "vivado", bridge_in=320, bridge_out=320, bridge_drop=0)
        tcl = gdir / "ku5p.tcl"; tcl.write_text("# mock")
        adap = mc.MultiChLiveBoardAdapter(
            n_ch=8, xsdb_bin=str(xs), vivado_bin=str(vv), ku5p_reset_tcl=str(tcl),
            physical_dac_banks=8, expected_t510_version=0xAF510008, gt_rx_lpm=True, ch_settle_ms=1,
        )
        res = mc.run_sync_multich(
            tag=cname, n_ch=8, out_dir=gdir / "out", dev_path=str(g_stream),
            reader_bin=slow_reader, verifier_bin=VERIFIER_BIN, epoch=600,
            duration_s=0.004, dry_run=True, state_dir=gdir / "state",
            adapter=adap, ku5p_check_py=KU5P_CHECK_PY, require_ku5p_check=True,
            monitor_interval_s=0.05, physical_dac_banks=8,
            formal_a3=True,
            min_duration_s=0.0001, max_duration_s=10.0,
            min_rate_pps=1.0, max_rate_pps=1e7,
            expected_start_sample_idx=0, expected_end_sample_idx=39,
            expected_rf_signatures="0:100:10000,1:200:10000,2:300:10000,3:400:10000,4:500:10000,5:600:10000,6:700:10000,7:800:10000",
        )
        st = json.loads((gdir / "st.json").read_text())
        res["_final_xsdb_state"] = st
        return res

    # Test 5: VCCINT = 0.8180 V (v_raw=0x45D0) -> MUST abort under formal_a3 default 0.820V (even though > legacy 0.80V!)
    r5 = run_guard_case("case5_vccint_0818v_abort", monitor_v_raw=0x45D0)
    ok5 = (
        r5["status"] == "FAIL"
        and any("sysmon_vccint_out_of_range" in str(a) for a in r5.get("abort_reasons", []))
        and r5["thermal_power_guard"]["on_chip_sysmon_thresholds"]["min_vccint_v"] == 0.82
        and r5["_final_xsdb_state"]["dac_ctrl"] == 0
        and (r5["_final_xsdb_state"]["ctrl"] & 0x9) == 0
    )
    rec("guard_vccint_below_0820v_aborts_and_safe_stops", ok5, {
        "abort": r5.get("abort_reasons"),
        "min_v": r5["thermal_power_guard"]["on_chip_sysmon_thresholds"]["min_vccint_v"],
        "dac_ctrl": r5["_final_xsdb_state"]["dac_ctrl"],
    })

    # Test 6: PL die temp = 76.5 C (t_raw=0xB370 -> 76.62 C) -> MUST abort under formal_a3 default 75.0C (< legacy 85.0C!)
    r6 = run_guard_case("case6_temp_76c_abort", monitor_t_raw=0xB370)
    ok6 = (
        r6["status"] == "FAIL"
        and any("sysmon_temp_out_of_range" in str(a) for a in r6.get("abort_reasons", []))
        and r6["thermal_power_guard"]["on_chip_sysmon_thresholds"]["max_temp_c"] == 75.0
        and r6["_final_xsdb_state"]["dac_ctrl"] == 0
        and (r6["_final_xsdb_state"]["ctrl"] & 0x9) == 0
    )
    rec("guard_temp_above_75c_aborts_and_safe_stops", ok6, {
        "abort": r6.get("abort_reasons"),
        "max_t": r6["thermal_power_guard"]["on_chip_sysmon_thresholds"]["max_temp_c"],
        "dac_ctrl": r6["_final_xsdb_state"]["dac_ctrl"],
    })

    # Test 7: Missing critical SYSMON telemetry -> MUST abort and safe-stop
    r7 = run_guard_case("case7_missing_sysmon_abort", monitor_missing_sysmon=True)
    ok7 = (
        r7["status"] == "FAIL"
        and any("sysmon_missing" in str(a) for a in r7.get("abort_reasons", []))
        and r7["_final_xsdb_state"]["dac_ctrl"] == 0
        and (r7["_final_xsdb_state"]["ctrl"] & 0x9) == 0
    )
    rec("guard_missing_sysmon_aborts_and_safe_stops", ok7, {
        "abort": r7.get("abort_reasons"), "dac_ctrl": r7["_final_xsdb_state"]["dac_ctrl"],
    })

    # Test 8: Link unlock -> MUST abort and safe-stop
    r8 = run_guard_case("case8_link_unlock_abort", monitor_link_unlock=True)
    ok8 = (
        r8["status"] == "FAIL"
        and any("t510_latched_fault" in str(a) or "cmac" in str(a) for a in r8.get("abort_reasons", []))
        and r8["_final_xsdb_state"]["dac_ctrl"] == 0
        and (r8["_final_xsdb_state"]["ctrl"] & 0x9) == 0
    )
    rec("guard_link_unlock_aborts_and_safe_stops", ok8, {
        "abort": r8.get("abort_reasons"), "dac_ctrl": r8["_final_xsdb_state"]["dac_ctrl"],
    })

    # Test 9: Uncorrected RS-FEC on 0xAF510008 -> MUST abort and safe-stop
    r9 = run_guard_case("case9_fec_uncorr_abort", monitor_fec_uncorr=1)
    ok9 = (
        r9["status"] == "FAIL"
        and any("t510_rx_fec_uncorr_nonzero" in str(a) for a in r9.get("abort_reasons", []))
        and r9["_final_xsdb_state"]["dac_ctrl"] == 0
        and (r9["_final_xsdb_state"]["ctrl"] & 0x9) == 0
    )
    rec("guard_uncorr_fec_aborts_and_safe_stops", ok9, {
        "abort": r9.get("abort_reasons"), "dac_ctrl": r9["_final_xsdb_state"]["dac_ctrl"],
    })

    passed = sum(1 for r in results if r["passed"])
    print(f"\nA3 RF_CHAR & GUARDS OFFLINE SUMMARY: {passed}/{len(results)} PASS -> {run_dir}")
    (run_dir / "summary.json").write_text(json.dumps({
        "passed": passed, "total": len(results), "results": results,
        "utc_finished": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
