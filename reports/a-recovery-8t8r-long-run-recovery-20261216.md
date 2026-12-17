# A3 物理 8T8R 长窗恢复第二轮离线修复交接（2026-12-16）

- **工作模式**：纯离线（`OFFLINE / SIM / SYNTH+IMPL RUNNING`，`BOARD NOT RUN`），未烧写板卡、未重跑实板长窗、未提交/推送 Git。
- **基线保留**：完整保留已通过 `300 s` 基线（`/home/dingjl/apertureforge/build/af-sync-8t8r-300s-formal-20261216-01`）、两次失败窗口（`60s #1`、`1,800s @ 950.47s`）及冻结构建 `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-02`（`PID 1311688`）。

## 1. 三项离线修复与自测结果

1. **RTL：`dp_reset` 明确终结当前采集代次（`0xAF510006`）**
   - 修改 `rtl/t510_r4_icd_mux8.sv`：新增 `active_epoch_r`、`epoch_killed_by_rst`、`killed_epoch`、`dp_rst_seen`。当 `enable || active_epoch_r` 期间发生 `tx_rst`（`dp_reset`），锁存 `epoch_killed_by_rst <= 1` 与 `killed_epoch <= cfg_epoch`，强制 `eff_enable = 0`（禁止同代次继续发包、残包不拼入下一帧），故障状态寄存器 `0x48`/`0x4C` 跨 `tx_rst` 保持可读；仅在 `rf_rst_tx && !enable && cfg_epoch != killed_epoch` 时清零解锁新代次。
   - 更新 `sim/tb_t510_8t8r.sv` 新增 `STEP 9`（9a 包边界 `tx_rst` + 重开 `mux_en` 阻断；9b 包中间 `tx_rst` 无残包拼接；9c `epoch=57` 干净起采；保留短时失对齐、反压溢出、DAC 迟到应答回归）。
   - XSim 复现 PASS：`T510_8T8R_SIM_PASS (0 errors)`（`PASS_STEP1`..`PASS_STEP9`）。

2. **正式 A3 对账强制验证采集窗与排空证据**
   - 修改 `scripts/af_sync_multich.py`：
     - `read_ku5p_after()` 在 `require_checker` 或 `formal_a3` 模式下，若 `ku5p_check_py` 缺少 `validate_post_run_counters`（仅含 `check()` 的旧解析器），直接拒收（`ku5p_counter_validator_missing`）；且 `formal_a3=True` 时始终强制叠加执行仓库正式 `ku5p_vio_check.validate_post_run_counters`。
     - 收紧 `stop_drain_ok` 与 `auto_tail_drops`：去掉 `safe_stop_confirmed`/`stop_ctrl_idle` 缺失默认 `True` 及 `stop_elapsed_s or 5.0` 回退，强制要求对齐的 `t510_tx_packets`、`t510_fifo_drops`、`xdma_frames`、进程退出码 `0`、`stop_elapsed_s`（或 `safe_stop_records` `elapsed_ms`/`elapsed_s`）及 `formal_a3` 起止 `sample_idx`；缺证时 `stop_drain_verified=False` 并拒绝 `auto_tail_drops` 放行 500 帧桥丢包。
     - 提前停机报告 `window_vs_tail_drops` 明确区分 `uncovered_frames`/`uncovered_duration_s` 与 covered 窗口内的 `in_window_missing_frames`。

3. **故障寄存器（`0x48`/`0x4C`）与监控可用性决定验收结果**
   - `issue_stop_write_and_readback()` 改为 `mrd 0x80080000 20`（覆盖 `0x48` `LINK_FAULT_STAT` 与 `0x4C` `FAULT_FIRST_SIDX`），不再丢弃 `_validate_regs_health()` 结果。
   - `0xAF510006` 在起采、监控、停机均强制检查 `0x48`/`0x4C` 存在性及相对基线新增失对齐/复位；即使链路恢复且帧数/8 路 RF 签名全对，锁存过故障仍拒收（`t510_fault_regs_ok=False`）。
   - `_check_sysmon()` 缺失 SYSMON 返回 `sysmon_missing` 失败；`configure_telemetry()` / `_write_telemetry()` 不再吞 `OSError`，不可写 `sysmon_live.jsonl` 直接拒收（`telemetry_unwritable`）。
   - 保留架构说明：KU5P FEC 计数器目前仍为停机收尾粒度（`ku5p_granularity: "end_of_run"`）。

## 2. 复现命令与结果

- **XSim 仿真**：`xvlog -sv ... && xelab tb_t510_8t8r -s sim_t510_8t8r && xsim sim_t510_8t8r -runall` → **`T510_8T8R_SIM_PASS (0 errors)`**
- **多路离线回归（48/48 PASS）**：`python3 -B scripts/test_af_sync_multich.py` → **`48/48 PASS`**（输出 `/home/dingjl/apertureforge/build/af-sync-multich-offline-3ev30mv3`），新增正例与反例全通过：
  - 正例 `formal_a3_full_conservation_positive`: `PASS`
  - 反例 `formal_a3_old_ku5p_parser_check_only_rejected`: 首错 `ku5p_counter_validator_missing:...`
  - 反例 `formal_a3_500_drops_missing_boundary_auto_tail_rejected`: 首错 `ku5p_counter_check_failed:missing_boundary:stop_drain_unverified,unexplained_bridge_drop:500:allow=0:drain=False`
  - 反例 `formal_a3_missing_xdma_count_rejected`: 首错 `ku5p_counter_check_failed:missing_boundary:xdma_frames,missing_boundary:stop_drain_unverified`
  - 反例 `formal_a3_unexplained_residual_rejected`: 首错 `ku5p_counter_check_failed:bridge_conservation_mismatch:in=16050:out=16000:drop=0:residual=50`
  - 反例 `formal_a3_early_abort_distinguishes_uncovered_vs_missing`: `uncovered_frames=7800` (`uncovered_duration_s=0.0975`), `in_window_missing_frames=200`
  - 反例 `v6_latched_fault_after_link_recovery_rejected`: `FAIL` (`failed=['t510_fault_regs_ok']`)
  - 反例 `v6_missing_sysmon_or_fault_regs_rejected`: `sysmon_missing:baseline` / `missing_8t8r_fault_registers`
  - 反例 `telemetry_unwritable_rejected`: `telemetry_unwritable:IsADirectoryError:...`
  - 反例 `monitor_timeout_bounded_stop_dac_zero_and_0x48_0x4C_read`: `monitor_cmd_failed:rc=124:timed_out=True:still_alive=False`, `dac_ctrl_readback=0x00000000`, `0x48`/`0x4C` 已读回
- **DMA 离线矩阵**：`python3 -B scripts/test_dma_rx_offline.py` → **`OFFLINE_PASS`**
- **Node 单测**：`node --test tests/*.test.mjs` → **`35/35 PASS`**
- **主机状态**：`python3 -B af.py status` → **`HOST_IDLE`**

## 3. 源码与构建终态哈希

- 基线提交：`2849cad1e55f9d9ac8f49899d2d88271a35a7eb2`（未提交/未推送）
- 关键源码 SHA-256：
  - `rtl/t510_r4_icd_mux8.sv`: `40482306f7f75f14a4e60d312df54f954e01e9bcfa0459a2229b28e106bca502`
  - `sim/tb_t510_8t8r.sv`: `5f8223641b4860b4a5362e0d6157da4886eb7eca2dc7de1213588a738a2fcc57`
  - `scripts/af_sync_multich.py`: `ef16dd16aae90bf4fcfa91c217b6065711583c7d7645c1b1e8dc6b7b9ed6fb6a`
  - `scripts/ku5p_vio_check.py`: `ac2ffc1b0eb2e4cee0db3f7ce653d919bdde92cb3be4bbe3eb2a4d65dc22910c`
  - `scripts/test_af_sync_multich.py`: `9341a9425756a40656970b4029bf69ce906ef91dc525d2a7e88a5daf2afaa66d`
- Vivado 2025.1 构建终态（均在后台运行中，预计全流程 ~2 小时）：
  - 原冻结目录 `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-02`（`PID 1311688`，未改动）：`synth_1` 0 错完成，当前处于布局 Phase 1.2/1.3。
  - 新冻结候选 `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-03`（`PID 1325579`，含 `dp_reset` 终结代次 RTL，`source_snapshot.json` 已锁定上述 `t510_r4_icd_mux8.sv` 哈希）：`synth_1` 完成并已生成 `post_synth.dcp`，当前进入 `impl_1`（Phase 1/2）。最终布局布线后时序、布线状态、DRC、总线偏斜（`report_bus_skew`）及 DAC 握手 3 条 CDC-1 明细待 `-03` 落盘 `post_route.dcp` 与 `out/*.bit` 后提取，供 Codex 独立复验后决定能否进入实板短测。
