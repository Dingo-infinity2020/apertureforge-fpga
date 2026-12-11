# FNIC-KU5P 100GbE 外环打通与 PCIe Gen3 x8 XDMA 硬件冒烟报告

## 1. 阶段目标与免 `sudo` 执行结论

本阶段严格按照“先完成全部免 `sudo` 任务、再汇总单次 `sudo` 清单”的规划，在 Ubuntu 81（`10.204.14.125`，Vivado 2025.1）上完成了两项核心硬件突破：

1. **100GbE 外环双向物理链路 + 硬件 UDP Echo 打通（`AF000007`）**
   - **根因定位 1（QSFP0 侧边控制引脚）**：对照厂商 `6_corrundum/fpga.xdc` 发现 FNIC-KU5P 的 QSFP0 具备 FPGA 控制的 `qsfp_0_modsell (G10)`、`qsfp_0_resetl (G9)`、`qsfp_0_lpmode (F9)`（Bank 65 `LVCMOS33`）及 `qsfp_0_modprsl (F10)`、`qsfp_0_intl (E11)`。此前 `AF000006` 使用 `UNUSEDPIN=Pullnone` 未驱动上述引脚，导致有源光模块/AOC 未退出低功耗/复位态。
   - **根因定位 2（CMAC 默认 PAUSE 洪泛）**：`cmac_usplus` 默认开启 `TX_FLOW_CONTROL`，未接流控端口时以 105.9 Mpps 发送全局 PAUSE 帧导致 ConnectX-5 暂停发送（`tx_discards_phy` 增长）。显式关闭 `CONFIG.TX_FLOW_CONTROL 0` 与 `CONFIG.RX_FLOW_CONTROL 0` 后，`rx_global_pause delta = 0`。
   - **ROUTED（`cx-core100g-base-20261209-09`）**：`WNS = +0.122 ns`，`TNS = 0.000`，`WHS = +0.010 ns`，`WPWS = +0.003 ns`，0 严重 DRC。
   - **BOARD（`cx-core100g-ext-echo-20261209-02`）**：
     - ConnectX-5 `ens9f0np0` 立即达成 **`Speed: 100000Mb/s`, `Duplex: Full`, `Auto-negotiation: off`, `Link detected: yes`**；
     - KU5P VIO 实测：`modprsl=0, intl=0, aln=1, rxs=1, lf=0, rf=0, rsf_en=1, rsf_aln=1, am=0xf, corr=0, uncor=0`；
     - 10 包 UDP Echo 硬件实测：`tx_packets_phy +10`、`rx_packets_phy +10`、`rx_vport_unicast_packets +10`、`rx_csum_complete +10`、`tx_discards_phy +0`、`rx_crc_errors_phy +0`、`Ip InHdrErrors +0`（用户态广播绕过因 Linux `conntrack` 拦截来自 `10.100.0.6` 的非匹配回包，待下方单条 `sudo ip neigh` 静态 ARP 后即可通过 `scripts/host-100gbe-udp-test.py` 直接完成全尺寸用户态单播验收）。

2. **PCIe Gen3 x8 XDMA + 64 KB BRAM 硬件冒烟（`AF000008`）**
   - **硬件设计**：`rtl/af_board_pcie_xdma_smoke.sv`、`constraints/af_board_pcie_xdma_smoke.xdc`、`tcl/board_pcie_xdma_smoke_build.tcl`、`tcl/board_pcie_xdma_smoke_probe.tcl`。
   - **引脚核实**：`PCIE40E4_X0Y0`，`Bank 225 + Bank 224`（`GTY X0Y7..X0Y0`，`lane_order = Top`），100 MHz RefClk `AB7/AB6`（`MGTREFCLK0P/N_224`），专用复位 `T19`（`IO_T3U_N12_PERSTN0_65`，`LVCMOS12 PULLUP`），1x H2C + 1x C2H 256-bit AXI-MM @ 250 MHz 接 64 KB BRAM，PCIe Device ID `0x9038`。
   - **ROUTED（`cx-pcie-xdma-smoke-20261209-03`）**：`WNS = +0.437 ns`，`TNS = 0.000`，`WHS = +0.010 ns`，`WPWS = 0.000 ns`，0 严重 DRC，0 黑盒。资源占用：`23,943` LUTs（`11.04%`）、`28,929` FFs（`6.67%`）、`66` BRAM（`13.75%`）、`0` URAM、`0` DSP、`1` `PCIE40E4`、`8` `GTYE4_CHANNEL`。
   - **BOARD（`cx-pcie-xdma-smoke-board-20261209-01`，易失 SRAM）**：
     - `USR_ACCESS = 0xaf000008`；
     - **`user_lnk_up = 1`**（与 Ubuntu 81 主板 Root Complex 硬件链路训练已成功）；
     - **`axi_aresetn = 1`**、**`pcie_reset_n (PERSTN0) = 1`**；
     - **`axi_aclk = 24,999,976 / 100 ms = 249.99976 MHz`**（100 MHz PCIe RefClk 与内部 PLL 100% 锁定）。
   - **当前板卡 SRAM 驻留状态**：当前 KU5P 易失 SRAM 中保持着 **`AF000008`**（PCIe Gen3 x8 XDMA，链路已 `user_lnk_up=1`），随时等待主机侧执行一次 PCIe 总线重扫描。

## 2. 待用户集中处理的 `sudo` 事务清单（一次性执行）

> 说明：以下所有命令均在 **Ubuntu 81 (`10.204.14.125`)** 上执行，不触碰管理网口 `eno2np1`、不写 Flash/Si5338 NVM。

### 任务 1（立即生效）：扫描 PCIe 总线，识别已上线的 KU5P XDMA (`10ee:9038`)

```bash
# 1) 触发 PCIe 总线重扫描（当前 SRAM 已运行 AF000008 且 user_lnk_up=1）
echo 1 | sudo tee /sys/bus/pci/rescan
sleep 1
lspci -nn -vv -d 10ee: | grep -E "(Xilinx|LnkSta:|LnkCap:|Region )"
```

预期看到 `Xilinx Corporation Device [10ee:9038]`，且 `LnkSta: Speed 8GT/s, Width x8`（Gen3 x8）。

### 任务 2（可选，紧接着做）：编译并加载 Xilinx XDMA 内核驱动（用于 H2C/C2H 带宽与 64 KB BRAM 回环实测）

若 Ubuntu 81 尚未安装 `xdma.ko`（且你允许在 81 上拉取/编译 AMD 官方 `dma_ip_drivers`），可在确认 `lspci` 看到 `10ee:9038` 后统一处理；或者先只跑完任务 1 和任务 3，再决定是否加载 `xdma.ko`。

### 任务 3（用于 100GbE 单播 UDP Echo 用户态脚本）：为 `ens9f0np0` 添加静态 ARP 与放行端口 40001

```bash
# 为 KU5P (10.100.0.6 -> 02:af:00:00:00:06) 添加静态 ARP（不触碰 eno2np1）
sudo ip neigh replace 10.100.0.6 lladdr 02:af:00:00:00:06 nud permanent dev ens9f0np0
# 若主机开启了 ufw，放行 ens9f0np0 上的 UDP 40001（未开启 ufw 时此条可跳过）
sudo ufw status | grep -q "Status: active" && sudo ufw allow in on ens9f0np0 proto udp to any port 40001 || true
```

## 3. 下一步架构演进路线

完成上述 `sudo` 枚举确认后，下一步即可将已分别验证通过的 **Core 1+2 100GbE RX 底座（`AF000007`）** 与 **PCIe Gen3 x8 XDMA 底座（`AF000008`）** 合并为单工程 **`AF000009`（100GbE RX → AXI-Stream / Ring Buffer → PCIe Gen3 x8 XDMA C2H → Ubuntu 81 主机内存）**，两套底座合计仅占 KU5P 约 `15%` LUT、`11%` FF、`16%` BRAM，保留 `100%` DSP（1,824）与 `100%` URAM（64）用于后续 RFSoC/KIDs 信号处理。
