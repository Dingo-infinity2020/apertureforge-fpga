# A 恢复 · CH1 核查报告（单路 300 秒）

- **时间**：`2026-12-14 19:25–19:30 CST`（`UTC 11:30:07Z` 完成）
- **构建与配置**：
  - T510：`cx-t510-r4-lp-20261214-02/t510_r4.bit`（`USR_ACCESS=0xAF510005`，`VERSION=0xAF510004`，`20/0/16`，`dsp_mask=0x01`，`dac_mask=0x03`，`analog_loopback=[0]`，`epoch=11`）
  - KU5P：`cx-ku5p-r5-b1-20261213-01`（`USR_ACCESS=0xAF000014`，严格地址过滤 `vio_cmd=0x0618c00`，RS-FEC ON）
- **判定**：**PASS（18/18 项检查通过）**；`DETECTOR NOT VERIFIED`；外部输入 V/I 波形：`未知`

## 1. 全链路对账（同一窗口）

| 观测点 | 预期 / 判据 | 实测结果 | 状态 |
|---|---|---|---|
| T510 TX 发包 (`0x80080020`) | 无 FIFO 溢出 | `+3,028,547` 帧，`fifo_drops = 0` | PASS |
| KU5P CMAC / RS-FEC / FCS | 零不可纠、零坏 FCS | `rsfec_corr = 0`，`rsfec_uncorr = 0`，`bad_fcs = 0`，`udp_err = 0` | PASS |
| KU5P UDP RX & Bridge IN | 与 T510 TX 一致 | `udp_rx_ok = 3,028,547`，`br_in = 3,028,547`（100% 守恒） | PASS |
| KU5P R5 监控（PCIe 活跃窗口） | 零坏帧、零缺号 | `r5_frames_b0 = 3,003,536`，`r5_bad = 0`，`r5_seq_gap_b0 = 0` | PASS |
| 主机 XDMA (`af_xdma_read`) | 达标、零超时、AIO 清零 | `rc = 0`，`good = 3,000,000`，`reached_end = 1`，`inflight_at_exit = 0`，`io_destroyed = 1`，`drain_ms = 100.80` | PASS |
| 主机逐拍校验 (`host_r5_pcie_tod_rx.py`) | 精确 `3,000,000` 帧、零错拍 | `3,000,000 / 3,000,000` 帧（`24.096 GB`），`299.999126 s`，`10,000.03 pps`，`bad = 0`，`seq_gaps = 0`，`incomplete_ts = 0`，`mask = 0x0001`，`content = PASS` | PASS |

注：`ku5p_br_drop_frames_delta_post_close = 24,881` 仅发生于 `af_xdma_read` 达标关闭设备后至 `xsdb` 停发 T510 的 ~2.5 s 窗口，活跃窗口内 `r5_seq_gap_b0 = 0` 且主机收齐 `3,000,000 / 3,000,000` 帧。

## 2. 功耗、热稳、射频自检与安全停机

- **T510 SYSMON（每 10 s 采样）**：温度 `34.36–37.73 °C`（峰值 `37.73 °C`），`VCCINT = 0.8464–0.8490 V`，全程 `CMAC_STAT = 0x07`、`VERSION = 0xAF510004` 零复位/零失锁；外部输入电压/电流波形：`未知`。
- **射频回环自检（`ch0`）**：`bin 0 = 65.42 dBc/Hz`、`bin 500 = 51.14 dBc/Hz`、`bin 999 = 54.60 dBc/Hz`（仅电子学回环，`DETECTOR NOT VERIFIED`）。
- **停机读回**：T510 `CTRL = 0x000B0080`（`ch_mask=0x00, tx_en=0, dac_en=0`），`CMAC_STAT = 0x07`；KU5P `am_lock = 0xF`、`block_lock = 0xFFFFF`。

## 3. 原始证据

- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch1_300s_summary.json`
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch1_300s_rx.json`
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch1_300s.log`
