# 8T8R 停流与排空闭环离线交接报告（2026-12-16 第四轮）

- **状态**：`OFFLINE ONLY / BOARD NOT RUN`（未烧写板卡、未上板、未提交/推送 Git）
- **保留运行中的构建**：
  - `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-02`（`PID 1311688`）保持运行
  - `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-03`（`PID 1325579`）保持运行
  - `/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-04`（`PID 1496525`，本轮检查时仍在 `impl_1` `place_design` Phase 1.2 运行中，已运行 ~38 分钟，终态时序/布线/DRC/CDC/位流待构建完成后签核）
- **保留历史实板证据**：`af-sync-8t8r-300s-formal-20261216-01`（300 s 通过对照）与两次历史失败窗口原样保留。

## 1. 真实采集入口闭环改动（`scripts/af_sync_multich.py`）

1. **停前/停后双阶段寄存器读回（`issue_stop_write_and_readback`）**：
   - 在写入 `CTRL = idle_word` 与 `DAC_CTRL = 0` **之前**，通过 XSDB 读取 `PRE_STOP_REGS_BEGIN ... mrd 0x80080000 20 ... PRE_STOP_REGS_END`，记录同一 `epoch` 停流边界 `self.pre_stop_regs`（含 `0x20` 源端发包计数与 `0x24` FIFO 丢包计数）。
   - 在 `after 20` 停源生效**之后**，读取 `POST_STOP_REGS_BEGIN ... mrd 0x80080000 20 ... POST_STOP_REGS_END`，记录 `self.stop_regs`。
2. **科学窗口截止与停源/排空分离判定（`run_sync_multich`）**：
   - 优先从 `xsdb_pre_stop_regs` 提取 `pre_stop_t510_tx_packets`（其次 `supervisor_cutoff`，缺失则记为 `missing`），并将 `pre_start_t510_tx_packets_raw`、`pre_stop_t510_tx_packets_raw`、`stop_t510_tx_packets_raw`、`pre_stop_regs` 及采样边界（`expected_start_sample_idx`、`expected_end_sample_idx`、`verifier_first_sample_idx`、`verifier_last_sample_idx`、`sample_bounds_ok`）写入 `reconciliation_evidence["science_window_cutoff"]`。
   - 将 `checks["stop_source_confirmed"]` 与 `checks["stop_drain_verified"]` 独立判定；`stop_elapsed_s` 仅作诊断。缺少边界、边界与 `frames_good` 不符或排空无法确认时一律拒收。

## 2. 同一正式入口三例闭环结果（`af-sync-multich-offline-es5hjv2b`）

均通过 `mch.run_sync_multich(..., dry_run=False, live_authorized=True, formal_a3=True, auto_tail_drops=True)` + 真实 `run_supervised_capture` + 离线 FIFO + 真实 C 读数器 `af_xdma_sync_read_mock` + 真实 C 校验器 `af_a0_verify` + `fake_xsdb` + `ku5p_vio_check.py` 执行：

| 用例 | 科学窗预期/实收 | 源端边界 (`pre_start` → `pre_stop` → `stop`) | KU5P 桥 (`in`/`out`/`drop`) | 结果 | 关键判据 |
|---|---|---|---|---|---|
| **Case 54 无损正例** | `400 / 400` (`sidx 0..49`) | `256 → 656 → 656` (`pre_stop=400`, `tail=0`, `xsdb_pre_stop_regs`) | `400 / 400 / 0` | **`PASS`** | `failed=[]`, `split_window_boundary_verified=True` |
| **Case 55a 32 帧可证尾流** | `400 / 400` (`sidx 0..49`) | `256 → 656 → 688` (`pre_stop=400`, `tail=32`, `xsdb_pre_stop_regs`) | `432 / 400 / 32` | **`PASS`** | `failed=[]`, `split_window_boundary_verified=True`, 自动归属 32 帧尾流 |
| **Case 55b 去掉边界重跑** | `400 / 400` (`sidx 0..49`) | `256 → None → 688` (`pre_stop_tx_source=missing`) | `432 / 400 / 32` | **`FAIL`** | `ku5p_counter_check_failed:unexplained_bridge_drop:32:allow=0:drain=True` |
| **Case 56 500 帧无法定位** | `400 / 400` (`sidx 0..49`) | `256 → None → 1156` (`pre_stop_tx_source=missing`, 仅 ~20 ms 停机耗时) | `900 / 400 / 500` | **`FAIL`** | `ku5p_counter_check_failed:unexplained_bridge_drop:500:allow=0:drain=True` |

## 3. 回归验证与复现命令

```bash
python3 -u -B scripts/test_af_sync_multich.py
python3 -B scripts/test_dma_rx_offline.py
node --test tests/*.test.mjs
python3 -B af.py status
```

- `test_af_sync_multich.py`：**`56/56 PASS`**（含 `0x20/0x24/0x2C` 缺计数、监控超时、停机超时与禁止重开异常路径，原始输出目录 `/home/dingjl/apertureforge/build/af-sync-multich-offline-es5hjv2b`）
- `test_dma_rx_offline.py`：**`OFFLINE_PASS`**
- `node --test tests/*.test.mjs`：**`35/35 PASS`**
- `python3 -B af.py status`：**`HOST_IDLE` / `PREFLIGHT_ONLY`**

## 4. 主机入口与测试二进制 SHA-256

- `scripts/af_sync_multich.py`: `8ee03a813f7e0b218ef530fe1f278c8a8edfcc29ad10d4fb5007ac542dbb9422`
- `scripts/test_af_sync_multich.py`: `9429375a1fcf331db6fa911b39c8a39ab150dbfaccf0034ab9fb0827fcbcdf7b`
- `scripts/af_sync_diag.py`: `1073605febcde06dcff8801e988e25221741cafeeed15a5a52583abf4b66dd2a`
- `scripts/ku5p_vio_check.py`: `ac2ffc1b0eb2e4cee0db3f7ce653d919bdde92cb3be4bbe3eb2a4d65dc22910c`
- `/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf/af_a0_verify`: `09dddeb355e8f831b157c5ad262a388b83c93b5407530c431c8fddbb725448d3`
- `/home/dingjl/apertureforge/build/af-sync-multich-offline-es5hjv2b/af_xdma_sync_read_mock`: `e2f01189bcabd046184a0428f72b1ad1c7651d720cbfc56b4b9f17e4440e88c2`

## 5. 下一次 60 秒实板短测准备与验收判据（待 Codex 独立复核后执行）

1. **前置条件**：Codex 独立复核本轮三个闭环用例及 `-04` 构建终态报告（时序、布线、DRC、CDC-1、位流）通过后，方可烧写 `-04` 并执行 60 秒实板短测。
2. **帧数与时刻对齐**：预期 **`4,800,000` 帧**、**`600,000` 个完整八路时刻**（10 kHz × 60 s × 8 路），`seq_gaps == 0`、`frames_bad == 0`、`incomplete_timestamps == 0`、`timestamp_jump_errors == 0`。
3. **射频签名**：8 路唯一且有效的 `expected_rf_signatures`（通过 `--rf-loopback-comb` 透传），`rf_stimulus_failures == 0`、`active_rf_mask == 0x00FF`。
4. **停流对账**：同一 `epoch` 下记录 `xsdb_pre_stop_regs`（`pre_stop_t510_tx_packets`）与 `POST_STOP_REGS`（`stop_t510_tx_packets`），分别核验 `stop_source_confirmed` 与 `stop_drain_verified`，KU5P 满足 `bridge_in == bridge_out + bridge_drop`（无未解释丢包与残余）。
5. **异常停机判据**：`sysmon_live.jsonl` 逐点落盘且无缺失字段（`0x20/0x24/0x2C`/温度/故障寄存器），`0x48`/`0x4C` 无窗口内新增失对齐/复位锁存；任何超温、超时或断链必须触发单次有界停机、DAC 掩码归零并回收子进程；停机未确认时保持重开锁定。
