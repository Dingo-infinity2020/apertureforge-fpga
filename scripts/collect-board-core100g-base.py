#!/usr/bin/env python3
"""Collect machine-readable JSON evidence for Core 1 + Core 2 Reusable 100GbE Base (AF000006)."""
import hashlib
import json
import os
import re
import sys
import time


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_timing(path: str) -> dict:
    txt = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(
        r"WNS\(ns\)\s+TNS\(ns\).*?\n\s*-+\s+-+.*?\n\s*([-\d.]+)\s+([-\d.]+)\s+\d+\s+\d+\s+([-\d.]+)\s+([-\d.]+)\s+\d+\s+\d+\s+([-\d.]+)\s+([-\d.]+)",
        txt,
        re.S,
    )
    if not m:
        return {}
    return {
        "wns_ns": float(m.group(1)),
        "tns_ns": float(m.group(2)),
        "whs_ns": float(m.group(3)),
        "ths_ns": float(m.group(4)),
        "wpws_ns": float(m.group(5)),
        "tpws_ns": float(m.group(6)),
    }


def parse_util(path: str) -> dict:
    txt = open(path, encoding="utf-8", errors="replace").read()
    out = {}
    for key, pat in [
        ("clb_luts", r"\|\s*CLB LUTs\s*\|\s*(\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|\s*([\d.]+)"),
        ("clb_regs", r"\|\s*CLB Registers\s*\|\s*(\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|\s*([\d.]+)"),
        ("bram_tile", r"\|\s*Block RAM Tile\s*\|\s*([\d.]+)\s*\|[^|]*\|[^|]*\|[^|]*\|\s*([\d.]+)"),
        ("uram", r"\|\s*URAM\s*\|\s*(\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|\s*([\d.]+)"),
        ("dsps", r"\|\s*DSPs\s*\|\s*(\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|\s*([\d.]+)"),
    ]:
        m = re.search(pat, txt)
        if m:
            out[key] = {"used": float(m.group(1)), "pct": float(m.group(2))}
    return out


def parse_samples(log_path: str) -> dict:
    samples = {}
    for line in open(log_path, encoding="utf-8", errors="replace"):
        if not line.startswith("SAMPLE "):
            continue
        kv = {}
        for tok in line.strip().split()[1:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                if re.fullmatch(r"\d+", v):
                    kv[k] = int(v)
                else:
                    kv[k] = v
        if "tag" in kv:
            samples[kv["tag"]] = kv
    return samples


def compute_rates(sample: dict, payload_bytes: int) -> dict:
    cycles = sample.get("cycles", 0)
    rx_pkts = sample.get("rx_pkts", 0)
    rx_bytes = sample.get("rx_bytes", 0)
    if cycles <= 0:
        return {}
    dur_s = cycles / 322265625.0
    # Wire bytes per frame = max(60, 42 + payload_bytes) + 4(FCS) + 8(Preamble) + 12(IPG)
    eth_no_fcs = max(60, 42 + payload_bytes)
    wire_bytes = eth_no_fcs + 24
    app_payload_bytes = max(0, payload_bytes - 16)
    return {
        "duration_s": round(dur_s, 6),
        "packet_rate_mpps": round(rx_pkts / dur_s / 1e6, 4),
        "wire_rate_gbps": round(rx_pkts * wire_bytes * 8.0 / dur_s / 1e9, 3),
        "udp_payload_gbps": round(rx_bytes * 8.0 / dur_s / 1e9, 3),
        "app_payload_gbps": round(rx_pkts * app_payload_bytes * 8.0 / dur_s / 1e9, 3),
    }


def main():
    if len(sys.argv) != 5:
        print("Usage: collect-board-core100g-base.py <sim_dir> <routed_dir> <board_dir> <out_json>", file=sys.stderr)
        sys.exit(2)
    sim_dir, routed_dir, board_dir, out_json = sys.argv[1:5]

    bit_path = os.path.join(routed_dir, "af_board_core100g_base.bit")
    ltx_path = os.path.join(routed_dir, "af_board_core100g_base.ltx")
    samples = parse_samples(os.path.join(board_dir, "vivado_board_test.log"))

    benchmarks = {}
    for tag, pay in [
        ("pma_nofec_mtu9000_1s_final", 8972),
        ("pma_rsfec_mtu9000_1s_final", 8972),
        ("pma_rsfec_mtu1500_1s_final", 1472),
        ("pma_rsfec_64b_1s_final", 18),
        ("pma_rsfec_mtu9000_60s_final", 8972),
    ]:
        if tag in samples:
            s = samples[tag]
            benchmarks[tag] = {
                "sample": s,
                "rates": compute_rates(s, pay),
                "pass": (
                    s.get("aligned") == 1
                    and s.get("rx_stat") == 1
                    and s.get("gen_done") == 1
                    and s.get("tx_pkts", 0) > 0
                    and s.get("tx_pkts") == s.get("rx_pkts")
                    and s.get("pay_err") == 0
                    and s.get("seq_err") == 0
                    and s.get("udp_err") == 0
                    and s.get("bad_fcs") == 0
                    and s.get("rsf_uncor") == 0
                ),
            }

    all_pass = len(benchmarks) == 5 and all(b["pass"] for b in benchmarks.values())
    doc = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "firmware_id": "AF000006",
        "part": "xcku5p-ffvb676-1-i",
        "status": "BOARD_CORE2_UDP_60S_PMA_PASS" if all_pass else "INCOMPLETE",
        "sim": {
            "build_dir": sim_dir,
            "passed": "ALL_CORE2_UDP_DATAPATH_SIM_PASS" in open(os.path.join(sim_dir, "sim.log"), encoding="utf-8", errors="replace").read(),
        },
        "routed": {
            "build_dir": routed_dir,
            "timing": parse_timing(os.path.join(routed_dir, "reports", "timing.rpt")),
            "utilization": parse_util(os.path.join(routed_dir, "reports", "utilization.rpt")),
            "bit_sha256": sha256_file(bit_path) if os.path.exists(bit_path) else None,
            "ltx_sha256": sha256_file(ltx_path) if os.path.exists(ltx_path) else None,
        },
        "board": {
            "run_dir": board_dir,
            "volatile_sram_only": True,
            "flash_written": False,
            "si5338_modified": False,
            "normal_no_cable": samples.get("normal_no_cable", {}),
            "benchmarks": benchmarks,
            "post_normal_rsfec_ready": samples.get("post_normal_rsfec_ready", {}),
        },
        "not_run": [
            "external_100gbe_cable_connectx5_interop",
            "clock_jitter_measurement",
            "kids_0_1_science_engine",
        ],
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    print(json.dumps({"status": doc["status"], "out_json": out_json}, indent=2))


if __name__ == "__main__":
    main()
