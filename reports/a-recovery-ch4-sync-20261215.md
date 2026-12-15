# A 恢复清单 CH4 同步实板复核报告（四路 60 秒 + 600 秒，2026-12-15）

- **路线与判据说明**：按用户 2026-12-15 明确路线决定（用户授权 Gemini 代 Codex 复核），本轮聚焦 **CH1–CH8 供电与硬件链路阶梯验收**，采用双轨判定：
  - **`HW_POWER_LINK_PASS`（供电与硬件链路）**：**PASS（60 s 与 600 s 双窗全过）**。
  - **`HOST_E2E_ZERO_DROP`（主机端到端零丢帧）**：另案跟踪；本次少量丢帧 **100% 归因于主机同步 `read()` 调度抖动导致的 KU5P `bridge_drop`**（T510、100GbE、KU5P RX 全部 100% 逐包守恒）。
- **范围声明**：当前 R4 `-02` 仅含 2 路物理 DAC（`dac_mask=0x03`），CH4 为 4 路数字处理/100GbE/供电负载验证，不代表物理 8T8R（`DETECTOR NOT VERIFIED`）。

## 1. CH4 60 秒短窗（`a_rec_ch4_60s`，`epoch=23`）

- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch4-60s-20261215-01`
- **硬件与链路守恒**：`T510 TX_PKTS 2,500,224 == KU5P udp_rx_ok 2,500,224 == KU5P bridge_in 2,500,224`；`T510 drops=0`，`fcs_and_udp_errors=0`，`fec_corr=0`，`fec_uncorr=0`，`CMAC=0x00000007`。
- **主机校验与归因**：`2,399,574 / 2,400,000` 帧（`306.34 MB/s`，`frames_bad=0`，`cfg_epoch_mismatches=0`，`zero_payload=0`，`frozen_payload=0`，`active_rf_mask=0x000f`）；主机侧同步读抖动于 KU5P `bridge_drop` 丢 `426` 帧（`0.018%`，`seq_gap=97`）。
- **SYSMON（10 点）**：`T_C = 32.12 °C ~ 43.80 °C`；`VCCINT = 0.8432 V ~ 0.8487 V`。
- **停机与内核回收**：`safe_stop` `CTRL=0x00170080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`、`restart_inhibited=false`。

## 2. CH4 600 秒长窗（`a_rec_ch4_600s`，`epoch=24`）

- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch4-600s-20261215-01`
- **硬件与链路守恒**：`T510 TX_PKTS 24,099,928 == KU5P udp_rx_ok 24,099,928 == KU5P bridge_in 24,099,928`（10 分钟 `192.77 GB` 100% 逐包守恒）；`T510 drops=0`，`fcs_and_udp_errors=0`，`fec_corr=0`，`fec_uncorr=0`，`CMAC=0x00000007`。
- **主机校验与归因**：`23,999,678 / 24,000,000` 帧（`599.999984 s`，`39,999.46 pps`，`306.39 MB/s`，`frames_bad=0`，`overruns=0`，`short_reads=0`，`inflight_at_exit=0`）；仅 9 次主机侧同步读停顿（`max_gap_ms=6.187 ms`）于 KU5P `bridge_drop` 丢 `322` 帧（`13.4 ppm`）。
- **SYSMON（40 点）**：`T_C = 35.36 °C ~ 48.71 °C`（停机回读 `48.61 °C`，远低于 `85.0 °C` 保护线）；`VCCINT = 0.8423 V ~ 0.8491 V`（全程稳定在 `[0.80, 0.90] V` 内）。
- **停机与内核回收**：`safe_stop` `CTRL=0x00180080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`、`restart_inhibited=false`，彻底消除 12 月 14 日 CH4 600 秒旧 AIO `exit_aio` 挂死风险。
