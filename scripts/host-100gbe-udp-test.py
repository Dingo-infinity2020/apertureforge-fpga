#!/usr/bin/env python3
"""Zero-dependency host-side 100GbE UDP Echo & Burst Verification Tool (Ubuntu 81).

Targets ApertureForge KU5P Core 1/2 100GbE Base (AF000007+) in Echo Mode:
  - Host NIC: ConnectX-5 ens9f0np0 (10.100.0.1:40001, MAC 10:70:fd:1e:2a:be)
  - FPGA QSFP0: 10.100.0.6:40001 (MAC 02:af:00:00:00:06)

Uses standard UDP sockets only (no sudo required once ARP neighbor + carrier are up).
"""
import argparse
import hashlib
import json
import socket
import struct
import sys
import time


def build_payload(seq: int, size: int) -> bytes:
    if size < 16:
        raise ValueError("payload size must be >= 16 bytes")
    header = struct.pack(">4sIQ", b"AF07", size, seq)
    pattern = bytes((seq + i) & 0xFF for i in range(size - len(header)))
    return header + pattern


def run_echo_test(
    local_ip: str,
    local_port: int,
    fpga_ip: str,
    fpga_port: int,
    sizes: list[int],
    count: int,
    timeout_s: float,
    broadcast: bool = False,
) -> dict:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024 * 1024)
    if broadcast:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind((local_ip, local_port))
    sock.settimeout(timeout_s)

    results = []
    seq = 1
    try:
        for sz in sizes:
            sent = 0
            recvd = 0
            exact_match = 0
            mismatch = 0
            rtts_us = []
            t0_all = time.perf_counter()
            for _ in range(count):
                payload = build_payload(seq, sz)
                t0 = time.perf_counter()
                sock.sendto(payload, (fpga_ip, fpga_port))
                sent += 1
                try:
                    data, _addr = sock.recvfrom(65535)
                    t1 = time.perf_counter()
                    recvd += 1
                    rtts_us.append((t1 - t0) * 1e6)
                    if data == payload:
                        exact_match += 1
                    else:
                        mismatch += 1
                except socket.timeout:
                    pass
                seq += 1
            elapsed = time.perf_counter() - t0_all
            rtts_sorted = sorted(rtts_us)
            results.append({
                "payload_bytes": sz,
                "sent": sent,
                "received": recvd,
                "exact_match": exact_match,
                "mismatch": mismatch,
                "loss": sent - recvd,
                "elapsed_s": round(elapsed, 6),
                "rtt_min_us": round(rtts_sorted[0], 2) if rtts_sorted else None,
                "rtt_p50_us": round(rtts_sorted[len(rtts_sorted) // 2], 2) if rtts_sorted else None,
                "rtt_max_us": round(rtts_sorted[-1], 2) if rtts_sorted else None,
            })
    finally:
        sock.close()

    all_pass = all(r["exact_match"] == r["sent"] and r["sent"] > 0 for r in results)
    return {
        "status": "PASS" if all_pass else "FAIL",
        "local": f"{local_ip}:{local_port}",
        "fpga": f"{fpga_ip}:{fpga_port}",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tests": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ApertureForge 100GbE UDP Echo Tester")
    ap.add_argument("--local-ip", default="10.100.0.1")
    ap.add_argument("--local-port", type=int, default=40001)
    ap.add_argument("--fpga-ip", default="10.100.0.6")
    ap.add_argument("--fpga-port", type=int, default=40001)
    ap.add_argument("--sizes", default="18,64,1472,8972", help="Comma-separated UDP payload byte lengths")
    ap.add_argument("--count", type=int, default=10, help="Echo packets per payload size")
    ap.add_argument("--timeout", type=float, default=0.5, help="Per-packet receive timeout (s)")
    ap.add_argument("--broadcast", action="store_true", help="Enable SO_BROADCAST (allows 10.100.0.255 without static ARP)")
    ap.add_argument("--out-json", default="", help="Optional output JSON report path")
    args = ap.parse_args()

    sizes = [int(x.strip()) for x in args.sizes.split(",") if x.strip()]
    report = run_echo_test(
        args.local_ip, args.local_port, args.fpga_ip, args.fpga_port,
        sizes, args.count, args.timeout, broadcast=args.broadcast,
    )
    text = json.dumps(report, indent=2)
    print(text)
    if args.out_json:
        with open(args.out_json, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
