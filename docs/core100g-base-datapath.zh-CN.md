# Core 1 + Core 2：100GbE RS-FEC 与可复用满速 IPv4/UDP 通用底座（AF000006）

更新于 2026-12-09。本阶段在 FNIC-KU5P（`xcku5p-ffvb676-1-i`）上完成了 **Core 1（CMAC + 运行时可切换 RS-FEC）** 与 **Core 2（322.265625 MHz × 512 bit 可复用 IPv4/UDP 收发数据面 + 32 KB 原子包缓存 + 硬件精确计时压测/回显引擎）** 的独立仿真（`SIM`）、器件级布局布线（`ROUTED`）和实板 60 秒满速连续验证（`BOARD`）。

## 1. 架构与接口摘要

| 模块 | 文件 | 时钟域 | 关键能力 |
|---|---|---|---|
| CMAC + RS-FEC 核 | `af_cmac_rsfec` (`CMACE4_X0Y0`, GT `X0Y12~X0Y15`) | `txusrclk2` / `rxusrclk2` (322.265625 MHz) | `INCLUDE_RS_FEC=1`，支持通过 VIO 运行时切换 RS-FEC 开/关（按 UG578 ≥25 Gb/s 复位序列重建链路） |
| 不可停顿 UDP/IPv4 接收解析 | `rtl/af_core100g_udp_rx.sv` | `txusrclk2` | 512 bit @ 322.266 MHz 不可停顿解包，支持 Ethernet II + IPv4（IHL=5、实时校验和）+ UDP，2 级头流水线 + 42 字节剥离 + 净荷精确截断 + 5 类独立错误计数 |
| 32 KB 原子包级 FIFO | `rtl/af_core100g_rx_fifo.sv` | `txusrclk2` | 512 × 593 bit（8 RAMB36 + 1 RAMB18），包级原子提交（好包 `tlast` 提交，溢出或错误帧自动回滚），2 级 FWFT 输出，实时/峰值水位与溢出丢包计数 |
| 满速 UDP/IPv4 组帧发送 | `rtl/af_core100g_udp_tx.sv` | `txusrclk2` | 512 bit @ 322.266 MHz 零气泡 42 字节移位组帧，预计算 `csum_base_q` + 实时 IPv4 校验和，纯线移位 `carry_keep`（无 popcount 组合路径），短帧自动补齐至 60 B |
| 2 级 AXI-Stream Skid Buffer | `rtl/af_board_core100g_base.sv` | `txusrclk2` | 置于 `u_udp_tx` 与 CMAC TX 之间，彻底切断 `CMACE4.tx_axis_tready` 至 `u_udp_tx` / `u_rx_fifo` 的组合反压路径 |
| Core 2 计时压测与校验器 | `rtl/af_core100g_udp_bench.sv` | `txusrclk2` | 48 bit 硬件周期计时（支持 60.0 s / 1.0 s 精确门控）、64 bit 单调序号与逐字节净荷校验，支持 Bench 模式与外部联测 Echo 模式切换 |

- **默认网络标识（板载测试配置）**：MAC `02:AF:00:00:00:06`，IP `10.100.0.6`，UDP 端口 `40001`，`STREAM_ID = 0xAF06`。
- **VIO 命令字 (`vio_cmd[15:0]`)**：`[0]` `sys_reset`、`[1..4]` GT/Core TX/RX 复位、`[7:5]` `gt_loopback_mode`（`000` Normal/外部，`001` NE-PCS，`010` NE-PMA）、`[8]` `dp_reset`、`[9]` `gen_enable`、`[10]` `rsfec_enable`、`[11]` `echo_mode`、`[13:12]` `run_profile`（`00` 60s MTU9000，`01` 1s MTU9000，`10` 1s MTU1500，`11` 1s 64B）、`[14]` `rx_filter_disable`。

## 2. 分层验证结论（SIM / ROUTED / BOARD / NOT RUN）

### SIM（PASS）
- 构建目录：`/home/dingjl/apertureforge/build/cx-core2-udp-sim-20261209-09`
- 仿真平台：`sim/tb_af_core100g_udp_datapath.sv`（Vivado 2025.1 `xsim`）
- 覆盖项：MTU 9000 限速反压（16 × 8972 B，`fifo_peak=141`）、全部 9 档边界长度（`16, 18, 22, 23, 63, 64, 65, 1472, 8972` B）、全部 5 类错误注入（`INJ_CSUM`、`INJ_PROTO`、`INJ_FILTER`、`INJ_TUSER`、`INJ_PAYLOAD`）以及有界 FIFO 溢出自动回滚恢复（`chk_pkts=6, drop_ovf=4, seq_err=1, pay_err=0, peak=509`），最终打印 `ALL_CORE2_UDP_DATAPATH_SIM_PASS`。

### ROUTED（PASS）
- 构建目录：`/home/dingjl/apertureforge/build/cx-core100g-base-20261209-07`（已冻结 `source_snapshot.json`）
- 固件标识：`USR_ACCESS = 0xAF000006`，`UNUSEDPIN = Pullnone`，无黑盒，严重 DRC（Error / Critical Warning）为 `0`。
- 时序收敛（322.265625 MHz 全速数据面）：**WNS = `+0.064 ns`**（TNS `0.000 ns`，0 / 34,213 违例）、**WHS = `+0.012 ns`**（THS `0.000 ns`）、**WPWS = `+0.003 ns`**。
- KU5P 资源占用（为主线 KIDs DSP 预留 >96% 逻辑与 100% DSP/URAM）：
  - **CLB LUTs**：`7,248 / 216,960`（**3.34%**）
  - **CLB Registers**：`16,202 / 433,920`（**3.73%**）
  - **Block RAM Tile**：`8.5 / 480`（**1.77%**）
  - **URAM**：`0 / 64`（**0.00%**），**DSPs**：`0 / 1,824`（**0.00%**）

### BOARD（PASS — 近端 PMA 回环，含 60 秒连续压测）
- 构建目录：`/home/dingjl/apertureforge/build/cx-core100g-base-board-20261209-05`
- 机器证据：`reports/board-core100g-base-20261209.json`（状态 `BOARD_CORE2_UDP_60S_PMA_PASS`）
- 下载方式：易失 SRAM 下载（未写 Flash、未改 Si5338 NVM），保持板载 Si5338 第 4 组 RAM（`refclk ≈ 161.1327 MHz`、`txusr/rxusr ≈ 322.2654 MHz`）。

| 实板测试档位 | RS-FEC | 时长 | 收/发包数（零丢包） | UDP 净荷吞吐 | 以太网线速 | 包率 | FIFO 峰值 | 错误/坏FCS/未纠CW |
|---|---|---|---|---|---|---|---|---|
| MTU 9000 (8972 B) | OFF | 1.000 s | `1,370,314` / `1,370,314` | **98.356 Gb/s** | 99.079 Gb/s | 1.3703 Mpps | 141 words | 0 / 0 / 0 |
| MTU 9000 (8972 B) | ON (`am=0xf`) | 1.000 s | `1,370,314` / `1,370,314` | **98.356 Gb/s** | 99.079 Gb/s | 1.3703 Mpps | 141 words | 0 / 0 / 0 |
| MTU 1500 (1472 B) | ON (`am=0xf`) | 1.000 s | `7,706,537` / `7,706,537` | **90.752 Gb/s** | 94.821 Gb/s | 7.7065 Mpps | 23 words | 0 / 0 / 0 |
| 64 B 最小帧 (18 B) | ON (`am=0xf`) | 1.000 s | `99,206,375` / `99,206,375` | 14.286 Gb/s | 66.667 Gb/s | **99.2064 Mpps** | 1 word | 0 / 0 / 0 |
| **MTU 9000 连续压测** | **ON (`am=0xf`)** | **60.000 s** | **`82,218,812` / `82,218,812`** | **98.356 Gb/s** | **99.079 Gb/s** | **1.3703 Mpps** | **141 words** | **0 / 0 / 0** |

> 60 秒连续压测累计完成 **737,667,181,264 字节（737.67 GB）** 有效 UDP 净荷收发与逐字节校验，全程零丢包、零净荷错、零序号错、零坏 FCS、零 RS-FEC 未纠码字。

### NOT RUN（待外部 NIC 配置后执行）
- **外部 100GbE 实链路对齐与主机 ↔ FPGA 双向收发**：测试结束后板卡已保持在 Normal 外部模式（`RS-FEC ON`）。实测 `post_normal_rsfec_ready` 采样显示 `rxusr=32226591`（与本地 `txusr=32226538` 存在 +1.6 ppm 频偏），说明 **KU5P 靠上 QSFP 笼子极可能对应 QSFP0（Bank 227）且 CDR 已检测到对端 ConnectX-5 信号**；但 Ubuntu 81 侧 `ens9f0np0` 当前处于 `Auto-negotiation: on`，因此尚未对齐（`Link detected: no (Autoneg, No partner detected)`）。需由具备 `sudo` 权限的用户在 Ubuntu 81 关闭 `ens9f0np0` 自协商并强制 `100000Mb/s + RS-FEC + MTU 9000` 后，直接验证外部链路与主从收发。

## 3. 复现入口

```bash
# 仅在 Ubuntu 81 上执行
WS=/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01
# 1) 实板回环与 60s 压测（新建外部目录）
"$WS/scripts/run-board-core100g-base.sh" \
  /home/dingjl/apertureforge/build/cx-core100g-base-board-YYYYMMDD-NN \
  /home/dingjl/apertureforge/build/cx-core100g-base-20261209-07/af_board_core100g_base.bit \
  /home/dingjl/apertureforge/build/cx-core100g-base-20261209-07/af_board_core100g_base.ltx 3133

# 2) 生成机器证据摘要
python3 "$WS/scripts/collect-board-core100g-base.py" \
  /home/dingjl/apertureforge/build/cx-core2-udp-sim-20261209-09 \
  /home/dingjl/apertureforge/build/cx-core100g-base-20261209-07 \
  /home/dingjl/apertureforge/build/cx-core100g-base-board-20261209-05 \
  "$WS/reports/board-core100g-base-20261209.json"
```
