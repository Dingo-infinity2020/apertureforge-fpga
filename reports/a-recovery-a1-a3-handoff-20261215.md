# ApertureForge A1 物理 8T8R 离线实现与 A3 验收入口收口交接（2026-12-15）

- **时间**：2026-12-16 09:45 CST · Gemini · Ubuntu 81（`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`）
- **分支 / 基线**：`codex/linux-migration-20261209`，`HEAD = 2849cad`（未提交、未推送、未写 Flash/NVM）
- **实板/范围标注**：本轮严格区分证据层级：
  - **A1 T510 物理 8T8R**：**`SIM_PASS` + `OOC_SYNTH_PASS` + `TOP_SYNTH_PASS`**；Vivado 2025.1 完整构建 Stage 2（`opt_design + power_opt_design + place_design` 中检）已完成，Stage 3（`phys_opt_design + route_design + write_bitstream`，PID `981907`）正在 81 后台运行；**`ROUTED / BITSTREAM / BOARD` 待 Stage 3 完成后签核**。
  - **A3 验收入口与反例**：**`OFFLINE_PASS`**（`test_af_sync_multich.py` `18/18`、`test_dma_rx_offline.py` `PASS`、`af.py status` `HOST_IDLE` / `PREFLIGHT_ONLY` 零过期项、`node --test tests/*.test.mjs` `35/35`）。
  - **现场实板 8T8R 与 1,800 s 正式窗**：**`BLOCKED`（未执行）**，待 Stage 2–3 完成 `.bit`/`.xsa` 签核、物理 8 路 SMA 环回（`XS13–XS20 ↔ XS5–XS12`）与外置输入功率表就位后再按现场授权逐级放行。

---

## 1. A1 物理 8T8R 映射核对与存储方案权衡

### 1.1 T510 Rev 1.0 原理图第 8 页核对（8 DAC / 8 ADC / RFDC Tile-Slice / 时钟）

| 逻辑通道 | 物理 DAC 连接器 | RFDC DAC Tile / Slice / 引脚 | 物理 ADC 连接器 | RFDC ADC Tile / Slice / 引脚 | 环回接线 |
| :---: | :---: | --- | :---: | --- | :---: |
| Ch 0 | `XS13` (`DAC0`) | Tile 228 Slice 0 (`vout00`, `s00_axis`, `N2/N1`) | `XS5` (`ADC0`) | Tile 224 Slice 0 (`vin0_01`, `m00_axis`, `AK2/AK1`) | `XS13 ↔ XS5` |
| Ch 1 | `XS14` (`DAC1`) | Tile 228 Slice 2 (`vout02`, `s02_axis`, `L2/L1`) | `XS6` (`ADC1`) | Tile 224 Slice 2 (`vin0_23`, `m02_axis`, `AH2/AH1`) | `XS14 ↔ XS6` |
| Ch 2 | `XS15` (`DAC2`) | Tile 229 Slice 0 (`vout10`, `s10_axis`, `J2/J1`) | `XS7` (`ADC2`) | Tile 225 Slice 0 (`vin1_01`, `m10_axis`, `AF2/AF1`) | `XS15 ↔ XS7` |
| Ch 3 | `XS16` (`DAC3`) | Tile 229 Slice 2 (`vout12`, `s12_axis`, `G2/G1`) | `XS8` (`ADC3`) | Tile 225 Slice 2 (`vin1_23`, `m12_axis`, `AD2/AD1`) | `XS16 ↔ XS8` |
| Ch 4 | `XS17` (`DAC4`) | Tile 230 Slice 0 (`vout20`, `s20_axis`, `E2/E1`) | `XS9` (`ADC4`) | Tile 226 Slice 0 (`vin2_01`, `m20_axis`, `AB2/AB1`) | `XS17 ↔ XS9` |
| Ch 5 | `XS18` (`DAC5`) | Tile 230 Slice 2 (`vout22`, `s22_axis`, `C2/C1`) | `XS10` (`ADC5`) | Tile 226 Slice 2 (`vin2_23`, `m22_axis`, `Y2/Y1`) | `XS18 ↔ XS10` |
| Ch 6 | `XS19` (`DAC6`) | Tile 231 Slice 0 (`vout30`, `s30_axis`, `B4/A4`) | `XS11` (`ADC6`) | Tile 227 Slice 0 (`vin3_01`, `m30_axis`, `V2/V1`) | `XS19 ↔ XS11` |
| Ch 7 | `XS20` (`DAC7`) | Tile 231 Slice 2 (`vout32`, `s32_axis`, `B6/A6`) | `XS12` (`ADC7`) | Tile 227 Slice 2 (`vin3_23`, `m32_axis`, `T2/T1`) | `XS20 ↔ XS12` |

- **时钟分配**：`ADC_CLK_225`（`AB5/AB4`, `245.76 MHz`）→ ADC1 PLL（`3.072 GSPS`, `ADC1_Clock_Dist=2` 分发至 ADC0–3）；`DAC_CLK_230`（`J5/J4`, `245.76 MHz`）→ DAC2 PLL（`6.144 GSPS`, `DAC2_Clock_Dist=2` 分发至 DAC0–3，`DAC*_Clock_Source=6`）；`RF_SYSREF`（`N5/N4`）→ Tile 228。
- **保留已验证接收结构**：完整沿用 `cx-t510-r4-lp-20261214-02` 的 8 路 `BUFGCE` 软启（`CLOCK_DELAY_GROUP=grp_rf_clk` + `pblock_rf_bufgce`）+ 8 路 128-pt PFB + 1000-tone TDM DDC + 100G CMAC RS-FEC。

### 1.2 八路独立 DAC 波形存储 vs 共享存储评估

| 方案 | 单路容量 | BRAM36 占用（仅 DAC） | URAM288 占用 | 独立每路激励（防错线/串线） | 结论 |
| --- | :---: | :---: | :---: | :---: | --- |
| **独立 `xpm_memory_tdpram (ultra)`（采用）** | `64 KB`（`2048×256-bit`） | **`0`**（全片 BRAM 由 76.3% 降至 **70.37%**） | **`32 / 80 (40.00%)`** | **100% 独立**（每路独有频点/幅度/相位） | **首选并已顶层综合验证** |
| 独立 BRAM36 | `64 KB` | `128`（推高全片 BRAM 至 ~85.2%） | `0` | 独立 | 否决（加剧布线拥塞） |
| 共享波形表 | 共享 `64 KB` | `16` | `0` | 不可辨认每条物理线 | 否决（无法满足 A3 防错线/串线要求） |

### 1.3 新增 8T8R 源码、仿真与分段构建结果

- **新增独立文件（未修改既有 2T8R `t510_rfdc_r4_engine.sv` / `t510_board_r4_top.sv`）**：
  - `rtl/t510_rfdc_r4_8t8r_engine.sv`（`VERSION=0xAF51_0005`, `CAP_INFO=0x0808_0001`, 8 路独立 URAM 播放, `DAC_CTRL @ 0x34` 逐路使能与清零静默, `DAC_BANK @ 0x38` 分页读写, `CFG_WR_CNT @ 0x40`, `DAC_RD_IDX @ 0x44`, 带 `rf_rstn_axi` 保护与 W1C 超时的 2-FF toggle CDC）
  - `rtl/t510_rfdc_r4_8t8r_engine_wrap.v`、`rtl/t510_board_r4_8t8r_top.sv`、`constraints/t510_r4_8t8r_100g.xdc`、`tcl/t510_r4_8t8r_build.tcl`、`sim/tb_t510_8t8r.sv`
- **XSim 行为仿真（`SIM_PASS`）**：`/home/dingjl/apertureforge/build/af-t510-8t8r-sim-20261215-01/sim.log`（15 s，`T510_8T8R_SIM_PASS (0 errors)`），覆盖：8 路独立 URAM 写入/回读、旧 `0x20000` 别名、上电安全全零、逐路启用与 8 路同拍起播、每路可辨认激励（错线/同步偏移识别）、单路安全静默不干扰其余 7 路、`CFG_WR_CNT=8`、复位下 CDC 超时 `0xDEAD_C0DE` + W1C 恢复。
- **OOC 综合（`OOC_SYNTH_PASS`）**：`/home/dingjl/apertureforge/build/af-t510-8t8r-ooc-20261215-02`，实测 `32 URAM288 (40.00%)`、`60 BRAM36 (5.56%, 仅 ADC0/1, DAC 占 0 BRAM)`、`LUT 1252 (0.29%)`、`FF 3847 (0.45%)`，`384 MHz` 下 `WNS = +0.861 ns, WHS = +0.048 ns, WPWS = +0.602 ns`。
- **完整顶层分段构建（`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261215-03`）**：
  - **Stage 1 (`synth`) 已完成（`EXIT_CODE=0`，总耗时 `1170 s` = `19m 30s`，其中顶层 `synth_design` 耗时 `8m 07s`，对照旧 R4 -02 顶层 `8m 05s`）**：
    - 全片资源：`CLB LUTs 211,001/425,280 (49.61%)`、`CLB Registers 168,592/850,560 (19.82%)`、**`Block RAM Tile 760/1,080 (70.37%)`（低于旧 2T8R 的 `76.30%`）**、`URAM 32/80 (40.00%)`、`DSPs 2,560/4,272 (59.93%)`。
    - **分段中检早发现收益**：`synth_timing.rpt` 显示全部时钟域内时序均 MET（`RFDAC0_CLK +0.227 ns`, `clk_pl_0 +6.878 ns`, `board_sys_clk +18.591 ns`），唯一 2 条跨时钟违例（`WNS = -1.089 ns`）为 `u_req_we_axi_reg -> u_rd_wait_rf_reg[0..1]` 漏入 XDC `set_max_delay -datapath_only 4.000` 正则；已立即在 `constraints/t510_r4_8t8r_100g.xdc` 补齐并在 Stage 2 `link_design` 验证 0 警告解析，未浪费 40+ 分钟布局布线。
    - `post_synth.dcp` SHA-256：`7c238df111056a91c7c8079300ff00101e80fc3ddea8fc2f72a5058f20851963`。
  - **Stage 2 (`place` 中检，含 `POWER_OPT_DESIGN=true`) 已完成**：`link_design` `2m 52s`、`opt_design` `4m 43s`、`power_opt_design` `7m 50s`、`place_design` `28m 29s`（`0 Errors / 0 Critical Warnings`，对照旧基线 `opt 1m26s + power_opt 8m31s + place 24m32s = 34m29s`）；修复 TCL 对 Vivado 2025.1 `STATUS="Not started phys_opt_design"` 的误判后导出 `placed_timing.rpt` 与 `placed_congestion.rpt`：
    - **布局中检时序**：全部跨时钟 CDC 均 MET（`clk_pl_0 -> RFDAC0_CLK +0.737 ns`、`RFDAC0_CLK -> clk_pl_0 +0.104 ns`、`txoutclk_out[0] <-> RFDAC0_CLK +2.069/+2.152 ns`）；`RFDAC0_CLK` 域内 `WNS = -0.750 ns`（`TNS = -73.823 ns`），最差路径为 0 逻辑级数的 `g_rf_ch[2].dsp_rst_s1_reg -> dsp_rst_ch_reg_rep__3`（跨 `BUFGCE` 支路走线）；**拥塞 `0` 个高于 Level 5 窗口**。
    - `post_place.dcp` SHA-256：`2b54fde641e12f5d3b61f7c05e3e4a022d23639c29cce521dcf535c111c0ac0d`。
  - **Stage 3 (`route` + 闭环优化 + `write_bitstream` + 签核) 进行中**：PID `981907`（`09:44:29 CST` 直接从 `t510_board_r4_8t8r_top_placed.dcp` 续跑，`phys_opt_design` + `route_design` + 自动 post-route 闭环 + `write_bitstream` + 全套签核报告，预计约 45–50 分钟）。

---

## 2. A3 正式验收入口收口与离线反例（`OFFLINE_PASS`）

固定接收基线：**KU5P `0xAF000016`** + **同步读候选 E（`af_xdma_sync_read`）** + 严格 C 校验器（`af_a0_verify`），未切回旧 AIO。

- **新增受版本管理检查器**：`scripts/ku5p_vio_check.py`（默认期望 `USR_ACCESS = 0xaf000016`、`OUT:vio_cmd = 0x0618C00`，强制校验全部 11 项硬件计数 + 4-lane CMAC 对齐，提供 `validate_post_run_counters()` 校验 `fcs_and_udp_errors == 0`、`fec_uncorr == 0`、`seq_gap == 0` 与 `udp_rx_ok / bridge_in / bridge_out >= frames_good`）。
- **C 校验器收紧（`scripts/af_a0_verify.c`，已重编至维护目录 `af_a0_verify`）**：新增 `--expected-start-sample-idx`、`--expected-end-sample-idx`、`--max-duration-s`、`--min-rate-pps`、`--max-rate-pps`、`--expected-rf-signatures`（每路 `rf_ch:slot_idx:min_mag`，同时校验本路主峰 `>= min_mag` 且严格压过其它已注册通道槽位，直接拦截错线与共享复制波形），JSON 新增 `first_sample_idx`、`last_sample_idx`、`rf_stimulus_checked`、`rf_stimulus_failures`。
- **监督器与多路入口收紧（`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py`）**：
  - 透传全部 A3 窗边界/时长/速率/激励签名参数（不再硬编码 `--min-duration-s 0.0`）。
  - 预检与后检共用 `--expected-ku5p-usr-access`（默认 `0xaf000016`）与受版本管理的 `scripts/ku5p_vio_check.py`。
  - `read_ku5p_after()` 在检查器缺失、回读失败、固件 ID 不符、任一硬件计数缺失或计数不守恒时一律判定 **`FAIL`**（不再返回 `ok=True, ku5p=None`）。
  - 新增 `--physical-dac-banks`（默认 `2`，仅真 8T8R 实板设 `8`），保留 2T8R 历史失败窗与 `CH2–CH7` 逐级门禁状态不变。
- **1,800 s 正式窗存储与校验方案**：8 路 × 1,000 点 × 10 kHz × 1,800 s = `144,000,000` 帧（`18,000,000` 完整时刻，全量原始流 `1.157 TB`，而 81 磁盘当前约 `442 GiB` 可用）；正式窗沿用 `af_xdma_sync_read | af_a0_verify` 在线全流逐帧校验（零原始盘占用）+ 起/中/末抽样留档。
- **离线自测全部 `PASS`**：
  - `scripts/test_af_sync_multich.py`：**`18/18 PASS`**（证据：`/home/dingjl/apertureforge/build/af-sync-multich-offline-jxfo2pm_/summary.json`），覆盖：1/4/8 路顺序软启、SYSMON 过温停机、KU5P 复位失败零写 T510、停机异常/未回收子进程锁重开、`pthread_create` 失败不发 READY、**A3 8 路全门禁严格 PASS**，以及 **6 项 A3 反例**（错线交换 Ch0↔Ch1、起始 `sample_idx` 偏移至 7、超短高速回放、缺 KU5P 检查器、错固件 ID `0xaf000014`、缺 `bridge_in` 硬件计数）。
  - `scripts/test_dma_rx_offline.py`：**`PASS`**（C 校验器 8 路实测 `446,806 pps / 3,422.5 MB/s`，超目标 `>5×`）。
  - `python3 -B af.py status`：**`HOST_IDLE`、`PREFLIGHT_ONLY`、`blockers: []`**（已刷新 CH4/CH8 `replay --with-c`、`stop-test`、`guard-test 19/19`、`dma-test`）。
  - `node --test tests/*.test.mjs`：**`35/35 PASS`**。

---

## 3. 冻结文件与关键产物 SHA-256

| 文件 | SHA-256 |
| --- | --- |
| `rtl/t510_rfdc_r4_8t8r_engine.sv` | `ee241b19ba5e3370cf551216f0ba30f68484e042b7ef33b07e341e6755f817d5` |
| `rtl/t510_rfdc_r4_8t8r_engine_wrap.v` | `718daf1435a4615d23e278950bb78120b2e722456dd82790be61a82c043eaf42` |
| `rtl/t510_board_r4_8t8r_top.sv` | `34298f8ea62fe370b9fe9046a263a18452fed5218105374b856c6e055301e5af` |
| `constraints/t510_r4_8t8r_100g.xdc` | `5c8cf4e0eec9dabcc6274db54298bc656f6a4a01af5fc7bd3c3ab23979b66685` |
| `tcl/t510_r4_8t8r_build.tcl` | `9b2f67968d4e2ffffaa4d02816a51af1f499821044f907a33086c090661b73d7` |
| `build/af-t510-r4-8t8r-20261215-03/checkpoints/post_place.dcp` | `2b54fde641e12f5d3b61f7c05e3e4a022d23639c29cce521dcf535c111c0ac0d` |
| `sim/tb_t510_8t8r.sv` | `3a325c0275396b5642bc31bfec169e4a83fefad7810ce4785ef2b638cb881e76` |
| `scripts/ku5p_vio_check.py` | `717d24efb7f3a504a410702a03b44773f4a4df91bd87a55876430c8597cdfe3e` |
| `scripts/af_a0_verify.c` | `c343075de4b8c84d468d48648f976bd4c8fb8f34f0ef803acb556d5844023778` |
| `scripts/af_dma_supervisor.py` | `448d7319b301cc602666d3070fa07a43ecb3acf7c8362bab83641ab1977425d7` |
| `scripts/af_sync_multich.py` | `729b0e190e4d225e264951f34a9a79e976d051a0d16825ae1feba2009518c35d` |
| `scripts/test_af_sync_multich.py` | `852e7244bb2899b3391e60b4d6a328b17d736abbfccbe787b8598b5827e4c08c` |
| `build/.../af_a0_verify`（维护目录二进制） | `b615a8d14f91c89e4fbec1ec350738f019abd6c1ea349e614593e1f15269ed02` |
| `build/af-t510-r4-8t8r-20261215-03/checkpoints/post_synth.dcp` | `7c238df111056a91c7c8079300ff00101e80fc3ddea8fc2f72a5058f20851963` |

---

## 4. 现场阻塞与下一步放行条件

1. **等待 81 后台 Stage 2–3 完成并审核签核报告**：查看 `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261215-03/reports/place_gate_decision.json`、`routed_timing.rpt`、`routed_drc.rpt`、`routed_cdc.rpt`、`routed_power.rpt` 与 `artifact_sha256.txt`，确认正时序、0 DRC、0 未布线网与 `.bit`/`.xsa` 哈希。
2. **现场物理前置条件（当前未具备，故未上板）**：
   - T510 八路物理 SMA 环回连接齐备（`XS13–XS20 ↔ XS5–XS12`，配合适衰减）。
   - 外置整板输入电源电压/电流/功率记录就位（用于逐级启用时留存整板输入电压、电流、功率、SYSMON 温度与锁定/复位记录）。
   - 用户明确确认上述接线与 8T8R 实板联调放行后，按顺序执行：T510 → 网卡验证 → 接 KU5P（`0xAF000016`）→ 逐路启用（1→8 路，每路注入唯一可辨认频点）→ 真 8T8R 短窗与独立中窗 → 连续 `1,800 s` 正式窗（`144,000,000` 帧 / `18,000,000` 完整时刻零缺失 + 逐路射频响应 + 停机重开）。
3. **回退基线不变**：现网 T510 R4 LP（`cx-t510-r4-lp-20261214-02`）与 KU5P `0xAF000016` + 同步读候选 E 完好未改。正式 B 在 A 验收通过后接续。
