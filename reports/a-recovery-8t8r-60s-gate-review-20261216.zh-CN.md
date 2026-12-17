# 物理 8T8R 短测候选门禁复核

2026-12-16 20:24 北京时间，81 工作区 `codex/linux-migration-20261209`，HEAD `2849cad1e55f9d9ac8f49899d2d88271a35a7eb2`。基线见 [Gemini 清单](a-recovery-8t8r-60s-preflight-checklist-20261216.zh-CN.md)。本轮仅离线审查，60 秒短测 `BLOCKED`。

## 构建和实测

- `-04` 的 35 项冻结输入、当前工作树、快照清单一致。20:24 仍在 `route_design`，中间报告 WNS −1.439 ns、WHS −0.063 ns，已见节点重叠降为零。最终 DCP、时序、CDC、DRC、位流待核，不能按中间数判终态。
- `-02` 已退出，布线报告零路由错误，最终 WNS −1.655 ns、WHS +0.010 ns，构建门禁拒绝生成位流。最差路径 `u_mux8/fault_first_sidx_reg[15]` 至 AXI 域 `s_fsix_m1_reg[15]`（`txoutclk_out[0] → clk_pl_0`，异步时钟关系无有效例外）。`-04` 保留该跨域结构，先以自身终态路径和详细 CDC 为准。若仍是该路径，核对应由稳定数据与有效信号握手/捕获及定向约束保证，避免只放宽全局时序。 `-03` 已完成首次布线，仍在追加物理优化/布线。
- 没看到新 8T8R 实板窗口。此前旧版 300 秒通过继续作为基线，A3 尚未验收。现场清单 `--before CH8` 仍退出 3，列出 CH2–CH7。独立模拟并行运行时只读主机预检曾识别到本轮 FIFO 读端，测试结束后重查恢复 `PREFLIGHT_ONLY/HOST_IDLE`，引用数 0、无 blocker。

## 复验通过

- 入口 `8561a862…`、监督器 `a45c5b7e…`、停止控制 `107aa40e…` 与交接哈希相符。项目多路、Node 分别独立复跑 67/67、35/35。
- 实际生成 Tcl 与离线 FIFO 模拟覆盖无损 400、可证 32 尾流、去边界 32、未知 500 和错 epoch，结果符合门禁。TX=0、DAC=1 现在拒收。停前读抛错/超时、监控占用时的停机回收通过。
- 独立模拟 CTRL 立即报错或 DAC 立即报错，另一项动作仍执行，结果 FAIL 并锁重开。KU5P 残余 12 → 0 → 0 后通过，持续残余 12 超时拒收。

## 独立复验剩余缺口

1. **多步停机外层时限仍按一次操作计算。** `af_sync_multich.py:1183` 使用 `stop_timeout_s + grace_s + 2.0`，但内部包含停前读、CTRL 和 DAC 独立调用。用单操作 4 s、grace 0.1 s，注入停前读耗时 1.25 s、CTRL 超时、DAC 可在 2.2 s 内成功。监督器在 6.10 s 返回 `stop_callback_timeout`，当时模拟 DAC 仍是 0xff，后续状态变 0，说明程序在给出终态后还有写操作。真实控制命令可能在进程退出时被打断。停机路径需要一个显式总预算，预留两项安全动作和回读，终态返回前确认回调与外部子进程收尾。测试覆盖前项超时、后项仍完成、双项都失败等组合。
2. **排空轮询时间上限没有约束 transport。** 注入两次各约 0.8 s 的读回，`drain_poll_timeout_s=0.6` 仍在约 1.7 s 后判 PASS。实际 VIO 单次独立启动 Vivado，允许的子命令时间为 45 s。需要给底层传剩余预算并在接受结果前校验截止点，或明确配置一个与真实 Vivado 启动和有效快照周期相容的总时限。连续快照应证明来自新采样窗口。KU5P 快照按 100 ms 周期更新，重复读取同一份数据不证明稳定。将慢读和同一快照重复读入回归。

构建继续自然运行。按上述两项收口并核对生产传输，随后在 `-04` 自身终态核对时序、DRC、CDC、位流和门禁，按用户授权安排 60 秒。

## 复现记录

外部目录根为 `/home/dingjl/apertureforge/build`。独立用例在 `cx-8t8r-final-independent-20261216-eVxzwZ`，停机预算反例在 `cx-8t8r-stop-budget-20261216-MOPipm`。保存 `independent.py`、仿真传输、冻结源码、`independent_results.json`、各用例 Tcl 日志和 `SHA256SUMS`。首轮扩展探针因测试脚本锚点错误未完成全部用例，保留在 `cx-8t8r-final-independent-20261216-Qv1CQ1`，本文采用后续完整复跑结果。项目回归见 `cx-8t8r-final-regression-20261216-T7KyOD` 和 `af-sync-multich-offline-zp8j8f_e/summary.json`。

本轮未上板、未烧写、未重启、未改产品源码、未停止构建、未提交或推送。
