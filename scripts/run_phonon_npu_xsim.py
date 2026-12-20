#!/usr/bin/env python3
"""
Task 2 (Step 3): Bit-Exact Python INT8 <-> Vivado XSim RTL Verification
for af_phonon_npu_l1.sv (64 diverse windows + 0xC010 H2C weight hot-update + bypass + latency).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VIVADO_SH = "/opt/amd/vivado-2025.1/2025.1/Vivado/settings64.sh"


def write_hex_inputs(vec_json: Path, sim_dir: Path) -> dict:
    data = json.loads(vec_json.read_text())
    shifts = data["shifts"]
    w_bytes = bytes.fromhex(data["packed_c010_hex"])
    assert len(w_bytes) == 1860

    # Beat 0 header: [15:0]=0xC010, [19:16]=SHIFT1, [27:24]=SHIFT2, [35:32]=SHIFT3,
    #                [43:40]=SHIFT_AMP, [52:48]=CONF_SHIFT, [60:56]=in_shift(0)
    hdr = (
        0xC010
        | (int(shifts["SHIFT1"]) << 16)
        | (int(shifts["SHIFT2"]) << 24)
        | (int(shifts["SHIFT3"]) << 32)
        | (int(shifts["SHIFT_AMP"]) << 40)
        | (int(shifts["CONF_SHIFT"]) << 48)
        | (0 << 56)
        | (1860 << 64)
    )
    beats = [f"{hdr:064x}"]
    # 59 payload beats (59 * 32 = 1888 >= 1860 bytes)
    padded = w_bytes + b"\x00" * (59 * 32 - len(w_bytes))
    for i in range(59):
        chunk = padded[i * 32:(i + 1) * 32]
        val = int.from_bytes(chunk, "little")
        beats.append(f"{val:064x}")
    assert len(beats) == 60
    (sim_dir / "weights_c010.hex").write_text("\n".join(beats) + "\n")

    # 64 vectors x 64 samples of {y_rad[7:0], x_tan[7:0]}
    iq_lines = []
    for vec in data["vectors"]:
        for xv, yv in zip(vec["x_tan"], vec["y_rad"]):
            xb = int(xv) & 0xFF
            yb = int(yv) & 0xFF
            iq_lines.append(f"{(yb << 8) | xb:04x}")
    (sim_dir / "vectors_iq.hex").write_text("\n".join(iq_lines) + "\n")
    return data


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--vectors",
        type=Path,
        default=Path("/home/dingjl/apertureforge/build/gem-phonon-npu-qat-20261220-01/xsim_test_vectors.json"),
    )
    ap.add_argument(
        "--sim-dir",
        type=Path,
        default=Path("/home/dingjl/apertureforge/build/gem-sim-phonon-snap-npu-20261220-01/npu_l1"),
    )
    args = ap.parse_args()
    args.sim_dir.mkdir(parents=True, exist_ok=True)

    data = write_hex_inputs(args.vectors, args.sim_dir)
    cmd = (
        f"source {VIVADO_SH} && "
        f"xvlog -sv {REPO_ROOT / 'rtl/af_phonon_npu_l1.sv'} {REPO_ROOT / 'sim/tb_af_phonon_npu_l1.sv'} && "
        f"xelab -timescale 1ns/1ps -debug typical tb_af_phonon_npu_l1 -s sim_npu_l1 && "
        f"xsim sim_npu_l1 -R"
    )
    proc = subprocess.run(["bash", "-lc", cmd], cwd=args.sim_dir, capture_output=True, text=True)
    print(proc.stdout)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)

    res_path = args.sim_dir / "npu_xsim_results.txt"
    lines = [ln.strip() for ln in res_path.read_text().splitlines() if ln.strip()]
    assert len(lines) == len(data["vectors"]), f"Expected {len(data['vectors'])} results, got {len(lines)}"

    mismatches = 0
    max_cyc = 0
    min_cyc = 10**9
    for ln, vec in zip(lines, data["vectors"]):
        parts = [int(x) for x in ln.split()]
        v_idx, cls, conf, amp, l0, l1, l2, l3, cyc = parts
        max_cyc = max(max_cyc, cyc)
        min_cyc = min(min_cyc, cyc)
        ok = (
            cls == vec["golden_class"]
            and conf == vec["golden_conf"]
            and amp == vec["golden_amp"]
            and [l0, l1, l2, l3] == vec["golden_logits"]
        )
        if not ok:
            mismatches += 1
            print(
                f"[MISMATCH] vec={v_idx}: RTL=(cls={cls},conf={conf},amp={amp},logits={[l0,l1,l2,l3]}) "
                f"vs PY=(cls={vec['golden_class']},conf={vec['golden_conf']},amp={vec['golden_amp']},logits={vec['golden_logits']})"
            )

    lat_us = max_cyc / 250.0
    summary = {
        "total_vectors": len(lines),
        "bit_exact_matches": len(lines) - mismatches,
        "mismatches": mismatches,
        "min_cycles": min_cyc,
        "max_cycles": max_cyc,
        "latency_us_at_250mhz": round(lat_us, 4),
        "latency_under_1p5us": lat_us < 1.5,
    }
    (args.sim_dir / "npu_bitexact_summary.json").write_text(json.dumps(summary, indent=2))
    print("\n=== Bit-Exact Python INT8 <-> XSim RTL Summary ===")
    print(json.dumps(summary, indent=2))
    if mismatches != 0 or lat_us >= 1.5:
        sys.exit(1)
    print("AF_PHONON_NPU_L1_BITEXACT_PASS")


if __name__ == "__main__":
    main()
