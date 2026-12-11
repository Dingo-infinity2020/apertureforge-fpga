# FNIC-KU5P 时钟输入与首个 100GbE 端口

**实板更新**：AF000004 已应用厂商 RAM 配置，30 窗复读确认 CLK0/1 与 161.1328125 MHz 一致。本文后续段落保留配置前的诊断记录。[初始化与实测](si5338-ram-initialization.zh-CN.md)

**资料更新**：用户新下载的随板 Demo 已补齐 ClockBuilder 项目和带写掩码的完整导出。首选表给出 CLK0 为 161.1328125 MHz、3.3 V LVDS。厂商配置目标已经确认，实板供电与输出仍待验证。下文关于未找到表的记录保留为历史。[随板 Demo 索引](fnic-ku5p-demo-reference.zh-CN.md)

2026-12-09，核对微相 FNIC-KU5P Rev 1.0 原理图 PDF 第 5、12 页与 FPGA 逻辑使用手册第 6、7 章。原理图第 12 页是图纸 sheet 13。首版优先使用板载时钟源，外部时钟口保持空置即可继续诊断。

| 连接 | 从图纸确认的路径 |
|---|---|
| 板载参考 | X2 标称 25 MHz → U29 B1 → Si5338 IN3。`CLK_SEL=0` 选择 B1，R201 将选择脚默认下拉。 |
| 外部 J10 | 同轴中心脚经 C297 交流耦合 → U29 B2，`CLK_SEL=1` 才接到 Si5338 IN3。U29 输出端有 100 Ω／100 Ω 偏置，选择来自 FPGA D13。 |
| J1 PPS IN | 通过缓冲进入 FPGA AC13，供时间同步。 |
| 100G 参考输出 | Si5338 CLK0 → K7/K6 → GT bank 227，对应原理图 QSFP0/J2。CLK1 → P7/P6 → bank 226。 |
| 只读诊断 | FPGA F14/F13 对应 SCL/SDA，BANK87、3.3 V，每线板载 1 kΩ 上拉。图纸标注 Si5338 地址 `0x70`。 |

手册第 6 章示例用 ClockBuilder 配置 **IN3 单端 25 MHz，CLK0/CLK1 161.1328125 MHz**；第 7 章 IBERT 用相同参考频率和 25.78125 Gb/s lane 速率。该频率也与当前 Vivado 2025.1 CMAC 配置匹配。手册还展示其他输出组合，实际配置须核对具体频率表、驱动格式和电源。原理图的 Si5338 电源脚未给出足以确定实板 VDDO 的连线，I²C 上拉也不能用来推断 VDDO。原厂示例的完整 `.coe` 或 ClockBuilder 项目在已检索目录未找到。

**J10 暂不接线。** 将来使用外部共参考时，先对照实物丝印确认 J10 与 J1，取得板厂对 J10 连接器、允许的输入摆幅、源阻抗和频率的说明，再匹配信号源和同轴。Si5338 数据手册的 IN3 阈值是芯片端条件，J10 另有耦合、选择器及偏置。现有 CMAC 所需的 161.1328125 MHz 是 **Si5338 输出**要求。外部源频率须匹配时钟配置表，不能从该输出频率推导接线设置。科学时标另外验收采样时钟、时间戳和跨设备同步。

板上读回已确认当前配置选错了输入。后续需用经审核的厂家表或重新导出的 ClockBuilder 项目建立板载 25 MHz 路径。待实测 CLK0 稳定后再启 GT。参考计数可用于频率一致性检查，GT 锁定和链路验证是后续关口。

## 只读诊断实现

AF000003 将三路参考计数与 I²C 读回放在同一份固件中，D13 只采样。SCL/SDA 的 IOBUF 输出数据常量为 0，三态管脚控制低电平或释放。VIO 只传寄存器地址及触发位，上电初始值为零，主动触发才开始事务。读序列为 `START E0 pointer STOP, START E1 read NACK STOP`，地址指针之后不发送配置数据。脚本读取页 255，只有页 0 才继续读取指定字段，两份快照均检查页首尾、完成序号和总线释放。状态位允许随时间变化，分别保留原值。

控制器和协议测试台来自旧工程的自写源码，SHA-256 分别为 `bdf6e38ef07f778390b0b779398954757e9fd0e413fd805fefd1553efc355916` 和 `b6034dfb9845caadbe3bad41a422612926103afa081004a8ca27b007ad23e459`。旧工程仅作只读参考。2025.1 重新验证 10 项，覆盖正常读、NACK、SCL 拉伸、总线忙、仲裁丢失、超时释放和恢复，SIM02 PASS。SIM01 因命令行缺默认 timescale 在 elaboration 中终止，原目录保留，SIM02 用 `xelab --timescale 1ns/1ps` 重跑。

复现入口为 `node scripts/prepare-board-clock-diagnostic.mjs sim|build <fresh-external-cx-dir>`。硬件候选在 Ubuntu 用 `vivado-2025.1 -mode batch -source <build>/source/tcl/board_clock_diagnostic.tcl -tclargs <build>` 生成。本步骤仅构建。采集脚本独立核对候选哈希、JTAG 器件和 USR_ACCESS，原始位流、日志和快照均留仓库外。

`cx-board-clock-diagnostic-20261209-01` 已完成 SYNTH／ROUTED，1739 LUT、3086 FF、0 DSP／BRAM／URAM，WNS +1.449 ns、WHS +0.025 ns、WPWS +2.501 ns。内部无时钟与未约束端点均为 0，路由错误、黑盒、严重 DRC 均为 0。两个 IOBUF 的数据驱动均经布局后网表确认接 GND。保留 3 项 Gray 总线 CDC-6 和 4 项 debug hub CDC-15，三路 Gray 总线偏斜 0.517、0.548、0.597 ns，约束均为 2 ns。BIT、LTX 哈希分别为 `186aa6d27295f1458f68fe7b88658d7a97db5fa00556f6ce44dee87a2ba33a4c`、`bafc3b01dc367456e6842dcef8fbe0f5cec6a59e5c98bc5bb838af9218720042`。

## 板上读回

2026-12-09 15:55 CST，在 `cx-board-clock-diagnostic-capture-20261209-01` 单次下载 AF000003 到 FPGA SRAM，完成 40 次读事务。两份页 0 快照的寄存器值完全一致，每笔读回后总线释放。SRAM 当前为 AF000003。完整数据和证据哈希见[实测摘要](../reports/board-clock-diagnostic-20261209.json)。

| 观察 | 实读与解释 |
|---|---|
| 板上选择 | `CLK_SEL=0`，U29 选择板载振荡器路径，送往 IN3。 |
| 芯片选择 | reg28 `83`、reg29 `00`，PFD 参考为 P1DIV_IN，选择 IN1/IN2。与原理图的 IN3 路径不一致。 |
| 状态 | reg218 `04`，输入丢失标志置位。手册说明 PLL_LOL 在外部参考丢失时不会因此置位，不能单从其为 0 判锁定。 |
| 输出 | reg31–34 `02`，四路 MultiSynth 掉电。reg36–39 `00`，四路输出格式为保留值。 |
| 器件 | reg0 `01`、reg2 `26`、reg3 `10`，Si5338 家族、revision code 1、grade code 2（B）。图纸标 C，选配置前以实板核对为准。 |

J10 和板载振荡器都经同一个选择器进入 IN3。当前芯片仍选 IN1/IN2，外接 J10 无法纠正这个配置。下一步需要获取原厂示例的完整配置、核实实板 CLK0 的 VDDO 和输出端电气条件，再审核初始化与读回流程。以上读数证明当前配置异常，板载振荡器的波形质量仍待验证。本轮未写 Si5338 配置或 Flash。

来源为本机微相逻辑使用手册 Rev 1.0（SHA-256 `db947241f1e2965f60fcc708560a9727ce5e98b63a327650e0c936df0e907e05`）、原理图 Rev 1.0（SHA-256 `a5ffa7e0ed9de002e1375e2c088e008ac4997a2f35d8c4c8188d495822d18b49`）、[Si5338 数据手册](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/data-sheets/Si5338.pdf)、[Si5338 寄存器手册](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/reference-manuals/Si5338-RM.pdf) 和 [AMD PG203 时钟要求](https://docs.amd.com/r/en-US/pg203-cmac-usplus/Clocking-and-Resets)。

## 扩展只读核对与配置验收

同日保持 AF000003，`cx-board-clock-diagnostic-capture-20261209-02` 读回 52 笔，新增器件 NVM 代码、输出电压设置和驱动 trim，并连续读取 30 个时钟窗口。两份页 0 快照一致。NVM 代码为 0，与空白订购型号相符，单凭它不判定器件历史。reg35 为 `00`，表示四路输出当前的**寄存器电压档位**均为 3.3 V，实际电源仍待确认。reg40–42 也均为 `00`。CLK0 每窗只有 22–1060 个分频计数，30 窗均不满足目标。原始字段与哈希见[扩展读回](../reports/board-clock-expanded-20261209.json)。

厂家公开产品页标注支持外部 10 MHz。J10 当前继续留空，原厂公开文档和本地资料仍未取得匹配实板的完整寄存器表。板厂需要提供 **FNIC-KU5P 对应版次的 `Si5338-VIN3-25M-161.1328125MHz-Registers` 完整导出（优先带写掩码的 `.h` 或 ClockBuilder 项目）和 U14 CLK0 的 VDDO0 电压及输出格式**。器件只读身份为 B grade、revision B。也可凭实板电源资料独立导出配置。16 分频的候选算术为 VCO 2578.125 MHz、25 MHz 输入和反馈比 103.125，输出 161.1328125 MHz。它仅用于校验频率规划，PLL 参数、驱动格式和供电仍须来自完整配置依据。[板厂产品说明](https://www.microphase.cn/productinfo/76164.html) · [Si5338 参考手册](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/reference-manuals/Si5338-RM.pdf)

配置验收顺序是先确认表、掩码与备份，再按厂家顺序在 RAM 中初始化和校准。检查所用输入、PLL 和校准状态后启用经审核的输出，最后采集 30 个 CLK0 窗口。`node scripts/check-board-refclk.mjs <reference_windows.tsv>` 检查相对于标称 SYS_CLK 的频率比例，目标为每 100 ms 约 1007080 个分频计数。默认 ±100 ppm 加 1 个计数为粗筛。真实异常轨迹拒绝 30/30，名义计数测试样例通过，板上实际输出尚未合格。GT PLL 锁定和抖动依后续测试判定。[Si5338 数据手册图 9](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/data-sheets/Si5338.pdf) · [Skyworks AN428](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/application-notes/AN428.pdf)
