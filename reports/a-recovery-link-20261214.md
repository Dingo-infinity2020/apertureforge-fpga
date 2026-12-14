# A 恢复 · LINK 核查报告（20/0/16 固定均衡、A1 网卡实流 60 s 与 A2 KU5P 直连复核）

- **时间**：`2026-12-14 18:40–19:21 CST`
- **端点与位流**：
  - T510（`xczu47dr-ffve1156-2-i`）：`/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02/t510_r4.bit`（SHA-256 `d51bf9bc904518d9f179c3a33678780194a60f6cf31c8e82bd213b98a5be6cce`，`USR_ACCESS=0xAF510005`，AXI `VERSION=0xAF510004`，固定 GTY TX 均衡 `diff=20, pre=0, post=16`，RS-FEC ON）
  - 81 网卡（A1 环节）：`ens9f0np0`（ConnectX-5，`100000Mb/s Full`，`mtu 9000`，`mv_r4` `10:70:fd:1e:2a:bf` / `10.100.1.1/24`）
  - KU5P（A2 环节）：`/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit`（`USR_ACCESS=0xAF000014`，严格地址过滤已开启 `vio_cmd=0x0618c00`，RS-FEC ON，PCIe XDMA `/dev/xdma0_c2h_0`）
- **判定**：**PASS（`LINK` 全部子项通过）**；**尚未执行多路负载**（实际负载从 `CH1` 起逐级推进；探测器仍为 `DETECTOR NOT VERIFIED`）

## 1. 历史调参基线核对

- 已复核 `/home/dingjl/apertureforge/build/cx-t510-gty-tune-20261214-01/{sweep3.log,soak2.log}`：调参位流 `tx_axis_tvalid=0`，`20/0/16` 在网卡空闲短测 10 s 零误码，现已固化至 R4 `-02` 位流并完成下方实流与 KU5P 直连复核。

## 2. A1：T510 ↔ 81 网卡 `ens9f0np0` 实流 60 秒（`ch0`）

- **原始证据**：`reports/a-recovery-link-a1-nic-60s-20261214.json`
- **结果**：**`PASS`**
  - 单调时长：`60.000011 s`；实收 **`600,001 / 600,001` 帧**（`10,000.01 pps`，`4,819,208,032` B，掩码 `0x0001`，`cfg_epoch=2`）
  - `frames_bad = 0`、`seq_gaps_b0 = 0`、`complete_timestamps = 600,001`、`incomplete_timestamps = 0`、`fpga_fifo_drops_delta = 0`
  - `ens9f0np0` 物理口增量（651,627 帧 / 5.26 GB）：`rx_corrected_bits_phy = 0`、`rx_pcs_symbol_err_phy = 0`、`rx_crc_errors_phy = 0`、`rx_out_of_buffer = 0`
  - 停机读回：T510 `CTRL = 0x00020000`（`ch_mask=0x00, tx_en=0, dac_en=0`），`CMAC_STAT = 0x07`。

## 3. A2：T510 ↔ KU5P 严格地址过滤与已知序列 XDMA 贯通

- **原始证据**：`/home/dingjl/apertureforge/build/a-recovery-link-20261214-01/{a2_filter_and_seq_result.json,a2_positive_seq_5s.json}`
- **KU5P 严格过滤模式**：`vio_cmd = 0x0618c00`（`vio_filter_dis = 0`、`vio_rsfec_enable = 1`、`vio_pcie_egress_en = 1`）
- **负向测试（错误目的 `dst_ku5p=0` → Host `10.100.1.1`）**：**`PASS`**
  - T510 发包 `+34,573` 帧 → KU5P `udp_rx_ok = 0`、`br_in_frames = 0`、`r5_frames_b0 = 0`（全部拦截），`rsfec_corr = 0`、`rsfec_uncorr = 0`、`cmac_bad_fcs = 0`。
- **正向测试（正确目的 `dst_ku5p=1` → KU5P `10.100.0.6:40001`，`ch0`，`epoch=4`，5 s）**：**`PASS`**
  - 链路对账：T510 发包 `+78,483` 帧 = KU5P `udp_rx_ok +78,483` = `br_in_frames +78,483`（100% 守恒），`t510_fifo_drops = 0`、`cmac_bad_fcs = 0`、`rsfec_corr_cw_cnt = 0`、`rsfec_uncorr_cw_cnt = 0`。
  - 主机 XDMA 严格逐拍校验（`af_xdma_read` → `host_r5_pcie_tod_rx.py --stdin`）：`50,000 / 50,000` 帧（`4.999757 s`，`10,000.49 pps`），`frames_bad = 0`、`seq_gaps_b0 = 0`、`complete_timestamps = 50,000`、`incomplete_timestamps = 0`、`content = nonzero_nonfrozen PASS`；`ch0` 实测回环音 `69.14 dBc/Hz`（bin 0）。
  - 停机退出：`af_xdma_read` `reached_end=1, inflight_at_exit=0, io_destroyed=1, drain_ms=100.79`；T510 回安全空闲态 `CTRL = 0x00040080`。

## 4. A2：T510 ↔ KU5P 300 秒直连空闲长稳

- **原始证据**：`/home/dingjl/apertureforge/build/a-recovery-link-20261214-01/a2_idle_soak_300s.json`
- **结果**：**`PASS`**（实测 `330.527 s`，每 60 s 采样共 6 个点）
  - 全程 `am_lock = 0xF`、`block_lock = 0xFFFFF`、`T510 CMAC_STAT = 0x07`（零失锁）
  - `rsfec_corr_cw_cnt` 增量 = **`0`**、`rsfec_uncorr_cw_cnt` 增量 = **`0`**、`cmac_bad_fcs_cnt` 增量 = **`0`**、`udp_err_sum` 增量 = **`0`**
  - T510 空闲 SYSMON：`32.32–33.65 °C`，`VCCINT = 0.8479–0.8490 V`；外部输入电压/电流波形：`未知`。
