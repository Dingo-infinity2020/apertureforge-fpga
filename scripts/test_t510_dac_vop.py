#!/usr/bin/env python3
"""Offline unit tests for official-driver-equivalent RFDC Gen3 DAC VOP module (V0)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Dict

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import t510_dac_vop as vop  # noqa: E402


class FakeRfdcRegs:
    """In-memory RFDC register bank supporting injection of readback failure or interrupt."""

    def __init__(
        self,
        *,
        coupling: int = vop.XRFDC_DAC_LINK_COUPLING_AC,
        init_ua: int = 20000,
        gen1_compat_block: int = -1,
        corrupt_readback_block: int = -1,
        interrupt_on_write_idx: int = -1,
    ) -> None:
        self.regs: Dict[int, int] = {}
        self.write_count = 0
        self.corrupt_readback_block = corrupt_readback_block
        self.interrupt_on_write_idx = interrupt_on_write_idx
        self.interrupt_fired = False
        init_code = int((init_ua - vop.XRFDC_MIN_I_UA_INT) / vop.XRFDC_STEP_I_UA)
        step = vop.encode_vop_step(init_code, coupling)

        for tid, tbase in vop.DAC_TILE_CTRL_BASES.items():
            self.regs[tbase + vop.XRFDC_CPL_TYPE_OFFSET] = coupling

        for idx, (tid, bid, bbase) in enumerate(vop.DAC_8T8R_BLOCKS):
            self.regs[bbase + vop.XRFDC_DAC_VOP_CTRL_OFFSET] = 0x00000000
            self.regs[bbase + vop.XRFDC_ADC_DAC_MC_CFG0_OFFSET] = step["cfg0_val"] | 0x0123
            cfg2 = step["cfg2_val"]
            if idx == gen1_compat_block:
                cfg2 |= vop.XRFDC_DAC_MC_CFG2_GEN1_COMP_MASK
            self.regs[bbase + vop.XRFDC_ADC_DAC_MC_CFG2_OFFSET] = cfg2
            self.regs[bbase + vop.XRFDC_DAC_MC_CFG3_OFFSET] = step["cfg3_val"]

    def read(self, addr: int) -> int:
        val = self.regs.get(addr, 0)
        if self.corrupt_readback_block >= 0:
            _, _, bad_base = vop.DAC_8T8R_BLOCKS[self.corrupt_readback_block]
            if addr == bad_base + vop.XRFDC_DAC_MC_CFG3_OFFSET and (val & vop.XRFDC_DAC_MC_CFG3_UPDATE_MASK):
                return (val & ~vop.XRFDC_DAC_MC_CFG3_CSGAIN_MASK) | (123 << vop.XRFDC_DAC_MC_CFG3_CSGAIN_SHIFT)
        return val

    def write(self, addr: int, val: int) -> None:
        self.write_count += 1
        if (
            self.interrupt_on_write_idx > 0
            and self.write_count == self.interrupt_on_write_idx
            and not self.interrupt_fired
        ):
            self.interrupt_fired = True
            raise KeyboardInterrupt("simulated_sigint_mid_vop_update")
        self.regs[addr] = val & 0xFFFFFFFF


class TestT510DacVop(unittest.TestCase):
    def test_legal_ac_15ma_and_10ma_stepped_update_preserves_unmasked_bits(self) -> None:
        hw = FakeRfdcRegs(coupling=vop.XRFDC_DAC_LINK_COUPLING_AC, init_ua=20000)
        ctrl = vop.DacVopController(hw.read, hw.write, expected_coupling=vop.XRFDC_DAC_LINK_COUPLING_AC)
        res = ctrl.apply_target_8t8r(15000)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["blocks_updated"], 8)
        self.assertFalse(res["rolled_back"])
        exp_code = int((15000 - vop.XRFDC_MIN_I_UA_INT) / vop.XRFDC_STEP_I_UA)
        for blk in res["per_block"]:
            self.assertEqual(blk["final_code"], exp_code)
            self.assertGreaterEqual(blk["steps"], 3)
        # Verify unmasked lower bits (0x0123) of MC_CFG0 were preserved (not clobbered like legacy script)
        for _, _, bbase in vop.DAC_8T8R_BLOCKS:
            self.assertEqual(hw.regs[bbase + vop.XRFDC_ADC_DAC_MC_CFG0_OFFSET] & 0x1FFF, 0x0123)
            self.assertEqual(hw.regs[bbase + vop.XRFDC_DAC_VOP_CTRL_OFFSET] & 0x3, 0x1)
            self.assertNotEqual(hw.regs[bbase + vop.XRFDC_DAC_MC_CFG3_OFFSET] & vop.XRFDC_DAC_MC_CFG3_UPDATE_MASK, 0)

        res10 = ctrl.apply_target_8t8r(10000)
        self.assertTrue(res10["ok"], res10)
        self.assertEqual(res10["blocks_updated"], 8)

    def test_rejects_out_of_range_coupling_mismatch_and_gen1_compat_before_any_write(self) -> None:
        # 1. AC out of range (> 40500 uA, e.g. legacy code 1020 -> 46025 uA)
        hw = FakeRfdcRegs(coupling=vop.XRFDC_DAC_LINK_COUPLING_AC, init_ua=20000)
        ctrl = vop.DacVopController(hw.read, hw.write)
        with self.assertRaises(vop.VopConfigError):
            ctrl.apply_target_8t8r(46025)
        with self.assertRaises(vop.VopConfigError):
            ctrl.apply_target_8t8r(2000)
        self.assertEqual(hw.write_count, 0)

        # 2. DC coupling rejects 35000 uA (> 32000 uA DC max) and 5000 uA (< 6400 uA DC min)
        hw_dc = FakeRfdcRegs(coupling=vop.XRFDC_DAC_LINK_COUPLING_DC, init_ua=20000)
        ctrl_dc = vop.DacVopController(hw_dc.read, hw_dc.write, expected_coupling=vop.XRFDC_DAC_LINK_COUPLING_DC)
        with self.assertRaises(vop.VopConfigError):
            ctrl_dc.apply_target_8t8r(35000)
        with self.assertRaises(vop.VopConfigError):
            ctrl_dc.apply_target_8t8r(5000)
        self.assertEqual(hw_dc.write_count, 0)

        # 3. Coupling mismatch (hardware DC vs expected AC)
        ctrl_mismatch = vop.DacVopController(hw_dc.read, hw_dc.write, expected_coupling=vop.XRFDC_DAC_LINK_COUPLING_AC)
        with self.assertRaises(vop.VopConfigError):
            ctrl_mismatch.apply_target_8t8r(15000)
        self.assertEqual(hw_dc.write_count, 0)

        # 4. Gen1 compatibility mode set on block 3 -> zero writes to any block
        hw_gen1 = FakeRfdcRegs(coupling=vop.XRFDC_DAC_LINK_COUPLING_AC, init_ua=20000, gen1_compat_block=3)
        ctrl_gen1 = vop.DacVopController(hw_gen1.read, hw_gen1.write)
        with self.assertRaises(vop.VopConfigError):
            ctrl_gen1.apply_target_8t8r(15000)
        self.assertEqual(hw_gen1.write_count, 0)

    def test_readback_failure_triggers_full_rollback_of_updated_blocks(self) -> None:
        hw = FakeRfdcRegs(coupling=vop.XRFDC_DAC_LINK_COUPLING_AC, init_ua=20000, corrupt_readback_block=2)
        before = dict(hw.regs)
        ctrl = vop.DacVopController(hw.read, hw.write)
        res = ctrl.apply_target_8t8r(15000)
        self.assertFalse(res["ok"])
        self.assertTrue(res["rolled_back"])
        self.assertEqual(res["rolled_back_blocks"], 3)
        self.assertEqual(res["rollback_errors"], [])
        # Blocks 0..2 must be restored to their exact original CSGAIN code (20 mA)
        orig_code, _ = vop.decode_vop_code(before[vop.DAC_8T8R_BLOCKS[0][2] + vop.XRFDC_DAC_MC_CFG3_OFFSET])
        for _, _, bbase in vop.DAC_8T8R_BLOCKS:
            cur_code, _ = vop.decode_vop_code(hw.regs[bbase + vop.XRFDC_DAC_MC_CFG3_OFFSET])
            self.assertEqual(cur_code, orig_code)
            self.assertEqual(
                hw.regs[bbase + vop.XRFDC_ADC_DAC_MC_CFG0_OFFSET],
                before[bbase + vop.XRFDC_ADC_DAC_MC_CFG0_OFFSET],
            )

    def test_interrupt_mid_sequence_restores_all_touched_blocks_and_reraises(self) -> None:
        hw = FakeRfdcRegs(coupling=vop.XRFDC_DAC_LINK_COUPLING_AC, init_ua=20000, interrupt_on_write_idx=15)
        before = dict(hw.regs)
        ctrl = vop.DacVopController(hw.read, hw.write)
        with self.assertRaises(KeyboardInterrupt):
            ctrl.apply_target_8t8r(15000)
        orig_code, _ = vop.decode_vop_code(before[vop.DAC_8T8R_BLOCKS[0][2] + vop.XRFDC_DAC_MC_CFG3_OFFSET])
        for _, _, bbase in vop.DAC_8T8R_BLOCKS:
            cur_code, _ = vop.decode_vop_code(hw.regs[bbase + vop.XRFDC_DAC_MC_CFG3_OFFSET])
            self.assertEqual(cur_code, orig_code)

    def test_legacy_bringup_audit_identifies_overrange_and_missing_update_bit(self) -> None:
        audit = vop.audit_legacy_bringup_sequence((600, 800, 1020))
        self.assertEqual(len(audit["decoded"]), 3)
        self.assertTrue(audit["decoded"][-1]["exceeds_ac_max_40500ua"])
        self.assertEqual(audit["decoded"][-1]["nominal_ua_if_latched"], 46025.0)
        self.assertGreaterEqual(len(audit["findings"]), 5)


if __name__ == "__main__":
    unittest.main()
