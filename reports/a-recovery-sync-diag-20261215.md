# ApertureForge 单路同步读取诊断入口（Round 5 离线收尾与复验报告）

- **日期**：2026-12-15
- **工作区**：`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`（分支 `codex/linux-migration-20261209`，`HEAD=53c8443dc767e671d9f6222c823cbd01308ee65d`）
- **依据规范**：`GEMINI.md`（`AF-20261215.4`）、`HANDOFF.zh-CN.md`（`2026-12-15 12:12`）、`docs/a-sync-diag-cleanup-gemini.zh-CN.md`、`reports/d0-sync-field-review-20261215.zh-CN.md`
- **当前验收结论**：
  - **离线状态**：`OFFLINE PASS`（Codex 独立探针 `sync_diag_probe` **14/14**、单路自测 `test_af_sync_diag.py` **26/26**、D0 守卫回归 `guard-test` **19/19**、`stop-test` **6/6**、`replay` 4路/8路 **24/24**、`dma-test` **PASS**）
  - **实板状态**：`BOARD NOT RUN`（严格保留 81 当前内核现场，未重启、未操作驱动、未访问 `/dev/xdma*`、未上板发流）

---

## 1. 本轮修改文件与源码 SHA-256 冻结清单

本轮严格在授权边界内仅修改了 `scripts/af_sync_diag.py`、`scripts/test_af_sync_diag.py` 与本报告 `reports/a-recovery-sync-diag-20261215.md`；未改动 `af.py`、`tools/d0/*`、`tests/test_d0.py`、公共文档或任何历史实验目录。

| 文件 | 角色 | SHA-256 |
| --- | --- | --- |
| `scripts/af_dma_supervisor.py` | DMA 监督器（与 Round 4 一致，未变更） | `3e3aa9f2ba012d73fae920db538fae5d1272de43303689e6b255d31edd4e9f13` |
| `scripts/af_sync_diag.py` | 单路同步读取正式诊断入口（本轮修复） | `77e6ed8313b6bd0c99468f9f84367e9dd6a46cd1826ec6a79e2e7dc061bdbbf3` |
| `scripts/test_af_sync_diag.py` | 单路同步诊断离线自测套件（26 用例） | `3dbde9858104d16158d71f56677d0dd1f859a7a7bc77925083ea9991ebb6e5d8` |
| `scripts/af_xdma_sync_read.c` | 同步单路 C 读取器（未变更） | `7672c573259be4f25be1c8c0aa4dd4f04d4436ebc4f8c7c3bc785f2b0e76b3bf` |
| `scripts/af_a0_verify.c` | A0 单板/多板校验器（未变更） | `7a9c41d3c1e6df2576f841ec2fc41496ffa69b2392a8ef179011acbbc7356baf` |
| `scripts/af_xdma_read.c` | 旧 AIO 读取器（仅作基线对比，未启用） | `f414ee5e87d7b41503a02c95edd05624270cd7cca271556810591ab6be6f1930` |

---

## 2. 本轮核心修复摘要（对应 4 项任务）

1. **修复准备失败后的收尾与活跃基线拦截（`scripts/af_sync_diag.py`）**
   - **初始活跃 CTRL 零写入拦截**：新增 `CTRL_ACTIVE_BITS_MASK = 0xFF1F` 校验。`LiveBoardAdapter._validate_regs_health(..., require_idle=True)` 与 `MockBoardAdapter.read_baseline()` 在基线阶段若发现初始 `CTRL` 显示板卡正在发流（例如 `0x000f0189`），立即拒绝启动，保证发流与配表寄存器写入计数严格为 `0`。
   - **准备阶段有界收尾（`_run_bounded_cleanup_stop`）**：若已打开 RF0 时钟（`0x{epoch}0180`）或开始写入 1,000 音 DDC 表（`modified=True`），后续发生配表中途失败、同步 reader/verifier 启动失败、或 `READY` 校验不合格（`strict_align` 缺失/为 `0`/错误 token 或 `mode != sync`）时，统一执行有界停机收尾（写 `0x{epoch}0080` 并做完整 32 位 `CTRL` 回读）：
     - 若完整 `CTRL` 回读确认为空闲 `0x{epoch}0080`：本次采集仍判为 `FAIL`，但**不写入设备故障锁**，允许后续显式重开；
     - 若停机命令失败、超时或回读无法确认空闲：持久化**同一物理设备的故障锁**，拦截后续重开。
   - **复用已验证的 R4 低功耗启动序列**：移除配表后未经实板验证的 `0x0191` 复位脉冲。标准启动序列固定为：`0x{epoch}0090`（全局复位）→ `0x{epoch}0080`（空闲）→ `0x{epoch}0180`（RF0 时钟使能）→ 写入 1,000 音 DDC 表（`0x80080010` / `0x80080014`）→ 等待 `READY mode=sync strict_align=1` → 直接写入 `0x{epoch}0189` 启动发流 → 正常/异常停机写 `0x{epoch}0080` 并完成完整 32 位回读。

2. **对齐默认停机时限与进程组有界回收（`scripts/af_sync_diag.py`）**
   - **内外超时对齐**：将 `stop_cb_timeout_s`、`start_timeout_s`、`monitor_timeout_s` 默认值设为 `None`，运行时依据适配器自身命令超时与优雅退出宽限自动推导，保证外层监督器超时严格大于内层命令超时 + 宽限 + 回收时间：
     - `LiveBoardAdapter` 默认 `stop_timeout_s=3.0s, grace_s=0.5s` → 外层 `stop_cb_timeout_s = 5.0s`；
     - `start_timeout_s = ad_cmd_t + ad_grace_t + 1.5`（默认 `6.0s`）；
     - `monitor_timeout_s = ad_mon_t + ad_grace_t + 1.0`（默认 `3.5s`）。
   - **慢停机与真超时行为验证**：使用现场入口默认配置复测：
     - 模拟停机耗时 `0.65s` 但能正常完成时，等待完整 `CTRL` 回读及命令进程退出后报告 `PASS`；
     - 真正超时时，报告停机未确认、持久化物理设备故障锁、通过进程组强杀并完成有界回收，且入口返回后确认**零迟到写入**、**零残留进程组**。
   - **物理设备级锁绑定**：当目标设备为实板/字符设备路径（如 `/dev/*` 或实时适配器）时，互斥锁与故障锁强制绑定至规范化物理设备状态目录 `derive_device_state_dir(dev_path, t510_serial)`，更换 `--out-dir`、更换 `--state-dir` 或另起 OS 进程均无法绕过设备锁。

3. **宿主机预检只读辅助与完整离线自测扩展**
   - 在 `scripts/af_sync_diag.py` 中新增只读辅助函数 `read_host_xdma_preflight()`，用于重启后只读核对 `boot_id`、XDMA 模块版本/Build ID、C2H 节点、`refcnt` 与残留读取进程（离线阶段不触发任何驱动操作）。
   - `scripts/test_af_sync_diag.py` 扩展至 **26 项用例**（更新用例 15 核对默认超时与 R4 序列 `["0x000f0090", "0x000f0080", "0x000f0180", "0x000f0189", "0x000f0080"]`；新增用例 23–26 覆盖初始活跃基线零写入、准备失败有界收尾与显式重开、默认配置 `0.65s` 慢停机通过、以及停机真超时回收 + 跨目录/跨进程设备锁生效）。

---

## 3. 冻结离线验收结果（全部为本轮新建目录）

| 验收项 | 命令 | 结果 | 退出码 | 冻结实验目录 / 关键证据 |
| --- | --- | --- | --- | --- |
| Codex 独立探针 | `python3 -B -m tools.d0.sync_diag_probe` | **14 / 14 `OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-121825-0d2770fa` |
| 单路同步自测 | `python3 -B scripts/test_af_sync_diag.py` | **26 / 26 `OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/af-sync-diag-offline-20261215-121803`（含 `source_snapshot/` 与 `summary.json`） |
| D0 守卫回归 | `python3 -B af.py guard-test` | **19 / 19 `OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/cx-d0-guard-20261215-121832-74a41e00`（`failed=[]`, `issues={}`） |
| 停机模拟回归 | `python3 -B af.py stop-test` | **6 / 6 `OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/cx-d0-stop-20261215-121840-209a31bd` |
| 4 路回放回归 | `python3 -B af.py replay --with-c --channels 4` | **24 / 24 `OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261215-121840-93491131` |
| 8 路回放回归 | `python3 -B af.py replay --with-c --channels 8` | **24 / 24 `OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/cx-d0-replay-20261215-121843-fdb6868e` |
| DMA 离线矩阵 | `python3 -B af.py dma-test` | **`OFFLINE_PASS`** | `0` | `/home/dingjl/apertureforge/build/cx-d0-dma-20261215-121846-d0b86000`（`report_sha256=369ad34a...`，3 项旧 AIO 风险不变） |
| D0 全局状态 | `python3 -B af.py status` | `BLOCKED`（宿主机保留现场） | `3` | `boot_id=9c0e74b8-b193-4525-9aad-bc836aedeed7`, `refcnt=1`, `PID=361233 (D / exit_aio)`, `aio_release=false` |

### `tools.d0.sync_diag_probe` 14/14 逐项结果

全部 14 项均为 `passed=true, rc=0, timeout=false, leftover_process_group=false`：
- `normal_rf0`、`strict_zero`、`strict_missing`、`strict_wrong_token`、`wrong_mode`
- `wrong_stop_blocks_reopen`、`cancel_before_wake`、`start_ack_failed`、`stop_with_busy_writer`
- `prep_reader_failed`、`prep_partial_table`、`prep_active_baseline`、`stop_slow_ack`、`stop_command_timeout`

---

## 4. 重启后上板前预检清单（Post-Reboot Preflight Checklist）

在 81 完成人工核准后的重启并准备进行首次单路同步实板诊断前，必须按顺序逐项完成以下只读预检；任何一项不满足则立即中止上板，禁止写发流寄存器。

### 4.1 81 宿主机内核、XDMA Build ID、C2H 节点与引用计数
1. **核对重启生效与无残留 `D` 态进程**：
   - `cat /proc/sys/kernel/random/boot_id` 必须**不同于**旧故障现场 `9c0e74b8-b193-4525-9aad-bc836aedeed7`。
   - `ps -eo pid,stat,wchan:24,comm | grep -E 'af_xdma|xdma'` 必须为空（确认旧 `PID 361233 D / exit_aio` 已彻底消失）。
2. **核对 XDMA 驱动身份与参数**：
   - `modinfo xdma` / `/sys/module/xdma/*` 核对：
     - `version = 2025.2.0`
     - `srcversion = E2C680AF6D8BF5E3A2F6ACB`
     - `build_id = e77d456b474cdb569da739dad155fd4c64eff354`（对应内核 `6.14.0-29-generic`）
     - `initstate = live`
     - `refcnt = 0`（`/sys/module/xdma/refcnt` 必须为 `0`）
     - 关键参数：`poll_mode = 0`、`enable_st_c2h_credit = 0`、`c2h_timeout = 10`
3. **核对 PCIe 端点与 C2H 字符设备节点**：
   - 端点 `0000:b1:00.0`，`vendor = 0x10ee`，`device = 0x9038`。
   - `/dev/xdma0_c2h_0` 主次设备号为 `238:36`（以重启后动态分配与 `sysfs` 一致为准，且权限可被当前用户读取）。
   - 执行 `python3 -B af.py status`，确认 `host.status` 解除 `BLOCKED`（`refcnt=0` 且无残留 reader）。

### 4.2 两块板卡（T510 与 KU5P）固件与链路核对
1. **T510（前端 RFSoC 采样与 DDC 板）**：
   - 核对板卡序列号 `t510_serial` 与目标物理设备匹配，确认 `derive_device_state_dir()` 下无残留设备故障锁。
   - 只读读取核心状态寄存器：
     - `BUILD_ID = 0xAF510004`
     - `RFCLK` 锁定在 `384 MHz`
     - 100G CMAC 链路状态寄存器 `== 0x07`（RX/TX aligned & up）
     - 初始 `CTRL` 寄存器满足 `(CTRL & 0xFF1F) == 0`（严禁在发流中直接进入诊断流程；若非空闲则零写入中止）。
2. **KU5P（100G → PCIe XDMA 桥接板）**：
   - 只读核对 `USR_ACCESS` / 固件版本与预期实板镜像一致。
   - 核对 100G CMAC 链路锁定（与 T510 对端连通）及 PCIe Gen3 x8 链路协商正常（无降速/重训练风暴）。

### 4.3 KU5P 过滤规则与桥接计数核对
- 读取并记录 KU5P 过滤规则寄存器（确认放行单路 RF0 `stream_id=0`、UDP/以太网帧过滤目标与单板 R4 契约一致）。
- 读取并归零（或冻结基线值）KU5P 桥接计数器：
  - CMAC RX 帧数 / 字节数 / CRC 错误数
  - 过滤器命中计数与丢弃计数
  - AXI-Stream → XDMA C2H 入口/出口帧计数与背压/溢出计数
- 要求采集前错误/溢出计数无持续增长；采集结束后再次读取并与 `af_a0_verify` 统计的帧数（10 kHz × 时长，每帧 `8,032 B`）交叉核对。

### 4.4 RF0 DAC 波形、DDC 1,000 音配表与 R4 已验证启动时序
1. **RF0 DAC 波形核对**：
   - 确认 RF0 DAC BRAM 波形已加载且幅度/激励参数处于安全量程，环回或前端输入通道连接无误；同步开启板卡电源/电流遥测监控。
2. **DDC 1,000 音配表与单路固定契约**：
   - 固定参数：单路 RF0（`stream_id=0`）、`1,000` 点、`10 kHz` 帧率、每帧 `8,032 B`，严格使用同步读取器 `af_xdma_sync_read` + `af_a0_verify`。
   - 必须完整写入 1,000 音 DDC 频率/相位表（`0x80080010` / `0x80080014`）并确认命令返回码为 `0`。
3. **严格复用已验证的 R4 低功耗启动/停机顺序**：
   - **禁止**插入未经实板验证的配表后 `0x0191` 复位脉冲。
   - 完整实板控制字序列（高 16 位为本轮 `epoch`）：
     1. 只读基线检查：确认 `CTRL & 0xFF1F == 0`；
     2. 写 `0x{epoch}0090`（全局复位）→ 写 `0x{epoch}0080`（释放复位、空闲态）；
     3. 写 `0x{epoch}0180`（使能 RF0 时钟）；
     4. 写入 RF0 1,000 音 DDC 表；
     5. 拉起 `af_xdma_sync_read` 与 `af_a0_verify`，等待两者存活且 `READY` 明确包含 `mode=sync` 与 `strict_align=1`；
     6. 写 `0x{epoch}0189` 启动 RF0 发流；
     7. 运行期间仅做只读监控；结束或任何异常触发有界停机：写 `0x{epoch}0080` 并做完整 32 位 `CTRL` 回读确认等于 `0x{epoch}0080`，随后回收全部控制与数据子进程。
   - 若未来需要变更时钟或复位顺序，必须先在独立短时实板测试中补充时钟锁定与复位脉冲验证，不得直接带入正式长采。

---

## 5. 剩余风险与限制

1. **实板未验证（`BOARD NOT RUN`）**：本轮全部 7 组验收均在离线/替身进程下完成；真实 `xdma 2025.2.0` 驱动在同步 `read()` 路径下的高吞吐稳定性、真实 T510/KU5P 寄存器延迟以及真实硬件停机回读，需在 81 经人工核准重启并通过第 4 节预检后首次实板验证。
2. **81 当前仍存在内核卡死进程**：`PID 361233`（旧 `af_xdma_read`）仍处于 `D / exit_aio`，`xdma refcnt=1`，在人工安排重启前不可执行任何 `/dev/xdma*` 实板操作。
3. **旧 AIO 路径维持冻结**：`af.py dma-test` 确认旧 AIO 的 3 项未销毁风险仍存在，正式单路诊断入口已彻底禁用 AIO 路径。

---

## 6. Codex 独立复验建议命令（离线）

```bash
cd /home/dingjl/apertureforge/workspaces/codex-linux-20261209-01
python3 -B -m tools.d0.sync_diag_probe
python3 -B scripts/test_af_sync_diag.py
python3 -B af.py guard-test
python3 -B af.py stop-test
python3 -B af.py replay --with-c --channels 4
python3 -B af.py replay --with-c --channels 8
python3 -B af.py dma-test
python3 -B af.py status
```

---

## 7. 2026-12-15 维护窗口：热重启后首次单路同步实板复测与自审记录

在用户批准并完成 81 保留供电热重启、人工加载自定义 `xdma.ko` 后，基于冻结二进制 `/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf`（`af_xdma_sync_read`、`af_a0_verify`，未改动仓库内 `scripts/af_sync_diag.py` 源码及 `LIVE_ADAPTER_REVIEWED = False` 门闩）完成了宿主机复核、两板只读预检、5 秒 RF0 单路同步短测及连续重开验证。

### 7.1 重启后宿主机与两板预检结果（全绿）

- **预检证据目录**：`/home/dingjl/apertureforge/build/cx-rf0-recovery-0a6vzf`
- **宿主机（`host_post_insmod.json`）**：`af.py doctor --after-boot` 返回 `0`（`HOST_IDLE`，`blockers=[]`）：
  - `boot_id` 由 `9c0e74b8-b193-4525-9aad-bc836aedeed7` 切换为 `d7f12283-64c7-4f39-865c-cf180a600863`
  - 旧 `PID 361233 (D / exit_aio)` 消失，`readers=[]`，`refcnt=0`
  - PCIe `0000:b1:00.0`（`10ee:9038`），`/dev/xdma0_c2h_0`（`238:36`，`crw-rw-rw-`）
  - `xdma 2025.2.0`、`srcversion=E2C680AF6D8BF5E3A2F6ACB`、`build_id=e77d456b474cdb569da739dad155fd4c64eff354`、`poll_mode=0`、`enable_st_c2h_credit=0`、`c2h_timeout=10`
- **T510 只读基线**：`CTRL=0x000F0080`（空闲）、`VERSION=0xAF510004`、`RFCLK=38,400,166`（384 MHz 锁定）、`CMAC=0x00000007`、`FIFO_DROPS=0`、DAC0/DAC1 14 个抽样字与 `$a/rf-dac{0,1}.hex` **0 错匹配**。
- **KU5P 只读基线**：`USR_ACCESS=0xaf000014`、`vio_cmd=0618c00`、`status_word=7c83143f/7c8315cf`（4 lane 对齐），连续两次只读计数无异常增长。

### 7.2 实板单路同步采集与重开复测矩阵（共 4 次开/关）

所有实板运行均使用 `LiveBoardAdapter(cmd_timeout_s=45.0, stop_timeout_s=12.0, monitor_timeout_s=8.0, grace_s=0.5)`（因实测 81 上单次真实 `xsdb` 耗时约 `2.2–2.5 s`），固定 RF0、1,000 点、10 kHz、8,032 B/帧、同步 reader + C verifier。

| 轮次 | 场景与配置 | 前置 KU5P `dp_reset_pulse` | 结论 | 有效帧 / 预期帧 | 错帧 / 缺口 / Epoch 失配 | 停机回读与耗时 | 采后 `doctor` | 原始证据目录 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Run 1 | 首次 5s 短测（`epoch=16`） | 否（热重启后首次） | **PASS** | `50,000 / 50,000`（`4.998 s`, `76.62 MB/s`） | `0 / 0 / 0` | `0x00100080`（`2.53 s`） | `HOST_IDLE`, `refcnt=0` | `/home/dingjl/apertureforge/build/cx-rf0-live-5s-20261215-01` |
| Run 2 | 直接重开 2s（`epoch=17`） | **否（未排空）** | **FAIL（预期诊断发现）** | `15,395 / 20,000` | `0 / 1 / 130`（`frame=0: cfg_epoch_mismatch`, `seq_gap_exp=50130_got=0`） | `0x00110080`（`2.20 s`） | `HOST_IDLE`, `refcnt=0` | `/home/dingjl/apertureforge/build/cx-rf0-live-reopen-2s-20261215-02` |
| Run 3 | 复位后重开 5s（`epoch=18`） | **是（`set 0618c00 1`）** | **PASS** | `50,000 / 50,000`（`4.998 s`, `76.63 MB/s`） | `0 / 0 / 0` | `0x00120080`（`2.52 s`） | `HOST_IDLE`, `refcnt=0` | `/home/dingjl/apertureforge/build/cx-rf0-live-reopen-5s-20261215-03` |
| Run 4 | 背靠背二次重开 5s（`epoch=19`） | **是（`set 0618c00 1`）** | **PASS** | `50,000 / 50,000`（`4.998 s`, `76.62 MB/s`） | `0 / 0 / 0` | `0x00130080`（`2.50 s`） | `HOST_IDLE`, `refcnt=0` | `/home/dingjl/apertureforge/build/cx-rf0-live-reopen-5s-20261215-04` |

### 7.3 实板关键核对与自审结论

1. **T510 与 KU5P 端到端包数逐包吻合（Run 4）**：
   - Run 4 前经 `dp_reset_pulse=1` 后 KU5P `snap_data_sys_2 = 0x00000000`、`snap_data_sys_13 = 0x00000000`；
   - Run 4 结束后 T510 `pkts = 74,867`（`drops = 0`），KU5P `snap_data_sys_2 = 0x00012473`（`74,867`）、`snap_data_sys_13 = 0x00012473`（`74,867`）——**100GbE 链路、KU5P 过滤器与桥接全程 0 丢包**。
   - 其中科学窗口精准收满 `50,000` 帧（`0` 错帧、`0` 缺口），其余 `24,867` 帧为读取器退出至 `xsdb` 停机（`2.50 s`）间的尾帧。
2. **Run 2 失败根因闭环验证**：
   - Run 1 读取器退出至停流期间的尾帧在 KU5P 数据通路 FIFO 中滞留了 **130 帧**（`seq=50,000..50,129`，`epoch=16`）；Run 2 未复位 KU5P 直接重开，首帧即读出旧 `epoch=16` 并在 `50130 -> 0` 处触发 `seq_gap=1`，同时提前触发了 reader 计时器。
   - Run 3 与 Run 4 在 T510 空闲态先执行 KU5P `dp_reset_pulse=1`（`ku5p_vio_helper.tcl set 0618c00 1`）排空 FIFO 后，连续两次 5 秒重开均实现 **50,000/50,000 帧零错误通过**，彻底证实了根因与解决路径。
3. **连续 4 次实板开/关均无驱动卡死**：
   - 4 次运行后 `af.py status` 均返回 `rc=0`（`PREFLIGHT_ONLY`）、`host.status=HOST_IDLE`、`refcnt=0`、`readers=[]`、`blockers=[]`；同步读取路径在真实 `xdma 2025.2.0` 驱动下彻底消除了旧 AIO 的 `D / exit_aio` 死锁风险。
4. **待后续与 Codex 联合收敛的 3 项工程事项（本轮未擅改公共/冻结代码）**：
   - **重开前自动集成 KU5P `dp_reset_pulse`**：在 `LiveBoardAdapter` 或上层实板编排中，在 T510 确认为空闲态后、拉起同步 reader 前增加 KU5P 数据通路复位，避免上一轮尾帧污染下一轮。
   - **校准实板默认 `xsdb` 超时**：实测单次 `xsdb` 约 `2.2–2.5 s`（1,000 音配表约 `3.8 s`），建议在实板模式下将默认 `monitor_timeout_s`、`stop_timeout_s`、`cmd_timeout_s` 放宽至至少 `8s / 12s / 30s`（离线探针仍可用显式短超时覆盖）。
   - **修复预检脚本两处小解析差异**：`t510_readonly.tcl` 中 `mrd -value` 在 XSDB 2025.1 返回无符号十进制数（正则仅匹配 8 位十六进制）；`ku5p_check.py` 未忽略 `vivado -mode batch` 回显的 `# puts "JSON_START"` 注释行。

### 7.4 集成 KU5P 自动排空与实板超时校准后的终验（Run 5：10 秒单次调用全链路通过）

针对 7.3 节发现的 2 项 Gemini 负责范围内的实板工程问题，已直接完成代码集成与全量离线/实板复验（`LIVE_ADAPTER_REVIEWED = False` 门闩保持由 Codex 最终审核放行）：

- **代码改动与最新 SHA-256**：
  - `scripts/af_sync_diag.py`（`3ab7d4bce2de462382bf2f49956af9d1e24d108cfe822e64da7ec31b517a8fa5`）：
    - 在 `LiveBoardAdapter` 中新增可选 `reset_ku5p_datapath()`（Gate 5.5，严格在 T510 空闲基线确认之后、任何 T510 写入之前执行有界 `vivado` 批处理 `set <vio_cmd> 1` 并核对 `USR_ACCESS=0xaf000014` 与 `OUT:vio_cmd`）；
    - 新增实板校准默认超时常量（`cmd=30s / stop=10s / monitor=8s / monitor_interval=1.5s / ku5p_reset=45s`）及 CLI 参数（`--ku5p-reset-tcl`、`--cmd-timeout-s`、`--stop-timeout-s`、`--monitor-timeout-s`、`--monitor-interval-s`），同时保持 `LiveBoardAdapter` 离线默认构造与 Codex 探针完全兼容。
  - `scripts/test_af_sync_diag.py`（`a2fdc2a6bc7e5b35e46ba776a869e4944181518623885ba8a2685a4e8ce69053`）：新增用例 27–28 覆盖 KU5P 复位正常顺序与复位失败零 T510 写入拦截。
  - `scripts/af_dma_supervisor.py`（`3e3aa9f2ba012d73fae920db538fae5d1272de43303689e6b255d31edd4e9f13`，未变更）。
- **离线复验（全部通过）**：
  - `python3 -B -m tools.d0.sync_diag_probe`：**14 / 14 `OFFLINE_PASS`** → `/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-132244-98d604bf`
  - `python3 -B scripts/test_af_sync_diag.py`：**28 / 28 `OFFLINE_PASS`** → `/home/dingjl/apertureforge/build/af-sync-diag-offline-20261215-132234`
  - `python3 -B af.py guard-test`：**19 / 19 `OFFLINE_PASS`** → `/home/dingjl/apertureforge/build/cx-d0-guard-20261215-132213-0add34f2`
- **实板终验 Run 5（单次集成调用，10 秒 / 100,000 帧，`epoch=20`）**：
  - **目录**：`/home/dingjl/apertureforge/build/cx-rf0-live-integrated-10s-20261215-05`
  - **执行轨迹**：`['read_baseline', 'ku5p_dp_reset', 'prepare_rf0_clk', 'prepare_rf0_table', 'write_enable', 'monitor_poll', 'monitor_poll', 'monitor_poll', 'write_stop']`
  - **结果**：**`PASS`**（`failed_checks=[]`），`frames_good = 100,000 / 100,000`、`frames_bad = 0`、`total_bytes = 803,200,000 B`、`seq_gaps = 0`、`cfg_epoch_mismatches = 0`、`elapsed_s = 9.998 s`、`rate_pps = 10,001.76`、`throughput_mb_s = 76.61`
  - **停机与宿主机终态**：`ctrl_readback = 0x00140080`（`2.16 s`）、T510 `drops = 0`（`pkts = 121,370`），采后 `af.py status` 返回 `HOST_IDLE`、`refcnt = 0`、`readers = []`、`blockers = []`。


---

## 8. 一次性用户授权闭环、内核安全源码审计与主线切回结论（2026-12-15 13:31）

1. **一次性授权闭环项（仅此一次，后续仍须 Codex 或用户提权）**：
   - `scripts/af_sync_diag.py`（SHA-256 `68003ff8f322cdc1a64abbf785067c837de4d599496067e29867b4bc377ebe3f`）：置 `LIVE_ADAPTER_REVIEWED = True`；
   - `scripts/test_af_sync_diag.py`（SHA-256 `a525e43b98b8472cebbdecd181a363045f67867e5dc312e96cb9eb72e92d6c08`）：修正门闩自测并在放行后全量复跑 **28 / 28 `OFFLINE_PASS`**（`/home/dingjl/apertureforge/build/af-sync-diag-offline-20261215-133053`）；
   - 独立新建 `/home/dingjl/apertureforge/build/cx-sync-preflight-20261215-v2` 修复 `t510_readonly.tcl`（兼容 XSDB `mrd -value` 十进制输出）与 `ku5p_check.py`（忽略 `#` 命令回显），实板只读验证均 `RC=0`（未改动原冻结目录 `nrZzm1`）；
   - 放行后全量离线复跑：`sync_diag_probe` **14/14**（`cx-d0-sync-probe-20261215-132940-7958551d`）、`guard-test` **19/19**（`cx-d0-guard-20261215-133009-1f50a228`）、`stop-test` **6/6**（`cx-d0-stop-20261215-133017-fc8406c1`）、`replay` 4/8 路 **24/24**、`dma-test` PASS；
   - 已更新 `HANDOFF.zh-CN.md` 正式关闭 A 恢复支线。

2. **主机内核永不复发 `D / exit_aio` 死锁的源码级审计结论**：
   - **彻底移除 Linux AIO 上下文**：核对 `scripts/af_xdma_sync_read.c` 仅使用标准 POSIX `read()` + `RING_SLOTS=16384`（约 131 MB 用户态环形缓冲）+ 独立 `writer_thread`，完全不调用 `io_setup`/`io_submit`/`libaio`/`io_uring`，从内核调用路径上不可能再进入 `exit_aio()` 永久 `D` 态。
   - **驱动侧有界超时保证**：核对 81 上实际加载驱动源码 `cdev_sgdma.c:418` 与 `libxdma.c:79-88, 3377`，同步 `read()` 进入 `xdma_xfer_submit(..., c2h_timeout * 1000)`，受 `c2h_timeout=10` 秒硬超时约束（即便无流或收到信号，最多阻塞 10 秒即自动中止传输、`char_sgdma_unmap_user_buf()` 解映射并返回，随后 `close(fd)` 将 `xdma refcnt` 归零）。
   - **并发互斥与实板硬门槛**：物理设备级 `fcntl.flock` 互斥锁 + 故障锁 + 采前/采后 `af.py doctor` 检查确保绝不并发打开 `/dev/xdma0_c2h_0`、绝不回退旧 `af_xdma_read`（AIO）。
