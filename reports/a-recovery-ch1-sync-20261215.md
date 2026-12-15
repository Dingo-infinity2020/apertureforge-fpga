# A 恢复清单 CH1 同步实板复核报告（2026-12-15）

- **结论**：`CH1`（单路 `RF0`，1,000 点，10 kHz，300 秒连续采集）**PASS**。
- **执行工具**：`scripts/af_sync_multich.py`（基于同步读取器 `af_xdma_sync_read` + 流式校验器 `af_a0_verify`，离线回归 `5/5 PASS`：`af-sync-multich-offline-hcaclk_d`；`sync_diag_probe` `14/14 PASS`：`cx-d0-sync-probe-20261215-135630-3f1a6299`）。
- **主机环境**：81 保留供电热重启后（`boot_id=d7f12283-64c7-4f39-865c-cf180a600863`），自定义 `xdma 2025.2.0`（Build ID `e77d456b474cdb569da739dad155fd4c64eff354`，`c2h_timeout=10`），零 Linux AIO。
- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch1-300s-20261215-01`
  - 汇总：`a_rec_ch1_300s_multich_summary.json`
  - 校验：`a_rec_ch1_300s_rx.json`
  - 遥测：`a_rec_ch1_300s_reader.stderr.log`

## 实板核对指标

| 指标 | 结果 |
| --- | --- |
| 配置与窗口 | `n_ch=1`（`ch_mask=0x01`），`epoch=21`，`duration=300.0 s` |
| 有效帧数 / 目标帧数 | `3,000,000 / 3,000,000`（`24,096,000,000 B`） |
| 帧错 / 丢序 / 不完整时间戳 | `frames_bad=0`，`seq_gaps_b0=0`，`incomplete_timestamps=0`，`cfg_epoch_mismatches=0` |
| 载荷有效性 | `zero_payload_frames=0`，`frozen_payload_frames=0`，`active_rf_mask=0x0001` |
| 实测速率与吞吐 | `elapsed=299.998 s`，`rate=10,000.06 pps`，`76.60 MB/s` |
| T510 / KU5P 逐包守恒 | `T510 TX_PKTS 3,024,935 == KU5P udp_rx_ok 3,024,935 == bridge_in 3,024,935`，`bridge_out=3,000,000` |
| 100GbE 链路错误 | `fcs_and_udp_errors=0`，`fec_corr=0`，`fec_uncorr=0`，`T510 drops=0`，`CMAC=0x00000007` |
| T510 SYSMON（27 次采样） | `T_C = 31.98 °C ~ 38.08 °C`（停机回读 `36.12 °C`，上限 `85.0 °C`）；`VCCINT = 0.8461 V ~ 0.8483 V`（范围 `[0.80, 0.90] V`） |
| 停机与主机回收 | `safe_stop` `CTRL=0x00150080`（`2.50 s`），采后 `af.py doctor` `HOST_IDLE`，`refcnt=0`，`readers=[]`，`restart_inhibited=false` |

## 范围说明

- 本次实测验证单路同步读在 300 秒连续窗口下的零错帧、零丢包、热/供电稳定与主机无残留退出；下一步按 `docs/a-recovery.zh-CN.md` 推进 `CH2`（双路 300 秒）。
