# 物理 8T8R 正式 300 秒验收报告（2026-12-17）

- **运行标签**：`af-sync-8t8r-300s-20261217-01`（`epoch 404`）
- **候选目录**：`/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj`
- **T510 版本**：`0xAF510007`（`CAP_INFO = 0x08080001`）
- **KU5P 复核**：`usr_access = 0xaf000016`（未重烧 KU5P）
- **板端外部供电量测**：按用户确认当前无板端输入量测，暂不使用外部功率计；以 T510 SYSMON 内部温度与 `VCCINT` 作为热压观测依据。

## 1. 核心验收结果

| 维度 | 实测值 | 状态 |
|---|---|---|
| **脚本总判** | **`PASS`**（`32/32` 检查全过，`failed_checks = []`，`abort_reasons = []`） | PASS |
| **总帧数 / 时刻** | `24,000,000 / 24,000,000` 帧（`192,768,000,000` B），`3,000,000` 个完整 8 路时刻（`sample_idx 0..2999999`） | PASS |
| **坏帧 / 不完整时刻** | `frames_bad = 0`，`incomplete_timestamps = 0`，`trailing_bytes = 0` | PASS |
| **时长 / 速率 / 吞吐** | `299.999496 s`，`80000.13 pps`，`612.79 MB/s` | PASS |
| **通道与映射** | `active_rf_mask = 0x00ff`（CH0–CH7 各 `3,000,000` 帧），零缺漏、零重复、零错位、零跳变、零冻结/全零帧 | PASS |
| **8 路射频签名** | `rf_stimulus_checked = 24,000,000`，`rf_stimulus_failures = 0`（slot `100..800`，各 `3,000,000` 次全过，`min_mag = 500.00`） | PASS |
| **T510 / KU5P 守恒** | `udp_rx_ok = 24,000,000`，`bridge_in = 24,000,000`，`bridge_out = 24,000,000`，`bridge_drop = 0`，`bridge_inflight_residual = 0`，各项 diff 均为 `0` | PASS |
| **链路与误码** | `fcs_and_udp_errors = 0`，`fec_corr = 0`，`fec_uncorr = 0`，`seq_gap = 0`，`bad_frames = 0` | PASS |
| **停机与排空** | `stop_source_confirmed = True`，`stop_drain_verified = True`，`stop_dac_ctrl_zeroed = True`，`post_doctor_idle = True` | PASS |
| **SYSMON 温压** | 温度 **`36.07–68.0 °C`**，`vccint` **`0.8354–0.8472 V`**（`76` 次采样） | PASS |

## 2. 温升与轮询日志备注

- **温升观察**：相比 60 秒峰值 `60.30 °C`，300 秒末段温度升至 **`68.0 °C`**（`288–297 s` 在 `67–68 °C` 附近平台波动），停机后回落至 `63.18 °C / 0.8464 V`。
- **轮询终止记录**：`elapsed_s = 301.49 s` 存在一条 `monitor_cmd_failed:rc=-15`，系采样结束切入 `stop:normal_finish` 时主动终止后台轮询所致；随后停机回读与终态校验均 `ok = true`。

## 3. 原始证据（Codex 复核）

- `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/af-sync-8t8r-300s-20261217-01_multich_summary.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/af-sync-8t8r-300s-20261217-01_rx.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/sysmon_live.jsonl`

## 4. 下一步

- 启动独立 **8 路正式 1,800 秒** 窗口（`epoch 405`，`144,000,000` 帧 / `18,000,000` 个完整 8 路时刻，`--formal-a3`）。
