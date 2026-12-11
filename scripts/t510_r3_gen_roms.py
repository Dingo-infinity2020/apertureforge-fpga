#!/usr/bin/env python3
"""Generate synthesizable SystemVerilog ROM packages for Stage R3 PFB + FFT + Fine DDC."""
import math, pathlib
import numpy as np

REPO = pathlib.Path("/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01")
OUT  = REPO / "rtl/t510_r3_roms_pkg.sv"

M_FFT  = 2048
N_TAPS = 4
DECIM  = 300

def q15(val):
    v = int(np.round(val * 32767.0))
    return max(-32767, min(32767, v))

def sv_s16(v):
    return f"-16'sd{-v}" if v < 0 else f"16'sd{v}"

# 1. PFB 4-tap x 2048 prototype (Blackman-Harris windowed sinc)
L = N_TAPS * M_FFT
n = np.arange(L) - (L - 1) / 2.0
w_bh = (0.35875
        - 0.48829 * np.cos(2 * np.pi * np.arange(L) / (L - 1))
        + 0.14128 * np.cos(4 * np.pi * np.arange(L) / (L - 1))
        - 0.01168 * np.cos(6 * np.pi * np.arange(L) / (L - 1)))
h = np.sinc(n * (1.25 / M_FFT)) * w_bh
h = h / np.max(np.abs(h))
h_q15 = np.round(h * 32767.0).astype(np.int32)

# Write 32 .mem files? Even cleaner: write 4 .mem files (one per tap, 128 lines x 16 samples = 2048 samples!)
# Each line t (0..127) has 16 x 16-bit coeffs: {h[t*16+15], ..., h[t*16+0]} (256-bit hex) -> 1 BRAM36 per tap!
rom_dir = REPO / "rtl/r3_rom"
for tap in range(N_TAPS):
    lines = []
    for t in range(128):
        # 16 samples: even half (j=8t..8t+7) and odd half (j=1024+8t..1024+8t+7)
        # Pack: [127:0] = even half h[tap*2048 + 8t + lane], [255:128] = odd half h[tap*2048 + 1024 + 8t + lane]
        word = 0
        for lane in range(8):
            ve = int(h_q15[tap * M_FFT + 8 * t + lane]) & 0xFFFF
            vo = int(h_q15[tap * M_FFT + 1024 + 8 * t + lane]) & 0xFFFF
            word |= (ve << (16 * lane))
            word |= (vo << (128 + 16 * lane))
        lines.append(f"{word:064x}")
    (rom_dir / f"pfb_tap{tap}.mem").write_text("\n".join(lines) + "\n")

# 2. Inter-stage twiddles W_1024^(r*t) for r=1..7, t=0..127 -> 128 lines x 7 x 32b ({imag16, real16})
lines = []
for t in range(128):
    word = 0
    for r in range(1, 8):
        ang = -2.0 * math.pi * r * t / 1024.0
        re = q15(math.cos(ang)) & 0xFFFF
        im = q15(math.sin(ang)) & 0xFFFF
        word |= ((im << 16) | re) << (32 * (r - 1))
    lines.append(f"{word:056x}")
(rom_dir / "tw1024.mem").write_text("\n".join(lines) + "\n")

# 3. 128-pt FFT twiddles W_128^k for k=0..63 -> 64 lines x 32b ({imag16, real16})
lines = []
for k in range(64):
    ang = -2.0 * math.pi * k / 128.0
    re = q15(math.cos(ang)) & 0xFFFF
    im = q15(math.sin(ang)) & 0xFFFF
    lines.append(f"{((im << 16) | re):08x}")
(rom_dir / "tw128.mem").write_text("\n".join(lines) + "\n")

# 4. Real-to-Complex Unpack twiddles W_2048^(8*q+r) -> 128 lines x 256b (r=7 MSB .. r=0 LSB)
lines = []
for q in range(128):
    parts = []
    for r in range(7, -1, -1):
        k = 8 * q + r
        ang = -2.0 * math.pi * k / 2048.0
        re = q15(math.cos(ang)) & 0xFFFF
        im = q15(math.sin(ang)) & 0xFFFF
        parts.append(f"{((im << 16) | re):08x}")
    lines.append("".join(parts))
(rom_dir / "tw2048.mem").write_text("\n".join(lines) + "\n")

# 5. Fine DDC NCO 1024-entry full sin/cos LUT ({sin16, cos16} for angle 2*pi*idx/1024)
lines = []
for k in range(1024):
    ang = 2.0 * math.pi * k / 1024.0
    c = q15(math.cos(ang)) & 0xFFFF
    s = q15(math.sin(ang)) & 0xFFFF
    lines.append(f"{((s << 16) | c):08x}")
(rom_dir / "nco_lut1024.mem").write_text("\n".join(lines) + "\n")

# 6. Fine DDC 300-tap Blackman window (Q15, 300 lines x 16b)
m = np.arange(DECIM)
w_ddc = 0.42 - 0.5 * np.cos(2 * np.pi * m / (DECIM - 1)) + 0.08 * np.cos(4 * np.pi * m / (DECIM - 1))
lines = [f"{(q15(v) & 0xFFFF):04x}" for v in w_ddc]
(rom_dir / "ddc_win300.mem").write_text("\n".join(lines) + "\n")

# 7. Default 1,000-resonator config table across 1.556 - 3.052 GHz (8 lanes x 125 slots)
# Entry format (40-bit): [33:24] = bin_idx (10b), [23:0] = nco_step (24b) -> 10 hex digits
FS_ADC = 3072e6
F_PFB  = 3.0e6
f1000 = np.linspace(1556e6, 3052e6, 1000)
for lane in range(8):
    lines = []
    for slot in range(125):
        res_id = slot * 8 + lane
        f_rf = f1000[res_id]
        f_alias = FS_ADC - f_rf
        k_bin = int(np.round(f_alias / (FS_ADC / M_FFT)))
        f_off = f_alias - k_bin * (FS_ADC / M_FFT)
        step = int(np.round((-f_off / F_PFB) * (2**24))) & 0xFFFFFF
        val = ((k_bin & 0x3FF) << 24) | step
        lines.append(f"{val:09x}")
    (rom_dir / f"res_cfg_lane{lane}.mem").write_text("\n".join(lines) + "\n")

print("ALL_R3_ROMS_GENERATED_OK")
