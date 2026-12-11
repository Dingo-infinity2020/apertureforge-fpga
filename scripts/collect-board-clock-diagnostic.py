"""Validate the two capture snapshots and summarize page-zero Si5338 readback."""

import argparse
import csv
import hashlib
import json
from pathlib import Path


REGISTERS = [255, 0, 2, 3, 27, 28, 29, 30, 31, 32, 33, 34, 36, 37, 38, 39, 218, 230, 241, 255]


def artifact(path):
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def snapshots(capture):
    with (capture / "si5338_reads.tsv").open(newline="") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    expected = [(name, reg) for name in ("a", "b") for reg in REGISTERS]
    if [(row["snapshot"], int(row["register"])) for row in rows] != expected:
        raise ValueError("Incomplete capture or unexpected register order")
    if any(int(row["error"]) or int(row["lines"]) != 3 for row in rows):
        raise ValueError("Failed read or unreleased bus")
    if any((int(b["sequence"]) - int(a["sequence"])) % 65536 != 1 for a, b in zip(rows, rows[1:])):
        raise ValueError("Discontinuous transaction sequence")
    if any(int(row["value_hex"], 16) & 1 for row in rows if int(row["register"]) == 255):
        raise ValueError("Capture not on page zero")
    return [{int(row["register"]): int(row["value_hex"], 16) for row in rows if row["snapshot"] == name}
            for name in ("a", "b")], sorted({int(row["clk_sel"]) for row in rows})


def decode(reg):
    p1_input = (reg[29] & 0x18) | ((reg[28] >> 2) & 7)
    return {
        "family_code": reg[2] & 63,
        "revision_code": reg[0] & 7,
        "device_grade_code": reg[3] >> 3,
        "p1_input_code": p1_input,
        "p1_input": {0: "IN1_IN2", 10: "IN3", 21: "XTAL"}.get(p1_input, "RESERVED"),
        "pfd_reference_code": reg[29] >> 5,
        "los_clkin": bool(reg[218] & 4),
        "los_fdbk": bool(reg[218] & 8),
        "pll_lol": bool(reg[218] & 16),
        "sys_cal": bool(reg[218] & 1),
        "all_outputs_disabled": bool(reg[230] & 16),
        "outputs": [{"clock": n, "mux_code": reg[31+n] >> 5,
                     "multisynth_power_down": bool(reg[31+n] & 2),
                     "driver_power_down": bool(reg[31+n] & 1),
                     "oe_bar": bool(reg[230] & (1 << n)),
                     "format_code": reg[36+n] & 7} for n in range(4)],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("candidate", type=Path)
    cli.add_argument("simulation", type=Path)
    cli.add_argument("capture", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    capture_log = (args.capture / "capture.stdout.txt").read_text().splitlines()
    if (args.capture / "status.txt").read_text().strip() != "COMPLETE" or "AF_CLOCK_DIAGNOSTIC_CAPTURE_COMPLETE" not in capture_log:
        raise ValueError("No successful hardware capture")
    if capture_log.count("AF_CLOCK_DIAGNOSTIC_SRAM_PROGRAMMED") != 1:
        raise ValueError("Expected one actual SRAM program marker")
    marker = args.simulation / "simulation_pass.txt"
    if marker.read_text().strip() != "PASS i2c_readonly_checks=10":
        raise ValueError("Required protocol simulation missing")
    frozen = args.candidate / "source_snapshot.json"
    if frozen.read_bytes() != (args.simulation / frozen.name).read_bytes():
        raise ValueError("Protocol simulation and implementation source differ")
    registers, clk_sel = snapshots(args.capture)
    report = {
        "status": "BOARD_READBACK_COMPLETE", "firmware": "AF000003", "clk_sel": clk_sel,
        "register_snapshots_page_zero": registers, "decoded_snapshots": [decode(reg) for reg in registers],
        "changed_registers": [reg for reg, val in registers[0].items() if registers[1][reg] != val],
        "limit": "Readback only. No frequency, configuration-write or GT/100GbE acceptance.",
        "artifacts": [artifact(p) for p in [marker, frozen, args.candidate / "af_board_clock_diagnostic.bit",
                      args.candidate / "af_board_clock_diagnostic.ltx", args.capture / "source_snapshot.json",
                      args.capture / "si5338_reads.tsv", args.capture / "capture.stdout.txt"]],
    }
    with args.output.open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")
    print(json.dumps(report["decoded_snapshots"]))


if __name__ == "__main__":
    main()
