# A 恢复 · CH2 核查报告（双路 300 秒）

- **时间**：`2026-12-14 19:37–19:43 CST`（`UTC 11:43:08Z` 完成）
- **构建与配置**：
  - T510：`cx-t510-r4-lp-20261214-02/t510_r4.bit`（`USR_ACCESS=0xAF510005`，`VERSION=0xAF510004`，`20/0/16`，`dsp_mask=0x03`，`dac_mask=0x03`，`analog_loopback=[0, 1]`，`epoch=12`）
  - KU5P：`cx-ku5p-r5-b1-20261213-01`（`USR_ACCESS=0xAF000014`，严格地址过滤 `vio_cmd=0x0618c00`，RS-FEC ON）
- **判定**：**PASS（18/18 项检查通过）**；`DETECTOR NOT VERIFIED`；外部输入 V/I 波形：`未知`

## 1. 全链路对账（同一窗口）

| 观测点 | 预期 / 判据 | 实测结果 | 状态 |
|---|---|---|---|
| T510 TX 发包 (`0x80080020`) | 无 FIFO 溢出 | `+6,056,100` 帧，`fifo_drops = 0` | PASS |
| KU5P CMAC / RS-FEC / FCS | 零不可纠、零坏 FCS | `rsfec_corr = 0`，`rsfec_uncorr = 0`，`bad_fcs = 0`，`udp_err = 0` | PASS |
| KU5P UDP RX & Bridge IN | 与 T510 TX 一致 | `udp_rx_ok = 6,056,100`，`br_in = 6,056,100`（100% 守恒） | PASS |
| KU5P R5 监控（PCIe 活跃窗口） | 零坏帧、零缺号 | `r5_frames_b0 = 6,006,032`，`r5_bad = 0`，`r5_seq_gap_b0 = 0` | PASS |
| 主机 XDMA (`af_xdma_read`) | 达标、零超时、AIO 清零 | `rc = 0`，`good = 6,000,000`，`reached_end = 1`，`inflight_at_exit = 0`，`io_destroyed = 1`，`drain_ms = 50.39` | PASS |
| 主机逐拍校验 (`host_r5_pcie_tod_rx.py`) | 精确 `6,000,000` 帧（每路 `3,000,000`） | `6,000,000 / 6,000,000` 帧（`48.192 GB`），`299.999632 s`，`20,000.02 pps`，`bad = 0`，`seq_gaps = 0`，`complete_ts = 3,000,000`，`incomplete_ts = 0`，`mask = 0x0003`，`content = PASS` | PASS |

## 2. 功耗、热稳、射频自检与安全停机

- **T510 SYSMON（每 10 s 采样）**：温度 `35.90–41.06 °C`（峰值 `41.06 °C`），`VCCINT = 0.8449–0.8484 V`，全程 `CMAC_STAT = 0x07`、`VERSION = 0xAF510004` 零复位/零失锁；外部输入电压/电流波形：`未知`。
- **射频回环自检（`ch0`）**：`bin 0 = 66.50 dBc/Hz`、`bin 500 = 49.00 dBc/Hz`、`bin 999 = 55.04 dBc/Hz`（仅电子学回环，`DETECTOR NOT VERIFIED`）。
- **停机读回**：T510 `CTRL = 0x000C0080`（`ch_mask=0x00, tx_en=0, dac_en=0`），`CMAC_STAT = 0x07`；KU5P `am_lock = 0xF`、`block_lock = 0xFFFFF`。

## 3. 原始证据

- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch2_300s_summary.json`
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch2_300s_rx.json`
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch2_300s.log`
