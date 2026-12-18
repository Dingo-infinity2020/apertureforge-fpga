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
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import af_sync_diag as diag  # noqa: E402
from af_dma_supervisor import run_supervised_capture  # noqa: E402
from t510_safe_xsdb import (  # noqa: E402
    JtagFaultLockError,
    JtagLockHandle,
    acquire_jtag_lock as _acquire_jtag_lock,
    read_jtag_fault_lock as _read_jtag_fault_lock,
)

MULTICH_SCOPE = "A_RECOVERY_MULTICH_SYNC"
SYSMON_T_ADDR = 0xFFA50C00
SYSMON_V_ADDR = 0xFFA50C04
SYSMON_MAX_TEMP_C = 85.0
SYSMON_MIN_TEMP_C = 0.0
SYSMON_MIN_VCCINT_V = 0.80
SYSMON_MAX_VCCINT_V = 0.90
# Hardened Stage A3 formal thresholds (AMD DS926 -2I: VCCINT nom 0.850V, min 0.825V,
# SYSMON supply accuracy +/-1% = +/-8.5mV; Tj max 100C, SYSMON temp +/-3C; passive QSFP28).
FORMAL_A3_MAX_TEMP_C = 75.0
FORMAL_A3_TEMP_WARN_C = 70.0
FORMAL_A3_MIN_VCCINT_V = 0.820
FORMAL_A3_VCCINT_WARN_V = 0.825
FORMAL_A3_MONITOR_MAX_STALE_S = 15.0

DEFAULT_PREFLIGHT_V2 = Path("/home/dingjl/apertureforge/build/cx-sync-preflight-20261215-v2")
DEFAULT_MAINT_DIR = Path("/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf")
DEFAULT_KU5P_USR_ACCESS = "0xaf000016"
DEFAULT_KU5P_CHECK_PY = SCRIPT_DIR / "ku5p_vio_check.py"
DEFAULT_KU5P_RESET_TCL = REPO_ROOT / "tcl" / "ku5p_vio_helper.tcl"

T510_VERSION_2T8R = 0xAF510004
T510_VERSION_8T8R_BASE = 0xAF510005
T510_VERSION_8T8R = 0xAF510006
T510_VERSION_WINDOW = 0xAF510007
T510_VERSION_CMAC_DIAG = 0xAF510008
T510_VERSIONS_8T8R = (T510_VERSION_8T8R_BASE, T510_VERSION_8T8R, T510_VERSION_WINDOW, T510_VERSION_CMAC_DIAG)
T510_VERSIONS_LINK_FAULT = (T510_VERSION_8T8R, T510_VERSION_WINDOW, T510_VERSION_CMAC_DIAG)
T510_VERSIONS_WINDOW = (T510_VERSION_WINDOW, T510_VERSION_CMAC_DIAG)
T510_REG_WINDOW_LIMIT = 0x50
T510_REG_RX_FEC_CORR = 0x54
T510_REG_RX_FEC_UNCORR = 0x58
T510_REG_RX_DIAG_STAT = 0x5C
T510_REG_ALIGN_MAX_CYC = 0x60
T510_REG_GT_EQ_CTRL = 0x64
KU5P_WINDOW_PERIOD_S = 0.1
T510_CAP_INFO_8T8R = 0x08080001
T510_REG_DAC_CTRL = 0x34
T510_REG_DAC_BANK = 0x38
T510_REG_CAP_INFO = 0x3C
T510_REG_LINK_FAULT_STAT = 0x48
T510_REG_FAULT_FIRST_SIDX = 0x4C
T510_DAC_PAGE_BASE = diag.T510_REG_BASE + 0x10000


def build_dac_bank_waveform(ch: int, n_words: int = 16) -> List[int]:
    """Generate deterministic, channel-identifiable 32-bit DAC waveform words for bank `ch`."""
    words: List[int] = []
    for idx in range(n_words):
        hi = 0xA500 | ((ch & 0xF) << 4) | (idx & 0xF)
        lo = ((ch + 1) * 0x1111 + idx * 0x0101) & 0xFFFF
        words.append(((hi & 0xFFFF) << 16) | lo)
    return words


def build_rf_loopback_tone_words(ch: int, slot: Optional[int] = None, n_samples: int = 16384, amp: int = 24000) -> List[int]:
    """Generate 16,384-sample complex CW tone at resonator `slot` for physical RF loopback."""
    if slot is None:
        slot = 100 + ch * 100
    k = int(round(-3988.0 + (7976.0 * slot) / 999.0))
    words: List[int] = []
    two_pi_k_over_n = 2.0 * math.pi * k / float(n_samples)
    for n in range(n_samples):
        ph = two_pi_k_over_n * n
        iv = int(round(amp * math.cos(ph))) & 0xFFFF
        qv = int(round(amp * math.sin(ph))) & 0xFFFF
        words.append((qv << 16) | iv)
    return words


def validate_formal_a3_config(
    *,
    n_ch: int,
    expected_frames: int,
    min_duration_s: Optional[float],
    max_duration_s: Optional[float],
    min_rate_pps: Optional[float],
    max_rate_pps: Optional[float],
    expected_start_sample_idx: Optional[int],
    expected_end_sample_idx: Optional[int],
    expected_rf_signatures: Optional[str],
    require_ku5p_check: Optional[bool],
    physical_dac_banks: int = 8,
) -> Tuple[bool, Optional[str], Dict[int, Tuple[int, float]]]:
    """Validate mandatory pre-registered A3 boundaries and complete per-channel RF signatures."""
    if n_ch != 8:
        return False, f"formal_a3_requires_8ch:n_ch={n_ch}", {}
    if physical_dac_banks != 8:
        return False, f"formal_a3_requires_8_physical_dac_banks:banks={physical_dac_banks}", {}
    if expected_start_sample_idx is None or expected_end_sample_idx is None:
        return False, "formal_a3_missing_sample_idx_bounds", {}
    if not 0 <= expected_start_sample_idx <= expected_end_sample_idx < (1 << 31):
        return False, f"formal_a3_invalid_sample_idx_bounds:{expected_start_sample_idx}..{expected_end_sample_idx}", {}
    exp_ts = expected_end_sample_idx - expected_start_sample_idx + 1
    if exp_ts * n_ch != expected_frames:
        return False, f"formal_a3_sample_idx_frames_mismatch:{exp_ts}x{n_ch}!={expected_frames}", {}
    if (
        min_duration_s is None or max_duration_s is None
        or not (math.isfinite(min_duration_s) and math.isfinite(max_duration_s))
        or min_duration_s <= 0.0 or max_duration_s < min_duration_s
    ):
        return False, f"formal_a3_invalid_duration_bounds:{min_duration_s}..{max_duration_s}", {}
    if (
        min_rate_pps is None or max_rate_pps is None
        or not (math.isfinite(min_rate_pps) and math.isfinite(max_rate_pps))
        or min_rate_pps <= 0.0 or max_rate_pps < min_rate_pps
    ):
        return False, f"formal_a3_invalid_rate_bounds:{min_rate_pps}..{max_rate_pps}", {}
    if require_ku5p_check is False:
        return False, "formal_a3_ku5p_check_cannot_be_disabled", {}
    if not expected_rf_signatures or not str(expected_rf_signatures).strip():
        return False, "formal_a3_missing_rf_signatures", {}

    parsed: Dict[int, Tuple[int, float]] = {}
    seen_slots: Dict[int, int] = {}
    for item in str(expected_rf_signatures).split(","):
        parts = item.strip().split(":")
        if len(parts) != 3:
            return False, f"formal_a3_malformed_rf_signature:{item!r}", {}
        try:
            ch = int(parts[0])
            slot = int(parts[1])
            min_mag = float(parts[2])
        except ValueError:
            return False, f"formal_a3_invalid_rf_signature_values:{item!r}", {}
        if not (0 <= ch < n_ch):
            return False, f"formal_a3_rf_signature_ch_out_of_range:{ch}", {}
        if ch in parsed:
            return False, f"formal_a3_duplicate_rf_signature_ch:{ch}", {}
        if slot < 0 or slot in seen_slots:
            return False, f"formal_a3_ambiguous_or_duplicate_slot:{slot}:ch={ch}", {}
        if not math.isfinite(min_mag) or min_mag <= 0.0:
            return False, f"formal_a3_invalid_min_mag:{min_mag}", {}
        parsed[ch] = (slot, min_mag)
        seen_slots[slot] = ch

    missing = [c for c in range(n_ch) if c not in parsed]
    if missing:
        return False, f"formal_a3_incomplete_rf_signatures:missing={missing}", {}
    return True, None, parsed


def decode_sysmon_temp_c(raw: int) -> float:
    return round((raw & 0xFFFF) * 509.314 / 65536.0 - 280.23, 2)


def decode_sysmon_vccint_v(raw: int) -> float:
    return round((raw & 0xFFFF) * 3.0 / 65536.0, 4)

def decode_t510_rx_diag(regs: Dict[int, int]) -> Optional[Dict[str, Any]]:
    """Decode AF510008+ CMAC RX RS-FEC & GTY diagnostic registers (0x54..0x64)."""
    ver = regs.get(0x0C)
    if ver != T510_VERSION_CMAC_DIAG and T510_REG_RX_DIAG_STAT not in regs:
        return None
    corr = regs.get(T510_REG_RX_FEC_CORR)
    uncorr = regs.get(T510_REG_RX_FEC_UNCORR)
    diag_w = regs.get(T510_REG_RX_DIAG_STAT)
    max_cyc = regs.get(T510_REG_ALIGN_MAX_CYC)
    gt_eq = regs.get(T510_REG_GT_EQ_CTRL)
    if diag_w is None:
        return None
    sticky = (diag_w >> 16) & 0xFFFF
    return {
        "rx_fec_corr": corr,
        "rx_fec_uncorr": uncorr,
        "rx_diag_stat_hex": f"0x{diag_w:08x}",
        "align_lost_max_cycles": max_cyc,
        "align_lost_max_us": round(max_cyc / 322.265625, 3) if isinstance(max_cyc, int) else None,
        "gt_eq_ctrl_hex": f"0x{gt_eq:08x}" if isinstance(gt_eq, int) else None,
        "live": {
            "rx_aligned": bool(diag_w & (1 << 0)),
            "rx_status": bool(diag_w & (1 << 1)),
            "rsfec_lane_align": bool(diag_w & (1 << 2)),
            "block_lock_all20": bool(diag_w & (1 << 3)),
            "rsfec_am_lock": (diag_w >> 4) & 0xF,
            "local_fault": bool(diag_w & (1 << 8)),
            "remote_fault": bool(diag_w & (1 << 9)),
            "hi_ber": bool(diag_w & (1 << 10)),
            "rsfec_hi_ser": bool(diag_w & (1 << 11)),
            "aligned_err": bool(diag_w & (1 << 12)),
            "misaligned": bool(diag_w & (1 << 13)),
            "gt_rxlpmen": bool(diag_w & (1 << 14)),
            "gt_rxbuf_err": bool(diag_w & (1 << 15)),
        },
        "sticky": {
            "local_fault": bool(sticky & (1 << 0)),
            "remote_fault": bool(sticky & (1 << 1)),
            "hi_ber": bool(sticky & (1 << 2)),
            "rsfec_hi_ser": bool(sticky & (1 << 3)),
            "aligned_err": bool(sticky & (1 << 4)),
            "misaligned": bool(sticky & (1 << 5)),
            "block_lock_lost": bool(sticky & (1 << 6)),
            "am_lock_lost": bool(sticky & (1 << 7)),
            "gt_rxbuf_err": bool(sticky & (1 << 8)),
            "gt_txbuf_err": bool(sticky & (1 << 9)),
            "rsfec_lane_err_mask": (sticky >> 10) & 0xF,
        },
        "txbuf_sticky_note": (
            "0x5c bit[25] (sticky.gt_txbuf_err, 0x02000000) is baseline-constant in AF510008 "
            "(0x020040ff from idle baseline through stop) due to CMAC TX buffer status bit[1]; "
            "treated as non-fatal baseline state rather than a mid-run fault indicator."
        ),
    }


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


class ManualStopInterrupt(BaseException):
    """Raised on SIGINT/SIGTERM outside supervisor loop to trigger bounded safe-stop cleanup."""

    def __init__(self, sig_name: str) -> None:
        super().__init__(f"manual_stop_{sig_name}")
        self.sig_name = sig_name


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
        expected_ku5p_usr_access: str = DEFAULT_KU5P_USR_ACCESS,
        ku5p_vio_cmd: str = diag.DEFAULT_KU5P_VIO_CMD,
        ku5p_reset_timeout_s: float = diag.LIVE_DEFAULT_KU5P_RESET_TIMEOUT_S,
        ch_settle_ms: int = 100,
        max_temp_c: float = SYSMON_MAX_TEMP_C,
        min_vccint_v: float = SYSMON_MIN_VCCINT_V,
        max_vccint_v: float = SYSMON_MAX_VCCINT_V,
        temp_warn_c: float = FORMAL_A3_TEMP_WARN_C,
        vccint_warn_v: float = FORMAL_A3_VCCINT_WARN_V,
        physical_dac_banks: int = 2,
        expected_t510_version: Optional[int] = None,
        expected_cap_info: Optional[int] = None,
        dac_waveforms: Optional[Dict[int, List[int]]] = None,
        dac_bank_words: int = 16,
        rf_loopback_comb: bool = False,
        gt_rx_lpm: bool = False,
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
            expected_ku5p_usr_access=DEFAULT_KU5P_USR_ACCESS,
            ku5p_vio_cmd=ku5p_vio_cmd,
            ku5p_reset_timeout_s=ku5p_reset_timeout_s,
        )
        if physical_dac_banks not in (2, 8):
            raise ValueError(f"physical_dac_banks must be 2 or 8, got {physical_dac_banks}")
        self.n_ch = n_ch
        self.ch_mask = (1 << n_ch) - 1
        self.ch_settle_ms = ch_settle_ms
        self.max_temp_c = max_temp_c
        self.min_vccint_v = min_vccint_v
        self.max_vccint_v = max_vccint_v
        self.temp_warn_c = temp_warn_c
        self.vccint_warn_v = vccint_warn_v
        self.sysmon_warnings: List[Dict[str, Any]] = []
        self.physical_dac_banks = physical_dac_banks
        self._explicit_t510_version = expected_t510_version
        self.expected_version = (
            expected_t510_version
            if expected_t510_version is not None
            else (T510_VERSION_8T8R if physical_dac_banks == 8 else T510_VERSION_2T8R)
        )
        self.expected_cap_info = (
            expected_cap_info
            if expected_cap_info is not None
            else (T510_CAP_INFO_8T8R if physical_dac_banks == 8 else None)
        )
        self.dac_waveforms = dac_waveforms
        self.dac_bank_words = dac_bank_words
        self.rf_loopback_comb = bool(rf_loopback_comb)
        self.gt_rx_lpm = bool(gt_rx_lpm)
        self.capture_last_sample_idx: Optional[int] = None
        self.require_source_window: bool = False
        self.dac_banks_verified: List[int] = []
        self.pre_start_regs: Dict[int, int] = {}
        self.pre_stop_regs: Dict[int, int] = {}
        self.baseline_regs: Dict[int, int] = {}
        self.stop_regs: Dict[int, int] = {}
        self.source_counter_errors: List[str] = []
        self.sysmon_samples: List[Dict[str, Any]] = []
        self.telemetry_path: Optional[Path] = None
        self.telemetry_tag: str = ""
        self.telemetry_epoch: int = 0
        self.telemetry_errors: List[str] = []

    def configure_telemetry(self, path: Path, tag: str, epoch: int) -> None:
        self.telemetry_path = Path(path)
        self.telemetry_tag = tag
        self.telemetry_epoch = epoch
        self.telemetry_errors = []
        try:
            self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
            with self.telemetry_path.open("a", encoding="utf-8"):
                pass
        except OSError as exc:
            err = f"telemetry_unwritable:{type(exc).__name__}:{exc}"
            self.telemetry_errors.append(err)
            self._rec("telemetry_write_failed", error=err, path=str(self.telemetry_path))

    def _write_telemetry(self, event: Dict[str, Any]) -> bool:
        if self.telemetry_path is None:
            return True
        payload = {
            "utc": diag.utc_now(),
            "tag": self.telemetry_tag,
            "epoch": self.telemetry_epoch,
            "t_mono_s": round(time.monotonic() - self._t0, 4),
            "ku5p_granularity": "end_of_run",
        }
        payload.update(event)
        try:
            with self.telemetry_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload) + "\n")
                fh.flush()
            return True
        except OSError as exc:
            err = f"telemetry_unwritable:{type(exc).__name__}:{exc}"
            self.telemetry_errors.append(err)
            self._rec("telemetry_write_failed", error=err, path=str(self.telemetry_path))
            return False

    def _sysmon_tcl_snippet(self) -> str:
        return (
            f'puts [format "SYSMON_T_RAW=%08x" [lindex [mrd -value 0x{SYSMON_T_ADDR:08X} 1] 0]]\n'
            f'puts [format "SYSMON_V_RAW=%08x" [lindex [mrd -value 0x{SYSMON_V_ADDR:08X} 1] 0]]'
        )

    def _check_sysmon(self, stdout: str, stage: str) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        t_raw, v_raw = parse_sysmon_lines(stdout)
        if t_raw is None or v_raw is None:
            return False, f"sysmon_missing:{stage}", {"sysmon_available": False}
        t_c = decode_sysmon_temp_c(t_raw)
        v_v = decode_sysmon_vccint_v(v_raw)
        temp_warn = t_c >= self.temp_warn_c
        vccint_warn = v_v < self.vccint_warn_v
        sample = {
            "t_s": round(time.monotonic() - self._t0, 3),
            "stage": stage,
            "temp_c": t_c,
            "vccint_v": v_v,
            "t_raw": f"0x{t_raw:08x}",
            "v_raw": f"0x{v_raw:08x}",
            "temp_warn": temp_warn,
            "vccint_warn": vccint_warn,
        }
        self.sysmon_samples.append(sample)
        if temp_warn or vccint_warn:
            self.sysmon_warnings.append(dict(sample))
        if not (SYSMON_MIN_TEMP_C <= t_c <= self.max_temp_c):
            return False, f"sysmon_temp_out_of_range:{t_c}C:max={self.max_temp_c}C", sample
        if not (self.min_vccint_v <= v_v <= self.max_vccint_v):
            return False, f"sysmon_vccint_out_of_range:{v_v}V:range=[{self.min_vccint_v},{self.max_vccint_v}]", sample
        return True, None, sample

    def _validate_regs_health(
        self,
        regs: Dict[int, int],
        *,
        require_idle: bool = False,
    ) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        saved_exp = self.expected_version
        if (
            self.physical_dac_banks == 8
            and self._explicit_t510_version is None
            and regs.get(0x0C) in T510_VERSIONS_8T8R
        ):
            self.expected_version = regs[0x0C]
        try:
            ok, err, info = super()._validate_regs_health(regs, require_idle=require_idle)
        finally:
            self.expected_version = saved_exp
        missing_src: List[str] = []
        invalid_src: List[str] = []
        for off in (0x20, 0x24, 0x2C):
            if off not in regs:
                missing_src.append(f"0x{off:02x}")
            elif not isinstance(regs[off], int) or regs[off] < 0:
                invalid_src.append(f"0x{off:02x}")
        info["source_counters_valid"] = (not missing_src) and (not invalid_src)
        if missing_src:
            info["missing_source_counters"] = missing_src
        if invalid_src:
            info["invalid_source_counters"] = invalid_src
        if regs:
            if 0x20 in regs:
                info["r3_tx_packets"] = regs[0x20]
            if 0x24 in regs:
                info["r3_fifo_drops"] = regs[0x24]
            if 0x28 in regs:
                info["cmac_stat"] = f"0x{regs[0x28]:08x}"
            if 0x2C in regs:
                info["cmac_tx_udp_pkts"] = regs[0x2C]
            if T510_REG_DAC_CTRL in regs:
                info["dac_ctrl"] = f"0x{regs[T510_REG_DAC_CTRL]:08x}"
            if T510_REG_DAC_BANK in regs:
                info["dac_bank"] = f"0x{regs[T510_REG_DAC_BANK]:08x}"
            if T510_REG_CAP_INFO in regs:
                info["cap_info"] = f"0x{regs[T510_REG_CAP_INFO]:08x}"
            if T510_REG_LINK_FAULT_STAT in regs:
                lfs = regs[T510_REG_LINK_FAULT_STAT]
                info["link_fault_stat"] = f"0x{lfs:08x}"
                info["align_lost_sticky"] = bool(lfs & 0x1)
                info["dp_rst_sticky"] = bool(lfs & 0x2)
                info["fault_sidx_valid"] = bool(lfs & 0x4)
                info["cmac_rx_aligned"] = bool(lfs & 0x8)
                info["align_lost_cnt"] = (lfs >> 16) & 0xFFFF
            if T510_REG_FAULT_FIRST_SIDX in regs:
                info["fault_first_sidx"] = regs[T510_REG_FAULT_FIRST_SIDX]
            rx_diag = decode_t510_rx_diag(regs)
            if rx_diag is not None:
                info["t510_rx_diag"] = rx_diag
        if not ok:
            return False, err, info
        if missing_src or invalid_src:
            parts: List[str] = []
            if missing_src:
                parts.append(f"missing_source_counters:{','.join(missing_src)}")
            if invalid_src:
                parts.append(f"invalid_source_counters:{','.join(invalid_src)}")
            return False, ";".join(parts), info
        if self.physical_dac_banks == 8:
            if T510_REG_DAC_CTRL not in regs or T510_REG_DAC_BANK not in regs or T510_REG_CAP_INFO not in regs:
                return False, "missing_8t8r_registers", info
            cap = regs[T510_REG_CAP_INFO]
            if self.expected_cap_info is not None and cap != self.expected_cap_info:
                return False, f"unexpected_t510_cap_info:0x{cap:08x}:expected_0x{self.expected_cap_info:08x}", info
            if require_idle and ((regs[T510_REG_DAC_CTRL] & 0xFFFF) != 0):
                return False, f"baseline_dac_ctrl_not_zero:0x{regs[T510_REG_DAC_CTRL]:08x}", info
        has_fault_csr = (regs.get(0x0C) in T510_VERSIONS_LINK_FAULT
                         or self.expected_version in T510_VERSIONS_LINK_FAULT)
        if has_fault_csr:
            if T510_REG_LINK_FAULT_STAT not in regs or T510_REG_FAULT_FIRST_SIDX not in regs:
                return False, "missing_8t8r_fault_registers", info
            if not require_idle:
                ref_regs = self.pre_start_regs or self.baseline_regs
                base_lfs = ref_regs.get(T510_REG_LINK_FAULT_STAT, 0)
                base_cnt = (base_lfs >> 16) & 0xFFFF
                cur_lfs = regs[T510_REG_LINK_FAULT_STAT]
                cur_cnt = (cur_lfs >> 16) & 0xFFFF
                new_cnt = (cur_cnt - base_cnt) if cur_cnt >= base_cnt else cur_cnt
                info["new_align_lost_cnt"] = new_cnt
                if (cur_lfs & 0x1) or (cur_lfs & 0x2) or new_cnt > 0:
                    return False, (
                        f"t510_latched_fault:0x{cur_lfs:08x}:align_lost={bool(cur_lfs & 0x1)}"
                        f":dp_rst={bool(cur_lfs & 0x2)}:new_cnt={new_cnt}"
                        f":first_sidx={regs[T510_REG_FAULT_FIRST_SIDX]}"
                    ), info
                if not info.get("cmac_rx_aligned", True):
                    return False, f"t510_cmac_rx_unlocked:0x{cur_lfs:08x}", info
        has_cmac_diag = (
            regs.get(0x0C) == T510_VERSION_CMAC_DIAG
            or self.expected_version == T510_VERSION_CMAC_DIAG
        )
        if has_cmac_diag:
            if T510_REG_RX_FEC_UNCORR not in regs:
                return False, "missing_t510_rx_fec_uncorr_0x58", info
            if T510_REG_RX_DIAG_STAT not in regs:
                return False, "missing_t510_rx_diag_stat_0x5c", info
            rx_diag_live = info.get("t510_rx_diag")
            if not isinstance(rx_diag_live, dict):
                return False, "invalid_t510_rx_diag_0x5c", info
            if not require_idle:
                ref_regs = self.pre_start_regs or self.baseline_regs
                base_uncorr = ref_regs.get(T510_REG_RX_FEC_UNCORR, 0)
                uncorr_v = regs[T510_REG_RX_FEC_UNCORR]
                delta_uncorr = (uncorr_v - base_uncorr) if isinstance(base_uncorr, int) else uncorr_v
                info["rx_fec_uncorr_delta"] = delta_uncorr
                if not isinstance(uncorr_v, int) or uncorr_v < 0:
                    return False, f"invalid_t510_rx_fec_uncorr_0x58:{uncorr_v}", info
                if uncorr_v > 0 or (isinstance(delta_uncorr, int) and delta_uncorr > 0):
                    return False, f"t510_rx_fec_uncorr_nonzero:{uncorr_v}:delta={delta_uncorr}", info
                live_d = rx_diag_live.get("live") or {}
                if self.gt_rx_lpm and not live_d.get("gt_rxlpmen", False):
                    return False, f"t510_gt_rx_lpm_regressed_to_dfe:0x{regs[T510_REG_RX_DIAG_STAT]:08x}", info
                if (
                    not live_d.get("rx_aligned", False)
                    or not live_d.get("rx_status", False)
                    or not live_d.get("block_lock_all20", False)
                ):
                    return False, f"t510_rx_diag_unlocked:0x{regs[T510_REG_RX_DIAG_STAT]:08x}", info
        return True, None, info

    def read_baseline(self, epoch: int) -> Dict[str, Any]:
        tcl = f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]\n{self._sysmon_tcl_snippet()}"
        rec = self._run_xsdb_cmd("read_baseline", tcl, timeout_s=self.cmd_timeout_s)
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"baseline_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}"
            self._rec("read_baseline_failed", epoch=epoch, error=err, rc=rec["rc"])
            self._write_telemetry({
                "stage": "baseline", "ok": False, "error": err,
                "raw_stdout": rec.get("stdout", "")[-1000:], "raw_stderr": rec.get("stderr", "")[-1000:],
            })
            return {"ok": False, "error": err, "cmd": rec}
        regs = diag.parse_mrd_regs(rec["stdout"])
        self.baseline_regs = dict(regs)
        ok, err, info = self._validate_regs_health(regs, require_idle=True)
        if not info.get("source_counters_valid", True):
            self.source_counter_errors.append(f"baseline:{err}")
        sm_ok, sm_err, sm_info = self._check_sysmon(rec["stdout"], "baseline")
        if ok and not sm_ok:
            ok, err = False, sm_err
        self._rec("read_baseline", epoch=epoch, ok=ok, error=err, **info, sysmon=sm_info)
        tel_payload: Dict[str, Any] = {"stage": "baseline", "ok": ok, "error": err, **info, "sysmon": sm_info}
        if not ok:
            tel_payload["raw_stdout"] = rec.get("stdout", "")[-2000:]
            tel_payload["raw_stderr"] = rec.get("stderr", "")[-1000:]
        tel_ok = self._write_telemetry(tel_payload)
        if ok and (not tel_ok or self.telemetry_errors):
            ok, err = False, (self.telemetry_errors[0] if self.telemetry_errors else "telemetry_unwritable")
        return {"ok": ok, "error": err, **info, "sysmon": sm_info, "cmd": rec}

    def prepare_rf0(self, epoch: int) -> Dict[str, Any]:
        """Verified START sequential ramp: global reset -> idle -> per-ch clk + settle + 1,000-tone LUT."""
        rst_word = diag.build_ctrl(epoch, ch_mask=0x00, dst_ku5p=1, dsp_rst=1, tx_en=0, dac_en=0)
        idle_word = diag.build_ctrl(epoch, ch_mask=0x00, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)

        # Step 1: Global reset while ch_mask=0 (and DAC_CTRL=0 for 8T8R), then release to idle
        rst_lines = [f"mwr 0x{diag.T510_REG_BASE:08X} 0x{rst_word:08X}"]
        if self.physical_dac_banks == 8:
            rst_lines.append(f"mwr 0x{diag.T510_REG_BASE + T510_REG_DAC_CTRL:08X} 0x00000000")
        rst_lines.extend([
            "after 30",
            f"mwr 0x{diag.T510_REG_BASE:08X} 0x{idle_word:08X}",
            "after 20",
            f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]",
        ])
        rec_rst = self._run_xsdb_cmd("prepare_global_reset", "\n".join(rst_lines), timeout_s=self.cmd_timeout_s, track_active=True)
        if rec_rst["timed_out"] or rec_rst["rc"] != 0 or rec_rst["still_alive"]:
            err = f"prepare_global_reset_failed:rc={rec_rst['rc']}:timed_out={rec_rst['timed_out']}"
            self._rec("prepare_failed", epoch=epoch, stage="global_reset", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_rst}
        regs_rst = diag.parse_mrd_regs(rec_rst["stdout"])
        if regs_rst.get(0x00) != idle_word:
            err = f"prepare_idle_mismatch:got=0x{regs_rst.get(0x00, 0):08x}:exp=0x{idle_word:08x}"
            self._rec("prepare_failed", epoch=epoch, stage="global_reset_verify", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_rst}
        if self.physical_dac_banks == 8 and (regs_rst.get(T510_REG_DAC_CTRL, 0xFFFF) & 0xFFFF) != 0:
            err = f"prepare_dac_ctrl_not_zero:got=0x{regs_rst.get(T510_REG_DAC_CTRL, 0):08x}"
            self._rec("prepare_failed", epoch=epoch, stage="global_reset_dac_ctrl", error=err)
            return {"ok": False, "modified": True, "error": err, "cmd": rec_rst}
        if regs_rst.get(0x0C) == T510_VERSION_CMAC_DIAG:
            eq_addr = diag.T510_REG_BASE + T510_REG_GT_EQ_CTRL
            eq_mode = 0x00000001 if self.gt_rx_lpm else 0x00000000
            cur_eq = regs_rst.get(T510_REG_GT_EQ_CTRL, 0) & 0x1
            eq_lines: List[str] = []
            if cur_eq != (eq_mode & 0x1):
                eq_lines.extend([
                    f"mwr 0x{eq_addr:08X} 0x{eq_mode | 0x2:08X}",
                    "after 50",
                    f"mwr 0x{eq_addr:08X} 0x{eq_mode:08X}",
                    "after 600",
                ])
            eq_lines.extend([
                f"mwr 0x{eq_addr:08X} 0x{eq_mode | 0x4:08X}",
                "after 20",
                f"mwr 0x{eq_addr:08X} 0x{eq_mode:08X}",
                "after 50",
                f"puts [mrd 0x{eq_addr:08X} 1]",
            ])
            eq_tcl = "\n".join(eq_lines)
            eq_cmd = self._run_xsdb_cmd("prepare_gt_eq", eq_tcl, timeout_s=self.cmd_timeout_s, track_active=True)
            eq_rb = diag.parse_mrd_regs(eq_cmd["stdout"]).get(T510_REG_GT_EQ_CTRL)
            if eq_cmd["timed_out"] or eq_cmd["rc"] != 0 or eq_cmd["still_alive"] or eq_rb != eq_mode:
                return {"ok": False, "modified": True, "error": f"gt_eq_ctrl_readback_failed:got={eq_rb}:exp={eq_mode}", "cmd": eq_cmd}
        if self.require_source_window and regs_rst.get(0x0C) not in T510_VERSIONS_WINDOW:
            err = f"capture_window_unsupported_firmware:0x{regs_rst.get(0x0C, 0):08x}"
            self._rec("prepare_failed", epoch=epoch, stage="capture_window_firmware", error=err)
            return {"ok": False, "modified": True, "error": err}
        if regs_rst.get(0x0C) in T510_VERSIONS_WINDOW:
            last = self.capture_last_sample_idx
            limit_word = (0x80000000 | last) if last is not None else 0
            addr = diag.T510_REG_BASE + T510_REG_WINDOW_LIMIT
            window_cmd = self._run_xsdb_cmd(
                "prepare_capture_window",
                f"mwr 0x{addr:08X} 0x{limit_word:08X}\nputs [mrd 0x{addr:08X} 1]",
                timeout_s=self.cmd_timeout_s,
                track_active=True,
            )
            written = diag.parse_mrd_regs(window_cmd["stdout"]).get(T510_REG_WINDOW_LIMIT)
            if window_cmd["timed_out"] or window_cmd["rc"] != 0 or window_cmd["still_alive"] or written != limit_word:
                return {"ok": False, "modified": True, "error": "capture_window_readback_failed", "cmd": window_cmd}
            self._rec("prepare_capture_window", epoch=epoch, limit_word=f"0x{limit_word:08x}")
        self.pre_start_regs = dict(regs_rst)
        self._rec("prepare_global_reset", epoch=epoch, rst=f"0x{rst_word:08x}", idle=f"0x{idle_word:08x}")

        # Step 1b (8T8R): Load & readback-verify per-channel DAC waveforms via DAC_BANK (0x38) while idle
        self.dac_banks_verified = []
        if self.physical_dac_banks == 8 and self.program_rf0_table:
            wf_map = (
                self.dac_waveforms
                if self.dac_waveforms is not None
                else {ch: build_dac_bank_waveform(ch, n_words=self.dac_bank_words) for ch in range(self.n_ch)}
            )
            for ch in range(self.n_ch):
                bin_tmp = None
                custom_words = wf_map.get(ch) if self.dac_waveforms is not None else None
                if (self.rf_loopback_comb and custom_words is None) or (custom_words is not None and len(custom_words) > 64):
                    full_words = custom_words if custom_words is not None else build_rf_loopback_tone_words(ch)
                    words = list(full_words[:16])
                    import struct as _struct
                    bin_tmp = Path(f"/tmp/af_dac_bank{ch}_{os.getpid()}.bin")
                    bin_tmp.write_bytes(b"".join(_struct.pack("<I", w) for w in full_words))
                    dac_lines = [
                        f"mwr 0x{diag.T510_REG_BASE + T510_REG_DAC_BANK:08X} 0x{ch:08X}",
                        f"dow -data {bin_tmp} 0x{T510_DAC_PAGE_BASE:08X}",
                        f"puts [mrd 0x{diag.T510_REG_BASE + T510_REG_DAC_BANK:08X} 1]",
                        f"puts [mrd 0x{T510_DAC_PAGE_BASE:08X} {len(words)}]",
                    ]
                else:
                    words = wf_map.get(ch)
                    if not words:
                        err = f"missing_dac_waveform:ch={ch}"
                        self._rec("prepare_failed", epoch=epoch, stage=f"dac_bank{ch}_load", error=err)
                        return {"ok": False, "modified": True, "error": err}
                    dac_lines = [f"mwr 0x{diag.T510_REG_BASE + T510_REG_DAC_BANK:08X} 0x{ch:08X}"]
                    for idx, w in enumerate(words):
                        dac_lines.append(f"mwr 0x{T510_DAC_PAGE_BASE + idx * 4:08X} 0x{w:08X}")
                    dac_lines.append(f"puts [mrd 0x{diag.T510_REG_BASE + T510_REG_DAC_BANK:08X} 1]")
                    dac_lines.append(f"puts [mrd 0x{T510_DAC_PAGE_BASE:08X} {len(words)}]")
                try:
                    rec_dac = self._run_xsdb_cmd(f"prepare_dac_bank{ch}", "\n".join(dac_lines), timeout_s=max(self.cmd_timeout_s, 30.0), track_active=True)
                finally:
                    if bin_tmp is not None:
                        bin_tmp.unlink(missing_ok=True)
                if rec_dac["timed_out"] or rec_dac["rc"] != 0 or rec_dac["still_alive"]:
                    err = f"dac_bank{ch}_cmd_failed:rc={rec_dac['rc']}:timed_out={rec_dac['timed_out']}"
                    self._rec("prepare_failed", epoch=epoch, stage=f"dac_bank{ch}_cmd", error=err)
                    return {"ok": False, "modified": True, "error": err, "cmd": rec_dac}
                bank_regs = diag.parse_mrd_regs(rec_dac["stdout"], base_addr=diag.T510_REG_BASE)
                got_bank = bank_regs.get(T510_REG_DAC_BANK)
                if got_bank != ch:
                    err = f"dac_bank{ch}_sel_mismatch:got={got_bank}:exp={ch}"
                    self._rec("prepare_failed", epoch=epoch, stage=f"dac_bank{ch}_sel", error=err)
                    return {"ok": False, "modified": True, "error": err, "cmd": rec_dac}
                page_regs = diag.parse_mrd_regs(rec_dac["stdout"], base_addr=T510_DAC_PAGE_BASE)
                for idx, exp_w in enumerate(words):
                    got_w = page_regs.get(idx * 4)
                    if got_w != exp_w:
                        err = f"dac_bank{ch}_readback_mismatch:word={idx}:got={got_w}:exp=0x{exp_w:08x}"
                        self._rec("prepare_failed", epoch=epoch, stage=f"dac_bank{ch}_verify", error=err)
                        return {"ok": False, "modified": True, "error": err, "cmd": rec_dac}
                self.dac_banks_verified.append(ch)
                self._rec("prepare_dac_bank", epoch=epoch, ch=ch, words=len(words), verified=True)

        # Step 2: Sequential channel-by-channel clock enable, settle, SYSMON check, and 1,000-tone LUT
        last_clk_word = idle_word
        total_tones = 0
        for ch in range(self.n_ch):
            cum_mask = (1 << (ch + 1)) - 1
            clk_word = diag.build_ctrl(epoch, ch_mask=cum_mask, dst_ku5p=1, dsp_rst=0, tx_en=0, dac_en=0)
            clk_lines = [f"mwr 0x{diag.T510_REG_BASE:08X} 0x{clk_word:08X}"]
            if self.physical_dac_banks == 8:
                clk_lines.append(f"mwr 0x{diag.T510_REG_BASE + T510_REG_DAC_CTRL:08X} 0x{cum_mask:08X}")
            clk_lines.extend([
                f"after {self.ch_settle_ms}",
                f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]",
                self._sysmon_tcl_snippet(),
            ])
            clk_tcl = "\n".join(clk_lines)
            rec_clk = self._run_xsdb_cmd(f"prepare_ch{ch}_clk", clk_tcl, timeout_s=self.cmd_timeout_s, track_active=True)
            if rec_clk["timed_out"] or rec_clk["rc"] != 0 or rec_clk["still_alive"]:
                err = f"prepare_ch{ch}_clk_failed:rc={rec_clk['rc']}:timed_out={rec_clk['timed_out']}"
                self._rec("prepare_failed", epoch=epoch, stage=f"ch{ch}_clk", error=err)
                return {"ok": False, "modified": True, "error": err, "cmd": rec_clk}
            regs = diag.parse_mrd_regs(rec_clk["stdout"])
            ok, err, info = self._validate_regs_health(regs, require_idle=False)
            sm_ok, sm_err, sm_info = self._check_sysmon(rec_clk["stdout"], f"ch{ch}_clk")
            if ok and not sm_ok:
                ok, err = False, sm_err
            if not ok or regs.get(0x00) != clk_word or (self.physical_dac_banks == 8 and (regs.get(T510_REG_DAC_CTRL, -1) & 0xFFFF) != cum_mask):
                if self.physical_dac_banks == 8 and ok and regs.get(0x00) == clk_word and (regs.get(T510_REG_DAC_CTRL, -1) & 0xFFFF) != cum_mask:
                    err_msg = f"prepare_ch{ch}_dac_ctrl_mismatch:got=0x{regs.get(T510_REG_DAC_CTRL, 0):08x}:exp=0x{cum_mask:08x}"
                else:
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
                rec_tbl = self._run_xsdb_cmd(f"prepare_ch{ch}_table", "\n".join(tbl_lines), timeout_s=max(self.cmd_timeout_s, 15.0), track_active=True)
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
        tcl = f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]\n{self._sysmon_tcl_snippet()}"
        try:
            rec = self._run_xsdb_cmd("monitor_poll", tcl, timeout_s=self.monitor_timeout_s, track_active=True)
        except Exception as exc:  # noqa: BLE001
            raw_err = f"monitor_exception:{type(exc).__name__}:{exc}"
            self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=False, error=raw_err)
            self._write_telemetry({
                "stage": "monitor", "elapsed_s": round(elapsed_s, 4),
                "ok": False, "error": raw_err, "raw_error": f"{type(exc).__name__}: {exc}",
            })
            raise
        if rec["timed_out"] or rec["rc"] != 0 or rec["still_alive"]:
            err = f"monitor_cmd_failed:rc={rec['rc']}:timed_out={rec['timed_out']}:still_alive={rec['still_alive']}"
            raw_detail = (rec.get("stderr") or rec.get("stdout") or "").strip()
            self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=False, error=err, raw_error=raw_detail[-500:])
            self._write_telemetry({
                "stage": "monitor", "elapsed_s": round(elapsed_s, 4),
                "ok": False, "error": err,
                "raw_stdout": rec.get("stdout", "")[-1000:],
                "raw_stderr": rec.get("stderr", "")[-1000:],
            })
            return err
        regs = diag.parse_mrd_regs(rec["stdout"])
        ok, err, info = self._validate_regs_health(regs, require_idle=False)
        if not info.get("source_counters_valid", True):
            self.source_counter_errors.append(f"monitor@{round(elapsed_s, 4)}s:{err}")
        sm_ok, sm_err, sm_info = self._check_sysmon(rec["stdout"], "monitor")
        if ok and not sm_ok:
            ok, err = False, sm_err
        self._rec("monitor_poll", elapsed_s=round(elapsed_s, 4), ok=ok, error=err, **info, sysmon=sm_info)
        tel_payload_m: Dict[str, Any] = {
            "stage": "monitor", "elapsed_s": round(elapsed_s, 4),
            "ok": ok, "error": err, **info, "sysmon": sm_info,
        }
        if not ok:
            tel_payload_m["raw_stdout"] = rec.get("stdout", "")[-2000:]
            tel_payload_m["raw_stderr"] = rec.get("stderr", "")[-1000:]
        tel_ok = self._write_telemetry(tel_payload_m)
        if ok and (not tel_ok or self.telemetry_errors):
            ok, err = False, (self.telemetry_errors[0] if self.telemetry_errors else "telemetry_unwritable")
        return None if ok else (err or "monitor_unhealthy")
    def issue_stop_write_and_readback(self, epoch: int, idle_word: int, reason: str) -> Dict[str, Any]:
        self.pre_stop_regs = {}
        self.pre_stop_error: Optional[str] = None
        if reason == "normal_finish":
            pre_timeout = min(self.cmd_timeout_s, max(1.0, self.stop_timeout_s * 0.35))
            pre_tcl = "\n".join([
                'puts "PRE_STOP_REGS_BEGIN"',
                f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]",
                'puts "PRE_STOP_REGS_END"',
            ])
            try:
                pre_rec = self._run_xsdb_cmd("pre_stop_read", pre_tcl, timeout_s=pre_timeout, track_active=True)
            except Exception as exc:  # noqa: BLE001
                self.pre_stop_error = f"pre_stop_exception:{type(exc).__name__}:{exc}"
                pre_rec = None
            if pre_rec is not None:
                pre_out = pre_rec.get("stdout", "") or ""
                if (
                    not pre_rec.get("timed_out")
                    and pre_rec.get("rc") == 0
                    and not pre_rec.get("still_alive")
                    and "PRE_STOP_REGS_BEGIN" in pre_out
                    and "PRE_STOP_REGS_END" in pre_out
                ):
                    pre_blk = pre_out.split("PRE_STOP_REGS_BEGIN", 1)[1].split("PRE_STOP_REGS_END", 1)[0]
                    self.pre_stop_regs = diag.parse_mrd_regs(pre_blk)
                else:
                    self.pre_stop_error = (
                        f"pre_stop_read_failed:rc={pre_rec.get('rc')}"
                        f":timed_out={pre_rec.get('timed_out')}"
                        f":still_alive={pre_rec.get('still_alive')}"
                    )
            if self.pre_stop_error:
                self._rec("pre_stop_read_failed", epoch=epoch, error=self.pre_stop_error)

        # Action A: Stop CTRL independently
        ctrl_tcl_lines = [
            f"mwr 0x{diag.T510_REG_BASE:08X} 0x{idle_word:08X}",
            "after 20",
            'puts "POST_STOP_REGS_BEGIN"',
            f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]",
            'puts "POST_STOP_REGS_END"',
            f'puts [format "T510_CTRL=0x%08x" [lindex [mrd -value 0x{diag.T510_REG_BASE:08X} 1] 0]]',
        ]
        if self.physical_dac_banks != 8:
            ctrl_tcl_lines.insert(-1, self._sysmon_tcl_snippet())
        def run_stop_action(op: str, lines: List[str]) -> Dict[str, Any]:
            try:
                return self._run_xsdb_cmd(op, "\n".join(lines), timeout_s=self.stop_timeout_s, track_active=True)
            except OSError as exc:
                return {"rc": -1, "timed_out": False, "still_alive": False,
                        "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}

        rec_ctrl = run_stop_action("safe_stop_ctrl", ctrl_tcl_lines)
        ctrl_out = rec_ctrl.get("stdout", "") or ""
        if "POST_STOP_REGS_BEGIN" in ctrl_out and "POST_STOP_REGS_END" in ctrl_out:
            c_blk = ctrl_out.split("POST_STOP_REGS_BEGIN", 1)[1].split("POST_STOP_REGS_END", 1)[0]
            regs_ctrl = diag.parse_mrd_regs(c_blk)
        else:
            regs_ctrl = diag.parse_mrd_regs(ctrl_out)
        rb = diag.parse_t510_ctrl_line(ctrl_out)
        ctrl_cmd_ok = (not rec_ctrl.get("timed_out")) and (rec_ctrl.get("rc") == 0) and (not rec_ctrl.get("still_alive")) and (rb is not None)
        ctrl_idle_ok = False
        if rb is not None:
            try:
                ctrl_idle_ok = (int(str(rb), 16) & diag.CTRL_ACTIVE_BITS_MASK) == 0
            except ValueError:
                ctrl_idle_ok = False
        ctrl_stop_rec: Dict[str, Any] = {
            "attempted": True,
            "ok": bool(ctrl_cmd_ok and ctrl_idle_ok),
            "ctrl_readback": rb,
            "rc": rec_ctrl.get("rc"),
            "timed_out": rec_ctrl.get("timed_out"),
            "still_alive": rec_ctrl.get("still_alive"),
            "error": (
                None if (ctrl_cmd_ok and ctrl_idle_ok)
                else f"stop_ctrl_failed:rc={rec_ctrl.get('rc')}:timed_out={rec_ctrl.get('timed_out')}:still_alive={rec_ctrl.get('still_alive')}:rb={rb}"
            ),
            "raw_stdout": ctrl_out[-1000:],
            "raw_stderr": (rec_ctrl.get("stderr", "") or "")[-1000:],
        }

        # Action B: Zero DAC_CTRL independently even if Action A failed
        regs_dac: Dict[int, int] = {}
        dac_stop_rec: Dict[str, Any] = {"attempted": False, "ok": True, "dac_ctrl_readback": None, "error": None}
        rec_dac: Optional[Dict[str, Any]] = None
        dac_out = ctrl_out
        if self.physical_dac_banks == 8:
            dac_tcl_lines = [
                f"mwr 0x{diag.T510_REG_BASE + T510_REG_DAC_CTRL:08X} 0x00000000",
                "after 10",
                'puts "POST_DAC_REGS_BEGIN"',
                f"puts [mrd 0x{diag.T510_REG_BASE:08X} 26]",
                'puts "POST_DAC_REGS_END"',
                self._sysmon_tcl_snippet(),
            ]
            rec_dac = run_stop_action("safe_stop_dac", dac_tcl_lines)
            dac_out = rec_dac.get("stdout", "") or ""
            if "POST_DAC_REGS_BEGIN" in dac_out and "POST_DAC_REGS_END" in dac_out:
                d_blk = dac_out.split("POST_DAC_REGS_BEGIN", 1)[1].split("POST_DAC_REGS_END", 1)[0]
                regs_dac = diag.parse_mrd_regs(d_blk)
            else:
                regs_dac = diag.parse_mrd_regs(dac_out)
            dac_cmd_ok = (not rec_dac.get("timed_out")) and (rec_dac.get("rc") == 0) and (not rec_dac.get("still_alive"))
            dac_val = regs_dac.get(T510_REG_DAC_CTRL)
            dac_rb = f"0x{dac_val:08x}" if isinstance(dac_val, int) else None
            dac_zero_ok = isinstance(dac_val, int) and ((dac_val & 0xFFFF) == 0)
            dac_stop_rec = {
                "attempted": True,
                "ok": bool(dac_cmd_ok and dac_zero_ok),
                "dac_ctrl_readback": dac_rb,
                "rc": rec_dac.get("rc"),
                "timed_out": rec_dac.get("timed_out"),
                "still_alive": rec_dac.get("still_alive"),
                "error": (
                    None if (dac_cmd_ok and dac_zero_ok)
                    else (
                        f"stop_dac_ctrl_not_zero:{dac_rb}" if (dac_cmd_ok and dac_rb is not None)
                        else f"stop_dac_cmd_failed:rc={rec_dac.get('rc')}:timed_out={rec_dac.get('timed_out')}:still_alive={rec_dac.get('still_alive')}:rb={dac_rb}"
                    )
                ),
                "raw_stdout": dac_out[-1000:],
                "raw_stderr": (rec_dac.get("stderr", "") or "")[-1000:],
            }

        regs = dict(regs_ctrl)
        regs.update(regs_dac)
        self.stop_regs = dict(regs)
        self.stop_action_records = {"ctrl_stop": ctrl_stop_rec, "dac_stop": dac_stop_rec}

        sm_src = dac_out if ("SYSMON_T_RAW" in dac_out or rec_dac is not None) else ctrl_out
        sm_ok, sm_err, sm_info = self._check_sysmon(sm_src, f"stop:{reason}")

        errs: List[str] = []
        if not ctrl_stop_rec["ok"]:
            errs.append(str(ctrl_stop_rec["error"]))
        if self.physical_dac_banks == 8 and not dac_stop_rec["ok"]:
            errs.append(str(dac_stop_rec["error"]))

        if errs:
            err_joined = ";".join(errs)
            self._rec(
                "write_stop_failed", epoch=epoch, reason=reason,
                ctrl_readback=rb, dac_ctrl_readback=dac_stop_rec.get("dac_ctrl_readback"),
                ctrl_stop=ctrl_stop_rec, dac_stop=dac_stop_rec, error=err_joined,
            )
            self._write_telemetry({
                "stage": f"stop:{reason}", "ok": False, "error": err_joined,
                "ctrl_readback": rb, "dac_ctrl_readback": dac_stop_rec.get("dac_ctrl_readback"),
                "ctrl_stop": ctrl_stop_rec, "dac_stop": dac_stop_rec,
            })
            return {
                "ctrl_readback": rb,
                "dac_ctrl_readback": dac_stop_rec.get("dac_ctrl_readback"),
                "stop_actions": self.stop_action_records,
                "error": err_joined,
                "sysmon": sm_info,
                "cmd": rec_ctrl,
                "dac_cmd": rec_dac,
            }

        reg_ok, reg_err, info = self._validate_regs_health(regs, require_idle=False)
        if not info.get("source_counters_valid", True):
            self.source_counter_errors.append(f"stop:{reg_err}")
        self._rec(
            "write_stop", epoch=epoch, reason=reason, ctrl_readback=rb,
            dac_ctrl_readback=info.get("dac_ctrl"), fault_error=(reg_err if not reg_ok else None),
            sysmon_error=(sm_err if not sm_ok else None), sysmon=sm_info,
            ctrl_stop=ctrl_stop_rec, dac_stop=dac_stop_rec,
        )
        stop_tel_payload: Dict[str, Any] = {
            "stage": f"stop:{reason}", "ok": bool(reg_ok and sm_ok),
            "ctrl_readback": rb, "dac_ctrl_readback": info.get("dac_ctrl"),
            "fault_error": (reg_err if not reg_ok else None),
            "sysmon_error": (sm_err if not sm_ok else None),
            **info, "sysmon": sm_info,
        }
        if not (reg_ok and sm_ok):
            stop_tel_payload["raw_stdout"] = (dac_out or ctrl_out)[-2000:]
            stop_tel_payload["raw_stderr"] = ((rec_dac or rec_ctrl).get("stderr", "") or "")[-1000:]
        self._write_telemetry(stop_tel_payload)
        return {
            "ctrl_readback": rb,
            "dac_ctrl_readback": info.get("dac_ctrl"),
            "stop_actions": self.stop_action_records,
            "regs": info,
            "fault_error": reg_err if not reg_ok else None,
            "sysmon_error": sm_err if not sm_ok else None,
            "sysmon": sm_info,
            "cmd": rec_ctrl,
            "dac_cmd": rec_dac,
        }

    def read_ku5p_after(
        self,
        ku5p_check_py: Optional[Path] = None,
        *,
        require_checker: bool = False,
        frames_good: Optional[int] = None,
        expected_frames: Optional[int] = None,
        t510_tx_packets: Optional[int] = None,
        t510_fifo_drops: Optional[int] = None,
        xdma_frames: Optional[int] = None,
        formal_a3: bool = False,
        stop_drain_verified: bool = False,
        allow_tail_frames: int = 0,
        allow_tail_drops: int = 0,
        max_inflight_residual: int = 0,
        expected_rf_mask: Optional[int] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Read-only KU5P VIO snapshot after safe stop with mandatory A3 firmware/counter check."""
        if not self.ku5p_reset_tcl:
            if require_checker:
                return {"ok": False, "skipped": False, "error": "ku5p_reset_tcl_missing"}
            return {"ok": True, "skipped": True}
        if require_checker and (not ku5p_check_py or not Path(ku5p_check_py).is_file()):
            return {"ok": False, "skipped": False, "error": f"ku5p_check_py_missing:{ku5p_check_py}"}
        grace = self.grace_s
        cmd_timeout = self.ku5p_reset_timeout_s
        if deadline is not None:
            remaining = deadline - time.monotonic()
            grace = min(grace, max(0.0, (remaining - 0.55) / 4.0))
            cmd_timeout = min(cmd_timeout, remaining - grace - 0.55)
            if cmd_timeout <= 0.0:
                return {"ok": False, "error": "ku5p_drain_deadline"}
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
            timeout_s=cmd_timeout,
            grace_s=grace,
        )
        if rec.get("still_alive"):
            self._unreaped_control_child = True
        if deadline is not None and time.monotonic() >= deadline:
            return {"ok": False, "error": "ku5p_drain_deadline"}
        if rec["timed_out"] or rec["rc"] != 0 or rec.get("still_alive"):
            return {"ok": False, "error": f"ku5p_read_after_failed:rc={rec['rc']}:timed_out={rec['timed_out']}"}
        parsed: Optional[Dict[str, Any]] = None
        repo_ku5p_py = Path(__file__).resolve().parent / "ku5p_vio_check.py"
        if formal_a3 and (not ku5p_check_py):
            ku5p_check_py = repo_ku5p_py
        if ku5p_check_py and Path(ku5p_check_py).is_file():
            try:
                import importlib.util
                import inspect
                spec = importlib.util.spec_from_file_location("ku5p_check_v2", str(ku5p_check_py))
                if not spec or not spec.loader:
                    return {"ok": False, "error": f"ku5p_check_load_failed:{ku5p_check_py}"}
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                sig = inspect.signature(mod.check)
                if "expected_usr_access" in sig.parameters:
                    parsed = mod.check(rec["stdout"], expected_usr_access=self.expected_ku5p_usr_access)
                else:
                    parsed = mod.check(rec["stdout"])
                if not isinstance(parsed, dict):
                    return {"ok": False, "error": "ku5p_check_returned_non_dict"}
                if (require_checker or formal_a3) and not hasattr(mod, "validate_post_run_counters"):
                    return {
                        "ok": False,
                        "skipped": False,
                        "ku5p": parsed,
                        "error": f"ku5p_counter_validator_missing:{ku5p_check_py}",
                        "elapsed_ms": rec["elapsed_ms"],
                    }
                vkwargs_all: Dict[str, Any] = {
                    "frames_good": frames_good,
                    "expected_frames": expected_frames,
                    "t510_tx_packets": t510_tx_packets,
                    "t510_fifo_drops": t510_fifo_drops,
                    "xdma_frames": xdma_frames,
                    "formal_a3": formal_a3,
                    "stop_drain_verified": stop_drain_verified,
                    "allow_tail_frames": allow_tail_frames,
                    "allow_tail_drops": allow_tail_drops,
                    "max_inflight_residual": max_inflight_residual,
                    "expected_rf_mask": expected_rf_mask,
                }
                if hasattr(mod, "validate_post_run_counters"):
                    vsig = inspect.signature(mod.validate_post_run_counters)
                    vkwargs = {k: v for k, v in vkwargs_all.items() if k in vsig.parameters}
                    cnt_chk = mod.validate_post_run_counters(parsed, **vkwargs)
                    if not cnt_chk.get("ok"):
                        return {
                            "ok": False,
                            "skipped": False,
                            "ku5p": parsed,
                            "conservation": cnt_chk.get("conservation"),
                            "error": "ku5p_counter_check_failed:" + ",".join(cnt_chk.get("errors", [])),
                            "elapsed_ms": rec["elapsed_ms"],
                        }
                    parsed["_conservation"] = cnt_chk.get("conservation")
                if formal_a3 and repo_ku5p_py.is_file():
                    rspec = importlib.util.spec_from_file_location("ku5p_vio_check_repo", str(repo_ku5p_py))
                    if rspec and rspec.loader:
                        rmod = importlib.util.module_from_spec(rspec)
                        rspec.loader.exec_module(rmod)
                        rcnt = rmod.validate_post_run_counters(parsed, **vkwargs_all)
                        if not rcnt.get("ok"):
                            return {
                                "ok": False,
                                "skipped": False,
                                "ku5p": parsed,
                                "conservation": rcnt.get("conservation"),
                                "error": "ku5p_repo_reconciliation_failed:" + ",".join(rcnt.get("errors", [])),
                                "elapsed_ms": rec["elapsed_ms"],
                            }
                        parsed["_conservation"] = rcnt.get("conservation")
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"ku5p_check_parse_failed:{exc}", "raw_len": len(rec["stdout"])}
        elif require_checker:
            return {"ok": False, "error": f"ku5p_check_py_missing:{ku5p_check_py}"}
        if require_checker and not parsed:
            return {"ok": False, "error": "ku5p_counters_missing"}
        return {"ok": True, "skipped": False, "ku5p": parsed, "elapsed_ms": rec["elapsed_ms"]}


def _build_cmd_prefix(cpus: Optional[str], numa_node: Optional[int]) -> List[str]:
    prefix: List[str] = []
    if numa_node is not None:
        prefix.extend(["numactl", f"--membind={numa_node}"])
    if cpus:
        prefix.extend(["taskset", "-c", str(cpus)])
    return prefix


def capture_host_snapshot() -> Dict[str, Any]:
    """Read-only host load, IRQ, governor, and PCIe NUMA snapshot for attribution."""
    snap: Dict[str, Any] = {"utc": diag.utc_now()}
    try:
        snap["loadavg"] = Path("/proc/loadavg").read_text(encoding="utf-8").strip()
    except OSError:
        snap["loadavg"] = None
    try:
        gov_p = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
        snap["scaling_governor"] = gov_p.read_text(encoding="utf-8").strip() if gov_p.exists() else None
    except OSError:
        snap["scaling_governor"] = None
    try:
        numa_p = Path("/sys/bus/pci/devices/0000:b1:00.0/numa_node")
        snap["pcie_xdma_numa_node"] = int(numa_p.read_text(encoding="utf-8").strip()) if numa_p.exists() else None
    except (OSError, ValueError):
        snap["pcie_xdma_numa_node"] = None
    try:
        xdma_irqs: List[Dict[str, Any]] = []
        for line in Path("/proc/interrupts").read_text(encoding="utf-8").splitlines():
            if "xdma" in line:
                parts = line.split()
                irq_num = parts[0].rstrip(":")
                counts = [int(x) for x in parts[1:] if x.isdigit()]
                aff_p = Path(f"/proc/irq/{irq_num}/smp_affinity_list")
                aff = aff_p.read_text(encoding="utf-8").strip() if aff_p.exists() else None
                xdma_irqs.append({
                    "irq": irq_num,
                    "total_count": sum(counts),
                    "nonzero_cpus": {i: c for i, c in enumerate(counts) if c > 0},
                    "smp_affinity_list": aff,
                })
        snap["xdma_irqs"] = xdma_irqs
    except OSError:
        snap["xdma_irqs"] = []
    return snap


def _compute_a3_slice_ranges(
    *,
    expected_frames: int,
    n_ch: int,
    slice_sec: float,
    start_sample_idx: Optional[int] = None,
    fs_tod_hz: float = diag.FIXED_FS_TOD_HZ,
) -> List[Tuple[str, int, int]]:
    """Pure computation of inclusive (name, s0, s1) sample_idx ranges for raw slices."""
    if slice_sec <= 0.0:
        return []
    total_ts = max(1, expected_frames // max(1, n_ch))
    s_base = 0 if start_sample_idx is None else int(start_sample_idx)
    slice_ts = min(total_ts, max(1, int(round(slice_sec * fs_tod_hz))))
    if total_ts <= slice_ts:
        return [("full", s_base, s_base + total_ts - 1)]
    s0_start = s_base
    s1_start = s_base + slice_ts - 1
    mid_center = s_base + total_ts // 2
    s0_mid = max(s_base, mid_center - slice_ts // 2)
    s1_mid = min(s_base + total_ts - 1, s0_mid + slice_ts - 1)
    s0_mid = max(s_base, s1_mid - slice_ts + 1)
    s1_end = s_base + total_ts - 1
    s0_end = max(s_base, s1_end - slice_ts + 1)
    return [
        ("start", s0_start, s1_start),
        ("mid", s0_mid, s1_mid),
        ("end", s0_end, s1_end),
    ]


def build_a3_slice_ranges(
    *,
    expected_frames: int,
    n_ch: int,
    slice_sec: float,
    start_sample_idx: Optional[int] = None,
    fs_tod_hz: float = diag.FIXED_FS_TOD_HZ,
) -> List[Tuple[str, int, int]]:
    """Compute inclusive (name, s0, s1) sample_idx ranges for start/mid/end raw slices."""
    return _compute_a3_slice_ranges(
        expected_frames=expected_frames,
        n_ch=n_ch,
        slice_sec=slice_sec,
        start_sample_idx=start_sample_idx,
        fs_tod_hz=fs_tod_hz,
    )



DEFAULT_CAPTURE_STAGE_ROOT = Path("/dev/shm")
CAPTURE_STAGE_LOG_RESERVE_BYTES = 256 * 1024 * 1024  # 256 MiB for TELEM/host_trace/JSON
CAPTURE_STAGE_SAFETY_MARGIN_BYTES = 256 * 1024 * 1024  # 256 MiB headroom above slices+anomaly+logs


def _get_mount_fstype(path: Path) -> Optional[str]:
    """Return the Linux filesystem type backing `path` from /proc/mounts, or None."""
    try:
        target = str(path.resolve())
    except OSError:
        return None
    best_len = -1
    best_fstype: Optional[str] = None
    try:
        with open("/proc/mounts", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 3:
                    continue
                mnt = parts[1].replace("\\040", " ")
                fstype = parts[2]
                if target == mnt or target.startswith(mnt.rstrip("/") + "/") or mnt == "/":
                    if len(mnt) > best_len:
                        best_len = len(mnt)
                        best_fstype = fstype
    except OSError:
        return None
    return best_fstype


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _setup_capture_stage(
    *,
    tag: str,
    planned_slices: List[Tuple[str, int, int]],
    n_ch: int,
    formal_a3: bool,
    stage_capture: Optional[bool],
    stage_capture_root: Optional[Path],
    out_dir: Optional[Path] = None,
    require_tmpfs: Optional[bool] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Create an optional RAM-backed (/dev/shm) staging dir for capture-time writes.

    Eliminates multi-GiB ext4 dirty-page writeback storms on the host root disk
    while XDMA streaming is active, then flushes staged logs and raw slices to
    out_dir after safe stop and child reaping are confirmed.
    """
    want_stage = bool(stage_capture) if stage_capture is not None else (bool(planned_slices) or bool(formal_a3))
    root = Path(stage_capture_root) if stage_capture_root is not None else DEFAULT_CAPTURE_STAGE_ROOT
    eff_require_tmpfs = (
        bool(require_tmpfs)
        if require_tmpfs is not None
        else (stage_capture_root is None)
    )
    info: Dict[str, Any] = {
        "enabled": False,
        "requested": want_stage,
        "require_tmpfs": eff_require_tmpfs,
        "stage_root": str(root),
        "stage_root_fstype": None,
        "stage_dir": None,
        "reason": "disabled_or_not_needed" if not want_stage else "pending",
        "est_required_bytes": 0,
        "avail_bytes_before": None,
        "dest_avail_bytes_before": None,
        "moved_files": [],
        "file_hashes": {},
        "derived_json_hashes": {},
        "move_errors": [],
        "move_elapsed_s": None,
        "stage_dir_cleaned": True,
        "preserve_stage_dir": False,
        "preserved_on_unconfirmed_stop": False,
        "recovery_note": None,
        "flushed": False,
    }
    if not want_stage:
        return info

    slice_bytes = sum((s1 - s0 + 1) * n_ch * diag.FIXED_FRAME_BYTES for _, s0, s1 in planned_slices)
    anomaly_reserve = (
        max((s1 - s0 + 1) for _, s0, s1 in planned_slices) * n_ch * diag.FIXED_FRAME_BYTES
        if planned_slices else 0
    )
    est_required = slice_bytes + anomaly_reserve + CAPTURE_STAGE_LOG_RESERVE_BYTES + CAPTURE_STAGE_SAFETY_MARGIN_BYTES
    info["est_required_bytes"] = est_required

    if not (root.is_dir() and os.access(root, os.W_OK | os.X_OK)):
        info["reason"] = f"stage_root_unavailable:{root}"
        return info

    fstype = _get_mount_fstype(root)
    info["stage_root_fstype"] = fstype
    if eff_require_tmpfs and fstype not in ("tmpfs", "ramfs"):
        info["reason"] = f"stage_root_not_tmpfs:{root}:fstype={fstype}"
        return info

    try:
        avail = int(shutil.disk_usage(root).free)
    except OSError as exc:
        info["reason"] = f"stage_root_stat_error:{exc}"
        return info
    info["avail_bytes_before"] = avail
    if avail < est_required:
        info["reason"] = f"insufficient_space:avail={avail}<req={est_required}"
        return info

    if out_dir is not None:
        try:
            dest_avail = int(shutil.disk_usage(out_dir).free)
        except OSError as exc:
            info["reason"] = f"dest_dir_stat_error:{exc}"
            return info
        info["dest_avail_bytes_before"] = dest_avail
        if dest_avail < est_required:
            info["reason"] = f"insufficient_dest_space:avail={dest_avail}<req={est_required}"
            return info

    safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "_", str(tag))[:48] or "run"
    try:
        stage_dir = Path(tempfile.mkdtemp(prefix=f"af_stage_{safe_tag}_", dir=str(root)))
    except OSError as exc:
        info["reason"] = f"stage_mkdtemp_error:{exc}"
        return info

    info["enabled"] = True
    info["stage_dir"] = str(stage_dir)
    info["reason"] = "custom_stage_root" if stage_capture_root is not None else "default_dev_shm"
    info["stage_dir_cleaned"] = False
    return info


def _rewrite_staged_path(
    path_val: Any,
    stage_dir: Path,
    out_dir: Path,
    moved_rel_set: Optional[set] = None,
) -> Any:
    if not isinstance(path_val, str) or not path_val:
        return path_val
    try:
        rel = Path(path_val).relative_to(stage_dir)
        if moved_rel_set is not None and str(rel) not in moved_rel_set:
            return path_val
        return str(out_dir / rel)
    except ValueError:
        return path_val


def _flush_capture_stage(
    stage_info: Dict[str, Any],
    out_dir: Path,
    tag: str,
    sup: Optional[Dict[str, Any]] = None,
    *,
    move_fn: Optional[Callable[[str, str], Any]] = None,
    copy_fn: Optional[Callable[[str, str], Any]] = None,
    hash_fn: Optional[Callable[[Path], str]] = None,
) -> None:
    """Copy staged capture artifacts to temp files in out_dir, verify size+SHA-256,
    atomically publish via os.replace, and ONLY THEN unlink the source file.
    """
    if (not stage_info.get("enabled")) or stage_info.get("flushed") or stage_info.get("preserve_stage_dir"):
        return
    eff_copy = copy_fn if copy_fn is not None else shutil.copy2
    eff_hash = hash_fn if hash_fn is not None else _sha256_file
    stage_dir_str = stage_info.get("stage_dir")
    if not stage_dir_str:
        stage_info["flushed"] = True
        stage_info["stage_dir_cleaned"] = True
        return
    stage_dir = Path(stage_dir_str)
    t0 = time.monotonic()
    moved: List[str] = []
    moved_rel_set: set = set()
    file_hashes: Dict[str, Dict[str, Any]] = {}
    derived_json_hashes: Dict[str, Dict[str, Any]] = {}
    errors: List[str] = []

    if stage_dir.exists():
        # Collect files deterministically before copying
        files_to_move = sorted(
            (p for p in stage_dir.rglob("*") if p.is_file() or p.is_symlink()),
            key=lambda x: str(x.relative_to(stage_dir)),
        )
        for file_idx, src_p in enumerate(files_to_move):
            rel = src_p.relative_to(stage_dir)
            rel_s = str(rel)
            dst_p = out_dir / rel
            tmp_p = dst_p.parent / f".{dst_p.name}.af_stage_tmp.{os.getpid()}.{file_idx}"
            try:
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                if dst_p.exists() or dst_p.is_symlink():
                    errors.append(f"target_exists:{rel_s}")
                    continue
                pre_size = int(src_p.stat().st_size)
                pre_sha = str(eff_hash(src_p))
                if move_fn is not None:
                    move_fn(str(src_p), str(tmp_p))
                else:
                    eff_copy(str(src_p), str(tmp_p))
                if not tmp_p.is_file():
                    errors.append(f"post_move_missing:{rel_s}")
                    continue
                post_size = int(tmp_p.stat().st_size)
                post_sha = str(eff_hash(tmp_p))
                verified = (post_size == pre_size) and (post_sha == pre_sha)
                if not verified:
                    try:
                        tmp_p.unlink()
                    except OSError:
                        pass
                    file_hashes[rel_s] = {
                        "size_bytes": post_size,
                        "pre_move_sha256": pre_sha,
                        "post_move_sha256": post_sha,
                        "verified": False,
                        "published": False,
                        "source_preserved": src_p.exists(),
                    }
                    errors.append(
                        f"sha256_mismatch:{rel_s}:pre={pre_sha}:post={post_sha}:size={pre_size}->{post_size}"
                    )
                    continue
                os.replace(str(tmp_p), str(dst_p))
                if src_p.exists() or src_p.is_symlink():
                    os.unlink(str(src_p))
                file_hashes[rel_s] = {
                    "size_bytes": post_size,
                    "pre_move_sha256": pre_sha,
                    "post_move_sha256": post_sha,
                    "verified": True,
                    "published": True,
                    "source_preserved": src_p.exists(),
                }
                moved.append(rel_s)
                moved_rel_set.add(rel_s)
            except Exception as exc:  # noqa: BLE001
                try:
                    if tmp_p.exists() or tmp_p.is_symlink():
                        tmp_p.unlink()
                except OSError:
                    pass
                errors.append(f"move_failed:{rel_s}:{type(exc).__name__}:{exc}")
            except BaseException as exc:
                try:
                    if tmp_p.exists() or tmp_p.is_symlink():
                        tmp_p.unlink()
                except OSError:
                    pass
                errors.append(f"move_interrupted:{rel_s}:{type(exc).__name__}")
                stage_info["moved_files"] = moved
                stage_info["file_hashes"] = file_hashes
                stage_info["derived_json_hashes"] = derived_json_hashes
                stage_info["move_errors"] = errors
                stage_info["move_elapsed_s"] = round(time.monotonic() - t0, 4)
                stage_info["stage_dir_cleaned"] = not stage_dir.exists()
                stage_info["recovery_note"] = (
                    f"Stage flush interrupted ({type(exc).__name__}); "
                    f"remaining staged evidence preserved at {stage_dir}"
                )
                raise

        if not errors:
            try:
                shutil.rmtree(stage_dir)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"rmtree_failed:{type(exc).__name__}:{exc}")
        else:
            stage_info["recovery_note"] = (
                f"Stage flush encountered {len(errors)} error(s); "
                f"staged evidence preserved at {stage_dir}"
            )

    if isinstance(sup, dict):
        for k in ("reader_log_path", "verifier_log_path", "rx_json_path"):
            if k in sup:
                sup[k] = _rewrite_staged_path(sup.get(k), stage_dir, out_dir, moved_rel_set)
        ht = sup.get("host_trace_summary")
        if isinstance(ht, dict):
            for hk in ("path", "jsonl_path"):
                if hk in ht:
                    ht[hk] = _rewrite_staged_path(ht.get(hk), stage_dir, out_dir, moved_rel_set)
        vs = sup.get("verifier_summary")
        if isinstance(vs, dict):
            for srec in (vs.get("slices") or []):
                if isinstance(srec, dict) and "path" in srec:
                    srec["path"] = _rewrite_staged_path(srec.get("path"), stage_dir, out_dir, moved_rel_set)
            anom = vs.get("anomaly_slice")
            if isinstance(anom, dict) and "path" in anom:
                anom["path"] = _rewrite_staged_path(anom.get("path"), stage_dir, out_dir, moved_rel_set)
        sup_rel = f"{tag}_summary.json"
        sup_json = out_dir / sup_rel
        if sup_json.is_file() and sup_rel in moved_rel_set:
            tmp_sup = sup_json.parent / f".{sup_json.name}.af_rewrite_tmp.{os.getpid()}"
            try:
                tmp_sup.write_text(json.dumps(sup, indent=2) + "\n", encoding="utf-8")
                os.replace(str(tmp_sup), str(sup_json))
                derived_json_hashes[sup_rel] = {
                    "size_bytes": int(sup_json.stat().st_size),
                    "sha256": str(_sha256_file(sup_json)),
                    "rewritten_from_sha256": (file_hashes.get(sup_rel) or {}).get("post_move_sha256"),
                }
            except Exception as exc:  # noqa: BLE001
                try:
                    if tmp_sup.exists():
                        tmp_sup.unlink()
                except OSError:
                    pass
                errors.append(f"rewrite_summary_failed:{type(exc).__name__}:{exc}")

    stage_info["moved_files"] = moved
    stage_info["file_hashes"] = file_hashes
    stage_info["derived_json_hashes"] = derived_json_hashes
    stage_info["move_errors"] = errors
    stage_info["move_elapsed_s"] = round(time.monotonic() - t0, 4)
    stage_info["stage_dir_cleaned"] = not stage_dir.exists()
    stage_info["flushed"] = True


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
    live_authorized: bool = False,
    state_dir: Optional[Path] = None,
    adapter: Optional[MultiChLiveBoardAdapter] = None,
    ku5p_check_py: Optional[Path] = None,
    idle_timeout_s: float = 3.0,
    wall_grace_s: float = 15.0,
    stop_grace_s: Optional[float] = None,
    monitor_interval_s: float = 2.0,
    monitor_max_stale_s: Optional[float] = None,
    t510_serial: str = diag.DEFAULT_T510_SERIAL,
    reader_cpus: Optional[str] = None,
    verifier_cpus: Optional[str] = None,
    numa_node: Optional[int] = None,
    reader_extra_args: Optional[List[str]] = None,
    verifier_extra_args: Optional[List[str]] = None,
    slice_sec: float = 0.0,
    min_duration_s: Optional[float] = None,
    max_duration_s: Optional[float] = None,
    min_rate_pps: Optional[float] = None,
    max_rate_pps: Optional[float] = None,
    expected_start_sample_idx: Optional[int] = None,
    expected_end_sample_idx: Optional[int] = None,
    expected_rf_signatures: Optional[str] = None,
    require_ku5p_check: Optional[bool] = None,
    physical_dac_banks: int = 2,
    formal_a3: bool = False,
    enforce_source_window: bool = False,
    min_vccint_v: Optional[float] = None,
    max_vccint_v: Optional[float] = None,
    max_temp_c: Optional[float] = None,
    vccint_warn_v: Optional[float] = None,
    temp_warn_c: Optional[float] = None,
    power_meter_spec: Optional[str] = None,
    external_power_log: Optional[str] = None,
    allow_tail_frames: int = 0,
    allow_tail_drops: int = 0,
    max_inflight_residual: int = 0,
    auto_tail_drops: bool = False,
    rf_loopback_comb: bool = False,
    drain_poll_timeout_s: float = 100.0,
    drain_poll_interval_s: float = KU5P_WINDOW_PERIOD_S,
    reject_existing_out_dir: bool = False,
    stage_capture: Optional[bool] = None,
    stage_capture_root: Optional[Path] = None,
    require_tmpfs: Optional[bool] = None,
    jtag_lock_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute a strictly guarded 1..8 CH synchronous capture."""
    if not (1 <= n_ch <= 8):
        raise ValueError(f"n_ch must be 1..8, got {n_ch}")
    out_dir.mkdir(parents=True, exist_ok=not reject_existing_out_dir)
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

    jtag_lock_handle: Optional[JtagLockHandle] = None
    try:
        # Gate 0a: Shared global JTAG mutex (coordinates capture, bringup & helper queries)
        need_jtag_lock = bool(is_live or jtag_lock_path is not None or os.environ.get("AF_JTAG_LOCK_PATH"))
        if need_jtag_lock:
            try:
                jtag_lock_handle = _acquire_jtag_lock(
                    lock_path=str(jtag_lock_path) if jtag_lock_path is not None else None,
                    timeout_s=0.0,
                    owner=f"af_sync_multich:{tag}:epoch={epoch}",
                )
            except JtagFaultLockError as exc:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason=f"jtag_fault_lock_active:{exc}",
                    restart_inhibited=False,
                    extra={"n_ch": n_ch, "jtag_fault_lock": _read_jtag_fault_lock(str(jtag_lock_path) if jtag_lock_path is not None else None)},
                )
            except TimeoutError as exc:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason=f"jtag_lock_busy:{exc}",
                    restart_inhibited=False, extra={"n_ch": n_ch},
                )
        # Gate 0b: Explicit live hardware authorization (matches af_sync_diag.py)
        if not dry_run:
            if not live_authorized:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames, reason="live_mode_refused_missing_authorization",
                    restart_inhibited=False, extra={"n_ch": n_ch},
                )
            if not diag.LIVE_ADAPTER_REVIEWED:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames, reason="live_adapter_disabled_pending_codex_review",
                    restart_inhibited=False, extra={"n_ch": n_ch},
                )

        # Gate 0c: Formal A3 pre-registered boundaries & complete 8-ch RF signatures
        if formal_a3:
            a3_ok, a3_err, _ = validate_formal_a3_config(
                n_ch=n_ch,
                expected_frames=expected_frames,
                min_duration_s=min_duration_s,
                max_duration_s=max_duration_s,
                min_rate_pps=min_rate_pps,
                max_rate_pps=max_rate_pps,
                expected_start_sample_idx=expected_start_sample_idx,
                expected_end_sample_idx=expected_end_sample_idx,
                expected_rf_signatures=expected_rf_signatures,
                require_ku5p_check=require_ku5p_check,
                physical_dac_banks=physical_dac_banks,
            )
            if not a3_ok:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames, reason=str(a3_err),
                    restart_inhibited=False, extra={"n_ch": n_ch, "formal_a3": True},
                )

        if enforce_source_window and not formal_a3:
            if (
                expected_start_sample_idx is None
                or expected_end_sample_idx is None
                or not (0 <= expected_start_sample_idx <= expected_end_sample_idx < (1 << 31))
                or (expected_end_sample_idx - expected_start_sample_idx + 1) * n_ch != expected_frames
            ):
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason=(
                        f"source_window_invalid_bounds:start={expected_start_sample_idx}"
                        f":end={expected_end_sample_idx}:n_ch={n_ch}:exp_frames={expected_frames}"
                    ),
                    restart_inhibited=False, extra={"n_ch": n_ch, "enforce_source_window": True},
                )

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

        # Gate 3b: Pre-hardware capture staging & destination disk capacity check
        if formal_a3 and stage_capture is False:
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames,
                reason="capture_staging_precheck_failed:formal_a3_cannot_disable_staging",
                restart_inhibited=False,
                extra={"n_ch": n_ch, "formal_a3": True, "stage_capture": False},
            )
        if formal_a3 and (not dry_run) and require_tmpfs is False:
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames,
                reason="capture_staging_precheck_failed:formal_a3_requires_tmpfs",
                restart_inhibited=False,
                extra={"n_ch": n_ch, "formal_a3": True, "require_tmpfs": False},
            )
        pre_planned_slices = _compute_a3_slice_ranges(
            expected_frames=expected_frames,
            n_ch=n_ch,
            slice_sec=slice_sec,
            start_sample_idx=expected_start_sample_idx,
        )
        capture_stage_info = _setup_capture_stage(
            tag=tag,
            planned_slices=pre_planned_slices,
            n_ch=n_ch,
            formal_a3=formal_a3,
            stage_capture=stage_capture,
            stage_capture_root=stage_capture_root,
            out_dir=out_dir,
            require_tmpfs=(require_tmpfs if require_tmpfs is not None else (True if (formal_a3 and not dry_run) else None)),
            dry_run=dry_run,
        )
        strict_stage_required = bool(formal_a3) or (stage_capture is True)
        if strict_stage_required and not capture_stage_info.get("enabled"):
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames,
                reason=f"capture_staging_precheck_failed:{capture_stage_info.get('reason')}",
                restart_inhibited=False,
                extra={"n_ch": n_ch, "capture_staging": capture_stage_info},
            )

        if adapter is None:
            adapter = MultiChLiveBoardAdapter(
                n_ch=n_ch,
                t510_serial=t510_serial,
                ku5p_reset_tcl=str(DEFAULT_KU5P_RESET_TCL) if not dry_run else None,
                expected_ku5p_usr_access=DEFAULT_KU5P_USR_ACCESS,
                physical_dac_banks=physical_dac_banks,
                rf_loopback_comb=rf_loopback_comb,
            )
        elif rf_loopback_comb and hasattr(adapter, "rf_loopback_comb"):
            adapter.rf_loopback_comb = True
        if hasattr(adapter, "configure_telemetry"):
            adapter.configure_telemetry(out_dir / "sysmon_live.jsonl", tag=tag, epoch=epoch)
            tel_errs = getattr(adapter, "telemetry_errors", None)
            if isinstance(tel_errs, list) and tel_errs:
                return diag._write_rejected_summary(
                    tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                    expected_frames=expected_frames,
                    reason=tel_errs[0],
                    restart_inhibited=False,
                    extra={"n_ch": n_ch, "telemetry_errors": list(tel_errs)},
                )

        if isinstance(adapter, MultiChLiveBoardAdapter):
            adapter.capture_last_sample_idx = (
                expected_end_sample_idx if (formal_a3 or enforce_source_window) else None
            )
            adapter.require_source_window = bool(enforce_source_window)
            if formal_a3:
                if min_vccint_v is None and adapter.min_vccint_v == SYSMON_MIN_VCCINT_V:
                    adapter.min_vccint_v = FORMAL_A3_MIN_VCCINT_V
                if max_temp_c is None and adapter.max_temp_c == SYSMON_MAX_TEMP_C:
                    adapter.max_temp_c = FORMAL_A3_MAX_TEMP_C
            if min_vccint_v is not None:
                adapter.min_vccint_v = float(min_vccint_v)
            if max_vccint_v is not None:
                adapter.max_vccint_v = float(max_vccint_v)
            if max_temp_c is not None:
                adapter.max_temp_c = float(max_temp_c)
            if vccint_warn_v is not None:
                adapter.vccint_warn_v = float(vccint_warn_v)
            if temp_warn_c is not None:
                adapter.temp_warn_c = float(temp_warn_c)
        controller = diag.SyncDiagController(adapter, epoch=epoch)
        controller.live_word = (epoch << 16) | live_low
        controller.idle_word = (epoch << 16) | diag.CTRL_IDLE_LOW

        # Each XSDB call may spend its own TERM grace and an additional 0.5 s
        # reaping after KILL. The controller also has bounded lock/cancel waits.
        pre_stop_timeout = min(adapter.cmd_timeout_s, max(1.0, adapter.stop_timeout_s * 0.35))
        command_count = 3 if physical_dac_banks == 8 else 2
        eff_stop_cb_timeout = (pre_stop_timeout
                               + (command_count - 1) * adapter.stop_timeout_s
                               + (command_count + 2) * (adapter.grace_s + 0.5) + 1.0)
        eff_start_timeout = adapter.cmd_timeout_s + adapter.grace_s + 2.0
        eff_monitor_timeout = adapter.monitor_timeout_s + adapter.grace_s + 1.5
        eff_stop_grace = stop_grace_s if stop_grace_s is not None else (12.0 if not dry_run else 0.5)

        phase_timestamps: Dict[str, Any] = {"prepare_start_utc": diag.utc_now()}
        host_before = capture_host_snapshot() if not dry_run else {"skipped": True}

        # Unified SIGINT / SIGTERM manual-stop handler (main thread only; restored in finally)
        manual_stop_event = threading.Event()
        sig_state: Dict[str, Any] = {
            "in_supervisor": False,
            "in_cleanup": False,
            "sig_name": None,
            "count": 0,
        }
        prev_sigint = None
        prev_sigterm = None
        installed_signals = False
        if threading.current_thread() is threading.main_thread():
            def _handle_manual_stop(signum: int, _frame: Any) -> None:
                sname = "SIGINT" if signum == signal.SIGINT else (
                    "SIGTERM" if signum == signal.SIGTERM else f"SIG{signum}"
                )
                sig_state["count"] += 1
                if sig_state["sig_name"] is None:
                    sig_state["sig_name"] = sname
                manual_stop_event.set()
                if sig_state["count"] == 1 and not sig_state["in_cleanup"] and not sig_state["in_supervisor"]:
                    raise ManualStopInterrupt(sname)

            prev_sigint = signal.getsignal(signal.SIGINT)
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGINT, _handle_manual_stop)
            signal.signal(signal.SIGTERM, _handle_manual_stop)
            installed_signals = True

        # Gate 4: T510 idle baseline + SYSMON
        baseline = adapter.read_baseline(epoch)
        if (formal_a3 and baseline.get("ok")
                and baseline.get("version") in {f"0x{v:08x}" for v in T510_VERSIONS_WINDOW}
                and expected_start_sample_idx != 0):
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason="bounded_source_requires_zero_start_sample_idx",
                restart_inhibited=False, extra={"n_ch": n_ch, "baseline": baseline},
            )
        if not baseline.get("ok"):
            inhibit = adapter.has_unreaped_control_child()
            if inhibit:
                diag._write_lock(lock_file, {
                    "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                    "reason": "baseline_unreaped_control_child",
                })
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=f"baseline_check_failed:{baseline.get('error')}",
                restart_inhibited=inhibit,
                extra={"n_ch": n_ch, "baseline": baseline},
            )

        # Gate 5: KU5P datapath FIFO reset (while T510 is idle, before any T510 write)
        ku5p_reset = adapter.reset_ku5p_datapath(epoch)
        if not ku5p_reset.get("ok"):
            inhibit = adapter.has_unreaped_control_child()
            if inhibit:
                diag._write_lock(lock_file, {
                    "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                    "reason": "ku5p_reset_unreaped_control_child",
                })
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=f"ku5p_dp_reset_failed:{ku5p_reset.get('error')}",
                restart_inhibited=inhibit,
                extra={"n_ch": n_ch, "baseline": baseline, "ku5p_reset": ku5p_reset},
            )

        # Keep ramp and supervisor handoff in one stop-protected region.
        board_modified = False
        prep: Dict[str, Any] = {}
        stage = "prepare"
        exc_detail: Optional[str] = None
        manual_sig: Optional[str] = None
        slice_dir: Optional[Path] = None
        try:
            if manual_stop_event.is_set():
                raise ManualStopInterrupt(str(sig_state["sig_name"]))
            board_modified = True  # A prepare call can fail after issuing a write.
            prep = adapter.prepare_rf0(epoch)
            board_modified = bool(prep.get("modified", False))
            phase_timestamps["prepare_end_utc"] = diag.utc_now()
            if prep.get("ok"):
                stage = "capture"
                eff_verifier_extra_args = list(verifier_extra_args) if verifier_extra_args else []
                planned_slices = build_a3_slice_ranges(
                    expected_frames=expected_frames,
                    n_ch=n_ch,
                    slice_sec=slice_sec,
                    start_sample_idx=expected_start_sample_idx,
                )
                cap_out_dir = Path(capture_stage_info["stage_dir"]) if capture_stage_info["enabled"] else out_dir
                if planned_slices:
                    slice_dir = cap_out_dir / "slices"
                    slice_dir.mkdir(parents=True, exist_ok=True)
                    ranges_spec = ",".join(f"{nm}:{s0}:{s1}" for nm, s0, s1 in planned_slices)
                    eff_verifier_extra_args.extend([
                        "--slice-dir", str(slice_dir),
                        "--slice-ranges", ranges_spec,
                        "--slice-no-hash",
                    ])
                reader_cmd_prefix = _build_cmd_prefix(reader_cpus, numa_node)
                verifier_cmd_prefix = _build_cmd_prefix(verifier_cpus, numa_node)
                phase_timestamps["capture_start_utc"] = diag.utc_now()
                sig_state["in_supervisor"] = True
                if manual_stop_event.is_set():
                    raise ManualStopInterrupt(str(sig_state["sig_name"]))
                sup = run_supervised_capture(
                    tag=tag,
                    out_dir=cap_out_dir,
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
                    monitor_max_stale_s=(
                        monitor_max_stale_s
                        if monitor_max_stale_s is not None
                        else (FORMAL_A3_MONITOR_MAX_STALE_S if formal_a3 else None)
                    ),
                    manual_stop_event=manual_stop_event,
                    manual_stop_reason_fn=lambda: sig_state.get("sig_name"),
                    reader_cmd_prefix=reader_cmd_prefix or None,
                    verifier_cmd_prefix=verifier_cmd_prefix or None,
                    reader_extra_args=list(reader_extra_args) if reader_extra_args else None,
                    verifier_extra_args=eff_verifier_extra_args or None,
                    min_duration_s=min_duration_s,
                    max_duration_s=max_duration_s,
                    min_rate_pps=min_rate_pps,
                    max_rate_pps=max_rate_pps,
                    expected_start_sample_idx=expected_start_sample_idx,
                    expected_end_sample_idx=expected_end_sample_idx,
                    expected_rf_signatures=expected_rf_signatures,
                )
        except BaseException as exc:
            if isinstance(exc, ManualStopInterrupt):
                manual_sig = exc.sig_name
            elif isinstance(exc, KeyboardInterrupt):
                manual_sig = sig_state["sig_name"] or "SIGINT"
            exc_detail = f"{type(exc).__name__}:{exc}"
            if stage == "prepare":
                prep = {"ok": False, "modified": board_modified, "error": f"exception:{exc_detail}"}
        finally:
            sig_state["in_cleanup"] = True
            sig_state["in_supervisor"] = False

        if exc_detail is not None or not prep.get("ok"):
            cleanup_reason = f"{stage}_exception_cleanup" if stage == "capture" else "prep_failed_cleanup"
            if manual_sig is not None:
                cleanup_reason = f"manual_stop_{manual_sig}_during_{stage}"
                reason = cleanup_reason
            elif stage == "capture":
                reason = f"supervised_capture_exception:{exc_detail}"
            elif exc_detail is not None:
                reason = f"prepare_channels_exception:{exc_detail}"
            else:
                reason = f"prepare_channels_failed:{prep.get('error')}"

            cleanup_recs: List[Dict[str, Any]] = []
            cleanup_ok = True
            if board_modified:
                cleanup_ok, rec = diag._run_bounded_cleanup_stop(
                    controller=controller, epoch=epoch, reason=cleanup_reason,
                    timeout_s=eff_stop_cb_timeout,
                )
                cleanup_recs.append(rec)
            unreaped = adapter.has_unreaped_control_child()
            inhibit = (not cleanup_ok) or unreaped
            if inhibit:
                diag._write_lock(lock_file, {
                    "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                    "reason": f"{cleanup_reason}_stop_unconfirmed",
                })
                if capture_stage_info.get("enabled"):
                    capture_stage_info["preserve_stage_dir"] = True
                    capture_stage_info["preserved_on_unconfirmed_stop"] = True
                    capture_stage_info["recovery_note"] = (
                        f"Safe stop or control reaping unconfirmed; restart locked and "
                        f"staged evidence preserved at {capture_stage_info.get('stage_dir')}"
                    )
            else:
                _flush_capture_stage(capture_stage_info, out_dir, tag, sup=None)
            return diag._write_rejected_summary(
                tag=tag, out_dir=out_dir, epoch=epoch, duration_s=duration_s,
                expected_frames=expected_frames, reason=reason, restart_inhibited=inhibit,
                safe_stop_executed=cleanup_ok, safe_stop_records=cleanup_recs,
                extra={
                    "n_ch": n_ch,
                    "prep": prep,
                    "manual_stop_signal": manual_sig,
                    "manual_stop_phase": stage if manual_sig is not None else None,
                    "has_unreaped_control_child": unreaped,
                    "capture_staging": capture_stage_info,
                },
            )
        phase_timestamps["capture_end_utc"] = diag.utc_now()

        # Unwind if supervisor aborted before stream_entered (e.g., READY invalid)
        # MUST run BEFORE moving any staged large files!
        all_stop_recs = list(sup.get("safe_stop_records", []))
        checks = dict(sup.get("checks", {}))
        if board_modified and not sup.get("stream_entered", False) and not checks.get("safe_stop_executed", False):
            c_ok, c_rec = diag._run_bounded_cleanup_stop(
                controller=controller, epoch=epoch, reason="pre_stream_abort_cleanup",
                timeout_s=eff_stop_cb_timeout,
            )
            all_stop_recs.append(c_rec)
            checks["safe_stop_executed"] = c_ok

        # Confirm safe stop readback & child process reaping BEFORE flushing staged files.
        dac_ctrl_zeroed = True
        if physical_dac_banks == 8:
            if not all_stop_recs:
                dac_ctrl_zeroed = False
            for srec in all_stop_recs:
                rb_obj = srec.get("readback") if isinstance(srec.get("readback"), dict) else srec
                if not isinstance(rb_obj, dict):
                    dac_ctrl_zeroed = False
                    continue
                err_s = str(rb_obj.get("error") or "")
                dac_rb = rb_obj.get("dac_ctrl_readback")
                if "stop_dac_ctrl_not_zero" in err_s or "stop_cmd_failed" in err_s:
                    dac_ctrl_zeroed = False
                elif dac_rb is None:
                    dac_ctrl_zeroed = False
                else:
                    try:
                        if (int(str(dac_rb), 16) & 0xFFFF) != 0:
                            dac_ctrl_zeroed = False
                    except ValueError:
                        dac_ctrl_zeroed = False
        reader_still_alive_pre = bool((sup.get("reader_term") or {}).get("still_alive"))
        verifier_still_alive_pre = bool((sup.get("verifier_term") or {}).get("still_alive"))
        unreaped_pre = (
            adapter.has_unreaped_control_child()
            or reader_still_alive_pre
            or verifier_still_alive_pre
            or bool(sup.get("unreaped_processes"))
        )
        stop_recs_confirmed = bool(all_stop_recs) and all(
            isinstance(sr, dict)
            and (sr.get("ok") is not False)
            and isinstance((sr.get("readback") if isinstance(sr.get("readback"), dict) else sr).get("ctrl_readback"), str)
            and not (sr.get("readback") if isinstance(sr.get("readback"), dict) else sr).get("error")
            for sr in all_stop_recs
        )
        stop_confirmed_ok = (checks.get("safe_stop_confirmed") is True) if ("safe_stop_confirmed" in checks) else stop_recs_confirmed
        stop_ctrl_idle_ok = (checks.get("stop_ctrl_idle") is True) if ("stop_ctrl_idle" in checks) else stop_recs_confirmed
        stop_and_reap_confirmed = bool(
            checks.get("safe_stop_executed")
            and stop_confirmed_ok
            and stop_ctrl_idle_ok
            and dac_ctrl_zeroed
            and (not unreaped_pre)
            and (not bool(sup.get("restart_inhibited", False)))
        )
        if capture_stage_info.get("enabled"):
            if stop_and_reap_confirmed:
                _flush_capture_stage(capture_stage_info, out_dir, tag, sup=sup)
                if planned_slices and not capture_stage_info.get("move_errors"):
                    slice_dir = out_dir / "slices"
            else:
                diag._write_lock(lock_file, {
                    "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                    "n_ch": n_ch, "reason": "stop_or_reap_unconfirmed_before_stage_flush",
                    "reader_still_alive": reader_still_alive_pre,
                    "verifier_still_alive": verifier_still_alive_pre,
                })
                capture_stage_info["preserve_stage_dir"] = True
                capture_stage_info["preserved_on_unconfirmed_stop"] = True
                capture_stage_info["recovery_note"] = (
                    f"Safe stop or child reaping unconfirmed; restart locked first and "
                    f"staged files preserved at {capture_stage_info.get('stage_dir')}"
                )

        # Gate 8: Post-run KU5P snapshot + same-window conservation + host doctor check
        eff_require_ku5p = True if formal_a3 else ((not dry_run) if require_ku5p_check is None else bool(require_ku5p_check))
        ver_sum_pre = sup.get("verifier_summary") or {}
        fg_pre = ver_sum_pre.get("frames_good")
        rdr_stats = ((sup.get("reader_parsed") or {}).get("stats") or {})
        xdma_frames_pre: Optional[int] = None
        if rdr_stats.get("good") is not None:
            try:
                xdma_frames_pre = int(rdr_stats["good"])
            except (TypeError, ValueError):
                pass
        elif rdr_stats.get("bytes_written") is not None:
            try:
                xdma_frames_pre = int(rdr_stats["bytes_written"]) // diag.FIXED_FRAME_BYTES
            except (TypeError, ValueError):
                pass
        elif (not formal_a3) and isinstance(fg_pre, int) and (sup.get("reader_term") or {}).get("returncode") == 0:
            xdma_frames_pre = fg_pre

        t510_tx_delta: Optional[int] = None
        t510_drop_delta: Optional[int] = None
        ref_regs = getattr(adapter, "pre_start_regs", None) or adapter.baseline_regs
        if 0x20 in ref_regs and 0x20 in adapter.stop_regs:
            t510_tx_delta = adapter.stop_regs[0x20] - ref_regs[0x20]
        if 0x24 in ref_regs and 0x24 in adapter.stop_regs:
            t510_drop_delta = adapter.stop_regs[0x24] - ref_regs[0x24]
        checks["stop_dac_ctrl_zeroed"] = dac_ctrl_zeroed
        stop_elapsed_val = sup.get("stop_elapsed_s")
        if stop_elapsed_val is None and all_stop_recs:
            rec_elapsed = [
                float(r["elapsed_s"]) if isinstance(r.get("elapsed_s"), (int, float))
                else float(r["elapsed_ms"]) / 1000.0
                for r in all_stop_recs
                if isinstance(r, dict) and (
                    isinstance(r.get("elapsed_s"), (int, float))
                    or isinstance(r.get("elapsed_ms"), (int, float))
                )
            ]
            if rec_elapsed:
                stop_elapsed_val = round(sum(rec_elapsed), 6)
        stop_elapsed_valid = isinstance(stop_elapsed_val, (int, float)) and float(stop_elapsed_val) >= 0.0
        boundaries_ok = (
            isinstance(xdma_frames_pre, int)
            and isinstance(fg_pre, int)
            and (sup.get("reader_term") or {}).get("returncode") == 0
            and (sup.get("verifier_term") or {}).get("returncode") == 0
            and isinstance(t510_tx_delta, int)
            and isinstance(t510_drop_delta, int)
            and stop_elapsed_valid
            and ((not formal_a3) or (expected_start_sample_idx is not None and expected_end_sample_idx is not None))
        )
        # The bounded producer has finished before the reader can receive its
        # last frame. Its programmed limit and the final source snapshot must
        # still agree after stop, independently of the host frame counters.
        bounded_source = (
            (formal_a3 and ref_regs.get(0x0C) in T510_VERSIONS_WINDOW)
            or (enforce_source_window and expected_end_sample_idx is not None)
        )
        if bounded_source:
            expected_limit = 0x80000000 | expected_end_sample_idx
            checks["source_window_verified"] = (
                ref_regs.get(0x0C) in T510_VERSIONS_WINDOW
                and adapter.stop_regs.get(T510_REG_WINDOW_LIMIT) == expected_limit
                and t510_tx_delta == expected_frames
                and t510_drop_delta == 0
                and t510_tx_delta == adapter.stop_regs.get(0x2C, -1) - ref_regs.get(0x2C, -2)
            )
            boundaries_ok &= checks["source_window_verified"]

        stop_drain_ok = bool(
            checks.get("safe_stop_executed")
            and stop_confirmed_ok
            and stop_ctrl_idle_ok
            and dac_ctrl_zeroed
            and (not reader_still_alive_pre)
            and (not verifier_still_alive_pre)
            and (not adapter.has_unreaped_control_child())
            and boundaries_ok
        )

        pre_stop_regs = dict(getattr(adapter, "pre_stop_regs", {}) or {})
        pre_stop_ctrl = pre_stop_regs.get(0x00)
        pre_stop_epoch = ((pre_stop_ctrl >> 16) & 0xFFFF) if isinstance(pre_stop_ctrl, int) else None
        pre_stop_tx_en = bool(isinstance(pre_stop_ctrl, int) and (pre_stop_ctrl & 0x08))
        pre_stop_dac_en = bool(isinstance(pre_stop_ctrl, int) and (pre_stop_ctrl & 0x01))
        pre_stop_ch_mask = ((pre_stop_ctrl >> 8) & 0xFF) if isinstance(pre_stop_ctrl, int) else None
        expected_pre_ch_mask = ch_mask & 0xFF
        pre_stop_running = bool(
            isinstance(pre_stop_ctrl, int)
            and pre_stop_tx_en
            and pre_stop_dac_en
            and (pre_stop_ch_mask == expected_pre_ch_mask)
        )
        _raw_pre_err = getattr(adapter, "pre_stop_error", None)
        pre_stop_boundary_error: Optional[str] = _raw_pre_err if isinstance(_raw_pre_err, str) else None
        pre_stop_t510_tx: Optional[int] = None
        pre_stop_tx_source = "missing"
        if 0x20 in ref_regs and 0x20 in pre_stop_regs:
            if pre_stop_ctrl is None or pre_stop_epoch != (epoch & 0xFFFF) or not pre_stop_running:
                pre_stop_boundary_error = (
                    f"pre_stop_epoch_or_state_mismatch:got_epoch={pre_stop_epoch}"
                    f":exp_epoch={epoch & 0xFFFF}:running={pre_stop_running}"
                    f":ctrl={f'0x{pre_stop_ctrl:08x}' if isinstance(pre_stop_ctrl, int) else None}"
                )
                pre_stop_tx_source = "invalid_epoch_or_state"
            elif pre_stop_regs[0x20] < ref_regs[0x20]:
                pre_stop_boundary_error = f"pre_stop_tx_underflow:{pre_stop_regs[0x20]}<{ref_regs[0x20]}"
                pre_stop_tx_source = "invalid_counter"
            else:
                pre_stop_t510_tx = pre_stop_regs[0x20] - ref_regs[0x20]
                pre_stop_tx_source = "xsdb_pre_stop_regs"
        elif isinstance(sup.get("pre_stop_t510_tx_packets"), int):
            pre_stop_t510_tx = int(sup["pre_stop_t510_tx_packets"])
            pre_stop_tx_source = "supervisor_cutoff"
        elif isinstance(sup.get("science_window_cutoff"), dict) and isinstance(sup["science_window_cutoff"].get("pre_stop_t510_tx_packets"), int):
            pre_stop_t510_tx = int(sup["science_window_cutoff"]["pre_stop_t510_tx_packets"])
            pre_stop_tx_source = "supervisor_cutoff"

        post_stop_tail_tx: Optional[int] = None
        if isinstance(pre_stop_t510_tx, int) and isinstance(t510_tx_delta, int) and t510_tx_delta >= pre_stop_t510_tx:
            post_stop_tail_tx = t510_tx_delta - pre_stop_t510_tx

        ver_first_sidx = ver_sum_pre.get("first_sample_idx") if isinstance(ver_sum_pre, dict) else None
        ver_last_sidx = ver_sum_pre.get("last_sample_idx") if isinstance(ver_sum_pre, dict) else None
        sample_bounds_ok = True
        if formal_a3:
            if expected_start_sample_idx is None or expected_end_sample_idx is None or expected_end_sample_idx >= (1 << 31):
                sample_bounds_ok = False
            if ver_first_sidx is None or ver_first_sidx != expected_start_sample_idx:
                sample_bounds_ok = False
            if ver_last_sidx is None or ver_last_sidx != expected_end_sample_idx:
                sample_bounds_ok = False

        split_window_boundary_ok = bool(
            stop_drain_ok
            and sample_bounds_ok
            and isinstance(fg_pre, int)
            and fg_pre == expected_frames
            and isinstance(xdma_frames_pre, int)
            and xdma_frames_pre == fg_pre
            and isinstance(pre_stop_t510_tx, int)
            and pre_stop_t510_tx == fg_pre
            and isinstance(post_stop_tail_tx, int)
            and post_stop_tail_tx >= 0
        )

        eff_tail_drops = allow_tail_drops
        if auto_tail_drops and split_window_boundary_ok and isinstance(post_stop_tail_tx, int):
            eff_tail_drops = max(eff_tail_drops, post_stop_tail_tx)
        drain_polls: List[Dict[str, Any]] = []
        drain_stabilized = False
        if not dry_run or eff_require_ku5p:
            drain_deadline = time.monotonic() + max(0.0, float(drain_poll_timeout_s))
            prev_sig: Optional[Tuple[Any, Any, Any, Any]] = None
            prev_window: Optional[int] = None
            prev_seen_at = 0.0
            poll_idx = 0
            ku5p_after = {"ok": False, "error": "ku5p_drain_deadline"}
            while time.monotonic() < drain_deadline:
                poll_idx += 1
                ku5p_after = adapter.read_ku5p_after(
                    ku5p_check_py=ku5p_check_py,
                    require_checker=eff_require_ku5p,
                    frames_good=fg_pre if isinstance(fg_pre, int) else None,
                    expected_frames=expected_frames,
                    t510_tx_packets=t510_tx_delta,
                    t510_fifo_drops=t510_drop_delta,
                    xdma_frames=xdma_frames_pre,
                    formal_a3=formal_a3,
                    stop_drain_verified=stop_drain_ok,
                    allow_tail_frames=allow_tail_frames,
                    allow_tail_drops=eff_tail_drops,
                    max_inflight_residual=max_inflight_residual,
                    expected_rf_mask=(0x00FF if (formal_a3 and n_ch == 8) else None),
                    deadline=drain_deadline,
                )
                _kobj = (ku5p_after.get("ku5p") or {}) if isinstance(ku5p_after, dict) else {}
                _cobj = (ku5p_after.get("conservation") or (_kobj.get("_conservation") if isinstance(_kobj, dict) else None) or {}) if isinstance(ku5p_after, dict) else {}
                _res = _cobj.get("bridge_inflight_residual") if isinstance(_cobj, dict) else None
                _bin = _kobj.get("bridge_in") if isinstance(_kobj, dict) else None
                _bout = _kobj.get("bridge_out") if isinstance(_kobj, dict) else None
                _bdrop = _kobj.get("bridge_drop") if isinstance(_kobj, dict) else None
                polled_at = time.monotonic()
                status_word = _kobj.get("status")
                window_id = ((status_word >> 4) & 0xFF) if isinstance(status_word, int) else None
                drain_polls.append({
                    "poll_idx": poll_idx,
                    "t_mono_s": round(polled_at, 4),
                    "window_id": window_id,
                    "ok": bool(ku5p_after.get("ok")),
                    "bridge_in": _bin,
                    "bridge_out": _bout,
                    "bridge_drop": _bdrop,
                    "bridge_inflight_residual": _res,
                    "error": ku5p_after.get("error"),
                })
                if polled_at >= drain_deadline:
                    ku5p_after = {**ku5p_after, "ok": False, "error": "ku5p_drain_deadline"}
                    break
                cur_sig = (_bin, _bout, _bdrop, _res)
                if ku5p_after.get("ok") and _res == 0:
                    if window_id is None:
                        break
                    if prev_sig == cur_sig:
                        if window_id != prev_window and polled_at - prev_seen_at >= KU5P_WINDOW_PERIOD_S:
                            drain_stabilized = True
                            break
                    else:
                        prev_sig, prev_window, prev_seen_at = cur_sig, window_id, polled_at
                else:
                    err_txt = str(ku5p_after.get("error") or "")
                    drain_errors = err_txt.removeprefix("ku5p_counter_check_failed:").split(",")
                    transient_residual = (
                        isinstance(_res, int) and _res > 0
                        and all(reason.startswith("bridge_conservation_mismatch:")
                                for reason in drain_errors)
                    )
                    delayed_ingress = (
                        isinstance(t510_tx_delta, int)
                        and isinstance(_bin, int)
                        and _bin == _kobj.get("udp_rx_ok")
                        and _bin < t510_tx_delta and isinstance(_res, int) and _res >= 0
                        and all(reason.startswith(("t510_vs_udp_mismatch:", "bridge_conservation_mismatch:",
                                                   "bridge_out="))
                                for reason in drain_errors)
                    )
                    if not (transient_residual or delayed_ingress):
                        break
                    prev_sig, prev_window = None, None
                wait_s = max(KU5P_WINDOW_PERIOD_S, float(drain_poll_interval_s))
                time.sleep(min(wait_s, max(0.0, drain_deadline - time.monotonic())))
        else:
            ku5p_after = {"ok": True, "skipped": True}
            drain_stabilized = True
        post_doctor = run_host_doctor_check() if not dry_run else {"ok": True, "skipped": True}
        host_after = capture_host_snapshot() if not dry_run else {"skipped": True}
        phase_timestamps["post_check_end_utc"] = diag.utc_now()

        reader_still_alive = bool((sup.get("reader_term") or {}).get("still_alive"))
        verifier_still_alive = bool((sup.get("verifier_term") or {}).get("still_alive"))
        unreaped = (
            adapter.has_unreaped_control_child()
            or reader_still_alive
            or verifier_still_alive
            or bool(sup.get("unreaped_processes"))
        )
        restart_inhibited = (
            bool(sup.get("restart_inhibited", False))
            or (not checks.get("safe_stop_executed", False))
            or (not dac_ctrl_zeroed)
            or unreaped
            or (not post_doctor["ok"])
        )
        if restart_inhibited:
            diag._write_lock(lock_file, {
                "locked_at_utc": diag.utc_now(), "tag": tag, "epoch": epoch,
                "n_ch": n_ch, "reason": "stop_or_reap_or_post_doctor_unconfirmed",
                "reader_still_alive": reader_still_alive,
                "verifier_still_alive": verifier_still_alive,
            })

        checks["no_unreaped_child"] = not unreaped
        checks["not_restart_inhibited"] = not restart_inhibited
        checks["post_doctor_idle"] = bool(post_doctor["ok"])
        checks["ku5p_after_ok"] = bool(ku5p_after.get("ok", True))
        checks["stop_source_confirmed"] = bool(
            checks.get("safe_stop_executed") and stop_confirmed_ok and stop_ctrl_idle_ok and dac_ctrl_zeroed
        )
        _ku_pre = (ku5p_after.get("ku5p") or {}) if isinstance(ku5p_after, dict) else {}
        _cons_pre = (ku5p_after.get("conservation") or (_ku_pre.get("_conservation") if isinstance(_ku_pre, dict) else None) or {}) if isinstance(ku5p_after, dict) else {}
        _ku_drain_ok = bool(ku5p_after.get("ok")) and (_cons_pre.get("bridge_inflight_residual") == 0) and drain_stabilized
        stop_drain_post_ku5p_ok = bool(stop_drain_ok and _ku_drain_ok) if (eff_require_ku5p or formal_a3) else stop_drain_ok
        if eff_require_ku5p or formal_a3:
            checks["stop_drain_verified"] = stop_drain_post_ku5p_ok
        tel_errs_post = getattr(adapter, "telemetry_errors", None)
        checks["telemetry_ok"] = not (isinstance(tel_errs_post, list) and bool(tel_errs_post))
        stop_fault_errs: List[str] = []
        stop_sysmon_errs: List[str] = []
        for srec in all_stop_recs:
            rb_obj = srec.get("readback") if isinstance(srec.get("readback"), dict) else srec
            if isinstance(rb_obj, dict):
                if rb_obj.get("fault_error"):
                    stop_fault_errs.append(str(rb_obj["fault_error"]))
                if rb_obj.get("sysmon_error"):
                    stop_sysmon_errs.append(str(rb_obj["sysmon_error"]))
        if (getattr(adapter, "expected_version", None) in T510_VERSIONS_LINK_FAULT
                or getattr(adapter, "stop_regs", {}).get(0x0C) in T510_VERSIONS_LINK_FAULT):
            sregs = getattr(adapter, "stop_regs", {}) or {}
            if T510_REG_LINK_FAULT_STAT not in sregs or T510_REG_FAULT_FIRST_SIDX not in sregs:
                stop_fault_errs.append("missing_stop_8t8r_fault_registers")
            else:
                lfs = sregs[T510_REG_LINK_FAULT_STAT]
                base_lfs = ref_regs.get(T510_REG_LINK_FAULT_STAT, 0)
                base_cnt = (base_lfs >> 16) & 0xFFFF
                cur_cnt = (lfs >> 16) & 0xFFFF
                new_cnt = (cur_cnt - base_cnt) if cur_cnt >= base_cnt else cur_cnt
                if (lfs & 0x1) or (lfs & 0x2) or new_cnt > 0:
                    stop_fault_errs.append(f"stop_latched_fault:0x{lfs:08x}:new_cnt={new_cnt}")
        src_cnt_errs = list(getattr(adapter, "source_counter_errors", []) or [])
        checks["source_counters_ok"] = not bool(src_cnt_errs)
        checks["t510_fault_regs_ok"] = not bool(stop_fault_errs)
        checks["sysmon_ok"] = not bool(stop_sysmon_errs)
        if formal_a3:
            per_ch_sig = (ver_sum_pre.get("rf_signature_per_ch") or {}) if isinstance(ver_sum_pre, dict) else {}
            exp_per_ch_frames = expected_frames // n_ch
            sig_all_ok = (
                isinstance(ver_sum_pre, dict)
                and isinstance(per_ch_sig, dict)
                and len(per_ch_sig) == n_ch
                and all(
                    str(c) in per_ch_sig
                    and per_ch_sig[str(c)].get("checked") == exp_per_ch_frames
                    and per_ch_sig[str(c)].get("failures") == 0
                    for c in range(n_ch)
                )
            )
            checks["formal_a3_rf_signatures_ok"] = sig_all_ok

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

        # Separate uncovered early-abort duration from source-to-host loss & post-stop tail drops
        ver_sum = sup.get("verifier_summary") or {}
        frames_good = ver_sum.get("frames_good")
        early_abort = bool(sup.get("abort_reasons")) or (isinstance(frames_good, int) and frames_good < expected_frames)
        source_tx_pkts = t510_tx_delta
        if early_abort:
            covered_ref = source_tx_pkts if isinstance(source_tx_pkts, int) else (frames_good if isinstance(frames_good, int) else 0)
            uncovered_frames = max(0, expected_frames - covered_ref)
        else:
            uncovered_frames = 0
        uncovered_duration_s = round(uncovered_frames / float(n_ch * 10000.0), 4)
        if early_abort and isinstance(frames_good, int):
            covered_window = source_tx_pkts if isinstance(source_tx_pkts, int) else frames_good
            in_window_missing = max(0, covered_window - frames_good)
        else:
            in_window_missing = max(0, expected_frames - frames_good) if isinstance(frames_good, int) else None
        ku_obj = (ku5p_after.get("ku5p") or {}) if isinstance(ku5p_after, dict) else {}
        br_dropped = (ku_obj.get("bridge_drop") if ku_obj.get("bridge_drop") is not None else ku_obj.get("bridge_dropped")) if isinstance(ku_obj, dict) else None
        fcs_udp_err = ku_obj.get("fcs_and_udp_errors") if isinstance(ku_obj, dict) else None
        reader_parsed_obj = sup.get("reader_parsed") if isinstance(sup.get("reader_parsed"), dict) else {}
        host_stall_cls = sup.get("host_stall_classification") or reader_parsed_obj.get("host_stall_classification")
        if not isinstance(host_stall_cls, dict):
            from af_dma_supervisor import classify_reader_host_stalls
            host_stall_cls = classify_reader_host_stalls(reader_parsed_obj)
        reader_seq_gap_missing = int(host_stall_cls.get("seq_gap_missing_total") or 0)
        if reader_seq_gap_missing > 0:
            confirmed_mid_capture_drops: Optional[int] = (
                min(in_window_missing, reader_seq_gap_missing)
                if isinstance(in_window_missing, int)
                else reader_seq_gap_missing
            )
        elif isinstance(fcs_udp_err, int) and fcs_udp_err > 0:
            confirmed_mid_capture_drops = (
                min(in_window_missing, fcs_udp_err)
                if isinstance(in_window_missing, int)
                else fcs_udp_err
            )
        else:
            confirmed_mid_capture_drops = 0

        zero_tail_lossless_ok = (
            (not early_abort)
            and (br_dropped == 0)
            and (in_window_missing == 0)
            and (confirmed_mid_capture_drops == 0)
        )
        if zero_tail_lossless_ok:
            tail_drop_attribution_status = "verified_zero"
            verified_post_stop_tail_drops: Optional[int] = 0
            tail_drops: Optional[int] = 0
            unattributable_drops: Optional[int] = 0
        elif split_window_boundary_ok and isinstance(post_stop_tail_tx, int) and post_stop_tail_tx >= 0:
            if (
                isinstance(br_dropped, int)
                and br_dropped <= post_stop_tail_tx
                and confirmed_mid_capture_drops == 0
                and (in_window_missing is None or in_window_missing <= post_stop_tail_tx)
            ):
                tail_drop_attribution_status = "verified_split_boundary"
                verified_post_stop_tail_drops = br_dropped
                tail_drops = br_dropped
                unattributable_drops = 0
            else:
                tail_drop_attribution_status = "partial_unattributable"
                verified_post_stop_tail_drops = min(br_dropped, post_stop_tail_tx) if isinstance(br_dropped, int) else None
                tail_drops = None
                if isinstance(in_window_missing, int):
                    unattributable_drops = max(
                        0,
                        in_window_missing - (confirmed_mid_capture_drops or 0) - (verified_post_stop_tail_drops or 0),
                    )
                else:
                    unattributable_drops = None
        else:
            tail_drop_attribution_status = "unknown"
            verified_post_stop_tail_drops = None
            tail_drops = None
            if isinstance(in_window_missing, int) and isinstance(br_dropped, int):
                unattributable_drops = max(0, max(in_window_missing, br_dropped) - (confirmed_mid_capture_drops or 0))
            elif isinstance(in_window_missing, int):
                unattributable_drops = max(0, in_window_missing - (confirmed_mid_capture_drops or 0))
            elif isinstance(br_dropped, int):
                unattributable_drops = max(0, br_dropped - (confirmed_mid_capture_drops or 0))
            else:
                unattributable_drops = None

        source_fifo_drops = t510_drop_delta if isinstance(t510_drop_delta, int) else None
        generated_but_lost_frames = (
            (source_fifo_drops + in_window_missing)
            if (isinstance(source_fifo_drops, int) and isinstance(in_window_missing, int))
            else None
        )
        sent_packet_uncovered_frames = uncovered_frames
        start_sidx_ref = expected_start_sample_idx if isinstance(expected_start_sample_idx, int) else 0
        if early_abort and isinstance(ver_last_sidx, int) and ver_last_sidx >= start_sidx_ref:
            generated_frames_by_sample_idx = (ver_last_sidx - start_sidx_ref + 1) * n_ch
            sample_based_uncovered_frames: Optional[int] = max(0, expected_frames - generated_frames_by_sample_idx)
        elif not early_abort:
            sample_based_uncovered_frames = 0
        else:
            sample_based_uncovered_frames = None
        total_missing_from_expected_frames = (
            max(0, expected_frames - frames_good) if isinstance(frames_good, int) else None
        )
        source_drop_accounting_balanced: Optional[bool] = (
            (generated_but_lost_frames + sample_based_uncovered_frames == total_missing_from_expected_frames)
            if (
                isinstance(generated_but_lost_frames, int)
                and isinstance(sample_based_uncovered_frames, int)
                and isinstance(total_missing_from_expected_frames, int)
            )
            else None
        )

        window_vs_tail_drops = {
            "expected_frames": expected_frames,
            "frames_good": frames_good,
            "early_abort": early_abort,
            "source_tx_packets": source_tx_pkts,
            "source_fifo_drops": source_fifo_drops,
            "generated_but_lost_frames": generated_but_lost_frames,
            "uncovered_frames": uncovered_frames,
            "early_stop_uncovered_frames": uncovered_frames,
            "sent_packet_uncovered_frames": sent_packet_uncovered_frames,
            "sample_based_uncovered_frames": sample_based_uncovered_frames,
            "total_missing_from_expected_frames": total_missing_from_expected_frames,
            "source_drop_accounting_balanced": source_drop_accounting_balanced,
            "source_drop_accounting_note": (
                "sent_packet_uncovered_frames (= expected_frames - source_tx_packets) already includes "
                "source_fifo_drops; reconcile total_missing_from_expected_frames as "
                "generated_but_lost_frames (= source_fifo_drops + in_window_missing_frames) + "
                "sample_based_uncovered_frames (from last_sample_idx) without double-counting source_fifo_drops."
            ),
            "uncovered_duration_s": uncovered_duration_s,
            "in_window_missing_frames": in_window_missing,
            "ku5p_bridge_dropped_total": br_dropped,
            "ku5p_fcs_and_udp_errors": fcs_udp_err,
            "confirmed_mid_capture_drops": confirmed_mid_capture_drops,
            "unattributable_drops": unattributable_drops,
            "tail_drop_attribution_status": tail_drop_attribution_status,
            "verified_post_stop_tail_drops": verified_post_stop_tail_drops,
            "estimated_post_stop_tail_drops": tail_drops,
        }
        cons_obj = (ku5p_after.get("conservation") or (ku_obj.get("_conservation") if isinstance(ku_obj, dict) else None) or {})
        reconciliation_evidence = {
            "science_window_cutoff": {
                "epoch": epoch,
                "expected_frames": expected_frames,
                "expected_start_sample_idx": expected_start_sample_idx,
                "expected_end_sample_idx": expected_end_sample_idx,
                "verifier_first_sample_idx": ver_first_sidx,
                "verifier_last_sample_idx": ver_last_sidx,
                "sample_bounds_ok": sample_bounds_ok,
                "frames_good": frames_good,
                "xdma_frames": xdma_frames_pre,
                "pre_start_t510_tx_packets_raw": ref_regs.get(0x20),
                "pre_stop_t510_tx_packets_raw": pre_stop_regs.get(0x20),
                "stop_t510_tx_packets_raw": adapter.stop_regs.get(0x20),
                "pre_stop_t510_tx_packets": pre_stop_t510_tx,
                "pre_stop_tx_source": pre_stop_tx_source,
                "pre_stop_epoch": pre_stop_epoch,
                "pre_stop_ctrl": f"0x{pre_stop_ctrl:08x}" if isinstance(pre_stop_ctrl, int) else None,
                "pre_stop_tx_en": pre_stop_tx_en,
                "pre_stop_dac_en": pre_stop_dac_en,
                "pre_stop_ch_mask": pre_stop_ch_mask,
                "pre_stop_running": pre_stop_running,
                "pre_stop_boundary_error": pre_stop_boundary_error,
                "pre_stop_regs": {f"0x{k:02x}": f"0x{v:08x}" for k, v in sorted(pre_stop_regs.items())},
                "split_window_boundary_verified": split_window_boundary_ok,
                "post_stop_tail_tx_packets": post_stop_tail_tx,
                "zero_tail_lossless_conservation_evidence": {
                    "used": bool((not split_window_boundary_ok) and bool(ku5p_after.get("ok")) and (br_dropped == 0) and (cons_obj.get("bridge_inflight_residual") == 0)),
                    "t510_tx_packets": t510_tx_delta,
                    "frames_good": frames_good,
                    "xdma_frames": xdma_frames_pre,
                    "ku5p_bridge_in": ku_obj.get("bridge_in") if isinstance(ku_obj, dict) else None,
                    "ku5p_bridge_out": ku_obj.get("bridge_out") if isinstance(ku_obj, dict) else None,
                    "ku5p_bridge_drop": br_dropped,
                    "bridge_inflight_residual": cons_obj.get("bridge_inflight_residual"),
                    "stop_source_confirmed": bool(checks.get("stop_source_confirmed")),
                    "stop_drain_verified": stop_drain_post_ku5p_ok,
                },
            },
            "stop_source_evidence": {
                "safe_stop_executed": bool(checks.get("safe_stop_executed")),
                "safe_stop_confirmed": bool(checks.get("safe_stop_confirmed", True)),
                "stop_ctrl_idle": bool(checks.get("stop_ctrl_idle", True)),
                "stop_dac_ctrl_zeroed": dac_ctrl_zeroed,
                "stop_actions": getattr(adapter, "stop_action_records", None) if isinstance(getattr(adapter, "stop_action_records", None), dict) else None,
                "t510_tx_packets": t510_tx_delta,
                "t510_fifo_drops": t510_drop_delta,
                "stop_elapsed_s": stop_elapsed_val,
                "stop_regs": {f"0x{k:02x}": f"0x{v:08x}" for k, v in sorted(adapter.stop_regs.items())},
                "t510_rx_diag": decode_t510_rx_diag(adapter.stop_regs),
            },
            "drain_evidence": {
                "stop_drain_verified": stop_drain_post_ku5p_ok,
                "science_window_last_sample_idx": ver_last_sidx,
                "ku5p_drain_conserved": bool(ku5p_after.get("ok")) and (cons_obj.get("bridge_inflight_residual") == 0),
                "drain_stabilized": drain_stabilized,
                "drain_poll_count": len(drain_polls),
                "drain_polls": drain_polls,
                "boundaries_ok": boundaries_ok,
                "reader_still_alive": reader_still_alive_pre,
                "verifier_still_alive": verifier_still_alive_pre,
                "unreaped_control_child": bool(adapter.has_unreaped_control_child()),
                "stop_elapsed_s": stop_elapsed_val,
                "xdma_frames": xdma_frames_pre,
                "verifier_frames_good": frames_good,
            },
            "residual_evidence": {
                "ku5p_bridge_in": ku_obj.get("bridge_in") if isinstance(ku_obj, dict) else None,
                "ku5p_bridge_out": ku_obj.get("bridge_out") if isinstance(ku_obj, dict) else None,
                "ku5p_bridge_drop": br_dropped,
                "bridge_inflight_residual": cons_obj.get("bridge_inflight_residual"),
                "bridge_out_vs_host_tail": cons_obj.get("bridge_out_vs_host_tail"),
                "allow_tail_drops_effective": eff_tail_drops,
                "tail_drop_attribution_verified": split_window_boundary_ok,
                "tail_drop_attribution_status": tail_drop_attribution_status,
                "verified_post_stop_tail_drops": verified_post_stop_tail_drops,
                "confirmed_mid_capture_drops": confirmed_mid_capture_drops,
                "unattributable_drops": unattributable_drops,
                "uncovered_frames": uncovered_frames,
                "early_stop_uncovered_frames": uncovered_frames,
                "uncovered_duration_s": uncovered_duration_s,
                "estimated_post_stop_tail_drops": tail_drops,
                "ku5p_granularity": "end_of_run",
            },
        }

        slices_evidence: Dict[str, Any] = {"enabled": bool(planned_slices), "slice_sec": slice_sec, "slices": []}
        if planned_slices:
            v_slices = (sup.get("verifier_summary") or {}).get("slices") or []
            v_ring_drops = (sup.get("verifier_summary") or {}).get("slice_ring_drops")
            by_name = {s.get("name"): s for s in v_slices if isinstance(s, dict)}
            all_slices_ok = (v_ring_drops == 0) and (len(by_name) == len(planned_slices))
            sha_lines: List[str] = []
            for nm, s0, s1 in planned_slices:
                exp_f = (s1 - s0 + 1) * n_ch
                rec = by_name.get(nm)
                p_bin = Path(rec["path"]) if isinstance(rec, dict) and rec.get("path") else (slice_dir / f"{nm}.bin")
                sha = str(rec.get("sha256") or "") if isinstance(rec, dict) else ""
                if not sha and capture_stage_info.get("enabled"):
                    fh_rec = (capture_stage_info.get("file_hashes") or {}).get(f"slices/{p_bin.name}")
                    if isinstance(fh_rec, dict) and fh_rec.get("verified") and fh_rec.get("post_move_sha256"):
                        sha = str(fh_rec["post_move_sha256"])
                        if isinstance(rec, dict):
                            rec["sha256"] = sha
                if (not sha) and p_bin.is_file() and p_bin.stat().st_size == exp_f * diag.FIXED_FRAME_BYTES:
                    cp_sha = subprocess.run(["sha256sum", str(p_bin)], capture_output=True, text=True, check=False)
                    if cp_sha.returncode == 0 and cp_sha.stdout.strip():
                        sha = cp_sha.stdout.strip().split()[0]
                        if isinstance(rec, dict):
                            rec["sha256"] = sha
                ok_one = (
                    isinstance(rec, dict)
                    and rec.get("frames") == exp_f
                    and rec.get("bytes") == exp_f * diag.FIXED_FRAME_BYTES
                    and rec.get("io_error") == 0
                    and len(sha) == 64
                    and all(ch in "0123456789abcdef" for ch in sha)
                    and p_bin.is_file()
                    and p_bin.stat().st_size == exp_f * diag.FIXED_FRAME_BYTES
                )
                if not ok_one:
                    all_slices_ok = False
                else:
                    sha_lines.append(f"{sha}  {p_bin.name}")
                slices_evidence["slices"].append({
                    "name": nm,
                    "start_sidx": s0,
                    "end_sidx": s1,
                    "expected_frames": exp_f,
                    "actual": rec,
                    "ok": ok_one,
                })
            if sha_lines and slice_dir is not None:
                (slice_dir / "SHA256SUMS").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")
            slices_evidence["slice_ring_drops"] = v_ring_drops
            slices_evidence["anomaly_slice"] = (sup.get("verifier_summary") or {}).get("anomaly_slice")
            checks["slices_verified"] = all_slices_ok
        if capture_stage_info.get("enabled"):
            _fh_map = capture_stage_info.get("file_hashes") or {}
            checks["capture_staging_flushed"] = (
                len(capture_stage_info.get("move_errors") or []) == 0
                and bool(capture_stage_info.get("stage_dir_cleaned"))
                and not bool(capture_stage_info.get("preserved_on_unconfirmed_stop"))
                and all(bool(v.get("verified")) for v in _fh_map.values() if isinstance(v, dict))
            )

        if manual_stop_event.is_set():
            checks["no_supervisor_abort"] = False
            aborts = sup.setdefault("abort_reasons", [])
            if not any(str(reason).startswith("manual_stop_") for reason in aborts):
                aborts.append(f"manual_stop_{sig_state['sig_name']}_during_finalization")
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
            "placement": {
                "numa_node": numa_node,
                "reader_cpus": reader_cpus,
                "verifier_cpus": verifier_cpus,
                "reader_extra_args": list(reader_extra_args or []),
            },
            "phase_timestamps": phase_timestamps,
            "window_vs_tail_drops": window_vs_tail_drops,
            "host_stall_classification": host_stall_cls,
            "host_trace_summary": sup.get("host_trace_summary"),
            "capture_staging": capture_stage_info,
            "slices_evidence": slices_evidence,
            "reconciliation_evidence": reconciliation_evidence,
            "host_before": host_before,
            "host_after": host_after,
            "hardware_scope_note": {
                "active_digital_channels": n_ch,
                "physical_dac_banks": physical_dac_banks,
                "physical_dac_mask": f"0x{((1 << physical_dac_banks) - 1):02x}",
                "dac_banks_verified": list(adapter.dac_banks_verified),
                "claims_full_physical_8t8r": bool(physical_dac_banks >= 8 and n_ch >= 8),
                "formal_a3": formal_a3,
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
            "monitor_timing": sup.get("monitor_timing"),
            "thermal_power_guard": {
                "on_chip_sysmon_thresholds": {
                    "min_vccint_v": float(adapter.min_vccint_v) if isinstance(getattr(adapter, "min_vccint_v", None), (int, float)) else SYSMON_MIN_VCCINT_V,
                    "vccint_warn_v": float(adapter.vccint_warn_v) if isinstance(getattr(adapter, "vccint_warn_v", None), (int, float)) else FORMAL_A3_VCCINT_WARN_V,
                    "max_vccint_v": float(adapter.max_vccint_v) if isinstance(getattr(adapter, "max_vccint_v", None), (int, float)) else SYSMON_MAX_VCCINT_V,
                    "max_temp_c": float(adapter.max_temp_c) if isinstance(getattr(adapter, "max_temp_c", None), (int, float)) else SYSMON_MAX_TEMP_C,
                    "temp_warn_c": float(adapter.temp_warn_c) if isinstance(getattr(adapter, "temp_warn_c", None), (int, float)) else FORMAL_A3_TEMP_WARN_C,
                    "warning_count": len(adapter.sysmon_warnings) if isinstance(getattr(adapter, "sysmon_warnings", None), list) else 0,
                    "warnings_sample": list(adapter.sysmon_warnings[:10]) if isinstance(getattr(adapter, "sysmon_warnings", None), list) else [],
                    "note": "On-chip PL SYSMON (0xFFA50C00/04) only; separate from external board input power.",
                },
                "external_board_power": {
                    "power_meter_spec": power_meter_spec,
                    "external_power_log": external_power_log,
                    "board_input_limits_note": "12V rail: 11.4..12.6V, I_in <= 5.5A, P_in <= 66W (vendor max 12V/6A=72W).",
                },
            },
            "safe_stop_records": all_stop_recs,
            "adapter_trace": adapter.trace,
            "supervisor_summary": sup,
            "utc_finished": diag.utc_now(),
        }
        (out_dir / f"{tag}_multich_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        return summary
    finally:
        if "capture_stage_info" in locals():
            _flush_capture_stage(capture_stage_info, out_dir, tag, sup=None)
        if "installed_signals" in locals() and installed_signals:
            try:
                signal.signal(signal.SIGINT, prev_sigint)
                signal.signal(signal.SIGTERM, prev_sigterm)
            except Exception:  # noqa: BLE001
                pass
        if jtag_lock_handle is not None:
            _keep_jtag_locked = bool(
                "adapter" in locals()
                and adapter is not None
                and hasattr(adapter, "has_unreaped_control_child")
                and adapter.has_unreaped_control_child()
            )
            jtag_lock_handle.release(keep_held_if_unreaped=_keep_jtag_locked)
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
    ap.add_argument("--dry-run", action="store_true", help="Offline dry-run (never touches live hardware)")
    ap.add_argument("--live-authorized", action="store_true", help="Explicit live hardware authorization")
    ap.add_argument("--ku5p-reset-tcl", default=str(DEFAULT_KU5P_RESET_TCL))
    ap.add_argument("--ku5p-check-py", default=str(DEFAULT_KU5P_CHECK_PY))
    ap.add_argument("--expected-ku5p-usr-access", default=DEFAULT_KU5P_USR_ACCESS)
    ap.add_argument("--monitor-interval-s", type=float, default=2.0)
    ap.add_argument("--reader-cpus", default=None, help="Optional taskset CPU list for reader (e.g. 26)")
    ap.add_argument("--verifier-cpus", default=None, help="Optional taskset CPU list for verifier (e.g. 28)")
    ap.add_argument("--numa-node", type=int, default=None, help="Optional numactl --membind node (e.g. 1)")
    ap.add_argument("--reader-extra-arg", action="append", default=[], help="Extra flag passed to reader binary")
    ap.add_argument("--reader-cpu", type=int, default=None, help="Pin reader thread to dedicated logical CPU")
    ap.add_argument("--writer-cpu", type=int, default=None, help="Pin writer thread to dedicated logical CPU")
    ap.add_argument("--watchdog-thread", action="store_true", help="Enable background watchdog thread in sync reader")
    ap.add_argument("--mlock", action="store_true", help="Enable mlockall in sync reader")
    ap.add_argument("--slice-sec", type=float, default=0.0, help="A3 start/mid/end raw slice duration in seconds (e.g. 5)")
    ap.add_argument("--gt-rx-lpm", action="store_true", help="Enable GTY RX LPM mode (CSR 0x64 bit[0]=1) on AF510008")
    ap.add_argument("--min-duration-s", type=float, default=None, help="A3 min monotonic capture duration (s)")
    ap.add_argument("--max-duration-s", type=float, default=None, help="A3 max monotonic capture duration (s)")
    ap.add_argument("--min-rate-pps", type=float, default=None, help="A3 min monotonic frame rate (pps)")
    ap.add_argument("--max-rate-pps", type=float, default=None, help="A3 max monotonic frame rate (pps)")
    ap.add_argument("--expected-start-sample-idx", type=int, default=None, help="A3 expected first sample_idx")
    ap.add_argument("--expected-end-sample-idx", type=int, default=None, help="A3 expected last sample_idx")
    ap.add_argument("--expected-rf-signatures", default=None, help="A3 per-ch rf_ch:slot:min_mag list")
    ap.add_argument("--max-inflight-residual", type=int, default=0)
    ap.add_argument("--auto-tail-drops", action="store_true")
    ap.add_argument("--rf-loopback-comb", action="store_true")
    ap.add_argument("--physical-dac-banks", type=int, default=2, choices=(2, 8), help="Physical DAC banks in T510 bitstream")
    ap.add_argument("--expected-t510-version", type=lambda x: int(x, 0))
    ap.add_argument("--formal-a3", action="store_true", help="Enforce formal A3 8-ch RF signature & same-window counter conservation")
    ap.add_argument("--enforce-source-window", action="store_true", help="Enforce hardware source window (0x50) and post-stop readback even without --formal-a3")
    ap.add_argument("--min-vccint-v", type=float, default=None, help="Hard auto-abort PL VCCINT minimum (V); formal-a3 default 0.820V")
    ap.add_argument("--max-vccint-v", type=float, default=None, help="Hard auto-abort PL VCCINT maximum (V); default 0.90V")
    ap.add_argument("--max-temp-c", type=float, default=None, help="Hard auto-abort PL die temperature maximum (C); formal-a3 default 75.0C")
    ap.add_argument("--vccint-warn-v", type=float, default=None, help="Live telemetry VCCINT warning level (V); default 0.825V")
    ap.add_argument("--temp-warn-c", type=float, default=None, help="Live telemetry temperature warning level (C); default 70.0C")
    ap.add_argument("--monitor-max-stale-s", type=float, default=None, help="Max allowed seconds without a valid monitor poll before safe-stop abort; formal-a3 default 15.0s")
    ap.add_argument("--power-meter-spec", default=None, help="External board input V/I/W meter description & sampling cadence")
    ap.add_argument("--external-power-log", default=None, help="Path to external board input power measurement log")
    ap.add_argument("--reject-existing-out-dir", action="store_true", help="Fail before touching hardware if --out-dir already exists")
    ap.add_argument("--stage-capture", dest="stage_capture", action="store_true", default=None, help="Force RAM-backed capture staging (/dev/shm) during live streaming")
    ap.add_argument("--no-stage-capture", dest="stage_capture", action="store_false", help="Disable capture staging and write directly to --out-dir")
    ap.add_argument("--stage-capture-root", default=None, help="Override capture staging root directory (default: /dev/shm)")
    args = ap.parse_args()

    adapter = MultiChLiveBoardAdapter(
        n_ch=args.n_ch,
        ku5p_reset_tcl=None if args.dry_run else args.ku5p_reset_tcl,
        expected_ku5p_usr_access=args.expected_ku5p_usr_access,
        physical_dac_banks=args.physical_dac_banks,
        expected_t510_version=args.expected_t510_version,
        rf_loopback_comb=args.rf_loopback_comb,
        gt_rx_lpm=args.gt_rx_lpm,
    )
    eff_reader_extra = list(args.reader_extra_arg or [])
    if args.watchdog_thread and "--watchdog-thread" not in eff_reader_extra:
        eff_reader_extra.append("--watchdog-thread")
    if args.mlock and "--mlock" not in eff_reader_extra:
        eff_reader_extra.append("--mlock")
    if args.reader_cpu is not None:
        eff_reader_extra.extend(["--reader-cpu", str(args.reader_cpu)])
    if args.writer_cpu is not None:
        eff_reader_extra.extend(["--writer-cpu", str(args.writer_cpu)])
    eff_reader_cpus = args.reader_cpus
    if eff_reader_cpus is None and (args.reader_cpu is not None or args.writer_cpu is not None):
        cset = sorted({c for c in (args.reader_cpu, args.writer_cpu) if c is not None})
        eff_reader_cpus = ",".join(str(c) for c in cset)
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
        live_authorized=args.live_authorized,
        adapter=adapter,
        ku5p_check_py=Path(args.ku5p_check_py) if not args.dry_run else None,
        monitor_interval_s=args.monitor_interval_s,
        monitor_max_stale_s=args.monitor_max_stale_s,
        reader_cpus=eff_reader_cpus,
        verifier_cpus=args.verifier_cpus,
        numa_node=args.numa_node,
        reader_extra_args=eff_reader_extra or None,
        slice_sec=args.slice_sec,
        min_duration_s=args.min_duration_s,
        max_duration_s=args.max_duration_s,
        min_rate_pps=args.min_rate_pps,
        max_rate_pps=args.max_rate_pps,
        expected_start_sample_idx=args.expected_start_sample_idx,
        expected_end_sample_idx=args.expected_end_sample_idx,
        expected_rf_signatures=args.expected_rf_signatures,
        physical_dac_banks=args.physical_dac_banks,
        formal_a3=args.formal_a3,
        enforce_source_window=args.enforce_source_window,
        min_vccint_v=args.min_vccint_v,
        max_vccint_v=args.max_vccint_v,
        max_temp_c=args.max_temp_c,
        vccint_warn_v=args.vccint_warn_v,
        temp_warn_c=args.temp_warn_c,
        power_meter_spec=args.power_meter_spec,
        external_power_log=args.external_power_log,
        max_inflight_residual=args.max_inflight_residual,
        auto_tail_drops=args.auto_tail_drops,
        rf_loopback_comb=args.rf_loopback_comb,
        reject_existing_out_dir=args.reject_existing_out_dir,
        stage_capture=args.stage_capture,
        stage_capture_root=Path(args.stage_capture_root) if args.stage_capture_root else None,
    )
    v = (res.get("supervisor_summary") or {}).get("verifier_summary") or {}
    print(json.dumps({
        "tag": res.get("tag", args.tag),
        "n_ch": res.get("n_ch", args.n_ch),
        "status": res.get("status"),
        "frames_good": v.get("frames_good"),
        "expected_frames": res.get("expected_frames"),
        "frames_bad": v.get("frames_bad"),
        "seq_gaps_b0": v.get("seq_gaps_b0"),
        "throughput_mb_s": v.get("throughput_mb_s"),
        "window_vs_tail_drops": res.get("window_vs_tail_drops"),
        "sysmon": res.get("sysmon_summary"),
        "ku5p_after": (res.get("ku5p_after") or {}).get("ku5p"),
        "restart_inhibited": res.get("restart_inhibited"),
        "failed_checks": res.get("failed_checks", []),
        "abort_reasons": res.get("abort_reasons", []),
    }, indent=2))
    return 0 if res.get("status") == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
