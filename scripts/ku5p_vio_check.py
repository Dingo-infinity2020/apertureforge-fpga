#!/usr/bin/env python3
"""Version-controlled KU5P VIO snapshot parser & A3 hardware-counter validator.

Parses one Vivado batch VIO capture block (`JSON_START` .. `JSON_END`), verifies
the expected KU5P firmware ID (`USR_ACCESS`, default 0xaf000016), VIO command
register (`OUT:vio_cmd`), 4-lane CMAC alignment/lock bits, and all required
datapath hardware counters with same-window packet/frame conservation.
"""
import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional, Union

DEFAULT_EXPECTED_USR_ACCESS = 0xAF000016
DEFAULT_EXPECTED_VIO_CMD = 0x0618C00

FIELDS = {
    "status": "status_word",
    "locks": "snap_data_sys_1",
    "udp_rx_ok": "snap_data_sys_2",
    "fcs_and_udp_errors": "snap_data_sys_8",
    "fec_corr": "snap_data_sys_9",
    "fec_uncorr": "snap_data_sys_10",
    "bridge_in": "snap_data_sys_13",
    "bridge_drop": "snap_data_sys",
    "bridge_out": "snap_pcie_sys_1",
    "seq_gap": "snap_pcie_sys_11",
    "bad_frames_and_rf_mask": "snap_pcie_sys_12",
}


def _parse_hex_int(val: Union[int, str]) -> int:
    if isinstance(val, int):
        return val
    return int(str(val).strip(), 16)


def check(
    raw: str,
    expected_usr_access: Union[int, str] = DEFAULT_EXPECTED_USR_ACCESS,
    expected_vio_cmd: Union[int, str] = DEFAULT_EXPECTED_VIO_CMD,
) -> Dict[str, Any]:
    lines = [ln for ln in raw.splitlines() if not ln.lstrip().startswith("#")]
    cleaned = "\n".join(lines) + "\n"
    if cleaned.count("JSON_START\n") != 1 or cleaned.count("JSON_END\n") != 1:
        raise ValueError("expected exactly one VIO capture")
    block = cleaned.split("JSON_START\n", 1)[1].split("JSON_END\n", 1)[0]
    data: Dict[str, str] = {}
    for line in block.splitlines():
        s = line.strip()
        if not s:
            continue
        key, sep, val = s.partition("=")
        if not sep or key in data:
            raise ValueError(f"malformed or duplicate VIO field {key!r}")
        data[key] = val.strip()

    exp_usr = _parse_hex_int(expected_usr_access)
    exp_cmd = _parse_hex_int(expected_vio_cmd)
    if "USR_ACCESS" not in data:
        raise ValueError("missing USR_ACCESS in VIO capture")
    got_usr = int(data["USR_ACCESS"], 16)
    if got_usr != exp_usr:
        raise ValueError(f"unexpected USR_ACCESS: 0x{got_usr:08x} != expected 0x{exp_usr:08x}")

    if "OUT:vio_cmd" not in data:
        raise ValueError("missing OUT:vio_cmd in VIO capture")
    got_cmd = int(data["OUT:vio_cmd"], 16)
    if got_cmd != exp_cmd:
        raise ValueError(f"unexpected OUT:vio_cmd: 0x{got_cmd:x} != expected 0x{exp_cmd:x}")

    vals: Dict[str, Any] = {"usr_access": f"0x{got_usr:08x}", "vio_cmd": f"0x{got_cmd:x}"}
    for key, probe in FIELDS.items():
        probe_key = f"IN:{probe}"
        if probe_key not in data:
            raise ValueError(f"missing required KU5P hardware counter {probe_key} ({key})")
        vals[key] = int(data[probe_key], 16)

    if (vals["locks"] & 0xF00FFFFF) != 0xF00FFFFF:
        raise ValueError(f"KU5P CMAC not fully aligned: locks=0x{vals['locks']:08x}")
    vals["bad_frames"] = vals["bad_frames_and_rf_mask"] & 0xFFFF
    vals["active_rf_mask"] = (vals["bad_frames_and_rf_mask"] >> 16) & 0xFFFF
    return vals


def validate_post_run_counters(
    vals: Dict[str, Any],
    *,
    baseline_vals: Optional[Dict[str, Any]] = None,
    frames_good: Optional[int] = None,
    expected_frames: Optional[int] = None,
    t510_tx_packets: Optional[int] = None,
    t510_fifo_drops: Optional[int] = None,
    xdma_frames: Optional[int] = None,
    formal_a3: bool = False,
    require_conservation: bool = True,
    stop_drain_verified: bool = False,
    allow_tail_frames: int = 0,
    allow_tail_drops: int = 0,
    max_inflight_residual: int = 0,
    expected_rf_mask: Optional[int] = None,
) -> Dict[str, Any]:
    """Validate KU5P/T510/XDMA/Host counters for zero datapath errors and same-window conservation."""
    errors = []
    deltas: Dict[str, int] = {}

    required_err_keys = ("fcs_and_udp_errors", "fec_uncorr", "seq_gap")
    required_cnt_keys = ("udp_rx_ok", "bridge_in", "bridge_out", "bridge_drop")
    for k in required_err_keys + required_cnt_keys:
        v = vals.get(k)
        if not isinstance(v, int):
            errors.append(f"missing_counter:{k}")
            continue
        if baseline_vals is not None:
            bv = baseline_vals.get(k)
            if not isinstance(bv, int):
                errors.append(f"missing_baseline_counter:{k}")
                continue
            d = v - bv
            if d < 0:
                errors.append(f"negative_counter_delta:{k}:{v}-{bv}={d}")
                continue
            deltas[k] = d
        else:
            deltas[k] = v

    for k in required_err_keys:
        if k in deltas and deltas[k] != 0:
            errors.append(f"nonzero_{k}:{deltas[k]}")

    bf_val = vals.get("bad_frames_and_rf_mask")
    if isinstance(bf_val, int):
        bad_frames_now = bf_val & 0xFFFF
        active_rf_mask = (bf_val >> 16) & 0xFFFF
        deltas["bad_frames"] = bad_frames_now
        deltas["active_rf_mask"] = active_rf_mask
        if baseline_vals is not None and isinstance(baseline_vals.get("bad_frames_and_rf_mask"), int):
            base_bf = baseline_vals["bad_frames_and_rf_mask"] & 0xFFFF
            bf_delta = bad_frames_now - base_bf
            deltas["bad_frames_delta"] = bf_delta
            if bf_delta < 0:
                errors.append(f"negative_counter_delta:bad_frames:{bad_frames_now}-{base_bf}={bf_delta}")
            elif bf_delta != 0:
                errors.append(f"nonzero_bad_frames:{bf_delta}")
        elif bad_frames_now != 0:
            errors.append(f"nonzero_bad_frames:{bad_frames_now}")
        if expected_rf_mask is not None and active_rf_mask != expected_rf_mask:
            errors.append(f"unexpected_rf_mask:0x{active_rf_mask:04x}!=0x{expected_rf_mask:04x}")
    elif formal_a3 or expected_rf_mask is not None:
        errors.append("missing_counter:bad_frames_and_rf_mask")

    if isinstance(t510_fifo_drops, int) and t510_fifo_drops != 0:
        errors.append(f"nonzero_t510_fifo_drops:{t510_fifo_drops}")

    if formal_a3:
        if not isinstance(frames_good, int) or frames_good <= 0:
            errors.append("missing_boundary:frames_good")
        if not isinstance(expected_frames, int) or expected_frames <= 0:
            errors.append("missing_boundary:expected_frames")
        if not isinstance(t510_tx_packets, int):
            errors.append("missing_boundary:t510_tx_packets")
        if not isinstance(t510_fifo_drops, int):
            errors.append("missing_boundary:t510_fifo_drops")
        if not isinstance(xdma_frames, int):
            errors.append("missing_boundary:xdma_frames")
        if not stop_drain_verified:
            errors.append("missing_boundary:stop_drain_unverified")

    conservation: Dict[str, Any] = {"deltas": deltas}
    if require_conservation and all(k in deltas for k in required_cnt_keys):
        udp = deltas["udp_rx_ok"]
        b_in = deltas["bridge_in"]
        b_out = deltas["bridge_out"]
        b_drop = deltas["bridge_drop"]

        # 1. T510 TX -> KU5P UDP RX
        if isinstance(t510_tx_packets, int):
            t510_udp_diff = t510_tx_packets - udp
            conservation["t510_vs_udp_diff"] = t510_udp_diff
            if t510_udp_diff != 0:
                errors.append(f"t510_vs_udp_mismatch:t510={t510_tx_packets}!=udp={udp}")

        # 2. KU5P UDP RX -> Bridge In
        udp_in_diff = udp - b_in
        conservation["udp_vs_bridge_in_diff"] = udp_in_diff
        if udp_in_diff != 0:
            errors.append(f"udp_vs_bridge_in_mismatch:udp={udp}!=bridge_in={b_in}")

        # 3. Bridge In -> Bridge Out + Bridge Drop (+ bounded in-flight residual)
        inflight_residual = b_in - (b_out + b_drop)
        conservation["bridge_inflight_residual"] = inflight_residual
        if inflight_residual < 0 or inflight_residual > max_inflight_residual:
            errors.append(
                f"bridge_conservation_mismatch:in={b_in}:out={b_out}:drop={b_drop}:residual={inflight_residual}"
            )

        # 4. Bridge Drop accounting (only allowed if bounded post-stop tail is explicitly verified)
        conservation["bridge_drop"] = b_drop
        if b_drop > 0:
            if not stop_drain_verified or b_drop > allow_tail_drops:
                errors.append(f"unexplained_bridge_drop:{b_drop}:allow={allow_tail_drops}:drain={stop_drain_verified}")

        # 5. Bridge Out -> XDMA -> Host (frames_good) & Expected Window
        if isinstance(frames_good, int):
            if isinstance(expected_frames, int) and frames_good != expected_frames:
                errors.append(f"host_vs_expected_mismatch:frames_good={frames_good}!=expected={expected_frames}")
            if isinstance(xdma_frames, int) and xdma_frames != frames_good:
                errors.append(f"xdma_vs_host_mismatch:xdma={xdma_frames}!=host={frames_good}")

            tail_frames = b_out - frames_good
            conservation["bridge_out_vs_host_tail"] = tail_frames
            if tail_frames < 0:
                errors.append(f"bridge_out={b_out}<frames_good={frames_good}")
            elif tail_frames > 0:
                if not stop_drain_verified or tail_frames > allow_tail_frames:
                    errors.append(
                        f"unexplained_bridge_out_vs_host:bridge_out={b_out}:host={frames_good}:tail={tail_frames}:allow={allow_tail_frames}:drain={stop_drain_verified}"
                    )

    return {"ok": len(errors) == 0, "errors": errors, "conservation": conservation}


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate a saved KU5P VIO snapshot.")
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--expected-usr-access", default=f"0x{DEFAULT_EXPECTED_USR_ACCESS:08x}")
    ap.add_argument("--expected-vio-cmd", default=f"0x{DEFAULT_EXPECTED_VIO_CMD:x}")
    args = ap.parse_args()
    try:
        vals = check(
            args.snapshot.read_text(encoding="utf-8"),
            expected_usr_access=args.expected_usr_access,
            expected_vio_cmd=args.expected_vio_cmd,
        )
        print(json.dumps(vals, indent=2))
        return 0
    except (KeyError, ValueError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
