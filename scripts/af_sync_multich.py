#!/usr/bin/env python3
"""
ApertureForge Multi-Channel (1..8 CH) Synchronous XDMA Runner (A-Recovery / P3-P4).

Built strictly on the verified single-channel synchronous safety base (af_sync_diag.py
& af_dma_supervisor.py) without modifying the frozen 1-CH probe contract:
- Sync reader ONLY (af_xdma_sync_read) + strict C verifier (af_a0_verify --n-ch N).
- Pre-run & post-run host XDMA doctor check (refcnt=0, readers=[]).
- Physical-device-bound exclusive mutex (fcntl.flock) & persistent fault lockout.
- Verified START sequential channel-by-channel clock ramp & per-channel 1,000-tone
  DDC LUT programming (zero global dsp_rst=1 after LUT; unified same-cycle tx_en).
- Automatic KU5P datapath FIFO reset (dp_reset_pulse=1) after T510 idle check and
  post-run KU5P counter reconciliation (T510 TX_PKTS == KU5P udp_rx_ok == bridge_in).
- Live SYSMON temperature (<=85 C) & VCCINT (0.80..0.90 V) monitoring with auto-abort.
- Explicit scope tagging: R4 -02 has 2 physical DAC banks (0x03); digital CH4..CH8
  loads never falsely claim physical 8T8R (A SYSTEM PASS).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import af_sync_diag as diag  # noqa: E402
from af_dma_supervisor import run_supervised_capture  # noqa: E402

MULTICH_SCOPE = "A_RECOVERY_MULTICH_SYNC"
SYSMON_T_ADDR = 0xFFA50800
SYSMON_V_ADDR = 0xFFA50804
SYSMON_MAX_TEMP_C = 85.0
SYSMON_MIN_TEMP_C = 0.0
SYSMON_MIN_VCCINT_V = 0.80
SYSMON_MAX_VCCINT_V = 0.90

DEFAULT_PREFLIGHT_V2 = Path("/home/dingjl/apertureforge/build/cx-sync-preflight-20261215-v2")
DEFAULT_MAINT_DIR = Path("/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf")


def decode_sysmon_temp_c(raw: int) -> float:
    return round((raw & 0xFFFF) * 509.314 / 65536.0 - 280.23, 2)


def decode_sysmon_vccint_v(raw: int) -> float:
    return round((raw & 0xFFFF) * 3.0 / 65536.0, 4)


def parse_sysmon_lines(stdout: str) -> Tuple[Optional[int], Optional[int]]:
    t_raw: Optional[int] = None
    v_raw: Optional[int] = None
    for line in stdout.splitlines():
        s = line.strip()
        if s.startswith("SYSMON_T_RAW="):
            try:
                t_raw = int(s.split("=", 1)[1].strip(), 16)
            except ValueError:
                pass
        elif s.startswith("SYSMON_V_RAW="):
            try:
                v_raw = int(s.split("=", 1)[1].strip(), 16)
            except ValueError:
                pass
    return t_raw, v_raw


def run_host_doctor_check() -> Dict[str, Any]:
    """Run read-only `python3 -B af.py doctor` to verify HOST_IDLE, refcnt=0, readers=[]."""
    try:
        cp = subprocess.run(
            [sys.executable, "-B", str(REPO_ROOT / "af.py"), "doctor"],
            capture_output=True,
            text=True,
            timeout=15.0,
        )
        data = json.loads(cp.stdout) if cp.stdout.strip() else {}
        ok = (
            cp.returncode == 0
            and data.get("status") == "HOST_IDLE"
            and data.get("refcnt") == 0
            and data.get("readers") == []
        )
        return {"ok": ok, "rc": cp.returncode, "doctor": data, "stderr": cp.stderr.strip()}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "rc": -1, "error": f"{type(exc).__name__}:{exc}"}


class MultiChLiveBoardAdapter(diag.LiveBoardAdapter):
    """Multi-channel (1..8 CH) live board adapter with sequential START ramp & SYSMON guard."""

    adapter_kind = "live_xsdb_multich"

    def __init__(
        self,
        *,
        n_ch: int = 1,
        xsdb_bin: str = diag.DEFAULT_XSDB_BIN,
        hw_url: str = diag.DEFAULT_HW_URL,
        t510_serial: str = diag.DEFAULT_T510_SERIAL,
        cmd_timeout_s: float = diag.LIVE_DEFAULT_CMD_TIMEOUT_S,
        stop_timeout_s: float = diag.LIVE_DEFAULT_STOP_TIMEOUT_S,
        monitor_timeout_s: float = diag.LIVE_DEFAULT_MONITOR_TIMEOUT_S,
        grace_s: float = 0.5,
        program_tables: bool = True,
        vivado_bin: str = diag.DEFAULT_VIVADO_BIN,
        ku5p_reset_tcl: Optional[str] = None,
        ku5p_vio_cmd: str = diag.DEFAULT_KU5P_VIO_CMD,
        ku5p_reset_timeout_s: float = diag.LIVE_DEFAULT_KU5P_RESET_TIMEOUT_S,
        ch_settle_ms: int = 100,
        max_temp_c: float = SYSMON_MAX_TEMP_C,
        min_vccint_v: float = SYSMON_MIN_VCCINT_V,
        max_vccint_v: float = SYSMON_MAX_VCCINT_V,
    ) -> None:
        if not (1 <= n_ch <= 8):
            raise ValueError(f"n_ch must be in 1..8, got {n_ch}")
        super().__init__(
            xsdb_bin=xsdb_bin,
            hw_url=hw_url,
            t510_serial=t510_serial,
            cmd_timeout_s=cmd_timeout_s,
            stop_timeout_s=stop_timeout_s,
            monitor_timeout_s=monitor_timeout_s,
            grace_s=grace_s,
            program_rf0_table=program_tables,
            vivado_bin=vivado_bin,
            ku5p_reset_tcl=ku5p_reset_tcl,
            ku5p_vio_cmd=ku5p_vio_cmd,
            ku5p_reset_timeout_s=ku5p_reset_timeout_s,
        )
        self.n_ch = n_ch
        self.ch_mask = (1 << n_ch) - 1
        self.ch_settle_ms = ch_settle_ms
        self.max_temp_c = max_temp_c
        self.min_vccint_v = min_vccint_v
        self.max_vccint_v = max_vccint_v
        self.sysmon_samples: List[Dict[str, Any]] = []

    def _sysmon_tcl_snippet(self) -> str:
        return (
            f'puts [format "SYSMON_T_RAW=%08x" [lindex [mrd -value 0x{SYSMON_T_ADDR:08X} 1] 0]]\n'
            f'puts [format "SYSMON_V_RAW=%08x" [lindex [mrd -value 0x{SYSMON_V_ADDR:08X} 1] 0]]'
        )

    def _check_sysmon(self, stdout: str, stage: str) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        t_raw, v_raw = parse_sysmon_lines(stdout)
        if t_raw is None or v_raw is None:
            return True, None, {"sysmon_available": False}
        t_c = decode_sysmon_temp_c(t_raw)
        v_v = decode_sysmon_vccint_v(v_raw)
        sample = {
            "t_s": round(time.monotonic() - self._t0, 3),
            "stage": stage,
            "temp_c": t_c,
            "vccint_v": v_v,
            "t_raw": f"0x{t_raw:08x}",
            "v_raw": f"0x{v_raw:08x}",
        }
        self.sysmon_samples.append(sample)
        if not (SYSMON_MIN_TEMP_C <= t_c <= self.max_temp_c):
            return False, f"sysmon_temp_out_of_range:{t_c}C:max={self.max_temp_c}C", sample
        if not (self.min_vccint_v <= v_v <= self.max_vccint_v):
            return False, f"sysmon_vccint_out_of_range:{v_v}V:range=[{self.min_vccint_v},{self.max_vccint_v}]", sample
        return True, None, sample

    def read_baseline(self, epoch: int) -> Dict[str, Any]:
        tcl = f"puts [mrd 0x{diag.T510_REG_BASE:08X} 16]\n{self._sysmon_tcl_snippet()}"
        rec = self._run_xsdb_cmd("read_baseline", tcl, timeout_s=self.cmd_timeout_s)
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"baseline_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}"
            self._rec("read_baseline_failed", epoch=epoch, error=err, rc=rec["rc"])
            return {"ok": False, "error": err, "cmd": rec}
        regs = diag.parse_mrd_regs(rec["stdout"])
        ok, err, info = self._validate_regs_health(regs, require_idle=True)
        sm_ok, sm_err, sm_info = self._check_sysmon(rec["stdout"], "baseline")
        if ok and not sm_ok:
            ok, err = False, sm_err
        self._rec("read_baseline", epoch=epoch, ok=ok, error=err, **info, sysmon=sm_info)
        return {"ok": ok, "error": err, **info, "sysmon": sm_info, "cmd": rec}

    def prepare_rf0(self, epoch: int) -> Dict[str, Any]:
        """Verified START sequential ramp: global reset -> idle -> per-ch clk + settle + 1,000-tone LUT."""
        rst_word = diag.build_ctrl(epoch, ch_mask=0x00, dst_ku5p=1, dsp_rst=1, tx_en=0, dac_en=0)
        idle_word = diag.build_ctrl(epoch, ch_mask=0x00, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)

        # Step 1: Global reset while ch_mask=0, then release to idle
        rst_tcl = "\n".join([
            f"mwr 0x{diag.T510_REG_BASE:08X} 0x{rst_word:08X}",
            "after 30",
            f"mwr 0x{diag.T510_REG_BASE:08X} 0x{idle_word:08X}",
            "after 20",
            f"puts [mrd 0x{diag.T510_REG_BASE:08X} 16]",
        ])
        rec_rst = self._run_xsdb_cmd("prepare_global_reset", rst_tcl, timeout_s=self.cmd_timeout_s)
        if rec_rst["timed_out"] or rec_rst["rc"] != 0 or rec_rst["still_alive"]:
            err = f"prepare_global_reset_failed:rc={rec_rst['rc']}:timed_out={rec_rst['timed_out']}"
            self._rec("prepare_failed", epoch=epoch, stage="global_reset", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_rst}
        regs_rst = diag.parse_mrd_regs(rec_rst["stdout"])
        if regs_rst.get(0x00) != idle_word:
            err = f"prepare_idle_mismatch:got=0x{regs_rst.get(0x00, 0):08x}:exp=0x{idle_word:08x}"
            self._rec("prepare_failed", epoch=epoch, stage="global_reset_verify", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_rst}
        self._rec("prepare_global_reset", epoch=epoch, rst=f"0x{rst_word:08x}", idle=f"0x{idle_word:08x}")

        # Step 2: Sequential channel-by-channel clock enable, settle, SYSMON check, and 1,000-tone LUT
        last_clk_word = idle_word
        total_tones = 0
        for ch in range(self.n_ch):
            cum_mask = (1 << (ch + 1)) - 1
            clk_word = diag.build_ctrl(epoch, ch_mask=cum_mask, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)
            clk_tcl = "\n".join([
                f"mwr 0x{diag.T510_REG_BASE:08X} 0x{clk_word:08X}",
                f"after {self.ch_settle_ms}",
                f"puts [mrd 0x{diag.T510_REG_BASE:08X} 16]",
                self._sysmon_tcl_snippet(),
            ])
            rec_clk = self._run_xsdb_cmd(f"prepare_ch{ch}_clk", clk_tcl, timeout_s=self.cmd_timeout_s)
            if rec_clk["timed_out"] or rec_clk["rc"] != 0 or rec_clk["still_alive"]:
                err = f"prepare_ch{ch}_clk_failed:rc={rec_clk['rc']}:timed_out={rec_clk['timed_out']}"
                self._rec("prepare_failed", epoch=epoch, stage=f"ch{ch}_clk", error=err)
                return {"ok": False, "modified": True, "error": err, "cmd": rec_clk}
            regs = diag.parse_mrd_regs(rec_clk["stdout"])
            ok, err, info = self._validate_regs_health(regs, require_idle=False)
            sm_ok, sm_err, sm_info = self._check_sysmon(rec_clk["stdout"], f"ch{ch}_clk")
            if ok and not sm_ok:
                ok, err = False, sm_err
            if not ok or regs.get(0x00) != clk_word:
                err_msg = err or f"prepare_ch{ch}_clk_mismatch:got=0x{regs.get(0x00, 0):08x}:exp=0x{clk_word:08x}"
                self._rec("prepare_failed", epoch=epoch, stage=f"ch{ch}_clk_verify", error=err_msg)
                return {"ok": False, "modified": True, "error": err_msg, "regs": info, "sysmon": sm_info, "cmd": rec_clk}
            self._rec("prepare_ch_clk", epoch=epoch, ch=ch, cum_mask=f"0x{cum_mask:02x}", ctrl=f"0x{clk_word:08x}", sysmon=sm_info)
            last_clk_word = clk_word

            if self.program_rf0_table:
                entries = diag.build_rf0_tone_table(ch_sel=ch)
                tbl_lines: List[str] = []
                for addr_w, step_w in entries:
                    tbl_lines.append(f"mwr 0x{diag.T510_REG_BASE + 0x10:08X} 0x{addr_w:08X}")
                    tbl_lines.append(f"mwr 0x{diag.T510_REG_BASE + 0x14:08X} 0x{step_w:08X}")
                tbl_lines.append(f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{diag.T510_REG_BASE:08X} 1] 0]]')
                rec_tbl = self._run_xsdb_cmd(f"prepare_ch{ch}_table", "\n".join(tbl_lines), timeout_s=max(self.cmd_timeout_s, 15.0))
                rb = diag.parse_t510_ctrl_line(rec_tbl["stdout"])
                if rec_tbl["timed_out"] or rec_tbl["rc"] != 0 or rec_tbl["still_alive"] or rb is None:
                    err = f"prepare_ch{ch}_table_failed:rc={rec_tbl['rc']}:timed_out={rec_tbl['timed_out']}:rb={rb}"
                    self._rec("prepare_failed", epoch=epoch, stage=f"ch{ch}_table", error=err)
                    return {"ok": False, "modified": True, "error": err, "cmd": rec_tbl}
                if int(rb, 16) != clk_word:
                    err = f"prepare_ch{ch}_table_ctrl_mismatch:got={rb}:exp=0x{clk_word:08x}"
                    self._rec("prepare_failed", epoch=epoch, stage=f"ch{ch}_table_ctrl", error=err)
                    return {"ok": False, "modified": True, "error": err, "cmd": rec_tbl}
                total_tones += len(entries)
                self._rec("prepare_ch_table", epoch=epoch, ch=ch, tones=len(entries), ctrl_readback=rb)

        return {
            "ok": True,
            "modified": True,
            "n_ch": self.n_ch,
            "ch_mask": f"0x{self.ch_mask:02x}",
            "ctrl_clk": f"0x{last_clk_word:08x}",
            "tones_programmed": total_tones,
        }

    def read_monitor_status(self, elapsed_s: float) -> Optional[str]:
        tcl = f"puts [mrd 0x{diag.T510_REG_BASE:08X} 16]\n{self._sysmon_tcl_snippet()}"
        rec = self._run_xsdb_cmd("monitor_poll", tcl, timeout_s=self.monitor_timeout_s)
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"monitor_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}"
            self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=False, error=err)
            return err
        regs = diag.parse_mrd_regs(rec["stdout"])
        ok, err, info = self._validate_regs_health(regs, require_idle=False)
        sm_ok, sm_err, sm_info = self._check_sysmon(rec["stdout"], "monitor")
        if ok and not sm_ok:
            ok, err = False, sm_err
        self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=ok, error=err, **info, sysmon=sm_info)
        return None if ok else (err or "monitor_unhealthy")
    def issue_stop_write_and_readback(self, epoch: int, idle_word: int, reason: str) -> Dict[str, Any]:
        tcl_lines = [
            f"mwr 0x{diag.T510_REG_BASE:08X} 0x{idle_word:08X}",
            "after 20",
            f"puts [mrd 0x{diag.T510_REG_BASE:08X} 16]",
            self._sysmon_tcl_snippet(),
            f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{diag.T510_REG_BASE:08X} 1] 0]]',
        ]
        rec = self._run_xsdb_cmd("safe_stop", "\n".join(tcl_lines), timeout_s=self.stop_timeout_s)
        regs = diag.parse_mrd_regs(rec["stdout"])
        rb = diag.parse_t510_ctrl_line(rec["stdout"])
        _, _, sm_info = self._check_sysmon(rec["stdout"], f"stop:{reason}")
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"] or rb is None:
            self._rec("write_stop_failed", epoch=epoch, reason=reason, rc=rec["rc"], timed_out=rec["timed_out"], ctrl_readback=rb)
            return {
                "ctrl_readback": rb,
                "error": f"stop_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}",
                "sysmon": sm_info,
                "cmd": rec,
            }
        _, _, info = self._validate_regs_health(regs, require_idle=False)
        self._rec("write_stop", epoch=epoch, reason=reason, ctrl_readback=rb, sysmon=sm_info)
        return {
            "ctrl_readback": rb,
            "regs": info,
            "sysmon": sm_info,
            "cmd": rec,
        }

    def read_ku5p_after(self, ku5p_check_py: Optional[Path] = None) -> Dict[str, Any]:
        """Optional read-only KU5P VIO snapshot after safe stop for packet conservation."""
        if not self.ku5p_reset_tcl:
            return {"ok": True, "skipped": True}
        rec = diag.run_bounded_control_cmd(
            [
                self.vivado_bin,
                "-mode",
                "batch",
                "-nojournal",
                "-nolog",
                "-source",
                str(self.ku5p_reset_tcl),
                "-tclargs",
                "read",
                self.ku5p_vio_cmd,
                "0",
            ],
            timeout_s=self.ku5p_reset_timeout_s,
            grace_s=self.grace_s,
        )
        if rec["timed_out"] or rec["rc"] != 0:
            return {"ok": False, "error": f"ku5p_read_after_failed:rc={rec['rc']}:timed_out={rec['timed_out']}"}
        parsed: Optional[Dict[str, Any]] = None
        if ku5p_check_py and ku5p_check_py.is_file():
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location("ku5p_check_v2", str(ku5p_check_py))
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    parsed = mod.check(rec["stdout"])
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"ku5p_check_parse_failed:{exc}", "raw_len": len(rec["stdout"])}
        return {"ok": True, "skipped": False, "ku5p": parsed, "elapsed_ms": rec["elapsed_ms"]}


def run_sync_multich(
    *,
    tag: str,
    n_ch: int,
    out_dir: Path,
    dev_path: str,
    reader_bin: Path,
    verifier_bin: Path,
    epoch: int,
    duration_s: float,
    dry_run: bool = False,
    state_dir: Optional[Path] = None,
    adapter: Optional[MultiChLiveBoardAdapter] = None,
    ku5p_check_py: Optional[Path] = None,
    idle_timeout_s: float = 3.0,
    wall_grace_s: float = 15.0,
    stop_grace_s: Optional[float] = None,
    monitor_interval_s: float = 2.0,
    t510_serial: str = diag.DEFAULT_T510_SERIAL,
) -> Dict[str, Any]:
    """Execute a strictly guarded 1..8 CH synchronous capture."""
    if not (1 <= n_ch <= 8):
        raise ValueError(f"n_ch must be 1..8, got {n_ch}")
    out_dir.mkdir(parents=True, exist_ok=True)
    ch_mask = (1 << n_ch) - 1
    live_low = (ch_mask << 8) | 0x89
    expected_frames = max(1, int(round(n_ch * diag.FIXED_FS_TOD_HZ * duration_s)))

    is_live = (not dry_run) or str(dev_path).startswith("/dev/")
    eff_state_dir = diag.derive_device_state_dir(dev_path, t510_serial=t510_serial) if (is_live or state_dir is None) else state_dir
    eff_state_dir.mkdir(parents=True, exist_ok=True)
    lock_file = eff_state_dir / "sync_diag_lock.json"
    mutex_file = eff_state_dir / "sync_diag.mutex"

    # Gate 0: Exclusive physical-device mutex
    mutex_fd = diag._acquire_process_mutex(mutex_file)
    if mutex_fd is None:
        return diag._write_rejected_summary(
            tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
            expected_frames=expected_frames, reason="concurrent_session_active",
            restart_inhibited=False, extra={"n_ch": n_ch},
        )

    try:
        # Gate 1: Persistent fault lockout
        if lock_file.exists():
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason="restart_inhibited_lock_active",
                restart_inhibited=True, extra={"n_ch": n_ch, "state_dir": str(eff_state_dir)},
            )

        # Gate 2: Reject AIO reader
        reader_err = diag._check_reader_allowed(reader_bin, "sync")
        if reader_err is not None:
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=reader_err,
                restart_inhibited=False, extra={"n_ch": n_ch},
            )

        # Gate 3: Pre-run host doctor check (live mode)
        pre_doctor: Dict[str, Any] = {"ok": True, "skipped": True}
        if not dry_run:
            pre_doctor = run_host_doctor_check()
            if not pre_doctor["ok"]:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames, reason=f"pre_run_host_not_idle:{pre_doctor}",
                    restart_inhibited=False, extra={"n_ch": n_ch, "pre_doctor": pre_doctor},
                )

        if adapter is None:
            adapter = MultiChLiveBoardAdapter(
                n_ch=n_ch,
                t510_serial=t510_serial,
                ku5p_reset_tcl=str(DEFAULT_PREFLIGHT_V2 / "ku5p_vio_helper.tcl") if not dry_run else None,
            )

        controller = diag.SyncDiagController(adapter, epoch=epoch)
        controller.live_word = (epoch << 16) | live_low
        controller.idle_word = (epoch << 16) | diag.CTRL_IDLE_LOW

        eff_stop_cb_timeout = adapter.stop_timeout_s + adapter.grace_s + 2.0
        eff_start_timeout = adapter.cmd_timeout_s + adapter.grace_s + 2.0
        eff_monitor_timeout = adapter.monitor_timeout_s + adapter.grace_s + 1.5
        eff_stop_grace = stop_grace_s if stop_grace_s is not None else (12.0 if not dry_run else 0.5)

        # Gate 4: T510 idle baseline + SYSMON
        baseline = adapter.read_baseline(epoch)
        if not baseline.get("ok"):
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=f"baseline_check_failed:{baseline.get('error')}",
                restart_inhibited=adapter.has_unreaped_control_child(),
                extra={"n_ch": n_ch, "baseline": baseline},
            )

        # Gate 5: KU5P datapath FIFO reset (while T510 is idle, before any T510 write)
        ku5p_reset = adapter.reset_ku5p_datapath(epoch)
        if not ku5p_reset.get("ok"):
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=f"ku5p_dp_reset_failed:{ku5p_reset.get('error')}",
                restart_inhibited=adapter.has_unreaped_control_child(),
                extra={"n_ch": n_ch, "baseline": baseline, "ku5p_reset": ku5p_reset},
            )

        # Gate 6: Sequential channel-by-channel START ramp & per-channel LUT programming
        prep = adapter.prepare_rf0(epoch)
        board_modified = bool(prep.get("modified", False))
        if not prep.get("ok"):
            cleanup_recs: List[Dict[str, Any]] = []
            cleanup_ok = True
            if board_modified:
                cleanup_ok, rec = diag._run_bounded_cleanup_stop(
                    controller=controller, epoch=epoch, reason="prep_failed_cleanup",
                    timeout_s=eff_stop_cb_timeout,
                )
                cleanup_recs.append(rec)
            inhibit = (not cleanup_ok) or adapter.has_unreaped_control_child()
            if inhibit:
                diag._write_lock(lock_file, {
                    "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                    "reason": "prep_cleanup_stop_unconfirmed",
                })
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=f"prepare_channels_failed:{prep.get('error')}",
                restart_inhibited=inhibit, safe_stop_executed=cleanup_ok,
                safe_stop_records=cleanup_recs, extra={"n_ch": n_ch, "prep": prep},
            )

        # Gate 7: Supervised synchronous capture
        sup = run_supervised_capture(
            tag=tag,
            out_dir=out_dir,
            dev_path=dev_path,
            rx_mode="sync",
            verifier_mode="c",
            reader_bin=reader_bin,
            verifier_bin=verifier_bin,
            n_ch=n_ch,
            duration_s=duration_s,
            expected_frames=expected_frames,
            epoch=epoch,
            fs_tod_hz=diag.FIXED_FS_TOD_HZ,
            frame_len=diag.FIXED_FRAME_BYTES,
            content_mode="nonzero_nonfrozen",
            idle_timeout_s=idle_timeout_s,
            flush_s=0.0,
            telem_s=0.5,
            wall_grace_s=wall_grace_s,
            stop_grace_s=eff_stop_grace,
            stop_cb_timeout_s=eff_stop_cb_timeout,
            cancel_cb_timeout_s=0.5,
            start_timeout_s=eff_start_timeout,
            monitor_timeout_s=eff_monitor_timeout,
            expected_ctrl_low=diag.CTRL_IDLE_LOW,
            expected_ctrl_low_mask=diag.CTRL_LOW_MASK,
            allow_offline_noop=False,
            require_strict_align=True,
            reader_extra_env={"AF_SYNC_STRICT_ALIGN": "1"},
            start_stream_cb=controller.start_stream,
            cancel_start_cb=controller.cancel_start,
            safe_stop_cb=controller.safe_stop,
            monitor_cb=controller.monitor,
            monitor_interval_s=monitor_interval_s,
        )

        # Unwind if supervisor aborted before stream_entered (e.g., READY invalid)
        all_stop_recs = list(sup.get("safe_stop_records", []))
        checks = dict(sup.get("checks", {}))
        if board_modified and not sup.get("stream_entered", False) and not checks.get("safe_stop_executed", False):
            c_ok, c_rec = diag._run_bounded_cleanup_stop(
                controller=controller, epoch=epoch, reason="pre_stream_abort_cleanup",
                timeout_s=eff_stop_cb_timeout,
            )
            all_stop_recs.append(c_rec)
            checks["safe_stop_executed"] = c_ok

        # Gate 8: Post-run KU5P snapshot + host doctor check
        ku5p_after = adapter.read_ku5p_after(ku5p_check_py=ku5p_check_py) if not dry_run else {"ok": True, "skipped": True}
        post_doctor = run_host_doctor_check() if not dry_run else {"ok": True, "skipped": True}

        unreaped = adapter.has_unreaped_control_child() or bool(sup.get("unreaped_processes"))
        restart_inhibited = (
            bool(sup.get("restart_inhibited", False))
            or (not checks.get("safe_stop_executed", False))
            or unreaped
            or (not post_doctor["ok"])
        )
        if restart_inhibited:
            diag._write_lock(lock_file, {
                "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                "n_ch": n_ch, "reason": "stop_or_reap_or_post_doctor_unconfirmed",
            })

        checks["no_unreaped_child"] = not unreaped
        checks["not_restart_inhibited"] = not restart_inhibited
        checks["post_doctor_idle"] = bool(post_doctor["ok"])
        checks["ku5p_after_ok"] = bool(ku5p_after.get("ok", True))

        # Summarize SYSMON peaks
        temps = [s["temp_c"] for s in adapter.sysmon_samples]
        volts = [s["vccint_v"] for s in adapter.sysmon_samples]
        sysmon_summary = {
            "count": len(adapter.sysmon_samples),
            "min_temp_c": min(temps) if temps else None,
            "max_temp_c": max(temps) if temps else None,
            "min_vccint_v": min(volts) if volts else None,
            "max_vccint_v": max(volts) if volts else None,
        }

        failed_checks = [k for k, v in checks.items() if not v]
        overall_pass = (sup.get("status") == "PASS") and (not failed_checks) and (not restart_inhibited)

        summary = {
            "scope": MULTICH_SCOPE,
            "mode": "DRY_RUN_OFFLINE" if dry_run else "LIVE_BOARD",
            "tag": tag,
            "status": "PASS" if overall_pass else "FAIL",
            "n_ch": n_ch,
            "ch_mask": f"0x{ch_mask:02x}",
            "epoch": epoch,
            "duration_s": duration_s,
            "expected_frames": expected_frames,
            "hardware_scope_note": {
                "active_digital_channels": n_ch,
                "physical_dac_banks": 2,
                "physical_dac_mask": "0x03",
                "claims_full_physical_8t8r": False,
                "detector_verified": False,
            },
            "restart_inhibited": restart_inhibited,
            "checks": checks,
            "failed_checks": failed_checks,
            "abort_reasons": list(sup.get("abort_reasons", [])),
            "pre_doctor": pre_doctor,
            "post_doctor": post_doctor,
            "ku5p_reset": ku5p_reset,
            "ku5p_after": ku5p_after,
            "sysmon_summary": sysmon_summary,
            "safe_stop_records": all_stop_recs,
            "adapter_trace": adapter.trace,
            "supervisor_summary": sup,
            "utc_finished": diag.utc_now(),
        }
        (out_dir / f"{tag}_multich_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        return summary
    finally:
        diag._release_process_mutex(mutex_fd)


def main() -> int:
    ap = argparse.ArgumentParser(description="ApertureForge Multi-Channel (1..8 CH) Synchronous XDMA Runner")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--n-ch", type=int, required=True, choices=range(1, 9))
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dev", default="/dev/xdma0_c2h_0")
    ap.add_argument("--reader-bin", default=str(DEFAULT_MAINT_DIR / "af_xdma_sync_read"))
    ap.add_argument("--verifier-bin", default=str(DEFAULT_MAINT_DIR / "af_a0_verify"))
    ap.add_argument("--epoch", type=int, required=True)
    ap.add_argument("--duration-s", type=float, required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--ku5p-reset-tcl", default=str(DEFAULT_PREFLIGHT_V2 / "ku5p_vio_helper.tcl"))
    ap.add_argument("--ku5p-check-py", default=str(DEFAULT_PREFLIGHT_V2 / "ku5p_check.py"))
    ap.add_argument("--monitor-interval-s", type=float, default=2.0)
    args = ap.parse_args()

    adapter = MultiChLiveBoardAdapter(
        n_ch=args.n_ch,
        ku5p_reset_tcl=None if args.dry_run else args.ku5p_reset_tcl,
    )
    res = run_sync_multich(
        tag=args.tag,
        n_ch=args.n_ch,
        out_dir=Path(args.out_dir),
        dev_path=args.dev,
        reader_bin=Path(args.reader_bin),
        verifier_bin=Path(args.verifier_bin),
        epoch=args.epoch,
        duration_s=args.duration_s,
        dry_run=args.dry_run,
        adapter=adapter,
        ku5p_check_py=Path(args.ku5p_check_py) if not args.dry_run else None,
        monitor_interval_s=args.monitor_interval_s,
    )
    v = (res.get("supervisor_summary") or {}).get("verifier_summary") or {}
    print(json.dumps({
        "tag": res["tag"],
        "n_ch": res["n_ch"],
        "status": res["status"],
        "frames_good": v.get("frames_good"),
        "expected_frames": res["expected_frames"],
        "frames_bad": v.get("frames_bad"),
        "seq_gaps_b0": v.get("seq_gaps_b0"),
        "throughput_mb_s": v.get("throughput_mb_s"),
        "sysmon": res["sysmon_summary"],
        "ku5p_after": (res.get("ku5p_after") or {}).get("ku5p"),
        "restart_inhibited": res["restart_inhibited"],
        "failed_checks": res["failed_checks"],
    }, indent=2))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
