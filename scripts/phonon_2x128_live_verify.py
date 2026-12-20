#!/usr/bin/env python3
"""
Phase 3 Formal Live-Board Verification & Real RF Loopback Entry for ApertureForge
2x128 @ 1.000 MS/s Phonon Readout (KU5P AF000030 + T510 AF510030).

Implements Phase 3 Execution Book P1 & P6 requirements:
  - P1: Exact same-epoch, same-window count conservation (T510 64-bit source ->
    T510 64-bit CMAC TX -> KU5P CMAC RX -> Bridge -> Phonon Core -> Host PCIe),
    wrap-safe 32-bit/64-bit counters, config ACK verification, tail-drain vs
    in-window loss separation, post-drain extra-event + burst_id + final-VIO checks,
    strict verified safe-off (CTRL==0 & PULSE_CTRL==0), separate PL SYSMON
    (0xFFA50C00 temp 70/75 C, 0xFFA50C04 VCCINT 0.825/0.820/<0.823 V sustained)
    & PS LPD SYSMON (0xFFA50800), 15 s stale-telemetry abort, shared JTAG flock
    (/tmp/af_jtag_3146.lock), persistent fault-lock check, and manual stop file.
  - P6: Real DAC0/DAC1 -> physical coax loopback -> ADC0/ADC1 -> T510 PFB/FFT/DDC
    -> 100GbE -> KU5P real-time phonon recognition -> PCIe C2H dual-output
    (Raw FAST_IQ + 0xAF20 Hardware Events tee, vio_cmd[27]=1), saving 1-to-1
    paired raw 1.000 MS/s I/Q waveforms (>= 50 us pre + 250 us post) per event.
"""
from __future__ import annotations

import argparse
import collections
import ctypes
import json
import math
import mmap
import os
import re
import select
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from phonon_1msps_model import (  # noqa: E402
    CLASS_NAMES,
    CLASS_PHONON_BURST,
    ChannelConfig,
    InjectedPulse,
    Ku5pPhononPipelineModel,
    design_phonon_matched_fir,
    generate_iq_stream,
)
from run_phonon_stream_xsim import _u, make_hdr_beat  # noqa: E402
from run_phonon_xsim import decode_hw_event  # noqa: E402
from t510_safe_xsdb import (  # noqa: E402
    DEFAULT_HW_URL,
    DEFAULT_XSDB,
    jtag_flock,
    read_jtag_fault_lock,
    run_safe_xsdb,
)

VIVADO_BIN = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/vivado"
DEFAULT_KU5P_BUILD = Path("/home/dingjl/apertureforge/build/cx-ku5p-phonon-20261219-11")
DEFAULT_T510_BUILD = Path("/home/dingjl/apertureforge/build/cx-t510-phonon-20261218-14")
MANUAL_STOP_FILE = Path("/tmp/af_phonon_stop")

# T510 RF frequency constants (matching verified 2T2R 3.072 GSPS ADC / 6.144 GSPS 2x DAC NCO 2.304 GHz)
FS_ADC = 3072.0e6
F_NCO = 2304.0e6
N_DAC = 16384
DF_DAC = FS_ADC / N_DAC  # 187.5 kHz exact
FS_PFB = 3.0e6

# T510 AF510030 CSR addresses
T510_REG_CTRL = 0x80080000
T510_REG_STATUS = 0x80080004
T510_REG_RFCLK = 0x80080008
T510_REG_VERSION = 0x8008000C
T510_REG_CFG_ADDR = 0x80080010
T510_REG_CFG_STEP = 0x80080014
T510_REG_R3_PKTS = 0x80080020
T510_REG_R3_DROPS = 0x80080024
T510_REG_CMAC_STAT = 0x80080028
T510_REG_CMAC_UDP = 0x8008002C
T510_REG_TOTAL_SAT = 0x80080030
T510_REG_PULSE_CTRL = 0x80080040
T510_REG_PULSE_PERIOD = 0x80080044
T510_REG_PULSE_T0_L0 = 0x80080048
T510_REG_PULSE_T0_L1 = 0x8008004C
T510_REG_PULSE_GAIN = 0x80080050
T510_REG_RF_PULSES_L0 = 0x80080054
T510_REG_RF_PULSES_L1 = 0x80080058
T510_REG_L0_PKTS_LO = 0x80080060
T510_REG_L0_PKTS_HI = 0x80080064
T510_REG_L1_PKTS_LO = 0x80080068
T510_REG_L1_PKTS_HI = 0x8008006C
T510_REG_CMAC_UDP_LO = 0x80080070
T510_REG_CMAC_UDP_HI = 0x80080074

# Separate PL SYSMON vs PS LPD SYSMON addresses
ADDR_PL_SYSMON_TEMP = 0xFFA50C00
ADDR_PL_SYSMON_VCCINT = 0xFFA50C04
ADDR_PS_SYSMON_TEMP = 0xFFA50800

# Thermal & VCCINT guardrail thresholds (Phase 3 Execution Book P1)
PL_TEMP_WARN_C = 70.0
PL_TEMP_ABORT_C = 75.0
PL_VCCINT_WARN_V = 0.825
PL_VCCINT_ABORT_V = 0.820
PL_VCCINT_SUSTAINED_V = 0.823
PL_VCCINT_SUSTAINED_COUNT = 2
TELEMETRY_STALE_ABORT_S = 15.0


# ---------------------------------------------------------------------------
# Pure P1 Helpers (Unit-Tested Offline in test_phonon_phase3_offline.py)
# ---------------------------------------------------------------------------
def u32_delta(cur: int, prev: int) -> int:
    return (int(cur) - int(prev)) & 0xFFFFFFFF


def u64_pair(lo: int, hi: int) -> int:
    return ((int(hi) & 0xFFFFFFFF) << 32) | (int(lo) & 0xFFFFFFFF)


def unwrap_u32_series(samples: Sequence[int]) -> int:
    """Compute total unwrapped increment across a monotonic sequence of 32-bit counter readings."""
    if len(samples) < 2:
        return 0
    total = 0
    prev = int(samples[0]) & 0xFFFFFFFF
    for s in samples[1:]:
        cur = int(s) & 0xFFFFFFFF
        total += (cur - prev) & 0xFFFFFFFF
        prev = cur
    return total


def sysmon_raw_to_c(raw16: int) -> float:
    return (int(raw16) & 0xFFFF) * 509.3140064 / 65536.0 - 280.2308787


def sysmon_raw_to_v(raw16: int) -> float:
    return (int(raw16) & 0xFFFF) * 3.0 / 65536.0


@dataclass
class GuardrailState:
    max_pl_temp_c: float = -999.0
    max_ps_temp_c: float = -999.0
    min_pl_vccint_v: float = 999.0
    low_vccint_streak: int = 0
    last_sample_ts: Optional[float] = None
    warnings: List[str] = field(default_factory=list)
    abort_reason: Optional[str] = None

    def update(self, pl_temp_c: float, pl_vccint_v: float, ps_temp_c: float, now_ts: float) -> Tuple[bool, Optional[str]]:
        if self.last_sample_ts is not None and (now_ts - self.last_sample_ts) > TELEMETRY_STALE_ABORT_S:
            self.abort_reason = (
                f"telemetry_stale:{now_ts - self.last_sample_ts:.2f}s>{TELEMETRY_STALE_ABORT_S:.1f}s"
            )
            return False, self.abort_reason
        self.last_sample_ts = now_ts
        self.max_pl_temp_c = max(self.max_pl_temp_c, pl_temp_c)
        self.max_ps_temp_c = max(self.max_ps_temp_c, ps_temp_c)
        self.min_pl_vccint_v = min(self.min_pl_vccint_v, pl_vccint_v)

        if pl_temp_c >= PL_TEMP_ABORT_C:
            self.abort_reason = f"pl_temp_abort:{pl_temp_c:.2f}C>={PL_TEMP_ABORT_C:.1f}C"
            return False, self.abort_reason
        if pl_temp_c >= PL_TEMP_WARN_C:
            self.warnings.append(f"pl_temp_warn:{pl_temp_c:.2f}C")

        if pl_vccint_v <= PL_VCCINT_ABORT_V:
            self.abort_reason = f"pl_vccint_abort:{pl_vccint_v:.4f}V<={PL_VCCINT_ABORT_V:.3f}V"
            return False, self.abort_reason
        if pl_vccint_v < PL_VCCINT_SUSTAINED_V:
            self.low_vccint_streak += 1
            if self.low_vccint_streak >= PL_VCCINT_SUSTAINED_COUNT:
                self.abort_reason = (
                    f"pl_vccint_sustained_abort:{pl_vccint_v:.4f}V<{PL_VCCINT_SUSTAINED_V:.3f}V"
                    f"({self.low_vccint_streak}x)"
                )
                return False, self.abort_reason
        else:
            self.low_vccint_streak = 0
        if pl_vccint_v <= PL_VCCINT_WARN_V:
            self.warnings.append(f"pl_vccint_warn:{pl_vccint_v:.4f}V")
        return True, None

    def check_stale(self, now_ts: float) -> Tuple[bool, Optional[str]]:
        if self.last_sample_ts is not None and (now_ts - self.last_sample_ts) > TELEMETRY_STALE_ABORT_S:
            self.abort_reason = (
                f"telemetry_stale:{now_ts - self.last_sample_ts:.2f}s>{TELEMETRY_STALE_ABORT_S:.1f}s"
            )
            return False, self.abort_reason
        return True, None


def verify_burst_ids(events: Sequence[Dict[str, Any]]) -> Tuple[bool, List[str]]:
    """Verify burst_id consistency: 0 for non-bursts, monotonic positive for PHONON_BURST."""
    errs: List[str] = []
    max_bid = 0
    for idx, ev in enumerate(events):
        cls = int(ev.get("ev_class", 0))
        bid = int(ev.get("burst_id", 0))
        if cls == CLASS_PHONON_BURST:
            if bid <= 0:
                errs.append(f"ev[{idx}] PHONON_BURST has invalid burst_id={bid}")
            elif bid < max_bid:
                errs.append(f"ev[{idx}] burst_id regressed {bid} < {max_bid}")
            else:
                max_bid = bid
        else:
            if bid != 0:
                errs.append(f"ev[{idx}] non-burst cls={cls} has non-zero burst_id={bid}")
    return len(errs) == 0, errs


def decode_vio_mode_fields(
    vio: Dict[str, Any],
    *,
    ring_snap_en: Optional[bool] = None,
    npu_en: Optional[bool] = None,
) -> Dict[str, Any]:
    """Return a copy of KU5P VIO telemetry with multiplexed 16-bit fields explicitly decoupled.

    In KU5P 0xAF000034:
      - snap_pcie_sys[15:0]  is `ph_snaps_emitted` when vio_cmd[28] (ring_snap_en)=1, else `raw_tee_drops`.
      - snap_pcie_sys[31:16] is `npu_inferences`   when vio_cmd[29] (npu_en)=1,       else `epoch_sw`.
    """
    out = dict(vio)
    has_explicit = ("ph_snaps_emitted" in out and "npu_inferences" in out
                    and "ring_snap_en" in out and "npu_en" in out)
    eff_ring = bool(out.get("ring_snap_en", 0)) if ring_snap_en is None else bool(ring_snap_en)
    eff_npu = bool(out.get("npu_en", 0)) if npu_en is None else bool(npu_en)

    if not has_explicit:
        raw_lo = int(out.get("ph_snaps_emitted", 0)) if eff_ring and "ph_snaps_emitted" in out else int(out.get("raw_tee_drops", 0))
        raw_hi = int(out.get("npu_inferences", 0)) if eff_npu and "npu_inferences" in out else int(out.get("epoch_sw", 0))
        if eff_ring:
            out["ph_snaps_emitted"] = raw_lo
            out["raw_tee_drops"] = 0
        else:
            out["ph_snaps_emitted"] = 0
            out["raw_tee_drops"] = raw_lo
        if eff_npu:
            out["npu_inferences"] = raw_hi
            out["epoch_sw"] = 0
        else:
            out["npu_inferences"] = 0
            out["epoch_sw"] = raw_hi
    out["ring_snap_en"] = 1 if eff_ring else 0
    out["npu_en"] = 1 if eff_npu else 0
    return out


def reconcile_window_counts(
    *,
    t510_d_l0: int,
    t510_d_l1: int,
    t510_d_udp: int,
    t510_drops: int,
    t510_cmac_stat: int,
    ku5p_vio: Dict[str, int],
    n_chans_per_pkt: int,
    tsteps_per_pkt: int = 4,
    expected_cfg_writes: Optional[int] = None,
    host_ev_count: Optional[int] = None,
    post_drain_extra_events: int = 0,
    raw_tee_enabled: bool = False,
    allow_tail_drain: int = 0,
    safe_off_ok: bool = True,
    guardrail_abort: Optional[str] = None,
    manual_stop: bool = False,
) -> Tuple[bool, List[str]]:
    """Strict P1 same-epoch, same-window conservation & health verifier (no false PASS)."""
    failures: List[str] = []
    if guardrail_abort:
        failures.append(f"guardrail_abort:{guardrail_abort}")
    if manual_stop:
        failures.append("manual_stop_requested")
    if not safe_off_ok:
        failures.append("safe_off_verification_failed")
    if (t510_cmac_stat & 0x7) != 0x7:
        failures.append(f"t510_cmac_unhealthy:0x{t510_cmac_stat:08X}")
    if t510_drops != 0:
        failures.append(f"t510_drops={t510_drops}")
    if t510_d_udp <= 0:
        failures.append(f"zero_t510_udp_packets:{t510_d_udp}")
    if (t510_d_l0 + t510_d_l1) != t510_d_udp:
        failures.append(
            f"t510_source_vs_udp_mismatch:l0({t510_d_l0})+l1({t510_d_l1})!=udp({t510_d_udp})"
        )

    req_keys = ("lnk", "aln", "bfcs", "unc", "uerr", "uok", "br_in", "br_out", "br_drop", "ph_pkts", "ph_samp", "ph_bad", "ph_drop")
    missing = [k for k in req_keys if k not in ku5p_vio]
    if missing:
        failures.append(f"missing_ku5p_vio_keys:{missing}")
        return False, failures

    if ku5p_vio["lnk"] != 1:
        failures.append(f"ku5p_pcie_lnk={ku5p_vio['lnk']}")
    if ku5p_vio["aln"] != 1:
        failures.append(f"ku5p_cmac_aln={ku5p_vio['aln']}")
    ku5p_dec = decode_vio_mode_fields(ku5p_vio)
    for zero_k in ("bfcs", "unc", "uerr", "br_drop", "ph_bad", "ph_drop", "seq_gaps", "dup_pkts", "ooo_pkts", "overload"):
        v = ku5p_dec.get(zero_k, 0)
        if v != 0:
            failures.append(f"ku5p_{zero_k}={v}")
    if raw_tee_enabled and not ku5p_dec.get("ring_snap_en", 0) and ku5p_dec.get("raw_tee_drops", 0) != 0:
        failures.append(f"ku5p_raw_tee_drops={ku5p_dec.get('raw_tee_drops')}")

    uok = ku5p_vio["uok"]
    br_in = ku5p_vio["br_in"]
    br_out = ku5p_vio["br_out"]
    ph_pkts = ku5p_vio["ph_pkts"]
    ph_samp = ku5p_vio["ph_samp"]

    # T510 TX UDP vs KU5P RX UDP (wrap-aware mod 2^32 if KU5P uok is 32-bit, or unwrapped if passed > 2^32)
    t510_udp_cmp = t510_d_udp if uok > 0xFFFFFFFF else (t510_d_udp & 0xFFFFFFFF)
    diff_tx_rx = t510_udp_cmp - uok
    if diff_tx_rx < 0 or diff_tx_rx > allow_tail_drain:
        failures.append(f"tx_vs_rx_udp_mismatch:t510={t510_d_udp} ku5p_uok={uok} diff={diff_tx_rx} allow_tail={allow_tail_drain}")
    if br_in != uok:
        failures.append(f"ku5p_uok_vs_br_in_mismatch:uok={uok} br_in={br_in}")
    if br_out != br_in:
        failures.append(f"ku5p_br_in_vs_out_mismatch:br_in={br_in} br_out={br_out}")
    if ph_pkts != br_out:
        failures.append(f"ku5p_br_out_vs_ph_pkts_mismatch:br_out={br_out} ph_pkts={ph_pkts}")

    exp_samp = ph_pkts * n_chans_per_pkt * tsteps_per_pkt
    exp_samp_cmp = exp_samp if ph_samp > 0xFFFFFFFF else (exp_samp & 0xFFFFFFFF)
    if ph_samp != exp_samp_cmp:
        failures.append(f"ku5p_ph_samp_mismatch:got={ph_samp} exp={exp_samp_cmp}")

    if expected_cfg_writes is not None:
        cfg_ack = ku5p_vio.get("ph_cfg", -1)
        if cfg_ack != expected_cfg_writes:
            failures.append(f"ku5p_cfg_ack_mismatch:got={cfg_ack} exp={expected_cfg_writes}")

    if host_ev_count is not None:
        ph_trig = ku5p_vio.get("ph_trig", -1)
        if host_ev_count != ph_trig:
            failures.append(f"host_vs_hw_event_count_mismatch:host={host_ev_count} hw_ph_trig={ph_trig}")
    if post_drain_extra_events != 0:
        failures.append(f"post_drain_extra_events={post_drain_extra_events}")

    return len(failures) == 0, failures


class C2hDualDemuxer:
    """Demuxes KU5P AF000030 C2H 256-bit stream (Raw FAST_IQ flags=0x4 + 0xAF20 Events)
    and pairs each hardware event 1-to-1 with >= pre_us + post_us raw 1.000 MS/s I/Q."""

    def __init__(self, pre_us: int = 64, post_us: int = 256, max_ring_samples: int = 8192) -> None:
        self.pre_us = pre_us
        self.post_us = post_us
        self.max_ring_samples = max_ring_samples
        self.fast_iq_pkts = 0
        self.hw_events: List[Dict[str, Any]] = []
        self.unknown_beats = 0

        # Active FAST_IQ packet state
        self._in_pkt = False
        self._pkt_rem_beats = 0
        self._pkt_meta: Dict[str, int] = {}
        self._pkt_iq: List[Tuple[int, int]] = []

        # Per-channel ring buffers: ch_id -> deque of (sample_idx, i32, q32)
        self.ring: Dict[int, Deque[Tuple[int, int, int]]] = collections.defaultdict(
            lambda: collections.deque(maxlen=self.max_ring_samples)
        )
        # Pending events waiting for post_us raw samples to arrive
        self._pending: List[Dict[str, Any]] = []
        self.paired_records: List[Dict[str, Any]] = []

    def feed_bytes(self, buf: bytes) -> None:
        n_beats = len(buf) // 32
        for b in range(n_beats):
            chunk = buf[b * 32 : (b + 1) * 32]
            self.feed_beat(chunk)

    def feed_beat(self, chunk: bytes) -> None:
        assert len(chunk) == 32
        if self._in_pkt:
            # Unpack 4 x (int32 I, int32 Q) = 8 int32s
            vals = struct.unpack("<8i", chunk)
            for s in range(4):
                self._pkt_iq.append((vals[2 * s], vals[2 * s + 1]))
            self._pkt_rem_beats -= 1
            if self._pkt_rem_beats == 0:
                self._commit_fast_iq()
                self._in_pkt = False
            return

        w0, w1, w2, w3 = struct.unpack("<4Q", chunk)
        magic = w0 & 0xFFFF
        flags = (w0 >> 16) & 0xFFFF
        if (flags & 0x000F) == 0x0004:
            stream_id = w0 & 0xFFFF
            seq_num = (w0 >> 32) & 0xFFFFFFFF
            base_idx = w1 & 0xFFFFFFFFFFFFFFFF
            cfg_epoch = w2 & 0xFFFF
            chan_offset = (w2 >> 16) & 0xFFFF
            n_chans = (w2 >> 32) & 0xFFFF
            n_tsteps = (w2 >> 48) & 0xFFFF
            sample_fmt = w3 & 0xFFFF
            n_beats = (n_chans * n_tsteps) // 4
            if sample_fmt == 2 and n_beats > 0 and ((n_chans * n_tsteps) % 4) == 0:
                self._in_pkt = True
                self._pkt_rem_beats = n_beats
                self._pkt_meta = {
                    "stream_id": stream_id,
                    "cfg_epoch": cfg_epoch,
                    "seq_num": seq_num,
                    "base_idx": base_idx,
                    "chan_offset": chan_offset,
                    "n_chans": n_chans,
                    "n_tsteps": n_tsteps,
                }
                self._pkt_iq = []
                return
        if magic == 0xAF20:
            val256 = int.from_bytes(chunk, byteorder="little", signed=False)
            ev = decode_hw_event(f"{val256:064x}")
            self.hw_events.append(ev)
            self._pending.append(ev)
            self._try_pair_pending()
            return
        self.unknown_beats += 1

    def _commit_fast_iq(self) -> None:
        m = self._pkt_meta
        base_idx = m["base_idx"]
        ch_off = m["chan_offset"]
        n_chans = m["n_chans"]
        n_tsteps = m["n_tsteps"]
        iq = self._pkt_iq
        idx = 0
        for dt in range(n_tsteps):
            sidx = (base_idx + dt) & 0xFFFFFFFF
            for c in range(n_chans):
                ch_id = ch_off + c
                ii, qq = iq[idx]
                self.ring[ch_id].append((sidx, ii, qq))
                idx += 1
        self.fast_iq_pkts += 1
        self._try_pair_pending()

    def _try_pair_pending(self) -> None:
        still_pending: List[Dict[str, Any]] = []
        for ev in self._pending:
            ch = ev["ch_id"]
            trig = ev["trig_idx"]
            buf = self.ring.get(ch)
            if not buf:
                still_pending.append(ev)
                continue
            latest = buf[-1][0]
            if latest >= trig + self.post_us - 1:
                t_start = trig - self.pre_us
                t_end = trig + self.post_us
                pts = [(s, i, q) for (s, i, q) in buf if t_start <= s < t_end]
                self.paired_records.append({
                    "event": ev,
                    "t_start": t_start,
                    "t_end": t_end,
                    "n_samples": len(pts),
                    "sample_indices": [p[0] for p in pts],
                    "i_raw": [p[1] for p in pts],
                    "q_raw": [p[2] for p in pts],
                })
            else:
                still_pending.append(ev)
        self._pending = still_pending

    def flush_pending(self) -> None:
        """Finalize any remaining pending events at end of capture with available raw samples."""
        for ev in self._pending:
            ch = ev["ch_id"]
            trig = ev["trig_idx"]
            buf = self.ring.get(ch, [])
            t_start = trig - self.pre_us
            t_end = trig + self.post_us
            pts = [(s, i, q) for (s, i, q) in buf if t_start <= s < t_end]
            self.paired_records.append({
                "event": ev,
                "t_start": t_start,
                "t_end": t_end,
                "n_samples": len(pts),
                "sample_indices": [p[0] for p in pts],
                "i_raw": [p[1] for p in pts],
                "q_raw": [p[2] for p in pts],
            })
        self._pending = []


class _CCaptureCtx(ctypes.Structure):
    _fields_ = [
        ("active_tones", ctypes.c_int32),
        ("pre_us", ctypes.c_int32),
        ("post_us", ctypes.c_int32),
        ("win_len", ctypes.c_int32),
        ("max_events", ctypes.c_int32),
        ("max_pairs", ctypes.c_int32),
        ("cal_mode", ctypes.c_int32),
        ("ev_raw_out", ctypes.c_void_p),
        ("pair_ch_out", ctypes.c_void_p),
        ("pair_trig_out", ctypes.c_void_p),
        ("pair_cls_out", ctypes.c_void_p),
        ("pair_peak_out", ctypes.c_void_p),
        ("pair_nsamp_out", ctypes.c_void_p),
        ("pair_i_out", ctypes.c_void_p),
        ("pair_q_out", ctypes.c_void_p),
        ("cal_len_out", ctypes.c_void_p),
        ("cal_i_out", ctypes.c_void_p),
        ("cal_q_out", ctypes.c_void_p),
        ("ev_count", ctypes.c_uint64),
        ("fast_iq_pkts", ctypes.c_uint64),
        ("unknown_beats", ctypes.c_uint64),
        ("pair_count", ctypes.c_uint64),
        ("last_errno", ctypes.c_int32),
    ]


class _CShmHeader(ctypes.Structure):
    _fields_ = [
        ("stop_flag", ctypes.c_int32),
        ("ready", ctypes.c_int32),
        ("done", ctypes.c_int32),
        ("rc", ctypes.c_int32),
        ("off_ev_raw", ctypes.c_uint64),
        ("off_pair_ch", ctypes.c_uint64),
        ("off_pair_trig", ctypes.c_uint64),
        ("off_pair_cls", ctypes.c_uint64),
        ("off_pair_peak", ctypes.c_uint64),
        ("off_pair_nsamp", ctypes.c_uint64),
        ("off_pair_i", ctypes.c_uint64),
        ("off_pair_q", ctypes.c_uint64),
        ("off_cal_len", ctypes.c_uint64),
        ("off_cal_i", ctypes.c_uint64),
        ("off_cal_q", ctypes.c_uint64),
        ("ctx", _CCaptureCtx),
    ]


def _get_c2h_fast_bin() -> Path:
    src = REPO_ROOT / "scripts/c2h_demux_fast.c"
    exe = Path("/tmp/af_c2h_demux_bin")
    if (not exe.exists()) or (exe.stat().st_mtime < src.stat().st_mtime):
        subprocess.run(
            ["gcc", "-O3", "-pthread", "-DC2H_STANDALONE_MAIN", "-o", str(exe), str(src)],
            check=True,
        )
    return exe


class _ShmStopFlagProxy:
    def __init__(self, hdr: _CShmHeader) -> None:
        self._hdr = hdr

    @property
    def value(self) -> int:
        return int(self._hdr.stop_flag)

    @value.setter
    def value(self, v: int) -> None:
        self._hdr.stop_flag = int(v)


class FastC2hCapture:
    """Isolated native C child-process C2H reader & dual-stream demuxer (FAST_IQ + 0xAF20).

    Runs in its own OS process over a /dev/shm mmap region so Python's periodic
    subprocess.run(xsdb) telemetry polls never trigger fork()/mmap_lock stalls
    on pinned XDMA C2H DMA buffers.
    """

    def __init__(
        self,
        active_tones: int,
        pre_us: int = 50,
        post_us: int = 270,
        max_events: int = 250000,
        max_pairs: int = 200,
        cal_mode: bool = False,
        dev_path: str = "/dev/xdma0_c2h_0",
    ) -> None:
        self.bin_path = _get_c2h_fast_bin()
        self.dev_path_str = dev_path
        self.win_len = pre_us + post_us
        self.rc = 0
        self._proc: Optional[subprocess.Popen[bytes]] = None

        def _align64(n: int) -> int:
            return (n + 63) & ~63

        off = _align64(ctypes.sizeof(_CShmHeader))
        sz_ev = (max_events * 32) if (not cal_mode and max_events > 0) else 64
        off_ev_raw = off; off = _align64(off + sz_ev)
        off_pair_ch = off; off = _align64(off + max_pairs * 4)
        off_pair_trig = off; off = _align64(off + max_pairs * 8)
        off_pair_cls = off; off = _align64(off + max_pairs * 4)
        off_pair_peak = off; off = _align64(off + max_pairs * 4)
        off_pair_nsamp = off; off = _align64(off + max_pairs * 4)
        off_pair_i = off; off = _align64(off + max_pairs * self.win_len * 4)
        off_pair_q = off; off = _align64(off + max_pairs * self.win_len * 4)
        if cal_mode:
            off_cal_len = off; off = _align64(off + 256 * 4)
            off_cal_i = off; off = _align64(off + 256 * 4096 * 4)
            off_cal_q = off; off = _align64(off + 256 * 4096 * 4)
        else:
            off_cal_len = off_cal_i = off_cal_q = 0

        self._shm_path = Path(f"/dev/shm/af_c2h_{os.getpid()}_{id(self)}.bin")
        fd = os.open(str(self._shm_path), os.O_CREAT | os.O_RDWR | os.O_TRUNC, 0o600)
        os.ftruncate(fd, off)
        self._mm = mmap.mmap(fd, off, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        os.close(fd)

        self._hdr = _CShmHeader.from_buffer(self._mm)
        self._hdr.stop_flag = 0
        self._hdr.ready = 0
        self._hdr.done = 0
        self._hdr.rc = 0
        self._hdr.off_ev_raw = 0 if cal_mode else off_ev_raw
        self._hdr.off_pair_ch = off_pair_ch
        self._hdr.off_pair_trig = off_pair_trig
        self._hdr.off_pair_cls = off_pair_cls
        self._hdr.off_pair_peak = off_pair_peak
        self._hdr.off_pair_nsamp = off_pair_nsamp
        self._hdr.off_pair_i = off_pair_i
        self._hdr.off_pair_q = off_pair_q
        self._hdr.off_cal_len = off_cal_len
        self._hdr.off_cal_i = off_cal_i
        self._hdr.off_cal_q = off_cal_q

        self.ctx = self._hdr.ctx
        self.ctx.active_tones = active_tones
        self.ctx.pre_us = pre_us
        self.ctx.post_us = post_us
        self.ctx.win_len = self.win_len
        self.ctx.max_events = 0 if cal_mode else max_events
        self.ctx.max_pairs = 0 if cal_mode else max_pairs
        self.ctx.cal_mode = 1 if cal_mode else 0
        self.ctx.ev_count = 0
        self.ctx.fast_iq_pkts = 0
        self.ctx.unknown_beats = 0
        self.ctx.pair_count = 0
        self.ctx.last_errno = 0

        self.stop_flag = _ShmStopFlagProxy(self._hdr)
        self.ev_raw = np.frombuffer(self._mm, dtype=np.uint8, count=(max_events * 32 if (not cal_mode and max_events > 0) else 32), offset=off_ev_raw).reshape((-1, 32))
        self.pair_ch = np.frombuffer(self._mm, dtype=np.int32, count=max_pairs, offset=off_pair_ch)
        self.pair_trig = np.frombuffer(self._mm, dtype=np.uint64, count=max_pairs, offset=off_pair_trig)
        self.pair_cls = np.frombuffer(self._mm, dtype=np.int32, count=max_pairs, offset=off_pair_cls)
        self.pair_peak = np.frombuffer(self._mm, dtype=np.int32, count=max_pairs, offset=off_pair_peak)
        self.pair_nsamp = np.frombuffer(self._mm, dtype=np.int32, count=max_pairs, offset=off_pair_nsamp)
        self.pair_i = np.frombuffer(self._mm, dtype=np.int32, count=max_pairs * self.win_len, offset=off_pair_i).reshape((max_pairs, self.win_len))
        self.pair_q = np.frombuffer(self._mm, dtype=np.int32, count=max_pairs * self.win_len, offset=off_pair_q).reshape((max_pairs, self.win_len))
        if cal_mode:
            self.cal_len = np.frombuffer(self._mm, dtype=np.int32, count=256, offset=off_cal_len)
            self.cal_i = np.frombuffer(self._mm, dtype=np.int32, count=256 * 4096, offset=off_cal_i).reshape((256, 4096))
            self.cal_q = np.frombuffer(self._mm, dtype=np.int32, count=256 * 4096, offset=off_cal_q).reshape((256, 4096))
        else:
            self.cal_len = np.zeros(1, dtype=np.int32)
            self.cal_i = np.zeros((1, 1), dtype=np.int32)
            self.cal_q = np.zeros((1, 1), dtype=np.int32)

    def start(self) -> None:
        self._proc = subprocess.Popen([str(self.bin_path), str(self._shm_path), self.dev_path_str])
        t0 = time.monotonic()
        while self._hdr.ready == 0 and (time.monotonic() - t0) < 2.0:
            if self._proc.poll() is not None:
                break
            time.sleep(0.002)

    def stop(self, timeout: float = 15.0) -> None:
        self._hdr.stop_flag = 1
        if self._proc is not None:
            try:
                self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=2.0)
            self.rc = int(self._hdr.rc)
            self._proc = None
        if self._shm_path.exists():
            try:
                self._shm_path.unlink()
            except OSError:
                pass

    def decode_events(self) -> List[Dict[str, Any]]:
        n = min(int(self.ctx.ev_count), int(self.ctx.max_events))
        out: List[Dict[str, Any]] = []
        for idx in range(n):
            b = self.ev_raw[idx].tobytes()
            val256 = int.from_bytes(b, byteorder="little", signed=False)
            out.append(decode_hw_event(f"{val256:064x}"))
        return out


# ---------------------------------------------------------------------------
# Hardware Control Helpers (JTAG-Flock & Fault-Lock Protected)
# ---------------------------------------------------------------------------
def beat256_to_bytes(val: int) -> bytes:
    return (val & ((1 << 256) - 1)).to_bytes(32, byteorder="little", signed=False)


def bytes_to_beat256(b: bytes) -> int:
    assert len(b) == 32
    return int.from_bytes(b, byteorder="little", signed=False)


def _check_fault_lock() -> None:
    fl = read_jtag_fault_lock()
    if fl is not None:
        raise RuntimeError(f"Persistent JTAG fault lock active: {fl}")


def run_ku5p_vio(build_dir: Path, action: str, hw_url: str = DEFAULT_HW_URL) -> Tuple[int, str, Dict[str, Any]]:
    _check_fault_lock()
    bit = build_dir / "af_board_core100g_pcie_phonon.bit"
    ltx = build_dir / "af_board_core100g_pcie_phonon.ltx"
    tcl = REPO_ROOT / "tcl/ku5p_phonon_program_vio.tcl"
    cmd = [
        VIVADO_BIN, "-mode", "batch", "-notrace", "-nojournal", "-nolog",
        "-source", str(tcl), "-tclargs", hw_url, str(bit), str(ltx), action,
    ]
    with jtag_flock(owner=f"ku5p_vio:{action}"):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    parsed: Dict[str, Any] = {}
    for line in out.splitlines():
        if line.startswith("USR_ACCESS="):
            parsed["USR_ACCESS"] = line.split("=", 1)[1].strip()
        if line.startswith("VIO_"):
            for tok in line.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    if v.isdigit():
                        parsed[k] = int(v)
                    else:
                        parsed[k] = v
    if parsed:
        parsed = decode_vio_mode_fields(parsed)
    return proc.returncode, out, parsed


def _parse_xsdb_mrd(stdout: str) -> Dict[int, int]:
    regs: Dict[int, int] = {}
    for line in stdout.splitlines():
        m = re.match(r"\s*([0-9A-Fa-f]+):\s+([0-9A-Fa-f]+)", line)
        if m:
            regs[int(m.group(1), 16)] = int(m.group(2), 16)
    return regs


def _t510_read_all(hw_url: str, owner: str = "t510_phonon_read") -> Dict[int, int]:
    tcl_text = "\n".join([
        f"connect -url {hw_url}",
        'targets -set -filter {name =~ "PSU"}',
        "configparams force-mem-access 1",
        "puts [mrd 0x80080000 32]",
        "puts [mrd 0xFFA50800 4]",
        "puts [mrd 0xFFA50C00 4]",
    ])
    res = run_safe_xsdb(tcl_text, allow_writes=False, owner=owner)
    if not res.get("ok", False):
        raise RuntimeError(f"T510 read failed: {res.get('errors')} {res.get('stderr')}")
    return _parse_xsdb_mrd(str(res.get("stdout", "")))


def _t510_write_regs(hw_url: str, writes: Sequence[Tuple[int, int]], owner: str = "t510_phonon_write") -> Dict[int, int]:
    lines = [
        f"connect -url {hw_url}",
        'targets -set -filter {name =~ "PSU"}',
        "configparams force-mem-access 1",
    ]
    for addr, val in writes:
        lines.append(f"mwr 0x{addr:08X} 0x{val & 0xFFFFFFFF:08X}")
    lines.extend([
        "after 50",
        "puts [mrd 0x80080000 32]",
        "puts [mrd 0xFFA50800 4]",
        "puts [mrd 0xFFA50C00 4]",
    ])
    res = run_safe_xsdb("\n".join(lines), allow_writes=True, owner=owner)
    if not res.get("ok", False):
        raise RuntimeError(f"T510 write failed: {res.get('errors')} {res.get('stderr')}")
    return _parse_xsdb_mrd(str(res.get("stdout", "")))


def _t510_safe_off_verified(hw_url: str, owner: str = "t510_phonon_safe_off") -> Tuple[bool, Dict[int, int]]:
    regs = _t510_write_regs(
        hw_url,
        [(T510_REG_PULSE_CTRL, 0x00000000), (T510_REG_CTRL, 0x00000000)],
        owner=owner,
    )
    ctrl = regs.get(T510_REG_CTRL, 0xFFFFFFFF)
    pctrl = regs.get(T510_REG_PULSE_CTRL, 0xFFFFFFFF)
    return (ctrl == 0 and pctrl == 0), regs


def _t510_extract_telemetry(regs: Dict[int, int]) -> Dict[str, Any]:
    pl_temp_c = sysmon_raw_to_c(regs.get(ADDR_PL_SYSMON_TEMP, 0))
    pl_vccint_v = sysmon_raw_to_v(regs.get(ADDR_PL_SYSMON_VCCINT, 0))
    ps_temp_c = sysmon_raw_to_c(regs.get(ADDR_PS_SYSMON_TEMP, 0))
    return {
        "ctrl": f"0x{regs.get(T510_REG_CTRL, 0):08X}",
        "pulse_ctrl": f"0x{regs.get(T510_REG_PULSE_CTRL, 0):08X}",
        "rfclk_100ms": regs.get(T510_REG_RFCLK, 0),
        "version": f"0x{regs.get(T510_REG_VERSION, 0):08X}",
        "l0_pkts": u64_pair(regs.get(T510_REG_L0_PKTS_LO, 0), regs.get(T510_REG_L0_PKTS_HI, 0)),
        "l1_pkts": u64_pair(regs.get(T510_REG_L1_PKTS_LO, 0), regs.get(T510_REG_L1_PKTS_HI, 0)),
        "cmac_udp_pkts": u64_pair(regs.get(T510_REG_CMAC_UDP_LO, 0), regs.get(T510_REG_CMAC_UDP_HI, 0)),
        "r3_drops": regs.get(T510_REG_R3_DROPS, 0),
        "cmac_stat": f"0x{regs.get(T510_REG_CMAC_STAT, 0):08X}",
        "sat_cnt": regs.get(T510_REG_TOTAL_SAT, 0),
        "rf_pulses_l0": regs.get(T510_REG_RF_PULSES_L0, 0),
        "rf_pulses_l1": regs.get(T510_REG_RF_PULSES_L1, 0),
        "pl_temp_c": round(pl_temp_c, 2),
        "pl_vccint_v": round(pl_vccint_v, 4),
        "ps_temp_c": round(ps_temp_c, 2),
    }


def _synth_rf_comb(ks: Sequence[int], seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    spec = np.zeros(N_DAC, dtype=np.complex128)
    idx = np.arange(len(ks), dtype=np.float64)
    phases = np.pi * (idx ** 2) / max(len(ks), 1) + rng.uniform(0, 0.01, len(ks))
    for m, k in enumerate(ks):
        spec[int(k) % N_DAC] = np.exp(1j * phases[m])
    return np.fft.ifft(spec) * N_DAC


def _build_rf_tone_grid(n_tones: int, k_offset: int = 0) -> Tuple[List[int], List[int], List[int]]:
    """Build n_tones well-spaced RF tones in Nyquist Zone 2 around 2.304 GHz.
    Returns (ks, pfb_bins, nco_steps)."""
    # Keep tones cleanly inside [-3200, +3200] DAC bins (within 1.704..2.904 GHz, far from Nyquist edges)
    ks = [int(round(v / 8.0)) * 8 + k_offset for v in np.linspace(-2400, 2400, n_tones)] if n_tones > 1 else [400 + k_offset]
    bins: List[int] = []
    steps: List[int] = []
    for k in ks:
        f_rf = F_NCO + k * DF_DAC
        f_alias = FS_ADC - f_rf
        b = int(round(f_alias / 1.5e6))
        f_off = f_alias - b * 1.5e6
        st = int(round(-f_off / FS_PFB * (1 << 24))) & 0xFFFFFF
        bins.append(b)
        steps.append(st)
    return ks, bins, steps


def _t510_write_dac_bram(hw_url: str, base_addr: int, iq_complex: np.ndarray, owner: str) -> None:
    """Write 16384 complex int16 samples to T510 DAC0 (0x80090000) or DAC1 (0x800A0000) under jtag_flock."""
    _check_fault_lock()
    assert len(iq_complex) == N_DAC
    peak = max(float(np.max(np.abs(iq_complex.real))), float(np.max(np.abs(iq_complex.imag))), 1e-12)
    scale = 26000.0 / peak
    i16 = np.clip(np.round(iq_complex.real * scale), -32767, 32767).astype("<i2")
    q16 = np.clip(np.round(iq_complex.imag * scale), -32767, 32767).astype("<i2")
    inter = np.empty(2 * N_DAC, dtype="<i2")
    inter[0::2] = i16
    inter[1::2] = q16
    with tempfile.NamedTemporaryFile("wb", suffix=".bin", delete=False) as bf:
        bf.write(inter.tobytes())
        bpath = bf.name
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
        tf.write(
            f"connect -url {hw_url}\n"
            'targets -set -filter {name =~ "PSU" && jtag_cable_serial =~ "*210279736335A*"}\n'
            "configparams force-mem-access 1\n"
            f"dow -data {bpath} 0x{base_addr:08X}\n"
        )
        tpath = tf.name
    try:
        with jtag_flock(owner=owner):
            proc = subprocess.run([DEFAULT_XSDB, tpath], capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(f"DAC BRAM load failed: {proc.stdout}\n{proc.stderr}")
    finally:
        os.unlink(bpath)
        os.unlink(tpath)


def _t510_program_ddc_tones(hw_url: str, line_id: int, bins: Sequence[int], steps: Sequence[int]) -> None:
    writes: List[Tuple[int, int]] = []
    for idx, (b, st) in enumerate(zip(bins, steps)):
        addr_w = ((line_id & 0xF) << 26) | ((int(b) & 0x3FF) << 16) | ((idx & 0x7F) << 3)
        writes.append((T510_REG_CFG_ADDR, addr_w))
        writes.append((T510_REG_CFG_STEP, int(st) & 0xFFFFFF))
    _t510_write_regs(hw_url, writes, owner=f"t510_ddc_cfg_l{line_id}")


def _send_xdma_packets(packets: Sequence[bytes]) -> float:
    t0 = time.monotonic()
    fd_h2c = os.open("/dev/xdma0_h2c_0", os.O_WRONLY)
    try:
        for p in packets:
            view = memoryview(p)
            sent = 0
            while sent < len(p):
                n = os.write(fd_h2c, view[sent:])
                if n <= 0:
                    raise OSError("short write to /dev/xdma0_h2c_0")
                sent += n
    finally:
        os.close(fd_h2c)
    return (time.monotonic() - t0) * 1000.0


def _build_ku5p_config_packets(
    channels: Sequence[ChannelConfig],
    fir_coeffs: Sequence[int],
    peak_win: int = 16,
    deadtime: int = 120,
    coinc_win_us: int = 20,
    coinc_min_hits: int = 3,
    glitch_max_width_us: int = 2,
) -> List[bytes]:
    packets: List[bytes] = []
    fir_word = 0
    for k, c in enumerate(fir_coeffs):
        fir_word |= _u(c, 16) << (k * 16)
    packets.append(beat256_to_bytes(make_hdr_beat(flags=0xC002)) + beat256_to_bytes(fir_word))

    coinc_word = (
        _u(peak_win, 8)
        | (_u(deadtime, 8) << 8)
        | (_u(coinc_win_us, 16) << 16)
        | (_u(coinc_min_hits, 8) << 32)
        | (_u(glitch_max_width_us, 8) << 40)
    )
    packets.append(beat256_to_bytes(make_hdr_beat(flags=0xC003)) + beat256_to_bytes(coinc_word))

    buf = bytearray(beat256_to_bytes(make_hdr_beat(flags=0xC001)))
    for c in channels:
        w = (
            _u(c.ch_id, 16)
            | (_u(c.cos_q15, 16) << 16)
            | (_u(c.sin_q15, 16) << 32)
            | (_u(c.i0, 32) << 64)
            | (_u(c.q0, 32) << 96)
            | (_u(c.threshold, 32) << 128)
        )
        buf.extend(beat256_to_bytes(w))
    packets.append(bytes(buf))
    return packets


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------
def build_hil_packets() -> Tuple[List[bytes], List[dict]]:
    n_per_line = 128
    n_samples = 1100
    tsteps_per_pkt = 4
    channels: List[ChannelConfig] = []
    idx = 0
    for line_id in (0, 1):
        for _ in range(n_per_line):
            ang = (idx * 23.0) * math.pi / 180.0
            channels.append(
                ChannelConfig(
                    ch_id=idx,
                    line_id=line_id,
                    i0=100000 - idx * 1200,
                    q0=-80000 + idx * 900,
                    cos_q15=int(round(math.cos(ang) * 32767)),
                    sin_q15=int(round(math.sin(ang) * 32767)),
                    threshold=25000,
                )
            )
            idx += 1

    fir_coeffs = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=35.0)
    pulses = [
        InjectedPulse(kind="single", t0_us=100, channels=[2], amp=80000.0, tau_rise_us=2.0, tau_decay_us=40.0),
        InjectedPulse(
            kind="phonon_burst", t0_us=350, channels=[1, 3, 5, 129, 132], amp=95000.0,
            tau_rise_us=2.5, tau_decay_us=45.0, prop_delay_us=[0, 2, 5, 9, 12],
        ),
        InjectedPulse(kind="glitch", t0_us=680, channels=[134], amp=450000.0),
        InjectedPulse(
            kind="phonon_burst", t0_us=820, channels=[0, 4, 63, 127, 128, 159, 192, 255], amp=105000.0,
            tau_rise_us=1.8, tau_decay_us=35.0, prop_delay_us=[0, 2, 4, 6, 8, 10, 12, 15],
        ),
    ]
    iq = generate_iq_stream(n_samples=n_samples, channels=channels, pulses=pulses, noise_sigma=800.0, seed=42)
    model = Ku5pPhononPipelineModel(
        channels=channels, fir_coeffs=fir_coeffs, fir_shift=14, peak_win=16,
        deadtime=80, coinc_win_us=20, coinc_min_hits=3, glitch_max_width_us=2,
    )
    ref_events = model.run_all(iq)

    packets = _build_ku5p_config_packets(channels, fir_coeffs, peak_win=16, deadtime=80, coinc_win_us=20, coinc_min_hits=3, glitch_max_width_us=2)
    packets.append(beat256_to_bytes(make_hdr_beat(flags=0x0003, n_chans=1000, n_tsteps=1)) + beat256_to_bytes(0xDEADBEEF))

    seq = [0, 0]
    for t_base in range(0, n_samples, tsteps_per_pkt):
        for line_id in (0, 1):
            ch_off = line_id * n_per_line
            pbuf = bytearray(
                beat256_to_bytes(
                    make_hdr_beat(
                        flags=0x0004, stream_id=line_id, cfg_epoch=1, seq_num=seq[line_id],
                        base_idx=t_base, chan_offset=ch_off, n_chans=n_per_line, n_tsteps=tsteps_per_pkt,
                    )
                )
            )
            seq[line_id] += 1
            flat_iq = [iq[ch_id][t_base + dt] for dt in range(tsteps_per_pkt) for ch_id in range(ch_off, ch_off + n_per_line)]
            for b in range(len(flat_iq) // 4):
                w = 0
                for s in range(4):
                    ii, qq = flat_iq[b * 4 + s]
                    w |= _u(ii, 32) << (s * 64)
                    w |= _u(qq, 32) << (s * 64 + 32)
                pbuf.extend(beat256_to_bytes(w))
            packets.append(bytes(pbuf))

    ref_dicts = [
        {
            "ch_id": e.ch_id, "line_id": e.line_id, "ev_class": e.ev_class,
            "trig_idx": e.trig_idx, "peak_idx": e.peak_idx, "peak_val": e.peak_val,
            "rise_us": e.rise_us, "width_us": e.width_us, "raw_width_us": e.raw_width_us,
            "coinc_hits": e.coinc_hits, "dt_us": e.dt_from_first_us, "sat": int(e.saturated),
            "burst_id": e.burst_id,
        }
        for e in ref_events
    ]
    return packets, ref_dicts


def cmd_ku5p_hil(args: argparse.Namespace) -> int:
    build_dir = Path(args.ku5p_build)
    action = "program_pcie" if args.reprogram else "phonon_reset"
    rc, out, vio0 = run_ku5p_vio(build_dir, action, args.hw_url)
    print(f"[KU5P {action}] rc={rc} USR_ACCESS={vio0.get('USR_ACCESS')} lnk={vio0.get('lnk')} rstn={vio0.get('rstn')}")
    if rc != 0:
        print(out[-2000:])
        return rc

    packets, ref_events = build_hil_packets()
    expected_n = len(ref_events)
    rx_events: List[dict] = []
    rx_err: List[str] = []
    stop_evt = threading.Event()

    def reader_thread() -> None:
        try:
            fd_c2h = os.open("/dev/xdma0_c2h_0", os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            rx_err.append(f"open c2h failed: {exc}")
            return
        try:
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                if stop_evt.is_set() and len(rx_events) >= expected_n:
                    break
                r, _, _ = select.select([fd_c2h], [], [], 0.2)
                if not r:
                    if stop_evt.is_set() and len(rx_events) >= expected_n:
                        break
                    continue
                try:
                    data = os.read(fd_c2h, 4096)
                except (BlockingIOError, TimeoutError):
                    if stop_evt.is_set():
                        break
                    continue
                except OSError as exc:
                    if exc.errno == 110:
                        if stop_evt.is_set():
                            break
                        continue
                    raise
                if not data:
                    continue
                for off in range(0, len(data), 32):
                    chunk = data[off : off + 32]
                    if len(chunk) == 32:
                        rx_events.append(decode_hw_event(f"{bytes_to_beat256(chunk):064x}"))
                if stop_evt.is_set() and len(rx_events) >= expected_n:
                    break
        except Exception as exc:  # noqa: BLE001
            rx_err.append(f"c2h read failed: {exc}")
        finally:
            os.close(fd_c2h)

    t_rx = threading.Thread(target=reader_thread, daemon=True)
    t_rx.start()
    time.sleep(0.1)

    t_tx_ms = _send_xdma_packets(packets)
    time.sleep(0.2)
    # Pulse flush to guarantee no stranded events, then check for extra events
    run_ku5p_vio(build_dir, "phonon_flush", args.hw_url)
    time.sleep(0.2)
    stop_evt.set()
    t_rx.join(timeout=args.timeout + 1.0)

    rc_v, _, vio_post = run_ku5p_vio(build_dir, "read", args.hw_url)
    print(f"[HIL TX] Sent {len(packets)} packets in {t_tx_ms:.2f} ms")
    print(f"[KU5P VIO POST] rc={rc_v} {json.dumps(vio_post, sort_keys=True)}")
    if rx_err:
        print(f"[HIL RX ERROR] {rx_err}")
        return 3

    bid_ok, bid_errs = verify_burst_ids(rx_events)
    mismatches = 0
    for i in range(max(len(rx_events), expected_n)):
        got = rx_events[i] if i < len(rx_events) else None
        ref = ref_events[i] if i < len(ref_events) else None
        if got is None or ref is None:
            mismatches += 1
            continue
        ok = (
            got["magic"] == 0xAF20
            and got["ch_id"] == ref["ch_id"]
            and got["line_id"] == ref["line_id"]
            and got["ev_class"] == ref["ev_class"]
            and got["trig_idx"] == ref["trig_idx"]
            and got["peak_idx"] == ref["peak_idx"]
            and got["peak_val"] == ref["peak_val"]
            and got["rise_us"] == ref["rise_us"]
            and got["width_us"] == ref["width_us"]
            and got["raw_width_us"] == ref["raw_width_us"]
            and got["coinc_hits"] == ref["coinc_hits"]
            and got["dt_from_first_us"] == ref["dt_us"]
            and int(got["saturated"]) == ref["sat"]
        )
        if not ok:
            mismatches += 1

    # Strict P1 post-checks on VIO: cfg_ack==258 (1 FIR + 1 coinc + 256 ch), ph_bad==1 (legacy counterexample), ph_drop==0, ph_trig==expected_n
    vio_ok = (
        rc_v == 0
        and vio_post.get("ph_cfg") == 258
        and vio_post.get("ph_bad") == 1
        and vio_post.get("ph_drop") == 0
        and vio_post.get("ph_trig") == expected_n
        and vio_post.get("overload", 0) == 0
    )
    if mismatches == 0 and len(rx_events) == expected_n and bid_ok and vio_ok:
        print(f"KU5P_LIVE_SILICON_HIL_PASS ({expected_n}/{expected_n} bit-exact 0xAF20 events, cfg_ack=258, bad_counterexample=1)")
        return 0
    print(f"KU5P_LIVE_SILICON_HIL_FAIL (mismatches={mismatches}, rx={len(rx_events)}, exp={expected_n}, bid_ok={bid_ok}, bid_errs={bid_errs}, vio_ok={vio_ok})")
    return 1


def cmd_t510_bringup(args: argparse.Namespace) -> int:
    _check_fault_lock()
    build_dir = Path(args.t510_build)
    xsa = build_dir / "t510_phonon_2x128.xsa"
    psu_init = build_dir / "psu_init.tcl"
    if not psu_init.exists():
        with zipfile.ZipFile(xsa, "r") as zf:
            zf.extract("psu_init.tcl", path=build_dir)
    tcl = REPO_ROOT / "tcl/t510_phonon_2x128_bringup.tcl"
    cmd = [DEFAULT_XSDB, str(tcl), str(build_dir)]
    with jtag_flock(owner="t510_phonon_bringup"):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    return proc.returncode


def cmd_t510_status(args: argparse.Namespace) -> int:
    regs = _t510_read_all(args.hw_url, owner="t510_phonon_status")
    print(json.dumps(_t510_extract_telemetry(regs), sort_keys=True))
    return 0


def cmd_t510_safe_off(args: argparse.Namespace) -> int:
    ok, regs = _t510_safe_off_verified(args.hw_url, owner="t510_phonon_safe_off")
    tel = _t510_extract_telemetry(regs)
    print(f"T510_SAFE_OFF ok={ok} {json.dumps(tel, sort_keys=True)}")
    return 0 if ok else 1


def _make_ctrl_word(n_tones_per_line: int, cfg_epoch: int, dac_play: bool = True, dsp_rst: bool = False, stream_en: bool = True) -> int:
    """Build T510 CTRL word:
    [0]=dac_play, [3]=stream_en, [4]=dsp_rst, [8:7]=2'b11 (both lines),
    [15:10]=ch_mask[7:2] mode_code (0=128, 1=16, 2=64), [23:16]=cfg_epoch."""
    if n_tones_per_line <= 16:
        mode_code = 1
    elif n_tones_per_line <= 64:
        mode_code = 2
    else:
        mode_code = 0
    w = ((cfg_epoch & 0xFF) << 16) | ((mode_code & 0x7) << 10) | (0x3 << 7)
    if dac_play:
        w |= 0x01
    if stream_en:
        w |= 0x08
    if dsp_rst:
        w |= 0x10
    return w


def cmd_t510_stream(args: argparse.Namespace) -> int:
    """P1-hardened 2x16 -> 2x64 -> 2x128 @ 1.000 MS/s digital capacity & exact conservation soak."""
    stages = [
        ("2x16", 16, 1, args.short_sec),
        ("2x64", 64, 2, args.short_sec),
        ("2x128", 128, 3, args.full_sec),
    ]
    ku5p_build = Path(args.ku5p_build)
    stop_flag = {"manual": False}

    def _sig_handler(signum: int, _frame: Any) -> None:
        stop_flag["manual"] = True

    prev_int = signal.signal(signal.SIGINT, _sig_handler)
    prev_term = signal.signal(signal.SIGTERM, _sig_handler)
    all_ok = True
    try:
        for name, n_tones, epoch, dur_s in stages:
            guard = GuardrailState()
            if stop_flag["manual"] or MANUAL_STOP_FILE.exists():
                stop_flag["manual"] = True
                all_ok = False
                break
            rc, out, vio0 = run_ku5p_vio(ku5p_build, "phonon_reset", args.hw_url)
            if rc != 0:
                print(f"[{name}] KU5P reset failed: {out[-500:]}")
                all_ok = False
                break

            # Program high trigger thresholds on all 256 channels for pure digital capacity soak
            # (no C2H reader is attached during t510-stream, so prevent uncalibrated noise triggers from filling C2H FIFO)
            soak_chans = [
                ChannelConfig(ch_id=c, line_id=c // 128, i0=0, q0=0, cos_q15=32767, sin_q15=0, threshold=0x3FFF_FFFF)
                for c in range(256)
            ]
            soak_fir = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=35.0)
            _send_xdma_packets(_build_ku5p_config_packets(soak_chans, soak_fir))

            ctrl_rst = _make_ctrl_word(n_tones, epoch, dac_play=False, dsp_rst=True, stream_en=False)
            ctrl_run = _make_ctrl_word(n_tones, epoch, dac_play=False, dsp_rst=False, stream_en=True)
            # Snapshot quiescent pre-start counters BEFORE enabling stream_en (avoid 50ms post-write lag!)
            r_pre = _t510_write_regs(args.hw_url, [(T510_REG_PULSE_CTRL, 0), (T510_REG_CTRL, ctrl_rst)], owner=f"t510_rst_{name}")
            t0_tel = _t510_extract_telemetry(r_pre)
            r_start = _t510_write_regs(args.hw_url, [(T510_REG_CTRL, ctrl_run)], owner=f"t510_start_{name}")
            t_start = time.monotonic()
            start_tel = _t510_extract_telemetry(r_start)
            guard.update(start_tel["pl_temp_c"], start_tel["pl_vccint_v"], start_tel["ps_temp_c"], t_start)

            # Periodic thermal/VCCINT & manual-stop polling every <= 5 s (strictly < 15 s stale limit)
            while (time.monotonic() - t_start) < dur_s:
                if stop_flag["manual"] or MANUAL_STOP_FILE.exists():
                    stop_flag["manual"] = True
                    break
                rem = dur_s - (time.monotonic() - t_start)
                time.sleep(min(5.0, max(0.2, rem)))
                r_mid = _t510_read_all(args.hw_url, owner=f"t510_poll_{name}")
                mtel = _t510_extract_telemetry(r_mid)
                ok_g, abort_msg = guard.update(mtel["pl_temp_c"], mtel["pl_vccint_v"], mtel["ps_temp_c"], time.monotonic())
                if not ok_g:
                    print(f"[{name}] GUARDRAIL ABORT: {abort_msg}")
                    break

            # Stop T510 cleanly BEFORE final snapshot so counts are strictly same-window & drained!
            safe_ok, r_end = _t510_safe_off_verified(args.hw_url, owner=f"t510_stop_{name}")
            elapsed = time.monotonic() - t_start
            time.sleep(0.15)  # Allow in-flight 100GbE frames (<1 ms) to drain through KU5P
            rc2, _, vio1 = run_ku5p_vio(ku5p_build, "read", args.hw_url)

            end_tel = _t510_extract_telemetry(r_end)
            d_l0 = end_tel["l0_pkts"] - t0_tel["l0_pkts"]
            d_l1 = end_tel["l1_pkts"] - t0_tel["l1_pkts"]
            d_udp = end_tel["cmac_udp_pkts"] - t0_tel["cmac_udp_pkts"]
            cmac_stat = r_end.get(T510_REG_CMAC_STAT, 0)

            stage_ok, failures = reconcile_window_counts(
                t510_d_l0=d_l0,
                t510_d_l1=d_l1,
                t510_d_udp=d_udp,
                t510_drops=end_tel["r3_drops"],
                t510_cmac_stat=cmac_stat,
                ku5p_vio={k: int(v) for k, v in vio1.items() if isinstance(v, int)},
                n_chans_per_pkt=n_tones,
                tsteps_per_pkt=4,
                safe_off_ok=(safe_ok and rc2 == 0),
                guardrail_abort=guard.abort_reason,
                manual_stop=stop_flag["manual"],
            )
            rec = {
                "stage": name, "n_tones_per_line": n_tones, "elapsed_s": round(elapsed, 3),
                "t510_d_l0": d_l0, "t510_d_l1": d_l1, "t510_d_udp": d_udp,
                "t510_drops": end_tel["r3_drops"], "t510_cmac_stat": end_tel["cmac_stat"],
                "pl_temp_c": end_tel["pl_temp_c"], "pl_vccint_v": end_tel["pl_vccint_v"],
                "ps_temp_c": end_tel["ps_temp_c"], "max_pl_temp_c": round(guard.max_pl_temp_c, 2),
                "min_pl_vccint_v": round(guard.min_pl_vccint_v, 4),
                "ku5p_uok": vio1.get("uok"), "ku5p_br_in": vio1.get("br_in"),
                "ku5p_br_out": vio1.get("br_out"), "ku5p_ph_pkts": vio1.get("ph_pkts"),
                "ku5p_ph_samp": vio1.get("ph_samp"), "ku5p_ph_drop": vio1.get("ph_drop"),
                "ku5p_seq_gaps": vio1.get("seq_gaps"), "ku5p_overload": vio1.get("overload"),
                "ok": stage_ok, "failures": failures,
            }
            print(f"[STAGE {name}] {json.dumps(rec, sort_keys=True)}")
            if not stage_ok:
                all_ok = False
                break
    finally:
        signal.signal(signal.SIGINT, prev_int)
        signal.signal(signal.SIGTERM, prev_term)
        try:
            ok_f, r_f = _t510_safe_off_verified(args.hw_url, owner="t510_phonon_finally_off")
            ftel = _t510_extract_telemetry(r_f)
            print(f"[FINALLY SAFE_OFF] ok={ok_f} ctrl={ftel['ctrl']} pctrl={ftel['pulse_ctrl']} pl_temp_c={ftel['pl_temp_c']} pl_vccint_v={ftel['pl_vccint_v']}")
            if not ok_f:
                all_ok = False
        except Exception as exc:
            print(f"[FINALLY SAFE_OFF ERROR] {exc}", file=sys.stderr)
            all_ok = False
    print("T510_KU5P_LIVE_STREAM_PASS" if all_ok else "T510_KU5P_LIVE_STREAM_FAIL")
    return 0 if all_ok else 1


def cmd_rf_loopback(args: argparse.Namespace) -> int:
    """P6 Real DAC0/DAC1 -> Physical Coax Loopback -> ADC0/ADC1 -> 100GbE -> KU5P -> PCIe Closed Loop
    with 1-to-1 Paired Raw 1.000 MS/s I/Q Waveform Capture (vio_cmd[27]=1)."""
    _check_fault_lock()
    ku5p_build = Path(args.ku5p_build)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    n_tones = args.tones_per_line
    pkt_chans = 16 if n_tones <= 16 else (64 if n_tones <= 64 else 128)

    guard = GuardrailState()
    stop_flag = {"manual": False}

    def _sig_handler(signum: int, _frame: Any) -> None:
        stop_flag["manual"] = True

    prev_int = signal.signal(signal.SIGINT, _sig_handler)
    prev_term = signal.signal(signal.SIGTERM, _sig_handler)
    all_ok = False
    telemetry_log: List[Dict[str, Any]] = []

    try:
        # 1. Synthesize & load multi-tone RF combs into DAC0 (Line 0) & DAC1 (Line 1) BRAM
        ks0, bins0, steps0 = _build_rf_tone_grid(n_tones, k_offset=0)
        ks1, bins1, steps1 = _build_rf_tone_grid(n_tones, k_offset=16)
        print(f"[RF_LOOPBACK] Loading {n_tones} tones/line (pkt_chans={pkt_chans}) into DAC0/DAC1 BRAM...")
        _t510_write_dac_bram(args.hw_url, 0x80090000, _synth_rf_comb(ks0, seed=42), owner="rf_load_dac0")
        _t510_write_dac_bram(args.hw_url, 0x800A0000, _synth_rf_comb(ks1, seed=84), owner="rf_load_dac1")
        _t510_program_ddc_tones(args.hw_url, 0, bins0, steps0)
        _t510_program_ddc_tones(args.hw_url, 1, bins1, steps1)

        # 2. Baseline calibration capture (0.25 s unpulsed RF @ g_base) via KU5P raw_tee_en=1
        print("[RF_LOOPBACK] Running 0.25s live RF baseline calibration (unpulsed)...")
        rc, _, _ = run_ku5p_vio(ku5p_build, "phonon_reset_raw_tee", args.hw_url)
        if rc != 0:
            raise RuntimeError("KU5P phonon_reset_raw_tee failed during baseline calibration")
        # Push high-threshold config before calibration so 0 spurious events starve raw_tee
        cal_init_chans = [
            ChannelConfig(ch_id=c, line_id=c // 128, i0=0, q0=0, cos_q15=32767, sin_q15=0, threshold=0x3FFF_FFFF)
            for c in range(256)
        ]
        cal_init_fir = design_phonon_matched_fir(n_taps=16, tau_rise_us=float(args.rise_us), tau_decay_us=35.0)
        _send_xdma_packets(_build_ku5p_config_packets(cal_init_chans, cal_init_fir))
        time.sleep(0.05)

        cal_cap = FastC2hCapture(active_tones=n_tones, cal_mode=True)
        cal_cap.start()
        time.sleep(0.05)

        # Configure g_base gain with pulse_en=1, period=0, amp=0 so calibration uses the EXACT
        # gen_dac_mod gain (g_base) and 4-cycle pipeline latency as the pulsed run (zero step/phase jump!)
        cal_gain_word = (0 << 16) | (args.g_base & 0xFFFF)
        gain_word = ((args.pulse_amp & 0xFFFF) << 16) | (args.g_base & 0xFFFF)
        ctrl_rst_cal = _make_ctrl_word(pkt_chans, cfg_epoch=1, dac_play=True, dsp_rst=True, stream_en=False)
        ctrl_run_cal = _make_ctrl_word(pkt_chans, cfg_epoch=1, dac_play=True, dsp_rst=False, stream_en=True)
        _t510_write_regs(args.hw_url, [
            (T510_REG_PULSE_PERIOD, 0),
            (T510_REG_PULSE_T0_L0, 1000),
            (T510_REG_PULSE_T0_L1, 1000 + args.delay_l1_us),
            (T510_REG_PULSE_GAIN, cal_gain_word),
            (T510_REG_PULSE_CTRL, 0x00000001),
            (T510_REG_CTRL, ctrl_rst_cal),
        ], owner="rf_cal_prep")
        ctrl_pause_cal = _make_ctrl_word(pkt_chans, cfg_epoch=1, dac_play=True, dsp_rst=False, stream_en=False)
        _t510_write_regs(args.hw_url, [(T510_REG_CTRL, ctrl_run_cal)], owner="rf_cal_start")
        time.sleep(0.25)
        # Stop AIO capture BEFORE pausing T510 so all 64 inflight C2H descriptors drain in <1 ms!
        cal_cap.stop(timeout=5.0)
        # Pause stream_en ONLY while keeping dac_play=1 & dsp_rst=0 so DAC-BRAM + PFB/FFT phase stays 100% locked!
        _t510_write_regs(args.hw_url, [(T510_REG_CTRL, ctrl_pause_cal)], owner="rf_cal_pause")
        time.sleep(0.1)

        # Compute live per-channel baseline (i0, q0), inward-dip tangent (cos_q15, sin_q15), & threshold
        channels: List[ChannelConfig] = []
        cal_summary: Dict[int, Dict[str, Any]] = {}
        for line_id in (0, 1):
            for local_ch in range(pkt_chans):
                ch_id = line_id * 128 + local_ch
                n_cal = int(cal_cap.cal_len[ch_id])
                if local_ch < n_tones and n_cal >= 32:
                    arr_i = cal_cap.cal_i[ch_id, :n_cal].astype(np.float64)
                    arr_q = cal_cap.cal_q[ch_id, :n_cal].astype(np.float64)
                    i0 = int(round(float(np.mean(arr_i))))
                    q0 = int(round(float(np.mean(arr_q))))
                    mag = math.hypot(i0, q0)
                    # Negative pulse_amp dips carrier amplitude toward origin -> project along (-i0, -q0) / |z0|
                    sign = -1.0 if args.pulse_amp < 0 else 1.0
                    ux = sign * (i0 / max(mag, 1.0))
                    uy = sign * (q0 / max(mag, 1.0))
                    cos_q15 = max(-32767, min(32767, int(round(ux * 32767))))
                    sin_q15 = max(-32767, min(32767, int(round(uy * 32767))))
                    proj_noise = (arr_i - i0) * ux + (arr_q - q0) * uy
                    sigma = float(np.std(proj_noise))
                    expected_dip = mag * abs(args.pulse_amp) / max(args.g_base, 1)
                    # Set threshold at ~35% of expected RF dip, floored at 10*sigma so 0 false alarms
                    thresh = int(max(expected_dip * 0.35, sigma * 10.0, 300.0))
                    cal_summary[ch_id] = {
                        "i0": i0, "q0": q0, "mag": round(mag, 1), "sigma": round(sigma, 1),
                        "expected_dip": round(expected_dip, 1), "threshold": thresh, "n_cal": n_cal,
                    }
                else:
                    i0, q0, cos_q15, sin_q15, thresh = 0, 0, 32767, 0, 0x70000000
                channels.append(ChannelConfig(ch_id=ch_id, line_id=line_id, i0=i0, q0=q0, cos_q15=cos_q15, sin_q15=sin_q15, threshold=thresh))

        print(f"[RF_LOOPBACK] Calibrated {len(cal_summary)} active RF channels (cal_pkts={cal_cap.ctx.fast_iq_pkts}):")
        for cid, cs in sorted(cal_summary.items())[:8]:
            print(f"  ch={cid:3d} |z0|={cs['mag']:.0f} sigma={cs['sigma']:.0f} exp_dip={cs['expected_dip']:.0f} thr={cs['threshold']}")
        if len(cal_summary) < 2 * n_tones:
            raise RuntimeError(f"RF baseline calibration missing active channels: got {len(cal_summary)}/{2*n_tones}")

        # 3. Reset KU5P (with raw_tee=1) & push live-calibrated 0xC002/0xC003/0xC001 config over XDMA H2C
        rc, _, _ = run_ku5p_vio(ku5p_build, "phonon_reset_raw_tee", args.hw_url)
        if rc != 0:
            raise RuntimeError("KU5P phonon_reset_raw_tee failed before RF capture")
        fir_coeffs = design_phonon_matched_fir(n_taps=16, tau_rise_us=float(args.rise_us), tau_decay_us=35.0)
        cfg_pkts = _build_ku5p_config_packets(
            channels, fir_coeffs, peak_win=16, deadtime=180, coinc_win_us=20,
            coinc_min_hits=min(3, 2 * n_tones), glitch_max_width_us=2,
        )
        _send_xdma_packets(cfg_pkts)
        time.sleep(0.1)
        expected_cfg_writes = 2 + len(channels)
        _, _, vio_cfg = run_ku5p_vio(ku5p_build, "read", args.hw_url)
        print(f"[RF_LOOPBACK] KU5P cfg ACK: got={vio_cfg.get('ph_cfg')} exp={expected_cfg_writes}")

        # 4. Launch native C real-time C2H dual-output (FAST_IQ + 0xAF20) demuxer & start pulsed RF loopback
        live_cap = FastC2hCapture(active_tones=n_tones, pre_us=50, post_us=270, max_events=250000, max_pairs=200, cal_mode=False)
        live_cap.start()
        time.sleep(0.05)

        pulse_ctrl = 0x1 | ((args.rise_us & 0xFF) << 8) | ((args.decay_shift & 0xF) << 16) | (1 << 20)
        ctrl_rst = _make_ctrl_word(pkt_chans, cfg_epoch=2, dac_play=True, dsp_rst=False, stream_en=False)
        ctrl_run = _make_ctrl_word(pkt_chans, cfg_epoch=2, dac_play=True, dsp_rst=False, stream_en=True)
        r_pre = _t510_write_regs(args.hw_url, [
            (T510_REG_PULSE_PERIOD, args.period_us),
            (T510_REG_PULSE_T0_L0, 500),
            (T510_REG_PULSE_T0_L1, 500 + args.delay_l1_us),
            (T510_REG_PULSE_GAIN, gain_word),
            (T510_REG_PULSE_CTRL, pulse_ctrl),
            (T510_REG_CTRL, ctrl_rst),
        ], owner="rf_run_prep")
        t0_tel = _t510_extract_telemetry(r_pre)
        r_start = _t510_write_regs(args.hw_url, [(T510_REG_CTRL, ctrl_run)], owner="rf_run_start")
        t_start = time.monotonic()
        start_tel = _t510_extract_telemetry(r_start)
        guard.update(start_tel["pl_temp_c"], start_tel["pl_vccint_v"], start_tel["ps_temp_c"], t_start)
        telemetry_log.append({"t_s": 0.0, **start_tel})

        while (time.monotonic() - t_start) < args.duration:
            if stop_flag["manual"] or MANUAL_STOP_FILE.exists():
                stop_flag["manual"] = True
                break
            rem = args.duration - (time.monotonic() - t_start)
            time.sleep(min(5.0, max(0.2, rem)))
            r_mid = _t510_read_all(args.hw_url, owner="rf_run_poll")
            mtel = _t510_extract_telemetry(r_mid)
            now_s = time.monotonic()
            telemetry_log.append({"t_s": round(now_s - t_start, 2), **mtel})
            ok_g, abort_msg = guard.update(mtel["pl_temp_c"], mtel["pl_vccint_v"], mtel["ps_temp_c"], now_s)
            if not ok_g:
                print(f"[RF_LOOPBACK] GUARDRAIL ABORT: {abort_msg}")
                break

        # 5. Clean stop T510 -> pulse KU5P flush -> drain C2H -> final VIO & exact reconciliation
        safe_ok, r_end = _t510_safe_off_verified(args.hw_url, owner="rf_run_stop")
        elapsed = time.monotonic() - t_start
        time.sleep(0.2)
        run_ku5p_vio(ku5p_build, "phonon_flush_raw_tee", args.hw_url)
        time.sleep(0.25)
        ev_before_post = int(live_cap.ctx.ev_count)
        time.sleep(0.2)
        post_extra = int(live_cap.ctx.ev_count) - ev_before_post
        # Snapshot final KU5P VIO BEFORE silent AIO descriptor drain
        rc_v, _, vio_end = run_ku5p_vio(ku5p_build, "read", args.hw_url)
        # Freeze C parser stats & drain remaining inflight AIO descriptors cleanly with a brief silent burst
        live_cap.stop_flag.value = 1
        ctrl_drain = _make_ctrl_word(pkt_chans, cfg_epoch=3, dac_play=False, dsp_rst=False, stream_en=True)
        _t510_write_regs(args.hw_url, [(T510_REG_PULSE_CTRL, 0), (T510_REG_CTRL, ctrl_drain)], owner="rf_aio_drain_on")
        live_cap.stop(timeout=5.0)
        drain_off_ok, _ = _t510_safe_off_verified(args.hw_url, owner="rf_aio_drain_off")
        safe_ok = safe_ok and drain_off_ok
        rx_err = [f"c2h_fast_rc={live_cap.rc},errno={live_cap.ctx.last_errno}"] if live_cap.rc != 0 else []
        hw_events = live_cap.decode_events()
        end_tel = _t510_extract_telemetry(r_end)
        d_l0 = end_tel["l0_pkts"] - t0_tel["l0_pkts"]
        d_l1 = end_tel["l1_pkts"] - t0_tel["l1_pkts"]
        d_udp = end_tel["cmac_udp_pkts"] - t0_tel["cmac_udp_pkts"]
        bid_ok, bid_errs = verify_burst_ids(hw_events)

        rec_ok, failures = reconcile_window_counts(
            t510_d_l0=d_l0, t510_d_l1=d_l1, t510_d_udp=d_udp,
            t510_drops=end_tel["r3_drops"], t510_cmac_stat=r_end.get(T510_REG_CMAC_STAT, 0),
            ku5p_vio={k: int(v) for k, v in vio_end.items() if isinstance(v, int)},
            n_chans_per_pkt=pkt_chans, tsteps_per_pkt=4,
            expected_cfg_writes=expected_cfg_writes,
            host_ev_count=int(live_cap.ctx.ev_count),
            post_drain_extra_events=post_extra,
            raw_tee_enabled=True,
            safe_off_ok=(safe_ok and rc_v == 0),
            guardrail_abort=guard.abort_reason,
            manual_stop=stop_flag["manual"],
        )
        if not bid_ok:
            failures.extend(bid_errs)
        if rx_err:
            failures.append(f"c2h_rx_err:{rx_err}")
        if int(live_cap.ctx.unknown_beats) != 0:
            failures.append(f"c2h_unknown_beats={int(live_cap.ctx.unknown_beats)}")
        if int(live_cap.ctx.ev_count) == 0:
            failures.append("zero_rf_phonon_events_detected")

        # Save paired raw I/Q waveforms & events (up to 200 paired records cleanly in .npz)
        n_pairs = int(live_cap.ctx.pair_count)
        full_pairs = int(np.sum(live_cap.pair_nsamp[:n_pairs] >= 300)) if n_pairs > 0 else 0
        (out_dir / "events.jsonl").write_text(
            "\n".join(json.dumps(e, sort_keys=True) for e in hw_events) + ("\n" if hw_events else ""),
            encoding="utf-8",
        )
        (out_dir / "telemetry.jsonl").write_text(
            "\n".join(json.dumps(t, sort_keys=True) for t in telemetry_log) + "\n",
            encoding="utf-8",
        )
        if n_pairs > 0:
            np.savez_compressed(
                out_dir / "paired_waveforms.npz",
                event_ch=live_cap.pair_ch[:n_pairs].astype(np.int32),
                event_trig_idx=live_cap.pair_trig[:n_pairs].astype(np.int64),
                event_class=live_cap.pair_cls[:n_pairs].astype(np.int32),
                event_peak_val=live_cap.pair_peak[:n_pairs].astype(np.int32),
                n_samples=live_cap.pair_nsamp[:n_pairs].astype(np.int32),
                i_raw=live_cap.pair_i[:n_pairs].astype(np.int32),
                q_raw=live_cap.pair_q[:n_pairs].astype(np.int32),
            )

        all_ok = rec_ok and len(failures) == 0
        summary = {
            "status": "RF_LOOPBACK_PASS" if all_ok else "RF_LOOPBACK_FAIL",
            "tones_per_line": n_tones, "pkt_chans": pkt_chans, "elapsed_s": round(elapsed, 3),
            "t510_rf_pulses_l0": end_tel["rf_pulses_l0"], "t510_rf_pulses_l1": end_tel["rf_pulses_l1"],
            "t510_d_l0": d_l0, "t510_d_l1": d_l1, "t510_d_udp": d_udp,
            "c2h_fast_iq_pkts": int(live_cap.ctx.fast_iq_pkts), "c2h_hw_events": int(live_cap.ctx.ev_count),
            "c2h_unknown_beats": int(live_cap.ctx.unknown_beats),
            "paired_waveforms_saved": n_pairs, "paired_waveforms_ge_300us": full_pairs,
            "max_pl_temp_c": round(guard.max_pl_temp_c, 2), "min_pl_vccint_v": round(guard.min_pl_vccint_v, 4),
            "max_ps_temp_c": round(guard.max_ps_temp_c, 2),
            "ku5p_vio_end": vio_end, "calibration": cal_summary, "failures": failures,
        }
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in summary.items() if k != "calibration"}, indent=2, sort_keys=True))
    finally:
        signal.signal(signal.SIGINT, prev_int)
        signal.signal(signal.SIGTERM, prev_term)
        try:
            ok_f, r_f = _t510_safe_off_verified(args.hw_url, owner="rf_finally_off")
            ftel = _t510_extract_telemetry(r_f)
            print(f"[FINALLY SAFE_OFF] ok={ok_f} ctrl={ftel['ctrl']} pctrl={ftel['pulse_ctrl']} pl_temp_c={ftel['pl_temp_c']} pl_vccint_v={ftel['pl_vccint_v']}")
            if not ok_f:
                all_ok = False
        except Exception as exc:
            print(f"[FINALLY SAFE_OFF ERROR] {exc}", file=sys.stderr)
            all_ok = False
    return 0 if all_ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="ApertureForge Phase 3 Formal 2x128 Phonon & RF Loopback Verifier")
    ap.add_argument("--hw-url", default=DEFAULT_HW_URL)
    ap.add_argument("--ku5p-build", default=str(DEFAULT_KU5P_BUILD))
    ap.add_argument("--t510-build", default=str(DEFAULT_T510_BUILD))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_kp = sub.add_parser("ku5p-program")
    p_kp.add_argument(
        "--action", default="program_pcie",
        choices=["program_pcie", "phonon_reset", "phonon_reset_raw_tee", "phonon_flush", "phonon_flush_raw_tee", "pcie_lpbk", "read"],
    )

    p_hil = sub.add_parser("ku5p-hil")
    p_hil.add_argument("--reprogram", action="store_true")
    p_hil.add_argument("--timeout", type=float, default=8.0)

    sub.add_parser("t510-bringup")
    sub.add_parser("t510-status")
    sub.add_parser("t510-safe-off")

    p_st = sub.add_parser("t510-stream")
    p_st.add_argument("--short-sec", type=float, default=5.0)
    p_st.add_argument("--full-sec", type=float, default=15.0)

    p_rf = sub.add_parser("rf-loopback")
    p_rf.add_argument("--tones-per-line", type=int, default=4)
    p_rf.add_argument("--duration", type=float, default=10.0)
    p_rf.add_argument("--period-us", type=int, default=100000)
    p_rf.add_argument("--rise-us", type=int, default=2)
    p_rf.add_argument("--decay-shift", type=int, default=5)
    p_rf.add_argument("--delay-l1-us", type=int, default=5)
    p_rf.add_argument("--g-base", type=int, default=24000)
    p_rf.add_argument("--pulse-amp", type=int, default=-12000)
    p_rf.add_argument("--out-dir", default="/home/dingjl/apertureforge/build/rf-phonon-loopback-run")

    args = ap.parse_args()
    if args.cmd == "ku5p-program":
        rc, out, vio = run_ku5p_vio(Path(args.ku5p_build), args.action, args.hw_url)
        print(f"rc={rc} {json.dumps(vio, sort_keys=True)}")
        if rc != 0:
            print(out[-2000:])
        return rc
    if args.cmd == "ku5p-hil":
        return cmd_ku5p_hil(args)
    if args.cmd == "t510-bringup":
        return cmd_t510_bringup(args)
    if args.cmd == "t510-status":
        return cmd_t510_status(args)
    if args.cmd == "t510-safe-off":
        return cmd_t510_safe_off(args)
    if args.cmd == "t510-stream":
        return cmd_t510_stream(args)
    if args.cmd == "rf-loopback":
        return cmd_rf_loopback(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
