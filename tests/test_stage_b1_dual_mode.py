#!/usr/bin/env python3
"""Regression suite for Stage A / Stage B1 dual-mode decoder & offline pulse reconstruction."""
import math
import os
import sys
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from af_dual_mode_decode import (
    DualModeStreamDecoder,
    PacketHeader,
    ProtocolError,
    pack_packet,
    reconstruct_pulses,
)
from stage_b0_causal_eval import causal_fixed_point_decimate
from stage_b0_ref_model import (
    FS_IN_HZ,
    design_fir_kaiser_lpf,
    make_kids_pulse_train,
    quantize_taps_s16,
)


def test_1_stage_a_golden():
    iq = np.arange(2000, dtype="<i4").reshape(1, 1000, 2)
    hdr = PacketHeader(0, 0x0503, 10, 5000, 1, 0, 1000, 1, 2, 0, 42)
    raw = pack_packet(hdr, iq)
    assert len(raw) == 8032
    dec = DualModeStreamDecoder(strict_stage_a=True)
    out = list(dec.feed(raw))
    st = dec.finalize()
    assert len(out) == 1 and out[0][0].is_stage_a
    assert np.array_equal(out[0][1], iq)
    assert st.packets_stage_a == 1 and st.trailing_bytes == 0
    print("[PASS] 1/5 stage_a_golden_8032B")


def test_2_stage_b_variable_tones_and_chunking():
    # Pack n_tones=1, 2, 3, 4 (1056, 2080, 3104, 4128 B) with pps rollover & cfg_epoch change
    pkts = []
    expected_iqs = []
    sidx = 0
    for idx, n_tones in enumerate([1, 2, 3, 4, 4, 4]):
        iq = (np.arange(128 * n_tones * 2, dtype="<i4") + idx * 1000).reshape(128, n_tones, 2)
        meta = (3 << 8) | ((1 << n_tones) - 1)
        hdr = PacketHeader(
            stream_id=0,
            flags=0x0404 | (0x0100 if idx == 3 else 0),
            seq_num=idx,
            sample_idx=sidx,
            cfg_epoch=0x00B1 if idx < 4 else 0x00B2,
            chan_offset_or_meta=meta,
            n_chans=n_tones,
            n_time_steps=128,
            sample_fmt=2,
            rf_ch_id=0,
            pps_sec=10 if idx < 3 else 11,
        )
        raw = pack_packet(hdr, iq)
        assert len(raw) == 32 + n_tones * 128 * 8
        pkts.append(raw)
        expected_iqs.append((n_tones, sidx, iq))
        sidx += 128

    stream = b"".join(pkts)
    # Test arbitrary unaligned chunking (17 B, 1024 B, 66048 B coalesced)
    for chunk_sz in [17, 1024, 66048]:
        dec = DualModeStreamDecoder(strict_stage_a=False)
        parsed = []
        for off in range(0, len(stream), chunk_sz):
            parsed.extend(dec.feed(stream[off : off + chunk_sz]))
        st = dec.finalize()
        assert len(parsed) == len(expected_iqs)
        assert st.packets_stage_b == 6 and st.seq_gaps == 0 and st.sample_idx_gaps == 0
        assert st.pps_rollovers == 1 and st.epoch_transitions == 1 and st.trailing_bytes == 0
        for (h, arr), (exp_n, exp_s, exp_arr) in zip(parsed, expected_iqs):
            assert h.is_stage_b and h.n_chans == exp_n and h.sample_idx == exp_s
            assert np.array_equal(arr, exp_arr)
    print("[PASS] 2/5 stage_b_variable_tones_and_arbitrary_chunking")


def test_3_explicit_rejections():
    iq_b = np.zeros((128, 4, 2), dtype="<i4")
    hdr_b = PacketHeader(0, 0x0404, 0, 0, 1, (3 << 8) | 0xF, 4, 128, 2, 0, 0)
    raw_b = pack_packet(hdr_b, iq_b)

    # Strict Stage A must reject Stage B
    try:
        list(DualModeStreamDecoder(strict_stage_a=True).feed(raw_b))
        raise AssertionError("strict_stage_a should have rejected Stage B")
    except ProtocolError:
        pass

    # Bad flags (0x0007), bad fmt (1), bad n_chans (5) must all be rejected
    bad_cases = [
        PacketHeader(0, 0x0007, 0, 0, 1, 0, 4, 128, 2, 0, 0),
        PacketHeader(0, 0x0404, 0, 0, 1, (3 << 8) | 0xF, 4, 128, 1, 0, 0),
        PacketHeader(0, 0x0404, 0, 0, 1, (3 << 8) | 0xF, 5, 128, 2, 0, 0),
    ]
    for bh in bad_cases:
        raw_bad = pack_packet(
            PacketHeader(0, 0x0404, 0, 0, 1, (3 << 8) | 0xF, 4, 128, 2, 0, 0), iq_b
        )
        # Overwrite header only
        from af_dual_mode_decode import ICD_HDR
        bad_hdr_bytes = ICD_HDR.pack(
            bh.stream_id, bh.flags, bh.seq_num, bh.sample_idx, bh.cfg_epoch,
            bh.chan_offset_or_meta, bh.n_chans, bh.n_time_steps, bh.sample_fmt,
            bh.rf_ch_id, bh.pps_sec,
        )
        try:
            list(DualModeStreamDecoder().feed(bad_hdr_bytes + raw_bad[32:]))
            raise AssertionError(f"Should have rejected bad header {bh}")
        except ProtocolError:
            pass
    print("[PASS] 3/5 explicit_protocol_rejections")


def test_4_gap_detection():
    iq = np.zeros((128, 2, 2), dtype="<i4")
    p0 = pack_packet(PacketHeader(0, 0x0404, 0, 0, 1, (3 << 8) | 0x3, 2, 128, 2, 0, 0), iq)
    # Deliberate gap: seq jumps 0 -> 2, sample_idx jumps 0 -> 256
    p2 = pack_packet(PacketHeader(0, 0x0404, 2, 256, 1, (3 << 8) | 0x3, 2, 128, 2, 0, 0), iq)
    dec = DualModeStreamDecoder()
    list(dec.feed(p0 + p2))
    st = dec.finalize()
    assert st.seq_gaps == 1 and st.sample_idx_gaps == 1 and st.first_anomaly is not None
    print("[PASS] 4/5 gap_detection_seq_and_sidx")


def test_5_offline_pulse_reconstruction():
    # Generate 2,048 us @ 3 MSPS = 6,144 samples -> 2,048 @ 1 MS/s = 16 exact Stage B1 packets
    n_in = 6144
    t0_us, peak_rad, tr_us, td_us = 500.0, 0.35, 2.0, 25.0
    true_t_pk = t0_us + tr_us * math.log(1.0 + td_us / tr_us)
    iq_in, _ = make_kids_pulse_train(
        n_in, FS_IN_HZ, [(t0_us, peak_rad, tr_us, td_us)],
        adj_tone_hz=750_000.0, adj_tone_amp=1.0,
    )
    h_f = design_fir_kaiser_lpf(32, 490_000.0, FS_IN_HZ, 7.5)
    h_q, shift = quantize_taps_s16(h_f)
    iq_dec = causal_fixed_point_decimate(iq_in, h_q, shift, dec=3, phase_offset=0)
    assert len(iq_dec) == 2048

    # Pack into 16 x 4-tone Stage B1 packets (tone 0 = pulse, tones 1..3 = DC), then decode
    scale = 1 << 20
    chunks = []
    for p in range(16):
        seg = iq_dec[p * 128 : (p + 1) * 128]
        arr = np.zeros((128, 4, 2), dtype="<i4")
        arr[:, 0, 0] = np.round(seg.real * scale).astype("<i4")
        arr[:, 0, 1] = np.round(seg.imag * scale).astype("<i4")
        arr[:, 1:, 0] = scale
        hdr = PacketHeader(0, 0x0404, p, p * 128, 0x00B1, (3 << 8) | 0xF, 4, 128, 2, 0, 0)
        chunks.append(pack_packet(hdr, arr))

    dec = DualModeStreamDecoder()
    rec_t0 = []
    for _h, arr in dec.feed(b"".join(chunks)):
        rec_t0.append((arr[:, 0, 0] + 1j * arr[:, 0, 1]) / float(scale))
    iq_rec = np.concatenate(rec_t0)

    res = reconstruct_pulses(iq_rec, fs_hz=1_000_000.0)
    assert res["n_pulses"] == 1, f"Expected 1 pulse, got {res}"
    p0 = res["pulses"][0]
    pk_err_pct = abs(p0["peak_rad"] - peak_rad) / peak_rad * 100.0
    t_err_us = abs(p0["t_peak_gd_corrected_us"] - true_t_pk)
    assert pk_err_pct < 0.5, f"Peak error {pk_err_pct:.3f}% >= 0.5%"
    assert t_err_us < 0.5, f"Time error {t_err_us:.3f} us >= 0.5 us"
    print(
        f"[PASS] 5/5 offline_pulse_reconstruction "
        f"(pk_err={pk_err_pct:.3f}%, t_err={t_err_us:.3f} us, snr={p0['snr_peak']})"
    )


if __name__ == "__main__":
    test_1_stage_a_golden()
    test_2_stage_b_variable_tones_and_chunking()
    test_3_explicit_rejections()
    test_4_gap_detection()
    test_5_offline_pulse_reconstruction()
    print("ALL_5_STAGE_B1_DECODE_TESTS_PASS")
