# ApertureForge 方向 3（2 线 × 128 谐振器 @ 1.000 MS/s 声子读出与 KU5P 实时识别）Phase 2 全片综合与双板实测结项报告

- **日期**：2026-12-18
- **分支 / 工作区**：`feat/phonon-2x128-readout` (`/home/dingjl/apertureforge/workspaces/feat-phonon-2x128-1msps`)
- **隔离状态**：Track 1 冻结基线 `codex/linux-migration-20261209` (`a6a021b`, tag `a-8t8r-300s-pass-pause`) 保持只读、零改动。
- **阶段结论**：**Phase 2.1（KU5P + T510 全片时序收敛出流）与 Phase 2.2（双板 100GbE 光纤直连 `2×16 → 2×64 → 2×128 @ 1.000 MS/s` 15 秒与 60 秒零误码零丢包实板验证）全部通过**；T510 满速连续运行 62.5 秒芯片结温稳定在 **`35.85 °C`**，安全关机已验证（`ctrl=0x00000000`）。

---

## 1. Phase 2.1 全片 Vivado 2025.1 构建与时序收敛结果

### 1.1 KU5P（`xcku5p-ffvb676-2-i`，`ku5p-phonon-2x128-20261218-02`）
- **顶层与特性**：`af_board_core100g_pcie_phonon`（集成 100GbE RS-FEC CMAC + UDP 解析 + 2:1 PCIe H2C / 100GbE RX 仲裁器 + `2×128 @ 1.000 MS/s` 实时声子识别流水线 + VIO 遥测）。
- **产出品**：
  - `/home/dingjl/apertureforge/build/ku5p-phonon-2x128-20261218-02/af_board_core100g_pcie_phonon.bit` (`15,431,316` B)
  - `/home/dingjl/apertureforge/build/ku5p-phonon-2x128-20261218-02/af_board_core100g_pcie_phonon.ltx` (`199,014` B)
  - `USR_ACCESS = 0xAF000020`，`0` severe DRC。
- **时序**：`WNS = 0.000 ns` (`TNS = 0.000 ns`, `179,742` ep), `WHS = +0.010 ns` (`THS = 0.000 ns`, `178,817` ep), `WPWS = 0.000 ns` (`71,974` ep)。
- **资源与功耗**：LUT `41,843 (19.29%)`、FF `64,902 (14.96%)`、BRAM `91.5/480 (19.06%)`、URAM `0`、DSP `72/1,824 (3.95%)`；On-Chip Power `7.244 W`（Dynamic `6.617 W`，Static `0.627 W`），估计 Tj `37.5 °C`。

### 1.2 T510 2T2R（`xczu47dr-ffve1156-2-i`，`t510-phonon-2x128-20261218-06`）
- **顶层与特性**：`t510_board_phonon_2x128_top`（2T2R RFDC @ `384.000 MHz` + 双线 128 谐振器 `1.000 MS/s` 快速 DDC + 256→512 位宽转换 + **512-bit `PACKET_FIFO("true")` `xpm_fifo_axis`（`u_tx_pkt_fifo`, `FIFO_DEPTH=512`, `TUSER_WIDTH=16`）** + 100GbE RS-FEC CMAC TX）。
- **关键实板问题闭环（T510 #5 → T510 #6）**：
  - T510 #5 虽已时序收敛（`WNS = +0.017 ns`），但首轮实板联调捕获到 `ku5p_bfcs = 65535`、`ku5p_uerr = 41808`、`ku5p_uok = 0`（同时光口 RS-FEC 零纠错零不可纠 `unc = 0, corr = 0`）。
  - 根因定位：256→512 gearbox 直接以 50% 占空比 `app_tx_tvalid`（`1,0,1,0...`）驱动 CMAC TX，导致帧内 `tx_tvalid` 气泡触发 CMAC TX underrun 并反转 FCS。
  - 修复方案：在 `rtl/t510_board_phonon_2x128_top.sv` 中插入 store-and-forward `PACKET_FIFO("true")` 512-bit `xpm_fifo_axis` (`u_tx_pkt_fifo`)，确保整包缓存后再连续无气泡送入 `u_shell → CMAC TX`。
  - 实现策略优化：采用 `Performance_ExtraTimingOpt` + 后布线 `AggressiveExplore` 收敛全片时序。
- **产出品**：
  - `/home/dingjl/apertureforge/build/t510-phonon-2x128-20261218-06/t510_phonon_2x128.bit` (`18,383,419` B)
  - `/home/dingjl/apertureforge/build/t510-phonon-2x128-20261218-06/t510_phonon_2x128.xsa` (`793,420` B)
  - `USR_ACCESS = 0xAF510020`，`0` severe DRC。
- **时序**：`WNS = +0.003 ns` (`TNS = 0.000 ns`, `268,466` ep), `WHS = +0.011 ns` (`THS = 0.000 ns`, `268,319` ep), `WPWS = +0.447 ns` (`66,737` ep)。
- **资源与功耗**：LUT `53,979/425,280 (12.69%)`、FF `51,670/850,560 (6.07%)`、BRAM `238.5/1,080 (22.08%)`、URAM `0/80 (0.00%)`、DSP `632/4,272 (14.79%)`；On-Chip Power `13.409 W`（Dynamic `12.053 W`，Static `1.356 W`），估计 Tj `37.9 °C`。

---

## 2. Phase 2.2 双板实测结果（T510 #6 → 100GbE RS-FEC 光纤 → KU5P #2）

### 2.1 双板 Bring-Up
- **KU5P #2**：JTAG SRAM 烧录通过（`USR_ACCESS = 0xaf000020`，`ref = 161.133 MHz`，`txu = 322.265 MHz`，`axi = 250.000 MHz`，`lnk = 1, aln = 1, am = 0xf, rxs = 1`）。
- **T510 #6**：`FPGA_PROGRAMMED_OK`、`PSU_INIT_OK`、`ENG_VERSION = 0xAF510004`；LMK04828 245.76 MHz `PLL2 = 1`；RFDC `DAC_T2/T1/T0` 与 `ADC_T1/T0` 全部 `CURRENT_STATE = 15`；`RFCLK_METER = 384.001 MHz`；`CMAC_STAT = 0x00000007` (`rx_aligned=1, tx_ok=1, rx_ok=1`)。

### 2.2 渐进式满速流化验收（第 1 轮：5s / 5s / 15s）
命令：`python3 scripts/phonon_2x128_live_verify.py --t510-build /home/dingjl/apertureforge/build/t510-phonon-2x128-20261218-06 t510-stream --short-sec 5 --full-sec 15`

| 阶段 | 时长 (s) | T510 窗口发包 (`d_pkts` / `d_udp`) | T510 丢包 | KU5P 收包 (`uok == br_in == br_out`) | `bfcs` / `unc` / `uerr` | `ph_bad` / `ph_drop` | T510 芯片温度 (°C) | 结果 |
| --- | ---: | ---: | ---: | ---: | --- | --- | ---: | --- |
| `2×16 @ 1.000 MS/s` | 7.508 | 3,754,006 / 3,754,006 | 0 | 5,039,486 | 0 / 0 / 0 | 0 / 0 | 34.36 | PASS |
| `2×64 @ 1.000 MS/s` | 7.505 | 3,760,038 / 3,760,036 | 0 | 5,041,504 | 0 / 0 / 0 | 0 / 0 | 35.25 | PASS |
| `2×128 @ 1.000 MS/s` | 17.515 | 8,757,193 / 8,757,194 | 0 | 10,037,744 | 0 / 0 / 0 | 0 / 0 | 36.02 | PASS |

- 安全关机核验：`[FINALLY SAFE_OFF] ctrl=0x00000000 die_temp_c=35.46`。

### 2.3 满速 60 秒稳定性与热稳态验收（第 2 轮：3s / 3s / 60s）
命令：`python3 scripts/phonon_2x128_live_verify.py --t510-build /home/dingjl/apertureforge/build/t510-phonon-2x128-20261218-06 t510-stream --short-sec 3 --full-sec 60`

| 阶段 | 时长 (s) | T510 窗口发包 (`d_pkts` / `d_udp`) | T510 丢包 | KU5P 收包 (`uok == br_in == br_out`) | 累计复数 I/Q 样本 | `bfcs` / `unc` / `uerr` / `ph_bad` / `ph_drop` | T510 芯片温度 (°C) | 结果 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |
| `2×16 @ 1.000 MS/s` | 5.520 | 2,765,634 / 2,765,634 | 0 | 4,042,774 | 258,737,536 | 0 / 0 / 0 / 0 / 0 | 34.53 | PASS |
| `2×64 @ 1.000 MS/s` | 5.525 | 2,756,288 / 2,756,288 | 0 | 4,049,378 | 1,036,640,768 | 0 / 0 / 0 / 0 / 0 | 36.09 | PASS |
| `2×128 @ 1.000 MS/s` | 62.506 | 31,253,130 / 31,253,131 | 0 | **32,537,740** | **16,659,322,880** (`mod 2^32 = 3,774,420,992`) | **0 / 0 / 0 / 0 / 0** | **35.85** | **PASS** |

- 精确对账核验：
  - 发包速率：`31,253,130 / 62.506 = 500,002 pkts/s`（每包 512 个复数 I/Q 样本 = 精确 `256.000 MS/s` 聚合采样率 = `2 × 128 × 1.000 MS/s`，净荷 `8.192 Gbps`）。
  - 16-bit 包计数模验证：`32,537,740 mod 65536 = 31,884 == ku5p_ph_pkts`。
  - 32-bit 样本计数模验证：`(32,537,740 × 512) mod 2^32 = 3,774,420,992 == ku5p_ph_samp`。
  - 100GbE 链路全过程 **0 坏帧 (`bfcs=0`)、0 不可纠码 (`unc=0`)、0 UDP 错包 (`uerr=0`)、0 桥接丢包 (`br_drop=0`)、0 声子引擎错包/丢包 (`ph_bad=0, ph_drop=0`)**。
  - 安全关机核验：`[FINALLY SAFE_OFF] ctrl=0x00000000 die_temp_c=35.51`。

---

## 3. KU5P 实板 PCIe 在片硬件在环验收（`ku5p-hil` — 15/15 逐比特通过）

热重扫启用 `/dev/xdma0_h2c_0` 与 `/dev/xdma0_c2h_0`（`0000:b1:00.0` `Mem+ BusMaster+`）后，直接运行：
```bash
python3 scripts/phonon_2x128_live_verify.py ku5p-hil
```
实板运行结果（`EXIT=0`，耗时 `15.23 ms` 发送 554 包，包含 3 帧配置 `0xC002/0xC003/0xC001`、1 帧 Stage-A 旧协议反例 `0x0003`、550 帧满规模 `2×128 @ 1.000 MS/s` `0x0004` FAST_IQ 数据包共 `281,600` 复数样本）：
- **KU5P 实板 VIO 遥测**：`USR_ACCESS=0xaf000020`, `ph_cfg=258`, `ph_pkts=550`, `ph_samp=281600`, `ph_bad=1`（旧协议反例被精准拦截）, `ph_drop=0`, `ph_trig=15`, `bursts=2`, `ev_single=1`, `ev_burst=13`, `ev_glitch=1`。
- **C2H 回读逐比特核验**：`KU5P_LIVE_SILICON_HIL_PASS (15/15 bit-exact 0xAF20 events)` — 15 条 `0xAF20` 硬件输出事件（1 条孤立单像素事件 `L0 ch=2`、1 组跨线 5 像素声子爆发 `L0 ch=1,3,5 + L1 ch=129,132` 弹道延迟 `0..12 us`、1 条快速电毛刺 `L1 ch=134`、1 组横跨全阵列 `0..255` 的跨线 8 像素声子爆发 `dt=0..15 us`）与 Python 参考模型 **100% 逐比特一致**。

---

## 4. Phase 3 下一步规划

1. **T510 实时合成/环回脉冲注入 → 100GbE 光纤 → KU5P 在线声子识别 → Host PCIe C2H 实时事件流记录**：在现有全零误码 100GbE 链路基础上，通过 Host PCIe H2C 下发 256 通道实测校准参数与匹配滤波系数，同时由 T510 经光纤实时发送 `2×128 @ 1.000 MS/s` 流并在 Host C2H 端实时捕获 `0xAF20` 声子事件流。
2. **里程碑审阅交接**：可交由 Codex / AGY 对 `feat/phonon-2x128-readout` 分支做 Phase 1+2 独立只读审阅。
3. **离线回归同步**：T510 #6 RTL 修改后已复跑 `scripts/test_phonon_1msps_model.py`（2 tests OK）与 `scripts/run_t510_ku5p_e2e_xsim.py`（`260` pkts、`133,120` samples、`0` drops/bad/sat、`10/10` 事件 100% 逐比特一致）。
