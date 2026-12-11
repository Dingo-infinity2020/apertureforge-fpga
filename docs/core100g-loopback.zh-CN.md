# 单口 CMAC 内部回环准备

2026-12-09，Vivado 2025.1、`xcku5p-ffvb676-1-i`。在外部目录 `cx-core100g-example-20261209-01` 已成功生成 AMD CMAC 原生例程，使用 `CMACE4_X0Y0`、`X0Y12~X0Y15`、161.1328125 MHz、AXIS、RS-FEC 关闭。例程包含数据生成与检查，但外设引脚和运行控制需按 FNIC-KU5P 约束。生成例程不代表实板回环。

| 独立数据通路 | 本轮结果 |
|---|---|
| 测试帧发生器 | 按 512 bit AXIS 发送 9014 B 测试帧，使用本地管理 MAC 地址、测试 EtherType、逐帧序号和逐字数据。最后一拍 54 个有效字节。CMAC 负责 FCS。 |
| 不可停顿 RX 校验 | 逐有效字节、长度、`tkeep` 和 CMAC 错误标志校验，记录完成帧和错误帧。序号从零开始，丢包后会持续报告失配，方便发现数据不连续。 |
| 2025.1 独立仿真 | `cx-core100g-stream-sim-20261209-02` 收发 8 帧／1128 字，TX 反压期间保持数据，检出数据翻转、缺少有效字节和 CMAC 错误标志 3 类注入。尾拍填充位翻转被正确忽略。SIM01 的预期掩码误写为 22 B，已在新目录以正确的 54 B 重测。 |
| 2025.1 独立综合 | `cx-core100g-stream-ooc-20261209-01`，3.103 ns 时钟约束。TX 161 LUT／41 FF，WNS +1.822 ns。RX 319 LUT／73 FF，WNS +0.744 ns。两者内部无时钟和未约束端点均为 0。此处为 SYNTH 估计，未做组合布局布线。 |

仿真源快照 SHA-256 `09adfea1bc237a33845a85ccf9f2b285f85cf5f56d2f976de6da60b37001a133`，综合源快照 `8d425d1171bd79d7a5314ef3d729e95fb8ef111b0670729138e2af9eb1a4702f`。Ubuntu 原始构建根目录为 `/home/dingjl/apertureforge/build`。综合入口为 `vivado-2025.1 -mode batch -source <build>/core100g_test_stream_ooc.tcl -tclargs af_core100g_test_tx|af_core100g_test_rx`，入口与冻结 RTL 分别在构建根和 `source/rtl`。

板级步骤先验证参考窗口与 GT PLL，再记录 GT reset-done 和 CMAC 对齐，最后发送有限批次并核对 TX/RX 数量和内容。需要根据选定回环方式核对接收时钟条件与复位控制。25.78125 Gb/s 的近端 PMA 回环须考虑 UG578 对 ≥25 Gb/s 规定的 GTRXRESET → LOOPBACK → RXPMRESET 顺序。原生例程可设置 `gt_loopback_in`，仍须确保实际实现能满足该复位顺序。测试帧工具当前直连验证属于 SIM，未覆盖 GT 或 Ethernet 介质，正常外部链路须另验。[AMD PG203 端口](https://docs.amd.com/r/en-US/pg203-cmac-usplus/CORE-XCI-Top-Level-Port-List) · [AMD UG578 回环](https://docs.amd.com/api/khub/documents/BY7rRWkUQliMvNvosLhSZA/content#page=83)

## 2026-12-09 实板结果：QSFP0 GT PLL、复位与内部回环通过（AF000005）

- **前置复核**：在 `cx-board-clock-config-repeat-20261209-02` 只读复核 `AF000004`，30 窗稳态 CLK0 计数 `1007080–1007081`（`CLK0_NOMINAL_RATIO_PASS`），确认 Si5338 RAM 配置保持有效，未重刷时钟芯片。
- **板级候选实现（ROUTED）**：新增 `rtl/af_board_cmac_loopback.sv`、`constraints/af_board_cmac_loopback.xdc`、`tcl/board_cmac_loopback_build.tcl` 与 `tcl/board_cmac_loopback_finalize.tcl`。最终候选 `cx-core100g-loopback-20261209-03`（由 `-02` 已布线 DCP 补齐 `live_tx_reg_reg[*]` 单比特同步器约束后只读派生，保留 `-01`、`-02` XDC 失败历史不覆盖）通过全部关口：
  - 资源：4156 LUT、7254 FF、0 BRAM/URAM/DSP、1 `CMACE4`、4 `GTYE4_CHANNEL`、1 `GTYE4_COMMON`、0 黑盒、19 个固定引脚（`SYS_CLK=AB21`、`gt_ref_clk_p/n=K7/K6`、Bank 227 四路 GT）。
  - 时序与 DRC：WNS **+0.069 ns**、WHS **+0.021 ns**、WPWS **+0.003 ns**，严重 DRC 0。
  - BIT SHA-256：`c9b97d9d38c32377c4b74c2ebb139fa0bcfa084ca4e6d5b109ac08eaafd2e227`；LTX SHA-256：`ce0199a827e23f0b4a71a3101b5ab36ab755bfb4dd65f84882a0e23324f54eaa`。
- **实板测试（BOARD PASS）**：`cx-core100g-loopback-board-20261209-01` 单次下载 `AF000005` 至易失 SRAM（未写 Flash，未动 Si5338，`UNUSEDPIN=Pullnone` 保持板载时钟）：
  - **正常无缆模式（`3'b000`）**：`gt_powergood=0xf`、`usr_tx_rst=0`、`usr_rx_rst=0`；100 ms 窗口实测 `gt_ref_clk_out` 计数 `16113284`（约 161.13284 MHz）、`txusrclk2` 计数 `32226568`（约 322.26568 MHz）；无缆下 `aligned=0`、`lf=1` 符合预期。
  - **近端 PCS 回环（`3'b001`）**：`aligned=1`、`rx_status=1`、`block_lock=0xfffff`（20 通道全锁）；发送 **4096 帧 × 9014 B** 测试帧，逐字节校验 `tx_pkt=4096`、`rx_pkt=4096`、`rx_err=0`、`cmac_tx_good=4096`、`cmac_rx_good=4096`、`bad_fcs=0`。
  - **近端 PMA 回环（`3'b010`，25.78125 Gb/s 串行）**：按 UG578 顺序执行 `sys_reset` + `gt_reset_rx` 复位切换，`txusr`/`rxusr` 均锁定在 `32226566–32226567`，`aligned=1`、`rx_status=1`、`block_lock=0xfffff`；发送 **4096 帧 × 9014 B** 测试帧，`tx_pkt=4096`、`rx_pkt=4096`、`rx_err=0`、`cmac_tx_good=4096`、`cmac_rx_good=4096`、`bad_fcs=0`。
- **机器证据与边界**：紧凑摘要见[机器证据](../reports/board-cmac-loopback-20261209.json)（由 `scripts/collect-board-cmac-loopback.py` 只读生成）。本轮证明 GT PLL、复位、CMAC 对齐与内部 PCS/PMA 回环收发；**不含**外部光/铜缆对端链路、RS-FEC 互通、时钟抖动测量、Core 2 连续 60 秒 UDP 满口压测及 KIDs 科学引擎。
