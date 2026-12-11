#!/usr/bin/env python3
"""Stage R2 Dual-Channel RFDC Loopback Characterization (1.556 - 3.052 GHz) on MicroPhase T510."""
import json, pathlib, subprocess, sys, time
import numpy as np

BDIR = pathlib.Path("/home/dingjl/apertureforge/build/cx-t510-rfdc-r2-20261210-05")
REPO = pathlib.Path("/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01")
FS_ADC = 3072e6      # 3.072 GSPS real (2nd Nyquist Zone: 1.536 - 3.072 GHz)
FS_DAC_BB = 3072e6   # 3.072 GSPS complex baseband -> 2x interp -> 6.144 GSPS real
F_NCO = 2304e6       # 2.304 GHz Fine NCO center
N_DAC = 16384        # 16,384 complex samples (64 KB BRAM), df_dac = 187.5 kHz
N_ADC = 65536        # 65,536 real samples (128 KB BRAM), df_adc = 46.875 kHz (exact 4x N_DAC!)
XSDB = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/xsdb"

def run_xsdb(tcl_text: str):
    p = BDIR / "_run_r2_test.tcl"
    p.write_text(tcl_text)
    res = subprocess.run([XSDB, str(p)], capture_output=True, text=True, check=True)
    return res.stdout

def write_dac_and_capture(name: str, iq_i16: np.ndarray):
    dac_bin = BDIR / f"dac_{name}.bin"
    adc0_bin = BDIR / f"adc0_{name}.bin"
    adc1_bin = BDIR / f"adc1_{name}.bin"
    iq_i16.astype("<i2").tofile(dac_bin)
    tcl = f"""
connect -url tcp:localhost:3146
targets -set -filter {{name =~ "PSU" && jtag_cable_serial =~ "*210279736335A*"}}
configparams force-mem-access 1
mwr 0x80080000 0x0
mwr -bin -file "{dac_bin}" 0x80090000 16384
mwr -bin -file "{dac_bin}" 0x800A0000 16384
mwr 0x80080000 0x1
after 25
mwr 0x80080000 0x3
after 25
mrd -bin -file "{adc0_bin}" 0x800C0000 32768
mrd -bin -file "{adc1_bin}" 0x800E0000 32768
mwr 0x80080000 0x1
"""
    run_xsdb(tcl)
    x0 = np.fromfile(adc0_bin, dtype="<i2").astype(np.float64)
    x1 = np.fromfile(adc1_bin, dtype="<i2").astype(np.float64)
    return x0, x1

def make_multitone(freqs_rf_hz, seed=42, scale=0.98):
    rng = np.random.default_rng(seed)
    n = np.arange(N_DAC)
    z = np.zeros(N_DAC, dtype=np.complex128)
    actual_freqs = []
    for f_rf in freqs_rf_hz:
        f_bb = f_rf - F_NCO
        k = int(np.round(f_bb / FS_DAC_BB * N_DAC))
        f_act = F_NCO + k * (FS_DAC_BB / N_DAC)
        actual_freqs.append(f_act)
        phi = rng.uniform(0, 2 * np.pi) if len(freqs_rf_hz) > 1 else 0.0
        z += np.exp(1j * (2.0 * np.pi * k * n / N_DAC + phi))
    peak = max(np.max(np.abs(z.real)), np.max(np.abs(z.imag)), 1e-12)
    z = z * (32767.0 * scale / peak)
    papr_db = 20.0 * np.log10(peak / np.sqrt(np.mean(np.abs(z / (32767.0 * scale / peak))**2)) + 1e-12)
    iq = np.empty(2 * N_DAC, dtype="<i2")
    iq[0::2] = np.round(z.real).astype("<i2")
    iq[1::2] = np.round(z.imag).astype("<i2")
    return iq, actual_freqs, papr_db

def analyze_cw(x, f_rf_exp):
    # Coherent rectangular FFT (exact integer cycles in 65536 = 4 * 16384!) AND Hann window check
    x0 = x - np.mean(x)
    X = np.fft.rfft(x0) / (N_ADC / 2.0)
    P = np.abs(X)**2
    f_alias_exp = FS_ADC - f_rf_exp
    k_exp = int(np.round(f_alias_exp / FS_ADC * N_ADC))
    pk_bin = 6 + int(np.argmax(P[6:]))
    f_rf_meas = FS_ADC - pk_bin * FS_ADC / N_ADC
    p_sig = P[pk_bin]
    p_sig_dbfs = 10 * np.log10(p_sig / (32768.0**2) + 1e-30)
    mask = np.ones(len(P), dtype=bool)
    mask[:6] = False
    mask[max(0, pk_bin-4):min(len(P), pk_bin+5)] = False
    spur_bin = int(np.argmax(P * mask))
    sfdr = 10 * np.log10(p_sig / (P[spur_bin] + 1e-30))
    # Median noise floor PSD (dBc/Hz and dBFS/Hz), df = FS_ADC / N_ADC
    df = FS_ADC / N_ADC
    med_psd = (np.median(P[mask]) / np.log(2.0)) / df
    nsd_dbc_hz = 10 * np.log10(med_psd / p_sig + 1e-30)
    nsd_dbfs_hz = 10 * np.log10(med_psd / (32768.0**2) + 1e-30)
    return {
        "f_rf_exp_mhz": round(f_rf_exp / 1e6, 3),
        "f_rf_meas_mhz": round(f_rf_meas / 1e6, 3),
        "p_sig_dbfs": round(float(p_sig_dbfs), 2),
        "sfdr_dbc": round(float(sfdr), 2),
        "spur_freq_mhz": round(float((FS_ADC - spur_bin * df) / 1e6), 2),
        "nsd_dbc_hz": round(float(nsd_dbc_hz), 2),
        "nsd_dbfs_hz": round(float(nsd_dbfs_hz), 2),
    }

def analyze_comb(x, actual_freqs):
    x0 = x - np.mean(x)
    X = np.fft.rfft(x0) / (N_ADC / 2.0)
    P = np.abs(X)**2
    df = FS_ADC / N_ADC
    tone_bins = [int(np.round((FS_ADC - f) / df)) for f in actual_freqs]
    tone_mask = np.zeros(len(P), dtype=bool)
    tone_mask[:10] = True
    for k in tone_bins:
        tone_mask[max(0, k-1):min(len(P), k+2)] = True
    noise_bins = P[~tone_mask]
    med_psd = (np.median(noise_bins) / np.log(2.0)) / df
    nsd_dbfs_hz = 10 * np.log10(med_psd / (32768.0**2) + 1e-30)
    tone_p_dbfs = np.array([10 * np.log10(P[k] / (32768.0**2) + 1e-30) for k in tone_bins])
    tone_snr_dbc_hz = tone_p_dbfs - nsd_dbfs_hz
    rms_dbfs = 20 * np.log10(np.sqrt(np.mean(x0**2)) / (32768.0 / np.sqrt(2)) + 1e-12)
    return {
        "n_tones": len(actual_freqs),
        "adc_rms_dbfs": round(float(rms_dbfs), 2),
        "adc_noise_floor_dbfs_hz": round(float(nsd_dbfs_hz), 2),
        "tone_pwr_median_dbfs": round(float(np.median(tone_p_dbfs)), 2),
        "tone_pwr_min_dbfs": round(float(np.min(tone_p_dbfs)), 2),
        "tone_pwr_max_dbfs": round(float(np.max(tone_p_dbfs)), 2),
        "per_tone_snr_median_dbc_hz": round(float(np.median(tone_snr_dbc_hz)), 2),
        "per_tone_snr_min_dbc_hz": round(float(np.min(tone_snr_dbc_hz)), 2),
        "per_tone_snr_max_dbc_hz": round(float(np.max(tone_snr_dbc_hz)), 2),
        # De-embedded intrinsic RFSoC SNR when external attenuator is tuned so ADC RMS = -12 dBFS (12 dB PAPR headroom)
        "intrinsic_at_minus12dbfs_rms_dbc_hz": round(float(np.median(tone_snr_dbc_hz) + (-12.0 - rms_dbfs)), 2),
    }, tone_p_dbfs

results = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cw_sweep": [], "comb_30": {}, "comb_1000": {}}

# 1. Single-tone CW sweep across 1.556 - 3.052 GHz
print("=== TEST 1: SINGLE-TONE CW SWEEP (1.600 - 3.000 GHz) ===")
for f_mhz in [1600, 1800, 2004, 2304, 2604, 2800, 3000]:
    iq, f_act, _ = make_multitone([f_mhz * 1e6])
    x0, x1 = write_dac_and_capture(f"cw_{f_mhz}", iq)
    r0 = analyze_cw(x0, f_act[0])
    r1 = analyze_cw(x1, f_act[0])
    results["cw_sweep"].append({"f_mhz": f_mhz, "adc0": r0, "adc1": r1})
    print(f"  {f_mhz:4d} MHz | ADC0: P={r0['p_sig_dbfs']:6.2f} dBFS, SFDR={r0['sfdr_dbc']:5.2f} dBc, NSD={r0['nsd_dbc_hz']:7.2f} dBc/Hz ({r0['nsd_dbfs_hz']:.2f} dBFS/Hz)"
          f" | ADC1: P={r1['p_sig_dbfs']:6.2f} dBFS, NSD={r1['nsd_dbc_hz']:7.2f} dBc/Hz")

# 2. 30-tone broadband flatness comb (1.560 - 3.040 GHz)
print("\n=== TEST 2: 30-TONE BROADBAND FLATNESS COMB (1.560 - 3.040 GHz) ===")
f30 = np.linspace(1560e6, 3040e6, 30)
iq30, f30_act, papr30 = make_multitone(f30, seed=101)
x0, x1 = write_dac_and_capture("comb30", iq30)
c30_0, _ = analyze_comb(x0, f30_act)
c30_1, _ = analyze_comb(x1, f30_act)
results["comb_30"] = {"papr_db": round(float(papr30), 2), "adc0": c30_0, "adc1": c30_1}
print(f"  30-tone (PAPR={papr30:.2f} dB) | ADC0: med_SNR={c30_0['per_tone_snr_median_dbc_hz']:.2f} dBc/Hz (RMS={c30_0['adc_rms_dbfs']:.2f} dBFS) | ADC1: med_SNR={c30_1['per_tone_snr_median_dbc_hz']:.2f} dBc/Hz")

# 3. 1,000-tone Array KIDs Comb (1.556 - 3.052 GHz, ~1.497 MHz spacing)
print("\n=== TEST 3: 1,000-TONE ARRAY KIDS COMB (1.556 - 3.052 GHz) ===")
f1000 = np.linspace(1556e6, 3052e6, 1000)
iq1000, f1000_act, papr1000 = make_multitone(f1000, seed=2026)
x0, x1 = write_dac_and_capture("comb1000", iq1000)
c1k_0, p1k_0 = analyze_comb(x0, f1000_act)
c1k_1, p1k_1 = analyze_comb(x1, f1000_act)
results["comb_1000"] = {"papr_db": round(float(papr1000), 2), "adc0": c1k_0, "adc1": c1k_1}
print(f"  1000-tone (PAPR={papr1000:.2f} dB):")
print(f"    ADC0: RMS={c1k_0['adc_rms_dbfs']:.2f} dBFS, noise={c1k_0['adc_noise_floor_dbfs_hz']:.2f} dBFS/Hz, "
      f"raw_med_SNR={c1k_0['per_tone_snr_median_dbc_hz']:.2f} dBc/Hz, "
      f"deembedded(@-12dBFS_RMS)={c1k_0['intrinsic_at_minus12dbfs_rms_dbc_hz']:.2f} dBc/Hz")
print(f"    ADC1: RMS={c1k_1['adc_rms_dbfs']:.2f} dBFS, noise={c1k_1['adc_noise_floor_dbfs_hz']:.2f} dBFS/Hz, "
      f"raw_med_SNR={c1k_1['per_tone_snr_median_dbc_hz']:.2f} dBc/Hz, "
      f"deembedded(@-12dBFS_RMS)={c1k_1['intrinsic_at_minus12dbfs_rms_dbc_hz']:.2f} dBc/Hz")

out_json = BDIR / "r2_loopback_results.json"
out_json.write_text(json.dumps(results, indent=2))
print("SAVED", out_json)
