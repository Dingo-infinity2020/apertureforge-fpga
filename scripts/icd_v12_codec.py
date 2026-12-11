#!/usr/bin/env python3
"""ApertureForge ICD v1.2 Reference Codec (Array KIDs Continuous TOD Mode).

Matches docs/kids-rfsoc-icd-v1.zh-CN.md §5:
- 32-byte Little-Endian header (backwards-compatible with ICD v1.0/v1.1)
- Default Array TOD payload: 1,000 resonators x 1 time step x int32 I/Q (8 B) = 8,000 B
- Total UDP payload: 8,032 B (fits inside MTU 9000 Jumbo frame, payload = 125 x 64 B beats)
"""

import struct
from dataclasses import dataclass
from typing import Sequence, Tuple

HDR_FMT = "<HHIQHHHHHHI"
HDR_SIZE = struct.calcsize(HDR_FMT)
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
    hdr = struct.pack(
        HDR_FMT,
        stream_id,
        flags,
        seq_num,
        sample_idx,
        cfg_epoch,
        chan_offset,
        n_chans,
        1,
        FMT_INT32_IQ,
        rf_ch_id,
        pps_sec,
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
    hdr = IcdV12Header(*struct.unpack_from(HDR_FMT, pkt, 0))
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


def _self_test() -> None:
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
    assert hdr.stream_id == 0
    assert hdr.rf_ch_id == 3
    assert hdr.chan_offset == 3000
    assert hdr.n_chans == 1000
    assert hdr.n_time_steps == 1
    assert hdr.sample_fmt == FMT_INT32_IQ
    assert hdr.pps_sec == 1733800000
    assert (hdr.flags & 0xF) == PKT_TYPE_ARRAY_TOD
    assert (hdr.flags & FLAG_PPS_SYNC) != 0
    assert (hdr.flags & FLAG_CLK_LOCKED) != 0
    assert iq == sample_iq
    print(f"ICD v1.2 SELF-TEST PASS: pkt_len={len(pkt)} B (hdr=32 B + payload=8000 B = 125x64 B beats)")


if __name__ == "__main__":
    _self_test()
