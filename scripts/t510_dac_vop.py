#!/usr/bin/env python3
"""Official-driver-equivalent RFDC Gen3 DAC VOP calculator, planner, and rollback helper.

Grounded directly in AMD Vivado 2025.1 embeddedsw `rfdc_v13_0/src/xrfdc_ap.c`
(`XRFdc_SetDACVOP()`, `XRFdc_GetOutputCurr()`) and `xrfdc_hw.h` / `xrfdc.h`
(including the v13.0 2025-01-15 VCM-drop fix on `XRFDC_DAC_VOP_CTRL_OFFSET` 0x198).

Important boundaries:
  - Offline planning / simulation / Tcl generation only; NEVER probes unverified
    addresses on live hardware.
  - Register-derived nominal current (`code * 43.75 + 1400` uA) is NOT measured
    real board current; real power/RF amplitude must be verified on hardware.
  - Keeps all 8 physical DAC blocks (Tiles 0..3, Blocks 0 & 2) active.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# Verified T510 RFDC AXI base addresses (xczu47dr, 0x80000000 RFDC_S_AXI)
RFDC_BASE = 0x80000000
DAC_TILE_CTRL_BASES: Dict[int, int] = {
    0: 0x80004000,
    1: 0x80008000,
    2: 0x8000C000,
    3: 0x80010000,
}
DAC_8T8R_BLOCKS: Tuple[Tuple[int, int, int], ...] = (
    # (tile_id, block_id, block_base)
    (0, 0, 0x80006000),
    (0, 2, 0x80006800),
    (1, 0, 0x8000A000),
    (1, 2, 0x8000A800),
    (2, 0, 0x8000E000),
    (2, 2, 0x8000E800),
    (3, 0, 0x80012000),
    (3, 2, 0x80012800),
)

# Register offsets & masks verbatim from Vivado 2025.1 rfdc_v13_0 (xrfdc_hw.h / xrfdc.h / xrfdc_ap.c)
XRFDC_CPL_TYPE_OFFSET = 0x314  # relative to DAC tile ctrl/sts base
XRFDC_DAC_LINK_COUPLING_AC = 0x0
XRFDC_DAC_LINK_COUPLING_DC = 0x1

XRFDC_DAC_VOP_CTRL_OFFSET = 0x198
XRFDC_ADC_DAC_MC_CFG0_OFFSET = 0x1C4
XRFDC_ADC_DAC_MC_CFG2_OFFSET = 0x1CC
XRFDC_DAC_MC_CFG3_OFFSET = 0x1D0

XRFDC_DAC_VOP_CTRL_REG_UPDT_MASK = 0x0002
XRFDC_DAC_VOP_CTRL_TST_BLD_MASK = 0x0001
XRFDC_DAC_VOP_BLDR_LOW_BITS_MASK = 0x000F

XRFDC_DAC_MC_CFG0_CAS_BLDR_MASK = 0xE000
XRFDC_DAC_MC_CFG2_BLDGAIN_MASK = 0xFFC0
XRFDC_DAC_MC_CFG2_CAS_BIAS_MASK = 0x001F
XRFDC_DAC_MC_CFG2_GEN1_COMP_MASK = 0x0020
XRFDC_DAC_MC_CFG3_CSGAIN_MASK = 0xFFC0
XRFDC_DAC_MC_CFG3_CSGAIN_SHIFT = 6
XRFDC_DAC_MC_CFG3_OPT_LUT_MASK = 0x03F0
XRFDC_DAC_MC_CFG3_OPT_LUT_SHIFT = 4
XRFDC_DAC_MC_CFG3_OPT_MASK = 0x001F
XRFDC_DAC_MC_CFG3_UPDATE_MASK = 0x0020

XRFDC_VOP_AC_MIN_UA = 2250
XRFDC_VOP_AC_MAX_UA = 40500
XRFDC_VOP_DC_MIN_UA = 6400
XRFDC_VOP_DC_MAX_UA = 32000
XRFDC_MIN_I_UA_INT = 1400
XRFDC_STEP_I_UA = 43.75

# Tuned 64-entry LUTs verbatim from rfdc_v13_0/src/xrfdc_ap.c lines 2713-2729
BLDR_OPC_BIAS_AC: Tuple[int, ...] = (
    22542, 26637, 27661, 27661, 28686, 28686, 29710, 29711, 30735, 30735, 31760,
    31760, 32784, 32785, 33809, 33809, 34833, 34833, 35857, 36881, 37906, 38930,
    38930, 39954, 40978, 42003, 43027, 43027, 44051, 45075, 46100, 47124, 48148,
    49172, 50196, 51220, 52245, 53269, 53269, 54293, 55317, 56342, 57366, 58390,
    58390, 58390, 59415, 59415, 59415, 59415, 60439, 60439, 60439, 60439, 60439,
    60440, 62489, 62489, 63514, 63514, 63514, 64539, 64539, 64539,
)
BLDR_OPC_BIAS_DC: Tuple[int, ...] = (
    0, 0, 0, 0, 0, 0, 0, 21526, 22550, 23574, 24598, 25622, 26646, 27670, 28694,
    29718, 30742, 31766, 32790, 33814, 34838, 35862, 36886, 37910, 38934, 39958,
    40982, 42006, 43030, 44054, 45078, 46102, 47126, 48150, 49174, 50198, 51222,
    52246, 53270, 54294, 55318, 56342, 57366, 58390, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
)
CSC_BLDR_AC: Tuple[int, ...] = (
    49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152,
    49152, 49152, 49152, 40960, 40960, 40960, 40960, 40960, 40960, 40960, 40960, 40960, 40960,
    40960, 40960, 40960, 40960, 40960, 40960, 32768, 32768, 32768, 32768, 32768, 32768, 32768,
    32768, 32768, 32768, 32768, 32768, 32768, 32768, 32768, 32768, 24576, 24576, 24576, 24576,
    24576, 24576, 24576, 24576, 24576, 24576, 24576, 24576, 24576, 24576, 24576, 24576,
)
CSC_BLDR_DC: Tuple[int, ...] = (
    0, 0, 0, 0, 0, 0, 0, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152, 49152,
    40960, 40960, 40960, 40960, 40960, 40960, 40960, 40960, 32768, 32768, 32768, 32768,
    32768, 32768, 32768, 32768, 24576, 24576, 24576, 24576, 24576, 24576, 24576, 24576,
    16384, 16384, 16384, 16384, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
)
CSC_BIAS_AC: Tuple[int, ...] = (
    0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3,
    5, 5, 5, 5, 5, 5, 6, 7, 8, 9, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15, 16,
    16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 31, 31, 31, 31,
)
CSC_BIAS_DC: Tuple[int, ...] = (
    0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 5, 5, 5, 5, 5, 5,
    6, 7, 8, 9, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15, 16, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
)

# Pre-defined legal low-power VOP candidates (all within AC 2250..40500 uA and DC 6400..32000 uA)
CANDIDATE_PROFILES: Dict[str, Dict[str, Any]] = {
    "baseline_20ma": {
        "target_ua": 20000,
        "label": "Vivado Gen3 default nominal 20.0 mA",
        "relative_rf_db_vs_20ma": 0.0,
    },
    "cand_15ma": {
        "target_ua": 15000,
        "label": "Conservative low-power candidate 15.0 mA (-2.50 dB nominal vs 20 mA)",
        "relative_rf_db_vs_20ma": round(20.0 * math.log10(15000.0 / 20000.0), 2),
    },
    "cand_10ma": {
        "target_ua": 10000,
        "label": "Aggressive low-power candidate 10.0 mA (-6.02 dB nominal vs 20 mA)",
        "relative_rf_db_vs_20ma": round(20.0 * math.log10(10000.0 / 20000.0), 2),
    },
}


class VopConfigError(ValueError):
    """Raised when DAC VOP target or hardware state violates official RFDC driver rules."""


def decode_vop_code(cfg3_val: int) -> Tuple[int, float]:
    """Decode `MC_CFG3` (0x1D0) into `(code, nominal_ua)` via `XRFdc_GetOutputCurr` formula."""
    code = (cfg3_val & XRFDC_DAC_MC_CFG3_CSGAIN_MASK) >> XRFDC_DAC_MC_CFG3_CSGAIN_SHIFT
    nominal_ua = code * XRFDC_STEP_I_UA + float(XRFDC_MIN_I_UA_INT)
    return code, nominal_ua


def encode_vop_step(code: int, coupling: int) -> Dict[str, int]:
    """Compute official `XRFdc_SetDACVOP` register field values for one 10-bit `code`."""
    if not (0 <= code <= 1023):
        raise VopConfigError(f"VOP code out of 10-bit range: {code}")
    if coupling == XRFDC_DAC_LINK_COUPLING_AC:
        bldr_lut, csc_bldr_lut, csc_bias_lut = BLDR_OPC_BIAS_AC, CSC_BLDR_AC, CSC_BIAS_AC
    elif coupling == XRFDC_DAC_LINK_COUPLING_DC:
        bldr_lut, csc_bldr_lut, csc_bias_lut = BLDR_OPC_BIAS_DC, CSC_BLDR_DC, CSC_BIAS_DC
    else:
        raise VopConfigError(f"unsupported link coupling value: {coupling}")
    opt_idx = (code & XRFDC_DAC_MC_CFG3_OPT_LUT_MASK) >> XRFDC_DAC_MC_CFG3_OPT_LUT_SHIFT
    cfg0_field = csc_bldr_lut[opt_idx]
    cfg2_field = bldr_lut[opt_idx] | ((code & XRFDC_DAC_VOP_BLDR_LOW_BITS_MASK) << XRFDC_DAC_MC_CFG3_CSGAIN_SHIFT)
    cfg3_field = (code << XRFDC_DAC_MC_CFG3_CSGAIN_SHIFT) | csc_bias_lut[opt_idx]
    return {
        "code": code,
        "opt_idx": opt_idx,
        "nominal_ua": round(code * XRFDC_STEP_I_UA + XRFDC_MIN_I_UA_INT, 2),
        "cfg0_mask": XRFDC_DAC_MC_CFG0_CAS_BLDR_MASK,
        "cfg0_val": cfg0_field,
        "cfg2_mask": XRFDC_DAC_MC_CFG2_BLDGAIN_MASK | XRFDC_DAC_MC_CFG2_CAS_BIAS_MASK,
        "cfg2_val": cfg2_field,
        "cfg3_mask": XRFDC_DAC_MC_CFG3_CSGAIN_MASK | XRFDC_DAC_MC_CFG3_OPT_MASK,
        "cfg3_val": cfg3_field,
        "cfg3_update_mask": XRFDC_DAC_MC_CFG3_UPDATE_MASK,
    }


def compute_vop_ramp_steps(current_ua: float, target_ua: int, coupling: int) -> List[Dict[str, int]]:
    """Replicate `XRFdc_SetDACVOP()` ±10% stepped ramp loop verbatim."""
    if coupling == XRFDC_DAC_LINK_COUPLING_AC:
        lo, hi = XRFDC_VOP_AC_MIN_UA, XRFDC_VOP_AC_MAX_UA
    elif coupling == XRFDC_DAC_LINK_COUPLING_DC:
        lo, hi = XRFDC_VOP_DC_MIN_UA, XRFDC_VOP_DC_MAX_UA
    else:
        raise VopConfigError(f"unsupported link coupling value: {coupling}")

    if target_ua < lo or target_ua > hi:
        mode_s = "AC" if coupling == XRFDC_DAC_LINK_COUPLING_AC else "DC"
        raise VopConfigError(
            f"target_ua={target_ua} out of legal {mode_s}-coupled range [{lo}, {hi}] uA"
        )
    if current_ua <= 0:
        raise VopConfigError(f"invalid starting current_ua={current_ua}")

    target_f = float(target_ua)
    cur_f = float(current_ua)
    steps: List[Dict[str, int]] = []
    # Match exact C loop: while (uACurrentInt != uACurrentNext)
    guard = 0
    while cur_f != target_f:
        guard += 1
        if guard > 200:
            raise VopConfigError("VOP ramp exceeded 200 iterations")
        if cur_f < target_f:
            cur_f += cur_f / 10.0
            if cur_f > target_f:
                cur_f = target_f
        else:
            cur_f -= cur_f / 10.0
            if cur_f < target_f:
                cur_f = target_f
        code = int((cur_f - XRFDC_MIN_I_UA_INT) / XRFDC_STEP_I_UA)
        steps.append(encode_vop_step(code, coupling))
    if not steps:
        code = int((target_f - XRFDC_MIN_I_UA_INT) / XRFDC_STEP_I_UA)
        steps.append(encode_vop_step(code, coupling))
    return steps


def audit_legacy_bringup_sequence(codes: Sequence[int] = (600, 800, 1020)) -> Dict[str, Any]:
    """Audit historical `t510_r4_8t8r_bringup.tcl` hand-written VOP loop against `xrfdc_ap.c`."""
    decoded = []
    for c in codes:
        ua = c * XRFDC_STEP_I_UA + XRFDC_MIN_I_UA_INT
        decoded.append({
            "code": c,
            "nominal_ua_if_latched": ua,
            "exceeds_ac_max_40500ua": ua > XRFDC_VOP_AC_MAX_UA,
            "exceeds_dc_max_32000ua": ua > XRFDC_VOP_DC_MAX_UA,
        })
    return {
        "legacy_codes": list(codes),
        "decoded": decoded,
        "findings": [
            "0x1C4 (MC_CFG0) was overwritten with (code<<6)|0x1F instead of read-modify-write on CAS_BLDR_MASK (0xE000).",
            "0x1CC (MC_CFG2) was overwritten with 0x1 instead of BldrOPCBias[OptIdx]|((code&0xF)<<6) in 0xFFDF.",
            "0x1D0 (MC_CFG3) wrote (code<<6)|0x1F with bit 5 (UPDATE_MASK=0x0020) = 0, never pulsing latch bit.",
            "0x198 (VOP_CTRL) set bit 0 without clearing bit 1 (REG_UPDT_MASK=0x2).",
            "code=1020 maps to 46,025 uA (> 40,500 uA AC max, > 32,000 uA DC max); real current is unmeasured.",
        ],
    }


@dataclass
class DacBlockSnapshot:
    tile_id: int
    block_id: int
    block_base: int
    coupling: int
    vop_ctrl_198: int
    mc_cfg0_1c4: int
    mc_cfg2_1cc: int
    mc_cfg3_1d0: int


class DacVopController:
    """Applies official `XRFdc_SetDACVOP` flow with readback verification and automatic rollback."""

    def __init__(
        self,
        read_reg: Callable[[int], int],
        write_reg: Callable[[int, int], None],
        *,
        expected_coupling: Optional[int] = None,
    ) -> None:
        self._read = read_reg
        self._write = write_reg
        self.expected_coupling = expected_coupling

    def _clr_set(self, addr: int, mask: int, val: int) -> int:
        cur = self._read(addr)
        nxt = (cur & (~mask & 0xFFFFFFFF)) | (val & mask)
        self._write(addr, nxt)
        return nxt

    def snapshot_block(self, tile_id: int, block_id: int, block_base: int) -> DacBlockSnapshot:
        tile_base = DAC_TILE_CTRL_BASES[tile_id]
        coupling = self._read(tile_base + XRFDC_CPL_TYPE_OFFSET) & 0x1
        return DacBlockSnapshot(
            tile_id=tile_id,
            block_id=block_id,
            block_base=block_base,
            coupling=coupling,
            vop_ctrl_198=self._read(block_base + XRFDC_DAC_VOP_CTRL_OFFSET),
            mc_cfg0_1c4=self._read(block_base + XRFDC_ADC_DAC_MC_CFG0_OFFSET),
            mc_cfg2_1cc=self._read(block_base + XRFDC_ADC_DAC_MC_CFG2_OFFSET),
            mc_cfg3_1d0=self._read(block_base + XRFDC_DAC_MC_CFG3_OFFSET),
        )

    def restore_snapshot(self, snap: DacBlockSnapshot) -> None:
        """Restore a DAC block to its pre-change register snapshot (with UPDATE pulse)."""
        b = snap.block_base
        self._write(b + XRFDC_DAC_VOP_CTRL_OFFSET, snap.vop_ctrl_198)
        self._write(b + XRFDC_ADC_DAC_MC_CFG0_OFFSET, snap.mc_cfg0_1c4)
        self._write(b + XRFDC_ADC_DAC_MC_CFG2_OFFSET, snap.mc_cfg2_1cc)
        self._write(b + XRFDC_DAC_MC_CFG3_OFFSET, snap.mc_cfg3_1d0)
        self._clr_set(
            b + XRFDC_DAC_MC_CFG3_OFFSET,
            XRFDC_DAC_MC_CFG3_UPDATE_MASK,
            XRFDC_DAC_MC_CFG3_UPDATE_MASK,
        )

    def apply_target_8t8r(
        self,
        target_ua: int,
        *,
        blocks: Sequence[Tuple[int, int, int]] = DAC_8T8R_BLOCKS,
        driver_v13_vcm_fix: bool = True,
    ) -> Dict[str, Any]:
        """Apply legal `target_ua` across all 8 physical DAC blocks; rollback all on any error/interrupt."""
        snapshots: List[DacBlockSnapshot] = []
        applied: List[DacBlockSnapshot] = []
        per_block: List[Dict[str, Any]] = []

        # Phase 1: Read-only pre-flight across all blocks (zero writes before validation passes)
        plans: List[Tuple[DacBlockSnapshot, List[Dict[str, int]]]] = []
        for tile_id, block_id, bbase in blocks:
            snap = self.snapshot_block(tile_id, block_id, bbase)
            if self.expected_coupling is not None and snap.coupling != self.expected_coupling:
                raise VopConfigError(
                    f"DAC T{tile_id} B{block_id}: coupling mismatch (hw={snap.coupling} != expected={self.expected_coupling})"
                )
            if (snap.mc_cfg2_1cc & XRFDC_DAC_MC_CFG2_GEN1_COMP_MASK) != 0:
                raise VopConfigError(
                    f"DAC T{tile_id} B{block_id}: Gen1 compatibility mode bit set (0x1CC=0x{snap.mc_cfg2_1cc:08X}); VOP forbidden"
                )
            cur_code, cur_ua = decode_vop_code(snap.mc_cfg3_1d0)
            steps = compute_vop_ramp_steps(cur_ua, target_ua, snap.coupling)
            snapshots.append(snap)
            plans.append((snap, steps))

        # Phase 2: Execute official stepped write + readback verification; rollback on ANY failure/interrupt
        try:
            for snap, steps in plans:
                applied.append(snap)
                b = snap.block_base
                vop_ctrl_val = 0x1 if driver_v13_vcm_fix else 0x0
                self._clr_set(
                    b + XRFDC_DAC_VOP_CTRL_OFFSET,
                    XRFDC_DAC_VOP_CTRL_REG_UPDT_MASK | XRFDC_DAC_VOP_CTRL_TST_BLD_MASK,
                    vop_ctrl_val,
                )
                for st in steps:
                    self._clr_set(b + XRFDC_ADC_DAC_MC_CFG0_OFFSET, st["cfg0_mask"], st["cfg0_val"])
                    self._clr_set(b + XRFDC_ADC_DAC_MC_CFG2_OFFSET, st["cfg2_mask"], st["cfg2_val"])
                    self._clr_set(b + XRFDC_DAC_MC_CFG3_OFFSET, st["cfg3_mask"], st["cfg3_val"])
                    self._clr_set(
                        b + XRFDC_DAC_MC_CFG3_OFFSET,
                        XRFDC_DAC_MC_CFG3_UPDATE_MASK,
                        XRFDC_DAC_MC_CFG3_UPDATE_MASK,
                    )
                rb_cfg3 = self._read(b + XRFDC_DAC_MC_CFG3_OFFSET)
                rb_code, rb_ua = decode_vop_code(rb_cfg3)
                exp_code = steps[-1]["code"]
                if rb_code != exp_code:
                    raise RuntimeError(
                        f"DAC T{snap.tile_id} B{snap.block_id} VOP readback mismatch: "
                        f"got code={rb_code} (0x{rb_cfg3:08X}) != expected code={exp_code}"
                    )
                per_block.append({
                    "tile_id": snap.tile_id,
                    "block_id": snap.block_id,
                    "coupling": "AC" if snap.coupling == XRFDC_DAC_LINK_COUPLING_AC else "DC",
                    "steps": len(steps),
                    "final_code": rb_code,
                    "nominal_ua": rb_ua,
                })
            return {
                "ok": True,
                "target_ua": target_ua,
                "blocks_updated": len(per_block),
                "rolled_back": False,
                "per_block": per_block,
                "note": "Nominal current derived from MC_CFG3 register code; actual RF power & board 12V current require live measurement.",
            }
        except BaseException as exc:
            rollback_errors: List[str] = []
            for snap in reversed(applied):
                try:
                    self.restore_snapshot(snap)
                except Exception as rb_exc:  # noqa: BLE001
                    rollback_errors.append(f"T{snap.tile_id}B{snap.block_id}:{rb_exc}")
            if isinstance(exc, Exception):
                return {
                    "ok": False,
                    "target_ua": target_ua,
                    "blocks_updated": len(per_block),
                    "rolled_back": True,
                    "rolled_back_blocks": len(applied),
                    "rollback_errors": rollback_errors,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            raise


def estimate_vop_tradeoffs(
    target_ua: int,
    *,
    baseline_ua: int = 20000,
    dac_avtt_v: float = 3.0,
    n_dacs: int = 8,
    baseline_loopback_mag: float = 800000.0,
    rf_threshold_mag: float = 25000.0,
) -> Dict[str, Any]:
    """Estimate first-order power delta vs RF amplitude margin (clearly marked ESTIMATE, not measured)."""
    ratio = float(target_ua) / float(baseline_ua)
    db_delta = 20.0 * math.log10(ratio)
    # First-order output-stage AVTT current savings (8 DACs * delta_I * AVTT; excludes fixed analog/digital overhead)
    delta_i_a = n_dacs * (baseline_ua - target_ua) * 1e-6
    est_avtt_power_delta_w = round(delta_i_a * dac_avtt_v, 3)
    est_mag = round(baseline_loopback_mag * ratio, 1)
    return {
        "is_estimate_not_measured": True,
        "target_ua": target_ua,
        "baseline_ua": baseline_ua,
        "dac_avtt_v_assumed": dac_avtt_v,
        "n_dacs": n_dacs,
        "nominal_rf_amplitude_db_vs_baseline": round(db_delta, 2),
        "est_output_stage_avtt_power_saving_w": est_avtt_power_delta_w,
        "est_loopback_mag": est_mag,
        "frozen_rf_threshold_mag": rf_threshold_mag,
        "est_margin_vs_threshold_x": round(est_mag / rf_threshold_mag, 1),
    }


if __name__ == "__main__":
    summary = {
        "legacy_audit": audit_legacy_bringup_sequence(),
        "candidates_vs_20ma": {
            k: estimate_vop_tradeoffs(v["target_ua"])
            for k, v in CANDIDATE_PROFILES.items()
        },
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
