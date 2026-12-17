# A-Recovery DMA 接收路径离线修复与验证报告（2026-12-14）

- **结论标签**：`OFFLINE PASS` | `BOARD NOT RUN`
- **日期**：2026-12-14（UTC `2026-12-14T14:17:58Z`）
- **责任分工**：Gemini 仅负责 DMA 接收路径及其离线测试与本独立报告；未修改任何 Codex 负责文件、共享开工入口或旧实验目录。
- **重要边界声明**：本次所有验证均为离线用户态/模拟测试，**不代表、也不能证明**真实内核态 `xdma.ko` 在 `exit_aio` 或真实 PCIe 硬件下的退出与恢复行为；真实硬件验证仍须在主机重启恢复并按顺序完成前置门控（`STOP`、`LINK`、`CH1`–`CH3`）后再执行。

---

## 1. 开工状态核查回执（只读采样）

采样时间：`2026-12-14T22:05:08+08:00`（81 服务器 `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`，分支 `codex/linux-migration-20261209`，`HEAD = 53c8443dc767e671d9f6222c823cbd01308ee65d`）。

| 检查项 | 实测结果 |
| :--- | :--- |
| 内核与 `boot_id` | `6.14.0-29-generic`，`boot_id = 9c0e74b8-b193-4525-9aad-bc836aedeed7` |
| 阻塞进程 | `PID=361233`，`PPID=1`，`STAT=D`，`WCHAN=exit_aio`，`COMMAND=af_xdma_read` |
| 运行中 `xdma` 模块 | `version=2025.2.0`，`srcversion=E2C680AF6D8BF5E3A2F6ACB`，`taint=OE`，`refcnt=1`，GNU Build ID `e77d456b474cdb569da739dad155fd4c64eff354` |
| `xdma` 模块参数 | `c2h_timeout=10`，`h2c_timeout=10`，`desc_blen_max=268435455`，`enable_st_c2h_credit=0`，`interrupt_mode=0`，`poll_mode=0` |
| PCIe 设备 AER | `/sys/devices/pci0000:b0/0000:b0:02.0/0000:b1:00.0/xdma/xdma0_c2h_0`，`reset_method=bus`，`TOTAL_ERR_COR=0`，`TOTAL_ERR_FATAL=0`，`TOTAL_ERR_NONFATAL=0` |
| 门控检查 | `node scripts/agent-brief.mjs --before CH4` 返回 `rc=3`（暂停 CH4，前置缺项 `STOP LINK CH1 CH2 CH3`） |

结论：81 仍处于 `PID=361233 (D/exit_aio)` 与 `xdma refcnt=1` 阻塞状态。本次全程遵守“暂不重启、暂不上板、不重跑旧 AIO、不启动 Vivado”约束，仅完成全部离线修复与离线验证。

---

## 2. 离线修复交付物清单

所有 C 源码在 `-O2 -Wall -Wextra` 下均零告警编译，二进制产物与测试证据落盘于新外部目录 `/home/dingjl/apertureforge/build/a-recovery-dma-offline-20261214-01/`。

1. **`scripts/af_a0_verify.c`（新增）**：高吞吐 C 严格 ICD v1.2 A0 校验器，完整对齐 `icd_v12_codec.py` 的帧头/载荷/通道映射/序列号连续性/时间戳跳变/缺失通道/`cfg_epoch`/全零载荷/冻结载荷判定规则，输出与既有脚本兼容的 JSON 摘要。
2. **`scripts/af_xdma_sync_read.c`（新增）**：独立单读者同步 `read()` 对照路径（零 Linux AIO 系统调用），采用 4 KB 对齐 131,072 字节块、`O_RDONLY | O_TRUNC`、无 `SA_RESTART` 的 `SIGALRM` 超时看门狗、短读/`errno`/序列号检查、1 Hz `TELEM` 结构化遥测及退出前显式 `close(STDOUT_FILENO)`。
3. **`scripts/af_xdma_read.c`（更新）**：保留严格按序科学数据输出，新增 1 Hz `TELEM` 遥测（`submitted`、`completed`、`inflight`、`oldest_req_ms`、`slot`、`gen`、`hol_blocked`、`ooo_events`、`short_reads`、`neg_reads`、`overruns`、`ring_hwm`、`last_seq`、`first_err`）、按完成时刻记录在途请求最大驻留延迟（`comp_age_ms`）、退出前显式 `close(STDOUT_FILENO)`，并扩展 `AF_TEST_MOCK_AIO` 离线故障注入模式（`normal`、`no_data`、`late_slot`、`ooo`、`short_submit`、`hang_inflight`、`hang_exit`）。
4. **`scripts/af_dma_supervisor.py`（新增）**：版本化生产级监督器，将 reader 与 verifier 的 `stderr` 直接流式落盘（避免管道满或丢日志），独立监控双子进程与有界总时限，触发安全停机时绝不阻塞等待 EOF / join / 下一帧，并在 `PASS`/`FAIL` 所有路径下保证落盘完整 JSON 摘要。
5. **`scripts/test_dma_rx_offline.py`（新增）**：独立离线测试总控，自动编译 5 个二进制并运行套件 A/B/C，结果落盘于 `/home/dingjl/apertureforge/build/a-recovery-dma-offline-20261214-01/offline_dma_test_results.json`。

---

## 3. 离线测试结果（总状态：`PASS`，20 / 20 用例通过）

证据文件：`/home/dingjl/apertureforge/build/a-recovery-dma-offline-20261214-01/offline_dma_test_results.json`

### 3.1 Suite A：C vs Python 校验一致性与 A0 反例（9 / 9 PASS）

| 用例 | 结果 | C 校验判定 | Python 校验判定 |
| :--- | :--- | :--- | :--- |
| `parity_valid_1ch` (20 frames) | PASS | `PASS` | `PASS` |
| `parity_valid_4ch` (80 frames) | PASS | `PASS` | `PASS` |
| `parity_valid_8ch` (160 frames) | PASS | `PASS` | `PASS` |
| `counter_seq_gap` | PASS | `seq_gaps={0:1,1:0}` | `seq_gaps={0: 1, 1: 0}` |
| `counter_missing_rf` | PASS | `frames_good=39!=expected=40`, `incomplete_timestamps=1(missing_rf=1)` | `timestamp_jump_errors=1`, `incomplete_timestamps=1(missing_rf_total=1)` |
| `counter_ts_jump` | PASS | `timestamp_jump_errors=1` | `timestamp_jump_errors=4` |
| `counter_cfg_epoch` | PASS | `cfg_epoch_mismatches=40` | `cfg_epoch_errors=40` |
| `counter_zero_payload` | PASS | `zero_payload_frames=1` | `all_zero_frames=1` |
| `counter_frozen_payload` | PASS | `frozen_payload_frames=9` | `frozen_payload_frames=9` |

### 3.2 Suite B：吞吐基准（PASS）

| 基准项 | 帧数 | 墙钟耗时 | 持续吞吐（pps） | 持续带宽（MB/s） | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `af_a0_verify` (C, 4ch) | 40,000 | 0.0980 s | **408,079.9 pps** | **3,125.9 MB/s** | `PASS`，超 80k pps 目标 5.1x |
| `af_a0_verify` (C, 8ch) | 80,000 | 0.1945 s | **411,340.9 pps** | **3,150.8 MB/s** | `PASS`，超 80k pps 目标 5.1x |
| `host_r5_pcie_tod_rx.py` (Python 对照, 4ch) | 40,000 | 0.7044 s | 56,785.1 pps | 435.0 MB/s | 仅作吞吐对照（全速灌流导致 `rate_out_of_tol`，`sync_and_mapping`/`content` 均 `PASS`）；C 校验器提速约 **7.2x** |

### 3.3 Suite C：监督器与 Reader 故障注入矩阵（11 / 11 PASS）

| 用例 | 结果 | 关键观测 |
| :--- | :--- | :--- |
| `sync_normal_pass` | PASS | `status=PASS`，零错误 |
| `aio_normal_pass` | PASS | `status=PASS`，零错误 |
| `sync_no_data_timeout` | PASS | `status=FAIL`，`stop_reason=upstream_timeout`，墙钟 `0.6023 s` 有界退出 |
| `aio_no_data_timeout` | PASS | `status=FAIL`，`stop_reason=upstream_timeout`，墙钟 `2.3074 s` 有界退出 |
| `aio_single_slot_late` | PASS | `status=PASS`，零丢包，`max_oldest_req_ms=60.985 ms` 准确捕获单槽延迟 |
| `aio_out_of_order` | PASS | `status=PASS`，`ooo_events=150`，严格按序输出零序列跳变 |
| `aio_short_submit` | PASS | `status=FAIL`，`stop_reason=submit_failed` 准确识别 |
| `downstream_stalled` | PASS | `status=FAIL`，`abort=["supervisor_wall_timeout_1.55s"]`，墙钟 `2.1563 s` 收尾 |
| `monitor_disconnect` | PASS | `status=FAIL`，`stop_called=["monitor_exception:xsdb_jtag_disconnected"]`，墙钟 `0.2512 s` 立即联动停机 |
| `stuck_child_no_exit` | PASS | `status=FAIL`，`sent_sigkill=true`，墙钟 `2.5074 s` 有界强杀收尾 |
| `sync_unaligned_short_read` | PASS | `status=FAIL`，`short_reads=1` 准确捕获并拒绝静默忽略 |

---

## 4. XDMA 2025.2.0 驱动源码静态审计结论

审计对象：`/home/dingjl/apertureforge/build/xdma-driver-20261210/dma_ip_drivers/XDMA/linux-kernel/xdma/`（commit `a918c5196a09f95756af244a607d543d9dce5bfb`）。

以下均为**已核实的静态源码缺陷路径**，而非对历史 CH4 600s 现场触发分支的运行时定论（该次现场缺少 reader stderr 与完整内核日志，无法倒推唯一分支）：

1. **`cdev_sgdma.c:574–583`（`cdev_aio_read`）**：调用 `rv = xdma_xfer_submit_nowait(...)` 后**丢弃返回值 `rv`**，无条件向内核返回 `-EIOCBQUEUED`。
2. **`libxdma.c:3824–3997`（`xdma_xfer_submit_nowait`）**：
   - 形参 `timeout_ms`（第 3826 行）在函数体内**从未被使用**，异步路径不具备超时保障；
   - 仅 `transfer_init()` 失败（第 3942 行）会调用 `cb->io_done((unsigned long)cb, -EBUSY)`；其余错误路径（含第 3838–3908 行 `!req` 返回 `-ENOMEM`，以及第 3969 行 `transfer_queue()` 失败跳转 `unmap_sgl`）直接返回 `rv` 而**不触发 `cb->io_done`**。与 `cdev_aio_read` 无条件返回 `-EIOCBQUEUED` 叠加后，会永久遗弃 `kiocb`，进程退出时在 `exit_aio()` 永久处于不可中断睡眠（`D` 态）。
3. **`cdev_sgdma.c:52–110`（`async_io_handler`）**：第 75 行使用 `spin_trylock(&caio->lock)`；若未拿到锁，仅打印 `caio lock not acquired` 并跳过 `cmpl_cnt++` 与 `ki_complete`。
4. **`cdev_sgdma.c:434–438`（`char_sgdma_read`）**：同步 `.read` 走 `char_sgdma_read_write(..., 0)` -> `xdma_xfer_submit`，与 `.read_iter` 异步路径完全分离，这为重启后的同步 `read()` 对照实验提供了明确架构依据。

---

## 5. 变更范围与分工合规核对

- **仅改动以下 Gemini 负责文件**：
  - `scripts/af_a0_verify.c`（新增）
  - `scripts/af_xdma_sync_read.c`（新增）
  - `scripts/af_xdma_read.c`（更新）
  - `scripts/af_dma_supervisor.py`（新增）
  - `scripts/test_dma_rx_offline.py`（新增）
  - `reports/a-recovery-dma-offline-20261214.md`（本报告，新增）
- **未触碰范围确认**：未修改 `af.py`、`tools/d0/`、`tests/test_d0.py`、D0 文档、共享开工入口（`HANDOFF.zh-CN.md`、`AGENTS.md`、`GEMINI.md`、`docs/a-recovery.zh-CN.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`）或旧实验目录 `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/`。

---

## 6. D0 复核问题修复与全量离线复验（2026-12-14 22:31 CST）

针对 Codex 在 `reports/d0-offline-20261214.zh-CN.md` 与 `docs/d0.zh-CN.md` 中指出的两类误判与启动异常收尾缺口，已完成以下修复并经 `af.py` 独立隔离目录复验通过：

### 6.1 修复内容
1. **`scripts/af_dma_supervisor.py`**（SHA-256 `8a281a5e7b546b9e0c0d1340eb3b0dca3cbff6205800117728f61d27a92303aa`）：
   - 新增 `validate_stop_readback()`：严格校验 `ctrl_readback` 字典结构、十六进制/整数解析、高 16 位 `cfg_epoch` 与低 16 位空闲位掩码（默认 `0x0080`/`0x00FF`），空值、格式错误、代次不匹配或错误状态（如 `0x000F00FF`、`{}`）均判 `ok=false` 并保留原 `readback`；
   - `invoke_safe_stop()` 使用独立子线程与有界超时（`stop_cb_timeout_s=3.0`）执行停机回调，防止持锁卡死主线程；`offline_noop` 仅限非 `/dev/` 离线模式，实板设备节点缺少 `safe_stop_cb` 或 `monitor_cb` 时在启动子进程前即拒绝运行；
   - 将 `p_reader`、`p_verifier` 启动与 `start_stream_cb()` 全部纳入 `try ... finally`：第二个进程启动失败时关闭管道并回收已启动的 `p_reader`；`start_stream_cb()` 抛错时立即触发 `invoke_safe_stop("start_stream_error")` 并回收双子进程，所有异常路径均落盘完整 `*_summary.json`。
2. **`scripts/af_a0_verify.c`**（SHA-256 `57724fa5525207fe5c67639a2f74bc90c469f64ed5abe72d40378d8e85616055`）：
   - 默认单板 A 模式（`single_board_a`）严格限定 `stream_id == 0`，对任何非零流号递增 `unexpected_stream_errors` 并记录 `first_anomaly` 与 `failure_reasons`，不再放行 `stream=1` 伪单板流；
   - 新增 `--dual-board` 参数保留双板协议（`stream=0` 对应 `RF 0..7`，`stream=1` 对应 `RF 8..15`），越界记入 `board_rf_mapping_errors`。

### 6.2 D0 独立隔离复验结果（`2026-12-14T14:31:32Z–14:31:59Z`）

| D0 命令 | 状态 | 独立运行目录 | 关键结果 |
| :--- | :--- | :--- | :--- |
| `python3 -B af.py stop-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-stop-20261214-223132-870bc99c` | **6 / 6**（`valid_ctrl`、`wrong_ctrl`、`missing_ctrl`、`stop_error`、`start_error`、`second_spawn_error` 全部符合预期） |
| `python3 -B af.py replay --with-c --channels 4` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261214-223132-3d75d56a` | **24 / 24**（`foreign_board/c` 等全部 12 项 C/Python 一致通过） |
| `python3 -B af.py replay --with-c --channels 8` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261214-223134-a2f3a26a` | **24 / 24**（8 路 C/Python 一致通过） |
| `python3 -B af.py dma-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-dma-20261214-223143-3a44a3c6` | **9 + 11 项全部通过**（`aio_risks` 显式保留：`c4=64`、`c7=18`、`c10=64`、`destroyed=0`） |
| `python3 -B af.py status` | `BLOCKED`（仅主机阻塞） | 汇总以上 4 个最新目录 | 全部离线项 `OFFLINE_PASS`，仅剩主机内核阻塞 `PID=361233 (D/exit_aio)` 与 `xdma refcnt=1`；`hardware_stop="NOT VERIFIED"`，`aio_release=false` |
| `node scripts/agent-brief.mjs --before CH4` | `rc=3` | — | 按预期拦截 CH4，前置缺项 `STOP LINK CH1 CH2 CH3 D0` |

### 6.3 剩余实板前提（待 Codex 审阅与用户维护窗口授权）
- 全部离线修复与 D0 离线复验已清零；
- 81 主机仍处于 `PID=361233 (D/exit_aio)` 与 `xdma refcnt=1` 状态，需由用户批准维护窗口并受控重启后，方可先做单路同步 `read()` 实板停机诊断，再按 `STOP -> LINK -> CH1..CH8` 顺序推进。

---

## 7. 复测发现的 EOF 提前退出竞态修复与最终隔离复验（2026-12-15 10:40 CST）

### 7.1 新发现与修复
- **复测暴露问题**：在 `cx-d0-replay-20261215-103857-7ec57244` 的 `time_jump/c` 中，`af_a0_verify.c` 原先在 `(frames_good + frames_bad) >= target_frames` 时提前 `break` 退出（`rc=1`），未读至 `stdin` EOF：
  1. 若上游在 `target_frames` 后仍有额外帧或残余字节会被静默截断；
  2. 在管道模式中，C 校验器先于上游 `vectors.py` 关闭标准输出即退出 `rc=1`，导致 `tools/d0/supervisor.py` 立即向尚未完成收尾的 `reader` 发送 `SIGTERM`（`rc=-15`）。
- **修复**：移除 `scripts/af_a0_verify.c` 中的提前 `break`，与 `tools/d0/reference.py` 一致改为排空至 `read() == 0`（EOF）后再统一汇总判定。更新后 `scripts/af_a0_verify.c` SHA-256 为 `7a9c41d3c1e6df2576f841ec2fc41496ffa69b2392a8ef179011acbbc7356baf`。

### 7.2 最终 D0 独立隔离验收目录与结果（`2026-12-15T02:39:59Z–02:40:20Z`）

| 命令 | 状态 | 新实验目录 | 关键结果 |
| :--- | :--- | :--- | :--- |
| `python3 -B af.py stop-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-stop-20261215-103959-34db2a4d` | **6 / 6** |
| `python3 -B af.py replay --with-c --channels 4` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261215-104000-36c10154` | **24 / 24** |
| `python3 -B af.py replay --with-c --channels 8` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261215-104002-e18a093a` | **24 / 24** |
| `python3 -B af.py dma-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-dma-20261215-104005-e214ce94` | **9 + 11 项全部通过**（`aio_risks`：`c4=64`、`c7=18`、`c10=64`、`destroyed=0`） |
| `python3 -B af.py status` | `BLOCKED`（仅主机内核阻塞） | 汇总上述 4 个最新目录 | 离线项全 `OFFLINE_PASS`，仅剩 `refcnt=1` 与 `PID=361233 (D/exit_aio)`；`hardware_stop="NOT VERIFIED"`、`aio_release=false` |

### 7.3 Gemini 负责文件最终 SHA-256
- `scripts/af_dma_supervisor.py`：`8a281a5e7b546b9e0c0d1340eb3b0dca3cbff6205800117728f61d27a92303aa`
- `scripts/af_a0_verify.c`：`7a9c41d3c1e6df2576f841ec2fc41496ffa69b2392a8ef179011acbbc7356baf`
- `scripts/af_xdma_read.c`：`f414ee5e87d7b41503a02c95edd05624270cd7cca271556810591ab6be6f1930`
- `scripts/af_xdma_sync_read.c`：`e1c175e479750bcfd004f9009d2990933ff1c33dd8f6cba977613c1c6fe34148`
- `scripts/test_dma_rx_offline.py`：`27ed6bde548c9033cd48f063426204c9ac945d125d75fe0b040dcc310346d677`
