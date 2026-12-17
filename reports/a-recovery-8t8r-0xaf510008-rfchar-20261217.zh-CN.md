# ApertureForge Stage A3：`0xAF510008` 签核、DFE vs LPM 实板对比与 8 路 4 档射频表征报告

- **日期**：2026-12-17（北京时间）
- **执行代理**：AGY（全部构建、实板操作与回归在 Ubuntu 81 `10.204.14.125` 执行）
- **分支 / 基线**：`codex/linux-migration-20261209`（基线 `cbb7586`）
- **范围与边界声明**：
  - `ROUTED PASS`：T510 `0xAF510008` 完整布局布线、时序收敛、DRC 零错误/零严重告警、CDC 复核与位流签核；
  - `BOARD PASS`（33/33）：单块 T510（`0xAF510008`）+ 单块 FNIC-KU5P（`0xAF000016`）+ Ubuntu 81（`agy-sync-host-20261217-03`）60 s 物理 8T8R 同步无损采集与 8 路 4 档物理射频回环表征；
  - **`DETECTOR NOT VERIFIED`**：当前为物理 DAC→ADC 同轴射频回环（接入真实超导探测器数 = `0`），不宣称真实 MKIDs 探测器或单光子探测指标；
  - **尚未执行项**：300 s 及 1,800 s 正式长测窗口（按规则须用户明确授权后执行）、外置整板输入功率计实测（当前仅有片上 PL SYSMON 电压/温度）。

---

## 1. T510 `0xAF510008` 路由签核总览（`ROUTED PASS`）

构建目录：`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`（Vivado 2025.1，`xczu47dr-ffve1156-2-i`，`build.exit = 0`）。

| 签核项 | `0xAF510008` 实测结果 | 相对 `0xAF510007` 变化 / 备注 |
|---|---|---|
| 位流文件 | `t510_board_r4_8t8r_top.bit`（`34,437,536 B`） | SHA-256: `c5ddbd8d054d0d38d2999a31987b44cca298f3fe0c36b4c18af0a30f622b069e` |
| Setup 时序 (`WNS / TNS`) | **`+0.004 ns` / `0.000 ns`**（`0 / 1,061,310` 违例） | 全约束收敛 |
| Hold 时序 (`WHS / THS`) | **`+0.010 ns` / `0.000 ns`**（`0 / 1,060,339` 违例） | 零违例 |
| Pulse Width (`WPWS`) | **`+0.454 ns`**（`0 / 240,933` 违例） | 零违例 |
| 路由完整性 (`route_status.rpt`) | `484,694 / 484,694` 全布通，`0` 路由错误 | 零未布通 |
| DRC (`drc.rpt`) | **`0` Errors / `0` Critical Warnings** | 仅常规 DSP 流水线与 1 项 BUFGCE_cascade Warning |
| `check_timing.rpt` | `no_clock=0`, `constant_clock=0`, `unconstrained=0`, `loops=0` | 仅 2 输入/4 输出已知 false_path（QSFP/LED） |
| 资源占用 (`utilization.rpt`) | `202,278 LUT (47.56%)`, `175,311 FF (20.61%)`, **`760 BRAM36 (70.37%)`**, `32 URAM (40.00%)`, `2,688 DSP (62.92%)` | `AW=8→9`（每路 4 帧 = 400 µs）复用现有 `RAMB36E2`，**`+0 BRAM36`** |
| 估算功耗 (`power.rpt`) | `29.374 W`（Dynamic `27.672 W`, Static `1.702 W`） | 较 `0xAF510007` (`29.334 W`) 仅 `+0.040 W` |
| 新增 CDC 复核 (`cdc_details.rpt`) | `txoutclk→clk_pl_0` `340/340 Safe`；`clk_pl_0→board_sys_clk` `18/18 Safe`；`rxoutclk→txoutclk` `5/5 Safe`；全片 `No ASYNC_REG = 0` | 所有新增 CSR (`0x54..0x64`) 与 RX 诊断通路均 `CDC-3 Safe` |
| 离线仿真 (`XSim`) | `12/12 PASS (0 errors)` | `/home/dingjl/apertureforge/build/agy-sim-t510-8t8r-20261217-04/xsim.log` |

### 新增硬件能力（CSR `0x54..0x64`）
- `0x54` (`RX_FEC_CORR`) / `0x58` (`RX_FEC_UNCORR`)：T510 CMAC RX RS-FEC 纠错/不可纠错码字 32-bit 饱和计数；
- `0x5C` (`RX_DIAG_STAT`)：低 16 位实时链路与 `gt_rxlpmen`（bit 14）、高 16 位 sticky 故障标志与 4-lane RS-FEC 符号错掩码（bits `[29:26]`）；
- `0x60` (`ALIGN_LOST_MAX_CYC`)：`t510_r4_icd_mux8` 连续失步峰值周期数（`AW=9` 可无损吸收最长 400 µs 微抖动）；
- `0x64` (`GT_EQ_CTRL`)：运行时 GTY RX EQ 切换（bit `[0]=gt_rxlpmen`，bit `[1]=gt_rxdfelpmreset`，bit `[2]=rx_diag_clr`）。

---

## 2. 上板拉起、空载诊断与 60 s 满载 DFE vs LPM 实板对比

### 2.1 冷机拉起与空载 10 s 探测
使用版本化脚本 [t510_r4_8t8r_bringup.tcl](../tcl/t510_r4_8t8r_bringup.tcl) 仅烧录 T510（不触碰 KU5P）：
- 拉起即得 `ENG_VERSION=0xAF510008`、`CAP_INFO=0x08080001`、`RFCLK=384.001 MHz`、`CMAC_STAT=0x07`、PL SYSMON `31.88 °C / 0.8473 V`。
- 空载 10 s 探测（`rx_diag_clr` 清零后）：DFE 与 LPM 均实测 `fec_corr=0 / fec_uncorr=0`，且手动脉冲 `gt_rxdfelpmreset` 可真实捕获重锁瞬态 `fec_corr=807 / fec_uncorr=5` 与 sticky 标志，证实诊断计数器真实灵敏。

### 2.2 60 s 物理 8T8R 满载对比实测

主机固定使用 `/home/dingjl/apertureforge/build/agy-sync-host-20261217-03`（NUMA 1：`--reader-cpu 24 --writer-cpu 26 --verifier-cpus 28,30 --watchdog-thread --mlock --slice-sec 1`），KU5P 为 `0xAF000016`。

| 指标 | `-06`（DFE 初测） | `-07`（DFE 精准窗） | **`-08`（LPM 精准窗）** |
|---|---|---|---|
| 目录（`/home/dingjl/apertureforge/build/`） | `af-sync-8t8r-60s-20261217-06` | `af-sync-8t8r-60s-20261217-07` | **`af-sync-8t8r-60s-20261217-08`** |
| Epoch / GT RX 模式 | `409` / DFE (`0x64=0`) | `410` / DFE (`0x64=0`) | **`411` / LPM (`0x64=1`)** |
| 门禁判定 | `FAIL`（漏传精准窗参数致 5 s 尾包） | `FAIL`（单次 KU5P VIO BSCAN 滑移） | **`33/33 BOARD PASS`** |
| 主机实收有效帧 / 错帧 / 缺序号 | `4,800,000` / `0` / `0` | `4,800,000` / `0` / `0` | **`4,800,000` / `0` / `0`** |
| T510 发包数 / FIFO 丢包 | `5,202,768` / `0` | **`4,800,000` / `0`** | **`4,800,000` / `0`** |
| KU5P 守恒 (`udp_rx / br_in / br_out / drop`) | `5,202,768 / 5,202,768 / 4,800,000 / 402,410` | 赛后只读复核：`4,800,000 / 4,800,000 / 4,800,000 / 0` | **`4,800,000 / 4,800,000 / 4,800,000 / 0`** |
| T510 RX RS-FEC (`corr / uncorr / align_lost`) | `775* / 0 / 0`（*复位重锁残留） | **`0 / 0 / 0`**（全程 14 次 5 s 采样恒 0） | **`0 / 0 / 0`**（全程 14 次 5 s 采样恒 0） |
| KU5P RX RS-FEC (`corr / uncorr`) | **`0 / 0`** | 赛后只读复核：**`0 / 0`** | **`0 / 0`** |
| PL SYSMON 结温 (`min → max`) | `33.64 → 60.73 °C` | `33.82 → 60.61 °C` | **`33.96 → 60.38 °C`** |
| PL SYSMON `VCCINT` (`min → max`) | `0.8248 → 0.8465 V` | `0.8250 → 0.8470 V` | **`0.8251 → 0.8475 V`** |
| 主机读延迟 `max_read_dur_ms` / `>=3ms` | `3.316 ms` / `2` 次 | `3.826 ms` / `3` 次 | **`2.998 ms` / `0` 次**（`ru_nivcsw=4`） |
| 1 s×3 原始切片 (`slice_ring_drops / SHA256`) | `0` / Verified | `0` / Verified | **`0` / Verified** |

### 2.3 本轮顺带根除的两处长测隐患
1. **`prepare_gt_eq` 复位清零时序缺陷**：初版对 DFE 也无条件脉冲 `gt_rxdfelpmreset` 且仅等 20 ms 即清零，导致链路重锁瞬态 775 码字混入测试窗；已修复 [af_sync_multich.py](../scripts/af_sync_multich.py)（仅在 EQ 模式变化时复位、等待 600 ms 稳定后再清零，并在每 5 s 实时监控中记录 `t510_rx_diag`）。
2. **KU5P VIO BSCAN 16-bit 滑移防护**：`-07` 赛后单次 VIO 回读出现 `locks=0x3e00f00f`。经核对 [af_board_r5_array_tod.sv](../rtl/af_board_r5_array_tod.sv#L736-L738)，`snap_data_sys_1[27:22]` 硬件恒为 `6'd0`，而 `0x3e00f00f` 的 `bits[27:22]=6'b111000≠0`（恰为 `{snap_data_sys_13[15:0], snap_data_sys_1[31:16]}` 的 16-bit JTAG 滑移），紧随其后的只读回读实证 KU5P 实际保持 `locks=0xf00fffff` 与严格 `4,800,000` 零丢包零 FEC 误码。已新增版本化 [ku5p_vio_helper.tcl](../tcl/ku5p_vio_helper.tcl) 并设为默认：仅当常量零位 `bits[27:22] != 0` 时自动重试 `refresh_hw_vio`（最多 3 次），绝不屏蔽真实链路失锁，防止 1,800 s 长测在收尾阶段被单次 JTAG 滑移误杀。

---

## 3. Stage A3 八通道 4 档物理射频回环表征（`af-a3-rf-char-20261217-01`）

使用新建自动化表征脚本 [af_a3_rf_char.py](../scripts/af_a3_rf_char.py) 在 `0xAF510008`（LPM 模式）+ KU5P `0xAF000016` 上完成 4 档各 2.0 s（总射频开启 8 s、PL 峰值温度 `≤ 46.68 °C`、全 4 档双向 `0` RS-FEC 误码、`0` 削顶）同步 8T8R 采集。原始汇总位于 `/home/dingjl/apertureforge/build/af-a3-rf-char-20261217-01/a3_rf_char_summary.json`。

- **输入与射频条件**：8 路物理 DAC（默认 VOP ~20 mA，峰值数字幅度 `24,000/32,767`，NCO `2.304 GHz`，`Fs_DAC = 6.144 GSPS`）经同轴回环直连 8 路物理 ADC（`Fs_ADC = 3.072 GSPS`，2nd Nyquist `1.536–3.072 GHz`，DSA = `0x3B / 0 dB`）；
- **噪声谱密度口径（严格原始实测，不做理论外推）**：对每槽位 `10 kHz` 复 TOD 流（4,096 拍）采用 Hann 窗 Welch PSD（`nperseg=1024`，50% 重叠，白噪频段 `100–4,000 Hz`），按 `SSB NSD = 10·log10(0.5 · S_complex(f) / |mean(z)|^2)` 直接计算 `dBc/Hz`。

### 3.1 四档汇总

| 档位 | 激励规模 | 有效音命中率 (`≥12 dB`) | 削顶数 | SNR vs 暗底噪 (`P10 / P50 / P90`) | 原始实测 SSB NSD (`P10 / P50 / P90`) | PL 峰值温度 / 最低 `VCCINT` | 双向 FEC |
|---|---|---|---|---|---|---|---|
| `dark_noise` | 8 路全零激励（8,000 槽） | N/A | `0` | 底噪中位 `595.6–622.2 LSB`（`1.39–1.55 LSB/√Hz`） | N/A | `45.86 °C` / `0.8297 V` | `0/0` & `0/0` |
| `single_tone` | 8 路独立单音（8 音，slot `100..800`） | **`8/8 (100.0%)`** | `0` | `56.69 / 59.57 / 67.14 dB` | **`-114.11 / -112.11 / -108.40 dBc/Hz`** | `46.45 °C` / `0.8296 V` | `0/0` & `0/0` |
| `sparse_multitone` | 8 路 × 8 音（64 音，crest `1.543`） | **`64/64 (100.0%)`** | `0` | `35.02 / 45.96 / 52.30 dB` | **`-105.95 / -100.56 / -92.93 dBc/Hz`** | `46.68 °C` / `0.8301 V` | `0/0` & `0/0` |
| `comb_1000` | 8 路 × 1,000 音（**8,000 音全带梳**，Schroeder 相位，crest `1.876`） | **`7,484/8,000 (93.55%)`** | `0` | `15.24 / 25.17 / 31.26 dB` | **`-85.16 / -79.52 / -71.11 dBc/Hz`** | `46.38 °C` / `0.8293 V` | `0/0` & `0/0` |

### 3.2 分通道细表（单音串扰/镜像 + 1,000 音全带梳）

| 通道 | 暗底噪 `P50 (LSB)` | 单音槽 / 频点 (`MHz`) | 单音 SNR (`dB`) | 单音原始 SSB NSD (`dBc/Hz`) | 最差通道间串扰 (`dB`) | 镜像 `999-slot` 比 (`dB`) | 1,000 音梳命中率 | 1,000 音梳 SNR `P50 (dB)` | 1,000 音梳原始 SSB NSD `P50 (dBc/Hz)` |
|---|---|---|---|---|---|---|---|---|---|
| CH0 | `608.7` | `100` (`1705.88`) | `67.20` | `-114.18` | `-58.17` | `-53.96` | **`1000/1000 (100.0%)`** | `26.26` | `-80.76` |
| CH1 | `622.2` | `200` (`1855.69`) | `67.12` | `-113.23` | `-60.75` | `-49.25` | **`999/1000 (99.9%)`** | `26.92` | `-81.02` |
| CH2 | `595.6` | `300` (`2005.31`) | `59.02` | `-111.93` | `-55.55` | **`+6.18`** | `893/1000 (89.3%)` | `25.68` | `-80.56` |
| CH3 | `612.1` | `400` (`2155.13`) | `64.38` | `-114.08` | `-52.38` | **`-8.83`** | `887/1000 (88.7%)` | `25.34` | `-79.98` |
| CH4 | `613.3` | `500` (`2304.75`) | `58.50` | `-112.28` | `-49.18` | `-56.75` | `838/1000 (83.8%)` | `21.13` | `-75.57` |
| CH5 | `608.5` | `600` (`2454.38`) | `54.00` | `-106.95` | `-52.11` | `-23.45` | `879/1000 (87.9%)` | `23.53` | `-78.37` |
| CH6 | `619.8` | `700` (`2604.19`) | `60.11` | `-111.56` | `-42.65` | `-48.11` | **`993/1000 (99.3%)`** | `24.71` | `-78.99` |
| CH7 | `615.7` | `800` (`2753.81`) | `57.84` | `-109.02` | `-44.89` | `-52.94` | **`995/1000 (99.5%)`** | `25.13` | `-79.55` |

### 3.3 射频物理观测结论
1. **功率标度自洽**：单音原始实测 SSB NSD 中位 `-112.11 dBc/Hz`，经 1,000 音功率平分（理论 `+30.0 dB` + crest factor `1.876` 约 `+5.5 dB` 总计约 `+35.5 dB`，叠加宽带抖动分布后实测 `-79.52 dBc/Hz`，差值 `+32.6 dB`），完全符合物理线性规律且零削顶。
2. **CH2/CH3/CH5 `999-slot` 镜像与带边滚降**：单音镜像精确定位于 `2304 - f_BB`（即 `Fs_ADC/2 = 1536 MHz` 交织镜像），集中在 `ADC_T1`（CH2 `+6.18 dB`、CH3 `-8.83 dB`）与 `ADC_T2_S2`（CH5 `-23.45 dB`），经核对 `xrfdc_ap.c` 系 `t510_r4_8t8r_bringup.tcl` 在 `CURRENT_STATE=15` 完成后才切 `0x154` 2nd Nyquist 且未做 Gen3 `XRFDC_CALIB_MODE1` 校准冻结所致；但在 `comb_1000` 宽带激励下 CH2 中位性能（SNR `25.68 dB` / NSD `-80.56 dBc/Hz`）已与 CH0（`26.26 dB` / `-80.76 dBc/Hz`）基本一致。CH2–CH5 未命中槽位主要集中在低带边（`slot 0..10`，约 `1556 MHz`）及 `slot 756`（`2688 MHz = 7×384 MHz` 公用时钟杂散）。

---

## 4. 离线回归与待用户决策项

- **离线全量回归**：
  - `node --test "tests/*.test.mjs"`：`36/36 PASS`；
  - `python3 scripts/test_af_sync_multich.py`：`72/72 PASS`（`/home/dingjl/apertureforge/build/af-sync-multich-offline-02vascpi`）。
- **进入 Stage A3 正式 300 s / 1,800 s 长测前需用户拍板**：
  1. **长测授权**：T510 仅靠板载风扇、100GbE 光模块被动散热，60 s 实测 PL 结温达 `60.38 °C`、`VCCINT = 0.8251 V`（`af_sync_multich.py` 设 `85 °C / 0.80 V` 自动安全停机保护）。需用户明确授权后方可启动 **300 s** 及 **1,800 s**（`--gt-rx-lpm --slice-sec 5`）正式窗口；
  2. **外置整板输入功率量测**：任务书要求独立整板功率实测（SYSMON 不能替代）；请确认现场是否接功率计/记录电源读数，或登记为外置仪表缺项；
  3. **主机 XDMA 尾延迟余量**：当前 `poll_mode=0` 在 60 s 下 `max_read_dur_ms = 2.998 ms`（KU5P 缓冲 `4.49 ms`）；若希望 1,800 s 零概率触顶，可在用户 `sudo` 授权下启用 `xdma poll_mode=1`（或将 KU5P 缓冲扩容）。
