#!/usr/bin/env python3
"""Stage B2 Host Verification for AF000009 (af_board_core100g_shell) — zero sudo.
Verifies on real ConnectX-5 ens9f0np0 <-> KU5P QSFP0:
  1. Dynamic peer source-port echo from TWO distinct ephemeral ports (51001 and 52002),
     proving per-packet dynamic MAC/IP/port capture & live IPv4 checksum recomputation.
  2. Mixed payload sizes (18 / 64 / 512 / 1472 / 8972 B) with exact byte-for-byte match.
  3. Intentional sequence gap (+3) and out-of-order (-2) injection to verify hardware
     af_core100g_app_mon seq_gap / seq_ooo counters in VIO.
"""
import argparse, json, socket, struct, time

APP_MAGIC = 0xAF020001

def make_payload(seq: int, stream_id: int, pay_len: int) -> bytes:
    buf = bytearray(pay_len)
    hdr = struct.pack("<QHHI", seq, stream_id, pay_len, APP_MAGIC)
    buf[:16] = hdr[:min(16, pay_len)]
    for i in range(16, pay_len):
        buf[i] = (i ^ (seq & 0xFF) ^ (stream_id & 0xFF)) & 0xFF
    return bytes(buf)

def run_port_test(bind_ip: str, src_port: int, dst_ip: str, dst_port: int,
                  stream_id: int, seqs: list, sizes: list, timeout: float = 0.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((bind_ip, src_port))
    s.settimeout(timeout)
    ok = 0
    miss = 0
    mismatch = 0
    rtts_us = []
    for idx, seq in enumerate(seqs):
        sz = sizes[idx % len(sizes)]
        tx = make_payload(seq, stream_id, sz)
        t0 = time.perf_counter_ns()
        s.sendto(tx, (dst_ip, dst_port))
        try:
            rx, addr = s.recvfrom(9200)
            dt_us = (time.perf_counter_ns() - t0) / 1000.0
            if rx == tx and addr == (dst_ip, dst_port):
                ok += 1
                rtts_us.append(dt_us)
            else:
                mismatch += 1
        except socket.timeout:
            miss += 1
    s.close()
    rtts_us.sort()
    return {
        "src_port": src_port,
        "stream_id": f"0x{stream_id:04x}",
        "sent": len(seqs),
        "ok": ok,
        "miss": miss,
        "mismatch": mismatch,
        "rtt_min_us": round(rtts_us[0], 2) if rtts_us else None,
        "rtt_p50_us": round(rtts_us[len(rtts_us)//2], 2) if rtts_us else None,
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind-ip", default="10.100.0.1")
    ap.add_argument("--dst-ip", default="10.100.0.6")
    ap.add_argument("--dst-port", type=int, default=40001)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    sizes = [18, 64, 512, 1472, 8972]
    # Port A (51001, stream 0x0001): 50 continuous packets (seq 0..49) -> 0 gaps, 0 OOO
    res_a = run_port_test(args.bind_ip, 51001, args.dst_ip, args.dst_port,
                          0x0001, list(range(50)), sizes)
    # Port B (52002, stream 0x0002): continuous 0..4, gap jump to 8, 9, then OOO back to 6 -> expect 1 gap, 1 OOO
    res_b = run_port_test(args.bind_ip, 52002, args.dst_ip, args.dst_port,
                          0x0002, [0, 1, 2, 3, 4, 8, 9, 6, 10, 11], sizes)
    # Port C (40001, stream 0x0003): 50 continuous packets on classic port 40001
    res_c = run_port_test(args.bind_ip, 40001, args.dst_ip, args.dst_port,
                          0x0003, list(range(50)), sizes)

    out = {"port_51001": res_a, "port_52002_gap_ooo": res_b, "port_40001": res_c}
    txt = json.dumps(out, indent=2)
    print(txt)
    if args.out_json:
        with open(args.out_json, "w") as f:
            f.write(txt + "\n")

if __name__ == "__main__":
    main()
