# A-Recovery `CH4` 600 秒异常停机与完整根因复盘报告（2026-12-14，含 `dmesg` 实证，供 Codex 审阅）

- **时间**：2026-12-14 20:20 CST（初始停机）/ 20:46 CST（源码与 `dmesg` 完整复盘更正）
- **阶段与结论**：`CH4` 60 s 预检 **`PASS`**（18/18）；`CH4` 600 s **`FAIL`**（645.0 s 超时，按门禁规则立即停止升档，`docs/a-recovery.zh-CN.md` 中 `CH4` 保持未勾选 `[ ]`）。
- **板卡与位流**：
  - T510：`cx-t510-r4-lp-20261214-02`（`USR_ACCESS=0xAF510005`，AXI `VERSION=0xAF510004`，GTY TX `20/0/16`）
  - KU5P：`cx-ku5p-r5-b1-20261213-01`（`USR_ACCESS=0xAF000014`，严格过滤 `vio_cmd=0x0618c00`）
- **外部原始证据路径（81 本地）**：
  - 通道运行脚本与日志：`/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/{run_ch_level.py,ch1_300s_*,ch2_300s_*,ch3_600s_*,ch4_60s_*,ch4_600s.log}`
  - 链路前置验证证据：`/home/dingjl/apertureforge/build/a-recovery-link-20261214-01/`

> **对初版（20:20）归因的明确更正**：初版将 `t ≈ 457.8 s` 停水归因于"Python 单核饱和反压 `af_xdma_read`"。经复核 `scripts/af_xdma_read.c`（第 260–283、601–608 行），`af_xdma_read` 为双线程解耦架构——主线程读 `/dev/xdma0_c2h_0` AIO 并写入 `ring_buf`（`RING_SLOTS=16384`，`131 MB`），满时仅执行**非阻塞丢弃（`ring_overruns++`）**，从不等待写 `STDOUT` 的 `writer_thread`。因此，Python 饱和不会直接反压 `/dev/xdma0_c2h_0`，也不可能造成 KU5P 停水 187 s 或 `exit_aio` 死锁。以下为经代码、计数与 `dmesg` 交叉验证后的完整根因。

---

## 1. `CH4` 60 s 预检结果（PASS，但已暴露 Python 接收端满载）

- 实收 `2,400,000 / 2,400,000` 帧（`60.000016 s`，`39,999.99 pps`，18/18 项全通过）。
- 链路守恒：`T510 tx_pkts = KU5P udp_rx_ok = 2,598,880`，`rsfec_corr=0`、`rsfec_uncorr=0`、`bad_fcs=0`、`fifo_drops=0`。
- 温压：`Tmax = 45.38 °C`，`VCCINT_min = 0.8423 V`。
- **关键预警（`ch4_60s_rx.json` vs `ch1–ch3`）**：

| 运行 | 速率 | `ring_max_occupancy`（满=2048） | `ring_backpressure_events` | `af_xdma_read max_gap_ms` | `ku5p_r5_seq_gap_b0` |
|---|---:|---:|---:|---:|---:|
| `ch1_300s` | 10k pps | `14` | `0` | `4.763 ms` | `0` |
| `ch2_300s` | 20k pps | `27` | `0` | `6.038 ms` | `0` |
| `ch3_600s` | 30k pps | `126` | `0` | `6.095 ms` | `0` |
| **`ch4_60s`** | **40k pps** | **`2047`（100% 满）** | **`14,580`** | **`6.193 ms`** | **`0`** |

---

## 2. `CH4` 600 s 故障现场完整遥测与 `dmesg` 实证

### 2.1 T510、100GbE 光链路与 PCIe 物理/事务层（100% 健康无损）

- T510 安全空闲：`CTRL (0x80080000) = 0x000F0080`，`VERSION = 0xAF510004`，`CMAC_STAT (0x80080028) = 0x07`。
- 发包与零溢出：`T510 tx_pkts (0x80080020) = 0x018B3A04`（`25,901,572` 帧），`fifo_drops (0x80080024) = 0`。
- 停机后温压：SYSMON `0xFFA50800 = 0x9E84`（`35.16 °C`），`0xFFA50804 = 0x4865`（`VCCINT = 0.8482 V`）。
- KU5P VIO 链路层：`am_lock = 0xF`，`block_lock = 0xFFFFF`，`udp_rx_ok (snap_data_sys_2) = 0x018B3A04`（`25,901,572`，逐帧守恒），`br_in_frames (snap_data_sys_13) = 0x018B3A04`，`rsfec_corr_cw_cnt = 0`，`rsfec_uncorr_cw_cnt = 0`，`cmac_bad_fcs / udp_err_sum = 0`。
- 81 内核 `dmesg`（`20821–21690 s` 全窗口）：**0 PCIe AER、0 Completion Timeout、0 Link Down、0 硬件总线报错**。

### 2.2 KU5P 桥接侧与主机进程/内核栈实证

- **KU5P 桥接停止抽水点**：
  - `br_out_frames (snap_pcie_sys_1) = 0x01176A10`（`18,311,696` 帧 = `1,144,481 × 16` 个完整 EOP 批次，`t ≈ 457.8 s`），`r5_last_pps_sec (snap_pcie_sys) = 0x000001C9`（`457 s`）。
  - `r5_seq_gap_b0 (snap_pcie_sys_11) = 5`：证明在 `t = 457.8 s` 彻底停水前，KU5P 1 MB URAM 桥接（`URAM_DEPTH=32768`，容量 `130` 帧，40k pps 下仅能缓冲 **`3.25 ms`**）已至少 5 次因下游 `xdma_c2h_tready=0` 溢出丢帧后又恢复。
  - `br_drop_frames (snap_data_sys) = 0x0073CF72`（`7,589,746` 帧）；守恒检验 `25,901,572 - 18,311,696 - 7,589,746 = 130` 帧（恰好填满 1 MB URAM，证明 `t = 457.8 s` 后 187 秒内 PCIe 输出为 0）。
- **主机进程与 XDMA 模块状态**：
  - 当前加载驱动：`/lib/modules/6.14.0-29-generic/kernel/drivers/dma/xilinx/xdma.ko.zst`（`c2h_timeout=10`, `h2c_timeout=10`, `poll_mode=0`, `interrupt_mode=0`, `enable_st_c2h_credit=0`, `desc_blen_max=268435455`）。
  - `[af_xdma_read]`（`PID=361233`）：`State: D (disk sleep)`、`Threads: 1`（`writer_thread` 已 join 退出）、`voluntary_ctxt_switches: 1142988`（与 `1,144,481` 批次几乎 1:1 对应）、`utime = 60.27 s`、`stime = 143.57 s`、`wchan = exit_aio`。事后以 T510 `ch0` 脉冲发流 `300 ms` 未能唤醒，证实 C2H 引擎/驱动侧悬挂 `kiocb` 已彻底失活。
  - `host_r5_pcie_tod_rx.py`（`PID=361234`，已 `SIGTERM` 退出）：双线程（`consumer` + `producer`）累计消耗 `9:05`（`545 s`）CPU，在 `af_xdma_read` 卡死后因 `STDOUT` 管道未关闭而阻塞于 `os.read(stdin)`，直至 `645.0 s` 超时。
- **用户实抓 `dmesg` 关键调用栈（`2026-12-14`）**：
  - 首次 `hung_task` 告警时间 `[21629.470411]`（`blocked for more than 122 seconds`，推算进入 `exit_aio` 时刻 `≈ 21507 s`，对比 `ch4_60s` 结束于 `20826 s`，精确吻合 `457.8 s + 6.5 s` 超时退出时刻）。
  - 寄存器与栈帧：`ORIG_RAX: 0x00000000000000e7`（`__x64_sys_exit_group`）、`RDI: 0x1`（`main()` 返回 `1`），调用栈：
    `__x64_sys_exit_group -> do_group_exit -> do_exit -> exit_mm -> mmput -> exit_aio -> wait_for_completion -> schedule_timeout`。

---

## 3. 四项叠加根因汇总（供 Codex 审阅）

1. **主因（XDMA 驱动/AIO 静默挂起 + 宿主抖动超 URAM 裕量）**：
   - Ubuntu 6.14 主线 `xdma.ko` 在中断模式（`poll_mode=0`）+ `QDEPTH=64` 高频连续 ST-C2H AIO（`2,500` EOP/s、`1,144,481` 次提交）下**静默遗漏/挂起了未完成 `kiocb`**（内核零报错），导致 `af_xdma_read` 触发 `IDLE_TIMEOUT_S=5s + DRAIN_TIMEOUT_S=1.5s` 退出后被 `exit_aio()` 永久锁死。
   - 同时 `ch1–ch4_60s` 的 `GAP_EVENT` 显示主机存在每 **`10.240 s`** 一次 `3.0–4.2 ms`、偶发 **`6.0–6.2 ms`** 的读间隔尖峰，在 40k pps 下已超过 KU5P 1 MB URAM `3.25 ms` 裕量（80k pps 仅 `1.625 ms`）。
2. **`scripts/af_xdma_read.c` 两个实现隐患**：
   - **队头阻塞（第 532–541 行）**：按 `next_slot` 严格顺序回收并重提交 `QDEPTH=64` 槽；单槽乱序晚归会卡住其余 63 个已完成槽的重提交，使 `inflight` 跌至 1，放大断流风险。
   - **退场逻辑误判（第 657–663 行）**：`inflight > 0` 时仅跳过用户态 `sys_io_destroy()` 无法避免 `D` 状态——Linux `do_exit()` 的 `exit_mm() -> exit_aio()` 排在 `exit_files()` 之前，既锁死 `/dev/xdma0_c2h_0`，又使 `STDOUT_FILENO` 管道永不关闭，连带令下游 `host_r5` 假死至超时。
3. **`scripts/host_r5_pcie_tod_rx.py` 在 40k pps 已 100% 饱和**：
   - `ch4_60s` 已打满 `2047 / 2048` 槽并触发 `14,580` 次背压；即使 XDMA 不挂，纯 Python 校验也无法支撑 `CH4 600s` 及 `CH5–CH8`（`50k–80k pps`），且高 CPU/锁争用会加剧主机调度抖动。
4. **编排脚本观测盲区（`run_ch_level.py` 第 238–239 行）**：
   - `p_rx.communicate()` 抛出 `TimeoutExpired` 后跳过了 `p_xdma.stderr.read()`，导致 `af_xdma_read` 已写入 stderr 管道的 `GAP_EVENT`、`ERROR: io_getevents idle timeout` 与 `STATS` 全部丢失。

---

## 4. 待 Codex 审阅的重点问题与后续动作

1. **驱动与 C2H 架构评估（核心）**：请 Codex 审阅为何在 81 上反复遇到 `xdma.ko`（6.14 主线 `intree` vs 官方 `dma_ip_drivers`、`poll_mode=0/1`、`QDEPTH`、AIO vs 同步/环形 mmap 或 `enable_st_c2h_credit`）导致 `exit_aio` 挂起，并给出最终方案。
2. **81 服务器当前状态**：`PID=361233` 仍处于 `D` 状态占用 `/dev/xdma0_c2h_0`，T510 处于安全空闲（`CTRL=0x000F0080`）；在用户重启 81 之前无法再次打开 `/dev/xdma0_c2h_0`。
3. **待批准的软件侧加固清单**：(a) C 版 A0 严格校验器；(b) `af_xdma_read.c` 解除 `next_slot` 队头阻塞及退出前关闭 `STDOUT_FILENO`；(c) `run_ch_level.py` 将 `af_xdma_read` `stderr` 实时落盘。
