#!/usr/bin/env python3
"""ApertureForge ICD v1.2 Reference Codec & Strict Array TOD Verifier.

Matches docs/kids-rfsoc-icd-v1.zh-CN.md §5 and docs/kids-continuous-milestones.zh-CN.md §3 A0:
- 32-byte Little-Endian header (backwards-compatible with ICD v1.0/v1.1)
- Default Stage A Array TOD payload: 1,000 resonators x 1 time step x int32 I/Q (8 B) = 8,000 B
- Total UDP payload: 8,032 B (fits inside MTU 9000 Jumbo frame, payload = 125 x 64 B beats)
- Strict three-pillar verifier: transport, sync_and_mapping, content (+ hw_counters)
"""

from dataclasses import dataclass, field
import math
import struct
import zlib
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

HDR_FMT = "<HHIQHHHHHHI"
HDR_STRUCT = struct.Struct(HDR_FMT)
HDR_SIZE = HDR_STRUCT.size
assert HDR_SIZE == 32, f"Expected 32-byte header, got {HDR_SIZE}"

PKT_TYPE_RAW_IQ = 0
PKT_TYPE_VNA_SWEEP = 1
PKT_TYPE_TEST = 2
PKT_TYPE_ARRAY_TOD = 3

FLAG_PPS_SYNC = 1 << 8
FLAG_CLIP_WARN = 1 << 9
FLAG_CLK_LOCKED = 1 << 10

FMT_INT16_IQ = 0
FMT_INT16_PHASE = 1
FMT_INT32_IQ = 2
FMT_INT32_PHASE = 3

DEFAULT_UDP_PORT = 40001
DEFAULT_RESONATORS_PER_RF = 1000
DEFAULT_FRAME_BYTES = HDR_SIZE + DEFAULT_RESONATORS_PER_RF * 8  # 8,032 B


@dataclass(frozen=True)
class IcdV12Header:
    stream_id: int          # 0 = T510 Board 0, 1 = T510 Board 1
    flags: int              # bits[3:0]=type (3=ARRAY_TOD), bit8=PPS, bit9=CLIP, bit10=LOCK
    seq_num: int            # uint32 per-stream sequence counter
    sample_idx: int         # uint64 global TOD frame index (10 kHz -> 10,000/s)
    cfg_epoch: int          # uint16 tone/DDC config epoch
    chan_offset: int        # uint16 global starting resonator index (rf_ch_id * 1000)
    n_chans: int            # uint16 default 1000
    n_time_steps: int       # uint16 default 1 for int32 I/Q, 2 for int16 I/Q
    sample_fmt: int         # uint16 2 = int32 I + int32 Q (default)
    rf_ch_id: int           # uint16 physical RF channel 0..15 (0xFFFF if aggregated)
    pps_sec: int            # uint32 1PPS seconds counter


def parse_header_tuple(buf: Any, offset: int = 0) -> Tuple[int, ...]:
    """Unpack 32-byte ICD v1.2 header into raw 11-tuple."""
    return HDR_STRUCT.unpack_from(buf, offset)


def parse_header(buf: Any, offset: int = 0) -> Dict[str, int]:
    """Unpack 32-byte ICD v1.2 header into a dict (used by live/offline verifiers)."""
    (
        stream_id,
        flags,
        seq_num,
        sample_idx,
        cfg_epoch,
        chan_offset,
        n_chans,
        n_time_steps,
        sample_fmt,
        rf_ch_id,
        pps_sec,
    ) = HDR_STRUCT.unpack_from(buf, offset)
    return {
        "stream_id": stream_id,
        "flags": flags,
        "pkt_type": flags & 0xF,
        "pps_sync": bool(flags & FLAG_PPS_SYNC),
        "clip_warn": bool(flags & FLAG_CLIP_WARN),
        "clk_locked": bool(flags & FLAG_CLK_LOCKED),
        "seq_num": seq_num,
        "sample_idx": sample_idx,
        "cfg_epoch": cfg_epoch,
        "chan_offset": chan_offset,
        "n_chans": n_chans,
        "n_time_steps": n_time_steps,
        "sample_fmt": sample_fmt,
        "rf_ch_id": rf_ch_id,
        "pps_sec": pps_sec,
    }


def pack_array_tod_int32(
    stream_id: int,
    seq_num: int,
    sample_idx: int,
    rf_ch_id: int,
    iq_pairs: Sequence[Tuple[int, int]],
    *,
    cfg_epoch: int = 0,
    pps_sec: int = 0,
    pps_sync: bool = False,
    clip_warn: bool = False,
    clk_locked: bool = True,
) -> bytes:
    """Pack 1 RF channel (default 1,000 resonators) x 1 time step of int32 I/Q."""
    n_chans = len(iq_pairs)
    if n_chans % 8 != 0 or n_chans == 0:
        raise ValueError(f"n_chans must be a positive multiple of 8, got {n_chans}")
    flags = PKT_TYPE_ARRAY_TOD
    if pps_sync:
        flags |= FLAG_PPS_SYNC
    if clip_warn:
        flags |= FLAG_CLIP_WARN
    if clk_locked:
        flags |= FLAG_CLK_LOCKED
    chan_offset = rf_ch_id * DEFAULT_RESONATORS_PER_RF
    hdr = HDR_STRUCT.pack(
        stream_id,
        flags,
        seq_num & 0xFFFFFFFF,
        sample_idx & 0xFFFFFFFFFFFFFFFF,
        cfg_epoch & 0xFFFF,
        chan_offset & 0xFFFF,
        n_chans,
        1,
        FMT_INT32_IQ,
        rf_ch_id,
        pps_sec & 0xFFFFFFFF,
    )
    flat = []
    for i_val, q_val in iq_pairs:
        flat.append(i_val)
        flat.append(q_val)
    payload = struct.pack(f"<{2 * n_chans}i", *flat)
    return hdr + payload


def unpack_array_tod(pkt: bytes) -> Tuple[IcdV12Header, list]:
    if len(pkt) < HDR_SIZE:
        raise ValueError(f"Packet too short: {len(pkt)} B")
    hdr = IcdV12Header(*HDR_STRUCT.unpack_from(pkt, 0))
    body = pkt[HDR_SIZE:]
    if hdr.sample_fmt == FMT_INT32_IQ:
        expected = hdr.n_chans * hdr.n_time_steps * 8
        if len(body) != expected:
            raise ValueError(f"Payload size mismatch: got {len(body)}, expected {expected}")
        vals = struct.unpack(f"<{2 * hdr.n_chans * hdr.n_time_steps}i", body)
        iq = [(vals[2 * k], vals[2 * k + 1]) for k in range(hdr.n_chans * hdr.n_time_steps)]
        return hdr, iq
    if hdr.sample_fmt == FMT_INT16_IQ:
        expected = hdr.n_chans * hdr.n_time_steps * 4
        if len(body) != expected:
            raise ValueError(f"Payload size mismatch: got {len(body)}, expected {expected}")
        vals = struct.unpack(f"<{2 * hdr.n_chans * hdr.n_time_steps}h", body)
        iq = [(vals[2 * k], vals[2 * k + 1]) for k in range(hdr.n_chans * hdr.n_time_steps)]
        return hdr, iq
    raise ValueError(f"Unsupported sample_fmt={hdr.sample_fmt}")


@dataclass(frozen=True)
class ArrayTodExpectation:
    """Explicit test expectation for ICD v1.2 Array TOD streams.

    Never auto-narrowed from observed packets.
    Default is Stage A single-board: stream 0, RF 0..7 (mask 0x00ff), 1,000 pts/ch,
    int32 I/Q, 1 time step/pkt, 10 kHz per RF channel (80,000 pps total).
    """

    mode: str = "single_board_a"
    expected_stream_ids: Tuple[int, ...] = (0,)
    expected_rf_channels: Tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 7)
    n_chans: int = DEFAULT_RESONATORS_PER_RF
    n_time_steps: int = 1
    sample_fmt: int = FMT_INT32_IQ
    pkt_type: int = PKT_TYPE_ARRAY_TOD
    fs_tod_hz: float = 10000.0
    sample_idx_step: int = 1
    expected_cfg_epoch: Optional[int] = None
    require_clk_locked: bool = False
    check_rate: bool = True
    rate_tol_rel: float = 0.05
    min_duration_s: float = 0.0
    min_complete_timestamps: int = 1
    expected_total_frames: Optional[int] = None
    # Content checking:
    # "none": do not fail content on all-zero/frozen payloads (report status NOT_CHECKED)
    # "nonzero_nonfrozen": require non-zero payload and non-identical consecutive payloads per RF ch
    # "pattern": additionally validate expected_rf_signatures / pattern_validator
    content_mode: str = "none"
    # Optional per-RF expected active tone bin index or signature callback:
    # pattern_validator(rf_ch: int, sample_idx: int, payload_bytes: memoryview) -> Optional[str] (None=ok, str=err)
    pattern_validator: Optional[Callable[[int, int, memoryview], Optional[str]]] = None
    track_rf_ch: int = 0
    track_res_indices: Tuple[int, ...] = (0, 500, 999)
    max_tod_samples: int = 4096

    @property
    def frame_bytes(self) -> int:
        bps = 8 if self.sample_fmt == FMT_INT32_IQ else 4
        return HDR_SIZE + self.n_chans * self.n_time_steps * bps

    @property
    def expected_rf_mask(self) -> int:
        m = 0
        for c in self.expected_rf_channels:
            m |= 1 << c
        return m

    @property
    def expected_pps(self) -> float:
        return len(self.expected_rf_channels) * self.fs_tod_hz

    @classmethod
    def single_board_a(cls, **kwargs: Any) -> "ArrayTodExpectation":
        return cls(
            mode="single_board_a",
            expected_stream_ids=(0,),
            expected_rf_channels=tuple(range(8)),
            **kwargs,
        )

    @classmethod
    def dual_board_offline(cls, **kwargs: Any) -> "ArrayTodExpectation":
        return cls(
            mode="dual_board_offline",
            expected_stream_ids=(0, 1),
            expected_rf_channels=tuple(range(16)),
            **kwargs,
        )


def _is_plausible_frame_header(buf: memoryview, off: int, exp: ArrayTodExpectation) -> bool:
    if off + HDR_SIZE > len(buf):
        return False
    (
        stream_id,
        flags,
        _seq_num,
        _sample_idx,
        _cfg_epoch,
        _chan_offset,
        n_chans,
        n_time_steps,
        sample_fmt,
        rf_ch_id,
        _pps_sec,
    ) = HDR_STRUCT.unpack_from(buf, off)
    return (
        (flags & 0xF) == exp.pkt_type
        and n_chans == exp.n_chans
        and n_time_steps == exp.n_time_steps
        and sample_fmt == exp.sample_fmt
        and stream_id in (0, 1)
        and rf_ch_id < 16
    )


class ArrayTodStreamVerifier:
    """Streaming, chunk-agnostic ICD v1.2 Array TOD verifier with strict A0 gating."""

    def __init__(self, exp: Optional[ArrayTodExpectation] = None):
        self.exp = exp or ArrayTodExpectation.single_board_a()
        self.frame_bytes = self.exp.frame_bytes
        self.expected_rf_set = set(self.exp.expected_rf_channels)
        self.expected_stream_set = set(self.exp.expected_stream_ids)

        self._buf = bytearray()
        self._stream_byte_pos = 0
        self._in_sync = False

        # Transport metrics
        self.bytes_received = 0
        self.chunks_received = 0
        self.leading_discarded_bytes = 0
        self.mid_stream_discarded_bytes = 0
        self.mid_stream_truncated_events = 0
        self.trailing_truncated_bytes = 0
        self.resync_events = 0
        self.frames_parsed = 0
        self.frames_good_header = 0
        self.frames_bad_header = 0
        self.frames_per_board: Dict[int, int] = {0: 0, 1: 0}
        self.seq_gaps_per_board: Dict[int, int] = {0: 0, 1: 0}
        self._last_seq: Dict[int, Optional[int]] = {0: None, 1: None}

        # Sync & mapping metrics
        self.observed_rf_mask = 0
        self.rf_ch_counts: List[int] = [0] * 16
        self.unexpected_stream_errors = 0
        self.unexpected_rf_ch_errors = 0
        self.board_rf_mapping_errors = 0
        self.chan_offset_errors = 0
        self.clk_unlocked_errors = 0
        self.cfg_epoch_errors = 0
        self._locked_cfg_epoch: Optional[int] = self.exp.expected_cfg_epoch

        # Per-RF timestamp continuity & cross-channel alignment
        self._last_sidx_per_rf: Dict[int, Optional[int]] = {}
        self.timestamp_frozen_errors = 0
        self.timestamp_backward_or_reset_errors = 0
        self.timestamp_jump_errors = 0
        self.timestamp_dup_rf_errors = 0
        self.timestamp_missing_rf_errors = 0
        self.timestamp_skew_errors = 0
        self.complete_timestamps = 0
        self.incomplete_timestamps = 0
        self.last_pps_sec = 0

        # Active timestamp window: sample_idx -> (seen_rf_set, cfg_epoch)
        self._ts_seen: Dict[int, set] = {}
        self._ts_order: List[int] = []
        self._ts_closed_up_to: Optional[int] = None
        self._max_open_ts = 16  # bounded memory for 30-min streaming

        # Content metrics
        self.all_zero_frames = 0
        self.frozen_payload_frames = 0
        self.pattern_mismatch_frames = 0
        self._last_payload_digest_per_rf: Dict[int, int] = {}
        self._zero_payload_crc: int = zlib.crc32(bytes(self.exp.frame_bytes - HDR_SIZE))

        # Optional tone SNR tracking
        self._tracked_iq: Dict[int, List[complex]] = {
            idx: [] for idx in self.exp.track_res_indices
        }

        # First anomaly record
        self.first_anomaly: Optional[Dict[str, Any]] = None

    def _record_anomaly(self, pillar: str, reason: str, **details: Any) -> None:
        if self.first_anomaly is None:
            rec = {
                "pillar": pillar,
                "reason": reason,
                "frame_index": self.frames_parsed,
                "stream_byte_offset": self._stream_byte_pos,
            }
            rec.update(details)
            self.first_anomaly = rec

    def _find_resync_offset(self, mv: memoryview, start: int = 0) -> int:
        """Find next offset >= start with two back-to-back plausible headers (or exact EOF)."""
        n = len(mv)
        fb = self.frame_bytes
        if n - start < fb:
            return -1
        # Fast scan on 32-byte boundaries first, then byte-by-byte fallback
        for step in (32, 1):
            for off in range(start, n - fb + 1, step):
                if not _is_plausible_frame_header(mv, off, self.exp):
                    continue
                if off + fb + HDR_SIZE <= n:
                    if _is_plausible_frame_header(mv, off + fb, self.exp):
                        return off
                elif off + fb == n:
                    return off
        return -1

    def _close_oldest_timestamp(self) -> None:
        if not self._ts_order:
            return
        sidx = self._ts_order.pop(0)
        seen = self._ts_seen.pop(sidx)
        missing = self.expected_rf_set - seen
        if missing:
            self.incomplete_timestamps += 1
            self.timestamp_missing_rf_errors += len(missing)
            self._record_anomaly(
                "sync_and_mapping",
                "missing_rf_channel_at_timestamp",
                sample_idx=sidx,
                missing_rf_channels=sorted(missing),
                seen_rf_channels=sorted(seen),
            )
        else:
            self.complete_timestamps += 1
        if self._ts_closed_up_to is None or sidx > self._ts_closed_up_to:
            self._ts_closed_up_to = sidx

    def _process_frame(self, f_mv: memoryview, byte_offset: int) -> None:
        self.frames_parsed += 1
        (
            stream_id,
            flags,
            seq_num,
            sample_idx,
            cfg_epoch,
            chan_offset,
            n_chans,
            n_time_steps,
            sample_fmt,
            rf_ch_id,
            pps_sec,
        ) = HDR_STRUCT.unpack_from(f_mv, 0)

        pkt_type = flags & 0xF
        header_ok = (
            pkt_type == self.exp.pkt_type
            and n_chans == self.exp.n_chans
            and n_time_steps == self.exp.n_time_steps
            and sample_fmt == self.exp.sample_fmt
            and stream_id in (0, 1)
            and rf_ch_id < 16
        )
        if not header_ok:
            self.frames_bad_header += 1
            self._record_anomaly(
                "transport",
                "bad_header_fields",
                byte_offset=byte_offset,
                pkt_type=pkt_type,
                n_chans=n_chans,
                n_time_steps=n_time_steps,
                sample_fmt=sample_fmt,
                stream_id=stream_id,
                rf_ch_id=rf_ch_id,
            )
            return

        self.frames_good_header += 1
        self.frames_per_board[stream_id] = self.frames_per_board.get(stream_id, 0) + 1
        self.rf_ch_counts[rf_ch_id] += 1
        self.observed_rf_mask |= 1 << rf_ch_id
        self.last_pps_sec = pps_sec

        # Per-board sequence continuity (legal uint32 wrap 0xFFFFFFFF -> 0)
        prev_seq = self._last_seq.get(stream_id)
        if prev_seq is not None:
            expected_seq = (prev_seq + 1) & 0xFFFFFFFF
            if seq_num != expected_seq:
                self.seq_gaps_per_board[stream_id] = self.seq_gaps_per_board.get(stream_id, 0) + 1
                self._record_anomaly(
                    "transport",
                    "seq_gap_or_reset",
                    stream_id=stream_id,
                    rf_ch_id=rf_ch_id,
                    sample_idx=sample_idx,
                    expected_seq=expected_seq,
                    actual_seq=seq_num,
                )
        self._last_seq[stream_id] = seq_num

        # Stream / board / RF channel / chan_offset mapping checks
        if stream_id not in self.expected_stream_set:
            self.unexpected_stream_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "unexpected_stream_id",
                stream_id=stream_id,
                rf_ch_id=rf_ch_id,
                sample_idx=sample_idx,
            )
        if rf_ch_id not in self.expected_rf_set:
            self.unexpected_rf_ch_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "unexpected_rf_ch_id",
                stream_id=stream_id,
                rf_ch_id=rf_ch_id,
                sample_idx=sample_idx,
            )
        if (rf_ch_id // 8) != stream_id:
            self.board_rf_mapping_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "stream_id_rf_ch_mismatch",
                stream_id=stream_id,
                rf_ch_id=rf_ch_id,
                expected_stream_id=rf_ch_id // 8,
                sample_idx=sample_idx,
            )
        expected_choff = rf_ch_id * self.exp.n_chans
        if chan_offset != expected_choff:
            self.chan_offset_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "chan_offset_mismatch",
                rf_ch_id=rf_ch_id,
                expected_chan_offset=expected_choff,
                actual_chan_offset=chan_offset,
                sample_idx=sample_idx,
            )
        if self.exp.require_clk_locked and not (flags & FLAG_CLK_LOCKED):
            self.clk_unlocked_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "clk_unlocked_flag",
                rf_ch_id=rf_ch_id,
                sample_idx=sample_idx,
                flags=f"0x{flags:04x}",
            )

        # cfg_epoch consistency across entire window
        if self._locked_cfg_epoch is None:
            self._locked_cfg_epoch = cfg_epoch
        elif cfg_epoch != self._locked_cfg_epoch:
            self.cfg_epoch_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "cfg_epoch_mismatch",
                expected_cfg_epoch=self._locked_cfg_epoch,
                actual_cfg_epoch=cfg_epoch,
                rf_ch_id=rf_ch_id,
                sample_idx=sample_idx,
            )

        # Per-RF sample_idx continuity
        prev_sidx = self._last_sidx_per_rf.get(rf_ch_id)
        if prev_sidx is not None:
            expected_sidx = (prev_sidx + self.exp.sample_idx_step) & 0xFFFFFFFFFFFFFFFF
            if sample_idx == prev_sidx:
                self.timestamp_frozen_errors += 1
                self._record_anomaly(
                    "sync_and_mapping",
                    "timestamp_frozen",
                    rf_ch_id=rf_ch_id,
                    sample_idx=sample_idx,
                )
            elif sample_idx < prev_sidx:
                self.timestamp_backward_or_reset_errors += 1
                self._record_anomaly(
                    "sync_and_mapping",
                    "timestamp_backward_or_reset",
                    rf_ch_id=rf_ch_id,
                    prev_sample_idx=prev_sidx,
                    sample_idx=sample_idx,
                )
            elif sample_idx != expected_sidx:
                self.timestamp_jump_errors += 1
                self._record_anomaly(
                    "sync_and_mapping",
                    "timestamp_jump",
                    rf_ch_id=rf_ch_id,
                    expected_sample_idx=expected_sidx,
                    actual_sample_idx=sample_idx,
                )
        self._last_sidx_per_rf[rf_ch_id] = sample_idx

        # Per-timestamp RF channel completeness & duplicate check
        if self._ts_closed_up_to is not None and sample_idx <= self._ts_closed_up_to:
            self.timestamp_skew_errors += 1
            self._record_anomaly(
                "sync_and_mapping",
                "late_or_skewed_timestamp",
                rf_ch_id=rf_ch_id,
                sample_idx=sample_idx,
                closed_up_to=self._ts_closed_up_to,
            )
        else:
            if sample_idx not in self._ts_seen:
                self._ts_seen[sample_idx] = set()
                self._ts_order.append(sample_idx)
                self._ts_order.sort()
            if rf_ch_id in self._ts_seen[sample_idx]:
                self.timestamp_dup_rf_errors += 1
                self._record_anomaly(
                    "sync_and_mapping",
                    "duplicate_rf_channel_at_timestamp",
                    rf_ch_id=rf_ch_id,
                    sample_idx=sample_idx,
                )
            else:
                self._ts_seen[sample_idx].add(rf_ch_id)

            while len(self._ts_order) > self._max_open_ts:
                self._close_oldest_timestamp()

        # Content checks
        payload_mv = f_mv[HDR_SIZE:]
        if self.exp.content_mode != "none":
            # Single-pass C-backed CRC32 (~3 GB/s) detects both all-zero and frozen consecutive frames
            digest = zlib.crc32(payload_mv)
            if digest == self._zero_payload_crc and not np.any(np.frombuffer(payload_mv, dtype="<u8")):
                self.all_zero_frames += 1
                self._record_anomaly(
                    "content",
                    "all_zero_payload",
                    rf_ch_id=rf_ch_id,
                    sample_idx=sample_idx,
                )
            prev_digest = self._last_payload_digest_per_rf.get(rf_ch_id)
            if prev_digest is not None and digest == prev_digest:
                self.frozen_payload_frames += 1
                self._record_anomaly(
                    "content",
                    "frozen_payload_identical_consecutive_frames",
                    rf_ch_id=rf_ch_id,
                    sample_idx=sample_idx,
                )
            self._last_payload_digest_per_rf[rf_ch_id] = digest

            if self.exp.pattern_validator is not None:
                err = self.exp.pattern_validator(rf_ch_id, sample_idx, payload_mv)
                if err is not None:
                    self.pattern_mismatch_frames += 1
                    self._record_anomaly(
                        "content",
                        f"pattern_mismatch:{err}",
                        rf_ch_id=rf_ch_id,
                        sample_idx=sample_idx,
                    )

        # Optional tone SNR tracking on track_rf_ch
        if (
            rf_ch_id == self.exp.track_rf_ch
            and self.exp.track_res_indices
            and len(self._tracked_iq[self.exp.track_res_indices[0]]) < self.exp.max_tod_samples
        ):
            payload = np.frombuffer(payload_mv, dtype="<i4").reshape(self.exp.n_chans, 2)
            for idx in self.exp.track_res_indices:
                self._tracked_iq[idx].append(complex(int(payload[idx, 0]), int(payload[idx, 1])))

    def feed(self, chunk: bytes) -> None:
        """Feed an arbitrary-length byte chunk (simulating XDMA read() or UDP stream)."""
        if not chunk:
            return
        self.chunks_received += 1
        self.bytes_received += len(chunk)
        self._buf.extend(chunk)
        self._drain(eof=False)

    def _drain(self, eof: bool) -> None:
        fb = self.frame_bytes
        pos = 0
        mv = memoryview(self._buf)
        n = len(mv)

        while True:
            rem = n - pos
            if not self._in_sync:
                # Need at least 2 frames unless EOF
                if not eof and rem < fb + HDR_SIZE:
                    break
                if rem < fb:
                    break
                off = self._find_resync_offset(mv, pos)
                if off < 0:
                    if eof:
                        self.leading_discarded_bytes += rem
                        pos = n
                    break
                if off > pos:
                    self.leading_discarded_bytes += off - pos
                    self._record_anomaly(
                        "transport",
                        "leading_unaligned_bytes",
                        discarded_bytes=off - pos,
                    )
                    pos = off
                self._in_sync = True
                continue

            # Already in sync: require fb + HDR_SIZE lookahead unless EOF so mid-frame truncation is caught!
            if not eof and rem < fb + HDR_SIZE:
                break
            if rem < fb:
                if eof and rem > 0:
                    self.trailing_truncated_bytes += rem
                    self._record_anomaly(
                        "transport",
                        "trailing_truncated_frame_at_eof",
                        trailing_bytes=rem,
                    )
                    pos = n
                break

            cur_ok = _is_plausible_frame_header(mv, pos, self.exp)
            next_ok = (pos + fb + HDR_SIZE <= n) and _is_plausible_frame_header(mv, pos + fb, self.exp)
            at_exact_eof = eof and (pos + fb == n)

            if cur_ok and (next_ok or at_exact_eof):
                self._process_frame(mv[pos : pos + fb], self._stream_byte_pos + pos)
                pos += fb
            else:
                # Either header at pos is invalid OR next frame at pos+fb has bad header / mid-frame truncation
                if cur_ok and not next_ok:
                    # Need 2-frame lookahead to distinguish aligned bad-header next frame vs mid-frame truncation
                    if not eof and rem < 2 * fb + HDR_SIZE:
                        break
                    next2_ok = (pos + 2 * fb + HDR_SIZE <= n and _is_plausible_frame_header(mv, pos + 2 * fb, self.exp)) or (
                        eof and pos + 2 * fb == n
                    )
                    if next2_ok:
                        # Frame at pos is intact; frame at pos+fb is an aligned bad-header frame
                        self._process_frame(mv[pos : pos + fb], self._stream_byte_pos + pos)
                        pos += fb
                        continue
                    resync_off = self._find_resync_offset(mv, pos + HDR_SIZE)
                    if resync_off < 0:
                        if eof:
                            self.mid_stream_truncated_events += 1
                            self.mid_stream_discarded_bytes += n - pos
                            self._record_anomaly(
                                "transport",
                                "mid_stream_truncated_frame_at_eof",
                                byte_offset=self._stream_byte_pos + pos,
                                discarded_bytes=n - pos,
                            )
                            pos = n
                        break
                    discarded = resync_off - pos
                    self.mid_stream_truncated_events += 1
                    self.mid_stream_discarded_bytes += discarded
                    self.resync_events += 1
                    self._record_anomaly(
                        "transport",
                        "mid_stream_truncated_frame",
                        byte_offset=self._stream_byte_pos + pos,
                        discarded_bytes=discarded,
                        resync_byte_offset=self._stream_byte_pos + resync_off,
                    )
                    pos = resync_off
                else:
                    # Bad header at aligned boundary: check if next frame at pos + fb is valid
                    if next_ok or at_exact_eof:
                        self._process_frame(mv[pos : pos + fb], self._stream_byte_pos + pos)
                        pos += fb
                        continue
                    resync_off = self._find_resync_offset(mv, pos + 1)
                    if resync_off < 0:
                        if eof:
                            self.mid_stream_discarded_bytes += n - pos
                            pos = n
                        break
                    discarded = resync_off - pos
                    self.mid_stream_discarded_bytes += discarded
                    self.resync_events += 1
                    self._record_anomaly(
                        "transport",
                        "resync_after_corruption_or_truncation",
                        discarded_bytes=discarded,
                        resync_byte_offset=self._stream_byte_pos + resync_off,
                    )
                    pos = resync_off

        mv.release()
        if pos > 0:
            del self._buf[:pos]
            self._stream_byte_pos += pos

    def finalize(
        self,
        *,
        elapsed_s: Optional[float] = None,
        t_start_monotonic: Optional[float] = None,
        t_end_monotonic: Optional[float] = None,
        hw_counters: Optional[Dict[str, Any]] = None,
        require_hw_counters: bool = False,
    ) -> Dict[str, Any]:
        """Flush remaining frames/timestamps and compute strict three-pillar verdict."""
        self._drain(eof=True)
        while self._ts_order:
            self._close_oldest_timestamp()

        if elapsed_s is None and t_start_monotonic is not None and t_end_monotonic is not None:
            elapsed_s = max(0.0, t_end_monotonic - t_start_monotonic)

        good_frames = self.frames_good_header
        rate_pps = (good_frames / elapsed_s) if (elapsed_s is not None and elapsed_s > 0) else 0.0
        rate_gbps = (
            (good_frames * self.frame_bytes * 8.0) / (elapsed_s * 1e9)
            if (elapsed_s is not None and elapsed_s > 0)
            else 0.0
        )

        # 1. Transport pillar
        transport_reasons: List[str] = []
        if good_frames == 0:
            transport_reasons.append("no_valid_frames")
        if self.frames_bad_header > 0:
            transport_reasons.append(f"bad_header_frames={self.frames_bad_header}")
        if self.leading_discarded_bytes > 0:
            transport_reasons.append(f"leading_discarded_bytes={self.leading_discarded_bytes}")
        if self.mid_stream_truncated_events > 0 or self.mid_stream_discarded_bytes > 0:
            transport_reasons.append(
                f"mid_stream_truncation(events={self.mid_stream_truncated_events},bytes={self.mid_stream_discarded_bytes})"
            )
        if self.trailing_truncated_bytes > 0:
            transport_reasons.append(f"trailing_truncated_bytes={self.trailing_truncated_bytes}")
        if sum(self.seq_gaps_per_board.values()) > 0:
            transport_reasons.append(f"seq_gaps={self.seq_gaps_per_board}")
        if self.exp.expected_total_frames is not None and good_frames < self.exp.expected_total_frames:
            transport_reasons.append(
                f"early_eof(got={good_frames},expected={self.exp.expected_total_frames})"
            )
        if self.exp.min_duration_s > 0.0:
            if elapsed_s is None or elapsed_s < self.exp.min_duration_s:
                transport_reasons.append(
                    f"duration_insufficient(got={elapsed_s},min={self.exp.min_duration_s})"
                )
        if self.exp.check_rate:
            if elapsed_s is None or elapsed_s <= 0:
                transport_reasons.append("missing_monotonic_elapsed_s")
            else:
                lo = self.exp.expected_pps * (1.0 - self.exp.rate_tol_rel)
                hi = self.exp.expected_pps * (1.0 + self.exp.rate_tol_rel)
                if not (lo <= rate_pps <= hi):
                    transport_reasons.append(
                        f"rate_out_of_tol(got={rate_pps:.1f},expected={self.exp.expected_pps:.1f},tol={self.exp.rate_tol_rel*100:.1f}%)"
                    )
        transport_status = "PASS" if not transport_reasons else "FAIL"

        # 2. Sync & mapping pillar
        sync_reasons: List[str] = []
        if self.observed_rf_mask != self.exp.expected_rf_mask:
            sync_reasons.append(
                f"rf_mask_mismatch(got=0x{self.observed_rf_mask:04x},expected=0x{self.exp.expected_rf_mask:04x})"
            )
        if self.unexpected_stream_errors > 0:
            sync_reasons.append(f"unexpected_stream_errors={self.unexpected_stream_errors}")
        if self.unexpected_rf_ch_errors > 0:
            sync_reasons.append(f"unexpected_rf_ch_errors={self.unexpected_rf_ch_errors}")
        if self.board_rf_mapping_errors > 0:
            sync_reasons.append(f"board_rf_mapping_errors={self.board_rf_mapping_errors}")
        if self.chan_offset_errors > 0:
            sync_reasons.append(f"chan_offset_errors={self.chan_offset_errors}")
        if self.clk_unlocked_errors > 0:
            sync_reasons.append(f"clk_unlocked_errors={self.clk_unlocked_errors}")
        if self.cfg_epoch_errors > 0:
            sync_reasons.append(f"cfg_epoch_errors={self.cfg_epoch_errors}")
        if self.timestamp_frozen_errors > 0:
            sync_reasons.append(f"timestamp_frozen_errors={self.timestamp_frozen_errors}")
        if self.timestamp_backward_or_reset_errors > 0:
            sync_reasons.append(f"timestamp_backward_or_reset_errors={self.timestamp_backward_or_reset_errors}")
        if self.timestamp_jump_errors > 0:
            sync_reasons.append(f"timestamp_jump_errors={self.timestamp_jump_errors}")
        if self.timestamp_dup_rf_errors > 0:
            sync_reasons.append(f"timestamp_dup_rf_errors={self.timestamp_dup_rf_errors}")
        if self.timestamp_missing_rf_errors > 0 or self.incomplete_timestamps > 0:
            sync_reasons.append(
                f"incomplete_timestamps={self.incomplete_timestamps}(missing_rf_total={self.timestamp_missing_rf_errors})"
            )
        if self.timestamp_skew_errors > 0:
            sync_reasons.append(f"timestamp_skew_errors={self.timestamp_skew_errors}")
        if self.complete_timestamps < self.exp.min_complete_timestamps:
            sync_reasons.append(
                f"complete_timestamps_too_few(got={self.complete_timestamps},min={self.exp.min_complete_timestamps})"
            )
        sync_status = "PASS" if not sync_reasons else "FAIL"

        # 3. Content pillar
        content_reasons: List[str] = []
        if self.exp.content_mode == "none":
            content_status = "NOT_CHECKED"
        else:
            if self.all_zero_frames > 0:
                content_reasons.append(f"all_zero_frames={self.all_zero_frames}")
            if self.frozen_payload_frames > 0:
                content_reasons.append(f"frozen_payload_frames={self.frozen_payload_frames}")
            if self.pattern_mismatch_frames > 0:
                content_reasons.append(f"pattern_mismatch_frames={self.pattern_mismatch_frames}")
            content_status = "PASS" if not content_reasons else "FAIL"

        # 4. Hardware counters pillar (unreadable counters MUST NOT default to 0)
        hw_reasons: List[str] = []
        if hw_counters is None:
            hw_status = "UNVERIFIED" if require_hw_counters else "NOT_APPLICABLE"
            if require_hw_counters:
                hw_reasons.append("hw_counters_missing")
        else:
            unreadable = [k for k, v in hw_counters.items() if v is None or v == "UNKNOWN"]
            nonzero = [k for k, v in hw_counters.items() if isinstance(v, (int, float)) and v != 0]
            if unreadable:
                hw_status = "UNVERIFIED"
                hw_reasons.append(f"unreadable_counters={unreadable}")
            elif nonzero:
                hw_status = "FAIL"
                hw_reasons.append(f"nonzero_error_counters={nonzero}")
            else:
                hw_status = "PASS"

        # Optional tone metrics
        tone_metrics: Dict[str, Any] = {}
        for idx, samples in self._tracked_iq.items():
            if len(samples) >= 64:
                arr = np.asarray(samples, dtype=np.complex128)
                dc = np.mean(arr)
                carrier_mag = float(np.abs(dc))
                noise = arr - dc
                noise_var = float(np.mean(np.abs(noise) ** 2))
                if carrier_mag > 0 and noise_var > 0:
                    snr_dbc_hz = float(10.0 * math.log10((carrier_mag ** 2) / (noise_var / self.exp.fs_tod_hz)))
                else:
                    snr_dbc_hz = float("inf") if carrier_mag > 0 else 0.0
                tone_metrics[str(idx)] = {
                    "n_samples": len(samples),
                    "carrier_mag": round(carrier_mag, 2),
                    "tod_snr_dbc_hz": round(snr_dbc_hz, 2),
                }

        # Overall verdict
        all_reasons = transport_reasons + sync_reasons + content_reasons + hw_reasons
        if (
            transport_status == "PASS"
            and sync_status == "PASS"
            and content_status in ("PASS", "NOT_CHECKED")
            and hw_status in ("PASS", "NOT_APPLICABLE")
        ):
            overall_status = "PASS"
        elif hw_status == "UNVERIFIED" and transport_status == "PASS" and sync_status == "PASS" and content_status in ("PASS", "NOT_CHECKED"):
            overall_status = "UNVERIFIED"
        else:
            overall_status = "FAIL"

        return {
            "status": overall_status,
            "mode": self.exp.mode,
            "failure_reasons": all_reasons,
            "first_anomaly": self.first_anomaly,
            "pillars": {
                "transport": {"status": transport_status, "reasons": transport_reasons},
                "sync_and_mapping": {"status": sync_status, "reasons": sync_reasons},
                "content": {"status": content_status, "reasons": content_reasons},
                "hw_counters": {"status": hw_status, "reasons": hw_reasons, "values": hw_counters},
            },
            # Flat summary fields for backward compatibility & easy JSON inspection
            "bytes_received": self.bytes_received,
            "chunks_received": self.chunks_received,
            "frames_total": self.frames_parsed,
            "frames_good": good_frames,
            "frames_bad": self.frames_bad_header,
            "frames_b0": self.frames_per_board.get(0, 0),
            "frames_b1": self.frames_per_board.get(1, 0),
            "seq_gaps_b0": self.seq_gaps_per_board.get(0, 0),
            "seq_gaps_b1": self.seq_gaps_per_board.get(1, 0),
            "leading_discarded_bytes": self.leading_discarded_bytes,
            "mid_stream_truncated_events": self.mid_stream_truncated_events,
            "mid_stream_discarded_bytes": self.mid_stream_discarded_bytes,
            "trailing_truncated_bytes": self.trailing_truncated_bytes,
            "resync_events": self.resync_events,
            "expected_rf_mask": f"0x{self.exp.expected_rf_mask:04x}",
            "active_rf_mask": f"0x{self.observed_rf_mask:04x}",
            "active_rf_channels": bin(self.observed_rf_mask).count("1"),
            "rf_ch_counts": self.rf_ch_counts,
            "complete_timestamps": self.complete_timestamps,
            "incomplete_timestamps": self.incomplete_timestamps,
            "locked_cfg_epoch": self._locked_cfg_epoch,
            "last_pps_sec": self.last_pps_sec,
            "t_start_monotonic": t_start_monotonic,
            "t_end_monotonic": t_end_monotonic,
            "elapsed_s": round(elapsed_s, 6) if elapsed_s is not None else None,
            "rate_pps": round(rate_pps, 2),
            "rate_gbps_payload": round(rate_gbps, 3),
            "track_rf_ch": self.exp.track_rf_ch,
            "tone_metrics": tone_metrics,
        }


def _self_test() -> None:
    t0 = time.monotonic()
    sample_iq = [(k * 100 - 50000, -k * 77 + 12345) for k in range(1000)]
    pkt = pack_array_tod_int32(
        stream_id=0,
        seq_num=42,
        sample_idx=100000,
        rf_ch_id=3,
        iq_pairs=sample_iq,
        cfg_epoch=1,
        pps_sec=1733800000,
        pps_sync=True,
        clk_locked=True,
    )
    assert len(pkt) == 8032, f"Expected 8032 B, got {len(pkt)}"
    assert (len(pkt) - HDR_SIZE) % 64 == 0, "Payload must be 64-byte (512-bit) aligned"
    hdr, iq = unpack_array_tod(pkt)
    d = parse_header(pkt)
    assert hdr.stream_id == 0 and d["stream_id"] == 0
    assert hdr.rf_ch_id == 3 and d["rf_ch_id"] == 3
    assert hdr.chan_offset == 3000 and d["chan_offset"] == 3000
    assert hdr.n_chans == 1000 and hdr.n_time_steps == 1 and hdr.sample_fmt == FMT_INT32_IQ
    assert hdr.pps_sec == 1733800000
    assert (hdr.flags & 0xF) == PKT_TYPE_ARRAY_TOD
    assert (hdr.flags & FLAG_PPS_SYNC) != 0 and (hdr.flags & FLAG_CLK_LOCKED) != 0
    assert iq == sample_iq
    dt = time.monotonic() - t0
    print(f"ICD v1.2 SELF-TEST PASS: pkt_len={len(pkt)} B (hdr=32 B + payload=8000 B, dt={dt*1e3:.2f} ms)")


if __name__ == "__main__":
    _self_test()
