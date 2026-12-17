# 物理 8T8R 60 秒短测候选与现场清单

2026-12-17 · Codex · 当前状态 **候选离线签核通过，A3-60S 预检通过，等待现场确认**。本轮在 81 的 `codex/linux-migration-20261209`、`2849cad1e55f9d9ac8f49899d2d88271a35a7eb2` 接手，保留同一工作树中的原有改动与实板证据。

## 构建候选与改动

- `-02` 与 `-03` 分别因 WNS −1.655 ns 和 −1.682 ns 跳过位流。`-04` 初次完全布线 WNS −1.653 ns，51 条 TX → AXI 违例集中在故障索引、计数和标志。RF 时钟内另有 19 个违例，最差 −0.051 ns。原始报告在旧构建的 `project/t510_r4_8t8r.runs/impl_1/`。
- `0xAF510007` 将故障状态和发包计数作为快照经握手送到 AXI，发送端保持数据等回执，约束传输时间和偏斜，保留同代次锁定和故障粘滞。正式采集设寄存器 `0x50`，各通道收完预定窗口的最后一帧后停止送包。60 秒窗写 `0x800927BF`，末采样编号 599,999。现场脚本仍独立负责 CTRL 停流与 DAC 归零。
- 停机外层为各步预留自身时限及回收时间。排空读取受总时限约束，在不同 KU5P 观测窗核对零残余。新固件正式入口要求源端窗口设置回读一致，源端发包数等于完整科学窗，CMAC 包数与源端一致。
- 冻结目录 `/home/dingjl/apertureforge/build/cx-t510-8t8r-short-20261216-sXmiRb`。原构建输入为 `source_snapshot.json` 与 `source/`，日志为 `build_all.stdout`，返回码为 `build.exit`。RTL 11 步仿真通过，原件 `sim/sim_limit_final.log`。独立离线用例见 `/home/dingjl/apertureforge/build/cx-8t8r-short-independent-20261216-9WHZuk`。无损与可证的 32 帧通过，无法定位的 500 帧、排空超时拒收。首项停流超时仍完成 DAC 归零，锁定重开。全量软件回归在候选目录保留。

## 21:21 离线进度

- 主机回归 72/72，Node 36/36，DMA 短读反例、D0 DMA、停机、guard（19/19）、CH4/CH8 C 回放均通过。主机的 `HOST_IDLE`、XDMA `refcnt=0` 已核对。
- 新候选完成真实 CMAC OOC 与 Top 综合。综合 setup WNS +0.227 ns。完整实现继续，在新目录 `/home/dingjl/apertureforge/build/cx-t510-8t8r-short-incr-20261216-ohYFJc` 并行以实测通过的 `-01` 布局为参考做增量实现。增量分支仍使用新候选的综合网表、约束和独立最终报告。[Vivado 2025.1 增量实现](https://docs.amd.com/r/2025.1-English/ug904-vivado-implementation/Using-Incremental-Implementation-in-Non-Project-Mode)
- 现场使用候选外部目录下 `field/bringup_t510.tcl`。该脚本以先前八路 bring-up 为底稿，检查候选签核文件、读回新 AXI 版本／能力、检查八个 RFDC tile 状态和 CMAC 对齐。在本轮仅检查 Tcl 语法完整性。
- 主机对照沿用 300 秒的 reader（SHA-256 `77617b5ba10654dd7ed95aab747cd275256349cda927463e73245d9f638a0c9c`）、verifier（`09dddeb355e8f831b157c5ad262a388b83c93b5407530c431c8fddbb725448d3`）、KU5P VIO Tcl（`41876180bef7fc04b4febde219684dc98a2b1cc2a3afca2d953333028942a56c`）。

## 21:28 候选跨时钟复核

综合网表核对确认新快照的 211 位数据落在 10 ns 约束、请求和回执分别落在 4 ns 约束，匹配一次都没有省略。快照路径为受同步使能控制的 CDC-15，结果见 `cx-8t8r-timing-review-20261216-iJo1Xz` 与 `cx-8t8r-short-synth-cdc-20261216-n5aoax`。综合明细另发现两个原始 QSFP 侧带信号直接进入新快照，判为 CDC-1。现已在 TX 域各加两级同步，冻结正式候选 `cx-t510-8t8r-short-cdc-20261216-5Mi1Ay` 和同源增量分支 `cx-t510-8t8r-short-cdc-incr-20261216-4ogIp2`。仅这两条分支进入短测签核。第一版是定位对照。

现场采集脚本 `field/capture_60s.sh` 已预置第 4 条参数，先核对候选签核和三个现场工具哈希。离线验证：无授权标志返回 2，候选缺签核时返回 3，未进入设备路径。

第一次增量对照匹配 99.45% 单元，Vivado 却在回放参考检查点时因消息数据库缺失报 `Common 17-1999`，故无位流结论。已另外安排正式候选从原实现目录的 routed DCP 读入，并明示 `-messageDb vivado.pb`，独立目录 `cx-t510-8t8r-short-msgdb-20261216-sOMEXI`。标准完整实现同时保留。

截至 21:42，Gemini 的 `-04` 已自然结束，最终 WNS −1.631 ns、WHS +0.010 ns，51 个 setup 端点失败并跳过位流。新版构建独立继续。

## 22:01 交接给 Gemini

- 正式候选 `cx-t510-8t8r-short-cdc-20261216-5Mi1Ay` 完成综合并进入标准实现。综合 WNS +0.227 ns，TX → AXI 快照的 212 条路径（含请求）均识别为安全，QSFP 两条侧带为 CDC-3。综合的 8 项无时钟端点需以最终布局布线报告复核。原始记录 `cx-8t8r-latest-cdc-precheck-20261216-LjvoUa`。源快照 SHA-256 `88532e377ea3502a3a01cf51a78945d8f7142cdd6b344976d00822dfa1069590`。
- 同源两条增量都出现 `Common 17-1999`，截至交接仍在收尾。优先跟进标准实现，如时序仍失败，先定位真实同步路径与约束命中，再用独立目录做针对性收敛，保留旧结果。离线证据清单 `cx-8t8r-field-readiness-20261216-MblxWi/offline_evidence.json`、独立复测与 Tcl 审核都位于 81 的外部构建区。
- Gemini 收尾并留下最终 DCP、位流、最差时序、总线偏斜、CDC/DRC/路由以及内部无时钟与未约束端点的原始证据，明确遗留和例外。Codex 次日独立复核前停在离线，`a3-short-signoff.json` 仅在独立签核通过后生成。保持 A3、DETECTOR 待验收。

## 2026-12-17 Codex 复核

- Vivado 2025.1 重新打开 `5Mi1Ay` 的 routed DCP，提取全部 43 个负裕量端点。CH1 PFB 26 个，包括三段 DSP 级联到转置输入、转置输入到 BRAM。另有 DAC 16 个（14 个 URAM 出发、2 个 RFDC 终点），CH0 FFT 1 个。基线 WNS −0.048 ns、WHS +0.010 ns、0 无时钟／内部未约束端点、0 路由错误、0 严重 DRC。从原检查点单独执行的关键单元、时钟及绕线优化阶段仍报告 WNS −0.048 ns，输出目录 `cx-t510-8t8r-routeopt-20261217-pq61HK`。三段 DSP 逻辑占最差路径延迟 89%，直接从算术级联拆拍。[AMD Vivado 2025.1 物理优化](https://docs.amd.com/r/2025.1-English/ug904-vivado-implementation/Physical-Optimization)
- `t510_pfb2048_2x_fir.sv` 将 4 个乘积的两组 33 位有符号部分和各打一拍，再求最终 34 位和并沿用输出截位；有效位、索引、奇偶一起延迟。仅物理八路顶层启用。连续、间歇有效、复位重启及满幅激励下，新旧 PFB 输出按相差一拍逐值一致，共比较 8,178 拍（66 个帧起点）。当前冻结候选新增一次 TX 端寄存的 RF 启用信号，TX 发包仍立即响应同代次终止，11 步 XSim 回归通过。
- 路由 CDC 对比中，256 个 CDC-11 端点属于采样窗写入后的静态扇出。正式入口在逐路预热前写入并回读 CSR，之后固定至停机，每路两级同步。该项需在新构建中确认 4 ns 数据路径约束仍命中。3 条 DAC CDC-1 与旧同板版本一致，均为握手保持的写/读位经同步请求选通，数据路径约束 4 ns，暂停时钟及迟到回执用例通过。八条 RF 启用 CDC-10 来自未寄存的组合译码，已改源端寄存，后布线确认。其余告警明细保留，仍需审查新产生的路径。
- 回归模拟原先无论 `mrd` 字数都返回完整 CSR，掩盖了逐路时钟阶段只读 16 字却校验 `0x48/0x4C` 的问题。现逐路读 21 字且假设备按字数截取。用新固件模拟分别证明旧命令拒绝、新命令逐路通过。
- 新完整构建 `cx-t510-8t8r-pfb-pipe-20261217-yOszTj` 已启动。原始记录包括 `sim/sim.log`、`sim_epoch/sim_timescale.log`、`host_regression.log`、`offline_inputs.sha256` 和 `build_all.stdout`。收到用户继续通知后先查两条构建终态，再核对 DAC/FFT 剩余时序，以及 PFB 是否真正拆开。短测继续等合格位流、最终 CDC/DRC 和现场许可。

## 2026-12-17 终态签核

- 正式候选：`/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj`。Vivado 2025.1 完整实现退出 0，WNS/WHS 均 +0.006 ns，时序失败端点为 0；484,478 条网全部布通，无路由错误、严重 DRC、黑盒、内部无时钟及未约束端点。最终位流 SHA-256 为 `d6c60d3bd565f4001a49c96613e0a4a3f233d7a3ae6311985a2040385c9e5ec2`。35 项源文件与冻结快照吻合。可选 XSA 导出失败，现场加载所需的位流和既有 PS 初始化脚本均已查验。
- 最终 DCP 独立批次 `/home/dingjl/apertureforge/build/cx-8t8r-signoff-20261217-a3dLPK` 报 `ROUTED_CDC_AUDIT_PASS`。逐项复核 9 条差异，包括八路独立同步启动和一条复位复制改名。211 位握手快照、双向控制、256 条窗口配置、三条 DAC 握手的数据约束均命中，总线偏斜全部通过。保留原 CDC 告警分类及适用条件，见独立目录内的 `review.zh-CN.md`、`cdc_diff.txt` 和 `audit.log`。
- PFB 8,178 拍、8T8R XSim 11 步、主机 72/72 通过。签核 JSON 已存候选根目录，冻结范围包含现场入口和四份主机源文件。正式 `A3-60S` 预检退出 0，原始输出在独立目录的 `a3_60s_preflight.log`。使用已冻结的物理 8T8R 300 秒对照，正式入口用同步读。AIO 离线反例仍保留为禁止 AIO 实测的证据。
- 开跑前确认 81 的两块原板和端口可独占，八路 SMA 对应回环沿用各 10 dB 衰减，100GbE/RS-FEC 和散热无变化，现场人员可观察并停机。先前 8T8R 记录没有外置整板输入测量。现场须确认现用电源与配线、补齐板端输入电压／电流／功率的可用仪表及记录安排。确认后由用户明确授权临时加载 T510 位流和一次 60 秒窗口。上板前核对既有 KU5P 版本，保存当前配置。逐路启用，出现供电、失锁或复位异常即按电源规程停止。
- 本轮保持 `OFFLINE ONLY / BOARD NOT RUN`。60 秒短测通过后进入独立 300 秒，再进入 1,800 秒。A3、DETECTOR 仍待实测。

## 进入 60 秒窗口

1. 核对源文件冻结。最终布线无漏线，setup/hold slack 非负，严重 DRC、黑盒和内部未约束端点核查通过。复核 CDC，尤其 TX 到 AXI 的快照总线、请求和回执、DAC 迟到应答保护，以及样本窗口空闲编程。核实总线偏斜约束命中，固定位流、DCP 和报告哈希。
2. 在 81 运行 `node scripts/agent-brief.mjs --before A3-60S <候选构建目录>`，需返回 0。历史 300 秒的 24,000,000 帧、八条 RF 记录是同硬件配置的观察证据。当时旧收尾还剩 358 帧，沿用原记录。
3. 确认现场短测授权、同一 T510 和 KU5P、光路 RS-FEC、八条射频回环与衰减、整板输入功率和停机。按[电源规程](../docs/t510-power-trial-20261214.zh-CN.md)留存板端输入电压、电流、功率和负载记录。编程 T510 易失性位流并按既有现场脚本初始化 RFDC，复核 AXI `VERSION=0xAF510007`、`CAP_INFO=0x08080001`。KU5P 复核 `0xAF000016`，核对 XDMA 空闲。
4. 正式入口 `scripts/af_sync_multich.py`，参数 `--formal-a3 --rf-loopback-comb --expected-t510-version 0xaf510007 --n-ch 8 --physical-dac-banks 8 --duration-s 60 --min-duration-s 58 --max-duration-s 63 --min-rate-pps 78000 --max-rate-pps 82000 --expected-start-sample-idx 0 --expected-end-sample-idx 599999`。八个已有签名为 `0:100:500,1:200:500,2:300:500,3:400:500,4:500:500,5:600:500,6:700:500,7:800:500`。锁定同步读 NUMA 1、reader CPU 26、verifier CPU 28。登记实际 reader、verifier、KU5P VIO Tcl 哈希，新输出目录和新代次。先逐路开钟、配表及回读，最后统一起采。
5. 预期 4,800,000 帧与 600,000 个完整八路时刻，从 0 到 599999，RF 掩码 0x00FF，八路签名都通过。核对全链路计数、无窗内丢帧／复位／失锁、无新增不可纠 FEC。留存 `sysmon_live.jsonl`、整板输入功率、停流回读、两次 KU5P 零残余、进程回收和 D0。停机未确认时保留重开锁。60 秒通过后独立跑 300 秒，再跑新的 1,800 秒验收窗。
