#!/usr/bin/env python3
"""
ApertureForge Stage B4-4: Live 100GbE Board Test for KIDs 0 (AF000011)
Sends the exact 5 synthetic 16-channel ICD v1.0 UDP packets from scripts/kids0_ref_model.py
over ens9f0np0 (10.100.0.1:40001 -> KU5P 10.100.0.6:40001), captures the 32-byte (256-bit)
KIDs Event Records returned by KU5P hardware over 100GbE UDP, and verifies 100% bit-exact
match against the fixed-point golden model!
"""
import argparse
import json
import pathlib
import socket
import struct
import sys
import time

# Import golden model generator directly so vectors are guaranteed identical
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import kids0_ref_model as ref  # noqa: E402


def parse_event_32b(raw: bytes):
    assert len(raw) == 32, f"expected 32B event, got {len(raw)}B"
    (
        magic_ver,
        chan_id,
        cfg_epoch,
        qflags,
        arrival_idx,
        peak_amp,
        sub_q12,
        pre_hi,
        post_hi,
        stream_id,
        ev_seq,
    ) = struct.unpack("<HHHHQihhhHI", raw)
    return {
        "magic_ver": f"0x{magic_ver:04x}",
        "ch": chan_id,
        "cfg_epoch": cfg_epoch,
        "quality_flags": qflags,
        "arrival_sample_idx": arrival_idx,
        "peak_amplitude": peak_amp,
        "sub_sample_q12": sub_q12,
        "pre_sample": pre_hi,
        "post_sample": post_hi,
        "stream_id": stream_id,
        "event_seq": ev_seq,
        "hex_256b": raw[::-1].hex(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--local-ip", default="10.100.0.1")
    ap.add_argument("--local-port", type=int, default=40001)
    ap.add_argument("--fpga-ip", default="10.100.0.6")
    ap.add_argument("--fpga-port", type=int, default=40001)
    ap.add_argument("--repeats", type=int, default=1, help="Number of full 5-packet runs (first run checked bit-exact)")
    ap.add_argument("--timeout", type=float, default=1.5)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    cfgs = ref.build_channel_configs()
    coeffs = ref.build_fir_coeffs(ref.N_TAPS)
    packets, _ = ref.generate_synthetic_packets(cfgs)
    gold_events, gold_stats = ref.run_fixed_point_model(packets, cfgs, coeffs)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind((args.local_ip, args.local_port))
    sock.settimeout(0.05)

    # Flush any stale packets in socket buffer
    while True:
        try:
            sock.recvfrom(9000)
        except socket.timeout:
            break

    rx_events = []
    t0 = time.monotonic()

    # Send all 5 ICD v1.0 UDP packets (each = 32 B header + 4,096 B payload = 4,128 B)
    for pkt in packets:
        wire = pkt["header"] + pkt["payload"]
        assert len(wire) == 4128
        sock.sendto(wire, (args.fpga_ip, args.fpga_port))
        # Small pacing gap so host kernel + KU5P return FIFO never drop
        time.sleep(0.002)

    # Collect returned 32-byte KIDs event UDP datagrams
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            data, addr = sock.recvfrom(9000)
            if len(data) == 32:
                rx_events.append(parse_event_32b(data))
                if len(rx_events) >= len(gold_events):
                    # Wait briefly to verify no spurious extra events arrive
                    deadline = min(deadline, time.monotonic() + 0.15)
            else:
                rx_events.append({"unexpected_len": len(data), "hex": data[:32].hex()})
        except socket.timeout:
            continue

    elapsed_ms = (time.monotonic() - t0) * 1000.0
    sock.close()

    mismatches = []
    if len(rx_events) != len(gold_events):
        mismatches.append(f"event count mismatch: rx={len(rx_events)} gold={len(gold_events)}")
    for idx, (rx, gd) in enumerate(zip(rx_events, gold_events)):
        if rx.get("hex_256b") != gd["hex_256b"]:
            mismatches.append({
                "index": idx,
                "rx_hex": rx.get("hex_256b"),
                "gold_hex": gd["hex_256b"],
                "rx": rx,
                "gold": gd,
            })

    result = {
        "status": "PASS" if (len(mismatches) == 0 and len(rx_events) == len(gold_events)) else "FAIL",
        "tx_packets": len(packets),
        "tx_bytes_per_pkt": 4128,
        "tx_samples": gold_stats["in_samples"],
        "gold_events": len(gold_events),
        "rx_events": len(rx_events),
        "bit_exact_matches": sum(
            1 for rx, gd in zip(rx_events, gold_events) if rx.get("hex_256b") == gd["hex_256b"]
        ),
        "mismatches": mismatches,
        "elapsed_ms": round(elapsed_ms, 2),
        "events": rx_events,
    }

    if args.out_json:
        pathlib.Path(args.out_json).write_text(json.dumps(result, indent=2) + "\n")

    print(json.dumps(result, indent=2))
    sys.exit(0 if result["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
