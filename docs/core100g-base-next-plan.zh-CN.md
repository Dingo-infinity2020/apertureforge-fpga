# 单口 100GbE 通用底座复盘与后续演进规划

更新于 2026-12-10。本文复盘 2026-12-09 至 2026-12-10 在 FNIC-KU5P（`xcku5p-ffvb676-1-i`）与 Ubuntu 81（`10.204.14.125`，Vivado 2025.1）上完成的全部里程碑，并给出面向**射电 / KIDs 复用的单口 100GbE 通用底座**的下一阶段实施规划。

---

## 一、昨日至当前进度复盘

### 1. 已完成的硬件与验证里程碑（严格区分 `SIM / ROUTED / BOARD / NOT RUN`）

| 里程碑 | 位流 / 构建目录 | SIM | ROUTED | BOARD | 关键实测指标与结论 |
|---|---|---|---|---|---|
| **Core 0 板级时钟** | `cx-board-clock-config-apply-20261209-03` / `repeat-01` | — | PASS | **PASS** | Si5338 第 4 组 RAM 配置（1041 笔 I²C 零错，未写 NVM），CLK0/1 稳定锁定 `161.1328125 MHz`，CLK2 `100 MHz`，后续所有位流持续保持锁定。 |
| **Core 1 + Core 2 满速底座（近端 PMA 60s）** | `AF000006` / `cx-core100g-base-20261209-07` & `board-05` | **PASS**（`cx-core2-udp-sim-20261209-09`） | **PASS**（`WNS +0.064 ns`、`WHS +0.012 ns`、0 严重 DRC） | **PASS**（60 s 连续满速） | `322.266 MHz × 512 bit` IPv4/UDP 收发 + 32 KB 原子 FIFO + 运行时 RS-FEC；MTU 9000 连续 60.000 s 实测 **`98.356 Gb/s` UDP 净荷（`99.079 Gb/s` 线速）**，`82,218,812` 帧 / `737.67 GB` 零丢包、零错、零未纠码字；MTU 1500 `90.752 Gb/s`；64 B 最小帧 **`99.21 Mpps`**。 |
| **外部 100GbE 实链路 + 严格单播 UDP Echo** | `AF000007` / `cx-core100g-base-20261209-09` & `ext-echo-03` | 沿用 Core 2 仿真基线 | **PASS**（`WNS +0.122 ns`、`WHS +0.010 ns`、0 严重 DRC） | **PASS**（`400/400` 字节级零错） | ConnectX-5 `ens9f0np0` ↔ KU5P `QSFP0` 双向 `100000Mb/s Full RS-FEC` 锁定（`Link detected: yes`、`aln=1, rxs=1, lf=0, rf=0, rsf_aln=1, am=0xf, corr=0, uncor=0`）；严格 MAC/IP/端口过滤下 `18 / 64 / 1472 / 8972 B` 共 `400/400` 字节级精确回传，MTU 9000 中位 RTT `24.57 µs`（最小 `20.29 µs`）。 |
| **PCIe Gen3 x8 XDMA 硬件冒烟** | `AF000008` / `cx-pcie-xdma-smoke-20261209-03` & `board-01` | — | **PASS**（`WNS +0.437 ns`、`WHS +0.010 ns`、0 严重 DRC） | **PASS（VIO 链路训练）** | `PCIE40E4_X0Y0` + Bank 225/224（`lane_order=Top`）+ `AB7/AB6` 100 MHz RefClk + `T19 PERSTN0` + 64 KB BRAM；VIO 实测 **`user_lnk_up=1`**、`axi_aresetn=1`、`PERSTN0=1`、`axi_aclk=249.99976 MHz`。主机 `lspci` 枚举为 `NOT RUN`（待热重启或 BIOS 解除空槽 Root Port 隐藏）。 |
| **仓库回归单测** | `node --test "tests/*.test.mjs"` | **28/28 PASS** | — | — | 已清理 `._*` 残留文件。 |

### 2. 解决的 4 个关键工程根因（经验沉淀）

1. **322.266 MHz × 512 bit 时序收敛**：在 `u_udp_tx` 与 CMAC TX 之间加入 2-entry 全吞吐 AXI-Stream skid buffer 切断 `tx_axis_tready` 组合路径，用一元切片替代 64-bit `popcount64`/`keep_from_bytes`，消除 `u_udp_rx` 二级 16-bit 进位链，WNS 从负值稳定收敛至 `+0.122 ns`。
2. **QSFP0 外环反向链路未锁**：FNIC-KU5P 的 QSFP0 侧边引脚（`G10 ModSelL`、`G9 ResetL`、`F9 LPMode`）在 `UNUSEDPIN=Pullnone` 下悬空会导致有源光模块/AOC 停在复位或低功耗态；驱动 `ResetL=1, LPMode=0, ModSelL=1` 后反向链路立刻建链。
3. **CMAC 默认 PAUSE 洪泛**：`cmac_usplus` 默认开启 `TX_FLOW_CONTROL`，未接流控端口时会以 `105.9 Mpps` 狂发全局 PAUSE 帧导致 ConnectX-5 暂停发送；显式关闭 `CONFIG.TX_FLOW_CONTROL 0` / `RX_FLOW_CONTROL 0` 后 `rx_global_pause delta=0`。
4. **Ice Lake Xeon PCIe 热扫描不可见**：服务器冷启动时因 KU5P Flash 无 PCIe 镜像，BIOS 隐藏了对应空的 PCIe Root Port（`0000:30/4a/97/b0/c9` 下无 `02.0` 桥），导致运行时 `echo 1 > /sys/bus/pci/rescan` 无法发现已 `user_lnk_up=1` 的设备。

### 3. 当前板卡与资源余量基线

- **当前 KU5P 易失 SRAM**：驻留 **`AF000007`**（`cx-core100g-base-20261209-09`），`ens9f0np0` ↔ `QSFP0` 处于 `100000Mb/s Full RS-FEC` 联通状态，主机已配静态 ARP（`10.100.0.6 -> 02:af:00:00:00:06`）并放行 UDP 40001。
- **KU5P 资源余量**：`AF000007`（100GbE 底座）仅占 `3.34%` LUT / `3.73%` FF / `1.77%` BRAM / `0%` DSP / `0%` URAM；即使加上 `AF000008`（PCIe Gen3 x8 XDMA，`11.04%` LUT / `13.75%` BRAM），合计仍仅占约 `15%` LUT、`16%` BRAM，**保留 100% DSP（1,824 个）与 100% URAM（64 个）**给射电/KIDs 应用逻辑。

---

## 二、单口 100GbE 通用底座后续发展规划

主线严格紧扣 [路线基线 v1.0](core100g-kids-roadmap.zh-CN.md)：先把“单口 100GbE 通用底座”打磨为**接口标准、可观测、可抗丢包/反压、同时支持 100GbE 旁路与后续 PCIe 主机直传**的可复用 Shell，再向上无缝接入 KIDs 0 与射电回归。

### 阶段 B1：外部 100GbE 持续吞吐与混合包长压力验证（免 `sudo`，基于现成 `AF000007`）

- **目标**：补齐 Core 2 在**真实外部网卡（ConnectX-5 `ens9f0np0`）**上的持续收发数据，区分“主机软件发包上限”与“FPGA 硬件吞吐上限”。
- **实施内容**：
  1. 扩展 `scripts/host-100gbe-udp-test.py` 增加高并发/批量 `sendmmsg` 或多进程持续发送模式（纯 Python 3 标准库或 Ubuntu 81 现有 C 编译器编译临时测包程序，**不安装任何新软件包**），进行 MTU 9000、MTU 1500、64 B 小包及混合包长 10 s / 60 s 外部实测。
  2. 同步采样 KU5P VIO 的 `udp_rx_ok`、`udp_err_sum`、`fifo_peak`、`cmac_bad_fcs`、`rsfec_corr/uncorr` 与 `ens9f0np0` 硬件统计，形成外部 100GbE 验收报告。
- **验收标准**：外部持续收发 0 坏 FCS、0 IPv4 校验错、0 未纠 RS-FEC 码字、FIFO 峰值可控且无隐性丢包。

### 阶段 B2：通用底座标准应用接口与控制面升级（`AF000009`，免 `sudo`）

- **目标**：把当前偏向 Echo/Bench 的 `af_board_core100g_base` 升级为**射电与 KIDs 真正共用的单口 100GbE 底座 Shell（`af_core100g_shell`）**。
- **核心模块设计**：
  1. **动态元数据与运行时配置寄存器（`af_core100g_cfg`）**：
     - 替代当前硬编码的 `HOST_MAC / HOST_IP / HOST_PORT`，支持运行时配置本机/目标 MAC、IP、UDP 端口、流过滤掩码与工作模式；Echo 模式自动回填收到报文的源 MAC/IP/Port。
     - 补齐极简 **ARP 应答模块**（或保留静态 ARP 兼容），让外部前端（RFSoC / 交换机 / 主机）无需手工维护静态 ARP 表即可通信。
  2. **标准化应用数据流边界（`af_core100g_app_if`）**：
     - 统一入口/出口 AXI-Stream（`322.266 MHz × 512 bit`），随帧传递标准侧带元数据：`stream_id[15:0]`、`seq_num[31:0]`、`sample_idx[63:0]`、`cfg_epoch[15:0]`、`payload_bytes[15:0]`、`gap_flag`（缺包/断流标记）。
  3. **底座级序号连续性监测、确定性反压与统计（`af_core100g_mon`）**：
     - 按流追踪序号连续性，丢包/乱序时显式拉高 `gap_flag` 并记录可定位的统计计数（供 KIDs 滤波器自动复位历史、供射电做缺帧填充）。
     - 显式划分确定性反压缓存预算（32 KB / 可扩 URAM 环形缓冲），超预算丢包逐原因计数（`drop_overflow`、`drop_crc`、`drop_len`、`drop_filter`）。
  4. **可插拔应用槽位与标准旁路校验**：
     - 底座自带“旁路 / 序号校验 / 环回”默认插件，保证任何应用接入前底座自身可独立做 `SIM + ROUTED + BOARD` 回归。
- **验收标准**：
  - `SIM`：独立仿真覆盖 ARP 应答、动态源地址回填、序号跳变 `gap_flag`、混合包长与反压溢出计数。
  - `ROUTED`：Vivado 2025.1 布局布线 `WNS >= 0`、`WHS >= 0`、0 严重 DRC、0 黑盒。
  - `BOARD`：FNIC-KU5P 上 60 s PMA 满速回归 + 外部 ConnectX-5 双向验证全通过。

### 阶段 B3：双出口解耦与 PCIe Gen3 x8 主机直传闭环（按需配合用户 `sudo`）

- **目标**：将底座的上行输出抽象为可选双出口——**出口 A：100GbE TX（回传/外送）**、**出口 B：PCIe Gen3 x8 XDMA C2H（直传 Ubuntu 81 主机内存，面向 RFSoC → KU5P → 主机数据采集）**。
- **实施顺序**：
  1. 先免重启完成 **100GbE RX 底座 + PCIe Gen3 x8 XDMA 合并工程**的离线综合、布局布线与时序收敛（`322.266 MHz` CMAC 域 → 异步 FIFO → `250 MHz` XDMA 域）。
  2. 在用户方便的时间点，暂停并请用户执行一次 `sudo` 配合：
     - 验证“加载 `AF000008` / 合并位流至 SRAM + 热重启 `sudo reboot`”能否让 Ice Lake BIOS 枚举出 `10ee:9038`（Gen3 x8）；
     - 枚举成功后，再经用户确认是否编译加载 AMD 官方 `xdma.ko` 驱动完成实板 H2C/C2H 带宽与 100GbE RX → PCIe DMA 端到端实测。

### 阶段 B4：首套应用接入验证（KIDs 0 科学闭环 + 射电回归）

- 在稳定底座之上并行推进：
  1. **KIDs 0**：将 16 通道 I/Q 基线投影 + 可编程 8/16/32-tap 匹配滤波 + 触发 + 事件打包作为插件接入 `af_core100g_app_if`，利用底座 `gap_flag` 验证缺样恢复与配置代次切换。
  2. **射电回归**：将既有 `af_beam_l1` / Stokes 通道挂接到底座标准接口，保持回归闭环。

---

## 三、协作与权限规则（严格遵守）

1. **执行边界**：所有综合、仿真、脚本与上板测试仅在 **Ubuntu 81（`10.204.14.125`）** 上运行；Mac 仅作桥梁与 FUSE 挂载端。
2. **软件与环境红线**：不在 Mac 或 Ubuntu 81 上擅自安装虚拟机或额外软件；确需任何依赖变更前必须先征得用户同意并留存可追踪来源记录。
3. **管理员权限（`sudo`）方式**：凡涉及 `sudo` 的操作（如网络配置、PCIe 重扫、热重启、内核驱动加载等），一律先停下来给出精确命令与影响范围，由用户在终端自行确认并输入密码执行，绝不绕过权限。
4. **板卡与版本安全**：不写 Flash、不写 Si5338 NVM（仅易失 SRAM + `UNUSEDPIN=Pullnone`）；不触碰管理网口 `eno2np1`；每次实验使用新的 `cx-*` 外部目录并冻结 `source_snapshot.json`；未经明确指示不执行 `git commit / git push`。
