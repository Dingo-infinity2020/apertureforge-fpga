# A 恢复 · BUILD 核查报告（T510 R4 低功耗构建 `cx-t510-r4-lp-20261214-02`）

- **构建目录**：`/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02/`
- **工具与器件**：Vivado `v2025.1`（Build 6140274），`xczu47dr-ffve1156-2-i`
- **终态与耗时**：`T510_R4_CANDIDATE_READY`（`rc=0`，`write_bitstream` 0 Errors / 0 Warnings / 0 Critical Warnings，`write_hw_platform` 完成），总耗时 `6737 s`（约 `112.3 min`），完成时间 `2026-12-14 18:28:45 CST`
- **判定**：**PASS（离线构建与静态签核通过）**；**尚未上板实测**（上板前须完成 `LINK` 复核并由用户授权切换接线/加载位流）

## 1. 历史对比与完整输入追溯

- `-01`（`cx-t510-r4-lp-20261214-01`）因缺少 PS 配置 Tcl 在综合前退出；`-02` 已完整包含 PS 配置 Tcl 与 18 个 ROM 初始化文件。
- `-02` 原始 `source_snapshot.json` 仅列出 7 个文件；已于开跑后（`2026-12-14 17:38 CST`）对 `-02/source/` 树补全只读哈希清单 `reports/a-recovery-build-20261214-02-source-manifest.json`（共 `200` 个文件及 SHA-256）。**声明**：该清单为事后补充清单，不冒充开跑前冻结快照；若后续需严格复现，须基于独立冻结目录重建。

## 2. 生成物与版本标识区分

| 项目 | 数值 / 路径 | 说明 |
|---|---|---|
| 位流文件 | `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02/t510_r4.bit` | `28,929,161` bytes |
| `.bit` SHA-256 | `d51bf9bc904518d9f179c3a33678780194a60f6cf31c8e82bd213b98a5be6cce` | 实测校验 |
| 硬件平台 | `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02/t510_r4.xsa` | `794,355` bytes |
| `.xsa` SHA-256 | `ecaba1c2671a1546fb15b5cbcc7a664483197a6f15077bbdf72dc71e386ee827` | 实测校验 |
| `USR_ACCESS` | `0xAF510005` | 位流属性（`tcl/t510_r4_lp_build.tcl`） |
| AXI `VERSION` | `0xAF510004` | 寄存器读值（`rtl/t510_rfdc_r4_engine.sv:9`，引擎接口未改） |

## 3. 时序、DRC、CDC、未约束路径与黑盒核查

1. **时序（`reports/timing.rpt`）**：
   - `WNS = +0.000 ns`，`TNS = 0.000 ns`（`0 / 1,040,293` failing endpoints）
   - `WHS = +0.000 ns`，`THS = 0.000 ns`（`0 / 1,040,025` failing endpoints）
   - `WPWS = +0.454 ns`，`TPWS = 0.000 ns`（`0 / 234,287` failing endpoints）
   - 状态：`All user specified timing constraints are met.`；`unconstrained_internal_endpoints = 0`。
   - **未约束路径（Unconstrained Path Table）**：仅 2 组外部/异步引脚组 `(none) -> RFDAC0_CLK` 与 `(none) -> clk_pl_0`（无内部未约束端点）。
2. **DRC（`reports/drc.rpt`）**：
   - `0` Errors，`0` Critical Warnings；共 `1044` 条 Warning（`DPIP-2=111`、`DPOP-3=771`、`DPOP-4=160`、`REQP-1852=1` BUFGCE 级联、`RTSTAT-10=1` 无可布线负载）。
3. **CDC（`reports/cdc.rpt`）**：
   - `CDC-3=89`（Info）、`CDC-6=21`（Warning）、`CDC-9=5`（Info）、`CDC-15=188`（Warning，控制寄存器多路跨时钟 `Max Delay Datapath Only`）。
   - Critical 类共 35 条（与历史 `-06` 结构一致）：`CDC-10=14`（`epoch_m1_reg` 2-FF 前组合多路及 `cmac`/`rst_rf` 伪路径）、`CDC-11=17`（`mux_enable_tx_reg -> en_ch_m1_reg[0..7]` 电平使能及 `rst_rf`/`por_cnt_reg[14]`）、`CDC-13=4`（RFDC IP 内部 `adc{0..3}_cmn_control_ff_reg[12]`）。`epoch` 在配置期静态写入、`mux_enable_tx` 为电平控制信号，不构成动态亚稳态风险。
4. **资源与黑盒（`reports/utilization.rpt`）**：
   - `CLB LUTs = 200,607 / 425,280 (47.17%)`，`CLB Registers = 168,914 (19.86%)`，`Block RAM Tile = 824 (76.30%)`，`URAM = 0 (0.00%)`，`DSPs = 2,560 (59.93%)`。
   - `10. Black Boxes` 为空（`0` 个黑盒）。
5. **功耗估算（`reports/power.rpt`）**：
   - `Total On-Chip Power = 23.448 W`（`Dynamic = 21.896 W`、`Device Static = 1.552 W`），`Effective TJA = 1.0 C/W`，估算结温 `Tj = 47.6 C`（`Max Ambient = 77.4 C`，置信度 `Medium`）。注：仅为 Vivado 离线估算，不代表 72 W 整板实测功率裕量。

## 4. 原始证据索引

- `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02/build.log`
- `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02/reports/{timing,drc,cdc,power,utilization}.rpt`
- `reports/a-recovery-build-20261214-02-source-manifest.json`
