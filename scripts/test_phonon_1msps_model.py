#!/usr/bin/env python3
"""Unit tests for Phase 1 1.000 MS/s MKIDs phonon pulse model & KU5P int32 coincidence classifier."""
from __future__ import annotations

import math
import unittest

from phonon_1msps_model import (
    CLASS_FAST_GLITCH,
    CLASS_PHONON_BURST,
    CLASS_SINGLE_EVENT,
    ChannelConfig,
    InjectedPulse,
    Ku5pPhononPipelineModel,
    design_phonon_matched_fir,
    generate_iq_stream,
)


class TestPhonon1MspsModel(unittest.TestCase):
    def _make_channels(self, n_per_line: int = 8) -> list[ChannelConfig]:
        chans: list[ChannelConfig] = []
        idx = 0
        for line_id in (0, 1):
            for k in range(n_per_line):
                ang = (idx * 23.0) * math.pi / 180.0
                chans.append(
                    ChannelConfig(
                        ch_id=idx,
                        line_id=line_id,
                        i0=100000 - idx * 1200,
                        q0=-80000 + idx * 900,
                        cos_q15=int(round(math.cos(ang) * 32767)),
                        sin_q15=int(round(math.sin(ang) * 32767)),
                        threshold=25000,
                    )
                )
                idx += 1
        return chans

    def test_distinguishes_single_vs_phonon_burst_vs_glitch(self) -> None:
        channels = self._make_channels(n_per_line=8)  # 2 lines x 8 = 16 resonators
        fir = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=35.0)
        model = Ku5pPhononPipelineModel(
            channels=channels,
            fir_coeffs=fir,
            fir_shift=14,
            peak_win=16,
            deadtime=80,
            coinc_win_us=20,
            coinc_min_hits=3,
            glitch_max_width_us=6,
        )

        pulses = [
            # 1) Isolated single-pixel photon/TLS event on line 0 ch 2 at t=100 us
            InjectedPulse(
                kind="single",
                t0_us=100,
                channels=[2],
                amp=80000.0,
                tau_rise_us=2.0,
                tau_decay_us=40.0,
            ),
            # 2) Stress-relaxation athermal phonon burst crossing BOTH lines (5 pixels)
            #    with ballistic propagation delays 0..12 us at t=350 us
            InjectedPulse(
                kind="phonon_burst",
                t0_us=350,
                channels=[1, 3, 5, 9, 12],
                amp=95000.0,
                tau_rise_us=2.5,
                tau_decay_us=45.0,
                prop_delay_us=[0, 2, 5, 9, 12],
                burst_tag="stress_01",
            ),
            # 3) Fast 1-us electrical glitch on ch 14 at t=700 us (sharp spike)
            InjectedPulse(
                kind="glitch",
                t0_us=700,
                channels=[14],
                amp=450000.0,
            ),
        ]

        iq = generate_iq_stream(n_samples=1000, channels=channels, pulses=pulses, noise_sigma=800.0, seed=42)
        events = model.run_all(iq)

        singles = [e for e in events if e.ev_class == CLASS_SINGLE_EVENT]
        bursts = [e for e in events if e.ev_class == CLASS_PHONON_BURST]
        glitches = [e for e in events if e.ev_class == CLASS_FAST_GLITCH]

        self.assertEqual(len(singles), 1)
        self.assertEqual(singles[0].ch_id, 2)
        self.assertEqual(singles[0].coinc_hits, 1)
        self.assertGreaterEqual(singles[0].width_us, 8)
        self.assertLessEqual(abs(singles[0].trig_idx - 100), 6)

        self.assertEqual(len(bursts), 5)
        self.assertEqual({e.ch_id for e in bursts}, {1, 3, 5, 9, 12})
        self.assertEqual({e.burst_id for e in bursts}, {1})
        self.assertTrue(all(e.coinc_hits == 5 for e in bursts))
        by_ch = {e.ch_id: e for e in bursts}
        self.assertEqual(by_ch[1].dt_from_first_us, 0)
        self.assertLessEqual(abs(by_ch[12].dt_from_first_us - 12), 2)

        self.assertEqual(len(glitches), 1)
        self.assertEqual(glitches[0].ch_id, 14)

    def test_2x128_channel_capacity_simulation(self) -> None:
        """Smoke test scaling to 2 lines x 128 resonators (256 channels) @ 1 MS/s."""
        channels = self._make_channels(n_per_line=128)
        self.assertEqual(len(channels), 256)
        fir = design_phonon_matched_fir(n_taps=16, tau_rise_us=2.0, tau_decay_us=30.0)
        model = Ku5pPhononPipelineModel(
            channels=channels,
            fir_coeffs=fir,
            fir_shift=14,
            peak_win=12,
            deadtime=60,
            coinc_win_us=20,
            coinc_min_hits=4,
        )
        burst_chs = [10, 11, 12, 13, 64, 65, 130, 131, 132, 200, 201, 202]
        delays = [0, 1, 2, 3, 5, 6, 8, 9, 10, 13, 14, 15]
        pulses = [
            InjectedPulse(
                kind="phonon_burst",
                t0_us=120,
                channels=burst_chs,
                amp=110000.0,
                tau_rise_us=2.0,
                tau_decay_us=35.0,
                prop_delay_us=delays,
            )
        ]
        iq = generate_iq_stream(n_samples=300, channels=channels, pulses=pulses, noise_sigma=500.0, seed=7)
        events = model.run_all(iq)
        bursts = [e for e in events if e.ev_class == CLASS_PHONON_BURST]
        self.assertEqual(len(bursts), len(burst_chs))
        self.assertEqual({e.ch_id for e in bursts}, set(burst_chs))
        self.assertEqual({e.line_id for e in bursts}, {0, 1})
        self.assertEqual(len(events), len(burst_chs))


if __name__ == "__main__":
    unittest.main()
