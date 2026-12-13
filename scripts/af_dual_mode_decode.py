#!/usr/bin/env python3
"""ApertureForge Stage A / Stage B1 Dual-Mode Packet Decoder & Pulse Reconstructor.

Supports both ICD v1.2 Stage A (ARRAY_TOD, flags[3:0]==0x3, 8,032 B) and
versioned Stage B1 (FAST_IQ, flags[3:0]==0x4, 1,056 / 2,080 / 3,104 / 4,128 B).
Handles arbitrary DMA chunk boundaries, coalesced multi-packet transfers,
cross-second pps_sec transitions, and cfg_epoch boundaries.
Explicitly rejects unknown formats or Stage B packets in strict Stage A mode.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

import numpy as np

HDR_STRUCT = struct.Struct("<HHIIQHHHHHHI")  # Wait: check exact 32-byte ICD layout below!
# Exact 32-byte ICD v1.2 / Stage B1 FAST_IQ header layout (little-endian):
#   [15:0]    stream_id     (H, 2B)
#   [31:16]   flags         (H, 2B) -> Stage A: bits[3:0]==0x3; Stage B1: bits[3:0]==0x4
#   [63:32]   seq_num       (I, 4B)
#   [127:64]  sample_idx    (Q, 8B)
#   [143:128] cfg_epoch     (H, 2B)
#   [159:144] chan_offset / meta (H, 2B) -> Stage B1: hi8=dec_factor, lo4=tone_mask
#   [175:160] n_chans       (H, 2B) -> Stage A: 1000; Stage B1: 1..4 (active tones only)
#   [191:176] n_time_steps  (H, 2B) -> Stage A: 1;    Stage B1: 128
#   [207:192] sample_fmt    (H, 2B) -> 2 = int32 I+Q (8 B/sample)
#   [223:208] rf_ch_id      (H, 2B) -> 0..15
#   [255:224] pps_sec       (I, 4B)
ICD_HDR = struct.Struct("<HHIQHHHHHHI")
assert ICD_HDR.size == 32

STAGE_A_TYPE = 0x3
STAGE_B_TYPE = 0x4
SAMPLE_FMT_INT32_IQ = 2
PFB_FS_HZ = 3_000_000.0
FIR32_GROUP_DELAY_IN_SAMPLES = 15.5  # 32-tap symmetric linear-phase FIR


class ProtocolError(ValueError):
    """Raised when a packet violates Stage A or Stage B1 framing rules."""


@dataclass
class PacketHeader:
    stream_id: int
    flags: int
    seq_num: int
    sample_idx: int
    cfg_epoch: int
    chan_offset_or_meta: int
    n_chans: int
    n_time_steps: int
    sample_fmt: int
    rf_ch_id: int
    pps_sec: int

    @property
    def pkt_type(self) -> int:
        return self.flags & 0x000F

    @property
    def is_stage_a(self) -> bool:
        return self.pkt_type == STAGE_A_TYPE

    @property
    def is_stage_b(self) -> bool:
        return self.pkt_type == STAGE_B_TYPE

    @property
    def dec_factor(self) -> int:
        if self.is_stage_b:
            return (self.chan_offset_or_meta >> 8) & 0xFF
        return 300

    @property
    def tone_mask(self) -> int:
        if self.is_stage_b:
            return self.chan_offset_or_meta & 0x000F
        return 0

    @property
    def payload_bytes(self) -> int:
        return self.n_chans * self.n_time_steps * 8

    @property
    def total_bytes(self) -> int:
        return 32 + self.payload_bytes


def parse_header(buf: bytes | memoryview, strict_stage_a: bool = False) -> PacketHeader:
    if len(buf) < 32:
        raise ProtocolError(f"Header truncated: {len(buf)} < 32 bytes")
    vals = ICD_HDR.unpack_from(buf, 0)
    hdr = PacketHeader(*vals)

    if hdr.sample_fmt != SAMPLE_FMT_INT32_IQ:
        raise ProtocolError(f"Unsupported sample_fmt={hdr.sample_fmt} (expected 2=int32 I+Q)")
    if hdr.stream_id > 1 or hdr.rf_ch_id >= 16:
        raise ProtocolError(f"Invalid stream_id={hdr.stream_id} or rf_ch_id={hdr.rf_ch_id}")

    if hdr.pkt_type == STAGE_A_TYPE:
        if hdr.n_chans != 1000 or hdr.n_time_steps != 1:
            raise ProtocolError(
                f"Invalid Stage A geometry: n_chans={hdr.n_chans}, n_time_steps={hdr.n_time_steps}"
            )
    elif hdr.pkt_type == STAGE_B_TYPE:
        if strict_stage_a:
            raise ProtocolError("Stage B FAST_IQ packet rejected by strict Stage A mode")
        if not (1 <= hdr.n_chans <= 4):
            raise ProtocolError(f"Invalid Stage B n_chans={hdr.n_chans} (expected 1..4)")
        if hdr.n_time_steps != 128:
            raise ProtocolError(f"Invalid Stage B n_time_steps={hdr.n_time_steps} (expected 128)")
        if hdr.dec_factor == 0:
            raise ProtocolError("Invalid Stage B dec_factor=0")
        expected_mask = (1 << hdr.n_chans) - 1
        if hdr.tone_mask != expected_mask:
            raise ProtocolError(
                f"Stage B tone_mask=0x{hdr.tone_mask:x} disagrees with n_chans={hdr.n_chans}"
            )
    else:
        raise ProtocolError(f"Unsupported packet type flags=0x{hdr.flags:04x}")

    return hdr


def pack_packet(hdr: PacketHeader, iq_int32: np.ndarray) -> bytes:
    """Pack a validated Stage A or Stage B1 packet from int32 shape (n_time_steps, n_chans, 2)."""
    arr = np.asarray(iq_int32, dtype="<i4")
    expected_shape = (hdr.n_time_steps, hdr.n_chans, 2)
    if arr.shape != expected_shape:
        raise ValueError(f"Expected IQ shape {expected_shape}, got {arr.shape}")
    header_bytes = ICD_HDR.pack(
        hdr.stream_id,
        hdr.flags,
        hdr.seq_num,
        hdr.sample_idx,
        hdr.cfg_epoch,
        hdr.chan_offset_or_meta,
        hdr.n_chans,
        hdr.n_time_steps,
        hdr.sample_fmt,
        hdr.rf_ch_id,
        hdr.pps_sec,
    )
    return header_bytes + arr.tobytes()


@dataclass
class StreamStats:
    packets_stage_a: int = 0
    packets_stage_b: int = 0
    bytes_parsed: int = 0
    seq_gaps: int = 0
    sample_idx_gaps: int = 0
    pps_rollovers: int = 0
    epoch_transitions: int = 0
    trailing_bytes: int = 0
    first_anomaly: Optional[str] = None
    _exp_seq: Dict[int, int] = field(default_factory=dict)
    _exp_sidx: Dict[Tuple[int, int], int] = field(default_factory=dict)
    _last_pps: Dict[int, int] = field(default_factory=dict)
    _last_epoch: Dict[int, int] = field(default_factory=dict)

    def record_header(self, hdr: PacketHeader) -> None:
        if hdr.is_stage_a:
            self.packets_stage_a += 1
        else:
            self.packets_stage_b += 1
        self.bytes_parsed += hdr.total_bytes

        # Monotonic seq_num per stream_id
        if hdr.stream_id in self._exp_seq:
            if hdr.seq_num != self._exp_seq[hdr.stream_id]:
                self.seq_gaps += 1
                if self.first_anomaly is None:
                    self.first_anomaly = (
                        f"seq_gap stream={hdr.stream_id} got={hdr.seq_num} exp={self._exp_seq[hdr.stream_id]}"
                    )
        self._exp_seq[hdr.stream_id] = (hdr.seq_num + 1) & 0xFFFFFFFF

        # Monotonic sample_idx per (stream_id, rf_ch_id)
        key = (hdr.stream_id, hdr.rf_ch_id)
        if key in self._exp_sidx:
            if hdr.sample_idx != self._exp_sidx[key]:
                self.sample_idx_gaps += 1
                if self.first_anomaly is None:
                    self.first_anomaly = (
                        f"sidx_gap key={key} got={hdr.sample_idx} exp={self._exp_sidx[key]}"
                    )
        self._exp_sidx[key] = hdr.sample_idx + hdr.n_time_steps

        # Track cross-second & cfg_epoch boundaries
        if hdr.stream_id in self._last_pps and hdr.pps_sec != self._last_pps[hdr.stream_id]:
            self.pps_rollovers += 1
        self._last_pps[hdr.stream_id] = hdr.pps_sec

        if hdr.stream_id in self._last_epoch and hdr.cfg_epoch != self._last_epoch[hdr.stream_id]:
            self.epoch_transitions += 1
        self._last_epoch[hdr.stream_id] = hdr.cfg_epoch


class DualModeStreamDecoder:
    """Incremental chunk-agnostic decoder for Stage A / Stage B1 XDMA byte streams."""

    def __init__(self, strict_stage_a: bool = False):
        self.strict_stage_a = strict_stage_a
        self.stats = StreamStats()
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> Iterator[Tuple[PacketHeader, np.ndarray]]:
        if chunk:
            self._buf.extend(chunk)
        offset = 0
        n = len(self._buf)
        while n - offset >= 32:
            hdr = parse_header(self._buf[offset : offset + 32], strict_stage_a=self.strict_stage_a)
            if n - offset < hdr.total_bytes:
                break
            payload = np.frombuffer(
                self._buf, dtype="<i4", count=hdr.n_time_steps * hdr.n_chans * 2, offset=offset + 32
            ).reshape(hdr.n_time_steps, hdr.n_chans, 2).copy()
            self.stats.record_header(hdr)
            offset += hdr.total_bytes
            yield hdr, payload
        if offset > 0:
            del self._buf[:offset]
        self.stats.trailing_bytes = len(self._buf)

    def finalize(self) -> StreamStats:
        self.stats.trailing_bytes = len(self._buf)
        return self.stats


def reconstruct_pulses(
    iq_complex: np.ndarray,
    fs_hz: float = 1_000_000.0,
    group_delay_us: float = FIR32_GROUP_DELAY_IN_SAMPLES / PFB_FS_HZ * 1e6,
    threshold_sigma: float = 6.0,
    min_separation_us: float = 150.0,
    skip_initial_samples: int = 16,
) -> Dict:
    """Offline pulse reconstruction from continuous complex I/Q (Stage B1/B2)."""
    iq = np.asarray(iq_complex, dtype=np.complex128)
    n = len(iq)
    skip = min(max(0, skip_initial_samples), max(0, n - 1))
    phase = np.zeros(n, dtype=np.float64)
    phase[skip:] = np.unwrap(np.angle(iq[skip:]))
    # Robust baseline from post-transient median (immune to sparse pulses)
    baseline = float(np.median(phase[skip:]))
    sig = phase - baseline
    sig[:skip] = 0.0
    # Orient pulse polarity positive
    if abs(float(np.min(sig[skip:]))) > abs(float(np.max(sig[skip:]))):
        sig = -sig

    mad = float(np.median(np.abs(sig[skip:] - np.median(sig[skip:]))))
    noise_sigma = max(1.4826 * mad, 1e-12)
    thresh = threshold_sigma * noise_sigma
    min_sep_samp = max(1, int(round(min_separation_us * 1e-6 * fs_hz)))

    pulses = []
    i = skip
    n = len(sig)
    while i < n:
        if sig[i] > thresh:
            win_end = min(n, i + min_sep_samp)
            pk_rel = int(np.argmax(sig[i:win_end]))
            pk_idx = i + pk_rel
            pk_val = float(sig[pk_idx])
            # Parabolic 3-point sub-sample peak refinement
            if 0 < pk_idx < n - 1:
                y0, y1, y2 = float(sig[pk_idx - 1]), float(sig[pk_idx]), float(sig[pk_idx + 1])
                denom = y0 - 2.0 * y1 + y2
                delta = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-15 else 0.0
                delta = max(-0.5, min(0.5, delta))
            else:
                delta = 0.0
            t_pk_raw_us = (pk_idx + delta) / fs_hz * 1e6
            t_pk_corr_us = t_pk_raw_us - group_delay_us
            pulses.append({
                "peak_index": pk_idx,
                "peak_rad": round(pk_val, 6),
                "snr_peak": round(pk_val / noise_sigma, 2),
                "t_peak_raw_us": round(t_pk_raw_us, 4),
                "t_peak_gd_corrected_us": round(t_pk_corr_us, 4),
            })
            i = pk_idx + min_sep_samp
        else:
            i += 1

    return {
        "n_samples": n,
        "fs_hz": fs_hz,
        "group_delay_us": round(group_delay_us, 4),
        "noise_sigma_rad": noise_sigma,
        "n_pulses": len(pulses),
        "pulses": pulses,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Dual-mode Stage A / Stage B1 packet decoder")
    ap.add_argument("input_file", help="Binary file containing raw Stage A or Stage B1 packets")
    ap.add_argument("--strict-stage-a", action="store_true", help="Reject Stage B1 FAST_IQ packets")
    ap.add_argument("--chunk-bytes", type=int, default=65536)
    args = ap.parse_args()

    dec = DualModeStreamDecoder(strict_stage_a=args.strict_stage_a)
    with open(args.input_file, "rb") as f:
        while True:
            chunk = f.read(args.chunk_bytes)
            if not chunk:
                break
            for _hdr, _iq in dec.feed(chunk):
                pass
    st = dec.finalize()
    print(json.dumps({
        "packets_stage_a": st.packets_stage_a,
        "packets_stage_b": st.packets_stage_b,
        "bytes_parsed": st.bytes_parsed,
        "seq_gaps": st.seq_gaps,
        "sample_idx_gaps": st.sample_idx_gaps,
        "pps_rollovers": st.pps_rollovers,
        "epoch_transitions": st.epoch_transitions,
        "trailing_bytes": st.trailing_bytes,
        "first_anomaly": st.first_anomaly,
    }, indent=2))
    return 0 if (st.seq_gaps == 0 and st.sample_idx_gaps == 0 and st.trailing_bytes == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
