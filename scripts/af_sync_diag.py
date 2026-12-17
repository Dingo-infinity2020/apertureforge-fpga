#!/usr/bin/env python3
"""ApertureForge Single-Channel Synchronous XDMA Diagnostic Entrypoint (DIAG_STOP_1CH).

Design invariants (per docs/a-sync-diag-cleanup-gemini.zh-CN.md & reports/d0-sync-field-review-20261215.zh-CN.md):
- One unified control flow shared by offline dry-run simulation (MockBoardAdapter)
  and the real T510/KU5P external-command adapter (LiveBoardAdapter).
- Fixed single-board 1-RF-channel synchronous parameters (verified R4 direct-connect contract):
    n_ch=1, n_tones=1000, fs_tod_hz=10000.0, frame_bytes=8032, rf_mask=0x01,
    CTRL idle low=0x0080 (ch_mask=0x00, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0),
    CTRL live low=0x0189 (ch_mask=0x01, dst_ku5p=1, dsp_rst=0, tx_en=1, dac_en=1),
    high 16-bit = cfg_epoch, AF_SYNC_STRICT_ALIGN=1, af_xdma_sync_read only
    (rejects AIO / fallback), af_a0_verify single-board mode.
- Baseline CTRL idle check BEFORE any register write: rejects active/non-idle
  CTRL (e.g. 0x000f0189) with 0 writes.
- Unified bounded cleanup after ANY register modification during RF0 preparation:
  if RF0 clock enable or tone-table write occurred and a subsequent table write,
  reader/verifier launch, or READY check fails, executes bounded safe_stop and
  verifies full 32-bit idle CTRL readback (0x{epoch}0080). Verified idle leaves
  capture FAIL without locking; unconfirmed idle persists the physical-device lock.
- Aligned end-to-end timeouts: outer supervisor stop/start/monitor callback timeouts
  always exceed inner external-command timeout + SIGTERM grace + SIGKILL reap so
  valid slow stops (e.g. 0.65s) complete cleanly and true timeouts are reaped before
  returning with zero leftover process groups and zero late writes.
- Physical-resource-bound exclusive process mutex (fcntl.flock) and persistent
  fault lockout file (cannot be bypassed by changing out_dir or state_dir on live
  hardware devices).
- Live hardware execution remains gated by --live-authorized AND LIVE_ADAPTER_REVIEWED.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from af_dma_supervisor import run_supervised_capture, validate_stop_readback  # noqa: E402

# Fixed single-board 1-RF-channel synchronous diagnostic constants (verified R4 direct-connect contract)
DIAG_SCOPE = "DIAG_STOP_1CH"
FIXED_N_CH = 1
FIXED_N_TONES = 1000
FIXED_FS_TOD_HZ = 10000.0
FIXED_FRAME_BYTES = 8032
FIXED_RF_MASK = 0x01
RECOMMENDED_DURATION_S = 5.0
RECOMMENDED_EXPECTED_FRAMES = int(FIXED_N_CH * FIXED_FS_TOD_HZ * RECOMMENDED_DURATION_S)  # 50,000

# R4 CTRL register bitfield (rtl/t510_rfdc_r4_engine.sv):
#   [31:16]=epoch, [15:8]=ch_mask, [7]=dst_ku5p, [4]=dsp_rst, [3]=tx_en, [2]=dac_dc_cw_en, [1]=cap_arm, [0]=dac_play_en
CTRL_IDLE_LOW = 0x0080                                # ch_mask=0x00, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0
CTRL_GLOBAL_RST_LOW = 0x0090                          # ch_mask=0x00, dst_ku5p=1, dsp_rst=1, tx_en=0, dac_en=0
CTRL_RF0_CLK_LOW = (FIXED_RF_MASK << 8) | 0x80       # 0x0180: RF0 clock enable, pre-LUT
CTRL_LIVE_LOW = (FIXED_RF_MASK << 8) | 0x89          # 0x0189: RF0 live stream to KU5P (tx_en=1, dac_en=1)
CTRL_LOW_MASK = 0xFFFF
CTRL_ACTIVE_BITS_MASK = 0xFF1F                        # any channel mask, dsp_rst, tx_en, cw, cap_arm, or dac_en

# Verified R4 T510/KU5P hardware constants (scripts/t510_r4_live_verify.py & a3_rf_loopback_xdma_verify.py)
DEFAULT_XSDB_BIN = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/xsdb"
DEFAULT_HW_URL = "tcp:localhost:3146"
DEFAULT_T510_SERIAL = "210279736335A"
T510_REG_BASE = 0x80080000
EXPECTED_T510_VERSION = 0xAF510004
EXPECTED_RFCLK_MIN_MHZ = 380.0
EXPECTED_RFCLK_MAX_MHZ = 388.0
EXPECTED_CMAC_READY_MASK = 0x07
EXPECTED_XDMA_BUILD_ID = "e77d456b474cdb569da739dad155fd4c64eff354"
EXPECTED_C2H_NODE = "238:36"
DEFAULT_VIVADO_BIN = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/vivado"
DEFAULT_KU5P_VIO_CMD = "0618c00"
EXPECTED_KU5P_USR_ACCESS = "0xaf000014"
LIVE_DEFAULT_CMD_TIMEOUT_S = 30.0
LIVE_DEFAULT_STOP_TIMEOUT_S = 10.0
LIVE_DEFAULT_MONITOR_TIMEOUT_S = 8.0
LIVE_DEFAULT_MONITOR_INTERVAL_S = 1.5
LIVE_DEFAULT_KU5P_RESET_TIMEOUT_S = 45.0

FS_ADC_HZ = 3072.0e6
F_NCO_HZ = 2304.0e6
N_DAC_SAMPLES = 16384
DF_DAC_HZ = FS_ADC_HZ / N_DAC_SAMPLES  # 187.5 kHz exact
FS_PFB_HZ = 3.0e6

# Released 2026-12-15 under one-time explicit user authorization after live Run 1-5 verification;
# subsequent releases still require Codex review or explicit user approval.
LIVE_ADAPTER_REVIEWED = True

DEFAULT_DEVICE_STATE_ROOT = Path(tempfile.gettempdir()) / "af_sync_diag_device_state"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_ctrl(
    epoch: int,
    ch_mask: int = 0x00,
    dst_ku5p: int = 1,
    dsp_rst: int = 0,
    tx_en: int = 0,
    dac_en: int = 0,
) -> int:
    return (
        ((epoch & 0xFFFF) << 16)
        | ((ch_mask & 0xFF) << 8)
        | ((dst_ku5p & 1) << 7)
        | ((dsp_rst & 1) << 4)
        | ((tx_en & 1) << 3)
        | (dac_en & 1)
    )


def build_rf0_tone_table(n_tones: int = FIXED_N_TONES, ch_sel: int = 0) -> List[Tuple[int, int]]:
    """Pure-Python deterministic 1,000-tone RF0 resonator table matching t510_r4_live_verify.py."""
    entries: List[Tuple[int, int]] = []
    for idx in range(n_tones):
        if n_tones > 1:
            k_f = -3988.0 + (7976.0 * idx) / (n_tones - 1)
        else:
            k_f = 0.0
        k = int(round(k_f))
        f_rf = F_NCO_HZ + k * DF_DAC_HZ
        f_alias = FS_ADC_HZ - f_rf
        bin_idx = int(round(f_alias / 1.5e6))
        f_off = f_alias - bin_idx * 1.5e6
        step = int(round(-f_off / FS_PFB_HZ * (1 << 24))) & 0xFFFFFF
        addr_w = ((ch_sel & 0xF) << 26) | ((bin_idx & 0x3FF) << 16) | (idx & 0x3FF)
        entries.append((addr_w, step))
    return entries


def parse_mrd_regs(output: str, base_addr: int = T510_REG_BASE) -> Dict[int, int]:
    """Parse xsdb `mrd 0x80080000 16` output lines into {offset: uint32}."""
    vals: Dict[int, int] = {}
    for line in output.splitlines():
        if ":" not in line:
            continue
        parts = line.split(":", 1)
        left = parts[0].strip()
        right_tokens = parts[1].strip().split()
        if not right_tokens:
            continue
        try:
            addr = int(left, 16)
            val = int(right_tokens[0], 16)
        except ValueError:
            continue
        if addr >= base_addr and (addr - base_addr) <= 0x100:
            vals[addr - base_addr] = val & 0xFFFFFFFF
    return vals


def parse_t510_ctrl_line(output: str) -> Optional[str]:
    """Extract strict `T510_CTRL=0xXXXXXXXX` line from xsdb output."""
    m = re.search(r"\bT510_CTRL=(0[xX][0-9a-fA-F]{1,8})\b", output)
    return m.group(1) if m else None


def derive_device_state_dir(dev_path: str, t510_serial: str = DEFAULT_T510_SERIAL) -> Path:
    """Bind physical-resource state/lock directory to device + T510 serial (independent of out_dir)."""
    norm = os.path.realpath(dev_path) if os.path.exists(dev_path) else os.path.abspath(dev_path)
    key_raw = f"{t510_serial}|{norm}"
    digest = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    return DEFAULT_DEVICE_STATE_ROOT / f"dev_{digest}"


def read_host_xdma_preflight(dev_path: str = "/dev/xdma0_c2h_0") -> Dict[str, Any]:
    """Read-only host XDMA preflight snapshot (never modifies driver or opens device)."""
    info: Dict[str, Any] = {
        "dev_path": dev_path,
        "boot_id": None,
        "xdma_refcnt": None,
        "c2h_node": None,
        "c2h_is_char": False,
        "expected_build_id": EXPECTED_XDMA_BUILD_ID,
        "expected_c2h_node": EXPECTED_C2H_NODE,
    }
    boot_p = Path("/proc/sys/kernel/random/boot_id")
    if boot_p.is_file():
        info["boot_id"] = boot_p.read_text(encoding="utf-8").strip()
    ref_p = Path("/sys/module/xdma/refcnt")
    if ref_p.is_file():
        try:
            info["xdma_refcnt"] = int(ref_p.read_text(encoding="utf-8").strip())
        except ValueError:
            info["xdma_refcnt"] = None
    try:
        st = os.stat(dev_path)
        import stat as stat_mod
        info["c2h_is_char"] = stat_mod.S_ISCHR(st.st_mode)
        if info["c2h_is_char"]:
            info["c2h_node"] = f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}"
    except OSError:
        pass
    return info


def run_bounded_control_cmd(
    argv: List[str],
    timeout_s: float,
    grace_s: float = 0.5,
    on_spawn: Optional[Callable[[subprocess.Popen], None]] = None,
    on_exit: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    """Run an external control subprocess in its own process group with bounded reaping."""
    t0 = time.monotonic()
    rec: Dict[str, Any] = {
        "argv": list(argv),
        "pid": None,
        "rc": None,
        "timed_out": False,
        "killed": False,
        "still_alive": False,
        "stdout": "",
        "stderr": "",
        "elapsed_ms": 0.0,
    }
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    rec["pid"] = proc.pid
    try:
        try:
            if on_spawn is not None:
                on_spawn(proc)
            out_b, err_b = proc.communicate(timeout=timeout_s)
            rec["rc"] = proc.returncode
            rec["stdout"] = out_b.decode("utf-8", errors="replace")[-4000:]
            rec["stderr"] = err_b.decode("utf-8", errors="replace")[-4000:]
        except subprocess.TimeoutExpired:
            rec["timed_out"] = True
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                out_b, err_b = proc.communicate(timeout=grace_s)
                rec["rc"] = proc.returncode
                rec["stdout"] = out_b.decode("utf-8", errors="replace")[-4000:]
                rec["stderr"] = err_b.decode("utf-8", errors="replace")[-4000:]
            except subprocess.TimeoutExpired:
                rec["killed"] = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    out_b, err_b = proc.communicate(timeout=0.5)
                    rec["rc"] = proc.returncode
                    rec["stdout"] = out_b.decode("utf-8", errors="replace")[-4000:]
                    rec["stderr"] = err_b.decode("utf-8", errors="replace")[-4000:]
                except subprocess.TimeoutExpired:
                    rec["still_alive"] = proc.poll() is None
                    rec["rc"] = proc.returncode
        except BaseException:
            # Manual stop (SIGINT/SIGTERM) or unexpected BaseException while control subprocess is active:
            # terminate process group with bounded grace and reap before propagating.
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.communicate(timeout=grace_s)
            except BaseException:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    proc.communicate(timeout=0.5)
                except BaseException:
                    pass
            if proc.poll() is None:
                rec["still_alive"] = True
            raise
    finally:
        if on_exit is not None:
            on_exit()
    rec["elapsed_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
    return rec


class BoardControlAdapter:
    """Abstract control/monitor interface shared by mock dry-run and live adapters."""

    adapter_kind: str = "abstract"
    cmd_timeout_s: float = 2.0
    stop_timeout_s: float = 2.0
    monitor_timeout_s: float = 1.0
    grace_s: float = 0.5

    def read_baseline(self, epoch: int) -> Dict[str, Any]:
        raise NotImplementedError

    def reset_ku5p_datapath(self, epoch: int) -> Dict[str, Any]:
        return {"ok": True, "skipped": True}

    def prepare_rf0(self, epoch: int) -> Dict[str, Any]:
        """Optional pre-start RF0 clock enable + tone table setup (before reader/start)."""
        return {"ok": True, "modified": False, "skipped": True}

    def issue_start_write(self, epoch: int, ctrl_word: int, mark_dispatched: Callable[[], None]) -> Dict[str, Any]:
        raise NotImplementedError

    def abort_inflight_local_cmd(self) -> Dict[str, Any]:
        return {"killed_local_cmd": False, "still_alive": False}

    def issue_stop_write_and_readback(self, epoch: int, idle_word: int, reason: str) -> Dict[str, Any]:
        raise NotImplementedError

    def read_monitor_status(self, elapsed_s: float) -> Optional[str]:
        raise NotImplementedError

    def has_unreaped_control_child(self) -> bool:
        return False


class LiveBoardAdapter(BoardControlAdapter):
    """Real T510/KU5P external-command (xsdb) adapter.

    Drives T510/KU5P baseline idle checks, verified R4 RF0 preparation (global
    reset before table, RF0 clock enable 0x{epoch}0180, 1,000-tone table), direct
    synchronized start (0x{epoch}0189 + CTRL readback), read-only monitor, and
    safe stop + full 32-bit CTRL readback (0x{epoch}0080) via bounded external
    command subprocesses.
    """

    adapter_kind = "live_xsdb"

    def __init__(
        self,
        *,
        xsdb_bin: str = DEFAULT_XSDB_BIN,
        hw_url: str = DEFAULT_HW_URL,
        t510_serial: str = DEFAULT_T510_SERIAL,
        cmd_timeout_s: float = 4.0,
        stop_timeout_s: float = 3.0,
        monitor_timeout_s: float = 2.0,
        grace_s: float = 0.5,
        program_rf0_table: bool = True,
        expected_version: int = EXPECTED_T510_VERSION,
        rf0_table_entries: Optional[List[Tuple[int, int]]] = None,
        vivado_bin: str = DEFAULT_VIVADO_BIN,
        ku5p_reset_tcl: Optional[str] = None,
        ku5p_vio_cmd: str = DEFAULT_KU5P_VIO_CMD,
        expected_ku5p_usr_access: str = EXPECTED_KU5P_USR_ACCESS,
        ku5p_reset_timeout_s: float = LIVE_DEFAULT_KU5P_RESET_TIMEOUT_S,
    ) -> None:
        self.xsdb_bin = xsdb_bin
        self.hw_url = hw_url
        self.t510_serial = t510_serial
        self.cmd_timeout_s = cmd_timeout_s
        self.stop_timeout_s = stop_timeout_s
        self.monitor_timeout_s = monitor_timeout_s
        self.grace_s = grace_s
        self.program_rf0_table = program_rf0_table
        self.expected_version = expected_version
        self.rf0_table_entries = rf0_table_entries if rf0_table_entries is not None else build_rf0_tone_table()
        self.vivado_bin = vivado_bin
        self.ku5p_reset_tcl = ku5p_reset_tcl
        self.ku5p_vio_cmd = ku5p_vio_cmd
        self.expected_ku5p_usr_access = str(expected_ku5p_usr_access)
        self.ku5p_reset_timeout_s = ku5p_reset_timeout_s

        self._active_proc_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen] = None
        self._trace_lock = threading.Lock()
        self.trace: List[Dict[str, Any]] = []
        self.cmd_records: List[Dict[str, Any]] = []
        self._unreaped_control_child = False
        self._t0 = time.monotonic()

    def _rec(self, op: str, **kw: Any) -> None:
        with self._trace_lock:
            self.trace.append({"t_s": round(time.monotonic() - self._t0, 6), "op": op, **kw})

    def has_unreaped_control_child(self) -> bool:
        return self._unreaped_control_child

    def _build_tcl(self, tcl_body: str) -> str:
        return (
            f"connect -url {self.hw_url}\n"
            f'targets -set -filter {{name =~ "PSU" && jtag_cable_serial =~ "*{self.t510_serial}*"}}\n'
            "configparams force-mem-access 1\n"
            f"{tcl_body}\n"
        )

    def _run_xsdb_cmd(
        self,
        op_name: str,
        tcl_body: str,
        *,
        timeout_s: float,
        track_active: bool = False,
    ) -> Dict[str, Any]:
        full_tcl = self._build_tcl(tcl_body)
        with tempfile.NamedTemporaryFile("w", prefix=f"af_diag_{op_name}_", suffix=".tcl", delete=False) as tf:
            tf.write(full_tcl)
            tcl_path = tf.name

        def _on_spawn(proc: subprocess.Popen) -> None:
            if track_active:
                with self._active_proc_lock:
                    self._active_proc = proc

        def _on_exit() -> None:
            if track_active:
                with self._active_proc_lock:
                    if self._active_proc is not None and self._active_proc.poll() is None:
                        self._unreaped_control_child = True
                    self._active_proc = None

        try:
            rec = run_bounded_control_cmd(
                [self.xsdb_bin, tcl_path],
                timeout_s=timeout_s,
                grace_s=self.grace_s,
                on_spawn=_on_spawn,
                on_exit=_on_exit,
            )
        finally:
            try:
                os.unlink(tcl_path)
            except OSError:
                pass

        if rec.get("still_alive"):
            self._unreaped_control_child = True
        entry = {
            "op": op_name,
            "t_s": round(time.monotonic() - self._t0, 6),
            "tcl_lines": len(full_tcl.splitlines()),
            "tcl_sha256": hashlib.sha256(full_tcl.encode("utf-8")).hexdigest(),
            "tcl_preview": tcl_body[:400],
            **rec,
        }
        with self._trace_lock:
            self.cmd_records.append(entry)
        return entry

    def _validate_regs_health(
        self,
        regs: Dict[int, int],
        *,
        require_idle: bool = False,
    ) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        if not regs or 0x00 not in regs or 0x0C not in regs or 0x08 not in regs or 0x28 not in regs:
            return False, "missing_required_t510_registers", {}
        ctrl = regs[0x00]
        ver = regs[0x0C]
        rfclk_mhz = round(regs[0x08] / 1e5, 3)
        cmac_stat = regs[0x28]
        info = {
            "ctrl": f"0x{ctrl:08x}",
            "status": f"0x{regs.get(0x04, 0):08x}" if 0x04 in regs else None,
            "rfclk_mhz": rfclk_mhz,
            "version": f"0x{ver:08x}",
            "pkts": regs.get(0x20),
            "drops": regs.get(0x24),
            "cmac_stat": f"0x{cmac_stat:08x}",
            "cmac_tx_udp": regs.get(0x2C),
        }
        if ver != self.expected_version:
            return False, f"unexpected_t510_version:0x{ver:08x}:expected_0x{self.expected_version:08x}", info
        if not (EXPECTED_RFCLK_MIN_MHZ <= rfclk_mhz <= EXPECTED_RFCLK_MAX_MHZ):
            return False, f"rfclk_out_of_range:{rfclk_mhz:.3f}MHz", info
        if (cmac_stat & EXPECTED_CMAC_READY_MASK) != EXPECTED_CMAC_READY_MASK:
            return False, f"cmac_not_ready:0x{cmac_stat:08x}", info
        if require_idle and ((ctrl & CTRL_ACTIVE_BITS_MASK) != 0):
            return False, f"baseline_ctrl_not_idle:0x{ctrl:08x}", info
        return True, None, info

    def read_baseline(self, epoch: int) -> Dict[str, Any]:
        rec = self._run_xsdb_cmd("read_baseline", f"puts [mrd 0x{T510_REG_BASE:08X} 16]", timeout_s=self.cmd_timeout_s)
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"baseline_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}"
            self._rec("read_baseline_failed", epoch=epoch, error=err, rc=rec["rc"])
            return {"ok": False, "error": err, "cmd": rec}
        regs = parse_mrd_regs(rec["stdout"])
        ok, err, info = self._validate_regs_health(regs, require_idle=True)
        self._rec("read_baseline", epoch=epoch, ok=ok, error=err, **info)
        return {"ok": ok, "error": err, **info, "cmd": rec}

    def reset_ku5p_datapath(self, epoch: int) -> Dict[str, Any]:
        """Flush stale tail frames from KU5P datapath FIFO while T510 is confirmed idle."""
        if not self.ku5p_reset_tcl:
            return {"ok": True, "skipped": True}
        tcl_path = Path(self.ku5p_reset_tcl)
        if not tcl_path.is_file():
            err = f"ku5p_reset_tcl_missing:{tcl_path}"
            self._rec("ku5p_dp_reset_failed", epoch=epoch, error=err)
            return {"ok": False, "skipped": False, "error": err}

        rec = run_bounded_control_cmd(
            [
                self.vivado_bin,
                "-mode",
                "batch",
                "-nojournal",
                "-nolog",
                "-source",
                str(tcl_path),
                "-tclargs",
                "set",
                self.ku5p_vio_cmd,
                "1",
            ],
            timeout_s=self.ku5p_reset_timeout_s,
            grace_s=self.grace_s,
        )
        if rec.get("still_alive"):
            self._unreaped_control_child = True
        entry = {
            "op": "ku5p_dp_reset",
            "t_s": round(time.monotonic() - self._t0, 6),
            **rec,
        }
        with self._trace_lock:
            self.cmd_records.append(entry)

        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"ku5p_dp_reset_cmd_failed:rc={rec.get('rc')}:timed_out={rec.get('timed_out')}:still_alive={rec.get('still_alive')}"
            self._rec("ku5p_dp_reset_failed", epoch=epoch, error=err, rc=rec["rc"])
            return {"ok": False, "skipped": False, "error": err, "cmd": entry}

        usr_access = None
        vio_cmd = None
        for line in rec["stdout"].splitlines():
            s = line.strip()
            if s.startswith("USR_ACCESS="):
                usr_access = s.split("=", 1)[1].strip().lower()
            elif s.startswith("OUT:vio_cmd="):
                vio_cmd = s.split("=", 1)[1].strip().lower()

        if usr_access != self.expected_ku5p_usr_access.lower() or vio_cmd != self.ku5p_vio_cmd.lower():
            err = f"ku5p_dp_reset_verify_mismatch:usr_access={usr_access}:vio_cmd={vio_cmd}"
            self._rec("ku5p_dp_reset_failed", epoch=epoch, error=err)
            return {
                "ok": False,
                "skipped": False,
                "error": err,
                "usr_access": usr_access,
                "vio_cmd": vio_cmd,
                "cmd": entry,
            }

        self._rec("ku5p_dp_reset", epoch=epoch, usr_access=usr_access, vio_cmd=vio_cmd)
        return {
            "ok": True,
            "skipped": False,
            "usr_access": usr_access,
            "vio_cmd": vio_cmd,
            "cmd": entry,
        }

    def prepare_rf0(self, epoch: int) -> Dict[str, Any]:
        """Verified R4 low-power preparation: global DSP reset -> idle -> RF0 clock enable -> 1,000-tone table."""
        rst_word = build_ctrl(epoch, ch_mask=0x00, dst_ku5p=1, dsp_rst=1, tx_en=0, dac_en=0)
        idle_word = build_ctrl(epoch, ch_mask=0x00, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)
        clk_word = build_ctrl(epoch, ch_mask=FIXED_RF_MASK, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)
        lines = [
            f"mwr 0x{T510_REG_BASE:08X} 0x{rst_word:08X}",
            "after 20",
            f"mwr 0x{T510_REG_BASE:08X} 0x{idle_word:08X}",
            "after 20",
            f"mwr 0x{T510_REG_BASE:08X} 0x{clk_word:08X}",
            "after 20",
            f"puts [mrd 0x{T510_REG_BASE:08X} 16]",
        ]
        rec_clk = self._run_xsdb_cmd("prepare_rf0_clk", "\n".join(lines), timeout_s=self.cmd_timeout_s)
        if rec_clk["timed_out"] or rec_clk["rc"] != 0 or rec_clk["still_alive"]:
            err = f"prepare_rf0_clk_failed:rc={rec_clk['rc']}:timed_out={rec_clk['timed_out']}"
            self._rec("prepare_rf0_failed", epoch=epoch, stage="clk", error=err)
            return {"ok": False, "modified": True, "error": err, "ctrl_clk": f"0x{clk_word:08x}", "cmd": rec_clk}
        regs = parse_mrd_regs(rec_clk["stdout"])
        ok, err, info = self._validate_regs_health(regs, require_idle=False)
        if not ok or regs.get(0x00) != clk_word:
            err_msg = err or f"prepare_rf0_clk_readback_mismatch:got=0x{regs.get(0x00, 0):08x}:exp=0x{clk_word:08x}"
            self._rec("prepare_rf0_failed", epoch=epoch, stage="clk_verify", error=err_msg)
            return {"ok": False, "modified": True, "error": err_msg, "ctrl_clk": f"0x{clk_word:08x}", "regs": info, "cmd": rec_clk}

        self._rec("prepare_rf0_clk", epoch=epoch, ctrl=f"0x{clk_word:08x}", rfclk_mhz=info["rfclk_mhz"])

        if not self.program_rf0_table:
            return {"ok": True, "modified": True, "ctrl_clk": f"0x{clk_word:08x}", "tones_programmed": 0, "regs": info}

        tbl_lines: List[str] = []
        for addr_w, step_w in self.rf0_table_entries:
            tbl_lines.append(f"mwr 0x{T510_REG_BASE + 0x10:08X} 0x{addr_w:08X}")
            tbl_lines.append(f"mwr 0x{T510_REG_BASE + 0x14:08X} 0x{step_w:08X}")
        tbl_lines.append(f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{T510_REG_BASE:08X} 1] 0]]')
        rec_tbl = self._run_xsdb_cmd("prepare_rf0_table", "\n".join(tbl_lines), timeout_s=max(self.cmd_timeout_s, 10.0))
        rb = parse_t510_ctrl_line(rec_tbl["stdout"])
        if rec_tbl["timed_out"] or rec_tbl["rc"] != 0 or rec_tbl["still_alive"] or rb is None:
            err = f"prepare_rf0_table_failed:rc={rec_tbl['rc']}:timed_out={rec_tbl['timed_out']}:rb={rb}"
            self._rec("prepare_rf0_failed", epoch=epoch, stage="table", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_tbl}
        if int(rb, 16) != clk_word:
            err = f"prepare_rf0_table_ctrl_mismatch:got={rb}:exp=0x{clk_word:08x}"
            self._rec("prepare_rf0_failed", epoch=epoch, stage="table_ctrl", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_tbl}

        self._rec("prepare_rf0_table", epoch=epoch, tones=len(self.rf0_table_entries), ctrl_readback=rb)
        return {
            "ok": True,
            "modified": True,
            "ctrl_clk": f"0x{clk_word:08x}",
            "tones_programmed": len(self.rf0_table_entries),
            "ctrl_readback": rb,
        }

    def issue_start_write(self, epoch: int, ctrl_word: int, mark_dispatched: Callable[[], None]) -> Dict[str, Any]:
        """Direct verified R4 start write (0x{epoch}0189) without toggling dsp_rst after LUT setup."""
        tcl_lines = [
            f"mwr 0x{T510_REG_BASE:08X} 0x{ctrl_word:08X}",
            f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{T510_REG_BASE:08X} 1] 0]]',
        ]
        # Mark dispatched immediately before spawning external command: once launched,
        # killing the local process cannot prove the target never received the write.
        mark_dispatched()
        self._rec("write_enable", epoch=epoch, ctrl=f"0x{ctrl_word:08x}")
        rec = self._run_xsdb_cmd("start_stream", "\n".join(tcl_lines), timeout_s=self.cmd_timeout_s, track_active=True)
        rb = parse_t510_ctrl_line(rec["stdout"])
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"] or rb is None:
            return {
                "ok": False,
                "dispatched": True,
                "ctrl_readback": rb,
                "reason": f"start_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}:rb={rb}",
                "cmd": rec,
            }
        if int(rb, 16) != ctrl_word:
            return {
                "ok": False,
                "dispatched": True,
                "ctrl_readback": rb,
                "reason": f"start_ctrl_readback_mismatch:got={rb}:exp=0x{ctrl_word:08x}",
                "cmd": rec,
            }
        return {"ok": True, "dispatched": True, "ctrl_readback": rb, "cmd": rec}

    def abort_inflight_local_cmd(self) -> Dict[str, Any]:
        with self._active_proc_lock:
            proc = self._active_proc
        if proc is None or proc.poll() is not None:
            return {"killed_local_cmd": False, "still_alive": False}
        pid = proc.pid
        killed = False
        try:
            os.killpg(pid, signal.SIGTERM)
            killed = True
        except ProcessLookupError:
            return {"killed_local_cmd": False, "still_alive": False}
        deadline = time.monotonic() + self.grace_s
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        if proc.poll() is None:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            deadline2 = time.monotonic() + 0.5
            while proc.poll() is None and time.monotonic() < deadline2:
                time.sleep(0.02)
        still_alive = proc.poll() is None
        if still_alive:
            self._unreaped_control_child = True
        self._rec("abort_inflight_local_cmd", pid=pid, killed=killed, still_alive=still_alive)
        return {"killed_local_cmd": killed, "pid": pid, "still_alive": still_alive}

    def issue_stop_write_and_readback(self, epoch: int, idle_word: int, reason: str) -> Dict[str, Any]:
        tcl_lines = [
            f"mwr 0x{T510_REG_BASE:08X} 0x{idle_word:08X}",
            "after 20",
            f"puts [mrd 0x{T510_REG_BASE:08X} 16]",
            f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{T510_REG_BASE:08X} 1] 0]]',
        ]
        rec = self._run_xsdb_cmd("safe_stop", "\n".join(tcl_lines), timeout_s=self.stop_timeout_s)
        rb = parse_t510_ctrl_line(rec["stdout"])
        regs = parse_mrd_regs(rec["stdout"])
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"] or rb is None:
            self._rec("write_stop", epoch=epoch, reason=reason, readback=rb or "MISSING", rc=rec["rc"], timed_out=rec["timed_out"])
            return {
                "error": f"stop_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}",
                "raw_stdout": rec["stdout"],
                "raw_stderr": rec["stderr"],
                "cmd": rec,
            }
        self._rec("write_stop", epoch=epoch, reason=reason, readback=rb)
        return {
            "ctrl_readback": rb,
            "regs": {
                "ctrl": rb,
                "status": f"0x{regs.get(0x04, 0):08x}" if 0x04 in regs else None,
                "rfclk_mhz": round(regs[0x08] / 1e5, 3) if 0x08 in regs else None,
                "version": f"0x{regs.get(0x0C, 0):08x}" if 0x0C in regs else None,
                "pkts": regs.get(0x20),
                "drops": regs.get(0x24),
                "cmac_stat": f"0x{regs.get(0x28, 0):08x}" if 0x28 in regs else None,
                "cmac_tx_udp": regs.get(0x2C),
            },
            "cmd": rec,
        }

    def read_monitor_status(self, elapsed_s: float) -> Optional[str]:
        rec = self._run_xsdb_cmd("monitor_poll", f"puts [mrd 0x{T510_REG_BASE:08X} 16]", timeout_s=self.monitor_timeout_s, track_active=True)
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"monitor_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}"
            self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=False, error=err)
            return err
        regs = parse_mrd_regs(rec["stdout"])
        ok, err, info = self._validate_regs_health(regs, require_idle=False)
        self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=ok, error=err, **info)
        return None if ok else (err or "monitor_unhealthy")


class MockBoardAdapter(BoardControlAdapter):
    """Offline deterministic board control adapter with fault-injection modes."""

    adapter_kind = "mock_offline"

    def __init__(
        self,
        *,
        fault_mode: str = "normal",
        epoch: int = 15,
        override_stop_ctrl: Any = None,
        delay_s: float = 1.5,
        initial_ctrl: Optional[int] = None,
    ) -> None:
        self.fault_mode = fault_mode
        self.epoch = epoch
        self.override_stop_ctrl = override_stop_ctrl
        self.delay_s = delay_s
        self.release_ev = threading.Event()
        self.running = False
        self.ctrl_reg = initial_ctrl if initial_ctrl is not None else (((epoch & 0xFFFF) << 16) | CTRL_IDLE_LOW)
        self.dispatched_count = 0
        self.local_abort_count = 0
        self.monitor_calls = 0
        self.t0 = time.monotonic()
        self._t0 = self.t0
        self.trace: List[Dict[str, Any]] = []
        self._trace_lock = threading.Lock()

    def _rec(self, op: str, **kw: Any) -> None:
        with self._trace_lock:
            self.trace.append({"t_s": round(time.monotonic() - self._t0, 6), "op": op, **kw})

    def read_baseline(self, epoch: int) -> Dict[str, Any]:
        is_idle = (self.ctrl_reg & CTRL_ACTIVE_BITS_MASK) == 0
        err = None if is_idle else f"baseline_ctrl_not_idle:0x{self.ctrl_reg:08x}"
        self._rec("read_baseline", epoch=epoch, ok=is_idle, error=err, ctrl=f"0x{self.ctrl_reg:08x}")
        return {
            "ok": is_idle,
            "error": err,
            "ctrl": f"0x{self.ctrl_reg:08x}",
            "status": "0x00000001",
            "version": f"0x{EXPECTED_T510_VERSION:08x}",
            "rfclk_mhz": 384.0,
            "cmac_stat": "0x00000007",
            "pkts": 0,
            "drops": 0,
        }

    def prepare_rf0(self, epoch: int) -> Dict[str, Any]:
        clk_word = build_ctrl(epoch, ch_mask=FIXED_RF_MASK, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)
        self.ctrl_reg = clk_word
        self._rec("prepare_rf0", epoch=epoch, ctrl=f"0x{clk_word:08x}", tones=FIXED_N_TONES)
        return {"ok": True, "modified": True, "ctrl_clk": f"0x{clk_word:08x}", "tones_programmed": FIXED_N_TONES}

    def issue_start_write(self, epoch: int, ctrl_word: int, mark_dispatched: Callable[[], None]) -> Dict[str, Any]:
        if self.fault_mode == "late_start_already_dispatched":
            mark_dispatched()
            self.dispatched_count += 1
            self.ctrl_reg = ctrl_word
            self.running = True
            self._rec("write_enable_dispatched", epoch=epoch, ctrl=f"0x{ctrl_word:08x}")
            self.release_ev.wait(self.delay_s)
            return {"ok": True, "dispatched": True}
        mark_dispatched()
        self.dispatched_count += 1
        self.ctrl_reg = ctrl_word
        self.running = True
        self._rec("write_enable", epoch=epoch, ctrl=f"0x{ctrl_word:08x}")
        return {"ok": True, "dispatched": True}

    def abort_inflight_local_cmd(self) -> Dict[str, Any]:
        self.local_abort_count += 1
        self.release_ev.set()
        self._rec("abort_inflight_local_cmd", count=self.local_abort_count)
        return {"killed_local_cmd": True, "still_alive": False, "count": self.local_abort_count}

    def issue_stop_write_and_readback(self, epoch: int, idle_word: int, reason: str) -> Dict[str, Any]:
        self.running = False
        self.ctrl_reg = idle_word
        self.release_ev.set()
        if self.override_stop_ctrl is not None:
            rb_val = self.override_stop_ctrl
        elif self.fault_mode == "wrong_ctrl_readback":
            rb_val = f"0x{((epoch & 0xFFFF) << 16) | 0x0180:08x}"
        elif self.fault_mode == "missing_ctrl_readback":
            self._rec("write_stop", epoch=epoch, reason=reason, readback="MISSING")
            return {}
        else:
            rb_val = f"0x{idle_word:08x}"
        self._rec("write_stop", epoch=epoch, reason=reason, readback=str(rb_val))
        return {
            "ctrl_readback": rb_val,
            "regs": {
                "ctrl": rb_val,
                "status": "0x00000000",
                "pkts": 0,
                "drops": 0,
            },
        }

    def read_monitor_status(self, elapsed_s: float) -> Optional[str]:
        self.monitor_calls += 1
        self._rec("monitor_poll", call=self.monitor_calls, elapsed_s=round(elapsed_s, 4))
        if self.fault_mode == "monitor_disconnect":
            raise RuntimeError("mock_jtag_monitor_disconnected")
        if self.fault_mode == "monitor_blocked":
            self.release_ev.wait(self.delay_s)
            return None
        return None


class SyncDiagController:
    """Single-owner controller coordinating start, atomic epoch cancel, read-only monitor, and stop."""

    def __init__(
        self,
        adapter: BoardControlAdapter,
        epoch: int,
        *,
        pre_dispatch_delay_s: float = 0.0,
        cancel_fault: Optional[str] = None,
        cancel_block_s: float = 1.5,
    ) -> None:
        self.adapter = adapter
        self.epoch = epoch & 0xFFFF
        self.pre_dispatch_delay_s = pre_dispatch_delay_s
        self.cancel_fault = cancel_fault
        self.cancel_block_s = cancel_block_s

        self._write_lock = threading.Lock()
        self._revoked = False
        self._dispatched = False
        self._start_attempted = False
        self._pre_wait_ev = threading.Event()
        self.events: List[Dict[str, Any]] = []
        self._ev_lock = threading.Lock()
        self._t0 = time.monotonic()
        self.live_word = (self.epoch << 16) | CTRL_LIVE_LOW
        self.idle_word = (self.epoch << 16) | CTRL_IDLE_LOW

    def _log(self, kind: str, **kw: Any) -> None:
        with self._ev_lock:
            self.events.append({"t_s": round(time.monotonic() - self._t0, 6), "event": kind, **kw})

    def start_stream(self) -> None:
        self._start_attempted = True
        self._log("start_enter", epoch=self.epoch)
        if self.pre_dispatch_delay_s > 0.0:
            self._pre_wait_ev.wait(self.pre_dispatch_delay_s)

        # Atomic check-and-dispatch under single write lock: no gap between revoke check and write.
        with self._write_lock:
            if self._revoked:
                self._log("start_aborted_revoked_before_dispatch", epoch=self.epoch)
                return

            def _mark_dispatched() -> None:
                self._dispatched = True

            self._log("start_issuing", epoch=self.epoch, ctrl=f"0x{self.live_word:08x}")
            res = self.adapter.issue_start_write(self.epoch, self.live_word, _mark_dispatched)
            self._log("start_issued", epoch=self.epoch, dispatched=self._dispatched, result=res)
            if not isinstance(res, dict) or res.get("ok") is not True:
                raise RuntimeError(f"start_ack_failed:{res}")

    def cancel_start(self) -> bool:
        self._log("cancel_enter", epoch=self.epoch)
        if self.cancel_fault == "raise":
            if self._write_lock.acquire(timeout=0.15):
                try:
                    self._revoked = True
                    self._pre_wait_ev.set()
                finally:
                    self._write_lock.release()
            else:
                self._revoked = True
                self._pre_wait_ev.set()
            self._log("cancel_error_injected")
            raise RuntimeError("synthetic_cancel_ack_lost")
        if self.cancel_fault == "block":
            self._log("cancel_blocked_injected")
            time.sleep(self.cancel_block_s)
            return False

        # Acquire writer lock FIRST and revoke permission BEFORE waking start thread!
        acquired = self._write_lock.acquire(timeout=0.15)
        if acquired:
            try:
                self._revoked = True
                if not self._dispatched:
                    self._pre_wait_ev.set()
                    self._log("cancel_confirmed_before_dispatch", epoch=self.epoch)
                    return True
                self._pre_wait_ev.set()
                abort_info = self.adapter.abort_inflight_local_cmd()
                self._log("cancel_unconfirmable_after_dispatch", epoch=self.epoch, abort=abort_info)
                return False
            finally:
                self._write_lock.release()
        else:
            self._revoked = True
            self._pre_wait_ev.set()
            abort_info = self.adapter.abort_inflight_local_cmd()
            self._log("cancel_unconfirmable_writer_busy", epoch=self.epoch, abort=abort_info)
            return False

    def safe_stop(self, reason: str) -> Dict[str, Any]:
        self._log("stop_enter", reason=reason, epoch=self.epoch)
        acquired = self._write_lock.acquire(timeout=0.15)
        if not acquired:
            self._revoked = True
            self._pre_wait_ev.set()
            abort_info = self.adapter.abort_inflight_local_cmd()
            acquired = self._write_lock.acquire(timeout=0.25)
            if not acquired:
                self._log("stop_refused_writer_lock_busy", reason=reason, abort=abort_info)
                raise RuntimeError(f"stop_refused_writer_lock_busy:{reason}")
        try:
            self._revoked = True
            self._pre_wait_ev.set()
            self.adapter.abort_inflight_local_cmd()
            rb = self.adapter.issue_stop_write_and_readback(self.epoch, self.idle_word, reason)
            self._log("stop_done", reason=reason, readback=rb)
            return rb
        finally:
            self._write_lock.release()

    def monitor(self, elapsed_s: float) -> Optional[str]:
        # Strictly read-only, never acquires _write_lock.
        return self.adapter.read_monitor_status(elapsed_s)


def _check_reader_allowed(reader_bin: Path, rx_mode: str) -> Optional[str]:
    if rx_mode != "sync":
        return f"forbidden_rx_mode:{rx_mode}:only_sync_allowed"
    name = reader_bin.name.lower()
    if "af_xdma_read" in name and "sync" not in name:
        return f"forbidden_aio_reader:{reader_bin.name}"
    if "sync" not in name and not name.startswith("mock_"):
        return f"unrecognized_non_sync_reader:{reader_bin.name}"
    return None


def _write_lock(lock_file: Path, payload: Dict[str, Any]) -> None:
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = lock_file.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, lock_file)


def _acquire_process_mutex(mutex_path: Path) -> Optional[int]:
    """Acquire non-blocking exclusive fcntl.flock on a fresh file descriptor."""
    mutex_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(mutex_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        os.close(fd)
        return None
    except Exception:
        os.close(fd)
        raise


def _release_process_mutex(fd: Optional[int]) -> None:
    if fd is None:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def _run_bounded_cleanup_stop(
    controller: SyncDiagController,
    epoch: int,
    reason: str,
    timeout_s: float,
) -> Tuple[bool, Dict[str, Any]]:
    """Run controller.safe_stop with bounded timeout and full 32-bit CTRL validation."""
    t0 = time.monotonic()
    box: Dict[str, Any] = {}

    def _worker() -> None:
        try:
            box["rb"] = controller.safe_stop(reason)
        except Exception as exc:  # noqa: BLE001
            box["exc"] = exc

    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    th.join(timeout=timeout_s)
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    if th.is_alive():
        return False, {
            "reason": reason,
            "ok": False,
            "error": f"cleanup_stop_timeout_{timeout_s:.2f}s",
            "readback": None,
            "validation": {"valid": False, "reason": "timeout"},
            "elapsed_ms": elapsed_ms,
        }
    if "exc" in box:
        exc = box["exc"]
        return False, {
            "reason": reason,
            "ok": False,
            "error": f"{type(exc).__name__}:{exc}",
            "readback": None,
            "validation": {"valid": False, "reason": f"{type(exc).__name__}:{exc}"},
            "elapsed_ms": elapsed_ms,
        }
    rb = box.get("rb")
    valid, val_info = validate_stop_readback(rb, epoch, CTRL_IDLE_LOW, CTRL_LOW_MASK)
    return bool(valid), {
        "reason": reason,
        "ok": bool(valid),
        "error": None if valid else (val_info.get("reason") if isinstance(val_info, dict) else str(val_info)),
        "readback": rb,
        "validation": val_info,
        "elapsed_ms": elapsed_ms,
    }


def _write_rejected_summary(
    *,
    tag: str,
    out_dir: Path,
    epoch: int,
    duration_s: float,
    expected_frames: int,
    reason: str,
    restart_inhibited: bool,
    safe_stop_executed: bool = False,
    safe_stop_records: Optional[List[Dict[str, Any]]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / f"{tag}_diag_summary.json"
    summary: Dict[str, Any] = {
        "scope": DIAG_SCOPE,
        "tag": tag,
        "status": "FAIL",
        "rejected_before_spawn": True,
        "restart_inhibited": restart_inhibited,
        "epoch": epoch,
        "n_ch": FIXED_N_CH,
        "duration_s": duration_s,
        "expected_frames": expected_frames,
        "abort_reasons": [reason],
        "failed_checks": [reason],
        "checks": {"preflight_passed": False, "safe_stop_executed": safe_stop_executed},
        "safe_stop_records": safe_stop_records or [],
        "supervisor_summary": None,
        "controller_events": [],
        "utc_finished": utc_now(),
    }
    if extra:
        summary.update(extra)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def run_sync_diag(
    *,
    tag: str,
    out_dir: Path,
    state_dir: Optional[Path] = None,
    dry_run: bool = True,
    dev_path: str,
    reader_bin: Path,
    verifier_bin: Path,
    epoch: int = 15,
    duration_s: float = RECOMMENDED_DURATION_S,
    rx_mode: str = "sync",
    idle_timeout_s: float = 2.0,
    flush_s: float = 0.0,
    telem_s: float = 0.2,
    wall_grace_s: float = 2.0,
    stop_grace_s: float = 0.3,
    stop_cb_timeout_s: Optional[float] = None,
    cancel_cb_timeout_s: float = 0.35,
    ready_timeout_s: Optional[float] = None,
    start_timeout_s: Optional[float] = None,
    monitor_timeout_s: Optional[float] = None,
    monitor_interval_s: float = 0.05,
    live_authorized: bool = False,
    adapter: Optional[BoardControlAdapter] = None,
    controller: Optional[SyncDiagController] = None,
    reader_extra_env: Optional[Dict[str, str]] = None,
    t510_serial: str = DEFAULT_T510_SERIAL,
) -> Dict[str, Any]:
    """Unified single-channel synchronous diagnostic entrypoint."""
    out_dir.mkdir(parents=True, exist_ok=True)
    # Physical-resource lock binding: live hardware or /dev/* ALWAYS binds to canonical device path
    # so callers cannot bypass mutex/fault-lock via --state-dir or --out-dir.
    is_live_resource = (not dry_run) or str(dev_path).startswith("/dev/")
    if is_live_resource or state_dir is None:
        eff_state_dir = derive_device_state_dir(dev_path, t510_serial=t510_serial)
    else:
        eff_state_dir = state_dir
    eff_state_dir.mkdir(parents=True, exist_ok=True)
    lock_file = eff_state_dir / "sync_diag_lock.json"
    mutex_file = eff_state_dir / "sync_diag.mutex"
    expected_frames = max(1, int(round(FIXED_N_CH * FIXED_FS_TOD_HZ * duration_s)))

    # Gate 0: Exclusive physical-resource mutex (blocks concurrent processes/threads BEFORE spawn)
    mutex_fd = _acquire_process_mutex(mutex_file)
    if mutex_fd is None:
        return _write_rejected_summary(
            tag=tag,
            out_dir=out_dir,
            epoch=epoch,
            duration_s=duration_s,
            expected_frames=expected_frames,
            reason="concurrent_session_active",
            restart_inhibited=False,
            extra={"state_dir": str(eff_state_dir)},
        )

    try:
        # Gate 1: Persistent lockout check (must block before spawning anything)
        if lock_file.exists():
            try:
                lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                lock_data = {"raw": "corrupt_lock_file"}
            return _write_rejected_summary(
                tag=tag,
                out_dir=out_dir,
                epoch=epoch,
                duration_s=duration_s,
                expected_frames=expected_frames,
                reason="restart_inhibited_lock_active",
                restart_inhibited=True,
                extra={"active_lock": lock_data, "state_dir": str(eff_state_dir)},
            )

        # Gate 2: Dry-run vs live authorization & review check
        if not dry_run:
            if not live_authorized:
                return _write_rejected_summary(
                    tag=tag,
                    out_dir=out_dir,
                    epoch=epoch,
                    duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason="live_mode_refused_missing_authorization",
                    restart_inhibited=False,
                )
            if not LIVE_ADAPTER_REVIEWED:
                return _write_rejected_summary(
                    tag=tag,
                    out_dir=out_dir,
                    epoch=epoch,
                    duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason="live_adapter_disabled_pending_codex_review",
                    restart_inhibited=False,
                )

        # Gate 3: Reject AIO / non-sync reader before spawn
        reader_err = _check_reader_allowed(reader_bin, rx_mode)
        if reader_err is not None:
            return _write_rejected_summary(
                tag=tag,
                out_dir=out_dir,
                epoch=epoch,
                duration_s=duration_s,
                expected_frames=expected_frames,
                reason=reader_err,
                restart_inhibited=False,
            )

        # Gate 4: Construct or validate controller & callbacks before spawn
        if controller is None:
            if adapter is None:
                if dry_run:
                    adapter = MockBoardAdapter(fault_mode="normal", epoch=epoch)
                else:
                    adapter = LiveBoardAdapter(
                        t510_serial=t510_serial,
                        cmd_timeout_s=LIVE_DEFAULT_CMD_TIMEOUT_S,
                        stop_timeout_s=LIVE_DEFAULT_STOP_TIMEOUT_S,
                        monitor_timeout_s=LIVE_DEFAULT_MONITOR_TIMEOUT_S,
                    )
            controller = SyncDiagController(adapter, epoch=epoch)

        if not dry_run and str(dev_path).startswith("/dev/"):
            if isinstance(controller.adapter, MockBoardAdapter):
                return _write_rejected_summary(
                    tag=tag,
                    out_dir=out_dir,
                    epoch=epoch,
                    duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason="mock_adapter_forbidden_on_live_dev",
                    restart_inhibited=False,
                )

        # Compute aligned outer callback timeouts so inner bounded commands + SIGTERM/SIGKILL reaping
        # always complete BEFORE the supervisor abandons the callback thread.
        ad_stop_t = float(getattr(controller.adapter, "stop_timeout_s", 2.0))
        ad_cmd_t = float(getattr(controller.adapter, "cmd_timeout_s", 2.0))
        ad_mon_t = float(getattr(controller.adapter, "monitor_timeout_s", 1.0))
        ad_grace_t = float(getattr(controller.adapter, "grace_s", 0.5))

        eff_stop_cb_timeout = (
            stop_cb_timeout_s
            if stop_cb_timeout_s is not None
            else (ad_stop_t + ad_grace_t + 1.5)
        )
        eff_start_timeout = (
            start_timeout_s
            if start_timeout_s is not None
            else (ad_cmd_t + ad_grace_t + 1.5 if isinstance(controller.adapter, LiveBoardAdapter) else None)
        )
        eff_monitor_timeout = (
            monitor_timeout_s
            if monitor_timeout_s is not None
            else (ad_mon_t + ad_grace_t + 1.0 if isinstance(controller.adapter, LiveBoardAdapter) else None)
        )

        # Gate 5: Pre-start baseline check (read-only; rejects active CTRL before ANY write)
        baseline = controller.adapter.read_baseline(epoch)
        if isinstance(baseline, dict) and baseline.get("ok") is False:
            unreaped_bl = controller.adapter.has_unreaped_control_child()
            if unreaped_bl:
                _write_lock(lock_file, {
                    "locked_at_utc": utc_now(),
                    "tag": tag,
                    "epoch": epoch,
                    "reason": "unreaped_control_child_during_baseline",
                })
            return _write_rejected_summary(
                tag=tag,
                out_dir=out_dir,
                epoch=epoch,
                duration_s=duration_s,
                expected_frames=expected_frames,
                reason=f"baseline_check_failed:{baseline.get('error')}",
                restart_inhibited=unreaped_bl,
                extra={"baseline": baseline, "adapter_trace": getattr(controller.adapter, "trace", [])},
            )

        # Gate 5.5: Optional KU5P datapath FIFO reset (runs ONLY after T510 is confirmed idle, before any T510 write)
        ku5p_reset_res = controller.adapter.reset_ku5p_datapath(epoch)
        if isinstance(ku5p_reset_res, dict) and ku5p_reset_res.get("ok") is False:
            unreaped_ku5p = controller.adapter.has_unreaped_control_child()
            if unreaped_ku5p:
                _write_lock(lock_file, {
                    "locked_at_utc": utc_now(),
                    "tag": tag,
                    "epoch": epoch,
                    "reason": "unreaped_control_child_during_ku5p_reset",
                })
            return _write_rejected_summary(
                tag=tag,
                out_dir=out_dir,
                epoch=epoch,
                duration_s=duration_s,
                expected_frames=expected_frames,
                reason=f"ku5p_dp_reset_failed:{ku5p_reset_res.get('error')}",
                restart_inhibited=unreaped_ku5p,
                extra={
                    "baseline": baseline,
                    "ku5p_reset": ku5p_reset_res,
                    "adapter_trace": getattr(controller.adapter, "trace", []),
                    "adapter_cmd_records": getattr(controller.adapter, "cmd_records", []),
                    "state_dir": str(eff_state_dir),
                },
            )

        # Gate 6: RF0 preparation (clock enable + 1,000-tone table, tx_en=0).
        # If preparation fails AFTER modifying any register, run bounded cleanup stop + full CTRL readback!
        rf0_prep = controller.adapter.prepare_rf0(epoch)
        board_modified = bool(isinstance(rf0_prep, dict) and rf0_prep.get("modified", False))
        if isinstance(rf0_prep, dict) and rf0_prep.get("ok") is False:
            cleanup_records: List[Dict[str, Any]] = []
            cleanup_ok = False
            if board_modified:
                cleanup_ok, crec = _run_bounded_cleanup_stop(
                    controller, epoch, "prepare_rf0_failed", timeout_s=eff_stop_cb_timeout
                )
                cleanup_records.append(crec)
            unreaped_prep = controller.adapter.has_unreaped_control_child()
            must_lock = bool(unreaped_prep or (board_modified and not cleanup_ok))
            if must_lock:
                _write_lock(lock_file, {
                    "locked_at_utc": utc_now(),
                    "tag": tag,
                    "epoch": epoch,
                    "reason": "unreaped_control_child_during_prepare_rf0" if unreaped_prep else "prepare_rf0_cleanup_unconfirmed",
                    "cleanup_records": cleanup_records,
                })
            return _write_rejected_summary(
                tag=tag,
                out_dir=out_dir,
                epoch=epoch,
                duration_s=duration_s,
                expected_frames=expected_frames,
                reason=f"prepare_rf0_failed:{rf0_prep.get('error')}",
                restart_inhibited=must_lock,
                safe_stop_executed=bool(cleanup_ok and not must_lock),
                safe_stop_records=cleanup_records,
                extra={
                    "state_dir": str(eff_state_dir),
                    "lock_file_active": lock_file.exists(),
                    "baseline": baseline,
                    "rf0_prep": rf0_prep,
                    "adapter_trace": getattr(controller.adapter, "trace", []),
                    "adapter_cmd_records": getattr(controller.adapter, "cmd_records", []),
                },
            )

        prestart = {
            "scope": DIAG_SCOPE,
            "tag": tag,
            "mode": "DRY_RUN_OFFLINE" if dry_run else "LIVE_BOARD",
            "utc_started": utc_now(),
            "state_dir": str(eff_state_dir),
            "epoch": epoch,
            "n_ch": FIXED_N_CH,
            "n_tones": FIXED_N_TONES,
            "fs_tod_hz": FIXED_FS_TOD_HZ,
            "frame_bytes": FIXED_FRAME_BYTES,
            "rf_mask": f"0x{FIXED_RF_MASK:02x}",
            "expected_live_ctrl": f"0x{controller.live_word:08x}",
            "expected_idle_ctrl": f"0x{controller.idle_word:08x}",
            "duration_s": duration_s,
            "expected_frames": expected_frames,
            "dev_path": dev_path,
            "reader_bin": str(reader_bin),
            "reader_bin_sha256": sha256_file(reader_bin),
            "verifier_bin": str(verifier_bin),
            "verifier_bin_sha256": sha256_file(verifier_bin),
            "adapter_kind": controller.adapter.adapter_kind,
            "effective_timeouts": {
                "stop_cb_timeout_s": eff_stop_cb_timeout,
                "start_timeout_s": eff_start_timeout,
                "monitor_timeout_s": eff_monitor_timeout,
            },
            "baseline": baseline,
            "rf0_prep": rf0_prep,
        }
        (out_dir / f"{tag}_prestart.json").write_text(json.dumps(prestart, indent=2) + "\n", encoding="utf-8")

        # Force AF_SYNC_STRICT_ALIGN=1 and enforce strict READY check BEFORE start_stream_cb
        env_extra = dict(reader_extra_env or {})
        env_extra["AF_SYNC_STRICT_ALIGN"] = "1"

        try:
            sup = run_supervised_capture(
                tag=tag,
                out_dir=out_dir,
                dev_path=dev_path,
                rx_mode="sync",
                verifier_mode="c",
                reader_bin=reader_bin,
                verifier_bin=verifier_bin,
                n_ch=FIXED_N_CH,
                duration_s=duration_s,
                expected_frames=expected_frames,
                epoch=epoch,
                fs_tod_hz=FIXED_FS_TOD_HZ,
                frame_len=FIXED_FRAME_BYTES,
                content_mode="nonzero_nonfrozen",
                idle_timeout_s=idle_timeout_s,
                flush_s=flush_s,
                telem_s=telem_s,
                wall_grace_s=wall_grace_s,
                stop_grace_s=stop_grace_s,
                stop_cb_timeout_s=eff_stop_cb_timeout,
                cancel_cb_timeout_s=cancel_cb_timeout_s,
                ready_timeout_s=ready_timeout_s,
                start_timeout_s=eff_start_timeout,
                monitor_timeout_s=eff_monitor_timeout,
                expected_ctrl_low=CTRL_IDLE_LOW,
                expected_ctrl_low_mask=CTRL_LOW_MASK,
                allow_offline_noop=False,
                require_strict_align=True,
                reader_extra_env=env_extra,
                start_stream_cb=controller.start_stream,
                cancel_start_cb=controller.cancel_start,
                safe_stop_cb=controller.safe_stop,
                monitor_cb=controller.monitor,
                monitor_interval_s=monitor_interval_s,
            )
        except BaseException as exc:  # noqa: BLE001
            # Unexpected exception / KeyboardInterrupt during capture: lock device if board was touched!
            if board_modified or controller._dispatched or controller._start_attempted or controller.adapter.has_unreaped_control_child():
                _write_lock(
                    lock_file,
                    {
                        "locked_at_utc": utc_now(),
                        "tag": tag,
                        "epoch": epoch,
                        "reason": f"unhandled_exception:{type(exc).__name__}:{exc}",
                        "board_modified": board_modified,
                        "dispatched": controller._dispatched,
                    },
                )
            raise

        # Post-prepare cleanup: if RF0 was prepared (clock/table written) and supervisor aborted
        # BEFORE stream_entered (e.g. reader/verifier spawn failed or READY invalid), unwind RF0 to idle!
        all_stop_records: List[Dict[str, Any]] = list(sup.get("safe_stop_records") or [])
        safe_stop_ok = bool(sup.get("checks", {}).get("safe_stop_executed"))
        if board_modified and not all_stop_records:
            c_ok, crec = _run_bounded_cleanup_stop(
                controller, epoch, "post_prepare_cleanup", timeout_s=eff_stop_cb_timeout
            )
            all_stop_records.append(crec)
            safe_stop_ok = c_ok

        ready_line = sup.get("reader_parsed", {}).get("ready_line") or ""
        ready_tokens = ready_line.split()[1:] if ready_line.startswith("READY ") else []
        strict_ready_ok = ("mode=sync" in ready_tokens) and ("strict_align=1" in ready_tokens)
        unreaped_child = bool(
            sup.get("reader_term", {}).get("still_alive")
            or sup.get("verifier_term", {}).get("still_alive")
            or controller.adapter.has_unreaped_control_child()
        )
        board_or_stream_touched = bool(
            board_modified
            or controller._dispatched
            or sup.get("stream_entered")
            or bool(all_stop_records)
        )
        unconfirmed_stop_after_touch = board_or_stream_touched and (not safe_stop_ok)
        restart_inhibited = bool(
            sup.get("restart_inhibited")
            or unreaped_child
            or unconfirmed_stop_after_touch
        )

        combined_checks = dict(sup.get("checks", {}))
        combined_checks["safe_stop_executed"] = bool(safe_stop_ok and not restart_inhibited)
        combined_checks.update({
            "ready_strict_align_verified": strict_ready_ok,
            "no_unreaped_child": not unreaped_child,
            "not_restart_inhibited": not restart_inhibited,
        })
        failed_checks = [k for k, v in combined_checks.items() if not v]
        overall_pass = (sup.get("status") == "PASS") and len(failed_checks) == 0

        if restart_inhibited:
            lock_reason = (
                "unreaped_child"
                if unreaped_child
                else (
                    "unconfirmed_stop_after_touch"
                    if unconfirmed_stop_after_touch
                    else "unconfirmed_cancel_or_inhibited"
                )
            )
            _write_lock(
                lock_file,
                {
                    "locked_at_utc": utc_now(),
                    "tag": tag,
                    "epoch": epoch,
                    "reason": lock_reason,
                    "abort_reasons": sup.get("abort_reasons", []),
                    "cancel_start_record": sup.get("cancel_start_record"),
                    "stop_validation": sup.get("stop_validation"),
                },
            )

        diag_summary = {
            "scope": DIAG_SCOPE,
            "mode": "DRY_RUN_OFFLINE" if dry_run else "LIVE_BOARD",
            "tag": tag,
            "state_dir": str(eff_state_dir),
            "status": "PASS" if overall_pass else "FAIL",
            "rejected_before_spawn": False,
            "restart_inhibited": restart_inhibited,
            "lock_file_active": lock_file.exists(),
            "epoch": epoch,
            "n_ch": FIXED_N_CH,
            "duration_s": duration_s,
            "expected_frames": expected_frames,
            "checks": combined_checks,
            "failed_checks": failed_checks,
            "abort_reasons": list(sup.get("abort_reasons", [])),
            "safe_stop_records": all_stop_records,
            "controller_events": controller.events,
            "adapter_trace": getattr(controller.adapter, "trace", []),
            "adapter_cmd_records": getattr(controller.adapter, "cmd_records", []),
            "supervisor_summary": sup,
            "utc_finished": utc_now(),
        }
        (out_dir / f"{tag}_diag_summary.json").write_text(json.dumps(diag_summary, indent=2) + "\n", encoding="utf-8")
        return diag_summary
    finally:
        _release_process_mutex(mutex_fd)


def main() -> int:
    ap = argparse.ArgumentParser(description="ApertureForge 1-CH Sync XDMA Diagnostic Entrypoint")
    ap.add_argument("--tag", default="diag_1ch")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--state-dir", default=None, help="Dry-run only state dir (live mode always binds to physical device)")
    ap.add_argument("--dry-run", action="store_true", help="Offline dry-run with mock controller")
    ap.add_argument("--live-authorized", action="store_true", help="Explicit live authorization (still gated by review)")
    ap.add_argument("--dev", required=True)
    ap.add_argument("--reader-bin", required=True)
    ap.add_argument("--verifier-bin", required=True)
    ap.add_argument("--rx-mode", default="sync")
    ap.add_argument("--epoch", type=int, default=15)
    ap.add_argument("--duration-s", type=float, default=RECOMMENDED_DURATION_S)
    ap.add_argument("--xsdb-bin", default=DEFAULT_XSDB_BIN)
    ap.add_argument("--hw-url", default=DEFAULT_HW_URL)
    ap.add_argument("--t510-serial", default=DEFAULT_T510_SERIAL)
    ap.add_argument("--cmd-timeout-s", type=float, default=None)
    ap.add_argument("--stop-timeout-s", type=float, default=None)
    ap.add_argument("--monitor-timeout-s", type=float, default=None)
    ap.add_argument("--monitor-interval-s", type=float, default=None)
    ap.add_argument("--vivado-bin", default=DEFAULT_VIVADO_BIN)
    ap.add_argument("--ku5p-reset-tcl", default=None, help="Optional KU5P VIO helper Tcl to flush FIFO before capture")
    ap.add_argument("--ku5p-vio-cmd", default=DEFAULT_KU5P_VIO_CMD)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    # In live mode, state_dir is always bound to physical device (cannot be bypassed via --state-dir).
    state_dir = Path(args.state_dir) if (args.state_dir and args.dry_run) else None
    adapter: Optional[BoardControlAdapter] = None
    eff_monitor_interval = args.monitor_interval_s if args.monitor_interval_s is not None else (0.05 if args.dry_run else LIVE_DEFAULT_MONITOR_INTERVAL_S)
    if not args.dry_run:
        adapter = LiveBoardAdapter(
            xsdb_bin=args.xsdb_bin,
            hw_url=args.hw_url,
            t510_serial=args.t510_serial,
            cmd_timeout_s=args.cmd_timeout_s if args.cmd_timeout_s is not None else LIVE_DEFAULT_CMD_TIMEOUT_S,
            stop_timeout_s=args.stop_timeout_s if args.stop_timeout_s is not None else LIVE_DEFAULT_STOP_TIMEOUT_S,
            monitor_timeout_s=args.monitor_timeout_s if args.monitor_timeout_s is not None else LIVE_DEFAULT_MONITOR_TIMEOUT_S,
            vivado_bin=args.vivado_bin,
            ku5p_reset_tcl=args.ku5p_reset_tcl,
            ku5p_vio_cmd=args.ku5p_vio_cmd,
        )
    res = run_sync_diag(
        tag=args.tag,
        out_dir=out_dir,
        state_dir=state_dir,
        dry_run=args.dry_run,
        live_authorized=args.live_authorized,
        dev_path=args.dev,
        reader_bin=Path(args.reader_bin),
        verifier_bin=Path(args.verifier_bin),
        rx_mode=args.rx_mode,
        epoch=args.epoch,
        duration_s=args.duration_s,
        monitor_interval_s=eff_monitor_interval,
        adapter=adapter,
        t510_serial=args.t510_serial,
    )
    print(json.dumps({
        "scope": res["scope"],
        "tag": res["tag"],
        "status": res["status"],
        "restart_inhibited": res["restart_inhibited"],
        "failed_checks": res["failed_checks"],
    }))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
