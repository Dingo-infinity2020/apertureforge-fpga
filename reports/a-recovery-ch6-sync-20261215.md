# A 恢复清单 CH6 同步实板复核报告（六路 60 秒 + 300 秒，2026-12-15）

- **用户决策与判据说明**：用户要求暂跳过 `CH5` 直接推进 `CH6`，沿用双轨判据（用户授权路线变更）：
  - **`HW_POWER_LINK_PASS`（供电与硬件链路）**：**PASS（60 s 与 300 s 双窗全过）**。
  - **`HOST_E2E_ZERO_DROP`（主机端到端零丢帧）**：另案跟踪；本次少量丢帧 **100% 归因于主机同步 `read()` 调度抖动触发 KU5P `bridge_drop`**（T510、100GbE、KU5P RX 全部 100% 逐包守恒）。
- **范围声明**：当前 R4 `-02` 仅含 2 路物理 DAC（`dac_mask=0x03`），CH6 为 6 路数字处理/100GbE/供电负载验证，不代表物理 8T8R（`DETECTOR NOT VERIFIED`）。

## 1. CH6 60 秒短窗（`a_rec_ch6_60s`，`epoch=25`）

- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch6-60s-20261215-01`
- **硬件与链路守恒**：`T510 TX_PKTS 3,749,784 == KU5P udp_rx_ok 3,749,784 == KU5P bridge_in 3,749,784`；`T510 drops=0`，`fcs_and_udp_errors=0`，`fec_corr=0`，`fec_uncorr=0`，`CMAC=0x00000007`。
- **主机校验与归因**：`3,599,526 / 3,600,000` 帧（`459.54 MB/s`，`frames_bad=0`，`cfg_epoch_mismatches=0`，`zero_payload=0`，`frozen_payload=0`，`active_rf_mask=0x003f`）；主机同步读抖动于 KU5P `bridge_drop` 丢 `474` 帧（`0.013%`，`seq_gap=7`）。
- **SYSMON（12 点）**：`T_C = 33.34 °C ~ 50.26 °C`；`VCCINT = 0.8401 V ~ 0.8481 V`。
- **停机与内核回收**：`safe_stop` `CTRL=0x00190080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`、`restart_inhibited=false`。

## 2. CH6 300 秒长窗（`a_rec_ch6_300s`，`epoch=26`）

- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch6-300s-20261215-01`
- **硬件与链路守恒**：`T510 TX_PKTS 18,148,902 == KU5P udp_rx_ok 18,148,902 == KU5P bridge_in 18,148,902`（5 分钟 `144.54 GB` 100% 逐包守恒）；`T510 drops=0`，`fcs_and_udp_errors=0`，`fec_corr=0`，`fec_uncorr=0`，`CMAC=0x00000007`。
- **主机校验与归因**：`17,995,630 / 18,000,000` 帧（`300.000067 s`，`59,985.42 pps`，`459.48 MB/s`，`frames_bad=0`，`overruns=0`，`short_reads=0`，`inflight_at_exit=0`）；主机同步读抖动于 KU5P `bridge_drop` 丢 `4,370` 帧（`0.024%`，`seq_gap=362`）。
- **SYSMON（25 点）**：`T_C = 36.60 °C ~ 55.02 °C`（停机回读 `55.02 °C`，距 `85.0 °C` 上限余量 `~30 °C`）；`VCCINT = 0.8397 V ~ 0.8478 V`（距 `0.80 V` 下限余量 `~40 mV`）。
- **停机与内核回收**：`safe_stop` `CTRL=0x001a0080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`、`restart_inhibited=false`。
