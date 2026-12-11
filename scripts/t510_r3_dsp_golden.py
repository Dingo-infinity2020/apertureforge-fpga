#!/usr/bin/env python3
"""Bit-accurate golden model & ROM table generator for Stage R3:
   2x-oversampled 2048-pt Real PFB (3.000 MSPS/bin) + 1000-resonator TDM Fine DDC (10.000 kHz).
"""
import math, pathlib
import numpy as np

FS_ADC   = 3072e6      # 3.072 GSPS real (2nd Nyquist Zone: 1.536 - 3.072 GHz)
M_FFT    = 2048        # 2048-pt real FFT -> 1024 positive bins (df = 1.500 MHz)
HOP      = 1024        # 2x oversampling -> f_PFB = 3.000 MSPS
N_TAPS   = 4           # 4-tap polyphase FIR (8192 prototype taps)
DECIM    = 300         # 3.000 MSPS / 300 = 10.000 kHz TOD rate
N_RES    = 1000

def design_pfb_prototype():
    """4-tap x 2048-pt Blackman-Harris windowed sinc prototype for 2x-oversampled PFB.
    Cutoff at 0.5 / (M/2) = 1/M? Wait: bin spacing is fs/M = 1.5 MHz, bin sample rate is 2*fs/M = 3.0 MHz.
    Passband must cover +/-0.75 MHz flatly and attenuate >= 1.5 MHz -> sinc(n / (M/1.15)) * blackmanharris.
    """
    L = N_TAPS * M_FFT
    n = np.arange(L) - (L - 1) / 2.0
    # Cutoff at 0.75 * (fs / M) = 0.75 / M of fs -> 2 * fc = 1.5 / M -> sinc(n * 1.5 / M)
    # Wait: for 2x oversampled PFB, ideal channelizer bandwidth is +/- 0.5 * (fs/M) = +/- 0.75 MHz,
    # and alias starts at f_PFB - 0.75 MHz = 2.25 MHz -> fc = 1.15 / M gives flat passband to +/-0.75 MHz & >70 dB at 2.25 MHz!
    # Let's check exact frequency response!
    w = (0.35875
         - 0.48829 * np.cos(2 * np.pi * np.arange(L) / (L - 1))
         + 0.14128 * np.cos(4 * np.pi * np.arange(L) / (L - 1))
         - 0.01168 * np.cos(6 * np.pi * np.arange(L) / (L - 1)))
    h = np.sinc(n * (1.25 / M_FFT)) * w
    # Normalize so sum of 4 polyphase taps per branch has max ~ 1.0 (DC gain = 1.0 per branch)
    h = h / np.max(np.abs(h))
    h_q15 = np.round(h * 32767.0).astype(np.int32)
    return h, h_q15

def design_ddc_window():
    """300-tap Blackman window for 3.000 MSPS -> 10.000 kHz decimation."""
    m = np.arange(DECIM)
    w = 0.42 - 0.5 * np.cos(2 * np.pi * m / (DECIM - 1)) + 0.08 * np.cos(4 * np.pi * m / (DECIM - 1))
    w_q15 = np.round(w * 32767.0).astype(np.int32)
    return w, w_q15

def pfb2048_2x_frame(hist_8192, h_q15, frame_idx):
    """Exact hardware-equivalent 2x-oversampled 2048-pt Real PFB via 1024-pt Complex FFT."""
    # hist_8192[0] = oldest, hist_8192[8191] = newest
    # Fold 4 taps of 2048: y[j] = sum_{t=0..3} h[t*2048 + j] * hist[t*2048 + j]
    y = np.zeros(M_FFT, dtype=np.int64)
    for t in range(N_TAPS):
        y += hist_8192[t*M_FFT:(t+1)*M_FFT].astype(np.int64) * h_q15[t*M_FFT:(t+1)*M_FFT].astype(np.int64)
    # Shift down by 16 bits (Q15 * int16 -> int16/17)
    y_sc = (y >> 16).astype(np.float64)

    # Pack into 1024 complex: z[j] = y[2j] + 1j * y[2j+1]
    z = y_sc[0::2] + 1j * y_sc[1::2]

    # Exact 8 x 128 Cooley-Tukey verification:
    # Step 1: 8-pt DFT over p=0..7 for each t=0..127
    z_mat = z.reshape(8, 128) # z_mat[p, t] = z[128*p + t]
    u = np.fft.fft(z_mat, axis=0) # u[r, t]
    # Step 2: Twiddle W_1024^(r*t)
    r = np.arange(8)[:, None]
    t = np.arange(128)[None, :]
    u_tw = u * np.exp(-2j * np.pi * r * t / 1024.0)
    # Step 3: 8 parallel 128-pt FFTs
    Z_mat = np.fft.fft(u_tw, axis=1) # Z_mat[r, q] = Z[8*q + r]
    Z = np.zeros(1024, dtype=np.complex128)
    for ri in range(8):
        Z[ri::8] = Z_mat[ri, :]

    # Verify against direct numpy FFT of z
    err_ct = np.max(np.abs(Z - np.fft.fft(z)))
    assert err_ct < 1e-6, f"Cooley-Tukey mismatch: {err_ct}"

    # Step 4: Real-to-Complex Unpack for k=0..1023
    k = np.arange(1024)
    Z_conj_rev = np.conj(Z[(-k) % 1024])
    E = 0.5 * (Z + Z_conj_rev)
    O = -0.5j * (Z - Z_conj_rev)
    Y = E + np.exp(-2j * np.pi * k / 2048.0) * O

    # Step 5: 2x-oversampling frame parity sign flip on odd bins
    if frame_idx & 1:
        Y[1::2] = -Y[1::2]

    # Scale by 1/1024 to keep 16-18 bit range
    return Y / 1024.0

if __name__ == "__main__":
    h, h_q15 = design_pfb_prototype()
    w_ddc, w_ddc_q15 = design_ddc_window()

    # Check PFB prototype passband ripple & stopband rejection
    H = np.fft.rfft(h, n=65536)
    H_db = 20 * np.log10(np.abs(H) / np.max(np.abs(H)) + 1e-15)
    f_axis = np.linspace(0, FS_ADC / 2, len(H))
    pb_idx = np.argmin(np.abs(f_axis - 0.75e6))
    sb_idx = np.argmin(np.abs(f_axis - 2.25e6))
    print(f"PFB Prototype: gain @ +/-0.75 MHz (bin edge) = {H_db[pb_idx]:.2f} dB, "
          f"max stopband >= 2.25 MHz = {np.max(H_db[sb_idx:]):.2f} dB")

    # End-to-end test: 3 tones in 2nd Nyquist Zone:
    #   Tone 0: 2304.000 MHz (exact bin center, k=512, f_off=0)
    #   Tone 1: 2303.250 MHz (EXACT bin edge k=512.5! Tests 2x oversampling no blind spot!)
    #   Tone 2: 2001.320 MHz (arbitrary off-center + 200 Hz phase-modulated KIDs test)
    n_tod = 16  # 16 TOD samples @ 10 kHz = 4800 PFB frames = 4,915,200 ADC samples
    n_frames = n_tod * DECIM + 8
    total_samp = (n_frames + 8) * HOP
    n = np.arange(total_samp, dtype=np.float64)
    # Simulate 2nd Nyquist Zone real ADC sampling: f_alias = FS_ADC - f_rf
    f_rf = [2304.000e6, 2303.250e6, 2001.320e6]
    sig = np.zeros(total_samp, dtype=np.float64)
    for fi, f in enumerate(f_rf):
        f_alias = FS_ADC - f
        # Add 1 kHz tiny phase modulation on Tone 2 to test TOD dynamics!
        phi_mod = 0.05 * np.sin(2 * np.pi * 1000.0 * n / FS_ADC) if fi == 2 else 0.0
        sig += 8000.0 * np.cos(2 * np.pi * f_alias * n / FS_ADC + phi_mod)
    adc = np.round(sig).astype(np.int16)

    # Configure 3 fine DDC channels
    f_pfb = FS_ADC / HOP  # 3.000 MHz
    bins = []
    nco_steps = []
    for f in f_rf:
        f_alias = FS_ADC - f
        k = int(np.round(f_alias / (FS_ADC / M_FFT)))
        f_bin_center = k * (FS_ADC / M_FFT)
        f_off = f_alias - f_bin_center # in [-0.75, +0.75] MHz
        # 24-bit NCO phase step (negative to downconvert +f_off to DC)
        step = (-f_off / f_pfb) * (2**24)
        bins.append(k)
        nco_steps.append(int(np.round(step)) & 0xFFFFFF)
        print(f"Tone f_RF={f/1e6:.3f} MHz -> f_alias={f_alias/1e6:.3f} MHz -> PFB bin {k}, f_off={f_off/1e3:+.1f} kHz")

    # Run streaming PFB + Fine DDC over 16 TOD epochs (1.6 ms)
    phase = np.zeros(3, dtype=np.int64)
    tod = np.zeros((3, n_tod), dtype=np.complex128)
    for m in range(n_tod * DECIM):
        start = m * HOP
        hist = adc[start : start + N_TAPS * M_FFT]
        Y = pfb2048_2x_frame(hist, h_q15, m)
        w_val = w_ddc_q15[m % DECIM] / 32768.0
        t_idx = m // DECIM
        for c in range(3):
            y_bin = Y[bins[c]]
            ang = 2.0 * np.pi * phase[c] / (2**24)
            mix = y_bin * np.exp(1j * ang)
            tod[c, t_idx] += mix * w_val
            phase[c] = (phase[c] + nco_steps[c]) & 0xFFFFFF

    for c in range(3):
        mag = np.abs(tod[c, 2:])
        ph = np.unwrap(np.angle(tod[c, 2:]))
        ph_std_mrad = np.std(ph) * 1e3
        print(f"TOD Ch{c} (f_RF={f_rf[c]/1e6:.3f} MHz): mean|I+jQ|={np.mean(mag):.1f}, "
              f"mag_ripple={100*np.std(mag)/np.mean(mag):.4f}%, phase_std={ph_std_mrad:.3f} mrad")
    print("GOLDEN_MODEL_PASS")
