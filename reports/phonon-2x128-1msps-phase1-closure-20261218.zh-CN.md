# ApertureForge 方向 3（2 读出线 × 128 谐振器 @ 1.000 MS/s 声子读出与 KU5P 实时识别）Phase 1 离线闭环报告与 Phase 2 上板授权申请

- **日期**：2026-12-18
- **分支 / 工作树**：`feat/phonon-2x128-readout`（`/home/dingjl/apertureforge/workspaces/feat-phonon-2x128-1msps`，基于 Stage A 冻结基线 `a6a021b` / `a-8t8r-300s-pass-pause` 切出）
- **并行主线隔离状态**：`codex/linux-migration-20261209`（`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`）保持 `a6a021b` 未修改。
- **阶段结论**：Phase 1（1a/1b/1c 离线算法、T510 + KU5P 双片 RTL、端到端 2×128 @ 1.000 MS/s XSim 比特精确联合仿真、Vivado 2025.1 双片 OOC 综合与时序收敛）**全部通过**。当前已推进至**必须由用户授权的硬件/整片综合边界**（Phase 2）。

---

## 1. Phase 1 已交付架构与核心突破

### 1.1 系统链路（T510 ZU47DR → 100G ICD v1.2 `FAST_IQ` → FNIC-KU5P）

1. **T510 侧（`t510_phonon_2line_top`）**：
   - `rtl/t510_ddc_fast128.sv`：复用现有 1,024-bin `3.000 MSPS` 粗 PFB（8 bin/clk），每条射频读出线以 `128`-slot TDM NCO 混频 + `16`-bank 并行 32-tap 490 kHz Kaiser（$\beta=7.5$）抗混叠 FIR（2 clk/ch = 256/384 clk），支持 `1..128` 谐振器运行时可配，`dec_factor=3` 输出 `1.000 MS/s` `int32 I/Q`。
   - `rtl/t510_fast128_packer.sv`：`rf_clk (384 MHz) -> tx_clk (322.265625 MHz)` 异步 BRAM FIFO 打包器，`N_TIME_STEPS=4`（128 通道单包 `4,128 B`，打包延迟 `4 µs`，对任意 `n_tones ∈ 1..128` 零填充），严格对齐现有 ApertureForge ICD v1.2 `FAST_IQ` 256-bit 包头（`flags=0x0004`）。
   - `rtl/t510_phonon_2line_top.sv`：集成 2 条独立读出线（`STREAM_ID=0, CHAN_OFFSET=0` 与 `STREAM_ID=1, CHAN_OFFSET=128`）与包原子 2:1 轮询仲裁器；有效载荷带宽 `2 × 128 × 8 B × 1 MS/s = 2.048 GB/s`（约 `16.4 Gbps`，远低于 100G 链路容量）。

2. **KU5P 侧（`af_phonon_dual_stream_top`）**：
   - 端到端联调中发现关键架构瓶颈：单条 `250 MHz` TDM 流水线（`af_phonon_stream_top`）理论上限为 `250 MS/s`（含包头与 `S_PAY_WAIT` 气泡后实测上限约 `200 MS/s`），在 `2 × 128 = 256 MS/s` 满载时会产生约 20% 丢包。
   - 升级为 `rtl/af_phonon_dual_stream_top.sv`：双路并行 128 通道流水线（`af_phonon_proj_i32` + `af_phonon_fir_i32` + `af_phonon_trig_i32`，每路配 `256 × 257b` FWFT BRAM FIFO），在 `250 MHz` 下提供 **`500 MS/s`** 聚合吞吐（约 2× 余量），经无损 2:1 触发归并后汇入统一 256 通道跨线符合引擎 `af_phonon_coinc #(.N_CHANS(256))`，实时输出 `0xAF20` 分类事件（`SINGLE_EVENT` / `PHONON_BURST` / `FAST_GLITCH`）。
   - 支持在线 UDP 控制帧动态重配（`0xC001` 256 通道基线/切向投影/阈值校准、`0xC002` 16-tap 匹配滤波系数、`0xC003` 触发/死时间/符合窗口参数），并自动丢弃旧版 Stage A 包头。

---

## 2. 离线验证实测证据（全部 100% PASS）

### 2.1 Python 与 Vivado XSim 比特精确回归

| 测试项 | 命令 | 实测结果 |
| :--- | :--- | :--- |
| Python 物理/定点模型单测 | `python3 scripts/test_phonon_1msps_model.py` | **2/2 PASS**（0.33s） |
| KU5P 核心 XSim（2×8 & 2×128） | `python3 scripts/run_phonon_xsim.py` | **11/11 事件 100% 比特精确**，0 dropped，0 mismatch |
| KU5P 单流顶层 XSim（ICD v1.2） | `python3 scripts/run_phonon_stream_xsim.py` | **500 包 / 256,000 样本**，258 cfg writes，1 旧包拒收，**15/15 事件 100% 比特精确** |
| **T510 → KU5P 端到端 2×128 @ 1 MS/s XSim** | `python3 scripts/run_t510_ku5p_e2e_xsim.py` | **260 包（L0=130, L1=130）/ 133,120 样本**，`l0_drops=0, l1_drops=0, l0_sat=0, l1_sat=0, ku5p_bad=0, dropped=0`，**10/10 事件（1 单像元 + 8 跨线弹道声子爆发 + 1 1-µs 电尖峰）100% 比特精确** |

> 附注：联调期间捕获并修复了 Vivado 2025.1 XSim 对过程 `for` 循环内嵌非打包数组间接索引（`fir_coeff[bank_tap_idx[k]]`）误求值为 `fir_coeff[k]` 的工具缺陷，已改为 `generate` 块内 `assign bank_coeff[b] = fir_coeff[{fir_half, k_b}]`，同时消除了仿真与综合风险。

### 2.2 Vivado 2025.1 双片 Out-of-Context (OOC) 综合与时序实测

| 目标器件与顶层模块 | 时钟约束 | WNS / TNS（违例端点） | CLB LUT | CLB FF | RAMB36E2 | DSP48E2 | 产物目录 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **T510 ZU47DR**<br>`xczu47dr-ffve1156-2-i`<br>`t510_phonon_2line_top` | `rf_clk = 384.025 MHz`<br>`tx_clk = 322.269 MHz` | `rf_clk`: **+0.122 ns** / 0.000 ns (0/121,349)<br>`tx_clk`: **+0.663 ns** / 0.000 ns (0/3,089) | 29,520 / 425,280 (**6.94%**) | 9,861 / 850,560 (**1.16%**) | 18 / 1,080 (**1.67%**) | 88 / 4,272 (**2.06%**) | `/home/dingjl/apertureforge/build/ooc-t510-phonon-2line-20261218-01` |
| **FNIC-KU5P 双流**<br>`xcku5p-ffvb676-1-i`<br>`af_phonon_dual_stream_top` | `clk = 250.000 MHz` | `clk`: **+0.247 ns** / 0.000 ns (0/58,422) | 11,587 / 216,960 (**5.34%**) | 19,417 / 433,920 (**4.47%**) | 18 / 480 (**3.75%**) | 72 / 1,824 (**3.95%**) | `/home/dingjl/apertureforge/build/ooc-ku5p-phonon-dual-20261218-01` |

两颗 FPGA 的声子核心逻辑均仅占 **~4%–7% LUT 与 ~2%–4% DSP/BRAM**，并在目标全速时钟下一次实现正时序余量（0 Error，0 Critical Warning）。

---

## 3. Phase 2 实板验证计划（等待用户授权后执行）

### 3.1 低功耗 2T2R 实板热余量优势
与冻结基线（8T8R 全通道发射）不同，本方向只需要 **2 条 RF 读出线（2T2R）**，其余 6 路 DAC/ADC 保持关断，可大幅降低 T510 射频与数字功耗，天然避开当前 8T8R 满载的散热瓶颈。

### 3.2 建议的 Phase 2 分步推进方案
1. **Step 2.1（离线整片工程集成与位流构建）**：
   - T510：在 `feat/phonon-2x128-readout` 中构建独立的 2T2R 声子读出顶层（复用现有 2 路 RFDC + 粗 PFB + CMAC + XDMA，接入 `t510_phonon_2line_top`，不改动 Stage A 8T8R 位流与脚本）。
   - KU5P：将 `af_phonon_dual_stream_top` 接入现有 FNIC-KU5P 100G CMAC + XDMA 壳层（`0xAF20` 事件流上送 Host）。
   - 完成双片 Vivado 2025.1 整片综合、布局布线、时序签核与 `.bit` 生成。
2. **Step 2.2（实板 2T2R DAC→ADC 射频环回 + KU5P 实时声子事件验收）**：
   - 使用 `scripts/t510_safe_xsdb.py` 安全烧录 T510 / KU5P 位流（保留既有 JTAG 跨进程锁与安全停机机制）。
   - 阶梯规模验收：`2×16 → 2×64 → 2×128` 谐振器 @ `1.000 MS/s`，通过 T510 2 路 DAC 注入合成谐振器梳 + 单像元脉冲 + 跨线弹道声子爆发 + 1-µs 电尖峰，经实板 RF 环回→T510 实时 DDC→100G 光纤→KU5P 硬件实时识别，验收 Host 端收到的 `0xAF20` 事件准确率、零丢包率与热稳定性。

### 3.3 当前需要用户授权的事项
1. **授权 1（整片集成与位流编译）**：是否授权在 `feat/phonon-2x128-readout` 分支启动 T510（2T2R 声子版）与 KU5P（双流声子识别版）的整片顶层集成与 Vivado 2025.1 完整位流构建？（预计耗时 ~30–60 分钟，不触碰实板硬件，不改动 `codex/linux-migration-20261209`。）
2. **授权 2（实板烧录与 2T2R 环回实测）**：整片位流时序签核通过后，是否授权现场接入 2 路 DAC→ADC 射频环回并启动 T510 + KU5P 上板实测？（或先只做授权 1，等位流与 Codex/AGY 审阅通过后再安排上板。）
