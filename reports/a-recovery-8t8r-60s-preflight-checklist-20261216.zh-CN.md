# 8T8R 60 秒实板短测前离线收尾与可执行清单（2026-12-16）

- **状态**：`OFFLINE ONLY / BOARD NOT RUN`（未烧写板卡、未上板、未重启、未提交/推送 Git）
- **保留运行中的构建**：
  - `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-02`（`PID 1311688`）保持运行
  - `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-03`（`PID 1325579`）保持运行
  - `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-04`（`PID 1496525` / Vivado `PID 1496618`，`place_design` 已完成且 0 Critical Warnings / 0 Errors，`placed.dcp` SHA-256 `a7f38d64ba6f5329f7af53421fedb35fb82d53e10605c6aa0476621c14e6bc5d`，当前 `route_design` `Phase 5.1 Global Iteration 0` 运行中，已运行 ~95 分钟；最终布线、setup/hold、DRC、CDC、未约束路径及最终 routed DCP / `.bit` 哈希待完成后签核）

## 1. 本轮四项修复与验证闭环

1. **按 RTL 核对停前发送与通道状态（`scripts/af_sync_multich.py`）**：
   - `CTRL[3]` 为 TX 使能（`0x08`）、`CTRL[0]` 为 DAC 播放使能（`0x01`）、`CTRL[15:8]` 为活动通道掩码（8 路 `0xFF`）、`CTRL[31:16]` 为 `epoch`。
   - 停前边界 `pre_stop_regs[0x00]` 必须匹配当前 `epoch`，且同时满足 `pre_stop_tx_en == True`、`pre_stop_dac_en == True` 及 `pre_stop_ch_mask == (ch_mask & 0xFF)`。
   - 复测 `CTRL=0x0001ff81`（`TX=0, DAC=1`，对应先前 `0x0046ff81` 同类反例）：即使 400 帧齐全且差值恰好为 32，仍标为 `invalid_epoch_or_state`、`split_window_boundary_verified=False` 并拒绝尾流归属（`FAIL`）。
2. **停流与 DAC 归零独立尝试/回读，区分正常停机取消与监控故障（`scripts/af_sync_multich.py`、`scripts/af_dma_supervisor.py`）**：
   - `issue_stop_write_and_readback` 将 `pre_stop_read`、`safe_stop_ctrl`（`mwr CTRL idle_word` + 回读）与 `safe_stop_dac`（`physical_dac_banks == 8` 时恒执行 `mwr DAC_CTRL 0` + 回读）拆为独立 XSDB 调用；`CTRL` 写失败时仍执行并回读 `DAC_CTRL=0`，`DAC_CTRL=0` 失败时仍执行并回读 `CTRL` 空闲态；任一失败均置 `safe_stop_executed=False`、`restart_inhibited=True` 并落盘 `sync_diag_lock.json` 锁定重开。
   - `validate_stop_readback` 新增校验 `readback["error"]` 与 `stop_actions`（任一已尝试动作失败即判停机未确认）。
   - `af_dma_supervisor.py` 区分正常停机主动取消的监控读（`mon_stop.is_set()` 且无其他 abort、`timed_out=False`、`rc in (-15, -9)`）与真实监控故障/超时，记入 `monitor_cancelled_on_normal_stop` 而不误报 `monitor_abort`。
3. **停源后真实排空轮询取证（`scripts/af_sync_multich.py`）**：
   - 分别记录科学窗口末样本（`verifier_last_sample_idx`）、源端确认停止（`stop_source_confirmed`）与停后排空验证（`stop_drain_verified`）。
   - 停源后通过 `drain_polls`（`drain_poll_timeout_s`、`drain_poll_interval_s`）连续轮询 KU5P 守恒，要求 `bridge_inflight_residual == 0` 且在连续轮询间稳定（`drain_stabilized=True`），写入 `reconciliation_evidence["drain_evidence"]`。
4. **全量离线回归与 D0 刷新（`af-sync-multich-offline-0t69cbiu`）**：
   - `python3 -u -B scripts/test_af_sync_multich.py`：**`67/67 PASS`**（`--formal-a3` + 真实监督器 + 离线 FIFO + `af_xdma_sync_read_mock` + `af_a0_verify` + `fake_xsdb` + `ku5p_vio_check.py`）。

## 2. 同一正式入口核心用例结果（期待 vs 实测）

- **Case 54 无损 400 帧正例**：期望 `PASS`；实测 `PASS`，`pre_start=256 → pre_stop=656 → stop=656`（`0x0001ff89`、`tx_en=True`、`dac_en=True`、`ch_mask=255`），`bridge 400/400/0`，`stop_source_confirmed=True`、`stop_drain_verified=True`。
- **Case 55a 可证 32 帧尾流正例**：期望 `PASS`；实测 `PASS`，`256 → 656 → 688`（`tail=32`），`bridge 432/400/32`，自动归属 32 帧尾流。
- **Case 55b 去掉 32 帧边界重跑**：期望 `FAIL`；实测 `FAIL`（`unexplained_bridge_drop:32`）。
- **Case 56 500 帧无法定位反例**：期望 `FAIL`；实测 `FAIL`（`unexplained_bridge_drop:500`）。
- **Case 57 错 `epoch` 边界（`epoch=0`）**：期望 `FAIL`；实测 `FAIL`（`invalid_epoch_or_state`、`unexplained_bridge_drop:32`）。
- **Case 57b `CTRL=0x0001ff81`（`TX=0, DAC=1`）反例**：期望 `FAIL`；实测 `FAIL`（`pre_stop_tx_en=False`、`pre_stop_dac_en=True`、`invalid_epoch_or_state`、`unexplained_bridge_drop:32`）。
- **Case 58a/58b 停前 `mrd` 抛错/读超时**：期望数据 `FAIL` 且安全停机；实测数据 `FAIL`，`CTRL=0x00010080`、`DAC_CTRL=0`、`safe_stop_executed=True`、子进程回收、无重开锁。
- **Case 58c 停机命令失败**：期望 `FAIL` 且锁定重开；实测 `FAIL`，`safe_stop_executed=False`、`not_restart_inhibited=False`、`sync_diag_lock.json` 已落盘。
- **Case 58d 监控占住 JTAG 争用**：期望回收后 `PASS`；实测 `PASS`，`monitor_cancelled_on_normal_stop` 已记录，`CTRL=0x00010080`、`DAC_CTRL=0`、`no_unreaped_child=True`。
- **Case 58e `CTRL` 写失败而 `DAC_CTRL=0` 仍可写**：期望 `FAIL` 且独立归零 `DAC_CTRL` 并锁重开；实测 `FAIL`，`ctrl_stop.ok=False`、`dac_stop.ok=True`、`dac_ctrl=0`、`safe_stop_executed=False`、`sync_diag_lock.json` 已落盘。
- **Case 58f `DAC_CTRL=0` 写失败而 `CTRL` 停流成功**：期望 `FAIL` 且独立停流 `CTRL` 并锁重开；实测 `FAIL`，`ctrl_stop.ok=True`、`dac_stop.ok=False`、`ctrl=0x00010080`、`safe_stop_executed=False`、`sync_diag_lock.json` 已落盘。
- **Case 59 缺边界零尾流保守通过**：期望 `PASS`；实测 `PASS`，`zero_tail_lossless_conservation_evidence.used=True`。
- **Case 60a 停后初轮存在残余（432/400/20, res=12）随后排空稳定**：期望 `PASS`；实测 `PASS`，`drain_poll_count=3`（12 → 0 → 0）、`drain_stabilized=True`、`stop_drain_verified=True`。
- **Case 60b 停后残余超时未排空**：期望 `FAIL`；实测 `FAIL`，`drain_poll_count=6`、`drain_stabilized=False`、`stop_drain_verified=False`。
- **其余离线回归**：`test_dma_rx_offline.py` **`PASS`**，`node --test tests/*.test.mjs` **`35/35 PASS`**，`af.py dma-test`（`cx-d0-dma-20261216-201356-53d42c6f`）/ `stop-test`（`cx-d0-stop-20261216-201412-9a61533e`）/ `guard-test`（`cx-d0-guard-20261216-201412-98f9f321`, 19/19）**`OFFLINE_PASS`**，`af.py status` **`PREFLIGHT_ONLY / HOST_IDLE`（`blockers: []`）**。

## 3. 源码、测试与产物 SHA-256 及复现命令

```bash
python3 -u -B scripts/test_af_sync_multich.py
python3 -B scripts/test_dma_rx_offline.py
python3 -B af.py dma-test && python3 -B af.py stop-test && python3 -B af.py guard-test && python3 -B af.py status
node --test tests/*.test.mjs
node scripts/agent-brief.mjs --before CH8
```

- `scripts/af_sync_multich.py`: `8561a862c6c34afe23a4a9a94cf42ba0278727338f6c9c4e16354e62209f4412`
- `scripts/af_sync_diag.py`: `107aa40e2d4024820b7ee664f24fa977e0a743a0d7eb8190758b3a238e5607ef`
- `scripts/af_dma_supervisor.py`: `a45c5b7e052227b698524897d2f5aa9cd740e638290709f9877f60d1c6f82b30`
- `scripts/test_af_sync_multich.py`: `8f58e246f7018a98f0b89f614dc7533275ef63287798843fc561890be8c4a1cf`
- `scripts/ku5p_vio_check.py`: `ac2ffc1b0eb2e4cee0db3f7ce653d919bdde92cb3be4bbe3eb2a4d65dc22910c`
- `af_a0_verify`: `09dddeb355e8f831b157c5ad262a388b83c93b5407530c431c8fddbb725448d3`
- `af_xdma_sync_read_mock`: `e2f01189bcabd046184a0428f72b1ad1c7651d720cbfc56b4b9f17e4440e88c2`
- `-04` `source_snapshot.json`: `c951ca9a2005a467de61b4419f3413debc8d076ef86278829a5d162f0d8d09db`（`post_synth.dcp`: `55d3fb6fed974726286c3b93665e37e609d88cd2d541646debc2760541c52cb9`、`placed.dcp`: `a7f38d64ba6f5329f7af53421fedb35fb82d53e10605c6aa0476621c14e6bc5d`）

## 4. `CH2–CH7` 前置缺项逐项说明（`node scripts/agent-brief.mjs --before CH8`）

- **`CH2`（双路 300 s）**：用户已批准跳过并直接推进 `CH3`，旧配置通过记录见 `reports/a-recovery-ch2-20261214.md`；当前同步新底座未补测。
- **`CH3`（三路 600 s）**：供电与硬件链路 `PASS`（100% 守恒、`Tmax=45.07°C`，`reports/a-recovery-ch3-sync-20261215-01.md`），旧路径主机抖动丢 `40/18M` 帧，待端到端收口。
- **`CH4`（四路 60 s + 600 s）**：供电与硬件链路 `PASS`（100% 守恒、`Tmax=48.71°C`，`reports/a-recovery-ch4-sync-20261215.md`），旧路径主机抖动丢 `322/24M` 帧，待端到端收口。
- **`CH5`（五路 300 s）**：用户已批准跳过并直接推进 `CH6`（上次旧 AIO 超时）。
- **`CH6`（六路 60 s + 300 s）**：供电与硬件链路 `PASS`（100% 守恒、`Tmax=55.02°C`，`reports/a-recovery-ch6-sync-20261215.md`），旧路径主机抖动丢 `4,370/18M` 帧，待端到端收口。
- **`CH7`（七路 300 s）**：用户已批准跳过并直接推进 `CH8`。
- **`CH8`（八路 60 s + 600 s）**：2T8R 独立数字诊断已通过（60 s `4,800,000` 帧、600 s `48,000,000` 帧、重开 5 s，`reports/a-recovery-a1-a3-readiness-20261215.zh-CN.md`），物理 8T8R 曾通过旧版 300 s（`24,000,000` 帧）；新候选 `0xAF510006` 需补 `-04` 终态签核与用户对跳步及上板的明确授权。

## 5. 可执行的 60 秒实板短测配置与验收判据

- **固件与二进制**：T510 `-04` `0xAF510006` `.bit`、KU5P `0xAF000016`、`af_xdma_sync_read`、`af_a0_verify`（`09dddeb3…`）、`scripts/af_sync_multich.py --formal-a3 --rf-loopback-comb`（`8561a862…`）、`scripts/ku5p_vio_check.py`（`ac2ffc1b…`）。
- **八路启动顺序**：基线读取与 KU5P 数据通路复位 → 逐路写入 DAC bank 0..7 波形并回读校验 → CH0→CH7 逐路使能时钟并写入 1,000 音梳表 → 统一起采（`0x{epoch}FF89`）。
- **数据与射频指标**：预期 **`4,800,000` 帧**、**`600,000` 个完整八路时刻**（10 kHz × 60 s × 8 路），`seq_gaps == 0`、`frames_bad == 0`、`incomplete_timestamps == 0`；8 路唯一有效射频签名 `rf_stimulus_failures == 0`、`active_rf_mask == 0x00FF`。
- **供电、温度与停流对账**：实时记录整板输入功率与 `sysmon_live.jsonl`（温度 `< 85.0°C`、VCCINT `0.80–0.90 V`、`0x20/0x24/0x2C` 完整）；同 `epoch` 采集 `PRE_STOP_REGS`（校验 `CTRL[3]==1`、`CTRL[0]==1`、`CTRL[15:8]==0xFF`）与 `POST_STOP_REGS`，分别判定 `stop_source_confirmed` 与 `stop_drain_verified`（连续轮询 KU5P 守恒 `bridge_inflight_residual == 0` 且稳定）。
- **异常停机判据**：`0x48`/`0x4C` 无窗口内新增失对齐/复位；监控超时、超温或断链先收回 JTAG 会话再分别独立停 `CTRL` 与归零 `DAC_CTRL`、回收全部子进程；任一停机动作未确认时写入 `sync_diag_lock.json` 锁定重开。

## 6. 当前仍阻断 60 秒实板短测的缺项

1. `-04` 构建仍在 `route_design`（`Phase 5.1 Global Iteration 0`）运行中，最终布线、setup/hold、DRC、CDC（含 DAC 握手）、未约束路径及最终 routed DCP / `.bit` 哈希尚未签核。
2. Codex 尚未对本轮最新四项修复（`8561a862…`/`a45c5b7e…`/`8f58e246…`）与 `-04` 终态完成独立复核。
3. `agent-brief --before CH8` 仍存在 `CH2–CH7` 前置未闭合（需用户明确确认沿用跳步并授权 60 秒实板操作与整板输入功率实测）。
