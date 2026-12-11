#!/usr/bin/env python3
"""
ApertureForge Stage B5: Live 100GbE Board Test for 1,024-ch BRAM KIDs + Online UDP Config (AF000012)
Sends the exact 63 ICD v1.1 UDP datagrams from scripts/kids1_1024ch_ref_model.py:
  - 3 UDP Control Frames (0xC001 x 2 for ch 0..1023 & live ch 513 reconfig; 0xC002 x 1 for 16-tap FIR)
  - 60 jumbo 1,024-channel I/Q data packets (8,224 B/pkt = 122,880 samples across ch 0..1023)
over ens9f0np0 (10.100.0.1:40001 -> KU5P 10.100.0.6:40001), captures the 9 hardware-extracted
32-byte (256-bit) KIDs Event Records returned over 100GbE UDP, and verifies 100% bit-exact match!
"""
import argparse
import json
import pathlib
import socket
import struct
import sys
import time

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import kids1_1024ch_ref_model as ref  # noqa: E402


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
    ap.add_argument("--pace-ms", type=float, default=0.5, help="Inter-packet pacing in ms")
    ap.add_argument("--timeout", type=float, default=2.0)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    pkts = ref.generate_1024ch_scenario()
    gold_events, gold_stats = ref.run_fixed_point_model(pkts)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024 * 1024)
    sock.bind((args.local_ip, args.local_port))
    sock.settimeout(0.05)

    # Flush stale datagrams
    while True:
        try:
            sock.recvfrom(9000)
        except socket.timeout:
            break

    rx_events = []
    t0 = time.monotonic()

    n_ctrl = 0
    n_data = 0
    tx_bytes = 0
    for pkt in pkts:
        wire = pkt["header"] + pkt["payload"]
        tx_bytes += len(wire)
        if pkt["kind"] == "data":
            n_data += 1
        else:
            n_ctrl += 1
        sock.sendto(wire, (args.fpga_ip, args.fpga_port))
        if args.pace_ms > 0:
            time.sleep(args.pace_ms / 1000.0)

    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            data, _ = sock.recvfrom(9000)
            if len(data) == 32:
                rx_events.append(parse_event_32b(data))
                if len(rx_events) >= len(gold_events):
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
        "n_chans": ref.N_CHANS,
        "tx_ctrl_packets": n_ctrl,
        "tx_data_packets": n_data,
        "tx_total_bytes": tx_bytes,
        "tx_samples": gold_stats["in_samples"],
        "expected_cfg_writes": gold_stats["cfg_writes"],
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
