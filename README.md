# ApertureForge

> **每次任务先读 [Gemini 开发与 Codex 审阅规范](GEMINI.md)**，再核对[两阶段任务书](docs/kids-continuous-milestones.zh-CN.md)与[最新交接](HANDOFF.zh-CN.md)。在 81 仓库运行 `node scripts/agent-brief.mjs` 可只读汇总。Mac 挂载目录可直接读文件。网页 Gemini 的[固定指令](tools/gemini/apertureforge/SKILL.md)只指向这些实时文件。

## 项目顶层路线规划（2026-12-18 用户定调，首要目标暂冻结）

ApertureForge 围绕 **MicroPhase AntSDR T510（ZU47DR）+ FNIC-KU5P + 100GbE + PCIe XDMA** 通用底座，正式确立以下三大分支格局（当前先完成声子 Phase 3 双线真实 RF 闭环基线验收，随后优先集中推进**分支 2B**）：

1. **最大主分支：8T8R 全工读出（`codex/linux-migration-20261209`）——【当前冻结】**
   - 单板 T510 8T8R 全工同时运行，8 路 × 1,000 谐振器 × 10 kHz 连续 TOD，作为大通道通用底座与长稳基准。独立工作树 `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`（`@ a6a021b`）保持冻结。
2. **高速声子读出优化（分化为两条独立子线，共用 100GbE / XDMA / FAST_IQ / 安全监控底座）**：
   - **子线 2A：THz 阵列非热声子线——【路线定型，暂冻结】**
     - 面向 THz 超导阵列非热声子响应，重点优化**同时读出的谐振器个数**（4–8 线 × 128–256 像元，目标 512–1,024 像元）与**同时读出线通道数**，KU5P 侧采用确定性匹配滤波与大容量跨线符合引擎，追求高像元密度、低功耗与零背压。
   - **子线 2B：极弱能量探测专用线——【下一步首要集中方向】**
     - 面向极弱能量超导声子/单光子探测，缩减单读出线谐振器个数（可选 **1–16 频点/线**，含 2–4 个共模噪声监测“暗频点”），最多 **2–4 条读出线**（单板 T510 即可）以 **1–4 MS/s** 高采样率送入 KU5P，将 KU5P 的 DSP48E2 / URAM 资源集中用于 **INT8 CNN-NPU 实时声子识别、共模干扰剔除、堆叠拆解与极弱能量精确提取**。

---

**接手项目**请先读[项目接手指南](HANDOFF.zh-CN.md)，其中有 Ubuntu 81 的路径、最新板卡状态和下一关。

**板卡参考资料**：新下载的微相 Demo 已补齐板载 25 MHz 到 161.1328125 MHz 的时钟配置及 QSFP28 IBERT 参考工程，见[资料索引](docs/fnic-ku5p-demo-reference.zh-CN.md)。

**当前主线（2026-12-09）**：基于低成本 KU5P 的射电／KIDs 单口 100GbE 通用底座，以及 KIDs 实时光子脉冲和声子事件提取。范围、分阶段验收和线速定义见[路线基线 v1.0](docs/core100g-kids-roadmap.zh-CN.md)。射电波束和 Stokes 作为底座回归应用。板级输入连接见[时钟核对](docs/board-clock-input.zh-CN.md)。

**2026-12-09 最新实板进展（`AF000006`）**：Core 1（CMAC + 运行时 RS-FEC）与 Core 2（322.266 MHz × 512 bit 可复用 IPv4/UDP 收发数据面 + 32 KB 原子 FIFO）已完成 `SIM`、`ROUTED`（`cx-core100g-base-20261209-07`，WNS `+0.064 ns`、WHS `+0.012 ns`、仅占 3.34% LUT / 1.77% BRAM / 0% DSP）与 FNIC-KU5P 实板 `BOARD` 验证（`cx-core100g-base-board-20261209-05`，保留 Si5338 第 4 组 RAM 配置、未写 Flash/NVM）。近端 PMA 下 RS-FEC ON 连续 60.0 s MTU 9000 实测完成 **82,218,812 帧 / 737.67 GB** UDP 净荷（**98.356 Gb/s 净荷、99.079 Gb/s 线速**）零丢包、零错误、零未纠码字；64 B 最小帧达 **99.21 Mpps**。目前 SRAM 停留在 `AF000006` Normal 外部模式（RS-FEC ON），用户已将 ConnectX-5 `ens9f0np0` 连至 KU5P 靠上 QSFP 口，下一步在 Ubuntu 81 关闭 `ens9f0np0` 自协商后即可验证外部 100GbE 实链路与主机双向收发。见[底座实测](docs/core100g-base-datapath.zh-CN.md)、[机器证据](reports/board-core100g-base-20261209.json)与[回环实测](docs/core100g-loopback.zh-CN.md)。

**2026-12-09 接续：M4 已进入科学路径验证，并迁移至 Ubuntu 81（Vivado 2025.1）。** 当前工作区含尚未提交的 M4 成果；Linux 重建进展、目录及操作入口见 [迁移记录](docs/linux-migration-20261209.zh-CN.md)与[机器证据](reports/linux-migration-20261209.json)。1024 天线双极化一束、接收科学流水线持续负荷、故障联测、Stokes/积分独立核已在 Linux 通过 RTL SIM；完整 CMAC 硬件和真实串行结果分别收集，不把下文历史 M2/M3 阶段状态当当前进度。M4 整体未验收，板级状态以上述最新上板记录为准。

继续开发已接通真实接收至一束全Stokes/K8积分/有限输出队列，32768包端到端RTL SIM通过；输出堵满/flush测试、reader与ring释放周期账本已补齐。复电压CMAC组合在Linux 125MHz ROUTED WNS +0.047ns，新增Stokes完整候选另行综合布线。接口、计数含义及未完成的对外字段见[Stokes输出契约](docs/m4-stokes-output.zh-CN.md)。

面向密布双极化射电阵列的 FPGA 后端架构与容量评估。[GitHub 仓库](https://github.com/Dingo-infinity2020/apertureforge-fpga)。

项目覆盖频率分片后的相干波束合成、规则 FFTT、非规则阵列 EPIC，以及它们共同依赖的网络接收、时间对齐、缓存和科学数据质量。名称不绑定 FPGA 型号，便于比较 KU5P、KU11P、KU15P 及其他平台。

## 当前范围

**最新验收（2026-11-04）：本轮 M2、M3 已完成，停在 M4 之前。** 2025.1完整真实CMAC＋GT串行测试4096包/98304字逐字通过，含20µs停顿；标准硬件配置125MHz ROUTED，WNS +0.030ns，17794 LUT/15926 FF/10 DSP/64 URAM/64.5 BRAM36，零黑盒、CDC unsafe/unknown及严重DRC。接收RTL长测与post-route功能网表证据已齐。已验证配置为12bin/T8/5槽，名义科学输入30.72Gb/s；13bin同缓存突发拒收3包。原250MHz/10Mpps未达到，板级/DDR/SDF/科学核未验证。逐项结论见[最终验收](reports/phase2-m2-m3-acceptance.zh-CN.md)和[机器摘要](reports/phase2-cx-m3.json)。

下面带时间的状态为开发过程历史记录，授权阻塞与RUNNING已由上述终态取代。

2026-11-04：**第一阶段验收完成；M2所测12bin接收配置验证证据已齐，M3数字组合验证推进中，完整GT串行验证仍受模拟器规模限制，未进入M4科学核。** 不可停顿入口、CDC和真实ring/RAM通过RTL长测、配置切换及4096包/98304字布线后功能网表比对。真实单CMAC/四GT组合125MHz ROUTED通过（WNS +0.105ns、WHS +0.014ns），15092 LUT、15701 FF、10 DSP、64 URAM、64.5 BRAM36，零黑盒/route errors/DRC Error或Critical；ring已用满URAM。13bin同缓存首burst空间拒收；原20bin/T2/250MHz/10Mpps目标仍未通过。

新鲜复核的真实CMAC串行peer为226930实例，当前XSim BASIC上限50000，仿真引擎拒绝启动；这与已可用的CMAC IP综合授权不同。IP内部2项CDC-10原始告警仍保留，M3不能写整体验证PASS。器件级GT/参考引脚已约束，板卡映射仍未验证；未上板、未开发RFSoC。源hash、构建目录与验收逐项审计见[Codex最新记录](reports/phase2-cx-m3.zh-CN.md)、[机器证据](reports/phase2-cx-m3.json)及[opencode历史交接](reports/phase2-oc-20261103.zh-CN.md)。

- 1024 个物理天线，双极化，共 2048 路电压。
- 可调谐范围 0.5–1.5 GHz；同时处理带宽优先 200 MHz，扩展 500 MHz，1 GHz 为对照。
- 新架构假设 RFSoC 完成 PFB/FFT，随后重新量化成 I/Q 各 8 bit，通过交换网络进行 corner turn。**本项目不开发RFSoC**，只用其数据格式、速率和到包节奏作为KU5P测试输入。
- 已有 FNIC-KU5P：`xcku5p-ffvb676-1-i`，两个 QSFP28，只有一个硬核 100G MAC/PCS。
- KU15P 尚未选板，主方案暂按 2×100G 假设预算；器件级四个硬核不等于板卡四个可用端口。KU5P 双口聚合、KU15P 四口均已移出默认容量表。
- **重点工作包 AF-000：输入频率分片/pacing合同、KU5P时间重排与有界ring buffer评估。** 输入端只建模，不实现RFSoC前端；先验证接收与缓存开销，再确定算法可持续带宽。

持续负荷补充：同12bin接收RTL在128块32768包/786432字RTL测试中通过，含每8块一次20µs停顿，共16次，入口峰值仍3833字。长测试台的32位ps调度溢出已复现/修复，错误激励记录保留并排除出容量结论；不把该RTL长测当完整CMAC或网表PASS。

最新网表补充：12bin的`pipeline-08/netlist_verification_04`已在正确unisims功能库下完成4096包/98304字比对，周期和缓存峰值与RTL相同；SDF未做。M3仍缺完整真实CMAC串行功能验证，当前在全新`serial_peer_verification_02`复核授权状态。

03:11授权复核已结束：全新真实CMAC串行测试仍因226930实例超过BASIC 50000上限而未能启动。**M3未完成、M4未开始**；接收链在所测12bin配置的独立验证证据已齐，原250MHz/10Mpps目标仍未通过。

2025.1迁移已开始：同一份RTL重新生成CMAC/IP，完整真实GT串行仿真引擎已经启动，标准硬件配置正在重建，M3尚未验收。2026.1下10/12bin数字边界测试均已完整PASS。当前进展以[2025.1迁移记录](reports/phase2-v2025-migration.zh-CN.md)及[对应机器摘要](reports/phase2-v2025-migration.json)为准。

按用户要求优先优化实例数量：FAST_SIM_MODE未减少完整串行计数；GT quad单独94889。改用真实CMAC的受支持并行SERDES接口做独立数字验证，两个CMAC加完整接收链实际降至**37121实例（−83.64%）**，当前授权可启动。4096包数字功能测试仍在运行，未报PASS；GT串行/PLL/物理复位不在此测试覆盖范围。详见[实例优化实测及边界](reports/phase2-cmac-instance-optimization.zh-CN.md)与[独立机器证据](reports/phase2-cmac-instance-optimization.json)。完整串行M3缺项保留，不把购买更高授权作为默认下一步。

## 阅读入口

- [M4科学核详细计划（Vivado 2025.1，仅规划，未启动）](docs/m4-plan-vivado-2025.1.zh-CN.md)：资源/缓存关口、完整波束/二维FFTT/EPIC、真实接收组合和逐项验收。

- [Codex当前M2/M3记录](reports/phase2-cx-m3.zh-CN.md)、[当前机器证据](reports/phase2-cx-m3.json)、[入口与CDC合同](docs/phase2-ingress-design.md)、[真实CMAC shell复现](docs/phase2-cmac-shell.md)
- [历史组合结果](reports/phase2-core.zh-CN.md)、[opencode 执行记录](reports/phase2-oc-20261103.zh-CN.md)、[第三批解包结果](reports/phase2-parser.zh-CN.md)、[第二批](reports/phase2-control.zh-CN.md)、[首批历史结果](reports/phase2-progress.zh-CN.md)、[历史机器证据](reports/phase2-progress.json)
- [组合接收核接口与复现](docs/phase2-receive-core.md)
- [完整帧解包接口与复现](docs/phase2-parser.md)、[ring事务控制](docs/phase2-ring-control.md)
- [环境与依赖实查](docs/phase2-environment.md)、[独立模块接口与复现](docs/phase2-independent-modules.md)
- [第二阶段详细计划：RTL、综合与布局布线](docs/phase-2-plan.zh-CN.md)（恢复执行）
- [第一阶段实施进度与证据](reports/phase1-progress.md)
- [第一阶段决策报告](reports/phase1-decision.zh-CN.md)、[逐项验收审计](docs/phase1-acceptance-audit.zh-CN.md)
- [事件模型语义](docs/event-model-contract.zh-CN.md)、[网络结果](reports/phase1-transport.md)、[环形槽扫描](reports/phase1-ring.md)
- [512块持续轨迹](reports/phase1-sustained.md)、[原始槽/到包累加/DDR比较](reports/phase1-buffer-comparison.md)
- [输入与硬件契约](docs/input-and-hardware-contract.zh-CN.md)、[AFP1包格式](docs/packet-contract-v1.zh-CN.md)
- [第一阶段任务目标与验收清单](docs/phase-1-objectives.zh-CN.md)
- [架构、器件选择与容量推导](docs/feasibility.zh-CN.md)
- [综合、实现和科学验证计划](docs/benchmark-plan.zh-CN.md)
- [RFSoC 频率分发与接收缓存重点方案](docs/corner-turn-and-buffer.zh-CN.md)
- [资料来源与证据边界](docs/sources.md)
- [可修改的场景参数](config/scenarios.json)
- [自动生成的容量表](reports/capacity.md)

## 重算

需要 Node.js，无额外依赖：

```powershell
node scripts/capacity.mjs
node scripts/transport-budget.mjs
```

第一阶段完整离线复现入口为 `node scripts/run-phase1.mjs`，包含测试、预算、事件矩阵、512块全目的地接收轨迹、包长对照和缓存比较，可能运行数分钟；决策/验收证据生成命令为 `node scripts/finalize-phase1.mjs`。本轮已完整运行核心流程，补入包长对照后又以 `--reuse-verified-sustained` 运行统一入口；该选项仅在模型/配置内容hash和全目的地覆盖检查均一致时复用刚完成的512块证据。记录见 `reports/phase1-reproduction.json`。

容量结果写入 `reports/capacity.json` 和 `reports/capacity.md`，包级预算写入 `reports/transport.json` 和 `reports/transport.md`。修改 `config/scenarios.json` 可调整带宽、位宽、PFB 过采样、频率通道数、波束数、网格和缓冲窗口。DSP 模型故意保留可审查的通用算术假设；后续应以对应 RTL 的实测资源与吞吐替换。包级模型还会检查报文开销造成的源端/接收端超载；平均科学载荷表不能代替该检查。

## 与已有项目的关系

已有 `D:/work/KU5P_FX_Accelerator` 继续维护现有 FX、PCIe 和板卡联调。ApertureForge 单独维护新架构的规划和容量评估；本轮只读取旧工程资料。原始 RFSoC 工程和厂家资料不复制进本项目。初始规划已同步至上述 GitHub 仓库 `main`；许可证待项目所有者选择。
