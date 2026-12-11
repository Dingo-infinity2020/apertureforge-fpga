# Ubuntu81首次上板识别与时钟测试准备

2026-12-09。用户已授权开始JTAG识别/板级核对，并在专用终端手动输入sudo密码。用户随后明确允许候选03单次SRAM下载，本轮已完成下载与时钟计数实测；Flash未写。下文初始识别和候选准备为下载前历史，当前板上是AF000001时钟观测固件。

## 已完成的硬件识别

- 当前FTDI `0403:6010` USB节点仅为`dingjl`增加读写ACL，拔插后需重新确认权限。没有安装全局驱动、修改udev规则或赋予其他用户权限。
- 自己的新hw_server仅绑定127.0.0.1:3122，关闭GDB端口，空闲120秒自行退出；Vivado/服务均为2025.1。不接管其他会话。
- JTAG TCK设置1MHz，实际发现1线缆/1器件：`xcku5p`，IDCODE `04A62093`。没有读出或推断完整封装、速度及温度等级。
- 下载前DONE=1，表示当时板上已有未知配置；没有确认原配置用途或备份。后续已在用户明确允许后替换为时钟观测固件，不能说JTAG识别或时钟通过就是科学固件通过。
- 原始日志/属性/权限记录在`/home/dingjl/apertureforge/build/cx-board-preflight-20261209-01`。仓库仅保留[紧凑证据](../reports/board-preflight-20261209.json)，不收录USB序列号、MAC、厂家原始资料、日志和位流。

## 两张扩展网卡的位置

**后续更新**：用户要求启用 100GbE 对端后，已加载 Ubuntu 内核自带 `mlx5_core`。SLOT9 两个测试接口为 `ens9f0np0`、`enp23s0f1np1`，均管理启用、无 IP、当前无载波。SLOT10 两口通过同一驱动绑定，RDMA 物理层均 LinkUp、逻辑 INIT，端口仍为 InfiniBand。如果最左边的双口光回环是唯一连接，最左边即 SLOT10，靠 KU5P 的另一张网卡即 SLOT9。该对照为链路状态推断。默认路由仍使用 `eno2np1`。下表为首次预检历史。原始结果见 Ubuntu 外部目录 `cx-nic-enable-20261209-01/result-03.txt`。

| 系统插槽 | PCI地址（两个功能） | 硬件及当前模式 | 当前驱动 |
|---|---|---|---|
| CPU1 SLOT9 PCI-E 4.0 X16 | 17:00.0 / 17:00.1 | Mellanox ConnectX-5；Ethernet，subsystem显示MCX516A-CCAT | 未绑定，未出现netdev |
| CPU2 SLOT10 PCI-E 4.0 X16 | e3:00.0 / e3:00.1 | Mellanox ConnectX-5；InfiniBand | 未绑定，未出现netdev |
| 未映射到上述扩展槽 | 04:00.0 / 04:00.1 | Broadcom BCM57416双口10G，eno1np0 / eno2np1 | bnxt_en |

mlx5_core模块文件存在，当前未加载/绑定；这不等于没有安装驱动或板卡损坏。本轮不加载或重新绑定，不切换IB/ETH模式，不改IP/路由，不执行PCIe复位或重扫。保持现有SSH网络。

用户所述“从左到右：网卡1、网卡2、KU5P”记录为物理观察；尚不能把系统slot9/10直接对应到左右。KU5P未在PCIe清单中出现，不据此判卡未供电或不存在；当前未知FPGA配置未必实现PCIe端点。

## 首个可审查的下载候选

`af_board_clock_smoke`只使用一个封装输入`SYS_CLK`。独立32bit计数器及固定身份`AF000001`通过两个VIO输入探针只读观察；无VIO输出控制、无外部输出端口、无PCIe/GT/DDR/Si5338模块，不向光口发数据。

自写约束仅AB21/LVCMOS18/100MHz。依据本机原厂原理图目视核对：PDF第2页X1为1.8V供电的100M_OSC，经C6到SYS_CLK；第3页SYS_CLK接AB21、BANK64供电1.8V；厂家PIN XDC同样标AB21/LVCMOS18。

来源原始文件不进Git：

- `FNIC-KU5P_SCH_Rev1.0.pdf` SHA256 `a5ffa7e0ed9de002e1375e2c088e008ac4997a2f35d8c4c8188d495822d18b49`。
- `FINC-KU5P_PIN.xdc` SHA256 `f98763aa48ce085ab02cf4c9f7ea8ae1a78967db175f967a54d3db27d45aebf8`。
- 本轮渲染第2/3/6页，仅存Windows外部预检目录；旧项目只读参考，未运行其工程、脚本或旧会话。

构建入口`tcl/board_clock_build.tcl`，源已冻结在独立`cx-board-clock-20261209-01`，在Ubuntu2025.1从头综合/布局布线并生成BIT/LTX；该入口没有Hardware Manager或下载操作。资源、时序、DRC及实际产物hash须收齐后才标候选READY。

下载将替换当前FPGA的易失SRAM配置；Flash保持不写，但不能保证知道原SRAM程序或有可用的原样回退文件。候选准备完成后再由用户确认下载。之后通过JTAG读取固定身份及多次计数增长，确认时钟活动；主机时间粗测不冒充精确频率/抖动测试。

## 后续关口

1. 时钟候选实际SYNTH/ROUTED/DRC和产物审计，确认后仅下载SRAM并读取VIO。
2. 核对QSFP实际封装引脚、GT quad、模块管理管脚和参考时钟来源，实测参考频率/锁定。厂商XDC与图纸连接器/bank命名存在差异，不能照抄qsfp_0/1；综合假设161.1328125MHz不证明实板已有该频率。
3. 确认线缆/端口、启用需要的网卡驱动与接口，再准备受控100G链路/计数测试；不得影响管理网络。
4. 加入AFP1发包、乱序/缺源/停顿、ring占有和科学输出逐项核对；DDR单独规划。所有BOARD结论与SIM/SYNTH/ROUTED分列。

## 最终候选的下载前审计（本轮随后已获确认并执行）

`cx-board-clock-20261209-03`，从01已布线DCP只读派生，未改变逻辑/布线；显式设置未使用引脚Pullnone和USR_ACCESS=AF000001。731 LUT/1342 FF，0 BRAM/DSP；WNS+7.008/WHS+0.018ns，route error0、严重DRC0。保留3条厂商debug hub LUT equation Warning及1条无可路由负载Warning。

- BIT SHA256：`b9fcf84e9623df664415a43b98580bdbfe2160749dc0dc3f605855b30e6e06d7`。
- LTX SHA256：`48171fd31fd2b62474d952880a6fb392b933c384ff9b0de6697b936fbab92273`。
- 审计见reports/board-clock-candidate-20261209.json；仅READY_FOR_USER_APPROVAL，不是BOARD PASS。01原始候选保留不下载；02被checkpoint NAME与TOP不同的守卫拒绝，03改用TOP属性，失败历史不覆盖。
- 原生2025.1封装查询确认D2为bank227的MGTYRXP0、M2为bank226的MGTYRXP0，K7为bank227参考正端、P7为bank226参考正端。厂家XDC中对应bank注释不一致，后续以封装脚和实物网络逐项映射。封装查询01未打开设计而失败；02读取本项目只读routed DCP后完成。

## 本轮BOARD结果：最小系统时钟观测通过

用户明确答复“允许”后，核对候选03原BIT/LTX SHA未变，使用全新cx-board-clock-program-20261209-01，冻结下载脚本与批准记录，独立localhost3123 hw_server完成单次JTAG SRAM下载（约124秒，TCK1MHz）。固件USR_ACCESS=AF000001匹配，VIO三次计数为50225974、100765178、151319915，均增长；采集后已close目标/断开。

两段主机时间粗估频率约99.97MHz和99.13MHz，包含VIO刷新与主机计时延迟，仅支持约100MHz的活动观察，不作精确频率或抖动结论。当前BOARD PASS仅限JTAG/SRAM/系统时钟计数；100G、GT参考/锁定、PCIe、DDR和科学吞吐未上板验证。

原始数据在服务器外部上述program目录，紧凑证据reports/board-clock-observation-20261209.json。当前SRAM已是时钟观测固件；Flash未写，断电后不保证仍是此固件。网卡驱动/模式/IP/链路均未改变。下一步核对QSFP参考时钟与板级映射，再做受控100G链路。
