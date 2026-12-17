# 物理 8T8R 长窗恢复第三轮独立复验

2026-12-16 18:50 北京时间。81 工作树 `codex/linux-migration-20261209`，HEAD `2849cad1e55f9d9ac8f49899d2d88271a35a7eb2`。本轮离线，60 秒短测 `BLOCKED`。沿用 [A 恢复清单](../docs/a-recovery.zh-CN.md) 与 [长窗恢复工作包](../docs/a3-8t8r-long-run-recovery.zh-CN.md)。

## 构建状态

`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-04` 的 35 项冻结输入和工作树都与清单吻合。相比 `-03`，冻结输入只改了 `rtl/t510_r4_icd_mux8.sv` 和 `rtl/t510_board_r4_8t8r_top.sv`。清单 SHA-256 为 `c951ca9a2005a467de61b4419f3413debc8d076ef86278829a5d162f0d8d09db`。主机入口 SHA-256 为 `67d96fb724142032c96bb06de98c692f742f550ddd85687c149aaa8c982720e0`，与本轮交接相符。

Vivado 2025.1 已完成 CMAC OOC，顶层综合在 Technology Mapping。日志和候选实际进程仍在，综后 checkpoint、最终时序、布线、CDC、DRC 和位流尚未落盘。旧 `-02` 与 `-03` 已进实现 Stage 3，均留其正常运行。最终签核以 `-04` 本身的终态为准。

## 原反例独立复跑

| 反例 | 结果 |
|---|---|
| 同代次复位 | `SIM PASS`。用 `-04` 冻结 mux 与读回的板顶层同步逻辑复现原路径。24 拍复位后故障 epoch 仍为 55，首错保持有效、索引为 1。恢复使能以及同 epoch 再做 DSP 复位均挡住发包。epoch 56 合法恢复并从 `seq/sample_idx=0/0` 起流。项目 XSim STEP 1–10 独立复跑也通过，覆盖短脉冲、包中复位和 AXI 回读。 |
| 500 帧误判尾流 | `OFFLINE PASS`。使用与上轮相同的独立探针，XDMA/验证器各 400 帧，桥入 900、桥出 400、桥丢 500，只有 20 ms 停机耗时。实际入口拒收，`unexplained_bridge_drop:500:allow=0`。无损正例通过，旧解析器和锁存故障仍拒收。 |
| XSDB 成功但缺计数 | `OFFLINE PASS`。省去三个计数时记录 `source_counters_valid=false`、缺失字段和原始输出，窗口失败。补跑真监督器、离线 FIFO/C 校验器和替代 XSDB 子进程，确认正常采样对照成功，缺计数能自动停机、回读 DAC 归零并回收进程。命令超时的正常停机以及停机超时后的拒绝重开也通过。 |

## 剩余阻塞

**停流边界尚未接到真实入口。** `scripts/af_sync_multich.py` 从监督器结果或 `pre_stop_regs` 查找 `pre_stop_t510_tx_packets`。实际监督器没有产出此字段，adapter 的 `pre_stop_regs` 只有空字典初始化。项目的尾流正例直接把边界数值写进模拟的监督器返回值。

用当前生产入口、真实监督器、模拟传输、离线 reader/C 校验器复跑。同样的 400 帧完整科学窗口，无尾流时通过。模拟设备在发出停流命令时记录源端增量 400 → 432，确认 32 帧均在模拟尾流。最后桥入 432、桥出 400、桥丢 32，但生产入口的 `pre_stop_t510_tx_packets=null`，判 `unexplained_bridge_drop:32:allow=0`。该保守拒绝符合证据规则，同时证明现场入口尚未打通合法尾流取证。旧 60 秒通过窗的收尾桥丢总数为 199,754，缺精确切分证据，说明新的零容忍入口还需要在正式短测前处理正常停流的尾部。收尾摘要里的尾流估计值只可作线索。

后续先用同一正式入口补实证。可明确让源在目标采样点停发、让接收端继续排空并核对无尾流，或取得对齐科学截止点的原始计数让入口能区分尾流与窗内丢失。用真实监督路径通过无损对照、可证尾流正例与无法定位的 500 帧反例，勿以命令耗时或回填数值校验。并行检查现有冻结构建自然终态，核对完整布线、setup/hold、无时钟与未约束、总线偏斜、DRC、新增 CDC 路径及最终 DCP/位流哈希。最终候选的离线闭环与构建签核通过后，再申请现场授权，逐路启用并进入 60 秒。既有物理 8T8R 300 秒通过证据保留。

## 原始证据

目录均位于 `/home/dingjl/apertureforge/build`。

- `cx-8t8r-r3-reset-20261216-4wXgMk/{tb.sv,sim.log}` 与 `cx-8t8r-r3-sim-20261216-qeAcwW/sim.log`。
- `cx-8t8r-r3-host-20261216-JIrggP/{formal_runner_results_v2.json,monitor_supervisor_results.json,SHA256SUMS}` 保存原反例和主机源码。额外的真实监督路径证据在 `cx-8t8r-r3-stop-path-20261216-E98MiU/{stop_path.py,results.json,SHA256SUMS}`，复验时在 81 项目根用 `python3 -B` 运行复制到新外部目录的探针，使用同源编译 mock reader 和校验器。第一轮探针因漏传校验器路径而未通过对照，保留在 `cx-8t8r-r3-stop-path-20261216-2elFWy`，以带成功对照的复跑作为证据。
- 项目多路 52/52、Node 35/35，通过记录在 `cx-8t8r-r3-regression-20261216-8nSeGF` 与 `af-sync-multich-offline-f5w5s5pt/summary.json`。D0 DMA、guard 19/19 和 CH4/CH8 C 回放各 24 项通过，分别见 `cx-d0-dma-20261216-184932-1601ee7c`、`cx-d0-guard-20261216-184948-d094c803`、`cx-d0-replay-20261216-184932-e394e682` 与 `cx-d0-replay-20261216-184935-c38f5ad5`。主机只读预检 `PREFLIGHT_ONLY / HOST_IDLE`，XDMA 引用数为 0。

本轮未上板、未更改固件或现场配置、未停止构建。仅更新审阅记录与交接，未提交或推送。
