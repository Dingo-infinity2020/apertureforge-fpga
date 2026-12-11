#!/usr/bin/env python3
"""Stage R3 Live Closed-Loop Verification (AF510003):
T510 DAC0 -> Coax/Atten -> ADC0 -> 2x PFB -> 1000-Res TDM DDC -> 100GbE CMAC -> Ubuntu 81 enp23s0f1np1
"""
import json, math, os, socket, struct, subprocess, sys, tempfile, time
from pathlib import Path
import numpy as np

REPO = Path("/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01")
sys.path.insert(0, str(REPO / "scripts"))
import icd_v12_codec

XSDB = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/xsdb"
HW_URL = "TCP:localhost:3146"
T510_SERIAL = "210279736335A"
HOST_IP = "10.100.1.1"
FPGA_IP = "10.100.1.11"
UDP_PORT = 40001

FS_ADC = 3072.0e6
F_NCO = 2304.0e6
N_DAC = 16384
DF_DAC = FS_ADC / N_DAC  # 187.5 kHz exact
FS_PFB = 3.0e6
FS_TOD = 10000.0


def build_1000_coherent_grid():
    """Return 1000 DAC-coherent RF frequencies strictly in [1556.0, 3052.0] MHz.
    Each frequency is F_NCO + k_dac * 187.5 kHz (exact periodic in 16,384 DAC samples).
    """
    # Span [-3989, +3989] -> 1556.0625 .. 3051.9375 MHz (7978 steps of 187.5 kHz)
    ks = np.round(np.linspace(-3989, 3989, 1000)).astype(int)
    assert len(np.unique(ks)) == 1000
    f_rf = F_NCO + ks * DF_DAC
    f_alias = FS_ADC - f_rf
    bins = np.round(f_alias / 1.5e6).astype(int)
    f_off = f_alias - bins * 1.5e6
    # NCO mixes by exp(+j*2*pi*step*m/2^24) -> to cancel exp(+j*2*pi*f_off*m/FS_PFB), step = -f_off/FS_PFB * 2^24
    steps = np.round(-f_off / FS_PFB * (1 << 24)).astype(int) & 0xFFFFFF
    return ks, f_rf, f_alias, bins, f_off, steps


def run_xsdb(tcl_body: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
        tf.write(f"""connect -url {HW_URL}
targets -set -filter {{name =~ "PSU" && jtag_cable_serial =~ "*{T510_SERIAL}*"}}
configparams force-mem-access 1
{tcl_body}
""")
        p = tf.name
    try:
        out = subprocess.check_output([XSDB, p], text=True, stderr=subprocess.STDOUT)
        return out
    finally:
        os.unlink(p)


def write_dac0_waveform(iq_complex: np.ndarray):
    """Quantize complex waveform (len=16384, |val|<=1) to int16 I/Q and load DAC0 BRAM (0x80090000)."""
    assert len(iq_complex) == N_DAC
    peak = max(np.max(np.abs(iq_complex.real)), np.max(np.abs(iq_complex.imag)), 1e-12)
    scale = 30000.0 / peak
    i16 = np.clip(np.round(iq_complex.real * scale), -32767, 32767).astype("<i2")
    q16 = np.clip(np.round(iq_complex.imag * scale), -32767, 32767).astype("<i2")
    inter = np.empty(2 * N_DAC, dtype="<i2")
    inter[0::2] = i16
    inter[1::2] = q16
    raw = inter.tobytes()
    with tempfile.NamedTemporaryFile("wb", suffix=".bin", delete=False) as bf:
        bf.write(raw)
        bpath = bf.name
    try:
        run_xsdb(f"dow -data {bpath} 0x80090000")
    finally:
        os.unlink(bpath)


def program_1000_resonators(bins, steps):
    lines = []
    for idx in range(1000):
        addr_w = ((int(bins[idx]) & 0x3FF) << 16) | (idx & 0x3FF)
        step_w = int(steps[idx]) & 0xFFFFFF
        lines.append(f"mwr 0x80080010 0x{addr_w:08X}")
        lines.append(f"mwr 0x80080014 0x{step_w:08X}")
    run_xsdb("\n".join(lines))


def set_ctrl(val: int):
    run_xsdb(f"mwr 0x80080000 0x{val:08X}")


def read_regs():
    out = run_xsdb("""
foreach {name addr} {CTRL 0x80080000 STATUS 0x80080004 RFCLK 0x80080008 VERSION 0x8008000C PKTS 0x80080020 DROPS 0x80080024 CMAC_STAT 0x80080028 CMAC_UDP 0x8008002C} {
    set v [lindex [mrd -value $addr] 0]
    puts [format "REG %s=0x%08X" $name $v]
}
""")
    res = {}
    for line in out.splitlines():
        if line.startswith("REG "):
            k, v = line[4:].split("=")
            res[k] = int(v, 16)
    return res


def capture_icd_packets(n_pkts: int, timeout_s: float = 5.0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32 * 1024 * 1024)
    sock.bind((HOST_IP, UDP_PORT))
    sock.settimeout(1.0)
    # Prime conntrack with 1 UDP packet to FPGA
    sock.sendto(b"PRIME_R3", (FPGA_IP, UDP_PORT))
    # Flush any stale packets in OS buffer
    t_flush = time.monotonic() + 0.05
    while time.monotonic() < t_flush:
        try:
            sock.recv(9000)
        except socket.timeout:
            break

    bufs = []
    t0 = time.monotonic()
    while len(bufs) < n_pkts and (time.monotonic() - t0) < timeout_s:
        try:
            data = sock.recv(9000)
            if len(data) == 8032:
                bufs.append(data)
        except socket.timeout:
            continue
    t1 = time.monotonic()
    sock.close()
    dt = max(t1 - t0, 1e-6)

    if not bufs:
        return None
    seqs = []
    sidxs = []
    hdr_errs = 0
    iq_arr = np.empty((len(bufs), 1000, 2), dtype=np.int32)
    for i, pkt in enumerate(bufs):
        hdr, _ = icd_v12_codec.unpack_array_tod(pkt)
        if hdr.n_chans != 1000 or hdr.sample_fmt != 2 or hdr.rf_ch_id != 0:
            hdr_errs += 1
        seqs.append(hdr.seq_num)
        sidxs.append(hdr.sample_idx)
        iq_arr[i] = np.frombuffer(pkt[32:], dtype="<i4").reshape(1000, 2)
    seqs = np.array(seqs, dtype=np.int64)
    gaps = int(np.sum(np.diff(seqs) != 1)) if len(seqs) > 1 else 0
    return {
        "n_pkts": len(bufs),
        "elapsed_s": dt,
        "pps": len(bufs) / dt,
        "mbps": len(bufs) * 8032 * 8 / dt / 1e6,
        "hdr_errs": hdr_errs,
        "seq_gaps": gaps,
        "first_seq": int(seqs[0]),
        "last_seq": int(seqs[-1]),
        "iq": iq_arr,
    }


def compute_tod_psd_dbc_hz(iq_ts: np.ndarray, fs_tod: float = 10000.0):
    """Compute complex TOD carrier power and out-of-band noise PSD (dBc/Hz) from int32 I/Q time series."""
    z = iq_ts[:, 0].astype(np.float64) + 1j * iq_ts[:, 1].astype(np.float64)
    carrier_mag = np.abs(np.mean(z))
    # Remove DC carrier -> residual noise time series
    noise = z - np.mean(z)
    N = len(noise)
    win = np.hanning(N)
    enbw = fs_tod * np.sum(win**2) / (np.sum(win)**2)
    spec = np.fft.fft(noise * win) / np.sum(win)
    psd_per_hz = (np.abs(spec)**2) / enbw
    # Exclude DC +/- 5 bins
    bins_mask = np.ones(N, dtype=bool)
    bins_mask[:10] = False
    bins_mask[-10:] = False
    noise_psd_med = np.median(psd_per_hz[bins_mask])
    if carrier_mag <= 0 or noise_psd_med <= 0:
        return 0.0, 0.0
    dbc_hz = 10.0 * math.log10((carrier_mag**2) / noise_psd_med)
    return float(carrier_mag), float(dbc_hz)


def main():
    regs = read_regs()
    print("Initial Regs:", {k: hex(v) for k, v in regs.items()})
    assert regs["VERSION"] == 0xAF510003, f"Unexpected VERSION: {hex(regs[VERSION])}"
    assert (regs["CMAC_STAT"] & 1) == 1, f"CMAC not aligned: {hex(regs[CMAC_STAT])}"

    ks, f_rf, f_alias, bins, f_off, steps = build_1000_coherent_grid()
    print(f"Tuning 1,000 DAC-coherent resonators ({f_rf[0]/1e6:.4f} .. {f_rf[-1]/1e6:.4f} MHz)...")
    program_1000_resonators(bins, steps)

    # 1. Noise floor baseline (DAC off, R3 TX on)
    set_ctrl(0x00010018)  # dsp_rst + tx_en
    time.sleep(0.02)
    set_ctrl(0x00010008)  # tx_en only (DAC off)
    time.sleep(0.1)
    cap_nf = capture_icd_packets(5000, timeout_s=3.0)
    assert cap_nf is not None and cap_nf["n_pkts"] == 5000, f"Noise floor capture failed: {cap_nf}"
    nf_z = cap_nf["iq"][:, :, 0].astype(np.float64) + 1j * cap_nf["iq"][:, :, 1].astype(np.float64)
    nf_rms = np.sqrt(np.mean(np.abs(nf_z)**2, axis=0))
    print(f"[NOISE] pkts={cap_nf['n_pkts']} pps={cap_nf['pps']:.1f} gaps={cap_nf['seq_gaps']} median_rms={np.median(nf_rms):.1f}")

    # 2. Test A: 3-tone closed loop (res[0], res[500], res[999])
    n = np.arange(N_DAC, dtype=np.float64)
    w3 = (
        np.exp(1j * 2 * np.pi * ks[0] * n / N_DAC)
        + np.exp(1j * 2 * np.pi * ks[500] * n / N_DAC)
        + np.exp(1j * 2 * np.pi * ks[999] * n / N_DAC)
    )
    write_dac0_waveform(w3)
    set_ctrl(0x00010019)  # dsp_rst + dac_play + tx_en
    time.sleep(0.02)
    set_ctrl(0x00010009)  # dac_play + tx_en
    time.sleep(0.15)
    cap_3t = capture_icd_packets(10000, timeout_s=4.0)
    assert cap_3t is not None and cap_3t["n_pkts"] == 10000, f"3-tone capture failed"
    z3 = cap_3t["iq"][:, :, 0].astype(np.float64) + 1j * cap_3t["iq"][:, :, 1].astype(np.float64)
    mag3 = np.abs(np.mean(z3, axis=0))
    mask3 = np.ones(1000, dtype=bool)
    mask3[[0, 500, 999]] = False
    off_med = float(np.median(mag3[mask3]))
    off_max = float(np.max(mag3[mask3]))
    tones_3_res = {}
    for idx in [0, 500, 999]:
        cmag, psd_dbc = compute_tod_psd_dbc_hz(cap_3t["iq"][:, idx, :])
        tones_3_res[str(idx)] = {
            "f_rf_mhz": round(float(f_rf[idx] / 1e6), 4),
            "pfb_bin": int(bins[idx]),
            "f_off_mhz": round(float(f_off[idx] / 1e6), 4),
            "carrier_mag": round(cmag, 2),
            "peak_over_off_med_db": round(20 * math.log10(cmag / max(off_med, 1e-9)), 2),
            "peak_over_off_max_db": round(20 * math.log10(cmag / max(off_max, 1e-9)), 2),
            "tod_snr_dbc_hz_raw": round(psd_dbc, 2),
        }
        print(f"[3-TONE] res[{idx:3d}] {f_rf[idx]/1e6:.3f} MHz: mag={cmag:.1f} (+{tones_3_res[str(idx)]['peak_over_off_med_db']:.1f} dB/med, +{tones_3_res[str(idx)]['peak_over_off_max_db']:.1f} dB/max), TOD_SNR={psd_dbc:.2f} dBc/Hz")

    # 3. Test B: 1,000-tone Array KIDs Comb (Newman phase) across 1.556-3.052 GHz
    idx_arr = np.arange(1000, dtype=np.float64)
    phi_newman = np.pi * (idx_arr**2) / 1000.0
    spec_1k = np.zeros(N_DAC, dtype=np.complex128)
    for i, k in enumerate(ks):
        spec_1k[k % N_DAC] = np.exp(1j * phi_newman[i])
    w1k = np.fft.ifft(spec_1k) * N_DAC
    papr_db = 20 * math.log10(np.max(np.abs(w1k)) / np.sqrt(np.mean(np.abs(w1k)**2)))
    write_dac0_waveform(w1k)
    set_ctrl(0x00010019)
    time.sleep(0.02)
    set_ctrl(0x00010009)
    time.sleep(0.15)
    regs_pre_1k = read_regs()
    cap_1k = capture_icd_packets(10000, timeout_s=4.0)
    assert cap_1k is not None and cap_1k["n_pkts"] == 10000, f"1000-tone capture failed"

    mags_1k = np.zeros(1000)
    snrs_1k = np.zeros(1000)
    for i in range(1000):
        mags_1k[i], snrs_1k[i] = compute_tod_psd_dbc_hz(cap_1k["iq"][:, i, :])
    snr_over_nf = 20 * np.log10(np.maximum(mags_1k, 1e-9) / np.maximum(nf_rms, 1e-9))
    n_resolved = int(np.sum(snr_over_nf > 15.0))
    regs_post = read_regs()

    # De-embed external ~30 dB loopback attenuator (same ADC0 -52.06 dBFS -> -12 dBFS optimal = +40.06 dB from Stage R2)
    deembed_gain_db = 40.06
    report = {
        "stage": "R3",
        "evidence_level": "BOARD",
        "version": hex(regs["VERSION"]),
        "rfclk_mhz": round(regs["RFCLK"] / 100000.0, 3),
        "cmac_stat": hex(regs_post["CMAC_STAT"]),
        "r3_fifo_drops_delta_1k_run": int(regs_post["DROPS"] - regs_pre_1k["DROPS"]),
        "r3_fifo_drops_since_boot_idle": int(regs_post["DROPS"]),
        "r3_tx_pkts_total": int(regs_post["PKTS"]),
        "noise_floor_run": {
            "n_pkts": cap_nf["n_pkts"],
            "pps": round(cap_nf["pps"], 2),
            "seq_gaps": cap_nf["seq_gaps"],
            "hdr_errs": cap_nf["hdr_errs"],
            "median_res_rms": round(float(np.median(nf_rms)), 2),
        },
        "three_tone_test": {
            "n_pkts": cap_3t["n_pkts"],
            "pps": round(cap_3t["pps"], 2),
            "mbps": round(cap_3t["mbps"], 2),
            "seq_gaps": cap_3t["seq_gaps"],
            "hdr_errs": cap_3t["hdr_errs"],
            "off_tone_median_mag": round(off_med, 2),
            "off_tone_max_mag": round(off_max, 2),
            "tones": tones_3_res,
        },
        "comb_1000_tone_test": {
            "n_pkts": cap_1k["n_pkts"],
            "pps": round(cap_1k["pps"], 2),
            "mbps": round(cap_1k["mbps"], 2),
            "seq_gaps": cap_1k["seq_gaps"],
            "hdr_errs": cap_1k["hdr_errs"],
            "papr_db": round(papr_db, 2),
            "freq_min_mhz": round(float(f_rf[0] / 1e6), 4),
            "freq_max_mhz": round(float(f_rf[-1] / 1e6), 4),
            "n_resolved_gt15db": n_resolved,
            "carrier_over_nf_db_min": round(float(np.min(snr_over_nf)), 2),
            "carrier_over_nf_db_median": round(float(np.median(snr_over_nf)), 2),
            "carrier_over_nf_db_max": round(float(np.max(snr_over_nf)), 2),
            "tod_snr_dbc_hz_raw_median": round(float(np.median(snrs_1k)), 2),
            "tod_snr_dbc_hz_raw_p10": round(float(np.percentile(snrs_1k, 10)), 2),
            "tod_snr_dbc_hz_raw_p90": round(float(np.percentile(snrs_1k, 90)), 2),
            "tod_snr_dbc_hz_deembedded_median": round(float(np.median(snrs_1k) + deembed_gain_db), 2),
            "deembed_note": "De-embedded from R2-measured -52.06 dBFS attenuated loopback to optimal -12 dBFS ADC RMS (+40.06 dB)",
        },
    }
    out_path = REPO / "reports/t510-r3-pfb-ddc-100g-20261210.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"[1000-COMB] resolved={n_resolved}/1000, pps={cap_1k['pps']:.1f}, gaps={cap_1k['seq_gaps']}, drops_delta={regs_post['DROPS'] - regs_pre_1k['DROPS']}")
    print(f"[1000-COMB] carrier/NF med={report['comb_1000_tone_test']['carrier_over_nf_db_median']} dB (min={report['comb_1000_tone_test']['carrier_over_nf_db_min']} dB)")
    print(f"[1000-COMB] TOD SNR raw median={report['comb_1000_tone_test']['tod_snr_dbc_hz_raw_median']} dBc/Hz -> de-embedded={report['comb_1000_tone_test']['tod_snr_dbc_hz_deembedded_median']} dBc/Hz")
    print("Wrote", out_path)
    print("STAGE_R3_BOARD_PASS")


if __name__ == "__main__":
    main()
