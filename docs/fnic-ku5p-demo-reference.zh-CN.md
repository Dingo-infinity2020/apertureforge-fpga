# FNIC-KU5P 随板 Demo 资料索引

2026-12-09，从用户下载的 `D:/BaiduNetdiskDownload/FNIC-KU5P/03_Demo/fnic_demo.zip` 筛出 31 份相关文件，放在本项目 `vendor/fnic-ku5p-demo-20261209/fnic_demo/`。`vendor/` 已由 Git 忽略，项目跟踪本索引和[文件清单及 SHA-256](../reports/fnic-ku5p-demo-inventory-20261209.json)。原压缩包保留在下载目录，Vivado 工程、HDL 和脚本仅作参考。

| 用途 | Demo 中的相对路径 |
|---|---|
| 首选时钟配置 | `4_si5338/si5338_clockbuilder/Si5338-VIN3-25M-161.1328125MHz-Registers.h` 含地址、值、写掩码。同目录有配套 `.coe` 和 `.slabtimeproj`。 |
| 厂商写入与连接参考 | `4_si5338/si5338_cfg/` 的 Vivado 工程、I²C/Si5338 源码、ROM 选项与引脚约束。 |
| QSFP28 GT 验证 | `5_qsfp28/qsfp28_ibert_ex/` 的 IBERT 工程、约束、XCI 和配置 ROM。使用 25.78125 Gb/s lane、161.1328125 MHz，参考输入包括 K7/K6 和 P7/P6。 |
| 对照资料 | `5_qsfp28/si5338_cfg/` 的 161.1328125 与 156.25 MHz 备用导出，以及 `6_corrundum/corundum_25g/` 的部分板级约束。该目录的 Corundum 工程为 25G，可参考板级接线。 |

## 时钟表核对

第 4 组目录的 ClockBuilder Pro 导出给出以下目标。输入为板载 25 MHz，IN3，内部反馈。CLK0 的电压是**厂商配置目标**，尚无独立的实板供电测量。

| 输出 | 频率 | 厂商配置的驱动 |
|---|---:|---|
| CLK0 → K7/K6，QSFP0 所在 GT quad | 161.1328125 MHz | 3.3 V LVDS |
| CLK1 → P7/P6 | 161.1328125 MHz | 3.3 V LVDS |
| CLK2 → V7/V6 | 100 MHz | 3.3 V LVDS |
| CLK3 → FPGA 通用差分输入 | 10 MHz | 1.8 V LVDS |

`.h` 有 349 行地址／值／掩码，237 行掩码非零，其中 235 行为配置、2 行为页选择。页 0 → 1 → 0。逐字比较发现，时钟例程实际引用的 `.coe`、IBERT 的 `mem_init_files` 副本和 Corundum 随附副本都与第 4 组 `.h` 的完整行序列一致。它们另有 ROM 填充和末尾长度字。

第 5 组 `si5338_cfg/matlab-parser` 也包含一个同频率配置，页 0 的 reg35、42、242 与第 4 组有差异。该变体把 CLK3 的电压设为 3.3 V，驱动 trim 和一处控制位也不同。首选第 4 组完整输入，避免按文件名混用。156.25 MHz 导出单独存档。

IBERT 工程是 Vivado 2021.1、`xcku5p-ffvb676-2-i`，本项目主线为 Vivado 2025.1、`xcku5p-ffvb676-1-i`。频率与引脚可用于交叉核对，工程参数、时序和板上验收仍按本项目目标器件执行。

本轮完成资料入库和静态对照。下一关是按掩码校验两页配置、准备原值备份与恢复、审查厂商校准流程，再验证 CLK0 计数和 GT 锁定。单独的 `05_SI5338_CFG.zip` 检查时仍处于下载状态，本次来源全部为已完成的 `fnic_demo.zip`。
