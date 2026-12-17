# 物理 8T8R 正式 1,800 秒中止分析报告（2026-12-17）

- **运行标签**：`af-sync-8t8r-1800s-20261217-01`（`epoch 405`）
- **候选目录**：`/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj`
- **T510 版本**：`0xAF510007`（`CAP_INFO = 0x08080001`）
- **KU5P 复核**：`usr_access = 0xaf000016`（未重烧 KU5P）
- **总判**：**`FAIL`**（`20/32` 检查通过；因运行约 `526 s` 时 T510 锁存 1 次 `cmac_rx_aligned` 失锁抖动告警，监督器自动安全停机）
- **板端外部供电量测**：按用户确认当前无板端输入量测，暂不使用外部功率计；以 T510 SYSMON 内部温度与 `VCCINT` 作为热压观测依据。

## 1. 故障触发与精确时间线

- **监督器中止原因**：`monitor_abort:t510_latched_fault:0x0001000d:align_lost=True:dp_rst=False:new_cnt=1:first_sidx=5220951`
- **前一次正常采样**（`elapsed_s = 521.4863`）：`drops = 0`、`align_lost_cnt = 0`、`link_fault_stat = 0x00000008`、`temp_c = 67.89 °C`、`vccint_v = 0.8356 V`
- **触发采样**（`elapsed_s = 525.9823`）：`drops = 288`、`align_lost_cnt = 1`、`align_lost_sticky = True`、`dp_rst_sticky = False`、`cmac_rx_aligned = True`（轮询时已自恢复）、`fault_first_sidx = 5220951`、`link_fault_stat = 0x0001000d`、`temp_c = 68.37 °C`、`vccint_v = 0.8355 V`
- **安全停机回读**（`t_mono_s = 641.9664`）：`ctrl_readback = 0x01950080`、`dac_ctrl_readback = 0x00000000`（已归零）、`temp_c = 64.19 °C`、`vccint_v = 0.846 V`

## 2. 端到端数据与链路对账

| 维度 | 实测值 | 说明 |
|---|---|---|
| **总帧数 / 预期** | `42,273,797 / 144,000,000` 帧（`339,543,137,504` B） | 约 `528.43 s` 中止 |
| **T510 源端丢帧** | `r3_fifo_drops = 288` 帧 | 正好 **36 个 8 路时刻**（`288 / 8 = 36`） |
| **主机验包首处异常** | `frame=41767632: timestamp_jump prev=5220953 got=5220990` | 跳过 `5220954..5220989` 共 **36 个时刻**，与 T510 精确吻合 |
| **T510 / KU5P 守恒** | `t510_tx = udp_rx_ok = bridge_in = bridge_out = 42,273,797` | **`bridge_drop = 0`**，四者严格相等 |
| **坏帧 / 链路误码** | `frames_bad = 0`、`fcs_and_udp_errors = 0`、`fec_corr = 0`、`fec_uncorr = 0`、`seq_gap = 0` | 除失锁瞬时 `288` 帧外零误码 |
| **8 路射频签名** | `rf_stimulus_checked = 42,273,797`、`rf_stimulus_failures = 0` | 全部通过（`min_mag = 500.00`） |
| **完整 / 不完整时刻** | `5,284,224 / 1`（`missing_rf_total = 3`） | 停机截断产生最后 1 个不完整时刻 |
| **SYSMON 温压** | 温度 **`36.46–69.3 °C`**，`vccint` **`0.835–0.847 V`**（`127` 次采样） | `516.99 s` 达峰值 `69.30 °C` |
| **失败检查项** | `['no_supervisor_abort', 'reader_exited_cleanly', 'verifier_exited_cleanly', 'reader_reached_end', 'verifier_status_pass', 'verifier_frames_exact', 'verifier_incomplete_ts_zero', 'source_window_verified', 'ku5p_after_ok', 'stop_drain_verified', 't510_fault_regs_ok', 'formal_a3_rf_signatures_ok']` | 共 `12` 项（均由本次中止触发） |
| **主机与停机恢复** | `safe_stop_executed = True`、`stop_dac_ctrl_zeroed = True`、`restart_inhibited = False`、`post_doctor_idle = True` | 已安全归零并恢复空闲 |

## 3. 根因判断

本次故障**不是**主机端丢包、**不是** KU5P 桥接溢出、**不是**射频签名异常，也不是数据通路复位（`dp_rst_sticky = false`）。现象是在连续运行至 ~8.7 分钟、`68–69.3 °C` 高温平台期时，T510 与 KU5P 之间发生了一次短暂的 `cmac_rx_aligned` 失锁抖动并迅速自恢复，导致 T510 侧 `r3_fifo_drops = 288`（36 个完整 8 路时刻），且其余已发出帧在 T510 → KU5P → 主机全链路严格无损。

## 4. 原始证据（Codex 复核）

- `/home/dingjl/apertureforge/build/af-sync-8t8r-1800s-20261217-01/af-sync-8t8r-1800s-20261217-01_multich_summary.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-1800s-20261217-01/af-sync-8t8r-1800s-20261217-01_rx.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-1800s-20261217-01/sysmon_live.jsonl`

## 5. 建议后续排查

1. 重点检查板卡与光模块散热/风道，确认 `68–69.3 °C` 高温平台期光模块与 FPGA 收发器温度余量；
2. 复查 100GbE 光纤跳线、光模块插接与均衡/链路稳定性；
3. 排查确认后，以新 `epoch` 重新执行 **8 路正式 1,800 秒** 窗口验收。
