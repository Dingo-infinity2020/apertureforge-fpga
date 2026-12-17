# D0 第二轮离线保护修复与全量复验报告（2026-12-15）

- **结论标签**：`OFFLINE PASS`（D0 全部 5 项离线回归清零） | `BOARD NOT RUN`（主机仍阻塞）
- **日期**：2026-12-15（UTC `2026-12-15T03:00:13Z` / 北京时间 `11:00`）
- **分支与基线**：`codex/linux-migration-20261209` @ `53c8443dc767e671d9f6222c823cbd01308ee65d`
- **责任分工**：Gemini 仅修改 `scripts/af_dma_supervisor.py`、`scripts/af_xdma_sync_read.c` 与本独立报告；未修改 `af.py`、`tools/d0/`、`tests/test_d0.py`、共享开工入口、公共交接或任何旧实验目录；未重启、未上板、未操作驱动。

---

## 1. 主机现场与门控回执（只读核查）

- **主机状态**：`boot_id = 9c0e74b8-b193-4525-9aad-bc836aedeed7`，内核 `6.14.0-29-generic`，旧进程 `PID=361233 (af_xdma_read, STAT=D, WCHAN=exit_aio)` 与 `xdma 2025.2.0`（Build ID `e77d456b474cdb569da739dad155fd4c64eff354`）`refcnt=1` 仍处于阻塞态。
- **门控检查**：`node scripts/agent-brief.mjs --before CH4` 返回 `rc=3`（阻塞：`STOP LINK CH1 CH2 CH3 D0`）；`python3 -B af.py status` 返回 `status="BLOCKED"`（`blockers` 仅剩主机 `refcnt=1` 与 `PID=361233`，软件离线项全部 `OFFLINE_PASS`）。

---

## 2. 针对 `reports/d0-guard-20261215.zh-CN.md` 5 类问题的修复清单

### 2.1 `scripts/af_dma_supervisor.py`（SHA-256 `30a50b47e4e6a39b72b70fffb09cbab8e4b4140c3be0401f09b6e326627b588f`）
1. **完整 32 位 CTRL 停机回读校验**：
   - 将 `validate_stop_readback()` 默认 `expected_ctrl_low_mask` 改为 `0xFFFF`，核对完整 32 位空闲字 `((epoch & 0xFFFF) << 16) | 0x0080`，通道使能掩码 `CTRL[15:8]` 必须为 0（拒绝 `mask_one=0x000F0180`、`mask_all=0x000FFF80`）；
   - 仅接受纯 `int`（排除 `bool`、`float` 如 `983168.5`）或严格无符号整数字符串（正则 `^(?:0[xX][0-9a-fA-F]+|[0-9]+)$`），并限定范围 `0 <= val <= 0xFFFFFFFF`（拒绝 `invalid_width=0x1000F0080`），同时原样保留 `readback` 字段。
2. **先就绪再发流（READY 门控）**：
   - 启动前截断日志并清理同名旧 `*_rx.json`，避免读入陈旧结果；
   - 启动 `p_reader` 与 `p_verifier` 后，轮询新日志中带换行符的完整 `READY mode=<rx_mode> ` 行，并确认双子进程仍存活后才调用 `start_stream_cb`；
   - 若 reader 提前退出（`reader_dead`）或在 `ready_timeout_s` 内未输出 `READY`（`reader_silent`），绝不调用 `start_stream_cb`，写入明确 `reader_exited_before_ready` / `reader_ready_timeout` 原因、回收双子进程并落盘 `FAIL` 摘要。
3. **启动、监控与停机独立计时与去重**：
   - 总墙钟 `deadline` 从函数入口起算，覆盖就绪与启动阶段；
   - `start_stream_cb` 与每次 `monitor_cb` 均在独立守护线程中以有界时限执行（`start_timeout_s`、`monitor_timeout_s`）；阻塞超时后立即触发去重后的 `invoke_safe_stop(...)`（不等待阻塞回调返回，也不进入下一轮监控），写入 `start_stream_timeout_*` / `monitor_timeout_*` 诊断并回收子进程；
   - `invoke_safe_stop()` 在 `stop_lock` 下去重，确保同一轮最多调用一次 `safe_stop_cb`。
4. **损坏 JSON 留证与正常失败返回**：
   - 读取 `*_rx.json` 时捕获解码/类型异常，不覆盖或删除原畸形文件，记录 `rx_json_error`、`rx_raw_snippet`、`abort_reasons` 与 `checks["verifier_json_valid"]=false`，完整写出 `*_summary.json` 并正常返回 `FAIL`（CLI 返回 `1`）。

### 2.2 `scripts/af_xdma_sync_read.c`（SHA-256 `7672c573259be4f25be1c8c0aa4dd4f04d4436ebc4f8c7c3bc785f2b0e76b3bf`）
5. **严格模式首块非对齐拒绝**：
   - 在 `strict_read_align=1` 时，仅当存在有效预热丢弃窗（`flush_s > 0.0 && !started && now < t_flush_end`）才计入独立统计 `flush_unaligned`；
   - 当 `flush_s == 0.0`（或已过预热窗）时，首块与中间块的非帧对齐短读均计入 `short_reads`、`bad_len` 与 `first_err=unaligned_read=...`，并以 `rc=1` 拒绝退出；单/四/八路正常严格流继续逐字节一致。

---

## 3. 全量 D0 独立隔离复验结果（`2026-12-15T02:59:46Z–03:00:13Z`）

| 命令 | 状态 | 独立运行目录 | 关键结果 |
| :--- | :--- | :--- | :--- |
| `python3 -B af.py guard-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-guard-20261215-105946-848c58fe` | **16 / 16**（`failed=[]`，`issues={}`，无外层超时与残留进程组） |
| `python3 -B af.py stop-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-stop-20261215-105953-9bb85942` | **6 / 6** |
| `python3 -B af.py replay --with-c --channels 4` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261215-105953-dc7394a0` | **24 / 24** |
| `python3 -B af.py replay --with-c --channels 8` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261215-105955-6e9afea7` | **24 / 24** |
| `python3 -B af.py dma-test` | `OFFLINE_PASS` | `/home/dingjl/apertureforge/build/cx-d0-dma-20261215-105958-d1323254` | **9 + 11 项全通过**（`aio_risks`: `c4=64`、`c7=18`、`c10=64`、`destroyed=0`） |
| `python3 -B af.py status` | `BLOCKED`（仅主机阻塞） | 汇总以上 5 个最新目录 | 全部离线项 `OFFLINE_PASS`，仅余主机 `refcnt=1` 与 `PID=361233` |

---

## 4. 受测源码 SHA-256 与剩余风险

- `scripts/af_dma_supervisor.py`：`30a50b47e4e6a39b72b70fffb09cbab8e4b4140c3be0401f09b6e326627b588f`
- `scripts/af_xdma_sync_read.c`：`7672c573259be4f25be1c8c0aa4dd4f04d4436ebc4f8c7c3bc785f2b0e76b3bf`
- `scripts/af_a0_verify.c`：`7a9c41d3c1e6df2576f841ec2fc41496ffa69b2392a8ef179011acbbc7356baf`
- `scripts/af_xdma_read.c`：`f414ee5e87d7b41503a02c95edd05624270cd7cca271556810591ab6be6f1930`
- `scripts/test_dma_rx_offline.py`：`27ed6bde548c9033cd48f063426204c9ac945d125d75fe0b040dcc310346d677`

### 剩余风险与待办
1. 本轮所有通过结果均为离线模拟/合成数据验证（`hardware_stop="NOT VERIFIED"`、`aio_release=false`），**不能证明**真实 PCIe EOP、内核 `xdma.ko` 在 `exit_aio` 下的回收能力或实板功耗/射频表现。
2. 81 主机仍被 `PID=361233 (D/exit_aio)` 持有 `xdma refcnt=1`。待 Codex 复核上述 5 个新目录与本报告后，再由用户决定维护窗口及重启后的单路同步 `read()` 实板停机诊断。
