#!/usr/bin/env python3
"""Stage R4 Live 8-RF-Channel (8,000-Resonator) Closed-Loop Verification (AF510004):
T510 8x ADC (ADC0<->DAC0, ADC1<->DAC1, ADC2..7 live noise floor) -> 8x (2x PFB + 1000-Res TDM DDC)
-> 8-ch Store-and-Forward ICD v1.2 Mux -> 100GbE CMAC (80,000 pps / 5.17 Gbps) -> Ubuntu 81 enp23s0f1np1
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
UDP_PORT = 40001
NIC = "enp23s0f1np1"

FS_ADC = 3072.0e6
F_NCO = 2304.0e6
N_DAC = 16384
DF_DAC = FS_ADC / N_DAC  # 187.5 kHz exact
FS_PFB = 3.0e6


def build_1000_grid(k_shift: int = 0):
    ks = np.round(np.linspace(-3988, 3988, 1000)).astype(int) + k_shift
    assert len(np.unique(ks)) == 1000
    f_rf = F_NCO + ks * DF_DAC
    f_alias = FS_ADC - f_rf
    bins = np.round(f_alias / 1.5e6).astype(int)
    f_off = f_alias - bins * 1.5e6
    steps = np.round(-f_off / FS_PFB * (1 << 24)).astype(int) & 0xFFFFFF
    return ks, f_rf, f_alias, bins, f_off, steps


def synth_comb(ks: np.ndarray, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    spec = np.zeros(N_DAC, dtype=np.complex128)
    idx = np.arange(len(ks), dtype=np.float64)
    phases = np.pi * (idx ** 2) / len(ks) + rng.uniform(0, 0.01, len(ks))
    for m, k in enumerate(ks):
        spec[int(k) % N_DAC] = np.exp(1j * phases[m])
    return np.fft.ifft(spec) * N_DAC


def run_xsdb(tcl_body: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
        tf.write(f"""connect -url {HW_URL}
targets -set -filter {{name =~ "PSU" && jtag_cable_serial =~ "*{T510_SERIAL}*"}}
configparams force-mem-access 1
{tcl_body}
""")
        p = tf.name
    try:
        return subprocess.check_output([XSDB, p], text=True, stderr=subprocess.STDOUT)
    finally:
        os.unlink(p)


def write_dac_bram(base_addr: int, iq_complex: np.ndarray):
    assert len(iq_complex) == N_DAC
    peak = max(np.max(np.abs(iq_complex.real)), np.max(np.abs(iq_complex.imag)), 1e-12)
    scale = 28000.0 / peak
    i16 = np.clip(np.round(iq_complex.real * scale), -32767, 32767).astype("<i2")
    q16 = np.clip(np.round(iq_complex.imag * scale), -32767, 32767).astype("<i2")
    inter = np.empty(2 * N_DAC, dtype="<i2")
    inter[0::2] = i16
    inter[1::2] = q16
    with tempfile.NamedTemporaryFile("wb", suffix=".bin", delete=False) as bf:
        bf.write(inter.tobytes())
        bpath = bf.name
    try:
        run_xsdb(f"dow -data {bpath} 0x{base_addr:08X}")
    finally:
        os.unlink(bpath)


def program_resonators(bins, steps, ch_sel: int = 0xF):
    lines = []
    for idx in range(1000):
        addr_w = ((ch_sel & 0xF) << 26) | ((int(bins[idx]) & 0x3FF) << 16) | (idx & 0x3FF)
        step_w = int(steps[idx]) & 0xFFFFFF
        lines.append(f"mwr 0x80080010 0x{addr_w:08X}")
        lines.append(f"mwr 0x80080014 0x{step_w:08X}")
    run_xsdb("\n".join(lines))


def read_regs():
    out = run_xsdb("mrd 0x80080000 16")
    vals = {}
    for line in out.splitlines():
        if ":" in line:
            parts = line.split(":")
            try:
                addr = int(parts[0].strip(), 16)
                val = int(parts[1].strip().split()[0], 16)
                vals[addr - 0x80080000] = val
            except Exception:
                pass
    return vals


def read_nic_crc():
    out = subprocess.check_output(["ethtool", "-S", NIC], text=True)
    res = {}
    for line in out.splitlines():
        if any(k in line for k in ("rx_crc_errors_phy", "rx_packets_phy", "rx_bytes_phy", "rx_out_of_buffer")):
            k, v = line.split(":")
            res[k.strip()] = int(v.strip())
    return res


def capture_udp(target_pkts: int = 40000, timeout_s: float = 3.0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 64 * 1024 * 1024)
    sock.bind((HOST_IP, UDP_PORT))
    sock.settimeout(0.5)
    pkts = []
    t0 = time.monotonic()
    while len(pkts) < target_pkts and (time.monotonic() - t0) < timeout_s:
        try:
            data = sock.recv(9000)
            if len(data) == 8032:
                pkts.append(data)
        except socket.timeout:
            break
    elapsed = time.monotonic() - t0
    sock.close()
    return pkts, elapsed


def main():
    regs0 = read_regs()
    ver = regs0.get(0x0C, 0)
    print(f"Engine VERSION=0x{ver:08X}, RFCLK={regs0.get(0x08,0)/1e5:.3f} MHz, CMAC_STAT=0x{regs0.get(0x28,0):02X}")
    assert ver == 0xAF510004, f"Expected AF510004, got 0x{ver:08X}"

    ks0, f_rf0, _, bins0, _, steps0 = build_1000_grid(k_shift=0)
    ks1, f_rf1, _, bins1, _, steps1 = build_1000_grid(k_shift=1)

    print("Uploading 1000-tone comb to DAC0 (0x80090000) and shifted 1000-tone comb to DAC1 (0x800A0000)...")
    write_dac_bram(0x80090000, synth_comb(ks0, seed=42))
    write_dac_bram(0x800A0000, synth_comb(ks1, seed=99))

    print("Programming resonator tables: broadcast ch0 grid to ch0..7, then ch1 shifted grid to ch1...")
    program_resonators(bins0, steps0, ch_sel=0xF)
    program_resonators(bins1, steps1, ch_sel=1)

    # Noise-floor baseline (DAC off, TX on, mask=0xFF, epoch=1)
    run_xsdb("mwr 0x80080000 0x0001FF08")
    time.sleep(0.15)
    nf_pkts, _ = capture_udp(target_pkts=8000, timeout_s=1.5)
    nf_mag = {c: [] for c in range(8)}
    for p in nf_pkts:
        hdr = icd_v12_codec.parse_header(p)
        ch = hdr["chan_offset"] // 1000
        if 0 <= ch < 8:
            iq = np.frombuffer(p[32:], dtype="<i4").reshape(1000, 2)
            cpx = iq[:, 0].astype(np.float64) + 1j * iq[:, 1].astype(np.float64)
            nf_mag[ch].append(np.abs(cpx))
    nf_med = {c: float(np.median(np.mean(nf_mag[c], axis=0))) if nf_mag[c] else 0.0 for c in range(8)}
    print("Noise-floor median |I+jQ| per RF channel:", {c: round(v, 1) for c, v in nf_med.items()})

    # Full 8-channel 8,000-resonator live stream (DAC0+DAC1 ON, TX ON, mask=0xFF, epoch=2)
    nic0 = read_nic_crc()
    r_pre = read_regs()
    run_xsdb("mwr 0x80080000 0x0002FF09")
    time.sleep(0.15)
    pkts, elapsed = capture_udp(target_pkts=40000, timeout_s=2.0)
    r_post = read_regs()
    nic1 = read_nic_crc()
    run_xsdb("mwr 0x80080000 0x0002FF01")

    pps_meas = len(pkts) / max(elapsed, 1e-6)
    gbps_meas = pps_meas * (8032 + 42) * 8.0 / 1e9
    crc_delta = nic1.get("rx_crc_errors_phy", 0) - nic0.get("rx_crc_errors_phy", 0)
    fpga_drops = r_post.get(0x24, 0) - r_pre.get(0x24, 0)

    ch_counts = {c: 0 for c in range(8)}
    ch_sum = {c: np.zeros(1000, dtype=np.complex128) for c in range(8)}
    ch_abs = {c: np.zeros(1000, dtype=np.float64) for c in range(8)}
    seqs = []
    epoch_chs = {}
    for p in pkts:
        hdr = icd_v12_codec.parse_header(p)
        ch = hdr["chan_offset"] // 1000
        seqs.append(hdr["seq_num"])
        sidx = hdr["sample_idx"]
        epoch_chs.setdefault(sidx, set()).add(ch)
        if 0 <= ch < 8:
            ch_counts[ch] += 1
            iq = np.frombuffer(p[32:], dtype="<i4").reshape(1000, 2)
            cpx = iq[:, 0].astype(np.float64) + 1j * iq[:, 1].astype(np.float64)
            ch_sum[ch] += cpx
            ch_abs[ch] += np.abs(cpx)

    seq_gaps = sum(1 for a, b in zip(seqs, seqs[1:]) if b != a + 1)
    full_epochs = sum(1 for s, cs in epoch_chs.items() if len(cs) == 8)

    ch_stats = {}
    for c in range(8):
        n = max(ch_counts[c], 1)
        mean_abs = ch_abs[c] / n
        coh_abs = np.abs(ch_sum[c]) / n
        snr_db = 20.0 * np.log10(np.maximum(mean_abs, 1.0) / max(nf_med[c], 1.0))
        ch_stats[f"rf_ch{c}"] = {
            "packets": ch_counts[c],
            "noise_floor_median": round(nf_med[c], 2),
            "signal_median": round(float(np.median(mean_abs)), 2),
            "coherent_median": round(float(np.median(coh_abs)), 2),
            "snr_median_db": round(float(np.median(snr_db)), 2),
            "snr_min_db": round(float(np.min(snr_db)), 2),
            "tones_gt_20db": int(np.sum(snr_db > 20.0)),
        }

    report = {
        "stage": "R4",
        "version": f"0x{ver:08X}",
        "rf_clk_mhz": round(r_post.get(0x08, 0) / 1e5, 3),
        "cmac_stat": f"0x{r_post.get(0x28, 0):02X}",
        "pps_sec_counter": r_post.get(0x30, 0),
        "captured_packets": len(pkts),
        "elapsed_s": round(elapsed, 4),
        "measured_pps": round(pps_meas, 1),
        "measured_gbps": round(gbps_meas, 3),
        "seq_gaps": seq_gaps,
        "full_8ch_aligned_epochs": full_epochs,
        "fpga_fifo_drops_delta": fpga_drops,
        "nic_rx_crc_errors_delta": crc_delta,
        "channels": ch_stats,
        "pass": (
            ver == 0xAF510004
            and len(pkts) >= 35000
            and fpga_drops == 0
            and crc_delta == 0
            and full_epochs >= 4000
            and ch_stats["rf_ch0"]["tones_gt_20db"] == 1000
            and ch_stats["rf_ch1"]["tones_gt_20db"] == 1000
        ),
    }
    out_path = REPO / "reports/t510-r4-8ch-8000res-100g-20261210.json"
    out_path.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["pass"] else 1)


if __name__ == "__main__":
    main()
