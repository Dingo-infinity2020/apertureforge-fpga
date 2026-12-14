# A 恢复 · CH3 核查报告（三路 600 秒 + 卸载观察 60 秒 & P3 对照）

- **时间**：`2026-12-14 19:46–19:58 CST`（`UTC 11:58:00Z` 完成）
- **构建与配置**：
  - T510：`cx-t510-r4-lp-20261214-02/t510_r4.bit`（`USR_ACCESS=0xAF510005`，`VERSION=0xAF510004`，`20/0/16`，`dsp_mask=0x07`，`dac_mask=0x03`，`analog_loopback=[0, 1]`，`epoch=13`）
  - KU5P：`cx-ku5p-r5-b1-20261213-01`（`USR_ACCESS=0xAF000014`，严格地址过滤 `vio_cmd=0x0618c00`，RS-FEC ON）
- **判定**：**PASS（18/18 项检查通过）**；`DETECTOR NOT VERIFIED`；外部输入 V/I 波形：`未知`

## 1. 全链路对账（同一窗口）

| 观测点 | 预期 / 判据 | 实测结果 | 状态 |
|---|---|---|---|
| T510 TX 发包 (`0x80080020`) | 无 FIFO 溢出 | `+18,083,358` 帧，`fifo_drops = 0` | PASS |
| KU5P CMAC / RS-FEC / FCS | 零不可纠、零坏 FCS | `rsfec_corr = 0`，`rsfec_uncorr = 0`，`bad_fcs = 0`，`udp_err = 0` | PASS |
| KU5P UDP RX & Bridge IN | 与 T510 TX 一致 | `udp_rx_ok = 18,083,358`，`br_in = 18,083,358`（100% 守恒） | PASS |
| KU5P R5 监控（PCIe 活跃窗口） | 零坏帧、零缺号 | `r5_frames_b0 = 18,008,544`，`r5_bad = 0`，`r5_seq_gap_b0 = 0` | PASS |
| 主机 XDMA (`af_xdma_read`) | 达标、零超时、AIO 清零 | `rc = 0`，`good = 18,000,000`，`reached_end = 1`，`inflight_at_exit = 0`，`io_destroyed = 1`，`drain_ms = 33.61` | PASS |
| 主机逐拍校验 (`host_r5_pcie_tod_rx.py`) | 精确 `18,000,000` 帧（每路 `6,000,000`） | `18,000,000 / 18,000,000` 帧（`144.576 GB`），`599.999449 s`，`30,000.03 pps`，`bad = 0`，`seq_gaps = 0`，`complete_ts = 6,000,000`，`incomplete_ts = 0`，`mask = 0x0007`，`content = PASS` | PASS |

## 2. P1–P3 历史对照与热稳 / 卸载恢复

| 项 | 历史旧 R4 (`-06` + 旧线材) | 本次 A 恢复 (`-02` + `20/0/16` + 严格验收) |
|---|---|---|
| `CH1` 300 s | 72 W `1ch 300s`（未做逐拍严格校验） | `3,000,000 / 3,000,000` 帧，`0` 缺号/错帧，`Tmax = 37.73 °C` |
| `CH2` 300 s | 72 W `2ch 300s`（未做逐拍严格校验） | `6,000,000 / 6,000,000` 帧，`0` 缺号/错帧，`Tmax = 41.06 °C` |
| `CH3` 600 s | `17,993,763 / 18,000,000`（**少 `6,237` 帧**），`Tmax = 46.70 °C` | **`18,000,000 / 18,000,000` 帧（0 丢包）**，`Tmax = 44.35 °C`，`rsfec_corr = 0` |
| 外部 V/I 波形 | `未知` | `未知`（仅 SYSMON：`VCCINT = 0.8436–0.8478 V`） |

- **卸载观察 60 s（实测 `62.35 s`，5 点采样）**：`tx_pkts` 保持 `18,083,358` 静止、`fifo_drops = 0`、`CMAC_STAT = 0x07`，温度从 `40.76 °C` 回落至 `34.45 °C`，`VCCINT` 回稳至 `0.8484–0.8486 V`。
- **射频回环自检（`ch0`）**：`bin 0 = 67.57 dBc/Hz`、`bin 500 = 57.86 dBc/Hz`、`bin 999 = 54.10 dBc/Hz`（`DETECTOR NOT VERIFIED`）。
- **停机读回**：T510 `CTRL = 0x000D0080`（`ch_mask=0x00, tx_en=0, dac_en=0`），`CMAC_STAT = 0x07`；KU5P `am_lock = 0xF`、`block_lock = 0xFFFFF`。

## 3. 原始证据

- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch3_600s_summary.json`
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch3_600s_rx.json`
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/ch3_600s.log`
