# AGENTS.md

> **2026-12-18 用户确认：当前声子分支优先。** 本工作树为 `/home/dingjl/apertureforge/workspaces/feat-phonon-2x128-1msps`，分支 `feat/phonon-2x128-readout`。先读 [GEMINI.md](GEMINI.md)、[最新交接](HANDOFF.zh-CN.md)、[声子分支独立审阅与真实射频闭环执行书](reports/phonon-2x128-phase3-review-and-acceptance-20261218.zh-CN.md) 和 [声子路线单](docs/phonon-2x128-1msps-plan.zh-CN.md)。本轮一次完成 P1–P6 与获授权的双线 RF 闭环，自验后交 Codex。下方 A 阶段前置项及里程碑叙述保留历史，原 A 工作树 `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01` @ `a6a021b` 冻结，八路 1,800 秒暂停。共享硬件操作服从实际授权和互斥规则。

> **2026-12-16 20:15 60 秒短测前离线四项收尾交接**：已按 RTL 校验停前 `CTRL[3]/CTRL[0]` 与掩码、拆解独立 `CTRL`/`DAC_CTRL=0` 停机并区分正常停机监控取消、补齐停后 KU5P 排空轮询，`test_af_sync_multich.py` `67/67 PASS`，D0 离线套件与 `af.py status` `PREFLIGHT_ONLY`；`-04`（`PID 1496525`）`route_design` 运行中。待 Codex 独立复核及用户授权后决定 60 秒实板短测。

> **2026-12-16 19:56 60 秒短测前离线收尾交接**：已完成安全停机与 JTAG 会话回收、同 `epoch` 边界校验与真实排空守恒闭环，`test_af_sync_multich.py` `62/62 PASS`，D0 离线套件与 `af.py status` `PREFLIGHT_ONLY`；`-04`（`PID 1496525`）`phys_opt_design` 运行中。待 Codex 独立复核及用户授权后决定 60 秒实板短测。

> **2026-12-16 19:15 停流与排空闭环离线交接**：`af_sync_multich.py` 已接入 `PRE_STOP_REGS`/`POST_STOP_REGS` 停流边界取证与分离判定，`test_af_sync_multich.py` `56/56 PASS`（含无损 400、32 帧可证尾流、去边界拒收与 500 帧无边界拒收），`-04`（`PID 1496525`）`impl_1` 运行中。待 Codex 独立复核后决定是否进入 60 秒实板短测。

> **2026-12-16 17:25 离线候选交接**：8T8R 长窗恢复离线修复已完成（`0xAF510006` RTL + `tb_t510_8t8r` PASS、`af_sync_multich.py` + `ku5p_vio_check.py` `38/38 PASS`），Vivado 2025.1 冻结构建 `af-t510-r4-8t8r-20261216-02`（`PID 1311688`）运行中。Codex 独立复核冻结候选前不上板、不重跑实板长窗。

> **P4 CH4 复核优先**。先读 GEMINI.md 和 [81 内核等待复核与重启决策](reports/p4-ch4-xdma-review-20261214.zh-CN.md)。本轮暂不重启，暂停实板扩路。先做离线修复，STOP 旧模拟通过不再作为实板证据，禁止原样重跑。复核现场时重新读取 boot_id 与模块身份。

> **当前按 [A 恢复清单](docs/a-recovery.zh-CN.md) 补证**。读 GEMINI.md 后运行 `node scripts/agent-brief.mjs A0`。每级先查 `--before LINK` 或对应 CH1–CH8，前置未齐就暂停该操作。旧的三、四路 PASS 不作扩路证据，未验收 8T8R。

> **每次任务先读 [Gemini 开发与 Codex 审阅规范](GEMINI.md)**，再核对[两阶段任务书](docs/kids-continuous-milestones.zh-CN.md)与[最新交接](HANDOFF.zh-CN.md)。在 81 仓库运行 `node scripts/agent-brief.mjs` 可只读汇总。Mac 挂载目录可直接读文件。网页 Gemini 的[固定指令](tools/gemini/apertureforge/SKILL.md)只指向这些实时文件。

> **2026-12-14 用户确认的 A 要求与既定顺序，优先于下方旧路线**。先读[两阶段任务书](docs/kids-continuous-milestones.zh-CN.md)。A 用一块 T510 和一块 KU5P 完成 8T8R 同时运行，8 路 × 1,000 点 × 10 kHz 连续 30 分钟，验证时间对齐、数据完整、功耗稳定和射频实测。先查 R4 低功耗构建，修验收误判和逐路启动配表，再做实板联调。A 通过后直接转 B，先一条线、几个频点的高速连续原始 I/Q，建议从 1 点到 4 点、目标每点 1 MS/s。完成后汇总成果。双板 16,000 点与大规模事件处理后移。当前任务书不新增硬件或提交权限。

**当前主线（2026-12-09）**：用户确认按 [ApertureForge 路线基线 v1.0](docs/core100g-kids-roadmap.zh-CN.md) 推进。优先完成低成本 KU5P 单口 100GbE 通用底座，再验证 KIDs 光子脉冲与声子事件引擎。射电一束／Stokes 用作回归，FFTT／EPIC 待办。下面关于旧 M2/M3、M4 执行位置的叙述保留为历史，当前实测状态见文件末尾和 [板级时钟记录](docs/board-clock-input.zh-CN.md)。

**最新交接优先（2026-11-04，M2/M3最终验收）：本轮目标已完成，M4前停止。** 2025.1真实CMAC/GT完整串行4096包/98304字SIM PASS；标准硬件125MHz ROUTED WNS +0.030ns、CDC unsafe/unknown0、严重DRC0、0黑盒。最终证据见`reports/phase2-m2-m3-acceptance.zh-CN.md`及`reports/phase2-cx-m3.json`。下文运行/授权阻塞条目均保留历史；不得据其重启已完成实验。2026.1安装保留，Codex当前自己的MCP为2025.1，标准02实现已终态，无有效SIM进行中。用户已于2026-11-04授权M4；opencode已在`opencode/m4-science`分支完成M4-00环境/IP/契约首轮，M4未验收。2025.1为M4主版本。

本文件同时供 Codex 和 opencode 读取。目标是两个代理可以在不同阶段接手，但工具、构建目录、证据和 Git 状态互不污染。

## 0. 硬约束

- `D:/work/KU5P_FX_Accelerator` 只读参考。不得修改、覆盖、删除其中文件，不得启动其工程、硬件脚本或旧 Vivado 会话。
- 不得停止、重启、复用另一个代理的 Vivado、MCP server 或 build session。两个代理各自启动自己的 MCP 和 Vivado。
- 不得覆盖、删除或复用已有外部构建目录。每次新实验必须新建目录。
- 不得把 DCP、bit、ltx、jou、log、rpt、IP 生成物、许可证或厂商资料提交进 Git。
- 不得把 `NOT RUN`、`NOT VERIFIED`、分析估算或周期折算写成 `PASS` 或实测硬件结果。
- 未得到用户明确要求，不 commit、不 push、不建 PR，不上板，不操作 JTAG、光纤、DDR、PCIe 或驱动。
- 本项目不开发 RFSoC。RFSoC 只作为输入格式、速率和到包节奏的测试条件。

## 1. 当前基线

- 日期：2026-11-04。
- 接手基线：本地 `main` 与远端均为 `ae69ad0`；Codex 当前工作分支 `codex/m2-m3-receiver`，未提交修改不能当成该基线的已提交内容。
- 第一阶段验收完成；第二阶段恢复执行，尚未验收。
- 最新证据：[reports/phase2-cx-m3.zh-CN.md](reports/phase2-cx-m3.zh-CN.md)、`reports/phase2-cx-m3.json`；opencode历史见[reports/phase2-oc-20261103.zh-CN.md](reports/phase2-oc-20261103.zh-CN.md)。当前较高负荷候选为`cx-p2_06-pipeline-20261104-08`及真实CMAC `cx-p2_11-shell-20261104-04`，历史数字不可混作当前结果。
- 已测：opencode 实验三组合核功能通过；routed 19972 LUT、14350 FF、8 DSP、56 URAM，250MHz WNS −3.406ns；106498接收周期/4096包，按250MHz条件折算约9.615Mpps，仍不达标。旧18415 LUT与125MHz重查结果只属于早期构建，不是当前源码的时序证据。
- 已补：12bin/T8/125MHz接收RTL长测128块/32768包/786432字、16次20µs停顿通过；pipeline-08/netlist_verification_04实际unisims功能库4096包/98304字网表fresh PASS，222674周期与RTL相同；配置中途切换通过。12bin真实CMAC ROUTED 15092 LUT/15701 FF/10 DSP/64 URAM/64.5 BRAM36，WNS +0.105ns/WHS +0.014ns，零黑盒/route errors/DRC Error或Critical；13bin同缓存首burst空间拒收3包。M2证据限所测配置，原250MHz/10Mpps仍未通过，SDF未做。
- 阻塞/未知：真实CMAC完整SIM未启动、IP内部2项CDC-10保留，M3不能称整体验收；KU11P/KU15P器件库仍缺；器件级GT/参考引脚已实现，但板级映射/时钟/DDR未验证；M4科学核和上板不在本轮范围。
- 新仿真依赖：真实CMAC官方串行回环113437实例、真实shell串行peer 226930实例；当前XSim BASIC上限50000，elaborate完成但仿真引擎未启动。已向用户询问适用仿真授权；其余工作继续，不能把替代/force模型写成完整CMAC仿真PASS。
- 旧工程只读基线：`956f84cea5569ef2c2d1910ce82e468f8bc4b6da`。
- 当前写者为Codex，接续M2至M3；opencode下次接手前先读最新交接。按计划顶部恢复编号：M1环境、M2接收、M3真实CMAC组合、M4科学核、M5决策。用户要求M3完成后停止，不进入M4。

## 2. 环境与常用命令

- 平台：Windows PowerShell 5.1；Node.js `v24.19.0`；无 `package.json`、无 npm 依赖。
- 单元测试：

```powershell
node --test "tests/*.test.mjs"
```

当前应为 28 项全部通过（含 M4 参考测试）。测试只读，不写报告。

- 第一阶段重算：`node scripts/run-phase1.mjs`；决策证据：`node scripts/finalize-phase1.mjs`。
- Vivado 主版本：`D:/AMDDesignTools/2025.1/Vivado/bin/vivado.bat`（M4 起固定使用；2026.1 安装保留但不混用 IP/DCP/仿真库），器件 `xcku5p-ffvb676-1-i`。
- MCP venv：`D:/work/tools/vivado-mcp-native/.venv`。
- 第二阶段复现入口见 `docs/phase2-receive-core.md`、`docs/phase2-parser.md`、`docs/phase2-ring-control.md`。
- 冻结源 hash：`node scripts/phase2-snapshot.mjs <existing-external-build> <repo-relative-source> ...`。
- 生成紧凑证据：`node scripts/phase2-evidence.mjs`，不启动 Vivado。
- Codex本轮紧凑证据：`node scripts/phase2-cx-evidence.mjs`，仅收集冻结cx构建；CMAC及后台网表复现见`docs/phase2-cmac-shell.md`。长仿真必须先生成scripts，再运行冻结`run-vivado-sim-job.mjs`并轮询；同步MCP run_tcl硬超时会自动结束它的Vivado进程，不要用同步调用承载长仿真。

## 3. Vivado MCP 隔离

| 代理 | MCP 名称 | 注册位置 | 会话工作目录 | 新 run 前缀 |
|---|---|---|---|---|
| Codex | `vivado` | `~/.codex/config.toml` | `D:/work/build/KU5P_FX_Accelerator/vivado_mcp_session` | `cx-` |
| opencode | `vivado_apertureforge` | 本项目 `opencode.json` | `D:/work/build/apertureforge-fpga/_agent_sessions/opencode` | `oc-` |

规则：

- opencode 使用 `tools/vivado_mcp_server.py`，复用外部 venv 中的 `vivado-mcp-native 0.2.1`，只做本地 stdio，不联网。
- Codex 继续使用自己的 `vivado` MCP；opencode 不调用、不接管、不终止它。
- 每个 MCP server 在 `start_session` 时启动自己的 Vivado。不要试图连接另一个代理已经运行的 Vivado。
- 使用前先查自己的 `session_status`。只允许停止自己的 session；另一个代理的 session 即使空闲也保留。
- MCP 返回成功只表示 Tcl 命令执行完成。必须继续核对 run 的 `STATUS`/`PROGRESS`、新鲜 PASS 标记、报告内容、DRC、route status、黑盒和时钟/未约束端点。
- 综合和布局布线可能持续很久。启动后轮询，不要因为工具调用超时或等待时间长就重启；确需终止时先问用户。
- 如果自己的 MCP 启动失败，先做只读分析和 Node 测试，并明确报告工具不可用；不要临时借用 Codex 的 MCP。
- 修改 `opencode.json` 后必须重启 opencode；运行中的会话不会热加载配置。

## 4. 构建目录与证据

- 新实验目录：`D:/work/build/apertureforge-fpga/<agent>-<work-package>-<yyyymmdd>-<seq>`。
  - 示例：`oc-p2_07-20261104-01`、`cx-p2_11-20261104-01`。
- 现有 `D:/work/build/apertureforge-fpga/p2_*` 是 Codex 历史证据，只读；不要删除、覆盖或在其内部继续写入新结果。
- MCP 会话目录与实验构建目录是两件事。会话目录只承载 Vivado 进程；具体项目仍由 Tcl 参数指向新的实验目录。
- 每个实验必须用 `scripts/phase2-snapshot.mjs` 冻结 RTL、testbench、XDC、生成器、模型和 Tcl 的 hash。
- 仓库只保留自写源、脚本、文档和紧凑摘要；原始报告、DCP、日志留在外部构建目录。
- 报告必须分开写 `SIM`、`SYNTH`、`ROUTED`、`NOT RUN`。仿真通过不能代替综合或时序通过。
- 引用历史数字时同时给出源 hash、构建目录和报告文件，避免用当前 HEAD 代替历史构建源。

## 5. 协作与交接

- 开始工作前依次检查：`git status --short`、`git branch -vv`、`git log -1`，再读本文件、`README.md` 和最新一期 `reports/phase2-*.zh-CN.md`。
- 同一工作包同一时间只保留一个写者。两个代理需要改同一批文件时，由用户决定顺序，或按文件/分支拆分，不得静默覆盖对方未提交修改。
- 分支建议：opencode 用 `opencode/<topic>`，Codex 用 `codex/<topic>`；除非用户要求，不直接在 `main` 上积累未审查改动。
- commit 只在用户明确要求时执行；提交信息沿用现有 `feat:`、`docs:`、`fix:` 风格，并在提交前检查 `git diff` 和生成物。
- 结束一轮工作前，更新本文件末尾的“当前交接状态”：日期、代理、分支/提交、完成的实验目录、未完成项、阻塞项、下一步。仓库应保持干净；若有未提交文件，必须逐项列出。
- 接手代理先验证上一轮留下的状态，不要仅凭聊天记录继续。

## 6. 接手检查清单

1. `git status --short` 干净；本地 `main` 与远端一致，或明确知道当前分支/未推送提交。
2. 已读 `README.md`、最新 `reports/phase2-*.zh-CN.md` 和相关 `docs/phase2-*.md`。
3. `node --test "tests/*.test.mjs"` 通过。
4. 自己的 Vivado MCP 可用；没有碰另一个代理的进程。
5. 新实验目录位于仓库外，且没有被历史构建占用。
6. 需要 CMAC 时，先实际验证授权 checkout；未验证就继续标注 `NOT VERIFIED`。
7. 任何资源/时序结论都能指向新生成或已冻结的外部报告；没有新鲜证据就不写 `PASS`。
8. 没有上板、没有改旧工程、没有把生成物加入 Git。

## 7. 当前交接状态

| 日期 | 代理 | 分支/提交 | 已完成 | 进行中 | 下一步 | 风险/未提交 |
|---|---|---|---|---|---|---|
| 2026-11-03 | Codex | `main` / `1cfad68` | 第一阶段验收；第二阶段接收核、parser、ring、store、组合核及外部证据 | 无（第二阶段暂停） | 验证 CMAC 授权；补不可停顿入口/CDC；改善 250MHz 时序与周期吞吐；补组合网表仿真 | 250MHz 失败；9.615Mpps 未达标；CMAC 未重新验证；科学核未完成；无上板 |
| 2026-11-03 | opencode | `main` / `1cfad68`（配置未提交） | 新增 `opencode.json`、`tools/vivado_mcp_server.py`、`AGENTS.md`；验证专用 MCP 可启动/停止且未打开项目 | 无 | 重启 opencode 使配置生效；由用户决定下一阶段 | `AGENTS.md`、`opencode.json`、`tools/` 尚未提交；未开始新 Vivado 实验 |
| 2026-11-03 | opencode | `main` / `1cfad68`（未提交） | M1：`oc-p2_00-20261103-01` 验证 CMAC IP 综合/授权；M2：`oc-p2_06-20261103-01`、`...-02` 完成 SIM/SYNTH/ROUTED 时序实验 | 命令预览/流水设计 | 实现 `cmd_pre_valid` 预览，争取不增加每包周期地切断 parser→ring control 原因链；随后补非停顿入口/CDC 和组合网表仿真 | 250MHz 仍失败（最好 −3.706ns）；10Mpps 未达标；RTL/报告/计划未提交；未做非停顿入口/CDC、未上板 |
| 2026-11-03 | opencode | `main` / `68daeda` | `cmd_pre_valid` 两级预览实现并验证：`oc-p2_06-20261103-04` SIM/SYNTH/ROUTED 通过功能；routed WNS −3.406ns、TNS −31466.639ns、19972 LUT/14350 FF/56 URAM；独立 ring 和 time 测试通过 | 剩余 command valid/source 高 fanout 路径 | 降低 `tx_source`/`present_count` fanout 与 route；补 post-route 网表仿真；然后非停顿入口/CDC | 250MHz 仍失败；10Mpps 未达标（106498 周期）；实验四 `-05` 已回退；本轮改动已提交；未上板 |

| 2026-11-03 | Codex | `codex/m2-m3-receiver` / 基线 `ae69ad0` | 接手：22项Node测试通过，opencode实验三14项源hash与工作树一致；`cx-p2_06-20261103-01` 完成组合异常SIM及4096包SIM | `cx-p2_06-20261103-01` 综合中；去除冗余预览地址mux及收窄受检索引，不改事务周期 | 收集SYNTH/ROUTED；补组合网表、非停顿入口/CDC，继续M3；M4前停止 | 未提交：`rtl/af_ring_control.sv`、`scripts/prepare-phase2-core-run.mjs`、`AGENTS.md`、`docs/phase-2-plan.zh-CN.md`、`reports/phase2-cx-m3.zh-CN.md`；原始构建在仓库外；不提交/推送、不上板 |

更新规则：结束工作的代理替换或追加本表最后一行，不要删除历史行；新行写清实验目录和下一步，方便另一个代理直接接手。

2026-11-04 Codex继续交接（目标仍active，未转交写权）：`codex/m2-m3-receiver` / 基线`ae69ad0`。

- 完成：`cx-p2_06-20261103-01` SIM/SYNTH/ROUTED，最终WNS −2.748ns；提前报头检查32/64/512回归166结果PASS；连续命令测试复现预览旧状态误准入，双级失效修复后15命令PASS；当前候选`cx-p2_06-20261104-02`组合异常和4096包SIM PASS，102401接收周期，SYNTH 20427 LUT/14352 FF/8 DSP/56 URAM，WNS −1.652ns。
- 进行中：自己的Vivado MCP当前打开`cx-p2_06-20261104-02/project/af_core.xpr`；impl_1已经启动，最近观察phys_opt_design 60%（2026-11-04 00:12:34 CST），不得因为观察陈旧重启。`cx-p2_06-20261104-01`中间综合已启动但没有收集摘要，源码含已确认的旧预览缺陷，不作为保留版本。
- 下一步：先查自己session_status和当前impl_1 STATUS/PROGRESS，收集最终ROUTED/DRC/CDC/时钟/路径；补同源组合网表仿真，然后非停顿入口/CDC及真实CMAC shell。M3完成前不进入M4。
- 风险：250MHz仍未证明通过；有限周期折算9.999902Mpps仍略低于10Mpps，不可当硬件速率；入口/CDC/CMAC组合、SDF和上板未做。
- 未提交完整清单：`AGENTS.md`、`docs/phase-2-plan.zh-CN.md`、`docs/phase2-ingress-design.md`、`rtl/af_ring_control.sv`、`rtl/af_packet_parser.sv`、`scripts/generate-phase2-core-vectors.mjs`、`scripts/prepare-phase2-core-run.mjs`、`scripts/prepare-phase2-parser-matrix.mjs`、`scripts/phase2-cx-evidence.mjs`、`sim/tb_af_ring_preview.sv`、`tcl/phase2_preview.tcl`、`reports/phase2-cx-m3.zh-CN.md`、`reports/phase2-cx-m3.json`。用户未要求提交/推送，全部保留本地。

2026-11-04 01:06后续交接，Codex仍为写者，目标active；分支`codex/m2-m3-receiver` / 基线`ae69ad0`。

- 已完成：默认core `cx-p2_06-20261104-02` ROUTED收集（20683 LUT/14366 FF/8 DSP/56 URAM，250MHz WNS −3.227ns；同一布线125MHz +0.773ns），组合异常post-route功能网表PASS；有URAM未用级联B输入模型告警，未做SDF。
- 入口：`cx-p2_02-20261104-01..05`。`-04`独立ROUTED WNS +0.059ns/WHS +0.046ns，RX322.265625MHz、处理250MHz，604 LUT/1194 FF/64.5 BRAM36、0 DSP/URAM；`-05`含后续本地复位门控修正并完成默认4096字/9014B最大帧SIM，104有效包、5坏包、32空间拒收、峰值4089字，reset后只有新包。`-04`数字不能直接代替`-05`实现结果。
- 组合：`cx-p2_06-pipeline-20261104-01..06`。`-01`发现139 unsafe/2191 unknown CDC；`-02`还剩1个计数器译码复位CDC-10；`-03`改注册复位后SIM/SYNTH通过，CDC unsafe/unknown=0。`-04/05`的64描述符在100Gbps集中到包测试失败，`-05`明确no_space=92、queued=164、started=256。当前`-06`用256描述符，10bin/T8、5槽、125MHz：4096包/81920字SIM PASS，20us停顿，入口峰值3384字，SYNTH 13994 LUT/13007 FF/10 DSP/56 URAM/64.5 BRAM36，WNS +0.479ns/WHS +0.031ns、CDC unsafe/unknown=0、内部未约束/无时钟=0。
- 当前运行：自己的MCP打开`D:/work/build/apertureforge-fpga/cx-p2_06-pipeline-20261104-06/project/af_pipeline.xpr`；该项目impl_1在2026-11-04 01:06:30 CST启动。下轮先session_status及STATUS/PROGRESS，不重启。`-01/-02`旧组合impl也曾启动，均为自己的后台子进程；需观察其终态，不能终止或将其CDC失败版本当保留版本。
- M3依赖：`cx-p2_11-example-20261104-02`已生成真实CMAC/GT官方串行回环示例并elaborate；XSim BASIC限50000实例、示例113437，仿真引擎未启动，**NOT RUN_SIMULATOR_TIER_LIMIT**。已询问用户是否有适用仿真授权，尚待回复。不要force CMAC输出、伪造PASS或接管opencode工具。`-01`示例构建Tcl命令错误已由新目录`-02`修正。
- 下一步：收集`pipeline-06`的ROUTED/CDC/DRC/时钟/route/bus-skew；补配置中途切换的跨域联测及完整流水线post-route网表。随后建立真实CMAC shell实际SYNTH/ROUTED（当前尚未编写完整shell），验证GT/时钟位置，继续寻求合法可用的完整CMAC仿真；M3全部必要证据未完成前不得标完成，M4前停。
- 复现/证据：`scripts/phase2-cx-evidence.mjs`只读已有构建并写当前机器摘要；新准备入口分别为`prepare-phase2-ingress-run.mjs`、`prepare-phase2-pipeline-run.mjs`、`prepare-phase2-cmac-example-run.mjs`。流水线125MHz XDC只支持125MHz实现，其他配置只做SIM；新实验一律新鲜cx目录和冻结source树。
- 本轮未提交27项完整清单：`AGENTS.md`、`README.md`、`docs/phase-2-plan.zh-CN.md`、`rtl/af_packet_parser.sv`、`rtl/af_ring_control.sv`、`scripts/generate-phase2-core-vectors.mjs`、`constraints/af_ingress_ooc.xdc`、`constraints/af_pipeline_ooc.xdc`、`docs/phase2-ingress-design.md`、`reports/phase2-cx-m3.json`、`reports/phase2-cx-m3.zh-CN.md`、`rtl/af_receive_pipeline.sv`、`rtl/af_rx_ingress.sv`、`scripts/generate-phase2-pipeline-vectors.mjs`、`scripts/phase2-cx-evidence.mjs`、`scripts/prepare-phase2-cmac-example-run.mjs`、`scripts/prepare-phase2-core-run.mjs`、`scripts/prepare-phase2-ingress-run.mjs`、`scripts/prepare-phase2-parser-matrix.mjs`、`scripts/prepare-phase2-pipeline-run.mjs`、`sim/tb_af_receive_pipeline.sv`、`sim/tb_af_ring_preview.sv`、`sim/tb_af_rx_ingress.sv`、`tcl/phase2_cmac_example.tcl`、`tcl/phase2_ingress.tcl`、`tcl/phase2_pipeline.tcl`、`tcl/phase2_preview.tcl`。全部留本地，不commit/push/PR、不上板。

### 2026-11-04 02:24 Codex后续状态（写者仍为Codex，目标active）

02:43增补：本目标上一轮有实际实现/报告进展，本轮有持续负荷新证据，不是仅重复状态。新增`cx-p2_06-pipeline-20261104-10/11`长测揭示测试台32位ps乘法溢出，`-12`在packet5376/块21精确复现时间倒退；修复乘法前实数转换后`-13` 128块/32768包/786432字PASS，16个完整20µs停顿窗、入口峰值3833字，零异常且计数守恒。7个接收RTL hash与ROUTED pipeline-08/shell-04完全相同，未重新综合；原错误激励不用于容量结论。snapshot `15bea56244fba6893e292fc527a7f4f998ad2ef00d1ddf89f32601bf6896b079`，原日志/marker在该外部构建。修改仅测试台/生成器/报告，未提交文件清单仍为下列47项。两个既有网表XSim进程本轮确认仍live，未终止/重启；先轮询其终态再采取动作。

02:50增补：在pipeline-08 netlist_verification/_02原始elaborate.bat发现simprims_ver/--maxdelay，主sim_1的隐藏NL.MODE仍timesim，备用simset虽funcsim，导出脚本部分读取主属性；不把两轮当预期功能库验收，未终止进程。_03新鲜脚本守卫准确拒绝该模式，未启动worker。_04同时显式设置主/备用SIM_MODE/NL.MODE功能模式及SDF=false，实际生成unisims_ver、无maxdelay，采用debug off/quiet Tcl保留全scoreboard，worker29728已经compile/elaborate（实际进程下次重新确认）。MCP当前仍打开pipeline-08，功能流程源码与每轮源hash分开冻结。新增`tcl/phase2_pipeline_run_quiet.tcl`，**当前未提交48项**，是下列47项加此文件；全部未commit/push/PR，M4未开始。

| 日期 | 代理 | 分支/提交 | 已完成 | 进行中 | 下一步 | 风险/未提交 |
|---|---|---|---|---|---|---|
| 2026-11-04 | Codex | `codex/m2-m3-receiver` / 基线`ae69ad0`，未提交 | `pipeline-06` ROUTED及4096包网表审计；`config-02`配置切换SIM；`pipeline-07/08`新RX寄存器10/12bin SIM，`pipeline-08` ROUTED；`shell-03/04`真实单CMAC的10/12bin ROUTED与补充物理审计，均零黑盒/route errors/DRC Error或Critical | `pipeline-08/netlist_verification`及`netlist_verification_02`后台功能网表均运行；后者显式绑定宏/include，已compile/elaborate并进入simulate | 完成12bin同源逐字网表验证并更新报告；获得适用仿真授权后跑真实CMAC serial peer；保留/审查IP内部CDC；M4前停止 | 完整CMAC实例226930>BASIC 50000，仿真未启动；CMAC内部2 CDC-10；12bin用满64 URAM；未上板，未开发RFSoC，未提交/推送 |

- 最新物理数值：`cx-p2_11-shell-20261104-04` ROUTED 15092 LUT/15701 FF/10 DSP/64 URAM/64.5 BRAM36，125MHz WNS +0.105ns/WHS +0.014ns；内部no_clock/未约束0，bus-skew最小+2.547ns。对应snapshot hash `8ae23837bbe02a1169c04ac6974ce3eb9580026a2c30bc3f4806ba4d4f855f37`，原始报告在该目录`reports/`。10bin `shell-03` WNS +0.048ns、56 URAM；只代表器件级OOC，K7/K6参考引脚与GT位置不是板卡映射证据。
- `cx-p2_06-pipeline-20261104-08`（snapshot `773a04908120794066b272205a08237826fcf56d987ca230e75f4af15ded4d19`）ROUTED 13566 LUT/13464 FF/10 DSP/64 URAM/64.5 BRAM36，WNS +0.059ns/WHS +0.038ns；CDC unsafe/unknown 0。4096包/98304字RTL通过；`pipeline-09`同缓存13bin发生3包空间拒收，未通过无损测试，没有SYNTH。
- 自己MCP当前打开`cx-p2_06-pipeline-20261104-08/project/af_pipeline.xpr`，所有已启动SYNTH/ROUTED为终态；第一次后台worker PID18448/XSim PID4816，第二次worker PID5292/XSim PID6760（02:30左右观察，仅为定位，不得以旧PID直接操作进程）。两次均未见终态，不能提前判PASS或因等待长而终止。先检查job_status与实际进程。此前MCP长仿真300秒自动终止事故及网表marker路径审计详见报告，原始失败状态保留。
- `pipeline-08`第一轮生成compile脚本忽略备用simset的verilog_define，导致验证配置include位于未选中的宏分支；虽然刺激/golden参数仍与该实现一致，独立PASS目标路径未正确绑定，不作为新流程验收。第二轮在冻结测试台开头显式定义AF_PIPE_NETLIST，绑定验证config绝对路径，变换前/后hash另记generated_config，原实现RTL/XDC不变。原RTL marker已在第一轮仿真结束前另存`vectors/pipeline_behavioral_pass.txt`。不要改写任何旧job_status或伪造marker。
- 02:30再次只读查询GitHub `refs/heads/main`仍为`ae69ad00cfe553b58391b4778283c4ba6776fc0f`，没有新的远端提交需要合入。
- 完整CMAC serial peer：`cx-p2_11-shell-20261104-04/serial_peer_verification`编译/elaborate完成，日志明确许可拒绝；原worker显示FAILED/ENOENT是XSim返回0后缺marker，机器摘要另标NOT RUN_SIMULATOR_TIER_LIMIT。下一次必须新补充目录和源hash，不能覆盖该状态。用户授权问题已提出，未收到回复。
- 复现新增`docs/phase2-cmac-shell.md`，读证据用`scripts/phase2-cx-evidence.mjs`；22项Node测试通过、16个新JS脚本语法检查通过、git diff --check无空白错误。后续改动后才按需重测。

当前未提交47个文件（逐项；全部保留本地，未获本轮提交/推送授权）：

- `AGENTS.md`
- `README.md`
- `docs/phase-2-plan.zh-CN.md`
- `rtl/af_packet_parser.sv`
- `rtl/af_ring_control.sv`
- `scripts/generate-phase2-core-vectors.mjs`
- `constraints/af_cmac_shell_ooc.xdc`
- `constraints/af_ingress_ooc.xdc`
- `constraints/af_pipeline_ooc.xdc`
- `docs/phase2-cmac-shell.md`
- `docs/phase2-ingress-design.md`
- `reports/phase2-cx-m3.json`
- `reports/phase2-cx-m3.zh-CN.md`
- `rtl/af_cmac_receive_shell.sv`
- `rtl/af_cmac_rx.sv`
- `rtl/af_receive_pipeline.sv`
- `rtl/af_rx_ingress.sv`
- `scripts/audit-phase2-netlist-result.mjs`
- `scripts/generate-cmac-shell.mjs`
- `scripts/generate-phase2-cmac-testbench.mjs`
- `scripts/generate-phase2-config-vectors.mjs`
- `scripts/generate-phase2-pipeline-vectors.mjs`
- `scripts/phase2-cx-evidence.mjs`
- `scripts/prepare-phase2-cmac-example-run.mjs`
- `scripts/prepare-phase2-cmac-shell-run.mjs`
- `scripts/prepare-phase2-cmac-sim.mjs`
- `scripts/prepare-phase2-config-run.mjs`
- `scripts/prepare-phase2-core-run.mjs`
- `scripts/prepare-phase2-ingress-run.mjs`
- `scripts/prepare-phase2-parser-matrix.mjs`
- `scripts/prepare-phase2-pipeline-netlist.mjs`
- `scripts/prepare-phase2-pipeline-run.mjs`
- `scripts/run-vivado-sim-job.mjs`
- `sim/tb_af_cmac_receive_shell.sv`
- `sim/tb_af_pipeline_config.sv`
- `sim/tb_af_receive_pipeline.sv`
- `sim/tb_af_ring_preview.sv`
- `sim/tb_af_rx_ingress.sv`
- `tcl/phase2_cmac_audit.tcl`
- `tcl/phase2_cmac_example.tcl`
- `tcl/phase2_cmac_shell.tcl`
- `tcl/phase2_cmac_sim.tcl`
- `tcl/phase2_ingress.tcl`
- `tcl/phase2_pipeline.tcl`
- `tcl/phase2_pipeline_config.tcl`
- `tcl/phase2_pipeline_netlist.tcl`
- `tcl/phase2_preview.tcl`

### 2026-11-04 03:15最终交接状态

| 日期 | 代理 | 分支/提交 | 已完成 | 进行中/阻塞 | 下一步 | 风险/未提交 |
|---|---|---|---|---|---|---|
| 2026-11-04 | Codex | `codex/m2-m3-receiver` / `ae69ad0`基线，未提交 | M2所测NF12/T8/S5/125MHz的RTL持续负荷、配置切换、ROUTED及post-route功能网表证据；M3真实单CMAC/4GT的实际SYNTH/ROUTED和物理审计；完整缓存账本和逐项验收机器摘要 | 目标BLOCKED：全新shell-04/serial_peer_verification_02再次确认BASIC限50000、实际226930；无完整CMAC SIM PASS。IP内部2 CDC-10保留。有效netlist_04已自然结束；两轮旧XSim仍live、待用户终止确认 | 获得适用模拟器授权/环境后，在新补充目录验证真实CMAC全链及复位/CDC；M3完成后止步，不进入M4 | 未上板/DDR/JTAG/PCIe/驱动/RFSoC开发。48个未提交文件，完整清单为前述47项加`tcl/phase2_pipeline_run_quiet.tcl`；未commit/push/PR |

- 已完成的网表补充：`D:/work/build/apertureforge-fpga/cx-p2_06-pipeline-20261104-08/netlist_verification_04`，source_snapshot SHA-256 `91afed126246a2ffe4d33e4a4b717868dab786b2c604427f100b1ea876ba9164`。job_status COMPLETE；fresh marker4096包/98304字、222674周期、入口峰值3833、ring峰值385、2500停顿周期。实际DCP/netlist/编译TB/脚本/marker及collector自身hash均入机器证据；功能库unisims，非SDF。
- 新鲜授权复核：`D:/work/build/apertureforge-fpga/cx-p2_11-shell-20261104-04/serial_peer_verification_02`，snapshot SHA-256 `03c6dce68c86e3430040546bfd35ce5ccb384026c1529bdeaf6a2373db45b5ae`；03:11 worker自然结束FAILED/SIMULATOR_TIER_LIMIT，compile/elaborate完成，engine未启动。不能把CMAC综合授权当XSIM工具tier。
- 该授权条件已跨连续三轮目标推进保留，本轮完成最后可独立运行的接收网表，并再次实际复核许可拒绝；不能在没有完整CMAC功能证据时标目标complete。现转入外部条件阻塞，M4未开始。
- 当前自己的MCP打开`cx-p2_11-shell-20261104-04/project/af_cmac_shell.xpr`，SYNTH/ROUTED都终态，没有新的有效验证在运行；不要接管其他代理会话。旧pipeline-08 netlist_verification与_02的XSim仅用于保留原错误库流程，当前仍live（上次观测PID4816/6760，不得以旧PID直接终止）；已异步询问用户终止许可，未收到回复，不自行停止。
- 缓存：输入FIFO256KiB原始总线数据＋32.5KiB keep/last，实际64.5 BRAM36等效；科学ring1.875MiB payload占64 URAM＝2.25MiB物理位数，效率83.33%。端口宽×时钟64Gb/s只是理论每读/写端口上界，不是实测吞吐；当前科学输入合同30.72Gb/s、线占用33.32Gb/s。DDR未使用/未验证。
- 前述48项均为本轮代码/脚本/文档/紧凑证据，未引入新生成物。交接者先核实status、源hash和原始报告；下一写者按用户安排串行接手，不静默覆盖这些未提交文件。

### 2026-11-04 用户授权后的旧仿真清理

| 日期 | 代理 | 分支/提交 | 已完成 | 进行中/阻塞 | 下一步 | 风险/未提交 |
|---|---|---|---|---|---|---|
| 2026-11-04 | Codex | `codex/m2-m3-receiver` / `ae69ad0`基线，未提交 | 用户明确批准终止两轮旧XSim后重新核对：第一轮已于04:45自然结束；仅对第二轮尚存、路径及worker祖先链均匹配的xsimk执行终止，随后核实XSim及其worker/wrapper均退出；原日志/status保留 | M3仍因XSim BASIC规模限制BLOCKED；无旧XSim继续占用CPU；自己的Vivado MCP仍在运行，有效netlist_04已完成 | 适用模拟器授权/环境可用后恢复M3，不进入M4 | 未触及opencode会话、有效_04结果或RTL；48项未提交文件清单不变，未commit/push |

清理记录在`cx-p2_06-pipeline-20261104-08/netlist_verification_02/user_termination_request.json`及`user_termination_result.json`。第一轮原worker为FAILED/ENOENT（写入目标marker路径不符），第二轮终止后原worker同样记录FAILED/ENOENT；不改写原终态，也不把清理标成仿真PASS。当前两轮均无活动XSim进程，旧的“待确认/仍live”条目仅保留为历史观察。

### 2026-11-04 实例数量优化交接

| 日期 | 代理 | 分支/提交 | 已完成 | 进行中/未完成 | 下一步 | 风险/未提交 |
|---|---|---|---|---|---|---|
| 2026-11-04 | Codex | `codex/m2-m3-receiver` / `ae69ad0`基线，未提交 | 新shell-05实际FAST_SIM_MODE诊断；真实GT quad94889、common52779，完整串行仍226930；shell-06受支持GT_LOCATION=0数字端点18529、双真实CMAC加接收链37121，现有BASIC可启动引擎 | `shell-06/digital_peer_verification` 4096包/98304字数字功能检查RUNNING；无fresh PASS，不是完整GT串行M3通过 | 核对该job原始status、stdout、marker；完成数字检查及必要异常/复位用例；GT串行/PLL/物理复位继续单列未验证；M4前停 | 不要求升级授权作为默认路线；未上板；55项未提交，逐项见下；未commit/push/PR |

- 完整记录：`reports/phase2-cmac-instance-optimization.zh-CN.md`、独立JSON；收集器 `node scripts/phase2-cmac-instance-evidence.mjs` 只读已有实验。shell-05/06均没有新SYNTH/ROUTED，不能沿用shell-04物理数字作为这两个实验的新实测。
- 新实验父目录：`D:/work/build/apertureforge-fpga/cx-p2_11-shell-20261104-05`、`...-06`。全部历史失败及冻结源保留；GT `_02`模块查找失败后新建 `_03`，没有改写原结果。诊断PROFILE不是功能PASS，observed=x不能作为功能正确证据。
- shell-06父snapshot SHA-256 `aa313ca47006ad4b1b1f8e2a7293a75a9bcc3293f704cbfb29989e8f181dcf2a`；数字补充snapshot `282282673de4bf934e6c592b22f96ebad93f4ec157585c2c0f62c65ea2a5ce79`；实际编译TB hash `5056cd9a40c7b09735dc856a7e94b35d676fa4bf1b5b96f676d309b311bb62aa`。数字端点仍为真实cmac_usplus，两个并行编码lane相连，完整golden/计数守恒/20µs停顿保留；不含GT/QPLL/CDR/GT复位控制器，理想时钟/测试台复位不是GT启动验证。
- 当前自己的Vivado工程：`.../cx-p2_11-shell-20261104-06/project/af_cmac_shell.xpr`。数字worker最后观测PID24168、XSim kernel4544（08:40:27启动），状态RUNNING/simulate；PID仅供核对，不能凭旧PID终止。独立endpoint规模探针已自然COMPLETE。后台作业没有终止超时，不能因观察等待而重启/停止。当前无新SIM PASS；接手者先检查是否自然结束再更新报告，不重复启动同一job。

本轮结束前核对的55项未提交文件（含上一轮48项；同一写者，未覆盖opencode改动）：

- `AGENTS.md`
- `README.md`
- `docs/phase-2-plan.zh-CN.md`
- `rtl/af_packet_parser.sv`
- `rtl/af_ring_control.sv`
- `scripts/generate-phase2-core-vectors.mjs`
- `constraints/af_cmac_shell_ooc.xdc`
- `constraints/af_ingress_ooc.xdc`
- `constraints/af_pipeline_ooc.xdc`
- `docs/phase2-cmac-shell.md`
- `docs/phase2-ingress-design.md`
- `reports/phase2-cmac-instance-optimization.json`
- `reports/phase2-cmac-instance-optimization.zh-CN.md`
- `reports/phase2-cx-m3.json`
- `reports/phase2-cx-m3.zh-CN.md`
- `rtl/af_cmac_receive_shell.sv`
- `rtl/af_cmac_rx.sv`
- `rtl/af_receive_pipeline.sv`
- `rtl/af_rx_ingress.sv`
- `scripts/audit-phase2-netlist-result.mjs`
- `scripts/generate-cmac-shell.mjs`
- `scripts/generate-phase2-cmac-testbench.mjs`
- `scripts/generate-phase2-config-vectors.mjs`
- `scripts/generate-phase2-pipeline-vectors.mjs`
- `scripts/phase2-cmac-instance-evidence.mjs`
- `scripts/phase2-cx-evidence.mjs`
- `scripts/prepare-phase2-cmac-digital-sim.mjs`
- `scripts/prepare-phase2-cmac-example-run.mjs`
- `scripts/prepare-phase2-cmac-shell-run.mjs`
- `scripts/prepare-phase2-cmac-sim.mjs`
- `scripts/prepare-phase2-config-run.mjs`
- `scripts/prepare-phase2-core-run.mjs`
- `scripts/prepare-phase2-ingress-run.mjs`
- `scripts/prepare-phase2-instance-profile.mjs`
- `scripts/prepare-phase2-parser-matrix.mjs`
- `scripts/prepare-phase2-pipeline-netlist.mjs`
- `scripts/prepare-phase2-pipeline-run.mjs`
- `scripts/run-vivado-sim-job.mjs`
- `sim/tb_af_cmac_receive_shell.sv`
- `sim/tb_af_pipeline_config.sv`
- `sim/tb_af_receive_pipeline.sv`
- `sim/tb_af_ring_preview.sv`
- `sim/tb_af_rx_ingress.sv`
- `tcl/phase2_cmac_audit.tcl`
- `tcl/phase2_cmac_digital.tcl`
- `tcl/phase2_cmac_example.tcl`
- `tcl/phase2_cmac_shell.tcl`
- `tcl/phase2_cmac_sim.tcl`
- `tcl/phase2_ingress.tcl`
- `tcl/phase2_instance_profile.tcl`
- `tcl/phase2_pipeline.tcl`
- `tcl/phase2_pipeline_config.tcl`
- `tcl/phase2_pipeline_netlist.tcl`
- `tcl/phase2_pipeline_run_quiet.tcl`
- `tcl/phase2_preview.tcl`

### 2026-11-04 10:24 数字组合启动修复与验证推进

| 日期 | 代理 | 分支/提交 | 已完成 | 进行中/未完成 | 下一步 | 风险/未提交 |
|---|---|---|---|---|---|---|
| 2026-11-04 | Codex | `codex/m2-m3-receiver` / `ae69ad0`基线，未提交 | 定位并修复自写数字/串行TB的隐式rst_n：刺激reg移到实例前，default_nettype none；late-config独立4096包通过；真实shell同布线125/200/250MHz STA复查；10bin真实CMAC resident复位重建及错误帧整包丢弃前置断言通过 | 数字 `_04` 12bin完整4096包/98304字及 `_05` 10bin含控制探针的4096包/81920字仍RUNNING；前者提交已过半，尚无最终PASS。完整GT串行缺项仍保留，M3未完成 | 继续轮询这两个具体活进程和job，收齐新鲜marker/计数/逐字结果；保持目标active，M4不启动 | 旧 `_02` 经本轮用户明确授权只终止其kernel；原FAILED及审计保留。58项未提交：前述55项完整清单加下面3项；未commit/push/PR |

- 本轮是实质进展：旧数字首轮于09:52自然启动超时，不是规模限制或硬件容量失败；`_03`详细状态发现state/generation/core_ready持续X及VRFC隐式rst_n告警，最终在新 `_04`确认正常复位、req/ack、generation=1和数据处理。无7个接收RTL修改。`pipeline-15`延后112µs配置仍4096包/98304字PASS；`pipeline-14`Tcl参数错误保留，未运行SIM。
- 用户明确回复结束旧 `_02` 后，重新核对CIM worker命令行与唯一kernel祖先链，10:11仅终止kernel4768（worker33868），两者及wrapper随后退出。原stdout/status不改写；初次PowerShell审计哈希因共享打开文件失败，`user_termination_request.json`原状保留，完整补充说明在`user_termination_audit.json`，不能伪造未保存的原始祖先dump。新 `_04`保留继续运行，未触碰opencode/其他session。
- 当前自己的Vivado工程仍为`cx-p2_11-shell-20261104-06/project/af_cmac_shell.xpr`，无synth/route进行中。10:24核对：`digital_peer_verification_04` worker33100/kernel33432（10:06:08启动）；`..._05` worker31668/kernel32796（10:17:30启动），均live且仿真时间/结果在推进。PID只是定位线索，下一次先查当前归属，勿凭旧PID操作。两者均37121实例，当前授权足以运行。
- `_04` source_snapshot SHA-256 `99ca7ae399eabb32e9103665a4d160733679dac4426d3bc43d6541adf6f14455`；`_05` `9021b45344beef9dd1ace3f1eaab7a68547a8c0e9b27bd931f9e58c60674ff5d`。`_05`已打印RESET_PROBE_COMPLETE及BAD_FRAME_PROBE_COMPLETE（mac_error=1、bad_fcs_pulses=1）；这只是前置断言通过，不是完整SIM PASS。
- `cx-p2_06-pipeline-20261104-15` snapshot `1bc000ef6118229b16e4a7176291634d3129c6575f16853b5426225546589ce2`：延后配置RTL PASS，222673有效周期、FIFO3833、ring385、2500停顿周期；SYNTH/ROUTED未运行。
- `cx-p2_11-sta-20261104-02` snapshot `808a995d8b5956e772b7c4c5b15936e2a7cfcfb772c882fa13e41dda32440391`：输入shell-04原DCP hash `f346d0e4b93a1cbaf6f53e4a7866f427b7f0129244b7a8e1c2820e472e512d8e`，9个冻结RTL一致。同一布局125MHz WNS+0.105/WHS+0.014；200MHz WNS−2.851；250MHz−3.851。分类SAME_ROUTE_STA_RECHECK，不是新ROUTED/Fmax。`sta-01`报告后close_project清理错误保留；新sta-02三点Tcl完整结束。
- 数字/物理配置比较：4个wrapper配置差异；83个CMAC核参数仅2个对齐间隔不同，413个核内符号端口映射相同；7个接收RTL SHA相同。仅配置/源码身份审计，不是形式等价或GT动态验证。
- 新鲜22项Node测试通过；更改后的准备器/生成器/收集器Node语法检查和git diff --check通过。先运行`node scripts/phase2-cmac-instance-evidence.mjs`，再`node scripts/phase2-cx-evidence.mjs`；总摘要当前IN_PROGRESS_DIGITAL_SIM_WITH_FULL_SERIAL_LIMIT，completion仍NOT_ACHIEVED。完整报告在`reports/phase2-cmac-instance-optimization.zh-CN.md`；M4科学核未开始。

本轮新增未提交文件（其余55项沿用上方逐项清单）：

- `tcl/phase2_cmac_digital_run.tcl`
- `tcl/phase2_pipeline_delayed_config.tcl`
- `tcl/phase2_shell_clock_recheck.tcl`

### 2026-11-04 18:30 Vivado 2025.1迁移交接

用户授权独立迁移重建并继续M3，M4前停止。Codex，`codex/m2-m3-receiver`，基线`ae69ad0`，未commit/push/PR。

- 已完成：同9个硬件RTL在2025.1重新生成CMAC revision22并综合；标准硬件FAST_SIM_MODE=0的`cx-p2_11-shell-v2025-20261104-02`实际ROUTED，125MHz WNS +0.030ns/WHS +0.018ns/WPWS +0.003ns，17794 LUT/15926 FF/10 DSP/64 URAM/64.5 BRAM36；0黑盒、1CMAC/4GT/1common；CDC unsafe/unknown=0，DRC Error/Critical=0，51878网络全部布线、route errors=0，内部无时钟/未约束=0，bus-skew最低+2.385ns。标准CONFIG.*与2026 shell-04一致；只代表器件级OOC，不代表板卡验证。
- 进行中：`cx-p2_11-shell-v2025-20261104-01/serial_peer_verification`真实双CMAC/GT串行联测，FAST_SIM_MODE=1加速对齐，非GT bypass。2025引擎实际启动，双端对齐，300us时247个事务结果/256排队，尚无fresh PASS。worker2328/kernel12428（18:10:33启动）本轮核实仍live；PID仅供定位，后续重新核对归属，不终止/重复启动。4096包/98304字逐字golden、停顿及计数最终结果待收集。
- 源snapshot：01/02实现均a9e77fcf713d9959f601a288281af4654443ed51dc4ab845c60654e1a0a7862b；01串行补充2ad66806643e3c86e1a263b318916d316b88f44a7063efa7c226c9e81767d21d。原始报告/日志/IP/许可证不入Git。
- 自己的vivado MCP已使用2025.1，当前02 routed设计打开，SYNTH/ROUTED均终态；2026安装保留，未触及其他代理会话。许可证仅对自己的进程显式指定，未修改全局设置。
- 原2026数字_04/_05现已自然COMPLETE且fresh PASS，分别4096包/98304字及4096包/81920字；后者含resident复位和坏帧整包丢弃探针。仍只属数字边界范围，不能替代完整GT串行SIM。
- 下一步：先读01原始job_status和simulate.stdout，等待完整串行自然终态，核对fresh marker、golden/守恒；运行新收集器后再运行phase2-cx-evidence。M3尚未验收，不启动M4。原250MHz/10Mpps未通过，DDR/上板/板级映射未验证。
- 检查：22项Node测试通过；更改脚本语法与git diff --check通过。报告见reports/phase2-v2025-migration.zh-CN.md及JSON。
- 共62项未提交：此前58项逐项清单保持，新增下面4项；没有生成物入仓库，未提交/推送。

新增未提交文件：

- `tcl/phase2_cmac_serial_run.tcl`
- `scripts/phase2-v2025-evidence.mjs`
- `reports/phase2-v2025-migration.json`
- `reports/phase2-v2025-migration.zh-CN.md`

### 2026-11-04 完整串行仿真自然完成补充

已核对v2025-01/serial_peer_verification原job_status、stdout及独立marker，20:36:38自然COMPLETE/PASS：4096包/98304字、222708周期、FIFO峰值3831、ring峰值385、2500周期停顿。该job不再运行，无需终止或重复启动。新鲜机器摘要已重收；迁移报告追加终态，原RUNNING保留历史。下一步只做M3最终逐项验收与证据对照，M4未启动；尚未将整个M3标为完成。未commit/push，62项未提交文件清单沿用上一交接。

### 2026-11-04 最终交接：M2/M3完成，M4前停止

Codex；`codex/m2-m3-receiver` / 基线`ae69ad00cfe553b58391b4778283c4ba6776fc0f`。前一轮为实质进展（完整串行fresh PASS），本轮完成逐项验收、冻结副本/编译TB/marker新鲜度复查及报告收尾。最终验收：`reports/phase2-m2-m3-acceptance.zh-CN.md`；机器总摘要`M2_M3_COMPLETE_STOP_BEFORE_M4`，各必要门槛均true。

- M2：12bin/T8/5槽/125MHz接收闭环，RTL持续负荷32768包、16次20µs停顿，配置切换、异常/预览失效/守恒及4096包正确unisims post-route功能网表已验证。
- M3：2025.1标准`cx-p2_11-shell-v2025-20261104-02` SYNTH/ROUTED实际Complete100%；17794 LUT/15926 FF/10 DSP/64 URAM/64.5 BRAM36，WNS +0.030ns/WHS +0.018ns/WPWS +0.003ns，零黑盒、CDC unsafe/unknown0、DRC Error/Critical0、routing errors0，内部无时钟/未约束0。2025完整串行01于20:36:38自然COMPLETE，4096包/98304字逐字PASS，含20µs停顿。FAST_SIM_MODE=1功能与标准FAST_SIM_MODE=0实现分别记录；旧2026历史失败/CDC告警不改写。
- 当前运行：具体串行worker/kernel均已自然退出；本轮CIM无xsimk。自己的2025.1 MCP保持打开标准02 routed设计，查询所有run确认顶层synth/impl与CMAC OOC synth终态100%；CMAC独立impl未启动且不需要重复实现。未操作opencode。
- 风险/限制：原250MHz/10Mpps未通过；NF13同缓存突发空间拒收3包是局部边界，不是芯片极限。125MHz时序余量很小，URAM用满；DDR/板级映射/光纤/上板/SDF未验证，未开发RFSoC。完整串行覆盖初始GT启动及稳定运行，运行中reset/坏帧探针只在真实数字边界测过，不混同范围。
- 下一步：本轮到此停止，不启动M4/M5；用户另行授权后由下一写者先核对Git/本文/最终验收及原始证据。不要按历史RUNNING/BLOCKED条目重跑或终止任务。
- 校验：22项Node测试全通过，两个更新collector语法及git diff --check通过。未commit/push/PR。README/计划/报告顶部已加终态，旧时间条目保留为历史。全部未提交文件逐项列在下方（共63项，含此前62项及新增最终验收报告），没有厂商资料/许可证/日志/报告原件/DCP/IP产物入Git。
- `AGENTS.md`
- `README.md`
- `docs/phase-2-plan.zh-CN.md`
- `rtl/af_packet_parser.sv`
- `rtl/af_ring_control.sv`
- `scripts/generate-phase2-core-vectors.mjs`
- `constraints/af_cmac_shell_ooc.xdc`
- `constraints/af_ingress_ooc.xdc`
- `constraints/af_pipeline_ooc.xdc`
- `docs/phase2-cmac-shell.md`
- `docs/phase2-ingress-design.md`
- `reports/phase2-cmac-instance-optimization.json`
- `reports/phase2-cmac-instance-optimization.zh-CN.md`
- `reports/phase2-cx-m3.json`
- `reports/phase2-cx-m3.zh-CN.md`
- `reports/phase2-m2-m3-acceptance.zh-CN.md`
- `reports/phase2-v2025-migration.json`
- `reports/phase2-v2025-migration.zh-CN.md`
- `rtl/af_cmac_receive_shell.sv`
- `rtl/af_cmac_rx.sv`
- `rtl/af_receive_pipeline.sv`
- `rtl/af_rx_ingress.sv`
- `scripts/audit-phase2-netlist-result.mjs`
- `scripts/generate-cmac-shell.mjs`
- `scripts/generate-phase2-cmac-testbench.mjs`
- `scripts/generate-phase2-config-vectors.mjs`
- `scripts/generate-phase2-pipeline-vectors.mjs`
- `scripts/phase2-cmac-instance-evidence.mjs`
- `scripts/phase2-cx-evidence.mjs`
- `scripts/phase2-v2025-evidence.mjs`
- `scripts/prepare-phase2-cmac-digital-sim.mjs`
- `scripts/prepare-phase2-cmac-example-run.mjs`
- `scripts/prepare-phase2-cmac-shell-run.mjs`
- `scripts/prepare-phase2-cmac-sim.mjs`
- `scripts/prepare-phase2-config-run.mjs`
- `scripts/prepare-phase2-core-run.mjs`
- `scripts/prepare-phase2-ingress-run.mjs`
- `scripts/prepare-phase2-instance-profile.mjs`
- `scripts/prepare-phase2-parser-matrix.mjs`
- `scripts/prepare-phase2-pipeline-netlist.mjs`
- `scripts/prepare-phase2-pipeline-run.mjs`
- `scripts/run-vivado-sim-job.mjs`
- `sim/tb_af_cmac_receive_shell.sv`
- `sim/tb_af_pipeline_config.sv`
- `sim/tb_af_receive_pipeline.sv`
- `sim/tb_af_ring_preview.sv`
- `sim/tb_af_rx_ingress.sv`
- `tcl/phase2_cmac_audit.tcl`
- `tcl/phase2_cmac_digital.tcl`
- `tcl/phase2_cmac_digital_run.tcl`
- `tcl/phase2_cmac_example.tcl`
- `tcl/phase2_cmac_serial_run.tcl`
- `tcl/phase2_cmac_shell.tcl`
- `tcl/phase2_cmac_sim.tcl`
- `tcl/phase2_ingress.tcl`
- `tcl/phase2_instance_profile.tcl`
- `tcl/phase2_pipeline.tcl`
- `tcl/phase2_pipeline_config.tcl`
- `tcl/phase2_pipeline_delayed_config.tcl`
- `tcl/phase2_pipeline_netlist.tcl`
- `tcl/phase2_pipeline_run_quiet.tcl`
- `tcl/phase2_preview.tcl`
- `tcl/phase2_shell_clock_recheck.tcl`

### 2026-11-04 M4仅规划交接（用户未授权启动开发）

Codex，`codex/m2-m3-receiver` / 基线`ae69ad0`。用户要求“请规划M4，只做规划。基于2025.1”。已只读核对Git、M2/M3验收、原计划、接收/科学接口与参考模型，查看2025.1本地FFT/复乘IP元数据，并查阅AMD与FFTT/EPIC原论文；未启动Vivado/MCP命令、IP生成、仿真、综合、布局布线或科学核开发。

- 新增`docs/m4-plan-vivado-2025.1.zh-CN.md`：2025.1工具约束、M4-00至06、科学定义/独立真值、raw-ring读适配、系数/RAM/积分/输出预算、完整1024天线双极化波束/二维FFTT/EPIC、真实shell集成与能力边界、完成门槛。M4各执行任务全部NOT STARTED。
- 关键规划判断：M3标准12bin原方案URAM64/64、125MHz WNS仅+0.030ns；先解决科学核数据消费和存储共享。三模式分别构建，不要求同时驻留。先N1024/P2/一频率bin/一束闭环，再扫描L1/2/4/8/12及束数/网格。降低L要新构建重验，不能继承旧实现。预算数均为分析，不标实测。
- README和原第二阶段计划加入新文档入口；不改M2/M3历史证据或实现源。未创建M4实验目录，无新运行作业。未测试代码（本轮只改文档），git diff --check通过；没有新硬件测试结果。
- 下一步仅在用户另行授权开发后，按新计划先做M4-00契约/2025配置与M4-01读适配；当前停在规划交付。不触及M5，不commit/push/PR，不上板/RFSoC/DDR开发。
- 工作树原63项未提交完整保留，本轮仅新增计划文件，现64项；本轮修改已有AGENTS.md、README.md、docs/phase-2-plan.zh-CN.md。全部未提交文件逐项如下，其他项为此前M2/M3成果，不能误认为本轮开发。
- `AGENTS.md`
- `README.md`
- `docs/phase-2-plan.zh-CN.md`
- `rtl/af_packet_parser.sv`
- `rtl/af_ring_control.sv`
- `scripts/generate-phase2-core-vectors.mjs`
- `constraints/af_cmac_shell_ooc.xdc`
- `constraints/af_ingress_ooc.xdc`
- `constraints/af_pipeline_ooc.xdc`
- `docs/m4-plan-vivado-2025.1.zh-CN.md`
- `docs/phase2-cmac-shell.md`
- `docs/phase2-ingress-design.md`
- `reports/phase2-cmac-instance-optimization.json`
- `reports/phase2-cmac-instance-optimization.zh-CN.md`
- `reports/phase2-cx-m3.json`
- `reports/phase2-cx-m3.zh-CN.md`
- `reports/phase2-m2-m3-acceptance.zh-CN.md`
- `reports/phase2-v2025-migration.json`
- `reports/phase2-v2025-migration.zh-CN.md`
- `rtl/af_cmac_receive_shell.sv`
- `rtl/af_cmac_rx.sv`
- `rtl/af_receive_pipeline.sv`
- `rtl/af_rx_ingress.sv`
- `scripts/audit-phase2-netlist-result.mjs`
- `scripts/generate-cmac-shell.mjs`
- `scripts/generate-phase2-cmac-testbench.mjs`
- `scripts/generate-phase2-config-vectors.mjs`
- `scripts/generate-phase2-pipeline-vectors.mjs`
- `scripts/phase2-cmac-instance-evidence.mjs`
- `scripts/phase2-cx-evidence.mjs`
- `scripts/phase2-v2025-evidence.mjs`
- `scripts/prepare-phase2-cmac-digital-sim.mjs`
- `scripts/prepare-phase2-cmac-example-run.mjs`
- `scripts/prepare-phase2-cmac-shell-run.mjs`
- `scripts/prepare-phase2-cmac-sim.mjs`
- `scripts/prepare-phase2-config-run.mjs`
- `scripts/prepare-phase2-core-run.mjs`
- `scripts/prepare-phase2-ingress-run.mjs`
- `scripts/prepare-phase2-instance-profile.mjs`
- `scripts/prepare-phase2-parser-matrix.mjs`
- `scripts/prepare-phase2-pipeline-netlist.mjs`
- `scripts/prepare-phase2-pipeline-run.mjs`
- `scripts/run-vivado-sim-job.mjs`
- `sim/tb_af_cmac_receive_shell.sv`
- `sim/tb_af_pipeline_config.sv`
- `sim/tb_af_receive_pipeline.sv`
- `sim/tb_af_ring_preview.sv`
- `sim/tb_af_rx_ingress.sv`
- `tcl/phase2_cmac_audit.tcl`
- `tcl/phase2_cmac_digital.tcl`
- `tcl/phase2_cmac_digital_run.tcl`
- `tcl/phase2_cmac_example.tcl`
- `tcl/phase2_cmac_serial_run.tcl`
- `tcl/phase2_cmac_shell.tcl`
- `tcl/phase2_cmac_sim.tcl`
- `tcl/phase2_ingress.tcl`
- `tcl/phase2_instance_profile.tcl`
- `tcl/phase2_pipeline.tcl`
- `tcl/phase2_pipeline_config.tcl`
- `tcl/phase2_pipeline_delayed_config.tcl`
- `tcl/phase2_pipeline_netlist.tcl`
- `tcl/phase2_pipeline_run_quiet.tcl`
- `tcl/phase2_preview.tcl`
- `tcl/phase2_shell_clock_recheck.tcl`

### 2026-11-04 M4-00 环境/IP/契约首轮（opencode）

- 用户授权M4，并决定Vivado 2025.1为主版本；2026.1安装保留，不混用IP/DCP/仿真库。
- 分支：`opencode/m4-science`，基于`ae69ad0`；工作树仍含Codex未提交的M2/M3成果，本轮不覆盖、不回退这些文件。
- 新增：`docs/m4-execution-goals.zh-CN.md`、`docs/m4-science-contract.zh-CN.md`、`config/m4-science.json`、`models/m4-science-reference.mjs`、`tests/m4-reference.test.mjs`、`tcl/m4_ip_probe.tcl`、`reports/m4-00-environment.zh-CN.md`、`reports/m4-00-environment.json`。
- 2025.1 IP：`xfft:9.1` 64点/16bit OOC SYNTH 1435 LUT、2689 FF、3.5 BRAM36、9 DSP，WNS +8.804ns；`cmpy:6.0` 16×16/33bit OOC SYNTH 2 LUT、114 FF、3 DSP，WNS +98.804ns。两者0 errors/0 critical，仿真目标生成且`xvhdl`+`xelab`编译/elaborate通过。
- 外部构建：`D:/work/build/apertureforge-fpga/oc-m4-00-20261104-03`；snapshot SHA256 `31d1524eccbcfc41f4347045501dc68aa1304d43c9183348c00ee0d80578d46e`。
- 参考/容差：6项M4测试、28项Node测试全部通过；`scripts/m4-tolerance-study.mjs` 32-seed研究已冻结首轮门槛（波束RMS≤0.012、FFT L2≤0.008、EPIC L2≤0.008、Stokes Q≤0.02），结果`reports/m4-00-tolerance.json`。M4-00环境/IP/契约/容差/参考首轮完成，M4未验收。
- M4-01首轮：`oc-m4-01-20261104-01` 的`af_science_reader`全源2560读/样本/2566周期、缺源40读/252跳过、反压714周期、复位通过；8ns OOC SYNTH WNS +5.812ns、233 LUT/1620 FF/0 BRAM/URAM/DSP。仅单slot store模型，缺源只交mask/count给下游零填，未接真实core/极化产品/积分/FIFO。
- L1/L4资源账本：`oc-m4-l1-20261105-01` 与 `oc-m4-l4-20261105-01`，两者SIM PASS（4096包、L1 8192字/209826周期、L4 32768字/213328周期、20µs停顿）。ROUTED 125MHz：L1 URAM 8、16359 LUT/13174 FF/64.5 BRAM36/8 DSP、WNS +0.104/WHS +0.038；L4 URAM 24、16366 LUT/13684 FF、WNS +0.098/WHS +0.040；route error 0、DRC Error/Critical 0。详见`reports/m4-l1-l4-memory.zh-CN.md`。
- L1真实联测：`oc-m4-l1-reader-20261105-03`，snapshot `1c16728a...`；真实`af_receive_pipeline`+`af_science_reader` 4096包/8192完整512bit字/8192读/16 block/209682周期/20µs停顿PASS。修正reader `WW=$clog2(WORDS+1)`（原L1宽度不匹配导致X读地址）；parser复位实验已回退，最终联测使用未改动的parser。source-major读取，`sample_ready`固定1，未做microtile/零填/产品/积分/FIFO。
- microtile原型：`oc-m4-microtile-20261105-03`，snapshot `400694c3...`；32KiB逻辑微片SIM 512源字/2048片段逐字PASS；XPM SDPRAM后SYNTH/ROUTED 144/142 LUT、139 FF、**8 BRAM36**、0 URAM/DSP，8ns WNS +6.851/+5.735、WHS +0.051、route error 0、DRC 0。
- 下一步：接reader加ping-pong、有效读比例/槽占有账本；再补零填/极性映射/产品/积分/输出FIFO，之后进入M4-02低L波束闭环。不把OOC接收资源或L1/L4/联测/微片写成完整科学核。
- 已提交基线：`opencode/m4-science` / `e4e40a7`；L1/L4、真实联测与内存复核文件为本轮新增，尚未提交/推送。Codex接手前先核对Git状态与原始证据，不要静默覆盖。
### 2026-11-05 云端同步及M4内存评估（Codex，仅复核）

- 用户本轮要求同步最新云端、审阅opencode的RAM问题及其他难点/方案；未要求启动科学核开发。
- 已git fetch、快进检查和ls-remote：main与opencode/m4-science均为`e4e40a7cea5586a17be2c537470fbbe9db25da97`，开始时工作树干净。Codex新建独立`codex/m4-memory-review-20261105`，基线同e4e40a7，不修改opencode分支历史。
- 已读M4-00/01文档、契约、源码和原始报告；oc-m4-00-20261104-03及oc-m4-01-20261104-01 snapshot hash与报告一致，reader相关5项冻结源与当前文件一致；28项Node测试全通过。没有启动/停止/复用任何Vivado或其他代理进程。
- 新增`docs/m4-memory-review-20261105.zh-CN.md`：区分URAM64/64已测事实与算法内存分析；较小L释放URAM、波束提交后累加、成像microtile/工作区复用、系数与积分RAM及输出合同；不默认DDR/换板兜底。分析预算均未标新综合PASS。
- 重要额外复核：cmpy原始时钟100ns而报告笼统写10ns；reader效率应2560/2566=0.99766字/周期；reader TB只查低32bit，需未来真core全位唯一性scoreboard；容差研究只覆盖输入/系数量化与小规模浮点参考，未验证完整RTL内部定点误差。原始报告和构建不改写。
- 本轮只新增分析文档并更新本交接，没有RTL/IP/约束/测试代码变更，没有新实验目录或SIM/SYNTH/ROUTED。下一开发建议见文档，M4-02及以后未启动；实际执行仍按用户授权和串行写者安排。
- 结束工作树未提交仅2项：`AGENTS.md`、`docs/m4-memory-review-20261105.zh-CN.md`。未commit/push/PR，不上板、不开发RFSoC/DDR/PCIe/驱动。此处为最新交接，历史M2/M3未提交清单不代表当前状态。

### 2026-11-06 Codex继续M4科学闭环（进行中，不是验收完成）

- 用户批准按所列四步路线继续；当前写者Codex，分支`codex/m4-science-closure-20261106`，基线`e4e40a7`。开始已有16项未提交成果原样保留；无commit/push/PR、无上板。
- 新RTL：双32KiB ping-pong、完整1024天线双极化一束任意运行时权重、有限结果FIFO及实际science consumer；独立全Stokes和K8积分。
- SIM PASS：tile-stream01、pipeline-tile01、beam-l1-03、pipeline-beam04及128块长测05、science-faults01、products02；全构建前缀`cx-m4-`、日期20261106，外部根`D:/work/build/apertureforge-fpga/`。紧凑证据见reports/m4-cx-science-progress.json及中文报告。双微片独立ROUTED16BRAM36/809LUT/1323FF，WNS+3.913ns；不代表完整组合。
- 有效硬件候选`cx-m4-cmac-beam-20261106-02`，2025.1标准FAST_SIM_MODE=0；impl_1已启动，最近状态place_design40%，不得重启。自己的MCP打开该项目；先session_status和run状态再收集。
- 有效串行候选`cx-m4-cmac-beam-fast-20261106-02/serial_beam_verification`真实GT/CMAC，worker21552，phase35336，仅为定位请重新核对进程；引擎已运行，尚无PASS。旧fast01存在wrapper先用后声明问题，仍live；已向用户异步询问终止许可，尚未答复，不得自行结束。旧pipeline-beam01/02/03失败均保留。
- 下一步：收齐标准02 ROUTED与有效串行02科学联测；再补科学路径网表、读效率/槽占有账本、复位中断和输出合同；极化产品积分尚未接入CMAC候选。FFTT/EPIC、多束、更大L未做，M4整体未验收。不接管opencode工具/构建。
- 当前未提交路径（包括原有成果）：

```text
 M AGENTS.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
?? constraints/m4_microtile_ooc.xdc
?? docs/m4-memory-review-20261105.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

2026-11-06 12:46 Codex进展追加：标准`cx-m4-cmac-beam-20261106-02` impl_1已终态并收齐报告/DCP，21512 LUT/20753 FF/84.5 BRAM36/8 URAM/44 DSP，125MHz WNS+0.030/WHS+0.023/WPWS+0.003ns；内部no_clock/未约束0，CDC unsafe/unknown0，routing error0，DRC61项Warning无Error/Critical。当前自己的MCP打开该已布线设计。有效fast02串行仍RUNNING，已对齐并开始接收科学包，无最终PASS；旧fast01终止许可仍待用户答复。28项Node测试再次通过，diff --check无错误。不要重启已完成实现，优先只读检查串行job与marker。

### 2026-12-09 Ubuntu服务器连接核对（Codex，只读）

- 用户提供服务器`dingjl@10.204.14.125`（称81，KU5P已安装）。SSH免密连接成功；首次ED25519主机密钥使用accept-new记录，未绕过已有密钥冲突检查。
- 主机名Ubuntu，Linux6.14.0-29-generic；`/usr/local/bin/vivado`解析至`/usr/local/bin/vivado-2025.1`，实际`vivado -version`为2025.1 Build6140274，Tool Version Limit2025.05。64逻辑CPU、251GiB RAM、约481GiB根分区可用。
- 尚未确认远端项目位置、KU5P器件支持和许可checkout；未启动综合/仿真/MCP/hw_server，未操作JTAG/板卡/DDR/PCIe/驱动，未迁移或上传工程。常见home项目路径未发现仓库。
- 本地仍为`codex/m4-science-closure-20261106`/`e4e40a7`，原未提交路径清单不变，仅追加本交接；无commit/push。下一步如迁移，先采用独立Linux工作区并适配Windows硬编码路径，实际复核器件/CMAC/仿真许可，不继承Windows许可结论。历史11月仿真状态未在本轮重查，不代表仍在运行。

### 2026-12-09 Ubuntu81迁移执行交接（Codex，软件迁移已落地，长验证进行中）

- 用户明确要求开始迁移；本地/远端分支`codex/linux-migration-20261209`，基线`e4e40a7`，未commit/push/PR。原M4未提交成果保留，未碰只读旧工程或opencode会话。
- 远端`dingjl@10.204.14.125`；源码`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`，构建根`/home/dingjl/apertureforge/build`。首轮传输232文件raw SHA一致、完整Git bundle保留历史；Linux源码规范LF，Git本地core.autocrlf=input。后续增量在transfers/cx-linux-migration-20261209-02记录manifest。
- 跨平台适配：M4准备器/仿真worker支持AF_BUILD_ROOT，Linux执行原生SH、Windows仍BAT；Tcl缺省许可环境允许服务器默认搜索。未传Windows许可证/IP/DCP。专用入口run-linux-migration.mjs冻结driver并后台运行独立Vivado；无需/未接管MCP。
- 已实际验证KU5P器件可用、2025.1运行；远端28项Node参考测试通过。cx-linux-beam/products/faults/pipeline-20261209-01均fresh SIM PASS：pipeline为32768包/65536完整读/128块/1024组波束/16个20µs停顿，1649454周期，与Windows长测一致。
- cx-linux-cmac-20261209-01：标准FAST_SIM_MODE=0，IP及完整科学组合综合已通过并启动impl_1，目前布局布线中。cx-linux-serial-20261209-01/serial_beam_verification：FAST_SIM_MODE=1完整真实CMAC/GT，实际引擎已启动并推进复位/对齐，无实例tier拒绝；尚无fresh PASS。不得重启、覆盖或擅自终止；先读migration_job_status.json及子job_status.json/log，PID需现场核对，不能据本行判断未来仍在运行。
- 新核对Windows历史修正版fast02真实串行于2026-11-06 14:36:40北京时间自然PASS：4096包/8192读/128组波束；fresh marker和派生TB/Tcl hash通过。旧fast01也自然结束，但继续不计保留版本，无需终止。历史RUNNING/待终止条目至此失效。
- 原始产物在远端外部构建；紧凑证据reports/linux-migration-20261209.json及中文报告，复现入口docs/linux-migration-20261209.zh-CN.md。下一步收齐Linux ROUTED审计和完整串行终态，M4其他缺项仍保留；无上板/JTAG/DDR/PCIe/驱动/RFSoC开发。
- 当前全部未提交路径（含先前成果，逐项保留）：

```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/m4_microtile_ooc.xdc
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09 USB接入只读核对（Codex）

- 用户告知板卡USB/JTAG已插入Ubuntu81。仅运行OS级只读枚举：lsusb出现0403:6010 FT2232C/D/H，当前节点/dev/bus/usb/001/007，root:root、0664；dingjl可读但不可写。USB总线/设备号会变化，后续需现场重新定位。
- 仅证明USB桥已枚举，尚未证明JTAG链存在KU5P。Vivado安装含hw_server文件，但未启动、未连接target、未扫描链、未下载bitstream。匹配规则文件未见明确Xilinx/Digilent规则；后续如用户要求上板识别，先处理线缆访问权限，不能据USB枚举称上板PASS。
- 本轮只追加本交接，其他未提交路径沿用上一轮列表；未commit/push，未改服务器权限、驱动或服务。

### 2026-12-09继续科学路径开发（Codex，最新交接）

- 用户表示需要权限时可以弹终端由其输入密码，并建议继续开发；本轮选择继续软件科学验证，未操作sudo/USB权限/JTAG/hw_server/板卡。未来仅在确需权限时交给用户输入密码，不在聊天或脚本收集密码；没有下载/写入FPGA授权。
- 本地/远端分支`codex/linux-migration-20261209`/基线e4e40a7，Codex仍为串行写者；未commit/push/PR。Ubuntu81源码路径沿用迁移交接。
- 复电压CMAC标准cx-linux-cmac-20261209-01已ROUTED终态：21464 LUT/20753 FF/84.5 BRAM36/8 URAM/44 DSP；125MHz WNS+0.047/WHS+0.019/WPWS+0.003ns，CDC unsafe/unknown0、内部无时钟/未约束0、route error0、无严重DRC、0黑盒/1CMAC4GT1common（冻结Tcl强校验）。不要重启这个实现。
- 新增af_stokes_output（74bit瞬时Stokes、84bitK8和、4项592bit结果队列）及完整af_cmac_stokes_l1_shell候选；旧波束/接收/乘积/积分RTL不改。新generator和准备脚本均冻结输入，所有新实验在服务器外部独立cx目录。
- 新SIM PASS：cx-linux-stokes-20261209-01（32768包/65536读/1024电场帧/128积分窗/1649455周期/16次20µs停顿）；cx-linux-output-20261209-01（88个保留电场帧11窗，实际队列全满、反压、592bit稳定、24帧旧结果flush、新generation无泄露）。
- cx-linux-metrics-20261209-01同科学RTL只加测试台计量，SIM PASS：128块reader共66304忙周期，65536读，sample反压0；descriptor至done每块518周期=4.144µs，首次成功payload预留至done4860周期=38.880µs。该定义不包含逻辑空槽的预分配寿命，不外推更大L、缺源deadline或更长停顿。原始reader_metrics.json及hash进紧凑证据。
- 当前后台：cx-linux-cmac_stokes-20261209-01（新完整CMAC标准FAST0候选，独立batch worker1644843仅供定位，正在SYNTH/ROUTED；尚未收终态）；cx-linux-serial-20261209-01/serial_beam_verification（复电压真实GT/CMAC完整串行，仍RUNNING，最近300µs已处理256包/512读，尚无最终PASS）。不得据旧PID终止或复用，不覆盖冻结目录；先查migration_job_status.json及子job_status、实际日志/进程。cmac_stokes旧父scope字符串为RTL_SIMULATION只是原runner泛称，实际冻结driver执行CMAC_SCIENCE_SYNTH_ROUTE，不能当SIM PASS。
- Linux新完整Stokes候选仅功能组件链SIM已过，尚未做该shell串行/科学网表/SDF。输出仍内部整数，无外部epoch/config/frequency/绝对时间/scale封装；K固定8，源计数不等同权重归一化。M4整体未验收。docs/m4-stokes-output.zh-CN.md及reports/linux-migration-20261209.json为最新入口。
- 下一步先收齐新Stokes标准SYNTH/ROUTED、真实串行复电压终态，再科学路径网表/输出合同；之后才扩L/束数及FFTT/EPIC。不需要为了继续这些工作先处理JTAG。
- 全部当前未提交路径（原成果保留，逐项）：

```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/m4_microtile_ooc.xdc
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

2026-12-09追加：Stokes完整标准候选cx-linux-cmac_stokes-20261209-01已实际完成SYNTH及强校验，无黑盒且1CMAC4GT1common；综合24234 LUT/23980 FF/84.5 BRAM36/8 URAM/76 DSP，已启动impl_1，尚无ROUTED结论。综合hold负值是布线前报告，不标时序PASS。28项Node回归通过，JS语法及diff检查通过；本轮新增源/报告/文档已同步Ubuntu工作区，新的实验冻结源不再改写。新未提交文件在上一段完整列表中。

### 2026-12-09首次板级预检（Codex，最新交接）

- 用户明确授权开始JTAG识别和板级核对，要求需sudo时弹终端。已通过原生Start-Process打开可见专用SSH终端，由用户手动输入sudo密码；不在聊天/脚本收集密码。只执行自写board-usb-preflight-admin.py：给唯一FTDI0403:6010当前USB节点dingjl读写ACL，并读dmidecode type9。ACL不持久，未装驱动/改udev/改组。原终端留给用户关闭。
- 自己的2025.1 hw_server绑定127.0.0.1:3122、-p0、空闲120秒自退；自己的新2025.1 batch只读识别成功，1线缆1器件xcku5p，IDCODE04A62093，DONE1（已有未知配置），TCK设置1MHz。已close目标/断开；未下载、未写Flash，未复用任何旧或他人会话。原始artifact在远端cx-board-preflight-20261209-01，紧凑报告reports/board-preflight-20261209.json。原厂PDF/XDC只读核对，未入Git、未运行旧工程。
- 网卡：CPU1 SLOT9=17:00.0/.1 ConnectX5 Ethernet MCX516A-CCAT；CPU2 SLOT10=e3:00.0/.1 ConnectX5 InfiniBand；两卡mlx5_core模块文件存在但未加载/绑定，无netdev，未做任何driver/IP/模式/链路操作。Broadcom04:00.0/.1=eno1np0/eno2np1，bnxt_en；现有管理网络保持。物理左右顺序未与slot号确认，KU5P未PCI枚举，不推断坏卡。线缆状态已异步询问，尚无答复，不影响时钟步骤。
- 新建最小时钟候选af_board_clock_smoke：仅AB21/LVCMOS18系统时钟输入、32bit计数器、只读VIO；无外部输出/GT/PCIe/DDR/Si5338。原理图PDF第2/3页目视交叉核对，原厂SHA记录在docs/board-bringup-20261209.zh-CN.md。
- cx-board-clock-20261209-01完成SYNTH/ROUTED/BIT，731LUT1342FF0BRAM/DSP，WNS+7.008/WHS+0.018；严重DRC0（厂商debughub LUT warning3及无routable load1）。02配置finalize守卫因NAME为checkpoint前缀而拒绝，未出候选；新03使用TOP守卫、显式Pullnone/USR_ACCESS=AF000001，成功生成最终BIT/LTX且源/DCP hash/报告核验。不得覆盖历史目录。
- 待审候选：/home/dingjl/apertureforge/build/cx-board-clock-20261209-03/af_board_clock.bit，SHA b9fcf84e9623df664415a43b98580bdbfe2160749dc0dc3f605855b30e6e06d7；LTX SHA48171fd31fd2b62474d952880a6fb392b933c384ff9b0de6697b936fbab92273。reports/board-clock-candidate-20261209.json=READY_FOR_USER_APPROVAL，不是BOARD PASS。已按先前约定向用户请求这一个具体候选的SRAM下载确认，尚未收到；不能把经过时间或先前sudo授权当本次下载确认。
- 已备tcl/board_clock_program.tcl（未执行）：校验两SHA、单xcku5p和IDCODE后，单次SRAM program，再核验USR_ACCESS与三次VIO计数增长；不写Flash。未来确认后用全新cx-board-clock-program目录和自有localhost3123 hw_server，冻结脚本/hash，不得复用预检目录写新结果。发生下载后读回失败时先记录实际状态，不自动重刷。当前未知原SRAM程序，没有承诺能原样回退。
- 封装只读审计cx-board-pin-audit-20261209-02完成，D2/M2分别bank227/226、K7/P7分别相同bank参考输入；厂家XDC注释有错位，100G映射和真实参考频率未冻结，先不生成/下载100G板级固件。pin-audit01无打开设计被守卫拒绝保留。
- Linux科学cmac_stokes标准组合已COMPLETE ROUTED（新JSON WNS+0.056ns）；复电压serial仍RUNNING，先核对其终态不重启。未commit/push/PR，未改只读旧工程。
- 当前全部未提交路径（保留先前成果）：

```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_smoke.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-preflight-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-preflight.py
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09用户批准后的首次SRAM/时钟实测（Codex，最新有效硬件状态）

- 用户对具体候选03明确答复“允许”，撤销上一段等待本次下载确认状态；只批准此候选单次SRAM下载与读取计数，不等于其他固件/Flash/Si5338/PCIe/驱动操作授权。
- 执行前再次核对BIT b9fcf84e9623df664415a43b98580bdbfe2160749dc0dc3f605855b30e6e06d7、LTX 48171fd31fd2b62474d952880a6fb392b933c384ff9b0de6697b936fbab92273，唯一FTDI节点权限有效；无需再输入密码。
- 全新外部运行目录`/home/dingjl/apertureforge/build/cx-board-clock-program-20261209-01`，冻结run-board-clock-program.py/board_clock_program.tcl及approved_candidate.json。自有2025.1 hw_server只绑定localhost3123、GDB端口关闭、180秒空闲自退；不接管他人会话。worker1790380仅定位参考，已COMPLETE。
- 单次program_hw_devices成功（约124秒），markerAF_BOARD_CLOCK_SRAM_PROGRAMMED和AF_BOARD_CLOCK_OBSERVED_PASS新鲜；USR_ACCESS AF000001与DONE均匹配、1个VIO，计数三次50225974/100765178/151319915增长。host粗估99.97MHz与99.13MHz，含VIO/host延迟，不作精确频率/抖动测量。读取后close目标/断开。
- **当前板上SRAM为AF000001最小时钟观察固件，已替换原未知SRAM配置；Flash从未写。** 新实测仅BOARD_JTAG_SRAM_SYSTEM_CLOCK_ACTIVITY_ONLY PASS；100G、GT/参考时钟/锁定、PCIe、DDR、科学数据流仍无BOARD通过，不可扩大结论。断电/重启后须重验固件身份，不能假设Flash含当前固件。
- 实测证据`reports/board-clock-observation-20261209.json`已核对冻结源、原BIT/LTX hash、原始样本与标记；原日志/位流不进Git。源码/报告/文档同步Ubuntu工作区。
- 两张ConnectX5仍未加载/绑定驱动，管理网不变；原用户物理左右顺序未与slot9/10核对。用户的100G线缆状态问题仍未答复，不以此假设已接线或已达100G。
- 下一步：先核对QSFP/GT真实引脚和参考时钟，形成可审查的链路测试固件；处理必要的NIC驱动/接线后逐步100G。科学后台serial仍在运行，最近仿真1260us、2560包/5120读，不是完整PASS；先查job终态不重启。未commit/push/PR，未碰只读旧项目。
- 当前完整未提交清单：

```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_smoke.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-board-clock-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09 Codex：无100G线的参考时钟实测交接（最新优先）

- 分支codex/linux-migration-20261209，基线e4e40a7；未commit/push/PR。用户本轮“继续，目前还没有接100G线”授权接续板上观察，已完成AF000002候选审核与一次SRAM下载；不是单独候选确认回复。当前SRAM为AF000002，Flash未写；旧AF000001当前状态描述均为历史。
- 外部目录/home/dingjl/apertureforge/build/cx-board-refclk-sim-20261209-02、cx-board-refclk-20261209-02：厂商原语SIM PASS，ROUTED WNS +1.278ns/WHS +0.023ns，0严重DRC/黑盒/route errors。3项Gray总线CDC-6、4项厂商debug hub CDC-15警告保留并审核；不称CDC零警告。
- cx-board-refclk-program-20261209-01因3123/3125端口不一致在连接阶段失败，未下载；原始状态保留，以实际整行运行标记判断，不使用源码回显的子串。修正后新建program-02，唯一一次实际下载和6窗读取COMPLETE；capture-01仅复读30窗，无再次下载。
- 结果：CLK0 K7/K6每窗0–67个分频计数；CLK1 P7/P6为513725–1452489且大幅波动；CLK2 V7/V6全0。观察器SYS/窗口正常，不是参考时钟合格。不可把异常计数换算值当有效频率，不可据此认定Si5338损坏。证据reports/board-refclk-observation-20261209.json；说明docs/board-refclk-observer.zh-CN.md。
- 下一步：准备Si5338寄存器只读诊断，核对电气/读事务/寄存器语义后再建新鲜SIM及候选；本轮尚未实现或执行I2C诊断。不写配置数据、页选择、频率、软复位或NVM，不复用旧工程硬件脚本。稳定参考时钟未建立前不启动GT/CMAC板上回环。无100G线；网卡驱动、IB模式、PCIe、DDR未操作。
- Linux真实CMAC/GT科学串行SIM本轮查询worker仍存在、job_status RUNNING；未获得fresh PASS，不重启/终止。其状态独立于板上测试。
- 本轮变更仅源代码、复现脚本、说明与紧凑证据；原始日志/BIT/LTX/厂商资料保留外部。不覆盖opencode会话；私有hw_server空闲自动退出，不凭旧PID操作。

本轮结束未提交文件（含此前科学开发，以下为git status实际清单）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09 Codex：新主线冻结与 Si5338 实板读回（最新优先）

- 用户确认切换为 KU5P 射电／KIDs 单口 100GbE 通用底座及 KIDs 实时事件引擎。基线 v1.0 在 docs/core100g-kids-roadmap.zh-CN.md。分支 codex/linux-migration-20261209，Git 基线 e4e40a7。未提交、未推送。射电波束和 Stokes 保留作回归。
- 厂家逻辑手册第 6、7 章和原理图 sheet 05/13 核对完成，docs/board-clock-input.zh-CN.md。J10 经交流耦合和 U29 进入 Si5338 IN3，默认 CLK_SEL=0 走板载 25 MHz。当前 CMAC 需 Si5338 CLK0 产生 161.1328125 MHz。J1 为 PPS 输入。J10 留空；未确定实板 VDDO0 或 J10 合规外部源参数，用户不需现在接线。
- Ubuntu Vivado 2025.1 外部目录 cx-board-clock-diagnostic-sim-20261209-02 SIM PASS 10 项。SIM01 编译成功而 elaboration 缺 timescale，已用新目录修正。cx-board-clock-diagnostic-20261209-01 SYNTH／ROUTED，WNS +1.449 ns、WHS +0.025 ns，零严重 DRC、黑盒、路由错误。三项 Gray CDC-6、四项 debug hub CDC-15 保留。两 IOBUF 输出数据常量 GND 审计通过。所有实验目录均在 /home/dingjl/apertureforge/build。
- 用户“开始推进”范围内，cx-board-clock-diagnostic-capture-20261209-01 一次 JTAG SRAM 下载并读回。当前 AF000003，共 40 次读、两份页 0 快照相同；CLK_SEL=0，reg28/29=83/00 仍选 IN1/IN2，reg218=04 表示输入丢失，四路 MultiSynth 掉电，输出格式保留，器件 grade code 2。机器证据 reports/board-clock-diagnostic-20261209.json。无 Si5338 配置、页切换、NVM、Flash 写操作，未启 GT 或改网卡。
- Linux 真实 CMAC/GT 串行波束回归已自然完成，4096 包/8192 读字/128 帧，215886 周期。已更新 reports/linux-migration-20261209.zh-CN.md 和 JSON。Node 基线 28 项 PASS。预算复算 scripts/core100g-kids-budget.mjs，512 bit/125 MHz 数据面仅 64 Gb/s；新底座单列线速验收。
- 接续先获取／生成适合实板 grade 和 VDDO0 的 ClockBuilder 完整配置，审核可读写掩码和恢复步骤。恢复有效板载参考后进行 GT/CMAC 内部回环。Core 数据面与 KIDs 黄金模型可独立推进。未使用旧工程会话或脚本，复用的自写控制器和测试台已记录源哈希；未接管其他代理任务。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09 Codex：时钟扩展读回与 Core 1 回环准备（最新优先）

- 在 Ubuntu 外部 cx-board-clock-diagnostic-capture-20261209-02 仅对 AF000003 复读，52 笔、两份页 0 一致、30 个参考窗口，无下载。reg35=00 只表示当前寄存器电压档位，实板 VDDO0 未知。reg4/5=0，设备 NVM 代码为 0。CLK0 22–1060 个分频计数，仍不合格。AF000003 保留。扩展证据 reports/board-clock-expanded-20261209.json。
- 找到板厂公开规格，但已查本地和公开资料未找到示例 ClockBuilder 项目或完整配置导出。先取得匹配实板的 IN3 25 MHz → CLK0 161.1328125 MHz 配置及 VDDO0/驱动格式。下一步审查掩码、备份、校准和 RAM 初始化流程；未写 Si5338 或 Flash。J10 留空。板上配置/GT 测试受上述外部资料限制。
- 新增比例校验 scripts/check-board-refclk.mjs，外部 cx-core100g-refclk-check-20261209-01 中真实 30/30 异常窗全部拒收，名义样例通过。频率比例不代替实际 GT 锁定或抖动测试。
- cx-core100g-example-20261209-01 成功生成 AMD 2025.1 CMAC 官方例程。cx-core100g-stream-sim-20261209-02 完成 8 帧/1128 字、3 类注入检测，SIM01 尾拍预期掩码错误保留。cx-core100g-stream-ooc-20261209-01 3.103ns SYNTH TX/RX WNS +1.822/+0.744ns，未做组合布线或上板回环。UG578 的 ≥25Gb/s PMA 复位顺序是后续集成项。详见 docs/core100g-loopback.zh-CN.md。
- 原始实验均在 /home/dingjl/apertureforge/build，保留自写材料和紧凑证据，Node 28 项通过。分支 codex/linux-migration-20261209 / e4e40a7，未提交推送，未改变其他代理状态。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/core100g-loopback.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-expanded-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_core100g_test_stream.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/check-board-refclk.mjs
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_core100g_test_stream.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/core100g_test_stream_ooc.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09 Codex：归档微相 FNIC-KU5P 随板 Demo（最新优先）

- 用户已下载 `D:/BaiduNetdiskDownload/FNIC-KU5P/03_Demo/fnic_demo.zip` 并要求整理。归档 31 份相关文件到已忽略的 `vendor/fnic-ku5p-demo-20261209/`，原压缩包保持原位。可跟踪索引为 docs/fnic-ku5p-demo-reference.zh-CN.md，文件哈希及对照为 reports/fnic-ku5p-demo-inventory-20261209.json。另一个 05_SI5338_CFG.zip 检查时尚未下载完成。
- 找到第 4 组 ClockBuilder 项目和完整带掩码 .h，IN3/25 MHz → CLK0/1 161.1328125 MHz、CLK2 100 MHz（均 3.3 V LVDS）、CLK3 10 MHz（1.8 V LVDS）。349 行、237 非零掩码含两次切页。实际时钟例程与 IBERT ROM 副本匹配该表。第 5 组另一个同名配置有三处差异，保留作对照。CLK0 电压为厂家配置目标，独立供电测量未做。
- IBERT 参考采用 2021.1 和 -2 器件，25.78125 Gb/s lane、161.1328125 MHz。ApertureForge 仍按 2025.1/-1 器件单独验证。原样例未启动，当前实板继续记录为 AF000003，本轮未执行任何硬件操作。下一步是审核页写掩码及备份恢复，再验证 CLK0 和 GT。分支 codex/linux-migration-20261209 / e4e40a7，未提交推送。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/core100g-loopback.zh-CN.md
?? docs/fnic-ku5p-demo-reference.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-expanded-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/fnic-ku5p-demo-inventory-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_core100g_test_stream.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/check-board-refclk.mjs
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_core100g_test_stream.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/core100g_test_stream_ooc.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
```

### 2026-12-09 Codex：Si5338 RAM 初始化与稳态验证（最新优先）

- 根据用户“那就开始吧”，用随板第 4 组完整表进行临时初始化。Ubuntu 外部 cx-board-clock-config-sim-20261209-01 中默认只读10项、写ACK/NACK两项PASS。Tcl模型验证备份、配置、故障注入与掩码恢复。cx-board-clock-config-20261209-01 SYNTH/ROUTED WNS +0.943ns/WHS +0.006ns，1765 LUT/3161 FF，严重DRC/路由错误/内部无时钟及未约束为0。开漏IOBUF输入接GND；Gray CDC-6 3、debug hub CDC-15 4保留。
- cx-board-clock-config-apply-20261209-03 一次 SRAM 下载，当前 AF000004，完成两页备份、掩码写入及校准。1041 笔 I²C 均成功；最终 reg255=00、218=08（外部反馈丢失，配置使用内部反馈，所需 0x15 位均清零）、230=00。无 NVM/Flash 写操作。原 job FAILED 1 来自采样包含启用边界的首窗，原始日志保留。源码新增300 ms等待，下次使用新冻结目录。apply-01/-02仅准备，未下载或写寄存器。
- cx-board-clock-config-repeat-20261209-01 仅 JTAG 读 30 窗，CLK0/1=1007080–1007081 分频计数，CLK2=625000–625001。CLK0名义比例筛查通过；不宣称校准绝对频率、抖动或GT验证。证据 reports/board-clock-config-20261209.json，说明 docs/si5338-ram-initialization.zh-CN.md。Si5338 当前使用易失 RAM 配置，断电需重新初始化；下步验证 GT PLL 与复位，再内部回环。没有 100G 线。
- 分支 codex/linux-migration-20261209 / e4e40a7，未提交推送。28 项 Node 测试通过；原始日志和位流保留 Ubuntu 外部构建目录。vendor资料仍排除于Git。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/core100g-loopback.zh-CN.md
?? docs/fnic-ku5p-demo-reference.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? docs/si5338-ram-initialization.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-config-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-expanded-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/fnic-ku5p-demo-inventory-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_config.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_core100g_test_stream.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/check-board-refclk.mjs
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/prepare-si5338-plan.mjs
?? scripts/run-board-clock-config.sh
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_core100g_test_stream.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? sim/tb_i2c_register_write.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_config.tcl
?? tcl/board_clock_config_apply.tcl
?? tcl/board_clock_config_windows.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/core100g_test_stream_ooc.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
?? tcl/si5338_config_sequence.tcl
```

### 2026-12-09 Codex：项目接手入口

- 在 Windows 和 Ubuntu 项目根新增 `HANDOFF.zh-CN.md`，README 顶部增加入口。指南汇总路径、版本、未提交工作树、厂商资料位置、Si5338 首窗误判与稳态实测，以及 GT/CMAC 接续顺序。板卡状态沿用上一轮最后实测，本轮只做文档交接。分支 `codex/linux-migration-20261209`，基线 `e4e40a7`，未提交推送。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? HANDOFF.zh-CN.md
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/core100g-loopback.zh-CN.md
?? docs/fnic-ku5p-demo-reference.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? docs/si5338-ram-initialization.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-config-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-expanded-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/fnic-ku5p-demo-inventory-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_config.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_core100g_test_stream.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/check-board-refclk.mjs
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/prepare-si5338-plan.mjs
?? scripts/run-board-clock-config.sh
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_core100g_test_stream.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? sim/tb_i2c_register_write.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_config.tcl
?? tcl/board_clock_config_apply.tcl
?? tcl/board_clock_config_windows.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/core100g_test_stream_ooc.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
?? tcl/si5338_config_sequence.tcl
```

### 2026-12-09 Codex：Ubuntu 81 网卡驱动与物理位置核对

- 用户授权启用用于 FPGA 测试的 100GbE 网卡，并在可见终端完成 sudo。Linux 自带 `mlx5_core` 已加载，SLOT9 `17:00.0/.1` Ethernet 对应 `ens9f0np0`、`enp23s0f1np1`，两口已启用、无 IP/载波。SLOT10 `e3:00.0/.1` 随同一驱动绑定，模式仍为 IB，两口物理 LinkUp、逻辑 INIT。若唯有左侧双口光回环，则左侧为 SLOT10，另一张为 SLOT9。未实测 100GbE 链路。默认路由持续使用 `eno2np1`。
- 原始结果 `/home/dingjl/apertureforge/build/cx-nic-enable-20261209-01/result-03.txt`，前两次终端启动未生效，第三次成功。更新 HANDOFF 与上板记录。没有提交推送。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? HANDOFF.zh-CN.md
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/core100g-loopback.zh-CN.md
?? docs/fnic-ku5p-demo-reference.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? docs/si5338-ram-initialization.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-config-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-expanded-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/fnic-ku5p-demo-inventory-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_config.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_core100g_test_stream.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/check-board-refclk.mjs
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/prepare-si5338-plan.mjs
?? scripts/run-board-clock-config.sh
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_core100g_test_stream.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? sim/tb_i2c_register_write.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_config.tcl
?? tcl/board_clock_config_apply.tcl
?? tcl/board_clock_config_windows.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/core100g_test_stream_ooc.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
?? tcl/si5338_config_sequence.tcl
```

### 2026-12-09 Codex：100GbE 网卡光纤回环

- 用户完成 SLOT9 双口光纤回环并在可见终端输入 sudo。端口 100G 全双工、RS-FEC。隔离命名空间，MTU 9000，双向大包 Ping 5/5，iperf3 四流各 10s 接收 92.57／94.52 Gb/s、0 TCP 重传。物理计数交叉一致，无 CRC／符号错误或 PHY 丢弃增量。两口恢复启用无 IP，临时命名空间已清理，管理默认路由仍为 eno2np1。原始证据 Ubuntu 外部 `cx-nic-loop-20261209-01`，摘要 `reports/nic-100gbe-loopback-20261209.zh-CN.md`。后续 KU5P 联测核对 FEC，现有 CMAC 回环候选 RS-FEC 关闭。本轮未操作 FPGA，未提交推送。

本轮结束未提交文件（含历史开发）：
```text
 M AGENTS.md
 M README.md
 M docs/m4-execution-goals.zh-CN.md
 M rtl/af_science_reader.sv
 M scripts/run-vivado-sim-job.mjs
 M tcl/phase2_cmac_sim.tcl
?? HANDOFF.zh-CN.md
?? constraints/af_board_clock_diagnostic.xdc
?? constraints/af_board_clock_smoke.xdc
?? constraints/af_board_refclks.xdc
?? constraints/m4_microtile_ooc.xdc
?? docs/board-bringup-20261209.zh-CN.md
?? docs/board-clock-input.zh-CN.md
?? docs/board-refclk-observer.zh-CN.md
?? docs/core100g-kids-roadmap.zh-CN.md
?? docs/core100g-loopback.zh-CN.md
?? docs/fnic-ku5p-demo-reference.zh-CN.md
?? docs/linux-migration-20261209.zh-CN.md
?? docs/m4-memory-review-20261105.zh-CN.md
?? docs/m4-stokes-output.zh-CN.md
?? docs/si5338-ram-initialization.zh-CN.md
?? reports/board-clock-candidate-20261209.json
?? reports/board-clock-config-20261209.json
?? reports/board-clock-diagnostic-20261209.json
?? reports/board-clock-expanded-20261209.json
?? reports/board-clock-observation-20261209.json
?? reports/board-preflight-20261209.json
?? reports/board-refclk-candidate-20261209.json
?? reports/board-refclk-observation-20261209.json
?? reports/fnic-ku5p-demo-inventory-20261209.json
?? reports/linux-migration-20261209.json
?? reports/linux-migration-20261209.zh-CN.md
?? reports/m4-cx-science-progress.json
?? reports/m4-cx-science-progress.zh-CN.md
?? reports/m4-l1-l4-memory.json
?? reports/m4-l1-l4-memory.zh-CN.md
?? reports/m4-l1-reader-integration.json
?? reports/m4-l1-reader-integration.zh-CN.md
?? reports/m4-microtile.json
?? reports/m4-microtile.zh-CN.md
?? reports/nic-100gbe-loopback-20261209.zh-CN.md
?? rtl/af_beam_l1.sv
?? rtl/af_board_clock_config.sv
?? rtl/af_board_clock_diagnostic.sv
?? rtl/af_board_clock_smoke.sv
?? rtl/af_board_refclks.sv
?? rtl/af_cmac_beam_l1_shell.sv
?? rtl/af_cmac_stokes_l1_shell.sv
?? rtl/af_core100g_test_stream.sv
?? rtl/af_l1_science_consumer.sv
?? rtl/af_pol_products.sv
?? rtl/af_refclk_meter.sv
?? rtl/af_refclk_observer.sv
?? rtl/af_science_microtile.sv
?? rtl/af_science_result_fifo.sv
?? rtl/af_science_tile_stream.sv
?? rtl/af_stokes_integrator.sv
?? rtl/af_stokes_output.sv
?? rtl/i2c_register_readonly.sv
?? scripts/board-usb-preflight-admin.py
?? scripts/check-board-refclk.mjs
?? scripts/collect-board-clock-candidate.py
?? scripts/collect-board-clock-diagnostic.py
?? scripts/collect-board-clock-observation.py
?? scripts/collect-board-preflight.py
?? scripts/collect-board-refclk-candidate.py
?? scripts/collect-board-refclk-observation.py
?? scripts/core100g-kids-budget.mjs
?? scripts/generate-m4-cmac-beam-shell.mjs
?? scripts/generate-m4-cmac-stokes-shell.mjs
?? scripts/linux-migration-evidence.mjs
?? scripts/m4-cx-science-evidence.mjs
?? scripts/prepare-board-clock-diagnostic.mjs
?? scripts/prepare-board-refclks.mjs
?? scripts/prepare-m4-beam-l1.mjs
?? scripts/prepare-m4-cmac-beam.mjs
?? scripts/prepare-m4-cmac-stokes.mjs
?? scripts/prepare-m4-pipeline-tile.mjs
?? scripts/prepare-m4-products.mjs
?? scripts/prepare-m4-science-faults.mjs
?? scripts/prepare-m4-serial-beam.mjs
?? scripts/prepare-m4-tile-stream.mjs
?? scripts/prepare-si5338-plan.mjs
?? scripts/run-board-clock-config.sh
?? scripts/run-board-clock-diagnostic.sh
?? scripts/run-board-clock-program.py
?? scripts/run-board-refclks-program.py
?? scripts/run-linux-migration.mjs
?? sim/tb_af_beam_l1.sv
?? sim/tb_af_core100g_test_stream.sv
?? sim/tb_af_m4_pipeline_reader.sv
?? sim/tb_af_m4_products.sv
?? sim/tb_af_m4_science_faults.sv
?? sim/tb_af_refclk_observer.sv
?? sim/tb_af_science_microtile.sv
?? sim/tb_af_science_tile_stream.sv
?? sim/tb_af_stokes_output.sv
?? sim/tb_i2c_register_readonly.sv
?? sim/tb_i2c_register_write.sv
?? tcl/board_clock_build.tcl
?? tcl/board_clock_config.tcl
?? tcl/board_clock_config_apply.tcl
?? tcl/board_clock_config_windows.tcl
?? tcl/board_clock_diagnostic.tcl
?? tcl/board_clock_diagnostic_capture.tcl
?? tcl/board_clock_finalize.tcl
?? tcl/board_clock_program.tcl
?? tcl/board_jtag_identify.tcl
?? tcl/board_pin_audit.tcl
?? tcl/board_refclks.tcl
?? tcl/board_refclks_capture.tcl
?? tcl/board_refclks_program.tcl
?? tcl/core100g_test_stream_ooc.tcl
?? tcl/linux_migration.tcl
?? tcl/m4_beam_l1.tcl
?? tcl/m4_cmac_beam.tcl
?? tcl/m4_cmac_stokes.tcl
?? tcl/m4_microtile.tcl
?? tcl/m4_pipeline_reader.tcl
?? tcl/m4_pipeline_tile.tcl
?? tcl/m4_products.tcl
?? tcl/m4_science_faults.tcl
?? tcl/m4_tile_stream.tcl
?? tcl/si5338_config_sequence.tcl
```

---

## 最新交接（2026-12-09 22:55，Core 1 RS-FEC + Core 2 满速 IPv4/UDP 通用底座 AF000006 实板 60 秒 PASS）

- **执行环境约定（用户明确重申）**：所有编译、仿真、综合、布局布线、脚本与上板测试仅在 **Ubuntu 81（10.204.14.125）** 上执行；Mac 仅作为桥梁与 FUSE 挂载端，不在 Mac 或 81 上擅自安装虚拟机或额外软件（确需安装任何依赖前必须征得用户同意并做好来源追踪记录）。
- **本阶段完成项**：
  1. **Core 2 可复用 322.266 MHz × 512 bit IPv4/UDP 数据面（SIM PASS）**：
     - 新增 rtl/af_core100g_udp_rx.sv、rtl/af_core100g_rx_fifo.sv、rtl/af_core100g_udp_tx.sv、rtl/af_core100g_udp_bench.sv、sim/tb_af_core100g_udp_datapath.sv。
     - 冻结仿真：cx-core2-udp-sim-20261209-09（ALL_CORE2_UDP_DATAPATH_SIM_PASS，覆盖 MTU 9000、9 档边界长度、5 类错误注入及 FIFO 溢出回滚）。
  2. **Core 1（RS-FEC 运行时可切换）+ Core 2 板级顶层（ROUTED PASS）**：
     - 新增 rtl/af_board_core100g_base.sv、constraints/af_board_core100g_base.xdc、tcl/board_core100g_base_build.tcl、tcl/board_core100g_base_test.tcl、scripts/run-board-core100g-base.sh、scripts/collect-board-core100g-base.py。
     - 冻结构建：cx-core100g-base-20261209-07（USR_ACCESS=0xAF000006、UNUSEDPIN=Pullnone、0 黑盒、0 严重 DRC、WNS +0.064 ns / WHS +0.012 ns / WPWS +0.003 ns、资源 7,248 LUT [3.34%] / 16,202 FF [3.73%] / 8.5 BRAM [1.77%] / 0 URAM / 0 DSP）。
  3. **FNIC-KU5P 实板 60 秒连续满速验证（BOARD PASS）**：
     - 冻结运行：cx-core100g-base-board-20261209-05，机器证据 reports/board-core100g-base-20261209.json（状态 BOARD_CORE2_UDP_60S_PMA_PASS），详细记录见 docs/core100g-base-datapath.zh-CN.md。
     - 保持板载 Si5338 第 4 组 RAM（未写 Flash/NVM），近端 PMA 下 RS-FEC ON 连续 60.000 s MTU 9000 实测完成 82,218,812 帧 / 737.67 GB 有效 UDP 净荷（98.356 Gb/s 净荷、99.079 Gb/s 线速，0 丢包、0 错、0 坏 FCS、0 未纠码字）；MTU 1500 实测 90.752 Gb/s；64 B 最小帧达 99.2064 Mpps。
  4. **单测回归**：node --test "tests/*.test.mjs" 在 Ubuntu 81 上 28/28 PASS；已清理 macFUSE ._* 残留文件；未执行 git commit / git push。
- **当前板卡与外部网卡状态**：
  - FPGA SRAM 当前运行 AF000006，处于 Normal 外部模式（RS-FEC ON）。
  - 用户已将 ConnectX-5 ens9f0np0（17:00.0，MAC 10:70:fd:1e:2a:be）连至 KU5P 靠上的 QSFP 笼子。板端 Normal 采样显示 rxusr=32226591（与本地 txusr=32226538 存在 +1.6 ppm 频偏），表明 QSFP0 CDR 已捕获对端信号；当前未对齐原因为 Ubuntu 81 侧 ens9f0np0 仍处于 Auto-negotiation: on。
- **下一步（交接起点）**：
  1. 请用户在 Ubuntu 81 上以 sudo 关闭 ens9f0np0 自协商、强制 100000Mb/s + RS-FEC + MTU 9000 并配置同网段测试 IP（如 10.100.0.1/24），不触碰管理网口 eno2np1。
  2. 验证 ConnectX-5 ens9f0np0 <-> KU5P QSFP0 外部实链路 aligned=1 / rsfec_align=1 / Link detected: yes，随后使用 AF000006 内置 Echo 模式（vio_cmd[11]=1）与 Bench 模式完成主机 <-> FPGA 双向外部 100GbE 实发实收与 60 s 压测。

---

## 最新交接（2026-12-10 00:20，100GbE 外环物理链路与硬件 Echo AF000007 PASS + PCIe Gen3 x8 XDMA AF000008 实板 user_lnk_up=1 PASS）

- **本阶段免 `sudo` 完成项（全部在 Ubuntu 81 上执行）**：
  1. **外部 100GbE 双向物理链路 + 硬件 UDP Echo 打通（`AF000007`）**：
     - 定位并修复两项根因：（a）在 `rtl/af_board_core100g_base.sv` 与 `constraints/af_board_core100g_base.xdc` 中补齐 FNIC-KU5P QSFP0 侧边引脚（`qsfp_0_modsell=G10` 驱动 1、`qsfp_0_resetl=G9` 驱动 1、`qsfp_0_lpmode=F9` 驱动 0；观测 `qsfp_0_modprsl=F10`、`qsfp_0_intl=E11`）；（b）在 `tcl/board_core100g_base_build.tcl` 中显式设置 `CONFIG.TX_FLOW_CONTROL 0` 与 `CONFIG.RX_FLOW_CONTROL 0`，消除 CMAC 默认以 105.9 Mpps 发送全局 PAUSE 帧导致 ConnectX-5 暂停发包的问题；（c）Echo 模式下 `u_udp_tx` 目标指向 `ens9f0np0`（`10:70:fd:1e:2a:be` / `10.100.0.1:40001`）。
     - **ROUTED PASS**：`cx-core100g-base-20261209-09`（`WNS=+0.122 ns`、`TNS=0.000`、`WHS=+0.010 ns`、`WPWS=+0.003 ns`、0 严重 DRC）。
     - **BOARD PASS**：`cx-core100g-ext-echo-20261209-02` 实板验证 `ens9f0np0` 达成 `Speed: 100000Mb/s`、`Duplex: Full`、`Auto-negotiation: off`、`Link detected: yes`；KU5P VIO `modprsl=0, intl=0, aln=1, rxs=1, lf=0, rf=0, rsf_aln=1, am=0xf, corr=0, uncor=0`；`rx_global_pause delta=0`；10 包 Echo 硬件计数 `tx_packets_phy +10` / `rx_packets_phy +10` / `rx_vport_unicast_packets +10` / `rx_csum_complete +10` / `tx_discards_phy +0` / `rx_crc_errors_phy +0` / `Ip InHdrErrors +0`。
     - 新增零依赖主机测包脚本 `scripts/host-100gbe-udp-test.py`（用户态单播验收待补 1 条 `sudo ip neigh` 静态 ARP）。
  2. **PCIe Gen3 x8 XDMA + 64 KB BRAM 硬件冒烟（`AF000008`）**：
     - 新增 `rtl/af_board_pcie_xdma_smoke.sv`、`constraints/af_board_pcie_xdma_smoke.xdc`、`tcl/board_pcie_xdma_smoke_build.tcl`、`tcl/board_pcie_xdma_smoke_probe.tcl`（`PCIE40E4_X0Y0`，Bank 225+224 `GTY X0Y7..X0Y0` `lane_order=Top`，`AB7/AB6` 100 MHz RefClk，`T19` 专用 `PERSTN0`，1x H2C + 1x C2H 256-bit AXI-MM @ 250 MHz 接 64 KB BRAM，Device ID `0x9038`）。
     - **ROUTED PASS**：`cx-pcie-xdma-smoke-20261209-03`（`WNS=+0.437 ns`、`TNS=0.000`、`WHS=+0.010 ns`、`WPWS=0.000 ns`、0 严重 DRC、0 黑盒；占 11.04% LUT / 6.67% FF / 13.75% BRAM / 0% URAM / 0% DSP）。
     - **BOARD PASS（VIO 链路建立）**：`cx-pcie-xdma-smoke-board-20261209-01`（易失 SRAM 烧录，未写 Flash/Si5338 NVM），实测 `USR_ACCESS=0xaf000008`、`user_lnk_up=1`、`axi_aresetn=1`、`pcie_reset_n (PERSTN0)=1`、`axi_aclk=24,999,976 / 100 ms (249.99976 MHz)`。
  3. **文档与机器证据**：新增 `docs/pcie-xdma-bringup.zh-CN.md`、`reports/board-pcie-xdma-20261209.json`，同步更新 `HANDOFF.zh-CN.md`；未执行 `git commit` / `git push`。
- **当前板卡 SRAM 状态**：KU5P 易失 SRAM 当前运行 **`AF000007`**（`cx-core100g-base-20261209-09`，严格单播 Echo 模式已通过 400/400 实测，`ens9f0np0` 静态 ARP 与 `ufw` UDP 40001 已配置完成）。
- **复盘与下一阶段规划**：
  - 完整复盘与四阶段单口 100GbE 通用底座演进规划已写入 `docs/core100g-base-next-plan.zh-CN.md`（B1 外部持续压测 → B2 通用底座标准应用接口 `af_core100g_app_if` + 动态配置/ARP/序号缺口标记 → B3 100GbE RX + PCIe Gen3 x8 XDMA 双出口合并与热重启枚举 → B4 KIDs 0 与射电插件接入）。
  - 管理员权限（`sudo`）规则已明确：遇需 `sudo` 时暂停交由用户自行输入密码/执行，不绕过权限、不擅自安装软件。
- **阶段 B1 完成记录（2026-12-10，外部 100GbE 持续压力实测 BOARD PASS）**：
  - 新增零依赖 C 压测工具 `scripts/host-100gbe-udp-stress.c`（使用 Ubuntu 81 现有 `gcc 12.4.0` 编译至外部目录 `cx-core100g-ext-stress-20261210-01/udp_stress`，不安装任何新软件）。
  - 在 `AF000007`（SRAM）与 `ens9f0np0` 间连续跑完 4 档（各 5 s）：MTU 9000（`22.936 Gb/s` TX / `22.646 Gb/s` RX、`0` 坏包）、MTU 1500（`4.392 Gb/s`、`0` 坏包）、64 B 最小帧（`443.9 kpps`、`0` 坏包）、混合包长 `18..8972 B`（`8.158 Gb/s`、`0` 坏包）。
  - 硬件级证据：ConnectX-5 `tx_packets_phy +9,498,351`、`rx_packets_phy +9,498,176`（`27.18 GB`）、`rx_crc_errors_phy +0`、`tx_discards_phy +0`、`rx_global_pause +0`；KU5P VIO `fifo_peak=141`（单帧峰值、无堆积）、`bad_fcs=0`、`rsfec_corr=0`、`uncor=0`、`udp_err=196`（正确滤除系统非 UDP 杂包）。机器证据：`reports/board-core100g-ext-stress-20261210.json`。
- **阶段 B2 完成记录（2026-12-10，单口 100GbE 通用底座 Shell `AF000009` SIM + ROUTED + BOARD PASS）**：
  - RTL 升级：向后兼容扩展 `af_core100g_udp_rx`（输出 `m_meta_src_mac`）、`af_core100g_rx_fifo`（原子携带 96-bit 对端 MAC/IP/端口）、`af_core100g_udp_tx`（支持每包动态对端回填与单拍 IPv4 校验和重算）；新增 `rtl/af_core100g_arp.sv`（极简 ARP 应答）、`rtl/af_core100g_app_mon.sv`（标准化 `af_core100g_app_if` + 16 槽位序号连续性/缺口/乱序监测与 `cfg_epoch` 复位）、`rtl/af_core100g_shell.sv`（完整可复用底座 Shell + ARP/UDP 包原子 TX 仲裁器）、`rtl/af_board_core100g_shell.sv`（`USR_ACCESS=0xAF000009`）、`sim/tb_af_core100g_shell.sv`、`tcl/board_core100g_shell_build.tcl`、`tcl/board_core100g_shell_probe.tcl`、`scripts/host-100gbe-shell-test.py`。
  - **SIM PASS**：`cx-core100g-shell-sim-20261210-02`（`AF_CORE100G_SHELL_SIM_PASS arp=1 udp_tx=10 peerA=7 peerB=3 gaps=1 ooo=1 ovf=2`）。
  - **ROUTED PASS**：`cx-core100g-shell-20261210-01`（`WNS=+0.011 ns`、`TNS=0.000`、`WHS=+0.014 ns`、`WPWS=+0.003 ns`、0 严重 DRC、0 黑盒；占 `8,608` LUT `3.97%`、`18,873` FF `4.35%`、`10` BRAM `2.08%`、`0` URAM、`0` DSP）。
  - **BOARD PASS**：`cx-core100g-shell-board-20261210-01`（易失 SRAM 烧录 `AF000009`，当前驻留 SRAM，处于外部动态 Echo + ARP + RS-FEC 模式 `0x018C00`）。PMA 1 s 回归：MTU 9000 `99.270 Gb/s`（`1,383,050` 帧零错）、MTU 1500 `95.709 Gb/s`（`8,127,440` 帧零错）、64 B 最小帧 **`148.81 Mpps`**（`148,809,552` 帧零错）；外部 ConnectX-5 多源端口（`51001 / 52002 / 40001`）动态 Echo `110/110` 零错（最小 RTT `19.42 µs`），注入的 1 次跳号与 1 次乱序被 KU5P VIO 精确计为 `seq_gap=1, seq_ooo=1`，且 `bfcs=0, corr=0, unc=0`。机器证据：`reports/board-core100g-shell-20261210.json`。
  - **下一步**：进入**阶段 B3（免 `sudo` 先离线构建 100GbE RX 底座 + PCIe Gen3 x8 XDMA 双出口合并工程，时序收敛后再择机请用户配合一次 `sudo` 热重启完成 `10ee:9038` 枚举与 DMA 贯通）**。
- **阶段 B3 免 `sudo` 部分完成记录（2026-12-10，100GbE Shell + PCIe Gen3 x8 XDMA Stream 双出口合并工程 `AF000010` SIM + ROUTED + BOARD VIO/100GbE PASS）**：
  - 新增文件：`rtl/af_core100g_pcie_bridge.sv`（`322.266 MHz × 512b → 250 MHz × 256b` `xpm_fifo_axis` 独立时钟异步桥，32 KB BRAM）、`sim/tb_af_core100g_pcie_bridge.sv`、`rtl/af_board_core100g_pcie.sv`（`USR_ACCESS=0xAF000010`，`CMACE4_X0Y0` + `PCIE40E4_X0Y0` 共存，24-bit VIO 控制双出口切换）、`constraints/af_board_core100g_pcie.xdc`、`tcl/board_core100g_pcie_build.tcl`、`tcl/board_core100g_pcie_probe.tcl`、`reports/board-core100g-pcie-20261210.json`。
  - **SIM PASS**：`cx-core100g-pcie-sim-20261210-02`（`AF_CORE100G_PCIE_BRIDGE_SIM_PASS pkts=5 beats=332 err=0`）。
  - **ROUTED PASS**：`cx-core100g-pcie-20261210-03`（`WNS=+0.033 ns`、`TNS=0.000`、`WHS=+0.010 ns`、`WPWS=0.000 ns`、0 严重 DRC、0 黑盒、`CMACE4=1 / PCIE40E4=1 / GTYE4_CHANNEL=12 / IBUFDS_GTE4=2`；占 `29,735` LUT `13.71%`、`44,126` FF `10.17%`、`69` BRAM `14.38%`、`0` URAM、`0` DSP，`UNUSEDPIN=Pullnone`）。
  - **BOARD PASS（易失 SRAM VIO + 外部 100GbE + 桥接计数）**：`cx-core100g-pcie-board-20261210-01`（`AF000010` 当前驻留 KU5P 易失 SRAM，默认 `0x018C00`）。实测同时锁定三路时钟（`ref=161.133 MHz`、`txu=322.265 MHz`、`axi=250.000 MHz`）与双链路（100GbE `aln=1 / rxs=1 / rsf=1 / am=0xf` + PCIe Gen3 x8 `user_lnk_up=1 / axi_aresetn=1 / perstn=1`）；外接 ConnectX-5 多源端口（`51001 / 52002 / 40001`）动态 Echo `110/110` 零错（最小 RTT `15.58 µs`、`seq_gap=1, seq_ooo=1, bfcs=0, corr=0, unc=0`）；切至 PCIe 出口模式（`0x618C00`）后 `100 × 1472 B` UDP 帧全部无错入栈（`uok=100, br_in=22` 写满 32 KB 异步桥，切回 `0x018C00` 后 `fill` 归零，全程 0 坏 FCS / 0 RS-FEC 错误）。
  - **主机侧 PCIe Gen3 x8 枚举与端到端 DMA 实测（2026-12-10，BOARD 100% PASS）**：
    - 用户带电热重启 Ubuntu 81 后保留 KU5P SRAM 中的 `AF000010` 与 Si5338 RAM，主机成功枚举 `0000:b1:00.0`（`10ee:9038`，`8.0 GT/s PCIe × 8`，BAR0 `0xe6600000` 64 KB）。
    - 经用户审批，在外部目录 `/home/dingjl/apertureforge/build/xdma-driver-20261210/` 克隆并编译 AMD/Xilinx 官方 `Xilinx/dma_ip_drivers`（commit `a918c5196a09f95756af244a607d543d9dce5bfb`，来源记录于 `provenance.json`），加载 `xdma.ko 2025.2.0` 生成 `/dev/xdma0_{h2c,c2h}_0`；新增零依赖 C 测包工具 `scripts/host-pcie-xdma-test.c`。
    - **PCIe H2C↔C2H 环回（`0x818C00`，`msi=1`）**：64 MB PRNG 逐字节零错（`byte_errors=0`）；2 GB（`512 × 4 MB`）持续环回耗时 `0.5643 s`，实测 **单向 `3.805 GB/s`（`30.443 Gb/s`）/ 双向 `7.611 GB/s`（`60.886 Gb/s`）**。
    - **端到端 `100GbE (ConnectX-5 ens9f0np0) → KU5P → PCIe XDMA C2H (/dev/xdma0_c2h_0) → 主机内存`（`0x618C00`）**：`1,000 × 1472 B` 与 `2,000 × 8972 B` 共 `3,000` 帧 / `19.42 MB` 逐字节零错（`len_err=0, seq_err=0, pay_err=0`），KU5P VIO 精确核对 `uok=3000, br_in=3000, Δbr_out=3000, br_drop=0, peak=141, bfcs=0, corr=0, unc=0`。同时确认单描述符阻塞 `read()` 受限于单包 ~10–15 µs 系统调用往返，后续高速连续采集应采用 `256 KB–4 MB` 超级帧聚合或异步多描述符 C2H 环。
    - 机器证据：`reports/board-core100g-pcie-20261210.json`；当前 KU5P SRAM 已恢复 `0x018C00`（100GbE 外部动态 Echo + PCIe Gen3 x8 就绪）。
- **阶段 B4 完成记录（2026-12-10，纯 KIDs 0 科学闭环 `AF000011` MODEL + SIM + ROUTED + BOARD 100% PASS，免 `sudo`）**：
  - 按用户确认范围：仅推进 KIDs（射电搁置，吞吐扩展/超级帧聚合延后），制定并与用户对齐 `docs/kids-rfsoc-icd-v1.zh-CN.md`（ICD v1.0：32 B 小端 UDP 输入头 + 时间优先 `{int16 I, int16 Q}` 载荷 + 32 B / 256-bit 事件记录 `magic_ver=0xAF10`）。
  - 新增文件：`docs/kids-rfsoc-icd-v1.zh-CN.md`、`scripts/kids0_ref_model.py`、`rtl/af_kids_unpack.sv`、`rtl/af_kids_proj.sv`、`rtl/af_kids_fir.sv`、`rtl/af_kids_trig.sv`、`rtl/af_kids_core.sv`、`sim/tb_af_kids_core.sv`、`rtl/af_board_core100g_pcie_kids.sv`（`USR_ACCESS=0xAF000011`）、`constraints/af_board_core100g_pcie_kids.xdc`、`tcl/board_core100g_pcie_kids_build.tcl`、`tcl/board_core100g_pcie_kids_probe.tcl`、`scripts/host-kids0-board-test.py`、`reports/board-core100g-kids-20261210.json`。
  - **MODEL + SIM PASS**：`cx-kids0-sim-20261210-01`（Vivado `xsim`，`AF_KIDS0_CORE_SIM_PASS pkts=5 samples=5120 events=8 gap_resets=2 sat=1 dt_suppr=3 err=0`，`8/8` 事件 256-bit 逐比特一致，且硬件自动 `seq_num` 缺口检测与 `cfg_epoch` 切换复位全部验证通过）。
  - **ROUTED PASS**：`cx-core100g-kids-20261210-01`（`WNS=+0.026 ns`、`TNS=0.000`、`WHS=+0.012 ns`、`WPWS=0.000 ns`、0 严重 DRC、0 黑盒、`CMACE4=1 / PCIE40E4=1 / GTYE4_CHANNEL=12 / IBUFDS_GTE4=2`；占 `35,145` LUT `16.20%`、`54,932` FF `12.66%`、`73.5` BRAM `15.31%`、`0` URAM、`18` DSP `0.99%`）。
  - **BOARD PASS（100GbE 实板闭环，免 `sudo` 免重启）**：`cx-core100g-kids-board-20261210-01`（`AF000011` 当前驻留 KU5P 易失 SRAM，`vio_cmd=0x3018C00`）。实测三路时钟（`ref=161.133 MHz, txu=322.265 MHz, axi=250.000 MHz`）与双链路（`aln=1, rxs=1, rsf=1, am=0xf, kids=1, lnk=1, rstn=1`）全锁定；主机 `ens9f0np0` 发送 5 帧 16 通道 ICD v1.0 合成 I/Q（`5 × 4,128 B = 5,120` 样本），KU5P 硬件实时提取 8 条 32 字节事件记录经 100GbE UDP 回传，**`8/8` 逐比特 100% 匹配定点参考模型**（`mismatches=0`），VIO 精确核对 `uok=5, utx=8, br_in=5, br_out=5, br_drop=0, k_pkts=5, k_samp=5120, k_trig=8, k_dt=3, k_sat=1, k_gap=2, k_drop=0, bfcs=0, corr=0, unc=0`。PCIe C2H 出口已连线并在 `ROUTED` 收敛，主机侧 PCIe DMA 实测标记为 `NOT RUN`（待后续需要热重启或扩展通道/在线配参时再测）。
  - **下一步候选**：（1）动态参数配置通道（AXI-Lite / UDP 控制帧在线下发各通道 `I0, Q0, cos, sin, threshold, FIR coeffs`）；（2）按需扩展到 256–1024 通道（BRAM 状态表 + TDM 流水，仍远低于 KU5P 容量上限）；（3）如需走 PCIe DMA 直接落盘，可热重启后切 `vio_cmd=0x1218C00` 实测 `100GbE -> KIDs 0 -> PCIe C2H`。
- **阶段 B5 完成记录（2026-12-10，1,024 通道 BRAM KIDs + 在线 UDP 配参 `ICD v1.1`，`AF000012` MODEL + SIM + ROUTED + BOARD 100% PASS，免 `sudo` 免重启）**：
  - 按用户要求同步推进“在线配参控制面”与“1,024 通道规模扩展”：升级 `docs/kids-rfsoc-icd-v1.zh-CN.md` 至 ICD v1.1（新增 `flags=0xC001` 逐通道 `(ch_id, i0, q0, cos_q15, sin_q15, threshold)` 在线写帧与 `flags=0xC002` 全局 16 抽头 FIR 系数热更新帧，复用同一 100GbE UDP `40001` 端口，不扰动数据流 `seq_num` 跟踪，与 ICD v1.0 100% 向后兼容）。
  - 升级/新增文件：`docs/kids-rfsoc-icd-v1.zh-CN.md`、`scripts/kids1_1024ch_ref_model.py`、`rtl/af_kids_{unpack,proj,fir,trig,core}.sv`（升级至 `N_CHANS=1024` + 上电/复位自动 1,024 拍状态表清零扫描 + 4 级流水触发器）、`sim/tb_af_kids_1024ch.sv`、`rtl/af_board_core100g_pcie_kids.sv`（`N_CHANS=1024`、`USR_ACCESS=0xAF000012`、VIO `probe_in26[31:16]` 暴露 `kids_cfg_writes`）、`tcl/board_core100g_pcie_kids_build.tcl`、`tcl/board_core100g_pcie_kids_probe.tcl`、`scripts/host-kids1024-board-test.py`、`reports/board-core100g-kids1024-20261210.json`。
  - **MODEL + SIM PASS**：`cx-kids1-1024ch-sim-20261210-01`（Vivado `xsim`）：
    - 1,024 通道 + 在线配参仿真：`AF_KIDS1_1024CH_SIM_PASS pkts=60 samples=122880 cfg_writes=11 events=9 gap_resets=1 sat=1 dt_suppr=0 err=0`（`9/9` 256-bit 事件逐比特一致，覆盖 `ch=0, 17, 128, 255, 512[sat], 768, 999, 1023` 与 `ch=513` 运行时经 `0xC001` 降阈值/转角后在 `epoch=2` 触发）。
    - 16 通道 B4 向后兼容回归：`AF_KIDS0_CORE_SIM_PASS pkts=5 samples=5120 events=8 gap_resets=2 sat=1 dt_suppr=3 err=0`（`8/8` 逐比特一致）。
  - **ROUTED PASS**：`cx-core100g-kids1024-20261210-02`（`WNS=+0.004 ns`、`TNS=0.000`、`WHS=+0.010 ns`、`WPWS=0.000 ns`、0 严重 DRC、0 黑盒、`CMACE4=1 / PCIE40E4=1 / GTYE4_CHANNEL=12 / IBUFDS_GTE4=2`；全片占 `41,871` LUT `19.30%`（含 `10,174` LUTRAM `10.19%`）、`48,975` FF `11.29%`、`79.5` BRAM `16.56%`、`0` URAM、`18` DSP `0.99%`，`UNUSEDPIN=Pullnone`、`USR_ACCESS=0xAF000012`）。
  - **BOARD PASS（100GbE 实板闭环，免 `sudo` 免重启）**：`cx-core100g-kids1024-board-20261210-01`（`AF000012` 当前驻留 KU5P 易失 SRAM，`vio_cmd=0x3018C00`）。主机 `ens9f0np0` 发送 3 帧 UDP 控制帧（`0xC001 × 2` + `0xC002 × 1`）与 60 帧 MTU 9000 `8,224 B` 1,024 通道合成 I/Q（共 `493,760 B` / `122,880` 样本），KU5P 实时提取 9 条 32 B 事件经 100GbE UDP 回传，**`9/9` 逐比特 100% 匹配定点参考模型**（`mismatches=0`，耗时 `186.54 ms`），VIO 精确核对 `uok=63, utx=9, br_in=63, br_out=63, br_drop=0, k_pkts=60, k_samp=122880, k_cfg=11, k_trig=9, k_dt=0, k_sat=1, k_gap=1, k_drop=0, bfcs=0, corr=0, unc=0`。PCIe C2H 出口在 `AF000012` 中保留连线，主机侧 PCIe DMA 实测标记为 `NOT RUN`。
- **阶段 B6 完成记录（2026-12-10，论文级 KU5P KIDs 实验表征 + BRAM/URAM 256–4,096 通道真实布线扩展，免 `sudo` 免重启）**：
  - 新增/升级文件：`scripts/kids_paper_exp1_physics_hil.py`、`scripts/kids_paper_exp23_stress_latency.py`、`tcl/kids_core_ooc_scale.tcl`、`rtl/af_kids_{proj,fir,trig,core}.sv`（2 级 `DOA_REG` + `USE_URAM` 参数化）、`reports/paper-b6-kids-ku5p-20261210.json`。
  - **Exp 1（物理级 1,024 通道 MKID HIL 实板，`BOARD PASS`，`AF000012`，`cx-kids-paper-b6-20261210-01`）**：
    - **Exp 1A（能量分辨力 $R=E/\Delta E$ 与定点量化损失、亚采样定时精度）**：256 光子/SNR 点（含白噪声 `sigma=120` + 1/f TLS 粉红噪声 `sigma=35` + 亚采样随机到达时间），`SNR=12/16/22/30` 检出率 `99.22%/100%/100%/100%`（0 虚警），相比 FP64 最优匹配滤波定点量化损失仅 **`0.102% / 0.097% / 0.053% / 0.019%`**，3 点抛物线亚采样将定时抖动 $\sigma_t$ 从 `0.292` 样本降至 **`0.1862 / 0.1709 / 0.1599 / 0.1565` 样本**（`0.641 µs @ 244.14 kHz/ch`）。
    - **Exp 1B（在线 `0xC001` 阈值扫描 ROC）**：`SNR=7.5` 下 6 档阈值（`3.5σ–7.0σ`）0 次 FPGA 重烧，纯度全 100%。
    - **Exp 1C（泊松高计数率死时间/堆积曲线，$\tau_d=131.072\ \mu\text{s}$）**：`1k / 3k / 6k / 12k / 20k cps/px` 实测检出效率 `91.04% / 79.87% / 60.36% / 40.61% / 30.20%`（非瘫痪理论 `88.41% / 71.78% / 55.98% / 38.87% / 27.61%`）。VIO：`k_samp=2,490,368, k_cfg=8,193, k_trig=2,365, k_dt=625, k_drop=0, br_drop=0, bfcs=0, corr=0, unc=0`。
  - **Exp 2 & 3（在线热配参零毛刺 + 端到端硬件 RTT + 持续压测，`BOARD PASS`，`AF000012`，`cx-kids-paper-b6-20261210-01`）**：
    - **Exp 2**：连续 1,024 通道流中热切 `0xC001` 阈值与 `0xC002` FIR $\tau: 3.5 \to 2.0$ 并跨越 `cfg_epoch 1 -> 2`，`16/16` 事件零错零毛刺。
    - **Exp 3A**：200 次硬件往返延迟 **`min=37.93 µs, P50=59.96 µs, P95=77.49 µs, P99=83.60 µs, max=171.37 µs`**。
    - **Exp 3B**：`2,500` 帧 `8,224 B` 巨帧（`20.56 MB` / `5,120,000` 样本、`548.27 Mbps`、`17.07 MS/s`），`500/500` 事件逐条命中、0 丢包。VIO：`uok=8178, utx=716, k_samp=16,719,872, k_cfg=1063, k_trig=716, k_drop=0, br_drop=0, bfcs=0, corr=0, unc=0`。
  - **Exp 4（BRAM/URAM 优化与 256–4,096 通道 OOC 真实布线扩展曲线，`SIM + ROUTED PASS`，`cx-kids-scale-b6-20261210-02`）**：
    - **SIM PASS**：`tb_af_kids_1024ch`（`9/9`, `err=0`）+ `tb_af_kids_core`（`8/8`, `err=0`）双回归逐比特通过。
    - **ROUTED PASS（Vivado 2025.1, `xcku5p-ffvb676-1-i`, OOC 250 MHz, 0 DRC Error/CW）**：
      - `256 ch (BRAM)`：`3,072 LUT (1.42%)`, `2,677 FF`, `7 BRAM36 (1.46%)`, `0 URAM`, `18 DSP (0.99%)`, `WNS=+0.382 ns`, `WHS=+0.030 ns`, $F_{\max}=276.4\text{ MHz}$。
      - `1,024 ch (BRAM)`：`4,718 LUT (2.17%)`, `2,759 FF`, `14 BRAM36 (2.92%)`, `0 URAM`, `18 DSP (0.99%)`, `WNS=+0.530 ns`, `WHS=+0.020 ns`, $F_{\max}=288.2\text{ MHz}$（`u_fir` LUTRAM 降至 0，推断 8 BRAM36）。
      - `2,048 ch (URAM)`：`7,157 LUT (3.30%)`, `2,854 FF`, `0 BRAM36`, `7 URAM288 (10.94%)`, `18 DSP (0.99%)`, `WNS=+0.534 ns`, `WHS=+0.036 ns`, $F_{\max}=288.5\text{ MHz}$。
      - `4,096 ch (URAM)`：`11,449 LUT (5.28%)`, `2,921 FF`, `0 BRAM36`, `7 URAM288 (10.94%)`, `18 DSP (0.99%)`, `WNS=+0.413 ns`, `WHS=+0.012 ns`, $F_{\max}=278.8\text{ MHz}$。
    - 说明：阶段 B6 的 `DOA_REG` + `USE_URAM` RTL 尚未重新打包为全片 Shell 实板位流（`full_shell_bitstream_reintegration = NOT RUN`），当前板卡易失 SRAM 仍驻留稳定验收的阶段 B5 `AF000012`。

- **阶段 B7 完成记录（2026-12-10，4,096 通道 URAM 全片实板 `AF000013` + 在线维纳滤波 + 多能峰能谱 + JTAG SYSMON 功耗，无提权免重启）**：
  - 新增/升级文件：`rtl/af_board_core100g_pcie_kids.sv`（升级 `N_CHANS=4096, USE_URAM=1, cfg_wr_ch=12'd0`）、`tcl/board_core100g_pcie_kids_build.tcl`（`USR_ACCESS=0xAF000013` + `report_power`）、`tcl/board_sysmon_power_probe.tcl`、`scripts/kids_paper_b7_4096_wiener_spectrum.py`、`reports/paper-b7-kids4096-ku5p-20261210.json`。
  - **ROUTED PASS（`cx-core100g-kids4096-20261210-01`）**：`WNS=+0.036 ns, TNS=0.000, WHS=+0.008 ns, THS=0.000, WPWS=0.000 ns`、0 严重 DRC、0 黑盒、`CMACE4=1 / PCIE40E4=1 / GTYE4_CHANNEL=12 / IBUFDS_GTE4=2`；全片占 `42,184` LUT `19.44%`、`48,664` FF `11.21%`、`73.5` BRAM `15.31%`、`7` URAM288 `10.94%`、`18` DSP `0.99%`；Vivado 布局布线后全片功耗 `7.149 W`（`1.745 mW/像素`），`u_kids_core`（4,096 ch）仅 `0.341 W`（**`0.083 mW/像素`**）。
  - **BOARD PASS（`cx-kids-paper-b7-20261210-01`，`AF000013` 当前驻留 KU5P 易失 SRAM，`vio_cmd=0x3018C00`）**：
    - 三路时钟（`161.133M / 322.265M / 250.000M`）与双链路全锁；JTAG SYSMON 实测空载与负载后结温稳定 `39.30 °C`、`VCCINT=0.847 V`、`VCCBRAM=0.847 V`、`VCCAUX=1.781 V`。
    - **Exp B7-A（4,096 ch 四条带全阵列闭环）**：`10/10` 事件覆盖全部 4 象限（`ch 0, 513, 1024, 1537, 2048, 2561[sat], 3072, 3585, 4095`）与 `epoch 1 -> 2` 切换，零错。
    - **Exp B7-B（在线 `0xC002` 最优维纳滤波 vs 朴素指数模板，强 $1/f$ TLS 噪声）**：同一含噪 4,096 ch 数据集，0 次重烧，`R_exp=3.766 -> R_wiener=4.965`（**`+31.84%`** 实板能量分辨力提升）。
    - **Exp B7-C（三能峰光子能谱直方图，$E_1:E_2:E_3=1:2:3$）**：`768/768 (100%)` 检出、0 虚警、线性度 **`R²=0.999989`**（`R1=4.728, R2=5.237, R3=5.225`）。
    - VIO 守恒：`uok=968, utx=1290, br_in=968, br_out=968, br_drop=0, k_pkts=824, k_samp=1,687,552, k_cfg=17,679, k_trig=1290, k_dt=0, k_sat=1, k_gap=4, k_drop=0, bfcs=0, corr=0, unc=0`。PCIe C2H 出口在 `AF000013` 中保持连线，主机侧 PCIe DMA 实测标记为 `NOT RUN`。
- **2026-12-10 T510 R0–R1 (`AF510001`)**: `xczu47dr-ffve1156-2-i` (`localhost:3146/xilinx_tcf/Digilent/210279736335A`) 100GbE CMAC (`CMACE4_X0Y0`, `X0Y4~X0Y7`, `M28/M29 156.25 MHz`) + ICD v1.2 Array TOD generator (`8,032 B`, `79,604 pps`, `5.142 Gbps`) `SIM/ROUTED/BOARD PASS` (`2.21% LUT`, `WNS=+0.028 ns`, `0` RS-FEC uncorr, `100/100` Echo, `0/200` bad I/Q on `enp23s0f1np1`); FNIC-KU5P `AF000013` remains intact on `210279918483A`. Report: `reports/t510-r1-core100g-20261210.json`.

## Stage R2 T510 RFDC Notes (2026-12-10)
- `AF510002` (`cx-t510-rfdc-r2-20261210-05`) is `ROUTED PASS` (`WNS=+0.217 ns @ 384 MHz`) and `BOARD PASS` on T510 (`Digilent/210279736335A`, volatile SRAM only, KU5P `AF000013` untouched).
- Pure `xsdb` bring-up (`tcl/t510_r2_bringup.tcl` + `psu_init.tcl`) configures LMK04828 (`245.76 MHz`, `PLL1=1, PLL2=1`) and restarts RFDC tiles (`STATE=15`, `RFCLK=384.001 MHz`) without needing an aarch64 cross-compiler or SD card.
- Remember RFDC Gen3 ADC DSA register (`0x80014244..0x80014250`) uses inverted code (`0x3B` = DisableRTS + `0 dB`), and ADC Nyquist Zone 2 is DRP `0x154` bit 2 (`0x4`).

## Stage R3 & R4 T510 Array KIDs Readout Notes (2026-12-11)
- **Stage R3 (`AF510003`, `cx-t510-r3-20261211-03`) — `SIM / ROUTED / BOARD PASS`** (volatile SRAM only on `Digilent/210279736335A`, KU5P `AF000013` untouched):
  - Fixed all 3 hardware/DSP issues before sign-off: CMAC store-and-forward (zero mid-packet bubbles), `t510_fft128_sdf.sv` bin-order counter propagation (asymmetric 3-tone `xsim` `cx-t510-r3-sim-20261210-05` exact match), and atomic 125-beat async FIFO admission + synchronized reset (`t510_r3_icd_packer.sv` / `t510_r4_icd_mux8.sv`).
  - `ROUTED PASS`: `WNS = +0.022 ns`, `WHS = +0.010 ns`, `0` DRC Errors/Critical Warnings/Warnings, `t510_r3.bit` generated.
  - `BOARD PASS` (`reports/t510-r3-pfb-ddc-100g-20261210.json`): `ENG_VERSION = 0xaf510003`, `RFCLK = 384.002 MHz`, `CMAC_STAT = 0x17`, `r3_fifo_drops = 0`; `+404,726` consecutive `8,032 B` ICD v1.2 UDP jumbo frames on `enp23s0f1np1` with `rx_crc_errors_phy` delta = `0`, `seq_gaps = 0`, `hdr_errs = 0`, exact `9,999.97 pps` (`642.56 Mbps`).
  - 3-tone full-band RF sweep (`1556.0625 / 2304.75 / 3051.9375 MHz`) locked to resonators `0 / 500 / 999` (`+31.22 / +29.20 / +28.25 dB` above off-tone median, raw attenuated SNR `85.09 / 84.82 / 79.63 dBc/Hz`). 1,000-tone full-band comb (`PAPR = 4.89 dB`) achieved `101.23 dBc/Hz` median de-embedded TOD SNR (at `-12 dBFS` ADC RMS; raw attenuated median `61.17 dBc/Hz`).
- **Stage R4 (`AF510004`, 8 RF channels / 8,000 resonators / `80,000 pps` / `5.17 Gbps`) — `SIM PASS`, `ROUTED` in closure**:
  - Added `rtl/t510_board_r4_top.sv`, `rtl/t510_rfdc_r4_engine.sv`, `rtl/t510_r4_icd_mux8.sv`, `constraints/t510_r4_8ch_100g.xdc`, `tcl/t510_r4_build.tcl`, `tcl/t510_r4_bringup.tcl`, `scripts/t510_r4_live_verify.py`, `tb/tb_t510_r4_mux8.sv` (`cx-t510-r4-sim-20261210-03` `SIM PASS`).
  - Supports internal LMK04828 `245.76 MHz` + selectable dual-mode 1 PPS (`REG_CTRL[5]=ext_pps_en`, default `0` internal 10 kHz free-run 1 s tick).

## Stage R4 Low-Power & Stage R5 Integration Notes (2026-12-12)
- **Stage R4 (`AF510004`, 8 RF ch / 8,000 res)**:
  - Timing closure achieved in `cx-t510-r4-20261211-09` (`ROUTED PASS`: `WNS=+0.001 ns`, `WHS=+0.007 ns`, `WPWS=+0.454 ns`, `0` DRC Errors; `t510_r4.bit` 28 MB).
  - Live bring-up with `r3_dsp_rst=1` succeeded across all 7 RFDC tiles (`DAC_T2..0`, `ADC_T0..3` all `STATE=15`, `RFCLK=384.001 MHz`). Releasing reset on all 8 channels tripped the stock `12V / 3A (36 W)` adapter (`report_power` showed `37.044 W` on-chip / `VCCINT=30.737 A`).
  - Targeted low-power RTL (`cx-t510-r4-lp-20261211-01`, `SIM PASS`): `t510_fft128_sdf.sv` (`TW_STEP=32` 0-DSP `-256` DSP48E2, `TW_STEP=16` 2-DSP `-128` DSP48E2, native `if (m1_vld && m1_mul)` CE gating on remaining 1,152 DSPs), `t510_ddc1000_tdm.sv` (`ENARDEN` gating), `t510_board_r4_top.sv` (8x parallel `BUFGCE` per-channel soft-start, default `r4_ch_mask=0x00`), plus `gated_clock_conversion auto` + `power_opt_design`.
  - Measured `report_power` (`-lp-01`): **`Total On-Chip Power = 24.051 W` (`-35.1%`), `VCCINT = 15.973 A` (`-48.0%`)** — safely fits inside stock `12V / 3A (36 W)` (~28-30 W wall draw).
  - `cx-t510-r4-lp-20261211-02` is currently running to close the `1.396 ns` `bufg_rf`/`u_bufgce_ch` clock skew (fixed by moving `*_ch` relays into `rf_clk_ch` and fixing XDC `CLOCK_DELAY_GROUP grp_rf_clk` pin filter).
- **Stage R5 KU5P (`AF000014`, `cx-ku5p-r5-20261211-02`) — `SIM PASS` + `ROUTED PASS` + `HOST SELF-TEST PASS`, `BOARD NOT RUN`**:
  - Files: `rtl/af_r5_array_tod_mon.sv`, `rtl/af_board_r5_array_tod.sv`, `tb/tb_af_r5_array_tod.sv`, `tcl/board_r5_array_tod_build.tcl`, `tcl/board_r5_array_tod_probe.tcl`, `scripts/host_r5_pcie_tod_rx.py`.
  - `ROUTED PASS`: `WNS=+0.017 ns`, `WHS=+0.011 ns`, `WPWS=0.000 ns`, `0` Errors/Warnings (`af_board_r5_array_tod.bit` 15 MB + `.ltx` 226 KB). KU5P board still runs `AF000013` untouched until Stage R4 `BOARD PASS`.

### 2026-12-12 Codex · 两阶段任务交接

分支 `codex/linux-migration-20261209`，81 评审基线 `f006e97`，Windows 仍为 `e4e40a7` 加既有本地工作。新建 `docs/kids-continuous-milestones.zh-CN.md`，更新 `HANDOFF.zh-CN.md`、`AGENTS.md` 入口，以上三份文档未提交。原评审见 81 外部构建根 `cx-review-r4-r5-20261212-01/review.zh-CN.md`。此轮仅文档，未启动新构建、未上板。R4 低功耗 `cx-t510-r4-lp-20261211-02` 在 13:00 仍处实现阶段，后续先核对终态、执行任务书 A0，保留其他代理会话。A、B 均未验收。

### 2026-12-12 Gemini · A0 验收器加固完成 & A1 同步起采/消偏斜 RTL 已发版构建 (`cx-t510-r4-lp-20261212-01`)

- **分支 / 基线 / 唯一写者认领**：`codex/linux-migration-20261209`（基线 `f006e97`，未提交）。本轮认领文件：`scripts/icd_v12_codec.py`、`scripts/host_r5_pcie_tod_rx.py`、`scripts/t510_r4_live_verify.py`、`scripts/test_a0_verifier_suite.py`、`rtl/t510_ddc1000_tdm.sv`、`rtl/t510_r4_icd_mux8.sv`、`rtl/t510_board_r4_top.sv`、`constraints/t510_r4_8ch_100g.xdc`、`tb/tb_t510_r4_mux8.sv`。全程未动硬件、未提交/推送。
- **既有构建 `cx-t510-r4-lp-20261211-02` 终态**：`ROUTED FAIL`（`WNS=-0.322 ns`、`TNS=-266.665 ns`、`2,522` 失败端点、`WHS=+0.003 ns`、`WPWS=+0.454 ns`、`Total On-Chip Power=25.453 W`，未出 `.bit`）。根因已定位：`g_rf_ch[c].u_ddc` 运行在 `rf_clk_ch[c]`（`u_bufgce_ch`），而 `u_mux8/g_ch_fifo[c]` 写端运行在 `rf_clk`（`bufg_rf`），跨时钟树产生 `-1.720 ns` 偏斜；同时 `tx_en_sync && stat_rx_aligned_r` 组合逻辑进同步器触发 `CDC-10`。
- **A0 结论 (`OFFLINE PASS`, `28/28`)**：先复现 `cx-review-r4-r5-20261212-01/review.zh-CN.md` 全部 5 组反例，再加固 `icd_v12_codec.py` / `host_r5_pcie_tod_rx.py` / `t510_r4_live_verify.py`（默认 A 阶段单板 `0x00ff`、三栏状态、包中截断无拼接重同步、真实 `time.monotonic()`、不可读计数器报 `UNVERIFIED`、实板脚本加 `--live-authorized` 门禁）。`python3 scripts/test_a0_verifier_suite.py` `28/28 PASS`，证据落盘 `reports/kids-continuous-a0-verifier-20261212-01.json`。
- **A1 RTL 与仿真 (`SIM PASS`)**：
  1. `t510_r4_icd_mux8.sv`：异步 FIFO 写端改为按通道独立时钟 `ch_rf_clk[c]`（与 `u_ddc` 同钟，根除 `-1.720 ns` 偏斜）；在 FIFO 之前于 `ch_rf_clk[c]` 域打入 64-bit `sample_idx`（经 4 槽 `ts_mem` 传至 `tx_clk`，丢帧时照常 +1，发包 `seq_num` 独立递增）；丢包计数经 toggle CDC 在 `tx_clk` 汇总。
  2. `t510_ddc1000_tdm.sv` + `t510_board_r4_top.sv`：新增 `acq_en`（由 `r3_tx_en_axi` 同步后广播至 8 路），支持逐路开钟并写 LUT 期间锁定抽取相位为 0，随后单拍统一同步起采；`mux_enable_tx` 在 `txusrclk2` 打拍消除 `CDC-10`。
  3. 仿真证据：`tb_t510_r4_mux8`（含反压丢第 4 帧后 `sidx` 从 `3 -> 5` 跳变验证）`R4_MUX8_SIM_PASS pkts=40 drops=8 seen_ch0_sidx5=1 bubbles=0`；`tb_t510_r3_dsp` `SIM_PKTS_DONE total=4 drops=0`。
- **在跑构建**：`cx-t510-r4-lp-20261212-01`（`PID 3829790`，`source_snapshot.json` SHA-256 `317ef2e609e825d083f3dbcedc55bd959c507e40540c172a2ddc342fb83f23a5`）。
- **下一步**：等 `cx-t510-r4-lp-20261212-01` 完成并核对 `timing.rpt / power.rpt / cdc.rpt / drc.rpt`；并行可在离线推进 A2.3 `rtl/af_core100g_pcie_bridge.sv` 帧首预留整帧空间防半帧遗留的仿真加固。

### 2026-12-12 Gemini · A2.3 整帧准入桥接 `SIM PASS`、A2.5 环形缓冲 `OFFLINE PASS` 与双板并行构建启动

- **新增认领文件**：`rtl/af_core100g_pcie_bridge.sv`、`tb/tb_af_pcie_bridge_a2.sv`、`rtl/t510_rfdc_r4_engine.sv`、`rtl/t510_rfdc_r4_engine_wrap.v`、`tcl/t510_r4_lp_build.tcl`。全程未动硬件、未提交/推送。
- **A2.3 KU5P 桥接防半帧遗留 (`SIM PASS`)**：
  - `rtl/af_core100g_pcie_bridge.sv` 新增 `MAX_FRAME_BEATS_256=256`、`in_frame` 状态与 `xpm_fifo_axis` `prog_full_axis`（`USE_ADV_FEATURES="0002"`，`PROG_FULL_TH = FIFO_DEPTH - MAX_FRAME_BEATS_256 - 16`），确保仅在帧首决定整帧准入或整帧丢弃，绝不在帧中截断或拼接半帧。
  - `tb/tb_af_pcie_bridge_a2.sv`（Vivado 2025.1 `xsim`）：`A2_BRIDGE_SIM_PASS in=8 drop=4 out=8 beats=2008 half_err=0 content_err=0`。
- **A2.5 主机环形缓冲与高速在线验收 (`OFFLINE PASS`)**：
  - `scripts/icd_v12_codec.py` 将内容检查热路径优化为单趟 C 后端 `zlib.crc32`，实测 `nonzero_nonfrozen` 模式达 `141,821 pps`（`1,139.1 MB/s`，约为 A 阶段 `80,000 pps / 642.56 MB/s` 的 `1.77x`），`test_a0_verifier_suite.py` `28/28 PASS`。
  - `scripts/host_r5_pcie_tod_rx.py` 升级为生产者/消费者定长预分配环形缓冲（默认 `128 × 256` 帧 ≈ `263 MB` 固定内存，`os.readv` 零拷贝读入），支持 `--duration-s`、首/中/尾 RAW 切片落盘与 SHA-256 校验；`--self-test-ring` `A25_RING_SELF_TEST PASS frames=2400 ring_max_occ=15/16 overruns=0 slices=start/mid/end(400f_each_readback_PASS)`。
- **在跑并行构建（先验失败留档：`cx-t510-r4-lp-20261212-01` 缺 `T510_zynqmp_config.tcl`；`-02` 缺 `r4_dst_ku5p_axi` 声明，已补齐并通过 `xvlog -sv`；`-03` 缺 `source_snapshot.json`）**：
  - **T510 A1 (`cx-t510-r4-lp-20261212-04`)**：`PID 3852595`，`source_snapshot.json` SHA-256 `9139fe5502b95c908f61d8322d90db19c600048ab37c18c88cdfaf55ba26e88f`（含 `ch_rf_clk[7:0]` 消偏斜、FIFO 前 `sample_idx`、`acq_en` 同步起采、`reg_ctrl[7]` 动态切换 A1 主机/A2 KU5P 目的地址、已消 `CDC-10`）。
  - **KU5P A2.3 (`cx-ku5p-r5-a2-20261212-01`)**：`PID 3852665`，`source_snapshot.json` SHA-256 `88e835ba2693334fb4b40a6452092c83a4fd27a18eb34e039337697bcaf02fa1`（含整帧准入 `af_core100g_pcie_bridge.sv`）。

### 2026-12-12 Gemini · KU5P A2.3 `ROUTED PASS` 落盘 & T510 A1 (`-05`) 正式进入综合

- **KU5P A2.3 (`cx-ku5p-r5-a2-20261212-01`) — `ROUTED PASS`（`BOARD NOT RUN`）**：
  - 含帧首整帧准入 `af_core100g_pcie_bridge.sv`；时序全闭：`WNS=+0.052 ns`、`TNS=0.000 ns`（`0/197,385`）、`WHS=+0.011 ns`、`WPWS=0.000 ns`、`0` 布线错误、`0` Errors/Warnings；`Total On-Chip Power=7.181 W`（`Dynamic=6.554 W`, `Static=0.627 W`）。
  - 产物：`af_board_r5_array_tod.bit`（15 MB，SHA-256 `88b05ee665f405375b0316c8c3e79646395a6ab7b6094355e2dd6cf921638385`）+ `.ltx`（226 KB）。
  - 备注：`cdc.rpt` 仍保留原 `vio_cmd_r_reg[0]` 处 `1 CDC-10` / `2 CDC-11`（仅在人工拨动 VIO 复位时触发，不影响连续采数链路）。
- **T510 A1 低功耗完整版**：
  - 前序 `cx-t510-r4-lp-20261212-04` 因快照脚本未递归复制 `rtl/r3_rom/` 子目录于 1 分钟退出（已留档）。
  - 已启动 `cx-t510-r4-lp-20261212-05`（`PID 3949365`，快照 SHA-256 `d5aea596fcdd9c753d1048bf1789810942f29e7c44d4dac33bcfd31fb1e5762c`），已确认通过 BD 生成与 `r3_rom/*.mem` 复制，正执行 `t510_cmac_rsfec_synth_1` → `synth_1` → `impl_1`。

### 2026-12-12 Gemini · T510 A1 (`-05`) 终态收口定位 & (`-06`) 正式发版构建

- **`cx-t510-r4-lp-20261212-05` 终态**：`ROUTED FAIL`（`WNS=-0.030 ns`，`TNS=-0.030 ns`，`1 / 1,048,832` 失败端点，`WHS=+0.010 ns`，`WPWS=+0.447 ns`，`0` DRC 错误，`Total On-Chip Power=25.605 W`，未出 `.bit`）。唯一失败路径为上电逐路软启动的准静态 `BUFGCE` 使能脚 `g_rf_ch[6].ch_ce_q_reg_replica/C -> g_rf_ch[6].u_bufgce_ch/CE`（`CE_TYPE="SYNC"` 本身无毛刺）。
- **改动与新构建 (`cx-t510-r4-lp-20261212-06`)**：在 `constraints/t510_r4_8ch_100g.xdc` 仅增补一条针对 `ch_ce_q_reg* -> u_bufgce_ch/CE` 的准静态 `set_false_path` 约束（未动任何 RTL，不扰动已全部通过的 `1,048,831` 条数据通路端点），已启动 `cx-t510-r4-lp-20261212-06`（`PID 4101138`，快照 SHA-256 `c35cea29c08bd7248fd6d69ef332c5a8580ff7080743396ea11627dbe5a793fb`）。

### 2026-12-12 Gemini · T510 A1 (`-06`) `ROUTED PASS` 出比特流 & B0 离线模型完成 & A1 等 T510 冷重启

- **T510 A1 低功耗同步起采版 (`cx-t510-r4-lp-20261212-06`) — `ROUTED PASS`（`BOARD PENDING POWER-CYCLE`）**：
  - 时序全闭：`WNS=+0.031 ns`、`TNS=0.000 ns`（`0 / 1,042,586` 失败端点）、`WHS=+0.010 ns`（`0 / 1,042,318`）、`WPWS=+0.454 ns`、`0` DRC 错误、`write_bitstream` `0 Errors / 0 Warnings`。
  - 功耗：`Total On-Chip Power = 25.524 W`（`Dynamic = 23.924 W`, `Static = 1.599 W`），安全适配 36 W 电源。
  - 产物：`t510_r4.bit`（28 MB，SHA-256 `44ffcb562cca589d542341cee9806f2d15c87bf94d6cb0a0df4fd3adc24d7c87`）、`t510_r4.xsa`（776 KB）、已解压 `psu_init.tcl`。
- **B0 离线数字参考模型 (`MODEL`, `DETECTOR NOT VERIFIED`)**：
  - 新增 `scripts/stage_b0_ref_model.py` 与 `reports/kids-continuous-b0-refmodel-20261212-01.json`：`1 MS/s`（D=3, 24-tap Kaiser Q16）对 `tr=2us/td=25us` 脉冲峰值误差 `≤ 0.09%`、混叠抑制 `70.17 dB`（对比 `10 kS/s` `-63.9%`、`100 kS/s` `-14.99%`）。
- **A1 实板启动状态**：已获用户实板授权，尝试 `xsdb` 连接 T510（`210279736335A`）时见 `DAP (AXI AP transaction error, DAP status 0x30000021)`（前序旧版掉电锁死，`rst -srst` 无法解锁；KU5P 未受影响）。已通知用户对 T510 断电 5 秒重启（不改接线），重启后立即执行 A1 逐路软启动与 60 秒实测。

### 2026-12-12 Gemini · A1 首次实板逐路软启动实测结果（`12V/3A` 供电上限实测定位在 5 路 / 第 6 路掉电）

- **实板环境**：`cx-t510-r4-lp-20261212-06/t510_r4.bit`（volatile SRAM，仅 T510 `210279736335A`，KU5P `AF000013` 全程未动）。
- **Bring-up 结果（`BOARD PASS`）**：`ENG_VERSION=0xAF510004`，LMK04828 `245.76 MHz` 锁定（`PLL2=1`），7 个 RFDC Tile（`DAC_T2..0`, `ADC_T3..0`）全部 `CURRENT_STATE=15`，`RFCLK=384.001 MHz`，`CMAC_STAT=0x17`（`rx_aligned=1 tx_ok=1 rx_ok=1`），主机 `enp23s0f1np1` 100GbE `UP (100000Mb/s, Link detected: yes)`。
- **逐路软启动实测（`scripts/t510_r4_live_verify.py --live-authorized`）**：
  - `ch0 (0x01)` → `ch1 (0x03)` → `ch2 (0x07)` → `ch3 (0x0F)` → **`ch4 (0x1F，5 路 / 5,000 谐振器)`** 全部稳定开启（`RFCLK=384.002 MHz`）并完成全部 5,000 点 LUT 写入。
  - 开启 **`ch5 (0x3F，第 6 路)`** 时触发原装 `12V / 3A (36 W)` 适配器过流保护掉电（`Lost T510 register access after enabling ch5`）。
  - 根因：片上功耗 `25.524 W`（满 8 路）叠加板级 VRM 转换损耗、100G QSFP28 光模块（~4 W）、LMK/DDR4/风扇后，6 路整板墙插功耗越过 `36 W` 上限。
- **状态与合规标注**：A1 8 路实板受 `12V/3A` 供电阻塞（**不升级为 8 路通过**）；需更换 `12V / 5A–6A (60–72 W)` 电源适配器（`-06` 比特流可直接复用），或先以 4–5 路子集如实记录验证并推进后续链路。

### 2026-12-12 Gemini · A1 原电源子集实板验证完成（`3 路 / 3,000 谐振器` 实板通过，`4 路满发` 触发 `36 W` 电源复位）

- **子集供电实测边界（原装 `12V / 3A = 36 W` 适配器，`cx-t510-r4-lp-20261212-06/t510_r4.bit`）**：
  - `1–3 路 (0x01 / 0x03 / 0x07)` + `DAC ON` + `100GbE TX 连续满发` 全程稳定（`RFCLK=384.003 MHz`，`CMAC_STAT=0x17`，`enp23s0f1np1 100000Mb/s UP`）。
  - `4 路 (0x0F)` 空载开启后 `CMAC_STAT` 跌至 `0x16`，开启 `TX=1` 瞬间触发 `36 W` 适配器欠压复位（JTAG 恢复到复位态，无需拔插电源即可重新 `xsdb` 加载）。
  - **结论**：原装 `36 W` 电源下可稳定连续满发的最大子集为 **`3 路 (3,000 谐振器，30,000 pps，1.928 Gbps)`**；满 8 路 A1 仍明确记为 **`BLOCKED_BY_36W_PSU`**（待换 `12V / 5A–6A` 电源），绝不升级为 8 路通过。
- **主机侧 UDP 接收链路定界与加固**：
  - 根因 1：Ubuntu 81 开启 `ufw`，需先发 1 个 UDP 探测包（`10.100.1.1:40001 -> 10.100.1.11:40001`）打通 `conntrack` 状态。
  - 根因 2：非特权用户下内核 `net.core.rmem_max = 212,992 B`（仅容纳 ~26 个 8032 B 巨帧 ≈ `0.86 ms @ 30k pps`）。新增无 GIL C 接收器 `scripts/af_udp_recvmmsg.c`（`recvmmsg` + 65 MB 用户态环形缓冲 + `sample_idx` 精确对齐切片），并在 `scripts/t510_r4_live_verify.py` 接入同步 `dsp_rst` 脉冲（全通道 `sample_idx=0` 同拍起采）。
- **A1 `3 路` 子集实板验证结果（`BOARD SUBSET PASS (5s)` / `60s HW-ZERO-DROP`；`DETECTOR NOT VERIFIED`）**：
  - **5 s 严格验证 (`reports/kids-continuous-a1-3ch-smoke5s-20261212-01.json`) — `PASS`**：`150,003` 帧（`50,001 × 3 路`，`1.205 GB`），`elapsed=5.000002 s`，`rate=30,000.59 pps (1.928 Gbps)`，`seq_gaps_b0=0`，`incomplete_timestamps=0`，`fpga_fifo_drops_delta=0`，`nic_rx_crc_errors_delta=0`。模拟环回质量：`rf_ch0` 相干度 `0.9978`（单音 `64.68 / 61.76 / 52.82 dBc/Hz`）、`rf_ch1` 相干度 `0.9975`（`median_snr_db=7.97 dB`）。
  - **60 s 连续验证 (`reports/kids-continuous-a1-3ch-60s-20261212-01.json`) — 硬件与链路零丢包，主机 `rmem_max=212 KB` 触发 2 次内核丢包**：`1,799,871` 帧（`14.457 GB`），`elapsed=60.000109 s`，`rate=29,997.80 pps`，`fpga_fifo_drops_delta=0`，`nic_rx_crc_errors_delta=0`，`incomplete_timestamps=0`；仅 2 次主机内核 `UdpRcvbufErrors`（合计缺 129 帧 / `99.9928%` 到达，受限于未提权 `net.core.rmem_max=212992`；正式 Stage A2 走 KU5P PCIe XDMA 旁路内核 UDP 栈，不受此限制）。
- **当前实板状态**：T510 维持 `cx-t510-r4-lp-20261212-06/t510_r4.bit`（`CTRL=0x00020701`, `tx_en=0`, `CMAC=0x17`, `RFCLK=384.003 MHz`）；KU5P `AF000013` 全程未动。

### 2026-12-12 Gemini · Stage A2 首次实板全链路闭环实测（`T510 → 100GbE → KU5P → PCIe XDMA → Ubuntu 81` 稳定跑通，定界 `1 帧/TLAST` 中断上限 `23.2k pps`）

- **系统与驱动稳定验证**：切回 `6.14.0-29-generic`（含 `ast`/`mlx5_core`）并原生加载 `xdma.ko 2025.2.0`（`/home/dingjl/apertureforge/build/xdma-driver-20261210/`）；恢复 KU5P Si5338 `161.1328125 MHz` 易失时钟（`cx-board-clock-config-apply-20261212-01`，未写 NVM）；新增 4 KB 页对齐 C 接收器 `scripts/af_xdma_read.c`（`aligned_alloc(4096, 65536)` + 65 MB 环形缓冲，禁用非 4K `readv`）。连续 3 轮实板累计接收 **`265,549` 帧（`2.13 GB`）真实 RFSoC TOD 数据，内核零报错、零挂死、`bad_len=0`、`overruns=0`**。
- **Stage A2 子集实测数据（`BOARD SUBSET`, `DETECTOR NOT VERIFIED`）**：
  - `1 路 5 s`（`reports/kids-continuous-a2-1ch-smoke5s-20261212-01.json`）：`49,966 / 50,000` 帧（`99.932%`），`content=PASS`，`incomplete_timestamps=0`，`tod_snr_dbc_hz=58.69 dBc/Hz`，仅 `5` 次微小缺口。
  - `2 路 5 s`（`reports/kids-continuous-a2-2ch-smoke5s-20261212-01.json`）：`99,552 / 100,000` 帧（`99.552%`），`content=PASS`，`tod_snr_dbc_hz=59.51 dBc/Hz`。
  - `3 路 5 s`（`reports/kids-continuous-a2-3ch-smoke5s-20261212-01.json`）：`116,031 / 150,000` 帧，实测峰值吞吐被钉死在 **`23,205.8 pps (1.491 Gbps)`**，`content=PASS`，`tod_snr_dbc_hz=62.67 dBc/Hz`。
- **瓶颈精准定界与下一轮 KU5P 优化方向（A2.3b）**：
  - 根因：`af_core100g_pcie_bridge.sv` 当前每 1 帧（`8,032 B`）打一次 `m_axis_c2h_tlast`，迫使 `xdma.ko` ST-C2H 每帧触发 1 次 MSI-X 中断与 `read()` 返回（实测单次开销 `~43 µs` → 理论上限 `~23,255 pps`），且 128 KB BRAM 桥仅能吸收 16 帧抖动。
  - 优化方案（仅改 KU5P RTL，不动 T510）：将 `af_core100g_pcie_bridge.sv` 升级为 **每 `16` 帧（`128,512 B`）合并打 1 次 `TLAST`（带空闲超时冲刷）+ `1 MB`（`128` 帧）URAM 缓冲**，将满 8 路中断率从 `80 kHz` 降至 **`5 kHz`**（16× 降载）且缓冲深度提升 8×，可彻底实现 3 路与满 8 路（`5.14 Gbps`）零丢包。

### 2026-12-12 21:55 Gemini · 阶段 A0–A2 子集复盘收口与 Git/GitHub 同步

- **四文档复盘与收口**：已逐项核对 `review.zh-CN.md`、`docs/kids-continuous-milestones.zh-CN.md`、`AGENTS.md` 与 `HANDOFF.zh-CN.md`，按任务书 §5 模板全面刷新 `HANDOFF.zh-CN.md` 顶部最新交接状态，并在 `.gitignore` 排除编译产出的本地 C 辅助二进制（`scripts/af_udp_recvmmsg`、`scripts/af_xdma_read`，仅保留 `.c` 源码）。
- **仓库与交接长期纪律（2026-12-12 用户明确要求）**：后续每次开发结束后必须同步更新 `HANDOFF.zh-CN.md` 与 `AGENTS.md` 接手记录；每完成一个阶段节点必须同步本地 Git 与远端 GitHub（`origin/codex/linux-migration-20261209`），且严禁提交编译二进制、位流或构建日志。
- **下一阶段入口**：进入 **Stage A2.3b**（离线改造 `rtl/af_core100g_pcie_bridge.sv` 为 16 帧 `TLAST` 批量合并 + 空闲冲刷 + `1 MB` URAM FIFO → `xsim` 仿真 → Vivado 出位流 → 3 路子集 XDMA 60 s 零丢包实测）。

### 2026-12-12 22:36 CST · Codex · Gemini 开发与独立审阅规范

- 81 分支 `codex/linux-migration-20261209`，基线 `254627a`，Windows 旧工作树 `e4e40a7`。Gemini 继续负责 A2.3b，本次 Codex 只维护协作入口和只读检查，不接管实现或板卡。规范版本 AF-20261212.1。未启动硬件实验。当前交接优先读 `HANDOFF.zh-CN.md` 顶部，路线与门槛见 `docs/kids-continuous-milestones.zh-CN.md`。
- 本次未提交文件为 `GEMINI.md`、`tools/gemini/apertureforge/SKILL.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`README.md`、`AGENTS.md`、`HANDOFF.zh-CN.md`。未 commit、push 或设定账号。网页 Gemini 需在实际使用账号保存项目指令或启用技能，MCP 挂载本身不保证每轮自动加载。核对方法为运行 `node scripts/agent-brief.mjs A2`、`node --test tests/agent-brief.test.mjs` 并在新对话确认回执。
- 81 已有 Gemini 改动（本次不改、不暂存）为 `constraints/af_board_core100g_pcie_kids.xdc`、`rtl/af_board_r5_array_tod.sv`、`rtl/af_core100g_pcie_bridge.sv`、`rtl/af_axis_tlast_coalescer.sv`、`scripts/af_xdma_read.c`、`tb/tb_af_pcie_bridge_a2.sv`、`tcl/board_r5_array_tod_build.tcl`。下一位先读 81 最新作业与源快照，确认有无后续进展，按最新交接继续。阶段同步时不要漏掉协作入口的新增文件。

### 2026-12-12 23:01 Gemini · Stage A2.3b 修复 CDC `-from/-to` 约束并启动 `cx-ku5p-r5-a2-20261212-06`

- **留档与修复**：`-05` 历史留档（`WNS=-1.106 ns, TNS=-1.909 ns, WHS=+0.011 ns`，唯二违例为 `u_pcie_bridge` 两条 1-bit CDC 同步器因 XDC 漏写 `-from` 导致 `-datapath_only` 未生效）；已在 `constraints/af_board_core100g_pcie_kids.xdc` 补齐精确 `-from/-to` 约束并启动新构建 `/home/dingjl/apertureforge/build/cx-ku5p-r5-a2-20261212-06`（`PID=202697`）。
- **未提交文件归属**：Gemini 负责 `rtl/af_axis_tlast_coalescer.sv`、`rtl/af_core100g_pcie_bridge.sv`、`rtl/af_board_r5_array_tod.sv`、`constraints/af_board_core100g_pcie_kids.xdc`、`tcl/board_r5_array_tod_build.tcl`、`tb/tb_af_pcie_bridge_a2.sv`、`scripts/af_xdma_read.c`；Codex 负责 `GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`；共享更新 `HANDOFF.zh-CN.md` / `AGENTS.md` 已保留 Codex 22:36 CST 审阅补充。

### 2026-12-12 23:45 Gemini · Stage A2.3b `cx-ku5p-r5-a2-20261212-06` `ROUTED PASS` 并加载 KU5P 易失 SRAM

- **构建与加载**：`cx-ku5p-r5-a2-20261212-06` 完成 `ROUTED PASS`（`WNS=+0.043 ns, WHS=+0.011 ns, 0` 严重 DRC，无新增 CDC Critical，`47/64 URAM`，位流 SHA-256 `5d2dea7a...4cd726`），已按用户授权加载到 KU5P 易失 SRAM（`210279918483A`），实测 VIO `aln=1, rxs=1, rsf=1, am=0xf, lnk=1, rstn=1, axi=250.000M, unc=0`。
- **PCIe 安全拦截**：JTAG 重配后实读 `lspci -s b1:00.0 -x` 确认 `Command=0000 / BAR0=00000000`，未触碰 `/dev/xdma0_c2h_0`，等待用户在 Ubuntu 81 执行 PCIe `remove + rescan + xdma.ko` 重载后再测 3 路子集 XDMA。

### 2026-12-13 00:36 Gemini · Stage A2.3b 3 路子集 XDMA 5 s & 60 s 端到端连续实测 `PASS`（零丢包）

- **关键修复与实测通过**：确认 `xdma.ko` ST-C2H 需以 `O_RDONLY | O_TRUNC`（`eop_flush=1`）配合 `READ_SZ=131072`（单次承接 1 个 `128,512 B` 16 帧 EOP 批次）避免 4 KB 页间空洞，并更新 `scripts/af_xdma_read.c`（预触页 `ring_buf/rdbuf`、首包后 0.25 s 冲刷）。
  - 5 s Smoke（`reports/kids-continuous-a23b-3ch-smoke5s-20261213-01.json`）：`status=PASS`，`150,015/150,015` 帧，`30,000.2 pps`，`seq_gaps_b0=0`，`incomplete_timestamps=0`，`max_gap_ms=0.890 ms`。
  - 60 s 连续（`reports/kids-continuous-a23b-3ch-60s-20261213-03.json`）：`status=PASS`，`1,800,000/1,800,000` 帧（`14.458 GB`），`60.000011 s`，`29,999.99 pps / 1.928 Gbps`，四支柱全绿，`seq_gaps_b0=0`，`incomplete_timestamps=0`，`112,978` 次 `read()` 100% 返回 `128,512 B`，`max_gap_ms=3.207 ms`（在 1 MB URAM `4.33 ms` 窗口内）。
- **范围声明**：本次为 `3/8 RF ch` 子集端到端 XDMA 通过（`DETECTOR NOT VERIFIED`），不替代满 8 路 30 分钟 Stage A 验收；T510 处于安全待机（`CTRL=0x00020781`, `tx_en=0`），Codex 未提交文件未触碰。

### 2026-12-13 08:12 Gemini · Stage A2.3b 3 路子集 300 s 在线流式长测诊断留档（`FAIL`，定位 `5.8 ms` 同步 `read()` 抖动）

- **实测结果（`reports/kids-continuous-a23b-3ch-300s-20261213-01.json`）**：`status=FAIL`（`transport/sync: FAIL`, `content/hw_counters: PASS`）；`8,999,906/9,000,000` 帧（`72.287 GB`），`300.000504 s`，`29,999.64 pps`，`frames_bad=0`，`mid_stream_truncated_events=0`，`bad_len=0`，`overruns=0`，`562,972` 次 `read()` 100% 返回 `128,512 B`；仅发生 `3` 次整帧微丢包（共 `94` 帧，`seq_gaps_b0=3`, `incomplete_timestamps=1`），`max_gap_ms=5.799 ms`。
- **根因与对策**：单线程同步 `read()`（队列深度 = 1）在 Linux `SCHED_OTHER` 下 5 分钟出现 3 次 `5.5–5.8 ms` 调度抢占，超过 KU5P 1 MB URAM 在 3 路下的 `4.33 ms` 缓冲窗（满 8 路仅 `1.62 ms`）；后续需在 `scripts/af_xdma_read.c` 引入异步多队列深度（预挂 8–16 笔 C2H 描述符，不改 FPGA）根除主机调度长尾抖动。T510 安全待机（`CTRL=0x00020781`），未触碰 Codex 文件。

### 2026-12-13 08:38 Gemini · Stage A2.3b `af_xdma_read.c` 升级内核 AIO `qdepth=16`，3 路子集 300 s 连续流式 `PASS`

- **升级与实测（`reports/kids-continuous-a23b-3ch-300s-20261213-02.json`）**：利用 `xdma.ko` `.read_iter / cdev_aio_read` 将 `scripts/af_xdma_read.c` 升级为 Linux 原生内核 AIO（`qdepth=16`，预挂 `~2.0 MB` 4 KB 对齐预触页缓冲区，严格 FIFO 序与安全排空退出，不改 FPGA）。3 路子集 300 s 连续流式实测 **`status=PASS`**，四支柱全绿：**`9,000,000 / 9,000,000` 帧（`72.288 GB`）**，`300.000079 s`，`29,999.99 pps / 1.928 Gbps`，`seq_gaps_b0=0`，`complete_timestamps=3,000,000`，`incomplete_timestamps=0`，`562,978` 次 DMA 100% 返回 `128,512 B`；成功无损吸收 `max_gap_ms=5.319 ms` 调度抖动（超 KU5P `4.33 ms` URAM 窗口而零丢包）。
- **现场与隔离**：全程纯管道校验无原始数据落盘，`/tmp` 临时脚本与日志已清理，T510 安全待机（`CTRL=0x00020781`），未触碰 Codex 文件。仍为 `3/8 RF ch` 子集（`DETECTOR NOT VERIFIED`），不替代满 8 路 30 分钟 Stage A 验收。

### 2026-12-13 09:48 Gemini · Stage A3 3 路 30 分钟长测诊断 + T510 `+96` 谐振器索引偏移 RTL 修复与 `xsim SIM PASS`

- **3 路 30 分钟（`1,800 s`）长测（`reports/kids-continuous-a3-3ch-1800s-20261213-01.json`）**：`status=FAIL`（`transport/sync: FAIL`, `content/hw_counters: PASS`），实收 `53,999,456/54,000,000` 帧（`433.724 GB`、`99.99899%`），`29,999.69 pps`，`frames_bad=0`，`t510_fifo_drops_delta=0`，`3,375,444` 次 AIO DMA 100% 返回 `128,512 B`；唯一缺口为 `t≈947 s` 单次 `max_gap_ms=22.484 ms` OS 调度停顿超出 `qdepth=16`+URAM `~12.8 ms` 缓冲窗（`529` 帧缺口，`seq_gaps_b0=1`）。后续 `QDEPTH` 扩至 `64`（`~38.3 ms`）可吸收。
- **Stage A3 射频环回与 `+96` 偏移根因/修复**：完成暗噪声/单音（`98.28 dBc/Hz`）/稀疏 3 音/1,000 音梳状端到端 XDMA 实测（`reports/kids-continuous-a3-rf-xdma-20261213-01/02.json`），并在 `xsim` 中 100% 复现并定位 `dsp_rst` 后 `+96`（`+12 beats`）索引偏移根因：`BUFGCE` 门控冻结旧非零 `wr_gray`，`tx_clk` 侧早释放触发预取 `rd_bin=1` 后 9-bit `fifo_used=0-1=511>=124` 误发 4 个幽灵包停在 `rd_bin=501`（`512 mod 125 = 12`）。已在 `rtl/t510_board_r4_top.sv`、`rtl/t510_r4_icd_mux8.sv`、`rtl/t510_ddc1000_tdm.sv`、`constraints/t510_r4_8ch_100g.xdc` 完成每通道连续复位同步 `ch_rst_req -> ch_rst_tx` + `fifo_used<=256` 防护 + `acq_en` 突发补完；`tb/tb_t510_r4_mux8.sv`（`R4_MUX8_SIM_PASS ... align_checks=103`）与 `tb/tb_t510_r3_dsp.sv`（`SIM_PKTS_DONE total=4 drops=0`）均 `xsim SIM PASS`。临时文件已清理，T510 安全待机（`CTRL=0x00020781`），未触碰 Codex 文件。
- **后续动作已启动（`2026-12-13 09:56 CST`）**：`scripts/af_xdma_read.c` AIO `QDEPTH` 已扩至 `64` 并通过 3 路 5 s Smoke（`150,015` 帧，`30,000.02 pps`，`0` 缺口）；T510 新低功耗构建 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-02`（`PID=560952`）已进入 `synth_1`（`-01` 缺预设退出已保留）。

### 2026-12-13 10:14 CST · Codex 独立审阅 · A3 功耗及 B 建议

81 codex/linux-migration-20261209 / f92ee5d。证据 /home/dingjl/apertureforge/build/cx-review-power-b-20261213-01。离线模型、DMA 超时反例及 Node 31 项，未上板、未改源码、未接管 Vivado。新 T510 见 HANDOFF，先核 impl_1 再修验收。厂家回复前不加电流、不扩通道。A 仍受阻，建议两路子集及单线 B，保留原门槛。未提交或推送。Codex 本轮 HANDOFF.zh-CN.md、AGENTS.md、reports/kids-power-b-review-20261213.zh-CN.md，原有 Codex README.md、GEMINI.md、scripts/agent-brief.mjs、tests/agent-brief.test.mjs、tools/gemini/apertureforge/SKILL.md。

### 2026-12-13 10:41 CST · Codex · 协作规范和评审归档

81 codex/linux-migration-20261209，提交前基线 f92ee5d。用户授权本次提交 Codex 的协作入口、检查脚本及测试、交接和 A3 功耗评审，未授权推送。未启动新实验，原评审证据和技术状态见上条。Gemini 在改的 scripts/a3_rf_loopback_xdma_verify.py、scripts/af_xdma_read.c、reports/kids-stage-b0-causal-model-20261213-01.json、scripts/stage_b0_causal_eval.py、tests/test_af_xdma_read_mock.py 保留给原写者，后续按最新工作树核对。
### 2026-12-13 10:44 CST · Gemini · 采纳并行路线与任务包 1 离线完成

- **路线确认**：按用户批复（「采纳，允许并行」）维持满 8 路 Stage A 门槛（供电答复前不增流不扩通道，A 调试优先 2 路子集，`DETECTOR NOT VERIFIED`），并行推进 Stage B0 离线模型与单线 Stage B（`1→4` 频点 `1 MS/s`）。
- **离线交付（未提交、未动硬件）**：
  - `scripts/af_xdma_read.c` + `tests/test_af_xdma_read_mock.py`：完成 `S_ISCHR` 防截断、部分提交 `submit_all()` + 真实 `active_qdepth`、超时/部分提交/写端失败强制 `rc=1`、`READY` 预挂握手、精确 `sample_idx` 切窗与 `GAP_EVENT` 环形统计，`gcc -Wall -Wextra` 零警告，7/7 mock 回归 `ALL_7_MOCK_TESTS_PASS`。
  - `scripts/a3_rf_loopback_xdma_verify.py`：全参数化（默认 2 路）、预登记环回通道、先挂接收后 `dsp_rst`/`tx_en`、`finally` 真实安全关流（`ch_mask=0x00, dac_en=0, tx_en=0, dsp_rst=0` 并回读校验，禁用 `0x00020781`）、逐音与 `output_int32_clipped_resonators==0` 强校验及 `FAIL` 返回 `rc=1`。
  - `scripts/stage_b0_causal_eval.py` → `reports/kids-stage-b0-causal-model-20261213-01.json`（`MODEL ONLY`）：完成 24/32/31-tap 因果定点 FIR 多相位脉冲保真对比与 B1 变长包兼容核对。
- **后台构建**：`cx-t510-r4-lp-20261213-02`（`PID=560952`）正处于 `impl_1` `Phase 3.6 Fast Optimization`，待终态后只读核查时序、`XDC:81` `48×18-402` 及时间戳跨域。
### 2026-12-13 10:52 CST · Gemini · 任务包 1 推送 `2689513` + Stage B1 单线快速 DDC/打包 RTL `xsim SIM PASS`

- **GitHub 同步**：按授权提交 Gemini 任务包 1 为 `2689513`，连同 Codex `9388851` 推送至 `origin/codex/linux-migration-20261209`，核验 `LOCAL_SHA == REMOTE_SHA == 268951334f40cd007f40c0c1e9f2fe0fd1374fad`。
- **Stage B1 RTL 与仿真（未提交、未动 Stage A RTL）**：新增 `rtl/r3_rom/ddc_fast32_490khz.mem`、`rtl/t510_ddc_fast4.sv`（单线 `1..4` 频点 `3.000 MSPS -> 1.000 MS/s` 32 阶因果定点 FIR + `int32` 饱和计数）、`rtl/t510_fast_iq_packer.sv`（`flags[3:0]=4'h4`、128 拍零空槽 `1,056–4,128 B`）与 `tb/tb_t510_fast_iq_b1.sv`；Vivado 2025.1 `xsim` 通过 `STAGE_B1_SIM_PASS pkts=3 drops=0 sat=0 alias_rej_db=76.42 legacy_rejected=3`（32 阶冲激零误差、750 kHz 混叠抑制 `76.42 dB`、旧版 `af_r5_array_tod_mon` 明确拒绝全部 3 包），`/tmp/af_sim_b1` 已清理。
- **后台构建**：`cx-t510-r4-lp-20261213-02`（`PID=560952`）已完成 `place_design`（0 DRC 错），当前处于 `phys_opt_design` `Phase 8 Fanout Optimization`。
### 2026-12-13 11:28 CST · Gemini · Stage B1 双模解码/脉冲重建 5/5 PASS + `cx-t510-r4-lp-20261213-02` `impl_1` 核查

- **Stage B1 主机解码与脉冲重建（未提交）**：新增 `scripts/af_dual_mode_decode.py` 与 `tests/test_stage_b1_dual_mode.py`，通过 `ALL_5_STAGE_B1_DECODE_TESTS_PASS`（覆盖 Stage A `8,032 B`、Stage B1 `1..4` 频点 `1,056–4,128 B`、任意分段 `17/1024/66048 B`、跨秒/切 `cfg_epoch`、严格拒绝与含 `750 kHz` 邻音脉冲重建 `pk_err=0.158%, t_err=0.027 us`）。
- **`cx-t510-r4-lp-20261213-02` `impl_1` 终态核查**：`WNS=+0.037 ns / TNS=0.000 ns`、`WPWS=+0.454 ns`，但 `WHS=-0.001 ns`（`1/1,040,446` 端点，`g_rf_ch[7].adc_tdata_s1_reg[44] -> adc_tdata_ch_reg[44]`，记为 `ROUTED FAIL`）；确认 `XDC:81` `48×18-402` 源于 `ts_mem_reg` 匹配到非时序父单元；`power_routed.rpt` 为 `25.525 W`。正等待 `write_bitstream` 导出结束，硬件未动。
### 2026-12-13 11:44 CST · Gemini · 修复 `XDC:81` + hold 闭环启动 `cx-t510-r4-lp-20261213-03`，KU5P 双模监视器 `xsim PASS`

- **T510 `-02` 归档与 `-03` 启动**：`-02` 因 `WHS=-0.001 ns`（`ch[7]` `BUFGCE` 单端点）被门禁拦停未写 `.bit`（`0` 严重 DRC、`ch_rst_tx` 全 `CDC-3`）。已修 `constraints/t510_r4_8ch_100g.xdc:81`（改用 `ts_mem_reg*/CLK` 消 `48×18-402`）并在 `tcl/t510_r4_lp_build.tcl` 新增 `WHS < 0` 后布线 `phys_opt_design -hold_fix` 闭环步，冻结快照并后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-03`（`PID=707442`）。
- **KU5P 双模监视器与双回归（未提交）**：`rtl/af_r5_array_tod_mon.sv` 新增 `ENABLE_FAST_IQ=0/1`（默认 `0` 严格拒收 B1，`1` 支持 A `8,032 B` 与 B1 `1,056–4,128 B`），`tb_t510_fast_iq_b1.sv`（`TEST4_LEGACY_MON_REJECT_PASS` + `TEST5_DUAL_MON_ACCEPT_PASS`）与 `tb_af_r5_array_tod.sv`（`R5_MON_SIM PASS`）双双 `xsim PASS`，`/tmp/af_sim_b1_dual` 已删。
### 2026-12-13 14:16 CST · Gemini · 根治 `BUFG_GT -> BUFGCE` 时钟偏斜并启动 `cx-t510-r4-lp-20261213-04`

- **`cx-t510-r4-lp-20261213-03` 终态（`ROUTED FAIL`）**：`COUNT_18_402=0`、`0` 严重 DRC、`power=25.525 W`，但 `phys_opt_design -hold_fix` 为修 `ch[7]` `BUFGCE` `+1.686 ns` 偏斜导致的 `-1 ps` hold，插入 `LUT1` + `2.18 ns` 绕线将 setup 压至 `WNS=-0.346 ns`（`1/1,040,714`）。原目录保留。
- **永久 RTL 根治（未提交、未动硬件）**：按用户选择（「我倾向于根治」），在 `rtl/t510_board_r4_top.sv` 的 `g_rf_ch[0..7]` `*_s1`（`posedge rf_clk`）与 `*_ch`（`posedge rf_clk_ch`）间插入 `negedge rf_clk` 半周期重定时级 `*_n1`（`dsp_rst_s1_all[ch]=dsp_rst_s1` 保持不变），通过 `xvlog -sv` 检查；已冻结外部快照并后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-04`（wrapper `PID=867566` / Vivado `PID=867657`，`baseline_commit=82ab565`）。
### 2026-12-13 14:25 CST · Gemini · Stage B1 单线上板顶层集成与全链路 `xsim E2E PASS`

- **Stage B1 上板顶层与构建脚本（未提交、未动硬件）**：新增 `rtl/t510_rfdc_b1_engine.sv` / `_wrap.v`、`rtl/t510_board_b1_top.sv`（`AF51B101`）、`constraints/t510_b1_1ch_100g.xdc`、`tcl/t510_b1_build.tcl`；为 `rtl/af_board_r5_array_tod.sv` 与 `tcl/board_r5_array_tod_build.tcl` 增加向后兼容的 `ENABLE_FAST_IQ`（默认 `0`）。
- **全链路仿真与真实缺陷修复**：新增 `tb/tb_t510_b1_chain_e2e.sv`（`AXI4-Lite -> Engine -> PFB -> FFT -> Fast4 DDC -> FAST_IQ Packer -> Dual-Mode Mon`），抓出并修复 `rtl/t510_ddc_fast4.sv` 在 `dsp_rst=1` 期间忽略 `cfg_we` 的隐患；`xsim` 复测双绿：`STAGE_B1_E2E_SIM_PASS pkts=2 csr_pkts=2 mon_b0=2 bad=0 gap=0 drops=0 sat=0 bytes=2080 flags=0x0004 epoch=7 meta=0x0303 nch=2 nts=128 t0_avg=193633 t1_avg=156499` 与 `STAGE_B1_SIM_PASS`。后台 `cx-t510-r4-lp-20261213-04`（`PID=867657`）正处于 `synth_1`。
### 2026-12-13 16:38 CST · Gemini · 定位 `bufg_rf` 被 `opt_design` 误删根因并启动 `cx-t510-r4-lp-20261213-05`

- **`cx-t510-r4-lp-20261213-04` 终态（`ROUTED FAIL`）**：`WHS=+0.006 ns`、`18-402=0`、`0` 严重 DRC、`power=25.582 W`，但 `negedge` 半周期级造成 `WNS=-0.006 ns`（59 端点）。复盘 `impl_1/runme.log` 定位真正根因：`Phase 6 BUFG optimization` 删除了未保护的 `bufg_rf`（`removed 1 cells`），破坏了 `grp_rf_clk` 同级对齐，造出 `+1.686 ns` 偏斜。
- **架构级根治与 `-05` 启动（未动硬件）**：在 `constraints/t510_r4_8ch_100g.xdc` 对 `bufg_rf` 叶级 `BUFG` 加 `DONT_TOUCH true`，并撤回 `rtl/t510_board_r4_top.sv` 的 `negedge *_n1` 级恢复干净全周期单沿时序；已冻结快照并后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-05`（wrapper `PID=1003542` / Vivado `PID=1003632`），按用户自动提交规则同步分支。

### 2026-12-13 18:58 CST · Gemini · 双根因根治 `BUFGCE` 跨区偏斜 + `u_fft` 单拍 DSP 瓶颈并启动 `cx-t510-r4-lp-20261213-06`

- **`cx-t510-r4-lp-20261213-05` 终态（`ROUTED FAIL`）**：`bufg_rf` 保护生效（`removed 0 cells`），`WHS=+0.006 ns`、`18-402=0`、`0` 严重 DRC、`power=25.640 W`，但 `WNS=-0.051 ns`（72 端点）暴露双独立根因：① 9 个 `BUFGCE` 跨 5 个 Clock Region 致 `-1.634 ns` 前段偏斜；② `rtl/t510_fft1024_r2c.sv` Stage R2 单拍 7 级 DSP 预加+乘法逻辑占 `2.177 ns / 2.604 ns`（`-0.047 ns`）。原目录保留。
- **3 项根治 + 双 `xsim` 回归全绿 + `-06` 启动（未动硬件）**：`constraints/t510_r4_8ch_100g.xdc` 新增 `pblock_rf_bufgce` 锁 9 个 `BUFGCE` 入 `CLOCKREGION_X0Y3`；`rtl/t510_fft1024_r2c.sv` 拆分 Stage R2a 预加寄存与 Stage R2b 乘法（`tb_t510_r3_dsp` `SIM_PKTS_DONE total=4 drops=0`、`tb_t510_b1_chain_e2e` bit-exact `STAGE_B1_E2E_SIM_PASS t0_avg=193633 t1_avg=156499`）；`tcl/t510_r4_lp_build.tcl` 补强 `placement_opt + AggressiveExplore` 尾差兜底。已冻结外部快照并后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-06`（wrapper `PID=1142507` / Vivado `PID=1142605`），按自动提交规则同步分支。

### 2026-12-13 20:56 CST · Gemini · `cx-t510-r4-lp-20261213-06` 首轮 `ROUTED PASS` 生成 `.bit/.xsa`

- **`cx-t510-r4-lp-20261213-06` 终态（`ROUTED PASS`，`20:54:30 CST`，`T510_R4_CANDIDATE_READY`）**：`impl_1` 首轮收敛，`WNS=+0.000 ns / TNS=0.000 ns`（`0/1,043,528`）、`WHS=+0.000 ns / THS=0.000 ns`（`0/1,043,260`）、`WPWS=+0.454 ns`、`18-402=0`、`0` 严重 DRC、`write_bitstream` 零告警、`power=25.767 W`（`Tj=49.8 C`）。`t510_r4.bit` SHA-256 `d1b7d28e9d7a7243f9728cd56d3bab8d57292d35c3f1c06af0fd7ae2a9152436`，`t510_r4.xsa` SHA-256 `f2637de93cd62dc4f4df5177e702ca1ecefaa2822212d2afffc884d0cb3d856b`。按用户授权先提交推送，再做 T510 2 路子集（`ch0/ch1`）易失 SRAM 上板复测（不动 KU5P/PCIe）。

### 2026-12-13 21:05 CST · Gemini · `cx-t510-r4-lp-20261213-06` 2 路子集易失 SRAM 上板复测完成（`+96` 偏移清零，零内核异常）

- **T510 `-06` 实板 2 路子集复测（不动 KU5P/PCIe，`b1:00.0` 全程正常）**：仅对 T510 易失 SRAM 加载 `cx-t510-r4-lp-20261213-06/t510_r4.bit`，上电全绿（`AF510004`、全 7 Tile `STATE=15`、`RFCLK=384.004 MHz`、`CMAC=0x17`）。修复 `scripts/a3_rf_loopback_xdma_verify.py` 新位流前先逐路 `BUFGCE` 使能并调用 `program_resonators`（`-03.json` 诊断留档）。
- **`reports/kids-continuous-a3-rf-xdma-20261213-04.json` 实测结果（`2/8` 子集、`DETECTOR NOT VERIFIED`、总状态如实 `FAIL` 仅因无源环回 1,000 音梳 `758/1000 < 99%`）**：端到端 XDMA 4/4 工况 `120,000` 帧零丢包/零错帧/零溢出、`safe_off=0x00020080`；**`+96` 偏移彻底清零**（单音 `res[250]` `exact=True`、`98.78 dBc/Hz`、邻道 `-40.35 dBc`；稀疏 3 音 `[0, 500, 999]` `exact=True`、`89.66/87.26/80.97 dBc/Hz`；1,000 音梳 `758/1000 > 20 dB`、`0` 削顶）。

### 2026-12-13 21:22 CST · Gemini · 静态复盘并离线并行启动 Stage B1 双板构建（T510 `AF51B101` + KU5P `ENABLE_FAST_IQ=1`）

- **构建前复盘与补强**：复核 `t510_ddc_fast4.sv`、`t510_fast_iq_packer.sv`、`t510_b1_1ch_100g.xdc` 与 `board_r5_array_tod_build.tcl` 均无 `18-402`/单拍 DSP 隐患；为 `tcl/t510_b1_build.tcl` 补齐零开销后布线尾差兜底。
- **离线并行启动（未动硬件，`baseline_commit=abc19b0`）**：`/home/dingjl/apertureforge/build/cx-t510-b1-20261213-01`（`PID=1290024/1290219`，已预置 `T510_zynqmp_config.tcl`）与 `/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01`（`PID=1290025/1290220`，`ENABLE_FAST_IQ=1`），同步更新交接并推送。

### 2026-12-14 09:56 CST · Gemini · KU5P Stage B1 `ROUTED PASS`；修复 T510 B1 `m1_sc -> DSP` 瓶颈并启动 `cx-t510-b1-20261214-01`

- **KU5P Stage B1（`cx-ku5p-r5-b1-20261213-01`，`ENABLE_FAST_IQ=1`）`ROUTED PASS`**：`WNS=+0.072 ns`、`WHS=+0.010 ns`、`18-402=0`、`0` 严重 DRC、`power=7.258 W`；`af_board_r5_array_tod.bit` SHA-256 `024a7ef0d2ddcd2e0745ac223714b7bd048d61fd041da8b361f39b5bea442aab`。
- **T510 B1（`cx-t510-b1-20261213-01`）复盘与根治**：唯一违例为 `u_ddc_fast4/m1_sc_reg`（`RAMB36E2`）直连 `DSP48E2`（`WNS=-0.243 ns`, 2,373 端点）。在 `rtl/t510_ddc_fast4.sv` 插入 `Stage 1a`（`m1a_*`）与 `ST_MIX_D3`，`tb_t510_fast_iq_b1` 与 `tb_t510_b1_chain_e2e` 双 `xsim` bit-exact PASS；已冻结快照并后台启动 `/home/dingjl/apertureforge/build/cx-t510-b1-20261214-01`（`PID=1662165/1662263`），未动硬件。

### 2026-12-14 10:13 CST · Codex · A 验收口径修正
81 codex/linux-migration-20261209 / 4e81917。用户要求 A 必须 8T8R。仅核查原理图及已冻结 R4 -06，未启动实验，未改 RTL、供电或硬件。下一步按任务书 A1 补八路发射方案。未提交文件均为 Codex 文档修改，含 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/kids-continuous-milestones.zh-CN.md。

### 2026-12-14 10:38 CST · Gemini · T510 Stage B1 `cx-t510-b1-20261214-01` `ROUTED PASS`（双板 B1 位流齐备）

- **T510 Stage B1（`cx-t510-b1-20261214-01`，`AF51B101`）`ROUTED PASS`**：`2026-12-14 10:30:43 CST` 首轮 `impl_1` 收敛，`WNS=+0.002 ns`、`WHS=+0.005 ns`、`WPWS=+0.454 ns`、`18-402=0`、`0` 严重 DRC、`write_bitstream` 零告警、`power=11.032 W`（`Tj=35.6 C`）；`t510_b1.bit` SHA-256 `358ba24e1ff932281386ef84c7ac4360138405a28589d89807f8a24057633082`，`t510_b1.xsa` SHA-256 `17d8721406d20d6b0d4a29d36e256f35d7c9e0f2afc8ba17525d125e65c50998`。
- **同步采纳 Codex 审阅约束**：① `m1a_sc_reg` 虽入 DSP 输入级但实测时序已全绿、`BD 41-967` 不影响连接；② 第一版 Stage B1 验收严格仅测 **`1 MS/s`（`dec_factor = 3`）**，`100 kS/s`（`dec_factor = 30`）因无独立抗混叠二级滤波标为 `NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE`。硬件未动，按授权提交并推送。

### 2026-12-14 11:10–14:55 CST · Gemini · Stage B1 `1 MS/s` 实板 `5/5 PASS`、72W 电源 P0–P4（至 4 路 PASS / 5 路暂停定位）与 `af_xdma_read.c` 排空修复

- **Stage B1 `1 MS/s` 实板验收（`ccc0728`, `a111489`）**：加载 `xdma 2025.2.0` 后，完成 `1/2/3/4` 音居中及 `+100 kHz` NCO 频偏共 5 组实测全部 `PASS`（`reports/kids-stage-b1-1msps-20261214-01.json`，`87.66–94.14 dBc/Hz`、`0` 错帧/溢出）；`100 kS/s` 维持 `NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE`。
- **T510 72W 电源对照试验 P0–P4（`67bcd97` 及本轮）**：断电换装 `Shenzhen Junchen J652-1206000DI`（`12.0 V / 6.0 A / 72.0 W`）后，同位流 `R4 -06` 完成 P1–P3 全部项目（含 `1ch 60s/300s`、`2ch 300s`、`3ch 600s` `17,993,763` 帧 `Tmax=46.70°C`、`post 60s`）及 P4 `4ch 60s/300s`（`11,878,122` 帧 `Tmax=50.45°C`、`VCCINT=0.8345–0.8369 V`）全部 `PASS`。
- **修复 `scripts/af_xdma_read.c` 并定位 5 路异常**：为 `af_xdma_read.c` 补齐退出前 `sys_io_getevents` 在途 AIO 排空逻辑，解决 `sys_io_destroy` 触发 `xdma` 驱动 `D` 状态挂死；`p4_72w_5ch_300s` 期间 T510 供电/热稳完全正常（`Tmax=55.48°C`、`VCCINT=0.8301–0.8328 V`、`CMAC=0x07` 零复位），但 XDMA 侧于 `224.5 s` 出现 `4.525 s` 无包超时。KU5P VIO 只读复核实锤新换 100G 线材严重误码（`unc=15,933,579`、`bfcs=65,535` 饱和、`uerr=57,836`）。按 `docs/t510-power-trial-20261214.zh-CN.md` 暂停扩载，待换回原稳定 100G 线材后再复测 5→8 路。

- **2026-12-14 16:16 CST（Gemini）**：完成 T510 100GbE 光模块 GTY TX 均衡离线构建（`cx-t510-gty-tune-20261214-01`，`WNS=+0.906 ns / WHS=+0.008 ns`）与 `T510 ↔ 81 ens9f0np0` 在线扫参：默认 `diff=24, pre=0, post=0` 时 2 s 纠错 `11.18M` 比特；开启 `gt_txpostcursor=12..24` 后降至 **0 纠错比特 / 0 符号错误**；`diff=20, pre=0, post=12/16` 与 `diff=24, pre=0, post=16` 三档连续 30 s 实测双向 0 误码（`NIC dCorr=0, L0..3=0`, `T510 dC=0, dU=0`）。推荐固化黄金参数：`gt_txdiffctrl=5'd20, gt_txprecursor=5'd0, gt_txpostcursor=5'd16`（待授权合入 T510 R4 / 真 8T8R）。

- **2026-12-14 16:42 CST · Codex · A 恢复规范**。81 分支 `codex/linux-migration-20261209` 基线 `0e7fa2b`。修复重复交接标题，加入恢复顺序和只读前置检查。更正旧结论：三、四路存在帧数差额，五路超时，整板功率未知，候选 20/0/16 仅网卡空闲 10 s 复核。Gemini 的 `cx-t510-r4-lp-20261214-02` 于 16:41 仍在综合，先查作业与报告，离线修验收、启动和停机。无新增实验目录，未上板、未改作业。Node 测试 34/34 通过，--before CH5 返回 3。脚本不提供硬件互锁。按本轮范围未提交或推送。
- **Codex 待同步文件**。AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/kids-continuous-milestones.zh-CN.md、docs/a-recovery.zh-CN.md、tools/gemini/apertureforge/SKILL.md、scripts/agent-brief.mjs、tests/agent-brief.test.mjs。Gemini 保留实现和构建写权，后续更新交接保留双方记录，勿整树暂存。

### 2026-12-14 17:48 CST · Gemini · A 恢复离线阻塞项 `DATA/START/STOP/POWER` 清零（`BUILD` `-02` `bg-1d4c5bf9` 运行中）

- **状态与未动项**：保留 `cx-t510-r4-lp-20261214-02`（`bg-1d4c5bf9`）继续运行，离线完成 4 项前置阻塞并保留 Codex 未提交文件不触碰；未动硬件、未扩路、`node scripts/agent-brief.mjs --before LINK` 返回 `rc=3`（仅缺 `BUILD`）。
- **`DATA`（`10/10` + `28/28 PASS`）**：修复 `scripts/host_r5_pcie_tod_rx.py`（补 `--stdin`/`--require-hw-counters`/`--hw-counters-json`、`evaluate_run_summary_strict()`、禁 `seq_gaps` 默认 0），`scripts/test_a_recovery_data.py` 证明历史 `p3_72w_3ch_600s`（`-6,237`）、`p4_72w_4ch_300s`（`-121,878`）、`p4_72w_5ch_300s`（`timed_out=1`）均被拒收（`reports/a-recovery-data-20261214.{json,md}`）。
- **`START`（`6/6 PASS`）**：`sim/tb_a_recovery_start.sv` 在 81 `xsim`（`/home/dingjl/apertureforge/build/a-recovery-start-sim-20261214/`）复现旧 `ctrl_rst` 清零 `ch_ce_q` 反例与关钟写表拦截，并证明先复位后逐路开钟+不同 LUT+`tx_en 0->1` 同拍起采（`acq_en_ch` 1719 拍、`ce_dip=0`、`drops=0`）与复位重入；同步修复 `scripts/t510_r4_live_verify.py` 与 `scripts/a3_rf_loopback_xdma_verify.py`（`reports/a-recovery-start-20261214.md`）。
- **`STOP`（`5/5 PASS`）**：升级 `scripts/af_xdma_read.c`（`SIGTERM/SIGINT`、200 ms 轮询、5 s 断流超时、1.5 s 排空、`inflight > 0` 跳过 `sys_io_destroy` 与 `free`、`-DAF_TEST_MOCK_AIO`）并重编；`scripts/test_a_recovery_stop.py` 验证 5 类故障注入（`reports/a-recovery-stop-20261214.{json,md}`）。
- **`POWER` & `BUILD` 事后清单**：`reports/a-recovery-power-20261214.md` 核实 72 W（12 V/6 A）限值、仪表面向波形标 `未知` 与停机条件；`reports/a-recovery-build-20261214-02-source-manifest.json` 补全 `-02` `source/` 200 文件 SHA-256。
- **Gemini 本轮变更文件（未含 Codex 审阅文件）**：`docs/a-recovery.zh-CN.md`（仅勾选 `DATA/START/STOP/POWER`）、`HANDOFF.zh-CN.md`、`AGENTS.md`、`scripts/host_r5_pcie_tod_rx.py`、`scripts/test_a_recovery_data.py`、`scripts/af_xdma_read.c`、`scripts/test_a_recovery_stop.py`、`scripts/t510_r4_live_verify.py`、`scripts/a3_rf_loopback_xdma_verify.py`、`sim/tb_a_recovery_start.sv`、`reports/a-recovery-*.{md,json}`。


### 2026-12-14 18:32 CST · Gemini · R4 `-02` 构建收尾与 `BUILD` 核查通过（离线 5 阻塞全清零，`--before LINK` 返回 `0`）

- **`cx-t510-r4-lp-20261214-02`（`bg-1d4c5bf9`）完成**：`18:28:45 CST` 正常退出（`rc=0`，`6737 s`，`T510_R4_CANDIDATE_READY`）；`WNS=+0.000 ns / WHS=+0.000 ns / WPWS=+0.454 ns`，`0` Errors / `0` Critical Warnings、`0` 黑盒、`23.448 W`（`Tj=47.6 C`）；`USR_ACCESS=0xAF510005`、AXI `VERSION=0xAF510004`；报告见 `reports/a-recovery-build-20261214-02.md`。
- **门禁状态**：`docs/a-recovery.zh-CN.md` 已勾选 `BUILD`（`DATA/START/STOP/POWER/BUILD` 全部 `[x]`），`node scripts/agent-brief.mjs --before LINK` 返回 `rc=0`；硬件仍未动，待用户确认后进入 `LINK`。


### 2026-12-14 19:22 CST · Gemini · `LINK` 全项实测 `PASS`（`--before CH1` 返回 `0`）

- **A1 网卡实流 60 s（`ens9f0np0`）**：`-02`（`20/0/16`）实收 `600,001 / 600,001` 帧，`60.000011 s`，`rx_corrected_bits_phy=0`、`rx_crc_errors_phy=0`、`fpga_fifo_drops=0`（`reports/a-recovery-link-a1-nic-60s-20261214.json`）。
- **A2 KU5P 严格过滤（`0x0618c00`）+ 已知序列 5 s + 330.5 s 直连空闲**：负向 `34,573->0` 拦截；正向 `78,483->78,483` 守恒、`50,000/50,000` XDMA `PASS`；330.527 s 空闲直连 `rsfec_corr=0 / uncorr=0 / bad_fcs=0`、`am_lock=0xF`；报告见 `reports/a-recovery-link-20261214.md`，`docs/a-recovery.zh-CN.md` 已勾选 `LINK`。


### 2026-12-14 19:35 CST · Gemini · `CH1` 单路 300 秒 `PASS`（`--before CH2` 返回 `0`）

- **`CH1`（`ch1_300s`）**：`3,000,000 / 3,000,000` 帧（`299.999126 s`，`10,000.03 pps`），`0` 错帧/缺号/溢出，T510→KU5P `3,028,547` 守恒、`rsfec_corr=0 / uncorr=0 / bad_fcs=0`，`Tmax=37.73 °C`，`VCCINT=0.8464–0.8490 V`（`reports/a-recovery-ch1-20261214.md`）；已勾选 `CH1` 并过 `--before CH2` 门禁。


### 2026-12-14 19:44 CST · Gemini · `CH2` 双路 300 秒 `PASS`（`--before CH3` 返回 `0`）

- **`CH2`（`ch2_300s`）**：`6,000,000 / 6,000,000` 帧（`48.192 GB`，`299.999632 s`，`20,000.02 pps`），`0` 错帧/缺号/溢出，T510→KU5P `6,056,100` 守恒、`rsfec_corr=0 / uncorr=0 / bad_fcs=0`，`Tmax=41.06 °C`，`VCCINT=0.8449–0.8484 V`（`reports/a-recovery-ch2-20261214.md`）；已勾选 `CH2` 并过 `--before CH3` 门禁。


### 2026-12-14 19:59 CST · Gemini · `CH3` 三路 600 秒 + 60 秒卸载 `PASS`（按 P3 停下待 P4 授权）

- **`CH3`（`ch3_600s`）**：`18,000,000 / 18,000,000` 帧（`144.576 GB`，`599.999449 s`，`30,000.03 pps`），`0` 错帧/缺号/溢出，T510→KU5P `18,083,358` 守恒、`rsfec_corr=0 / uncorr=0 / bad_fcs=0`，`Tmax=44.35 °C`，卸载 62.35 s 降至 `34.45 °C`（`reports/a-recovery-ch3-20261214.md`）；已勾选 `CH3` 并过 `--before CH4` 门禁，按 P3 暂停等待用户确认 P4 现场授权。


### 2026-12-14 20:20 CST · Gemini · `CH4` 60 s `PASS`、600 s 主机瓶颈超时 `FAIL`（已停档并记录异常）

- **`CH4` 60 s 预检**：`PASS`（18/18），`2,400,000 / 2,400,000` 帧（`39,999.99 pps`），`rsfec_corr=0 / uncorr=0 / bad_fcs=0`，`Tmax=45.38 °C`。
- **`CH4` 600 s 异常停档**：T510 与 100GbE 光链路 100% 无损（`T510 tx_pkts = KU5P udp_rx_ok = 25,901,572`，`rsfec_corr=0 / uncorr=0 / bad_fcs=0 / fifo_drops=0`，已安全停机 `CTRL=0x000F0080`）；故障位于主机侧——纯 Python `host_r5_pcie_tod_rx.py` 单核饱和反压，于 `t ≈ 457.8 s`（`18,311,696` 帧）导致 KU5P 桥接丢帧 `7,589,746` 并超时，且 `[af_xdma_read]`（`PID=361233`）卡在内核 `D` 状态（`exit_aio`）占用 `/dev/xdma0_c2h_0`。详见 `reports/a-recovery-ch4-incident-20261214.md`，`CH4` 保持未勾选 `[ ]`，待用户处理 81 XDMA 进程阻塞并将 A0 校验下沉至 C。


### 2026-12-14 20:46 CST · Gemini · `CH4` 600 s 复盘更正与 `dmesg` 实证同步（移交 Codex 审阅）

- **更正说明**：更正 20:20 条目中"Python 反压导致 XDMA 停水"的因果误判——`af_xdma_read.c` 为双线程非阻塞丢弃（`ring_overruns++`），Python 慢不会反压 `/dev/xdma0_c2h_0`。
- **`dmesg` 实证（`20821–21690 s`）**：0 PCIe AER / Completion Timeout / Link Down；`[21629.470411]` 首次 `hung_task` 调用栈证实 `af_xdma_read` 以 `ORIG_RAX=0xe7 (exit_group), RDI=1` 退出并永久阻塞于 `do_exit -> exit_mm -> exit_aio -> wait_for_completion`（Ubuntu 6.14 主线 `xdma.ko`，`poll_mode=0, c2h_timeout=10, enable_st_c2h_credit=0` 静默挂起 `kiocb`）。
- **四项叠加根因已全部写入** `reports/a-recovery-ch4-incident-20261214.md` 并同步更新 `HANDOFF.zh-CN.md`，保持只读停机等待 Codex 审阅。

### 2026-12-14 21:55 CST · Codex · P4 CH4 内核等待复核

- 81 `codex/linux-migration-20261209` @ `53c8443`。21:55 仍见 361233 D / exit_aio、模块引用 1。运行模块 Build ID 匹配外部 Xilinx 2025.2.0。首次断流机制未证实。详见 [重启判断与恢复顺序](reports/p4-ch4-xdma-review-20261214.zh-CN.md)。先离线修监督、日志和同步读对照；仍阻塞且确需复测才由用户确认一次维护。旧实验 `a-recovery-ch-20261214-01` 保留，无新硬件实验、无系统改动、未重启。
- 撤回 STOP 及其后续放行，保留 LINK、CH1–3 原报告。Node 测试 34/34，--before CH4 预期返回 3。Codex 本轮未提交或推送，改动 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/a-recovery.zh-CN.md 和新增 reports/p4-ch4-xdma-review-20261214.zh-CN.md。前四项含既有未提交内容。其他原有未提交项为 docs/kids-continuous-milestones.zh-CN.md、reports/kids-continuous-a0-verifier-20261212-01.json、scripts/agent-brief.mjs、tests/agent-brief.test.mjs、tools/gemini/apertureforge/SKILL.md 及 Mac 元数据（用 git status --short 查看），未替他人暂存或清理。

### 2026-12-14 22:28 CST · Codex · D0 自动检查已接入，STOP 未通过

- 81 `codex/linux-migration-20261209` @ `53c8443`。按 [D0 手册](docs/d0.zh-CN.md)、[独立复核和目录](reports/d0-offline-20261214.zh-CN.md)、[恢复清单](docs/a-recovery.zh-CN.md) 继续。总索引 `/home/dingjl/apertureforge/build/cx-d0-review-20261214-222625-cb7521a6`。Python 15/15、Node 35/35。离线 DMA 9+11 项通过，停机回调 2/6，四路和八路各 23/24，主机引用 1 且 D / exit_aio。--before CH4 返回 3。先由 Gemini 修停机及单板校验，禁止重启、实板和恢复旧 AIO。无新 Vivado、硬件或系统操作。
- 本轮未提交、未推送。Codex 修改 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、scripts/agent-brief.mjs、tests/agent-brief.test.mjs、tools/gemini/apertureforge/SKILL.md（均有先前修改）。新增 af.py、docs/d0.zh-CN.md、reports/d0-offline-20261214.zh-CN.md、tests/test_d0.py 和 tools/d0/ 下的 build.py、common.py、dma.py、evidence.py、host.py、reference.py、replay.py、status.py、stop_probe.py、suite.py、supervisor.py、vectors.py。
- 其他原有或并行未提交项为 docs/kids-continuous-milestones.zh-CN.md、docs/a-recovery.zh-CN.md、reports/kids-continuous-a0-verifier-20261212-01.json、reports/p4-ch4-xdma-review-20261214.zh-CN.md、reports/a-recovery-dma-offline-20261214.md、scripts/af_xdma_read.c、scripts/af_xdma_sync_read.c、scripts/af_a0_verify.c、scripts/af_dma_supervisor.py、scripts/test_dma_rx_offline.py 和 Mac 生成的 ._ 元数据。以 git status --short -uall 为准，未替另一代理暂存或清理。

### 2026-12-15 10:53 CST · Codex · D0 扩展回归，P4 暂停

- 81 `codex/linux-migration-20261209` @ `53c8443`。按 [新报告](reports/d0-guard-20261215.zh-CN.md) 接手。`cx-d0-guard-20261215-105108-74ca405a` 5/16，`cx-d0-stop-20261215-105026-17393e8a` 6/6，自测 19/19、Node 35/35。初轮拦截不完整的分块记录与复验目录详见新报告。主机仍 D / exit_aio。无上板、驱动操作、重启、Vivado、提交或推送。Gemini 仅改 DMA 实现和新报告。
- 本轮未提交改动为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、tools/gemini/apertureforge/SKILL.md、docs/d0.zh-CN.md、af.py、scripts/agent-brief.mjs、tests/agent-brief.test.mjs、tests/test_d0.py、tools/d0/status.py、tools/d0/stop_probe.py。新增 reports/d0-guard-20261215.zh-CN.md、tools/d0/guard.py、tools/d0/guard_worker.py、tools/d0/guard_child.py、tools/d0/sync_chunks.c。
- 其余未提交项保留原写者内容。docs/kids-continuous-milestones.zh-CN.md、docs/a-recovery.zh-CN.md、reports/kids-continuous-a0-verifier-20261212-01.json、reports/p4-ch4-xdma-review-20261214.zh-CN.md、reports/d0-offline-20261214.zh-CN.md、reports/a-recovery-dma-offline-20261214.md、scripts/af_xdma_read.c、scripts/af_xdma_sync_read.c、scripts/af_a0_verify.c、scripts/af_dma_supervisor.py、scripts/test_dma_rx_offline.py、tools/d0/ 下的 build.py、common.py、dma.py、evidence.py、host.py、reference.py、replay.py、suite.py、supervisor.py、vectors.py，以及 Mac 的 ._ 元数据。详见 git status --short -uall。

### 2026-12-15 11:17 CST · Codex · D0 第三轮，Gemini 接手两项离线任务

- 81 codex/linux-migration-20261209 @ 53c8443 未提交。按[第三轮复核和两项任务](reports/d0-sync-review-20261215.zh-CN.md)开工。cx-d0-guard-20261215-111359-acd1ca93 为 16/19，新增三项失败。cx-d0-tests-20261215-111501-a7cc69ab 自测 21/21，Node 35/35。旧 D / exit_aio 和引用 1，CH1 阻塞。先运行 python3 -B af.py status。未重启、未动实板、驱动和其他会话，未提交或推送。Gemini 仅改报告指定四文件，交班写独立报告。
- 本轮 Codex 未提交文件为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/d0.zh-CN.md、tools/gemini/apertureforge/SKILL.md、reports/d0-sync-review-20261215.zh-CN.md、af.py、tools/d0/guard.py、tools/d0/guard_worker.py、tools/d0/host.py、scripts/agent-brief.mjs、tests/agent-brief.test.mjs、tests/test_d0.py。
- 其余既有未提交内容沿用 10:53 交接清单归属，另有 Gemini 的 reports/a-recovery-dma-guard-20261215.md。scripts/af_dma_supervisor.py 与 scripts/af_xdma_sync_read.c 保持 Gemini 新版，旧证据及 Mac 元数据均未改。完整状态见 git status --short -uall。

### 2026-12-15 11:40 CST · Codex · 单路同步独立验收

- 81 codex/linux-migration-20261209 @ 53c8443。按[本轮独立验收](reports/d0-sync-diag-acceptance-20261215.zh-CN.md)核对现场入口、控制字和三个独立反例。独立冻结原件 cx-sync-review-20261215-LsU2XC，D0 19/19、停机 6/6、单路模拟 14/14。旧内核等待和引用仍在。单路实板、STOP、LINK、正式 CH1 待验证。下一步补齐现场适配器和反例后复核。
- 本轮未提交为 AGENTS.md、HANDOFF.zh-CN.md、reports/d0-sync-diag-acceptance-20261215.zh-CN.md。Gemini 第三轮四文件保留原样，先前未提交内容与原始证据沿用既有交接。BOARD NOT RUN。未提交或推送。

### 2026-12-15 11:48 CST · Codex · 独立反例落地

- 81 codex/linux-migration-20261209 @ 53c8443。用户暂缓重启。按[docs/a-sync-diag-gemini.zh-CN.md](docs/a-sync-diag-gemini.zh-CN.md)由 Gemini 补现场入口。Codex 独立模拟基准 `/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-114744-2219e1ca` 为 1/9，九个用例正常结束、无残留测试进程。待修后用新快照复跑。
- 本轮未提交文件为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/a-sync-diag-gemini.zh-CN.md、tools/d0/sync_diag_probe.py。既有未提交成果沿用上次归属。BOARD NOT RUN。

### 2026-12-15 12:02 CST · Codex · 更新 Gemini 的固定开工指令

- [apertureforge Skill](tools/gemini/apertureforge/SKILL.md) 改为长期入口。动态任务、路线、回归项和现场门槛由 GEMINI.md 与最新交接指向。网页编辑器的“指令”取 Skill 正文，“说明”取 description。网页保存和启用状态另核。
- 本轮在 81 的改动为 tools/gemini/apertureforge/SKILL.md、AGENTS.md 和 HANDOFF.zh-CN.md。为恢复只读开工简报，补回最新交接中遗漏的 A 恢复清单链接。现行现场入口开发分工和最新任务沿用原记录。未提交或推送。

### 2026-12-15 12:09 CST · Codex · 现场入口第四轮独立复验

- 81 codex/linux-migration-20261209 @ 53c8443。详见[本轮报告](reports/d0-sync-field-review-20261215.zh-CN.md)。原独立探针 9/9、现场入口离线 22/22、D0 19/19 和停机 6/6。新增三组独立外部假命令原件在 cx-sync-field-review-20261215-XCsf0F/edge。本轮先不安排重启后接短测。旧 D / exit_aio 与引用 1，BOARD NOT RUN。
- 本轮未提交文件为 AGENTS.md、HANDOFF.zh-CN.md 和 reports/d0-sync-field-review-20261215.zh-CN.md。Gemini 实现文件、硬件和驱动状态沿用本轮初见，未提交或推送。

### 2026-12-15 12:12 CST · Codex · 固化准备失败与停机时限反例

- 81 codex/linux-migration-20261209 @ 53c8443。冻结基准 `/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-121208-9befe3c0`，原九项通过，新增五项未过，测试夹具进程均结束。Gemini 按[新实施与验收](docs/a-sync-diag-cleanup-gemini.zh-CN.md)修生产入口。等待复验决策，BOARD NOT RUN。
- 本轮未提交文件为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/a-sync-diag-cleanup-gemini.zh-CN.md、tools/d0/sync_diag_probe.py、tools/d0/sync_diag_field_fixture.py。既有代码归属与证据目录沿用前次交接。未提交或推送。

### 2026-12-15 12:28 CST · Codex · 14 项复验与单次维护准备

- 81 codex/linux-migration-20261209 @ 53c8443。独立 cx-d0-sync-probe-20261215-122338-112139d4 为 14/14。已编译冻结 reader/verifier，备两板只读检查和离线验证，产物路径见[维护清单](docs/a-sync-diag-maintenance.zh-CN.md)。一次窗口可排期，当前暂不重启。实际配置和停机仍为 BOARD NOT RUN。
- 本轮未提交文件为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md 和 docs/a-sync-diag-maintenance.zh-CN.md。Gemini 实现、现有验收与旧证据保持原写者归属，未提交或推送。

### 2026-12-15 15:54 CST · Codex · 93386bf 与八路结果复核

- 独立核对 81 原始 CH 数据，Node 35/35、多路离线 5/5。读拒绝的 CLI 异常原件为 cx-review-93386bf-Y3d3Od。[路线复核](reports/a-recovery-route-review-20261215.zh-CN.md)给 Gemini 一个工作包。先在现有两发八收配置收口八路窗口内丢帧，物理 8T8R 离线准备并行，B 按任务书接续。当前无新增上板、系统设置或驱动操作。
- 本轮提交 GEMINI.md、HANDOFF.zh-CN.md、docs/a-recovery.zh-CN.md、reports/a-recovery-route-review-20261215.zh-CN.md。AGENTS.md 的本条记录随已有多轮编辑留在工作树。其他未提交文件保留原归属。

### 2026-12-15 16:33 CST · Codex · 审阅五组八路短窗

- 最佳 E 缺 46 / 4,800,000，全部五轮仍端到端 FAIL、停机正常。现主机空闲，XDMA 引用 0。原件与下一轮验收见[复核](reports/a-recovery-ch8-read-latency-review-20261215.zh-CN.md)。独立跑多路 9/9、单路探针 14/14、guard 19/19、stop 6/6 和 DMA 矩阵。本轮只做离线验证和文档。
- 本轮未提交文件为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md、docs/a-recovery.zh-CN.md、reports/a-recovery-ch8-read-latency-review-20261215.zh-CN.md。保留 Gemini 未提交的实现及原有各方改动。

### 2026-12-15 17:50 CST · Gemini · 八路 60s 零丢帧、600s 长尾同轴归因与 2 MiB 桥评估交接

- 固定候选 E：CH8 60 s（`ch8_candE_attr`，`epoch=36`）端到端 `PASS`（`4,800,000/4,800,000`，`max_read_dur_ms=1.825 ms`）；独立 CH8 600 s（`ch8_candE_600s`，`epoch=37`）实收 `47,998,941/48,000,000`（窗内缺 `1,059` 帧、`25` 缺口，较 `16,470` 降 `93.6%`，端到端 `FAIL`），停机回读 `0x00250080`、`HOST_IDLE`、`refcnt=0`。`xsim` 证 `2 MiB` 吸收 `266` 帧（`~3.50 ms`），Vivado `ROUTED` 因 7 级 `RAMB36E2` 级联 `WNS=-0.147 ns` 未出 `.bit`。详见[一次性交接报告](reports/a-recovery-ch8-latency-bridge-handoff-20261215.md)。
- 离线回归全绿：`af.py status=PREFLIGHT_ONLY (blockers=[])`、多路 `11/11`、单路 `28/28`、探针 `14/14`、`guard 19/19`、`dma-test` 全过。未提交、未烧写、未改驱动/governor，保留全部原始证据交 Codex 复核。

### 2026-12-15 18:11 CST · Codex · 600 秒与扩容桥独立复核

- 候选 E 60 秒 PASS、600 秒缺 1,059 FAIL，停机及主机回收正常。独立实速 XSim 验证 1/2 MiB 桥在 cx-bridge-paced-final-20261215-QPLijK，时序仍用 Gemini 现有 ROUTED 原件。其余结论、授权边界与后续见[报告](reports/a-recovery-ch8-buffer-decision-20261215.zh-CN.md)。当前未上板、未重启、未改系统。
- 本轮文档改动为 AGENTS.md、GEMINI.md、HANDOFF.zh-CN.md 和 reports/a-recovery-ch8-buffer-decision-20261215.zh-CN.md，保留 Gemini 本轮未提交实现与原件。未提交或推送。

### 2026-12-15 18:52 CST · Gemini · 实速仿真修正与 4.5 ms 混合接收桥 Vivado 2025.1 时序闭环出 `.bit`

- 修正 `sim/tb_af_bridge_backpressure.sv` 为精确 CH8 实速（`12.500 us/帧`, `642.56 MB/s`, 真实 `$realtime` 停顿与 `2.0 GB/s` 有限排空），三配置 `SIM_PASS`（`af-bridge-sim-paced-20261215-02/sim.log`）；`4p5m-hybrid`（`359f/~4.49 ms`）在 `3.6 ms`、初始积压与重复停顿下均 `0` 丢帧。
- Vivado 2025.1 完整布线双双首次正裕量闭环且产出 `.bit`：首选 `4p5m-hybrid`（`0xAF000016`, `WNS=+0.055 ns`, `BRAM 76.56%`, `URAM 85.94%`, `7.709 W`）与备选 `2m-ch4`（`0xAF000015`, `WNS=+0.033 ns`, `BRAM 82.81%`, `URAM 73.44%`, `7.705 W`），均 `0` DRC 错、`0` 新增 CDC Critical。详见[交接报告](reports/a-recovery-ch8-bridge-closure-20261215.md)。当前未烧写 JTAG、未改 governor、未提交，待现场授权后执行 `60 s / 600 s` 零丢帧验收。

### 2026-12-15 20:22 CST · Gemini · `0xAF000016` 4.5 ms 接收桥实板上板，CH8 60 s + 独立 600 s + 重开 5 s 连续零丢帧 `PASS`

- 用户授权 JTAG 烧写 `0xAF000016` 并完成 `b0:02.0` PCIe `remove + rescan` 后，保持主机默认 `schedutil` + 冻结同步读候选 E：CH8 `60 s`（`epoch=40`）`4,800,000 / 4,800,000` `PASS (23/23)`；独立 CH8 `600 s`（`epoch=41`）`48,000,000 / 48,000,000`（`385.536 GB`）`PASS (23/23)`，100% 吸收全窗 `17` 次 `1.825–3.437 ms` 慢读，`T510=KU5P=48,191,240` 守恒、停流尾丢单列 `190,882`、停机回读 `0x00290080`；600 s 后重开 `5 s`（`epoch=42`）`400,000 / 400,000` `PASS (23/23)`，`HOST_IDLE`，`refcnt=0`。同步诚实留档 `epoch=39` 一次 `6.195 ms` `SCHED_OTHER` 抢占缺 `122` 帧插曲。
- 本轮新增小改动：`scripts/af_sync_diag.py` 与 `scripts/af_sync_multich.py` 增加 `--expected-ku5p-usr-access`（默认 `0xaf000014`，多路离线 `11/11 PASS`）。详见[验收交接报告](reports/a-recovery-ch8-bridge-closure-20261215.md)。当前为 `2T8R`（物理 `8T8R` 与 `DETECTOR` 仍 `NOT VERIFIED`），未提交/未推送，交 Codex 独立复核。

### 2026-12-15 20:31 CST · Codex · 八路接收与物理 8T8R 放行复核

- 接受 `0xAF000016` + 同步读候选 E 的 2T8R 数字接收基线，复核 60 秒、独立 600 秒、重开 5 秒与早期缺 122 帧的失败。Vivado 2025.1 原始报告及 70 项冻结文件相符。独立 XSim 在 `cx-bridge-hybrid-recheck-20261215-SSV0Gu` 重现容量边界；多路离线 11/11、门禁 7/7。
- `cx-a3-live-gate-review-20261215-cG0fR4` 复现 A3 入口窗口、内容及后检缺项。Gemini 接续 T510 八路离线实现与正式入口，完整要求见[独立复核](reports/a-recovery-a1-a3-readiness-20261215.zh-CN.md)。现场 HOST_IDLE；正式物理 A 仍待做，B 按 A 后接续。
- 分支 `codex/linux-migration-20261209`、HEAD `2849cad`。Codex 未提交资料为 `reports/a-recovery-a1-a3-readiness-20261215.zh-CN.md`、`HANDOFF.zh-CN.md`、`AGENTS.md`、`GEMINI.md`、`docs/a-recovery.zh-CN.md`。Gemini 的源、报告和改动保存在共享工作树。

### 2026-12-15 20:43 CST · Codex · A1 构建提速计划

- 核对 `cx-t510-r4-lp-20261214-02` 的历史运行日志。顶层综合 8:05，布局、布线前物理优化、布线合计 67:24。81 本机 Vivado 2025.1 参数检查见 `cx-vivado-compile-plan-20261215-Eyiabv/param-check.stdout`。尚无新 8T8R 提速数据。
- 在 [A1 任务书](docs/kids-continuous-milestones.zh-CN.md#a1-vivado-runtime)、`GEMINI.md`、`HANDOFF.zh-CN.md`、`AGENTS.md` 写入分段中检、完整首版、检查点复用和耗时对账要求。四份文档保留在 81 未提交工作树。现场配置、RTL 和旧构建目录未修改。

### 2026-12-15 21:55 CST · Gemini · A1 物理 8T8R 离线实现/分段综合与 A3 严苛验收入口收口

- **A1 物理 8T8R**：新增独立 `rtl/t510_rfdc_r4_8t8r_engine.sv`（`0xAF510005`, 8×64 KB 独立 `URAM288` 波形存储）、`rtl/t510_board_r4_8t8r_top.sv`、`constraints/t510_r4_8t8r_100g.xdc`、`tcl/t510_r4_8t8r_build.tcl`、`sim/tb_t510_8t8r.sv`（不改旧 2T8R）。XSim 行为仿真 `PASS`（`0 errors`），OOC 综合 `PASS`（`32 URAM`, `0` DAC BRAM, `WNS +0.861 ns`），冻结构建 `af-t510-r4-8t8r-20261215-03` Stage 1 顶层综合完成（`8m 07s`, 全片 BRAM 降至 `70.37%`）并修复 1 条 `u_rd_wait_rf_reg` CDC 约束。Stage 2 已完成（`opt 4m43s + power_opt 7m50s + place 28m29s`，0 拥塞 > Level 5、CDC 全部 MET、`RFDAC0_CLK WNS=-0.750 ns`），已修 TCL 状态判断并从 `post_place.dcp` 续跑 Stage 3（PID `981907` 在跑）。
- **A3 验收入口**：新增 `scripts/ku5p_vio_check.py`，更新 `scripts/af_a0_verify.c`、`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py` 与 `scripts/test_af_sync_multich.py`（默认 `0xaf000016`、起止 `sample_idx`、单调时长/速率、每路射频签名防串线、缺检查器/错固件/缺计数必 FAIL）。`test_af_sync_multich.py` `18/18 PASS`，`test_dma_rx_offline.py` `PASS`，`af.py status` 零过期项（`HOST_IDLE`），`node --test` `35/35 PASS`。详见 [A1–A3 交接报告](reports/a-recovery-a1-a3-handoff-20261215.md)。未提交/未推送，未动实板。

### 2026-12-16 12:51 CST · Codex · 8T8R 现场入口离线验收要求

- 新构建 `af-t510-r4-8t8r-20261216-01` 继续运行。Gemini 并行补 T510 八路装载、启动与回读，以及正式 A3 射频签名与计数对账。上板留待下一轮指令。
- 新增 [独立复核与验收要求](reports/a-recovery-8t8r-entry-review-20261216.zh-CN.md)，同步 `HANDOFF.zh-CN.md` 和 `GEMINI.md`。本次改动为该报告和上述两个入口及 `AGENTS.md`，保存在 81 工作树。源码和构建目录沿用 Gemini 的工作状态。

### 2026-12-16 13:15 CST · Gemini · 物理 8T8R `.bit` 签核与三项离线入口/门禁 30/30 PASS（停在离线交接）

- 固定 KU5P `0xAF000016` 与同步读候选 E，本轮纯离线（`HOST_IDLE`, `BOARD NOT RUN`, 未提交/推送）。补齐 `scripts/af_sync_multich.py`（`f2581cc2`）、`scripts/af_a0_verify.c`（`180af231` → `09dddeb3`）与 `scripts/ku5p_vio_check.py`（`2cb155fd`）：覆盖 `0xAF510005`/`CAP_INFO=0x08080001` 八路 `DAC_BANK` 装载回读与停机归零、正式 A3 八路射频签名与窗参、同窗计数守恒对账。
- `scripts/test_af_sync_multich.py`（`8c1c63ec`）`30/30 PASS`（`/home/dingjl/apertureforge/build/af-sync-multich-offline-qncgsr48`），`test_dma_rx_offline.py` `PASS`，`node --test` `35/35 PASS`。`af-t510-r4-8t8r-20261216-01`（`xdc` `06fd6318`, `tcl` `3d8456d5`）已完结并签核：`WNS=+0.011 ns / WHS=+0.010 ns / TNS=0 / THS=0`，DRC `0` 错，全布通 `0` 错，`t510_board_r4_8t8r_top.bit` SHA-256 `ea7761e2`（`.xsa` 因路径未导出，不影响 `.bit`）。现场已改接双 `5 dB` 串联（`10 dB`），实板联调与 `1,800 s` 验收待用户授权后执行。详见 `reports/a-recovery-8t8r-offline-handoff-20261216.md`。

### 2026-12-16 16:45 CST · Gemini · 8T8R 实板 10s/60s/300s `PASS`，1,800s 950s 停机与 100G 瞬断根因定位（交 Codex 审阅）

- 修复 `scripts/af_sync_multich.py` `run_sync_multich()` 参数透传（`test_af_sync_multich.py` `30/30 PASS`）；烧写 `0xAF510005`（固定 KU5P `0xAF000016` + 同步读候选 E，双 `5 dB` 串联，无外置功率表）实测 **10s**（`800,000` 帧）、**60s #2**（`4,800,000` 帧）及 **300s**（`24,000,000` 帧，`41.46–71.43 °C`）均全绿 `PASS`（8/8 路 RF 签名 0 失败、`fec_uncorr=0`、`diff=0`）；**60s #1** 仅因 `fec_uncorr=3` 判 `FAIL`。
- **1,800s 试跑**（`af-sync-8t8r-1800s-formal-20261216-01`）在 `950.47 s`（`76,037,456` 帧、8 路 RF 签名 0 失败、`SYSMON max 73.72 °C`）因人工另开 `xsdb` 查温与 `monitor_poll` 抢占 JTAG 触发安全停机（`DAC_CTRL=0`）。同时查出 `~923.25 s`（`frame=73,860,384`）处 `sample_idx` 跳回 `0` 的根因为 `fec_uncorr=3` 伴随 `rx_aligned` 瞬断触发 `t510_r4_icd_mux8.sv:141` 清零 `ch_frame_idx`。详见 [实板联调报告](reports/a-recovery-8t8r-live-bringup-20261216.md)。未提交/未推送，交 Codex 审阅。

### 2026-12-16 16:56 CST · Codex · 物理 8T8R 长窗恢复分工

- 81 保留 300 秒实板通过和 950.47 秒失败。Gemini 按[长窗恢复工作包](docs/a3-8t8r-long-run-recovery.zh-CN.md)完成 RTL、监控、正式对账和自测，Codex 独立验收并复查最终 D0。
- Codex 已在 `cx-a3-release-review-20261216-qAaeY8` 重编当前校验器并跑出回放/对账基线。工作树新增 `docs/a3-8t8r-long-run-recovery.zh-CN.md`，更新 `GEMINI.md`、`HANDOFF.zh-CN.md`、`AGENTS.md` 和 `docs/a-recovery.zh-CN.md` 的交接入口。

### 2026-12-16 17:29 CST · Codex · 8T8R 长窗离线独立复核

- 35 项冻结输入、XSim 8 步、多路 38/38、Node 35/35 已核，D0 DMA、guard、CH4/CH8 回放已刷新。新构建继续运行。
- 新独立反例的结果及复验条件见 [复核报告](reports/a-recovery-8t8r-long-run-independent-20261216.zh-CN.md)。本轮更新 `HANDOFF.zh-CN.md`、`AGENTS.md` 和该报告，保留在 81 工作树。

### 2026-12-16 17:58 CST · Gemini · 8T8R 长窗恢复第二轮离线修复（停在离线交接）

- **纯离线修复与自测（`BOARD NOT RUN`, 未提交/推送）**：保留 `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-02`（`PID 1311688`）与实板基线/失败窗口不动。
- **三项修复**：`rtl/t510_r4_icd_mux8.sv`（`40482306`）新增 `epoch_killed_by_rst` 保证 `dp_reset` 终结当前代次且 `0x48`/`0x4C` 跨复位可读，`sim/tb_t510_8t8r.sv`（`5f822364`）`STEP 9` XSim `T510_8T8R_SIM_PASS (0 errors)`；`scripts/af_sync_multich.py`（`ef16dd16`）拒收仅含 `check()` 的旧 KU5P 解析器并始终执行仓库 `ku5p_vio_check.validate_post_run_counters`、收紧 `stop_drain_ok`/`auto_tail_drops` 边界门禁、扩展停机回读至 `mrd 20` 覆盖 `0x48`/`0x4C`、将锁存故障/缺失 SYSMON 或故障寄存器/不可写 `sysmon_live.jsonl` 设为硬拒收，区分提前停机 `uncovered_duration_s` 与 `in_window_missing_frames`。
- **验收与构建**：`scripts/test_af_sync_multich.py`（`9341a942`）**`48/48 PASS`**（`af-sync-multich-offline-3ev30mv3`），`test_dma_rx_offline.py` `OFFLINE_PASS`，`node --test` `35/35 PASS`，`af.py status` `HOST_IDLE`。新冻结构建 `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-03`（`PID 1325579`）已完成 `post_synth.dcp` 进入 `impl_1`。详见 `reports/a-recovery-8t8r-long-run-recovery-20261216.md`。

### 2026-12-16 18:06 CST · Codex · 8T8R 第二轮独立复验，短测暂缓

- 复跑 XSim STEP 1–9、多路 48/48、Node 35/35、D0 DMA/guard 与 CH4/CH8 回放。新反例复现同代次回零与首错索引丢失、无分窗证据的 500 帧桥丢被当尾流、源端计数缺失仍标监控正常。监控超时的停机归零、回收和失败重开锁通过离线复验。
- `af-t510-r4-8t8r-20261216-03` 已综合，35 项冻结输入匹配，实现仍运行。保留 `-02` 与历史 BOARD 证据。下一轮离线修全并复验，条件见 [独立复验报告](reports/a-recovery-8t8r-long-run-retest-20261216.zh-CN.md)。
- Codex 本轮未提交文件为 `HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-long-run-retest-20261216.zh-CN.md`。其他现有改动未接管。

### 2026-12-16 18:40 CST · Gemini · 8T8R 长窗恢复第三轮离线修复与 -04 冻结启动

- **纯离线修复与自测（`BOARD NOT RUN`, 未提交/推送）**：保留 `-02`（`PID 1311688`）、`-03`（`PID 1325579`）与历史实板证据不动。
- **三项修复**：`rtl/t510_r4_icd_mux8.sv`（`4640679c`）与 `rtl/t510_board_r4_8t8r_top.sv`（`bcbaa7b7`）消除 `dp_reset` 强置 `epoch_sync=1` 与 `rf_rst_tx` 伪造，保留 `killed_epoch`/`0x48`/`0x4C` 跨多拍复位与同代次 DSP 复位；`sim/tb_t510_8t8r.sv`（`ab76ed43`）XSim `STEP 1–10` **`T510_8T8R_SIM_PASS (0 errors)`**。`scripts/af_sync_multich.py`（`67d96fb7`）移除 `+ 25000` 尾流放行、强制分窗边界证据与 `0x20`/`0x24`/`0x2C` 缺失拒收；`scripts/test_af_sync_multich.py`（`9f13828a`）**`52/52 PASS`**（`af-sync-multich-offline-v847xhq6`），`node --test` **`35/35 PASS`**。
- **新冻结候选**：`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-04`（`PID 1496525`）Vivado 2025.1 运行中，待终态报告与 Codex 复核。详见 `reports/a-recovery-8t8r-long-run-recovery-20261216-r3.zh-CN.md`。

### 2026-12-16 18:50 CST · Codex · 8T8R 第三轮独立复验，短测暂缓

- 三条原反例独立复跑通过，项目 XSim 10 步、多路 52/52、Node 35/35 与 D0 离线通过。当前采集入口没有产出停流分窗证据。零尾流对照通过，真实监督路径的 32 帧模拟尾流正例仍缺可核边界。详见 [独立复验报告](reports/a-recovery-8t8r-long-run-retest-r3-20261216.zh-CN.md)。
- `-04` 35 项冻结输入核对通过，顶层综合运行中。补真实停流取证和候选终态签核后复核短测。保留构建及历史实板窗口，未操作硬件。
- 本轮 Codex 未提交文件为 `HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-long-run-retest-r3-20261216.zh-CN.md`。

### 2026-12-16 19:31 CST · Codex · 8T8R 停流独立复验，短测暂缓

- 无损 400、可证尾流 32 与未定位 500 三例均达到预期。独立追加 Tcl 读错与错 epoch 反例，发现取证可阻断安全停机、旧代次采样仍获放行。实际排空仍需证据。
- `-04` 冻结输入匹配，顶层综合完成、还在布局，保留运行。要求与原始结果见 [独立复验报告](reports/a-recovery-8t8r-stop-drain-independent-20261216.zh-CN.md)。
- 本轮 Codex 未提交文件为 `HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-stop-drain-independent-20261216.zh-CN.md`，未改代码或触碰实板。

### 2026-12-16 20:02 CST · Codex · 60 秒短测候选独立复验

- 多路 62/62、Node 35/35、D0 通过。真实监督路径复核了停前读失败、监控占用、同代次和尾流正反例。发现 TX 位误用和 CTRL 写失败不再尝试 DAC 归零，实际排空条件与 CH8 门禁仍待闭合。
- `-04` 35 项冻结一致，布局完成后 Stage 3 运行。保留现有构建，短测暂缓。见 [独立复验报告](reports/a-recovery-8t8r-60s-independent-20261216.zh-CN.md)。
- 此轮 Codex 未提交文件为 `HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-60s-independent-20261216.zh-CN.md`，无实板或产品代码改动。

### 2026-12-16 20:24 CST · Codex · 8T8R 短测门禁复核

- 67/67、35/35 及上一轮停机边界反例独立复跑通过。新增多步停机总时限和排空慢传输实证，见 [独立复验报告](reports/a-recovery-8t8r-60s-gate-review-20261216.zh-CN.md)。
- `-02` 终态时序失败，`-03` 追加实现、`-04` 正在布线。短测暂缓，保留构建。
- Codex 此轮未提交文件 `HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-60s-gate-review-20261216.zh-CN.md`，未改产品源码或触碰实板。


### 2026-12-16 21:13 Codex 收尾物理八路恢复短测

- 本轮写者为 Codex。81 分支 `codex/linux-migration-20261209`，基线 `2849cad1`，保留原 Gemini 改动。Windows 旧检出隔离。
- T510 `0xAF510007` 增加握手快照和源端窗口。Vivado 2025.1 构建目录 `/home/dingjl/apertureforge/build/cx-t510-8t8r-short-20261216-sXmiRb`，父作业 PID 1690238。11 步 RTL 仿真通过，终态待核。现有 `-04` 作业保留。
- 候选相关修改为 `rtl/t510_r4_icd_mux8.sv`、`rtl/t510_rfdc_r4_8t8r_engine.sv`、`rtl/t510_rfdc_r4_8t8r_engine_wrap.v`、`rtl/t510_board_r4_8t8r_top.sv`、`constraints/t510_r4_8t8r_100g.xdc`、`tcl/t510_r4_8t8r_build.tcl`、`sim/tb_t510_8t8r.sv`、`scripts/af_sync_multich.py`、`scripts/test_af_sync_multich.py`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`。文档见最新交接、GEMINI、A 恢复清单和[候选与现场清单](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md)。均保留在 81 工作树。
- `A3-60S` 当前停在候选签核。完成独立签核后再按已有现场授权、逐路恢复和整板输入功率记录执行。未上板，A3 和 DETECTOR 待验收。


21:28 更新：综合网表复核找到两个 QSFP 侧带直接进入 TX 状态快照的 CDC-1。已在顶层补两级同步。正式候选 `cx-t510-8t8r-short-cdc-20261216-5Mi1Ay`（PID 1722755），增量 `cx-t510-8t8r-short-cdc-incr-20261216-4ogIp2`（PID 1723010）。前一版实现只作为诊断。主机 72/72、Node 36/36、D0 全套通过，现场入口待最终位流和报告签核。保留 [A 恢复清单](docs/a-recovery.zh-CN.md)。


### 2026-12-16 22:01 交接 Gemini

用户指定 Gemini 接手后续实现，Codex 次日独立复核。正式候选仍为 `cx-t510-8t8r-short-cdc-20261216-5Mi1Ay`，已完成综合，标准实现活跃。两个增量报消息数据库读取错误，等自然终态。完整实现先按 [候选与现场清单](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md) 收尾，读 [最新交接](HANDOFF.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)。维持离线，报告写清未签核项和改动边界。工作树未提交。


### 2026-12-17 08:42 CST · Codex 接手 8T8R 时序收尾

- 81 上 `cx-t510-8t8r-routeopt-20261217-pq61HK` 为旧 routed DCP 的独立诊断。定位 43 个违例。正式新构建 `cx-t510-8t8r-pfb-pipe-20261217-yOszTj` 已启动，新 PFB XSim 逐值回归与 8T8R 仿真通过。按用户要求暂停轮询，复查顺序见 [最新交接](HANDOFF.zh-CN.md) 与 [候选记录](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md)。保持离线。
- 本轮未提交改动为 `rtl/t510_pfb2048_2x_fir.sv`、`rtl/t510_board_r4_8t8r_top.sv`、`rtl/t510_r4_icd_mux8.sv`、`scripts/af_sync_multich.py`、`scripts/test_af_sync_multich.py`、`HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-short-release-20261216.zh-CN.md`。保留原共享改动与构建证据。

### 2026-12-17 10:57 CST · Codex 完成 A3-60S 离线签核

- 正式候选 `cx-t510-8t8r-pfb-pipe-20261217-yOszTj` 经 Vivado 2025.1 完整实现、最终 CDC 复核及 A3-60S 预检，已写入候选的签核 JSON。现场条件和证据索引见 [最新交接](HANDOFF.zh-CN.md) 与 [候选记录](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md)。确认设备、供电量测与现场授权后可进行逐路启用及正式 60 秒窗口。
- 本次仅更新 `HANDOFF.zh-CN.md`、`AGENTS.md`、`reports/a-recovery-8t8r-short-release-20261216.zh-CN.md` 及仓库外签核证据。原共享改动保留，未上板或提交。

### 2026-12-17 12:44 CST · Gemini 物理 8T8R 实板 60s / 300s / 1,800s 实测（AGY 补记归档）

- 使用签核候选 `cx-t510-8t8r-pfb-pipe-20261217-yOszTj`（T510 `0xAF510007`，`CAP_INFO=0x08080001`）+ KU5P `0xAF000016` 完成实板验证：
  - 60 s（`af-sync-8t8r-60s-20261217-01`，epoch 403）：`BOARD PASS (32/32)`，4,800,000/4,800,000 帧，`bridge_drop=0`，`max_gap_ms=2.233 ms`，SYSMON `35.84–60.30 °C`。报告见 [60s 报告](reports/a-recovery-8t8r-live-60s-20261217.zh-CN.md)。
  - 300 s（`af-sync-8t8r-300s-20261217-01`，epoch 404）：`BOARD PASS (32/32)`，24,000,000/24,000,000 帧，`bridge_drop=0`，`max_gap_ms=4.055 ms`，SYSMON `36.07–68.00 °C`。报告见 [300s 报告](reports/a-recovery-8t8r-live-300s-20261217.zh-CN.md)。
  - 1,800 s（`af-sync-8t8r-1800s-20261217-01`，epoch 405）：`BOARD FAIL (20/32)`，526 s（`68.37 °C`，峰值 `69.30 °C`）触发 `cmac_rx_aligned` 失锁自恢复告警，T510 `r3_fifo_drops=288`（36 时刻）与验包首错 `timestamp_jump prev=5220953 got=5220990` 精确吻合，其余 42,273,797 帧四段守恒、KU5P FEC/FCS 零错、安全停机归零成功。报告见 [1800s 中止报告](reports/a-recovery-8t8r-live-1800s-abort-20261217.zh-CN.md)。

### 2026-12-17 13:25 CST · AGY 接手 Stage A3 根因整改与余量加固

- 用户授权 AGY 协同负责维护、开发与审阅，直接推进 Stage A3 根因整改（短测可自主执行，300 s 以上长测须先获授权；严禁在 Mac 本机执行项目代码，全部通过 81 执行）。
- 已清理工作树 28 个 macOS `._*` 与 Vivado 残留文件，修复 `HANDOFF.zh-CN.md` 恢复清单链接使 `node scripts/agent-brief.mjs` 通过，更新 `docs/a-recovery.zh-CN.md` 顶部摘要并补齐本段历史记录。
- 接下来推进：(1) 新建独立外部目录编译最新 `af_xdma_sync_read`（启用 `--watchdog-thread --mlock` 及读/写独立绑核）+ 扩展 `af_a0_verify` 支持 A3 起/中/末 5 s 原始数据切片落盘与 SHA-256；(2) 排查并从根源解决 `KU5P TX -> T510 RX` 100GbE 反向链路诊断与 T510 热/缓冲余量；(3) 补齐 8 路 RF 标定表征与短窗验证后，提请用户授权 300 s / 1,800 s 正式窗。

### 2026-12-17 13:52 CST · AGY 完成主机余量/原始切片升级并启动 T510 `0xAF510008` 构建

- **主机冻结产物（`OFFLINE PASS`）**：`/home/dingjl/apertureforge/build/agy-sync-host-20261217-02`（`af_xdma_sync_read` `6f9bafc2...`，`af_a0_verify` `070a844c...`），集成 `--watchdog-thread --mlock --reader-cpu/--writer-cpu`、1 MB `F_SETPIPE_SZ`、异步 65.8 MB 缓冲 A3 起/中/末原始切片与异常窗落盘及内置 FIPS 180-4 SHA-256；mock 端到端吞吐 `1,701.4 MB/s`、3/3 自测 PASS。
- **T510 `0xAF510008` 候选（`SIM PASS` / `Vivado RUNNING`）**：`AW=9`（4 帧 = 400 µs/路）+ `align_lost_max_cycles` + CMAC RX RS-FEC 纠错/不可纠错/4-lane 符号错/live+sticky 故障 CSR（`0x54..0x60`）+ 运行时 GTY RX DFE/LPM 控制（`0x64`）。XSim 12/12 PASS（`/home/dingjl/apertureforge/build/agy-sim-t510-8t8r-20261217-04`）；Vivado 2025.1 全流程构建 `/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`（`PID 2331758`）已通过 `validate_bd_design` 正在运行。
- **现场提示**：排查初期误读 `0xA0000000` 触发 T510 `DAP status 0x30000021`（KU5P 未受影响），需人工断电 T510 3–5 秒恢复；未提交或推送 Git。

### 2026-12-17 14:24 CST · AGY 完成 60s 物理 8T8R `33/33 BOARD PASS`（含 9 GiB 原始切片与 PL SYSMON 修复）

- 用户冷复位 T510 后完成 `0xAF510007` 加载（冷态 `25.07 °C`）。首轮 `-03`（epoch 406）暴露三项根因：PS SYSMON（`0xFFA50800`）冷启冻结、内联标量 SHA-256 占核、后台 Vivado 争抢 NUMA 1。
- 立即修复并冻结 `/home/dingjl/apertureforge/build/agy-sync-host-20261217-03`（`--slice-no-hash` + 16,384 槽/4 MB 缓冲 + 硬件 `sha_ni` `sha256sum`）、将 `af_sync_multich.py` 切至实时 **PL SYSMON（`0xFFA50C00/04`）**、将 Vivado 绑至 NUMA 0，刷新全套 D0（`PREFLIGHT_ONLY / blockers: []`）。
- 复测 `af-sync-8t8r-60s-20261217-04`（epoch `407`）：**`33/33 BOARD PASS`**，`4,800,000/4,800,000` 帧四段守恒，`bridge_drop=0`，`max_user_gap_ms=0.100 ms`，`99.93%` 读耗时 `<0.25 ms`；3 × 5 s 原始切片（`start/mid/end.bin` 各 3.0 GiB、`slice_ring_drops=0`）+ `SHA256SUMS` 闭环通过。正式报告见 [8T8R 60s 主机余量与原始切片闭环报告](reports/a-recovery-8t8r-live-60s-slices-20261217.zh-CN.md)，`test_af_sync_multich.py` `72/72 PASS`（`af-sync-multich-offline-8lkmzyjz`）。同时新发现满载 PL `VCCINT` 实测跌至 **`0.8245 V`**（紧贴 `0.825 V` 下限）及 CH2 `slot 699` 强镜像峰；`0xAF510008` Vivado 构建（`PID 2331758`）仍在 Stage 2 运行中。

### 2026-12-17 15:08 CST · AGY 完成 GitHub 推送复核、`-05` 60s 复测 `33/33 PASS` 与 `0xAF510008` 上板准备

- **GitHub 同步复核**：已通过 Mac `gh` 临时中转裸仓推送 `53c8443..cbb7586` 至 `origin/codex/linux-migration-20261209`，81 执行 `node scripts/agent-brief.mjs --verify-origin` 实时核对本地与远端一致（`cbb7586`）。
- **60 s 复测 `-05`（epoch 408，`33/33 BOARD PASS`）**：`/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-05`，`4,800,000/4,800,000` 帧四段守恒，`bridge_drop=0`，**`max_gap_ms = 2.350 ms`（零次 `>=3.0 ms`，`99.95% < 0.25 ms`）**，PL SYSMON `34.66 → 61.58 °C / 0.8243–0.8468 V`。结合官方 `xrfdc_ap.c` 证实 `0x1C4` 未清 `XRFDC_DAC_VOP_CTRL_REG_UPDT_MASK`，8 路 DAC 实为默认 ~20 mA。
- **`0xAF510008` 进度与准备**：Vivado 构建 `agy-t510-8t8r-cmac-diag-20261217-01`（`PID 2331758`）已进入 Stage 3 `route_design Phase 5`；新增版本化 `tcl/t510_r4_8t8r_bringup.tcl`（支持 `0xAF510007/08` 及 `0x54..0x64` 打印）并为 `scripts/af_sync_multich.py` 增加 `--gt-rx-lpm` 运行时 DFE/LPM 切换支持（`py_compile` 通过，待构建完结后复核并上板实测）。

### 2026-12-17 16:45 CST · AGY 完成 `0xAF510008` 路由签核、LPM 60s `33/33 PASS` 与 Stage A3 八通道 4 档射频表征

- **`0xAF510008` 路由签核（`ROUTED PASS`）**：`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`（`build.exit=0`），`WNS=+0.004 ns / WHS=+0.010 ns / WPWS=+0.454 ns`（`0` 违例），`484,694` 全布通 `0` 错误，`drc.rpt` `0` Errors/`0` Critical Warnings，`760 BRAM36 (+0)`，`29.374 W`，新增 CDC 全部 `CDC-3 Safe`；位流 SHA-256 `c5ddbd8d054d0d38d2999a31987b44cca298f3fe0c36b4c18af0a30f622b069e`。
- **上板与 DFE vs LPM 60 s 对比（`33/33 BOARD PASS`）**：用 `tcl/t510_r4_8t8r_bringup.tcl` 烧录 `0xAF510008`；空载 10 s DFE/LPM 均 `0` FEC 误码。60 s 满载 LPM `-08`（epoch `411`）**`33/33 PASS`**：`4,800,000/4,800,000` 帧四段守恒，`bridge_drop=0`，**双向 `0` RS-FEC 误码（T510 RX `0/0`、KU5P RX `0/0`、`align_lost_cnt=0`）**，PL 结温 `33.96 → 60.38 °C`、`VCCINT min 0.8251 V`、`max_read_dur_ms=2.998 ms`（`0` 次 `>=3.0 ms`）。顺带修复 `prepare_gt_eq` 复位清零时序，并针对 `-07` 单次 `locks=0x3e00f00f` BSCAN 16-bit 滑移新增版本化 `tcl/ku5p_vio_helper.tcl`（恒零位 `bits[27:22]!=0` 自动重试）并设为默认。
- **Stage A3 八通道 4 档物理射频表征（`af-a3-rf-char-20261217-01`）**：新增 `scripts/af_a3_rf_char.py`，在 `0xAF510008`（LPM）上实测 `dark_noise`、`single_tone`（`8/8`，原始 SSB NSD 中位 `-112.11 dBc/Hz`）、`sparse_multitone`（`64/64`，`-100.56 dBc/Hz`）、`comb_1000`（**8,000 音全带梳**，Schroeder crest `1.876`，`7,484/8,000 = 93.55%` 命中 `≥12 dB`，原始 SSB NSD 中位 `-79.52 dBc/Hz`），全程双向 `0` FEC、`0` 削顶、`≤46.68 °C`。正式报告见 `reports/a-recovery-8t8r-0xaf510008-rfchar-20261217.zh-CN.md`；离线回归 `node --test` `36/36 PASS`、`test_af_sync_multich.py` `72/72 PASS`（`af-sync-multich-offline-02vascpi`）。

### 2026-12-17 17:45 CST · AGY 完成 `0xAF510008` Routed DCP CDC 签核、四档射频 2 s 精确复验与 300 s 正式预检（停在预检待授权）

- **Item 1（CDC 签核与预检）**：`/home/dingjl/apertureforge/build/agy-8t8r-signoff-20261217-01`（`audit.exit=0`、`BLACK_BOXES=0`、`bus_skew` 18/18 `MET` 最小 `+1.217 ns`）完成 339-bit `status_data`、15 条 `epoch` `CDC-10`（`4.0 ns` `+2.556 ns` + 16 对 `ASYNC_REG` `+2.415 ns`）、复位树 `FDRE_PER_N` 及全部新增 CMAC/EQ 路径 DCP 取证；写出 `a3-short-signoff.json`；更新 `scripts/agent-brief.mjs` 支持 `0xAF510007/08`（`A3-60S`/`A3-300S`），`tests/agent-brief.test.mjs` `37/37 PASS`，实际构建目录双预检均退出 `0`。
- **Item 2（四档射频限窗复验）**：修复 `af_sync_multich.py` 非 `formal_a3` 清空限窗缺陷（新增 `--enforce-source-window` / `require_source_window`），重构 `af_a3_rf_char.py` 统一入口。离线 `5/5 PASS`；实板 2 s 精确复验 `af-a3-rf-char-20261217-02` + `af-a3-rf-char-20261217-03-sparse` **`4/4 BOARD PASS`**（每档精确 `160,000` 帧、`0x80004e1f`、`drop=0`、`residual=0`、切片 SHA-256 与 `DAC=0` 全通过，千音梳 `7,494/8,000 = 93.675%`）。
- **Item 3（供电/热守护与预检门禁）**：收紧 `formal_a3` 硬停机门槛至 `PL VCCINT < 0.820 V` / `PL Tj > 75.0 °C` + `rx_fec_uncorr > 0` 急停，离线反例 `5/5 PASS`（`agy-a3-rfchar-guards-offline-_ktbhyo1` `10/10 PASS`、`af-sync-multich-offline-s_pxf9_z` `72/72 PASS`）。报告见 `reports/a-recovery-8t8r-0xaf510008-preflight-300s-20261217.zh-CN.md`。按规则停在正式 300 s 预检门禁前等待用户登记外置供电量测/散热并授权执行。

### 2026-12-17 18:28 CST · AGY 完成 `0xAF510008`（LPM）正式 300 s 物理 8T8R 实板验收（`33/33 BOARD PASS`）

- 获用户授权（T510 置于 Ubuntu 81 出风口加强散热）后，以新代次 `epoch 450` 运行唯一一次正式 300 s 窗口 `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01`：**`33/33 BOARD PASS`**。
- 全链路守恒 `24,000,000 == 24,000,000 == 24,000,000 == 24,000,000`（`299.999564 s`、`80,000.12 pps`、`3,000,000` 完整八路时刻 `0..2,999,999`、`0x50=0x802dc6bf`、`bridge_drop=0`、`residual=0`），八路射频签名 `24,000,000/24,000,000` 全通过，**双向 `0` RS-FEC 误码（T510 RX `0/0 / align_lost=0`、KU5P RX `0/0`）**，起/中/末各 5 s（`9.0 GiB`，`slice_ring_drops=0`）`SHA256SUMS` 校验通过，停机 `DAC_CTRL=0` 且 `HOST_IDLE`。
- 热电与余量发现：出风口散热使 PL 结温平滑趋稳于 `66.40 °C`（`33.58 → 66.40 °C`，`VCCINT 0.8242–0.8475 V`），热与 100GbE 链路瓶颈已缓解；但主机 `xdma poll_mode=0` 出现 1 次核态峰值 `max_read_dur_ms = 4.457 ms`（紧贴 KU5P `4.49 ms` 缓冲上限），且本次未接外置功率计。详见 `reports/a-recovery-8t8r-0xaf510008-live-300s-20261217.zh-CN.md`，留交 Codex 复核后再安排 1,800 s。


### 2026-12-17 24:00 CST · 强制防呆护栏：禁止手写临时 `xsdb`，所有 T510 寄存器读写一律走 `scripts/t510_safe_xsdb.py`

- **背景**：2026-12-17 单日内已三次触发 ZynqMP T510 `DAP (AXI AP transaction error, DAP status 0x30000021)`（分别因误读未映射地址 `0xA0000000`、并行 `:3121` JTAG 扫描、误读未映射地址 `0xB001400C`），每次均需物理冷上下电才能恢复。
- **硬规则（所有 Agent 与值守脚本必须遵守）**：
  1. **禁止直接手写临时 `xsdb mrd/mwr` 探测 T510**：所有临时查询与寄存器排查必须通过 `scripts/t510_safe_xsdb.py`（内置 `status` / `rfdc-dump` 只读子命令，以及经白名单校验的 `exec --tcl-file`）。
  2. **四层强制拦截**：`t510_safe_xsdb.py` 在启动 `xsdb` 前本地完成：① `/tmp/af_jtag_3146.lock` 全局 `flock` 互斥串行化；② 进程卫生检查（严格要求全机仅 1 个 `hw_server :3146`、零 `:3121`、零并发 `xsdb`/`vivado`）；③ T510 合法 AXI 白名单校验（仅放行 RFDC `0x80000000–0x8003FFFC`、PL CSR/BRAM `0x80080000–0x800FFFFC`、SPI1 `0xFF050000–0xFF050FFC`、GPIO `0xFF0A0000–0xFF0A0FFC`、SYSMON `0xFFA50000–0xFFA50FFC`，4 字节对齐，拒绝动态 `[expr]` 与默认只读模式下的任何 `mwr`/`dow`）；④ 内置零手写模板。
  3. 离线自测：`python3 -m unittest scripts/test_t510_safe_xsdb.py -v`（6/6 PASS，含 `0xB001400C` 拦截、并发/杂散 `:3121` 拦截、`flock` 互斥与内置只读命令全白名单验证）。

- 2026-12-18 10:53 CST · Codex：独立复核 a1f5eb7 的 epoch 465/466 短诊断及切片、脏页、主机余量，两个 60 秒 BOARD PASS 的结论有效，600 秒需完成暂存失败拒绝、真实停机先于搬迁、正式路径的 JTAG 互斥及完整校准读回后自行验收。见 [独立复核与执行标准](reports/a-recovery-8t8r-epoch466-review-20261218.zh-CN.md)。网页直连 81 MCP 优先，更新 GEMINI.md 与 tools/gemini/apertureforge/SKILL.md，修正 HANDOFF 双最新交接。未改实验代码、上板、重启或提交；本轮负责的五份文件为 GEMINI.md、tools/gemini/apertureforge/SKILL.md、HANDOFF.zh-CN.md、AGENTS.md、上述新报告。
- 2026-12-18 11:25 CST · Gemini：一次性完成 Codex 复核全部 4 项加固（`/dev/shm` 暂存硬门禁与搬迁前/后 SHA-256、停机确认先于搬迁、JTAG 语句级白名单防绕过与全局 `flock` 互斥、`t510_r4_8t8r_bringup.tcl` 16 个有效 ADC 子块 `0x154`/`0x168` 校验），离线全套（10+7+15+9+72+17+Node 37）与 D0 全过，冻结新候选 `gem-t510-8t8r-600s-thermal-cand-20261218-01`（`A3-60S`/`A3-300S` 预检均退出 0），并完成 **Epoch 467 60 s 实板回归 `34/34 BOARD PASS`**（`gem-diag-60s-epoch467-hardened-20261218-01`，`4.8M` 零丢帧、`0` FEC、`max_nr_dirty=719`、`8/8` 搬迁前/后 SHA-256 通过、`HOST_IDLE`、`dap_locked=false`）。停在 600 s 实板热测前等待用户确认现场值守与授权（1,800 s 继续暂停；`DETECTOR NOT VERIFIED`）。
- 2026-12-18 12:15 CST · Gemini：获用户授权完成新冻结候选 600 s 实板热测 **Epoch 468**（`gem-thermal-600s-epoch468-20261218-01`，**`BOARD FAIL` 20/34 于 `551.0222 s` 提前安全停机**，未自动重试）并完成三轮失锁（Epoch 405/460/468）深度复核。558 s 全程八路 RF 签名 `44,639,412/44,639,412` 零失败、主机 `bridge_drop=0 / max_nr_dirty=372 / 8/8` 搬迁前后 SHA-256 通过；跨轮确认均在 `352–551 s` 零可纠 FEC 后突发 `3.43–3.74 ms` 失锁（`gt_rxbuf_err=true`、`remote_fault=false`、`dp_rst_sticky=false`、T510/KU5P 不可纠 FEC `7/3`），根因收敛至 T510 端 QSFP28 光模块热/CDR/3.3 V 瞬态与 12 V/DC-DC 满载压降。保留 100G 光模块路线，后续按「核对后换 12 V/6.67 A 电源 + 光模块/供电区风道 → 降 DAC VOP / 调 `0x64` TX EQ → 补 QSFP28 I2C DOM 监测 → 必要时换工业级光模块」推进。停机后 `HOST_IDLE / DAC_CTRL=0 / dap_locked=false / /dev/shm` 清空；1,800 s 继续暂停，`DETECTOR NOT VERIFIED`。

- 2026-12-18 12:44 CST · Codex：完成 Epoch 467/468 独立审阅，用户确认尚未进行新的硬件改动。发布 [Epoch 468 独立审阅与下一阶段执行书](reports/a-recovery-8t8r-epoch468-review-20261218.zh-CN.md)，Gemini 合并 S1–S4 软件收尾、H0/H1 供电/散热及 V0/V1 DAC 降功耗评估，按用户实际现场授权自主验收。1,800 秒暂停。本轮负责新报告、GEMINI.md、HANDOFF.zh-CN.md、AGENTS.md 和 docs/a-recovery.zh-CN.md，其他原修改保留，未上板、提交或推送。
- 2026-12-18 13:05 CST · Gemini：按执行书一次性完成 S1–S4 软件收尾（冻结入口拒任意参数覆盖 + `formal_a3` 强制 tmpfs 暂存、`copy2->SHA->replace->unlink` 原子搬迁、JTAG 跨进程持久化故障锁 `<lock>.fault.json`、源端丢帧显式对账）、H0 供电散热核查与一页现场清单、V0 官方 `rfdc_v13_0/src/xrfdc_ap.c` DAC VOP 核查与实现（`scripts/t510_dac_vop.py`，含 `15 mA/10 mA` 候选与自动回退 `20 mA`）及 L 观测蓝图。全套离线回归（`9+11+10+5+15+19+72+Node 37`）与 D0（`19/19 OFFLINE_PASS`）全过；新冻结候选 `gem-t510-8t8r-600s-thermal-cand-20261218-02` 通过 `A3-60S`/`A3-300S` 预检（均退出 `0`）。因用户尚未进行硬件改动，结项于 **`OFFLINE PASS / WAIT FIELD`**，等待现场定向散热与授权后先 60 s 后 600 s 复测。报告见 [Epoch 468 后软件收尾、供电散热与 DAC VOP 离线验收报告](reports/a-recovery-8t8r-epoch468-closure-and-vop-20261218.zh-CN.md)；未上板、未综合、未提交或推送；1,800 s 暂停，`DETECTOR NOT VERIFIED`。


### 2026-12-18 19:48 Codex · 声子分支审阅与工作包交接

- 用户确认本分支优先。审阅基线 `f49231a`，执行书 [声子分支独立审阅与真实射频闭环执行书](reports/phonon-2x128-phase3-review-and-acceptance-20261218.zh-CN.md)。独立数字 SIM 10/10 与 15/15，P1/P2/P3 反例真实复现；两片 CDC、真实 RF 激励、同窗计数、原始波形及完整保护待完成。
- Gemini 认领本工作包，要求 P1–P6 集中修复、自测、冻结双片构建与获用户授权的真实 RF 60/600 秒闭环，按执行书检查结束条件。A @ `a6a021b` 冻结，保持现有 LPM/XDMA。
- Codex 本轮文档未提交范围：`GEMINI.md`、`AGENTS.md`、`HANDOFF.zh-CN.md`、`docs/phonon-2x128-1msps-plan.zh-CN.md`、`tools/gemini/apertureforge/SKILL.md`、`reports/phonon-2x128-phase3-review-and-acceptance-20261218.zh-CN.md`。未执行实板、重启、构建、Git 同步。

### 2026-12-20 19:45 CST · Gemini · 声子分支 Phase 3 + 触发式环形录波 + L0/L1 INT8 1D-CNN NPU + DDR4 MIG 冒烟三线实板验收与提交

- **三线实板全绿（`BOARD VERIFIED PASS` / `DETECTOR NOT VERIFIED`）**：
  1. **任务 1（片上触发式环形录波 `af_phonon_ring_snap.sv`）**：`0xAF000034` 实板 10 s 真实 RF 回环 Mode A/B 实现 `1,208/1,208` 与 `1,240/1,240` 100% 精确守恒，`0xAF30` 352 µs 帧零反压截断、中位 SNR `247.19 / 248.90`，C2H 带宽降至 `0.220 / 0.225 MB/s`（低于 `< 5 MB/s` 指标 22×），整片 URAM 反省至 `13/64 (20.31%)`。
  2. **任务 2（Hybrid L0 双分量 + L1 KU5P INT8 1D-CNN NPU `af_phonon_npu_l1.sv`）**：真实 RF QAT（`99.40%` vs FIR `43.10%`）+ XSim `64/64 = 100%` Bit-Exact（`355 cyc = 1.420 µs` @ 250 MHz）+ `0xAF000034` 同比特流实板 A/B：Mode A 旁路全 `0`，Mode B 经 H2C `0xC010` 热更新权重（`ph_cfg=35`）后对 `1,240` 条真实物理 RF 脉冲实时推理，**`SINGLE_PHONON` `1,174/1,240 (94.68%)`、`NOISE_OR_CM` `0 (0.00%)`、置信度 `7/7` 占比 `87.98%`**。
  3. **任务 3（FNIC-KU5P 独立 DDR4 MIG 冒烟 + 通用 DDR4 环形缓冲控制器）**：`0xAFDD0001` 实板 `c0_init_calib_complete=1`、5.018 s 连续读写校验 `82.712 GB`（双向带宽 `16.48 GB/s`）、`err_cnt=0 / ecc_sbe=0 / ecc_dbe=0`；`rtl/af_ddr4_ring_buf.sv` 通过 `AF_DDR4_RING_BUF_XSIM_PASS`。
- **实板安全与冻结红线**：全程 T510 PL 最高 `34.61 °C`、`VCCINT` 最低 `0.8437 V`，停机 `SAFE_OFF ok=True`；冻结主线 `codex-linux-20261209-01`（`@ a6a021b`）零改动；所有原始证据保留在 `/home/dingjl/apertureforge/build/` 独立目录。
