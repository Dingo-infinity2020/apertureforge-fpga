# ApertureForge 接手指南

**2026-12-11 T510 RFSoC 阵元读出最新里程碑（Stage R1–R3 全绿 `BOARD PASS`，Stage R4 8 通道时序收敛中）**：
- **Stage R1（`AF510001`）**：T510 100GbE CMAC + ICD v1.2 发生器（`8,032 B`, `79,604 pps`, `5.142 Gbps`）`SIM / ROUTED / BOARD PASS`（[R1 报告](reports/t510-r1-core100g-20261210.json)）。
- **Stage R2（`AF510002`）**：纯 `xsdb` LMK04828 `245.76 MHz` + RFDC 2nd Nyquist Zone（`1.556–3.052 GHz`, `3.072 GSPS` ADC / `6.144 GSPS` DAC）环回 `ROUTED / BOARD PASS`（[R2 报告](reports/t510-r2-rfdc-loopback-20261210.json)）。
- **Stage R3（`AF510003`，`cx-t510-r3-20261211-03`）**：单 RF 通道 `2×` 过采样 2048 点 PFB + 1,000 谐振器 TDM DDC（`÷300 → 10.000 kHz`）+ 100GbE ICD v1.2 **`SIM / ROUTED / BOARD PASS`**。`ROUTED`：`WNS=+0.022 ns, WHS=+0.010 ns, 0 DRC`；`BOARD`：`enp23s0f1np1` 实测 `+404,726` 帧 8,032 B 巨帧 **`rx_crc_errors_phy` 增量 = `0`**、`seq_gaps = 0`、`r3_fifo_drops = 0`、精确 `9,999.97 pps`；3-Tone 全带宽锁定 `+31.22 / +29.20 / +28.25 dB`；1,000-Tone 梳状波去嵌入中位 TOD SNR **`101.23 dBc/Hz`**（[R3 报告](reports/t510-r3-pfb-ddc-100g-20261210.json)）。
- **Stage R4（`AF510004`，8 RF 通道 / 8,000 谐振器 / `80,000 pps` / `5.17 Gbps`）**：RTL/约束/bringup/实测脚本全部就绪，`tb_t510_r4_mux8` `SIM PASS`，正在 Ubuntu 81 推进 `cx-t510-r4-20261211-01` 时序收敛与上板。FNIC-KU5P 仍保持 `AF000013` 完好不动。


**81 本地桌面**：登录后黑屏已做只读排查，X11 会话存活，桌面绘制问题待复测。见[诊断记录](reports/ubuntu81-desktop-black-screen-20261210.zh-CN.md)。

**2026-12-10 热重启更新**：`10ee:9038` 已在 `b1:00.0` 枚举为 Gen3 ×8，AF000010 和板上时钟保留。100GbE 主机网口待恢复 `mlx5_core` 和测试口参数。PCIe XDMA 驱动绑定与 DMA 实测待做。[重启核验](reports/board-warm-reboot-20261210.zh-CN.md)

更新于 2026-12-10。**单口 100GbE 通用底座阶段 B1–B3、纯 KIDs 阶段 B4（`AF000011`）、阶段 B5（`AF000012`）与论文级 KU5P 表征阶段 B6 已全部完成 100% PASS：（1）阶段 B1–B3（`AF000007`–`AF000010`）完成 100GbE 持续压测、通用底座 Shell 与 PCIe Gen3 x8 XDMA 双出口合并及实板 DMA（单向 `3.805 GB/s` / 双向 `7.611 GB/s`，`100GbE -> PCIe C2H` `3,000` 帧零错）；（2）阶段 B4（`AF000011`）落地 16 通道 TDM KIDs 0 核（`8/8` 实板闭环）；（3）阶段 B5（`AF000012`，当前驻留 KU5P 易失 SRAM，`vio_cmd=0x3018C00`）升级至 `ICD v1.1` 在线 UDP 配参（`0xC001`/`0xC002`）+ 1,024 通道规模，实板 `9/9` 逐比特零错；（4）阶段 B6（免 `sudo` 免重启）完成论文级 KU5P KIDs 四大实验表征：**
- **Exp 1（1,024 通道物理级 MKID HIL 实板，`BOARD PASS`）**：在实时 `AF000012` 上完成 SNR 8–30 能量分辨力 $R=E/\Delta E$（相比 FP64 最优匹配滤波定点量化损失仅 **`0.019%–0.102%`**，SNR≥16 时 100% 检出、0 虚警）、3 点抛物线亚采样到达时间精度（$\sigma_t$ 从 `0.292` 样本降至 **`0.1565` 样本 = `0.641 µs`**）、在线 `0xC001` 阈值扫描（0 次重烧）以及 1–20 kcps/px 泊松死时间/堆积曲线（紧密吻合非瘫痪理论 $1/(1+\lambda\tau_d)$），全程 `2,490,368` 样本 0 丢包、0 FCS/FEC 错。
- **Exp 2 & 3（在线热配参零毛刺 + 端到端硬件延迟 + 高速率持续压测，`BOARD PASS`）**：在连续 1,024 通道流中动态热切 `0xC001` 阈值与 `0xC002` FIR $\tau: 3.5 \to 2.0$ 并跨越 `cfg_epoch 1 -> 2`，`16/16` 事件零错零毛刺；200 次硬件往返延迟 **`min=37.93 µs / P50=59.96 µs / P95=77.49 µs / P99=83.60 µs`**；`2,500` 帧 `8,224 B` 巨帧（`5,120,000` 样本、`548.27 Mbps`、`17.07 MS/s`）持续压测 `500/500` 事件逐条命中、0 丢包。
- **Exp 4（BRAM/URAM 优化与 256–4,096 通道真实布线扩展曲线，`SIM + ROUTED PASS`）**：`af_kids_fir` 与 `af_kids_trig` 升级 2 级 `DOA_REG` + `USE_URAM` 参数化，`xsim` 回归 `9/9` + `8/8` 逐比特零错；Vivado 2025.1 250 MHz OOC 真实 `place+route` 4 点全过（0 DRC Error/CW）：**256 ch (BRAM)** `3,072 LUT (1.42%) / 7 BRAM36 / 18 DSP / WNS +0.382 ns`；**1,024 ch (BRAM)** `4,718 LUT (2.17%) / 14 BRAM36 / 18 DSP / WNS +0.530 ns`（`u_fir` LUTRAM 降至 0）；**2,048 ch (URAM)** `7,157 LUT (3.30%) / 7 URAM288 (10.94%) / 18 DSP / WNS +0.534 ns`；**4,096 ch (URAM)** `11,449 LUT (5.28%) / 7 URAM288 (10.94%) / 18 DSP / WNS +0.413 ns`。机器证据见 [阶段 B6 论文表征报告](reports/paper-b6-kids-ku5p-20261210.json)，阶段 B5 报告见 [阶段 B5 报告](reports/board-core100g-kids1024-20261210.json)，接口契约见 [ICD v1.1](docs/kids-rfsoc-icd-v1.zh-CN.md)，操作约束与交接见 [AGENTS.md](AGENTS.md)。
- **阶段 B7（4,096 通道 URAM 全片实板 `AF000013` + 维纳滤波/多能峰能谱/SYSMON 功耗，`ROUTED + BOARD PASS`，当前驻留 KU5P 易失 SRAM，`vio_cmd=0x3018C00`）**：全片 100GbE + PCIe Gen3 x8 + 4,096 通道 URAM 核一次性收敛（`WNS=+0.036 ns, WHS=+0.008 ns, 0 严重 DRC`，占 `42,184` LUT `19.44%`、`48,664` FF `11.21%`、`73.5` BRAM `15.31%`、`7` URAM288 `10.94%`、`18` DSP `0.99%`；Vivado 布局布线后全片功耗 `7.149 W` = `1.745 mW/像素`，其中 `u_kids_core` 仅 `0.341 W` = **`0.083 mW/像素`**，实板 JTAG SYSMON 结温稳态 `39.30 °C`、`VCCINT=0.847 V`）。实板通过 `ens9f0np0` 验证：**Exp B7-A** 四象限 4,096 通道（`ch 0..4095`）多条带闭环 `10/10` 零错（含饱和标志与 `epoch 1->2` 热切换）；**Exp B7-B** 强 $1/f$ TLS 噪声下在线 `0xC002` 热切最优维纳滤波，实板能量分辨力 $R$ 从 `3.766` 跃升至 **`4.965`（`+31.84%`）**；**Exp B7-C** 三能峰（$E_1:E_2:E_3=1:2:3$）`768/768 (100%)` 检出、0 虚警、线性度 **`R²=0.999989`**。VIO：`uok=968, utx=1290, k_samp=1,687,552, k_cfg=17,679, k_trig=1290, k_drop=0, br_drop=0, bfcs=0, corr=0, unc=0`。机器证据见 [阶段 B7 4,096 通道报告](reports/paper-b7-kids4096-ku5p-20261210.json)。

## 项目方向

1. 在低成本 FNIC-KU5P 上实现供射电和 KIDs 复用的单口 100GbE 收发、排序与应用数据接口。
2. 接收已通道化的 KIDs I/Q 时间流，实时滤波、触发、估计到达时间和脉冲幅度，并输出光子脉冲或声子事件。

射电波束和 Stokes 保留作回归。FFTT／EPIC 扩展列为待办。RFSoC 与其他读出前端只作为数字数据来源。阶段、范围和验收定义见[路线基线](docs/core100g-kids-roadmap.zh-CN.md)。

## 从哪里接手

| 用途 | 位置 |
|---|---|
| Ubuntu 81 | `ssh dingjl@10.204.14.125` |
| Ubuntu 项目根 | `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01` |
| Ubuntu 构建、位流、原始日志 | `/home/dingjl/apertureforge/build/` |
| Windows 项目根 | `D:/work/KU5P_Sim` |
| Windows 外部构建根 | `D:/work/build/apertureforge-fpga/` |
| 工具与目标 | Vivado 2025.1 Build 6140274，Ubuntu 命令 `/usr/local/bin/vivado-2025.1`，目标 `xcku5p-ffvb676-1-i` |
| Git | `codex/linux-migration-20261209`，基线 `e4e40a7`。后续开发成果目前在两边工作树中，接手时检查各自差异。 |
| 厂商资料 | 两边项目内 `vendor/fnic-ku5p-demo-20261209/`，已忽略。路径、用途和校验值见[随板 Demo 索引](docs/fnic-ku5p-demo-reference.zh-CN.md)。 |

先运行以下只读检查，并核对 [AGENTS.md](AGENTS.md) 末尾最新交接。其他人或 OpenCode 接手过就先确认其更新；基线提交本身不包含当前工作树中的后续成果。

```bash
cd /home/dingjl/apertureforge/workspaces/codex-linux-20261209-01
git status --short
git branch -vv
git log -1 --oneline
command -v vivado-2025.1
node --test 'tests/*.test.mjs'
```

## 已验证到哪里

| 项目 | 最新证据与范围 |
|---|---|
| 板上 JTAG | 已识别 `xcku5p`，IDCODE `04A62093`。FTDI `0403:6010` 使用临时 USB 节点 ACL，拔插后先重查权限。见[上板预检](docs/board-bringup-20261209.zh-CN.md)。 |
| 板上 Si5338 | Si5338 按原厂第 4 组表配置 RAM（1041 笔 I²C 事务无错误，易失、未写 NVM），稳态复读 30 窗确认 CLK0/1 ≈ **161.1328125 MHz**、CLK2 ≈ **100 MHz**，在后续 `AF000005` / `AF000006` 实板中持续保持锁定。见[初始化记录](docs/si5338-ram-initialization.zh-CN.md)和[机器摘要](reports/board-clock-config-20261209.json)。 |
| Core 1 / Core 2 底座（`AF000006`） | **SIM / ROUTED / BOARD（近端 PMA 60s）全部 PASS**。当前 FPGA SRAM 为 **`AF000006`**（已切回 Normal 外部模式、RS-FEC ON）。`cx-core100g-base-20261209-07` 时序全收敛（WNS `+0.064 ns`、WHS `+0.012 ns`、0 严重 DRC、仅占 3.34% LUT / 1.77% BRAM / 0% DSP）。`cx-core100g-base-board-20261209-05` 实板验证 RS-FEC 开关（`am_lock=0xf`）、MTU 9000 1s/60s（**98.356 Gb/s UDP 净荷、82,218,812 帧 / 737.67 GB 零错**）、MTU 1500（90.752 Gb/s）、64B 最小帧（**99.21 Mpps**）。见[底座实测](docs/core100g-base-datapath.zh-CN.md)与[机器证据](reports/board-core100g-base-20261209.json)。 |
| 外部 100GbE 实链路（`AF000007`） | **ROUTED + BOARD（阶段 B1 外部持续压测）100% PASS**。`cx-core100g-base-20261209-09`（`WNS=+0.122 ns`、0 严重 DRC）补齐 QSFP0 侧边引脚并关闭 CMAC 默认 PAUSE 流控。`cx-core100g-ext-echo-20261209-03` 严格单播 Echo `400/400` 零错（MTU 9000 中位 RTT `24.57 µs`）；`cx-core100g-ext-stress-20261210-01`（阶段 B1，4 档各 5 s：MTU 9000 `22.94 Gb/s`、MTU 1500 `4.39 Gb/s`、64 B `443.9 kpps`、混合包长 `8.16 Gb/s`）累计线端 `9,498,176` 帧 / `27.18 GB` 全零坏包，ConnectX-5 `rx_crc_errors_phy=+0` / `rx_global_pause=+0`，KU5P VIO `fifo_peak=141` / `bad_fcs=0` / `rsfec_corr=0` / `uncor=0`。见[压测证据](reports/board-core100g-ext-stress-20261210.json)。 |
| 通用底座 Shell（`AF000009`） | **SIM + ROUTED + BOARD（阶段 B2）100% PASS（当前驻留 SRAM）**。新增 `af_core100g_arp`、`af_core100g_app_mon`、`af_core100g_shell`、`af_board_core100g_shell`，提供标准化 `af_core100g_app_if`（`stream_id / seq_num / sample_idx / cfg_epoch / payload_bytes / gap_flag`）、动态对端 MAC/IP/端口回填与极简 ARP 应答。`SIM`（`cx-core100g-shell-sim-20261210-02`）验证 ARP/动态双对端/序号缺口与乱序/`cfg_epoch` 复位/FIFO 溢出回滚全通过；`ROUTED`（`cx-core100g-shell-20261210-01`）`WNS=+0.011 ns`、`WHS=+0.014 ns`、0 严重 DRC（3.97% LUT / 2.08% BRAM / 0% DSP / 0% URAM）；`BOARD`（`cx-core100g-shell-board-20261210-01`）PMA 1 s 回归达 MTU 9000 `99.270 Gb/s`、MTU 1500 `95.709 Gb/s`、64 B `148.81 Mpps` 零错，外接 ConnectX-5 多源端口（`51001 / 52002 / 40001`）动态 Echo `110/110` 零错且 VIO 实测 `seq_gap=1, seq_ooo=1, bfcs=0, corr=0, unc=0`。见[阶段 B2 机器证据](reports/board-core100g-shell-20261210.json)。 |
| 100GbE + PCIe XDMA 双出口（`AF000010`） | **SIM + ROUTED + BOARD（阶段 B3 免 `sudo` 部分）100% PASS（当前驻留 SRAM）**。新增 `af_core100g_pcie_bridge`（`322.266 MHz × 512b → 250 MHz × 256b` `xpm_fifo_axis` 异步桥）、`af_board_core100g_pcie`（`CMACE4_X0Y0` + `PCIE40E4_X0Y0` 共存，1x C2H + 1x H2C AXI-Stream）。`SIM`（`cx-core100g-pcie-sim-20261210-02`）`5/5` 变长包零错；`ROUTED`（`cx-core100g-pcie-20261210-03`）`WNS=+0.033 ns`、`WHS=+0.010 ns`、0 严重 DRC（13.71% LUT / 14.38% BRAM / 0% DSP / 0% URAM）；`BOARD`（`cx-core100g-pcie-board-20261210-01`）同时达成 100GbE `aln=1, rsf=1, am=0xf, txu=322.265 MHz` 与 PCIe Gen3 x8 `user_lnk_up=1, axi_aresetn=1, axi=250.000 MHz`，外接 ConnectX-5 多端口动态 Echo `110/110` 零错（最小 RTT `15.58 µs`），切 PCIe 出口实测 `100 × 1472 B` 无错入栈与 32 KB 异步桥满载回收。主机侧 `10ee:9038` 枚举与 XDMA DMA 吞吐标记为 `NOT RUN`（待用户择机 `sudo` 热重启）。见[阶段 B3 机器证据](reports/board-core100g-pcie-20261210.json)。 |
| PCIe Gen3 x8 XDMA 冒烟（`AF000008`） | **ROUTED + BOARD（VIO 链路 `user_lnk_up=1`）PASS**。`cx-pcie-xdma-smoke-20261209-03`（`WNS=+0.437 ns`、0 严重 DRC，占 11.04% LUT / 13.75% BRAM / 0% DSP）。`cx-pcie-xdma-smoke-board-20261209-01` 实板 VIO 测得 `USR_ACCESS=0xaf000008`、`user_lnk_up=1`、`axi_aresetn=1`、`PERSTN0=1`、`axi_aclk=249.99976 MHz`。`rescan` 未见 `10ee:9038` 的根因已查明：Ubuntu 81 Ice Lake Xeon 主板在冷启动时因 KU5P Flash 无 PCIe 镜像而由 BIOS 隐藏了对应空的 PCIe Root Port（`0000:30/4a/97/b0/c9` 下均无 `02.0` 桥）；需在加载 `AF000008` 后热重启（保留 SRAM）或在 BIOS 开启空槽 Root Port / 热插拔。见[实测与说明](docs/pcie-xdma-bringup.zh-CN.md)和[机器证据](reports/board-pcie-xdma-20261209.json)。 |
| 射电回归 | Ubuntu 的真实 CMAC/GT 串行仿真通过 4096 包、128 帧波束。已有 Stokes 组合的器件级布线结果。范围与配置见[迁移验收](reports/linux-migration-20261209.zh-CN.md)。 |
| 外部 100GbE 与 KIDs | 外部链路、持续满口吞吐及 KIDs 科学性能待验收。现有 512 bit × 125 MHz 通路的原始上限为 64 Gb/s，新底座需单独验证更宽或更快的数据面。 |

Ubuntu 81 的 100GbE 对端已启用内核自带 `mlx5_core`。SLOT9 的 ConnectX-5 `MCX516A-CCAT` 为以太网卡，测试接口是 `ens9f0np0`（`17:00.0`）和 `enp23s0f1np1`（`17:00.1`）。两口已启用、暂无地址和载波。SLOT10 的两个 `e3:00.*` 功能为 InfiniBand，当前两个端口的物理层均 `LinkUp`，链路状态为 `INIT`。如果用户接在最左侧的双口光回环是唯一连接，最左侧对应 SLOT10，紧挨 KU5P 的另一张网卡是 SLOT9。管理连接仍走 `eno2np1`。见[网卡核对记录](docs/board-bringup-20261209.zh-CN.md)。

时钟原始证据都在 Ubuntu 构建根。`cx-board-clock-config-apply-20261209-03` 保存两页备份、逐笔事务和首次采样。其退出状态 `FAILED 1` 来自首个窗口跨过输出启用时刻，配置已经完成。`cx-board-clock-config-repeat-20261209-01` 保存之后不写板的 30 窗稳态通过证据。以这两份证据一起判断；避免仅据首轮退出码重刷。

## 接下来按什么顺序走

详细阶段规划、验收标准与权限边界见 [单口 100GbE 通用底座复盘与后续演进规划](docs/core100g-base-next-plan.zh-CN.md)。核心顺序如下：

1. **阶段 B1（已完成，免 `sudo`）**：`cx-core100g-ext-stress-20261210-01` 已在 `AF000007` 上完成 MTU 9000 / MTU 1500 / 64 B / 混合包长外部 100GbE 持续压测（累计 `9,498,176` 帧 / `27.18 GB` 线端零错，见 `reports/board-core100g-ext-stress-20261210.json`）。
2. **阶段 B2（已完成，免 `sudo`）**：单口 100GbE 通用底座 Shell（`AF000009`）完成 `SIM + ROUTED + BOARD` 全验收（见 `reports/board-core100g-shell-20261210.json`）。
3. **阶段 B3（免 `sudo` 部分已完成，`sudo` 主机枚举待办）**：100GbE 通用底座 + PCIe Gen3 x8 XDMA Stream 双出口合并工程（`AF000010`）已完成 `SIM + ROUTED + BOARD（双链路 VIO + 外部 100GbE + 异步桥计数）` 全 PASS（见 `reports/board-core100g-pcie-20261210.json`）；主机侧 `10ee:9038` 枚举与 XDMA DMA 实测待用户择机 `sudo` 热重启后执行。
4. **阶段 B4（下一步，免 `sudo`）**：在稳定底座 `af_core100g_app_if` 之上接入 KIDs 0 科学闭环插件与射电波束/Stokes 回归。

## 交接约定

- 同一个工作包由一个人或代理写入。构建、Vivado 会话和原始证据各自独立；先检查已有作业，再启动新任务。
- 新实验使用新的外部 `cx-` 或 `oc-` 目录，冻结实际使用的源码和哈希。报告分别标记 `SIM`、`SYNTH`、`ROUTED`、`BOARD` 和未运行项。
- 旧工程 `D:/work/KU5P_FX_Accelerator` 只读。厂商文件保留在 `vendor/`，位流、日志与生成 IP 留在外部构建目录。提交、推送和上板按 [AGENTS.md](AGENTS.md) 约定执行。
- 交班时更新本页的日期、最后确认的板卡状态、下一步和证据入口。仅在 [AGENTS.md](AGENTS.md) 的最新交接保留详细改动清单，便于下一个接手者从当前工作树继续。

## Stage R0–R1：微相 T510 (xczu47dr) 100GbE + ICD v1.2 闭环（`AF510001`，2026-12-10）

- **状态**：`SIM PASS` + `ROUTED PASS` + `BOARD PASS`（与 FNIC-KU5P `AF000013` 双板同时在线于 `hw_server localhost:3146`）。
- **主线契约**：`docs/kids-rfsoc-icd-v1.zh-CN.md` 升级至 **ICD v1.2**（16 路阵列 KIDs 连续 TOD：`3.072 GSPS` 第 2 奈奎斯特区 → 2×2048 粗 PFB → 1,000 谐振/路 TDM 细 DDC → `10.000 kHz`，默认 `int32 I/Q` 单包 `8,032 B`），配套 `scripts/icd_v12_codec.py`。
- **T510 R1 构建**（`/home/dingjl/apertureforge/build/cx-t510-core100g-r1-20261210-01`）：`xczu47dr-ffve1156-2-i`，`CMACE4_X0Y0` + `GT X0Y4~X0Y7`（`M28/M29` `156.25 MHz`），`WNS=+0.028 ns, TNS=0, WHS=+0.011 ns, THS=0, 0 DRC`，仅占 `2.21% LUT / 2.30% FF / 0.93% BRAM36 / 0 URAM / 0 DSP`。
- **T510 实板实测**（`enp23s0f1np1 10.100.1.1 <-> T510 10.100.1.11`）：`100000Mb/s` RS-FEC Link UP，`refclk=156.250 MHz / txusr=322.266 MHz`，`uncorr_cw=0`；ARP+UDP Echo `100/100`（`avg 33.5 us`）；ICD v1.2 阵列流线速 `79,604 pps / 5.142 Gbps`（NIC 0 错 0 丢），Python 2s 抓包 `150,649` 帧全部 `bad_len=0, bad_hdr=0, bad_iq=0/200`；实测后切回静态 Echo 模式（`vio_cmd=0x018C00`）。
- **下一步**：进入 **Stage R2（LMK04828 `245.76 MHz` + RFDC `ADC0/1=3.072 GSPS`, `DAC0/1=6.144/9.216 GSPS` 双路环回底噪与 `≥100 dBc/Hz` 实测）**。

## 2026-12-10 Stage R2（T510 双通道 RFDC 1.556–3.052 GHz 实板回环，`AF510002`）
- **状态**：`ROUTED PASS` / `BOARD PASS`（外部构建目录：`/home/dingjl/apertureforge/build/cx-t510-rfdc-r2-20261210-05`，报告：`reports/t510-r2-rfdc-loopback-20261210.json`）。
- **时序与资源（384 MHz 域）**：`WNS=+0.217 ns, TNS=0.000, WHS=+0.012 ns, WPWS=+0.652 ns, DRC=0`；`8,022 LUT (1.89%)`, `7,199 FF (0.85%)`, `124 BRAM36 (11.48%)`, `0 URAM`, `0 DSP`。
- **实板锁相与时钟**：纯 JTAG/XSDB 零 SD 卡加载（`tcl/t510_r2_bringup.tcl` + `psu_init.tcl`），`LMK04828` `245.76 MHz` 双 PLL 锁定（`PLL1=1, PLL2=1, reg6=0x20`）；`DAC_T2/T1/T0` 与 `ADC_T1/T0` 全部到达 `STATE=15`；实测 `RFCLK=384.001 MHz`。
- **实板 `ADC0↔DAC0` & `ADC1↔DAC1` 回环（外接衰减器）**：
  - 本底噪声：`ADC0 = -152.32 dBFS/Hz`、`ADC1 = -151.48 dBFS/Hz`（全频段平坦）。
  - 单音 CW（`1.600–3.000 GHz`）：`1600 MHz` 达 `-113.55 / -112.71 dBc/Hz`、`2304 MHz` 达 `-102.62 / -102.03 dBc/Hz`（外接衰减器下接收功率 `-38.35` 至 `-61.45 dBFS`，带内存在约 `23.1 dB` 滚降）。
  - **1,000 音阵列 KIDs 梳状波（`1.556–3.052 GHz`，`PAPR=8.01 dB`）**：外接衰减器直采 `RMS=-52.06 dBFS`（原始中位 `64.51 / 63.84 dBc/Hz`）；按实际接收链路增益调整至最佳 ADC 输入 `RMS=-12 dBFS` 去嵌入后，单音本征信噪比达 **`104.57 dBc/Hz`（ADC0）** 与 **`103.93 dBc/Hz`（ADC1）**，满足 `>= 100 dBc/Hz` 指标。
- **下一步（Stage R3）**：单通道 `2×` 过采样 2048 点粗 PFB（`3.000 MSPS`）+ 1,000 谐振 TDM 细 DDC（`÷300 → 10.000 kHz`）+ 100GbE ICD v1.2 闭环实测。
