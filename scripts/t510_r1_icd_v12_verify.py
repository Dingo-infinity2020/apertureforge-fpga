#!/usr/bin/env python3
"""Stage R1 Live Verification on Ubuntu 81 (enp23s0f1np1 = 10.100.1.1 <-> T510 = 10.100.1.11)."""

import argparse
import socket
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icd_v12_codec as icd


def test_echo(local_ip: str, peer_ip: str, port: int, count: int) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((local_ip, port))
    sock.settimeout(1.0)
    ok = 0
    rtts = []
    for i in range(count):
        payload = struct.pack("<HHIQ", 0x0000, 0x0002, i, i * 100) + bytes((i + k) & 0xFF for k in range(1008))
        t0 = time.perf_counter()
        sock.sendto(payload, (peer_ip, port))
        data, addr = sock.recvfrom(9200)
        dt_us = (time.perf_counter() - t0) * 1e6
        if data == payload:
            ok += 1
            rtts.append(dt_us)
    sock.close()
    avg_us = sum(rtts) / len(rtts) if rtts else -1.0
    print(f"ECHO_RESULT: {ok}/{count} bit-exact, avg_rtt={avg_us:.1f} us, min={min(rtts) if rtts else -1:.1f} us")
    if ok != count:
        sys.exit(2)


def expected_iq(rf: int, k: int, sidx: int):
    base = (rf << 20) | ((k & 0xFFF) << 4)
    s8 = sidx & 0xFF
    return (base + s8, -base + s8)


def test_icd_stream(local_ip: str, peer_ip: str, port: int, duration_s: float, sample_verify: int) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32 * 1024 * 1024)
    sock.bind((local_ip, port))
    sock.settimeout(1.0)
    # Open Linux conntrack for unsolicited FPGA->Host UDP stream
    sock.sendto(b'OPEN_CONNTRACK', (peer_ip, port))

    # Flush any stale buffered packets
    sock.setblocking(False)
    try:
        while True:
            sock.recvfrom(9200)
    except BlockingIOError:
        pass
    sock.setblocking(True)
    sock.settimeout(1.0)

    pkts = 0
    total_bytes = 0
    seq_gaps = 0
    bad_len = 0
    bad_hdr = 0
    bad_iq = 0
    verified_pkts = 0
    last_seq = None
    rf_seen = set()
    first_sidx = None
    last_sidx = None

    t_start = time.perf_counter()
    t_end = t_start + duration_s
    while time.perf_counter() < t_end:
        try:
            data, _ = sock.recvfrom(9200)
        except socket.timeout:
            break
        pkts += 1
        total_bytes += len(data)
        if len(data) != 8032:
            bad_len += 1
            continue
        hdr = icd.IcdV12Header(*struct.unpack_from(icd.HDR_FMT, data, 0))
        if last_seq is not None and ((last_seq + 1) & 0xFFFFFFFF) != hdr.seq_num:
            seq_gaps += 1
        last_seq = hdr.seq_num
        rf_seen.add(hdr.rf_ch_id)
        if first_sidx is None:
            first_sidx = hdr.sample_idx
        last_sidx = hdr.sample_idx
        if (hdr.flags & 0xF) != icd.PKT_TYPE_ARRAY_TOD or hdr.n_chans != 1000 or hdr.sample_fmt != icd.FMT_INT32_IQ or hdr.chan_offset != hdr.rf_ch_id * 1000:
            bad_hdr += 1
        if verified_pkts < sample_verify:
            _, iq = icd.unpack_array_tod(data)
            for k in (0, 1, 2, 3, 4, 500, 995, 996, 997, 998, 999):
                if iq[k] != expected_iq(hdr.rf_ch_id, k, hdr.sample_idx):
                    bad_iq += 1
                    break
            verified_pkts += 1

    elapsed = max(time.perf_counter() - t_start, 1e-6)
    sock.close()
    pps = pkts / elapsed
    gbps_payload = (total_bytes * 8.0) / elapsed / 1e9
    gbps_wire = (pkts * (8032 + 42) * 8.0) / elapsed / 1e9
    print(
        f"ICD_V12_STREAM: pkts={pkts} elapsed={elapsed:.3f}s pps={pps:.1f} "
        f"payload_gbps={gbps_payload:.3f} wire_gbps={gbps_wire:.3f} "
        f"rf_ch={sorted(rf_seen)} sidx_span={(last_sidx - first_sidx) if first_sidx is not None else 0} "
        f"gaps={seq_gaps} bad_len={bad_len} bad_hdr={bad_hdr} bad_iq={bad_iq}/{verified_pkts}"
    )
    if pkts == 0 or bad_len or bad_hdr or bad_iq:
        sys.exit(2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["echo", "icd"], required=True)
    ap.add_argument("--local-ip", default="10.100.1.1")
    ap.add_argument("--peer-ip", default="10.100.1.11")
    ap.add_argument("--port", type=int, default=40001)
    ap.add_argument("--count", type=int, default=64)
    ap.add_argument("--duration", type=float, default=1.0)
    ap.add_argument("--sample-verify", type=int, default=64)
    args = ap.parse_args()
    if args.mode == "echo":
        test_echo(args.local_ip, args.peer_ip, args.port, args.count)
    else:
        test_icd_stream(args.local_ip, args.peer_ip, args.port, args.duration, args.sample_verify)
