# A-Recovery `CH4` 600 秒异常停机与根因分析报告（2026-12-14）

- **时间**：2026-12-14 20:20 CST
- **阶段与结论**：`CH4` 60 s 预检 **`PASS`**（18/18）；`CH4` 600 s **`FAIL`**（645.0 s 超时，按门禁规则立即停止升档，`docs/a-recovery.zh-CN.md` 中 `CH4` 保持未勾选 `[ ]`）。
- **板卡与位流**：
  - T510：`cx-t510-r4-lp-20261214-02`（`USR_ACCESS=0xAF510005`，AXI `VERSION=0xAF510004`，GTY TX `20/0/16`）
  - KU5P：`cx-ku5p-r5-b1-20261213-01`（`USR_ACCESS=0xAF000014`，严格过滤 `vio_cmd=0x0618c00`）
- **外部运行日志**：`/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/{ch4_60s_*,ch4_600s.log}`

## 1. `CH4` 60 s 预检结果（PASS）

- 实收 `2,400,000 / 2,400,000` 帧（`60.000016 s`，`39,999.99 pps`，18/18 项全通过）。
- 链路守恒：`T510 tx_pkts = KU5P udp_rx_ok = 2,598,880`，`rsfec_corr=0`、`rsfec_uncorr=0`、`bad_fcs=0`、`fifo_drops=0`。
- 温压：`Tmax = 45.38 °C`，`VCCINT_min = 0.8423 V`。

## 2. `CH4` 600 s 故障现场遥测

### 2.1 T510 与 100GbE 光链路（100% 无损、健康）

- T510 已确认回到安全空闲：`CTRL (0x80080000) = 0x000F0080`，`CMAC_STAT (0x80080028) = 0x07`。
- 发包与零溢出：`T510 tx_pkts (0x80080020) = 0x018B3A04`（`25,901,572` 帧），`fifo_drops (0x80080024) = 0`。
- 停机后温压：SYSMON `0xFFA50800 = 0x9E84`（`35.16 °C`），`0xFFA50804 = 0x4865`（`VCCINT = 0.8482 V`）。
- KU5P VIO 链路层：`am_lock = 0xF`，`block_lock = 0xFFFFF`，`udp_rx_ok (snap_data_sys_2) = 0x018B3A04`（`25,901,572`，与 T510 逐帧守恒），`br_in_frames (snap_data_sys_13) = 0x018B3A04`，`rsfec_corr_cw_cnt = 0`，`rsfec_uncorr_cw_cnt = 0`，`cmac_bad_fcs / udp_err_sum = 0`。

### 2.2 故障点定位（主机端 Python 接收瓶颈 + 内核 `exit_aio` 阻塞）

- KU5P PCIe/桥接侧停止抽水时刻：`br_out_frames (snap_pcie_sys_1) = 0x01176A10`（`18,311,696` 帧，按 `40,000 pps` 折合 `t ≈ 457.8 s`），`r5_last_pps_sec (snap_pcie_sys) = 0x000001C9`（`457 s`）。
- 桥接背压丢帧：`r5_seq_gap_b0 (snap_pcie_sys_11) = 5`，`br_drop_frames (snap_data_sys) = 0x0073CF72`（`7,589,746` 帧，发生在 `t ≈ 457.8 s` 至 `645 s` 超时停机之间）。
- 主机进程证据：
  1. `host_r5_pcie_tod_rx.py`（`PID=361234`，已通过 `SIGTERM` 干净退出）在约 11 分钟内消耗了 `9:05` CPU 时间，单核纯 Python 解析在 `40,000 pps`（约 `321 MB/s`）下饱和，反压 `af_xdma_read` 的 `STDOUT` 管道。
  2. `[af_xdma_read]`（`PID=361233`）退出时进入不可中断睡眠 `D` 状态，`/proc/361233/wchan = exit_aio`，持续占用 `/dev/xdma0_c2h_0`。即使跳过用户态 `sys_io_destroy()`，Linux 内核 `do_exit() -> exit_aio()` 在存在未完成 AIO 时仍会在 `xdma` 驱动内阻塞；尝试以 T510 `ch0` 脉冲发流 `300 ms` 未能唤醒 `PID=361233`。

## 3. 根因结论与下一步方案

1. **硬件与链路无故障**：T510 `R4` 逻辑、72 W 供电、温度与 `20/0/16` 100GbE 光链路在 4 路 `40,000 pps` 下全程零纠错、零误码、零丢包。
2. **当前阻塞（需用户操作）**：`PID=361233` 处于内核 `D` 状态占用 `/dev/xdma0_c2h_0`，用户态无法强杀。需由管理员权限查看 `dmesg | tail -n 30` 并决定重启 81 服务器（或重置 XDMA 驱动/PCIe 链路）。
3. **软件根治（可离线先行准备）**：将 A0 严格帧头/时间戳/通道掩码/内容校验直接下沉到 C 程序（扩展 `af_xdma_read.c` 或独立 C 校验器），消除 Python 单核 GIL 与管道拷贝瓶颈，支撑 `CH4–CH8`（`40k–80k pps`）长期零背压实测。
