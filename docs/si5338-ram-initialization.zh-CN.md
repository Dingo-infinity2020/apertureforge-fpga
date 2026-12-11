# FNIC-KU5P Si5338 RAM 初始化

本轮使用[随板 Demo 索引](fnic-ku5p-demo-reference.zh-CN.md)中的第 4 组带掩码导出，目标为板载 25 MHz → IN3 → CLK0/1 161.1328125 MHz。驱动配置按厂商导出，CLK0 为 3.3 V LVDS。外部 J10 不参与。全部实验使用 Ubuntu 81、Vivado 2025.1、`xcku5p-ffvb676-1-i`。

1. 用 `scripts/prepare-si5338-plan.mjs` 校验原始 `.h` 的 SHA-256，导出 235 个非零掩码配置项，保留两页顺序。表生成物留在外部构建目录。
2. AF000004 保留三路参考窗口计数，在同一独立 SYS_CLK 域加入带明确读写位的 VIO 命令。SCL/SDA 数据端恒 0，依靠三态实现开漏。上电不自动开始事务，CLK_SEL 仍为输入。时钟芯片配置和主机下载程序分别留证。
3. 在目标身份确认后备份两页触及的寄存器及输出/锁定控制。按表掩码读改写并读回，保持全局输出禁用。然后验证输入、重校准、复制 FCAL、检查锁定和校准状态，最后开启厂商表的输出并复查。若配置失败，尝试恢复备份掩码覆盖的位。此恢复针对寄存器，PLL 内部状态须另行验证。
4. 采集 30 个 CLK0 测量窗口，核对目标计数和最终状态。频率结论相对于标称 100 MHz SYS_CLK。随后另做 GT 锁定与回环。

配置流程参考 [Si5338 数据手册图 9](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/data-sheets/Si5338.pdf) 和 [AN428](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/application-notes/AN428.pdf)。对内部反馈，校准后检查 `LOS_CLKIN`、`PLL_LOL`、`SYS_CAL`，与随板例程的 `0x15` 掩码一致。寄存器 246 的 `0x02` 是 RAM 软复位命令。SPI Flash、Si5338 NVM 以及上电初始化策略不在该流程内。

当前协议仿真 `cx-board-clock-config-sim-20261209-01` 完成 10 项默认只读回归、写事务 ACK 与 NACK 两个用例。第 03 版执行脚本完成 Tcl 寄存器模型的备份、配置和注入故障后的恢复检查。所有构建与操作目录在 `/home/dingjl/apertureforge/build`。

`cx-board-clock-config-20261209-01` 完成 SYNTH／ROUTED。1765 LUT、3161 FF、WNS +0.943 ns、WHS +0.006 ns、WPWS +2.501 ns，无内部未约束端点、无时钟端点、路由错误、黑盒或严重 DRC。两路 IOBUF 数据输入经路由网表检查为 GND。保留 3 项 Gray CDC-6 和 4 项 debug hub CDC-15，三路实际偏斜 0.618、0.559、0.994 ns，均在 2 ns 约束内。BIT `c2c881802e3f9c34ecc48743a567357bb548c547d52a742413033d49aa79afb1`，LTX `79ac2dd36b16d59b68e6e694f156d46976c6fbd84de14994b851ca3a076250c7`，生成表 SHA-256 `5453eaa372a307be1d0b4ad8a358d16aa08bc5661aba29e7adb42b90ebcacf42`。

## 板上结果

执行目录 `cx-board-clock-config-apply-20261209-03`。唯一一次 SRAM 下载后，完成两页备份、掩码写入和校准，合计 1041 笔 I²C 事务，错误为 0。最终页选择为 0，输出使能寄存器 230 为 `00`。状态寄存器 218 为 `08`，外部反馈丢失位为 1。该配置用内部反馈，检查的输入、PLL 失锁和校准中三个位均为 0。

初次读取时，脚本立即取了一个尚未覆盖完整启用周期的窗口。该窗的 CLK0 计数为 50，随后 29 窗达到目标，因此原脚本保留 `FAILED 1` 和原始 30 窗。此状态来自频率校验，配置与采集两个步骤均实际完成。源码已补入 300 ms 稳定等待，归档的原脚本保留。

新目录 `cx-board-clock-config-repeat-20261209-01` 保持相同固件及寄存器，仅复读 30 个稳定窗口。相对于标称 100 MHz SYS_CLK，CLK0 和 CLK1 的每窗分频计数均为 1007080–1007081，符合 161.1328125 MHz。CLK2 为 625000–625001，符合 100 MHz。CLK0 的 30 窗通过 ±100 ppm 加计数量化余量的比例筛查。完整状态和证据见[机器摘要](../reports/board-clock-config-20261209.json)。

当前 FPGA SRAM 为 AF000004，Si5338 运行厂商配置。配置在 RAM 中，断电后需重新初始化。GT 锁定、内部回环、时钟抖动及外部线速需要后续独立验证。本轮未写 NVM 或 Flash。
