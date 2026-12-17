# Epoch 460（600 s 8T8R 实板热测诊断 FAIL）独立证据复算、归因、修复与离线复验报告

- 生成时间：2026-12-17（Ubuntu 81，`codex/linux-migration-20261209`）
- 本轮状态：**离线完成，等待现场**（未动 JTAG／板卡／供电；未启动 60 s 或 600 s 实板；1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`）
- 保留未动基线：
  - Epoch 450 300 s `BOARD PASS`：`/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01`
  - Epoch 460 600 s `BOARD DIAGNOSTIC FAIL` 原始数据：`/home/dingjl/apertureforge/build/cx-thermal-600s-epoch460-20261217-RlcyQQ`
- 新建独立证据目录：
  - 原始文件独立复算：`/home/dingjl/apertureforge/build/gem-epoch460-forensics-20261217-01/{run_forensics.py,forensics_report.json}`
  - 正式入口对账与反例（9/9 PASS）：`/home/dingjl/apertureforge/build/gem-epoch460-reconcil-20261217-01/summary.json`
  - 15 项停机守卫回归（15/15 PASS）：`/home/dingjl/apertureforge/build/gem-guards-post460-20261217-01`
  - 600 s 入口与人工停机回归（17/17 PASS）：`/home/dingjl/apertureforge/build/gem-entry-manual-post460-20261217-01/summary.json`
  - 冻结候选包：`/home/dingjl/apertureforge/build/gem-t510-8t8r-post460-cand-20261217-01/a3-short-signoff.json`
  - 预检日志：`/home/dingjl/apertureforge/build/gem-post460-preflight-20261217-01/{preflight_A3_60S.txt,preflight_A3_300S.txt,exit_codes.json}`

## 一、三条时间线原始文件独立复算与归因

### 1. 第 4 条射频链（`ch=3` / `slot 400`）从首帧起偏弱 —— 实质为共轭镜像翻转至 `slot 599`（`999 - 400`），而非射频链路衰减

从 Epoch 450 与 Epoch 460 原始二进制切片（`start.bin`、`mid.bin`、`end.bin` / `anomaly_window.bin`）全 1,000 槽独立重算：
- Epoch 460 `ch=3` `slot 400`：首帧 `21,878.58`，起段前 128 帧中位 `21,330.97`，全 5 s 采样中位 `12,083.91`（前 1.5 s 单调收敛：`sidx=0: 21,878.6 → 5,000: 14,426.7 → 10,000: 12,652.7 → 15,000..45,000: 11,855..12,135`），`mid.bin` 前 128 帧中位 `12,481.30`，噪声基底中位 `603.65`（与 Epoch 450 `597.50` 一致）。
- **关键发现（全槽位复算）**：Epoch 460 `ch=3` 全 1,000 槽（去 DC）最强峰落在镜像槽 **`slot 599`（`999 - 400`）**，幅度达 **`872,012.62`**（`start.bin` 范围 `865,744..872,013`）与 **`811,665.44`**（`mid.bin` 范围 `810,828..811,833`）；对照 Epoch 450 `ch=3` 主峰在 **`slot 400 = 949,943.2`**（前 128 帧中位 `948,463.73`），镜像槽 `slot 599 = 325,038.5`。
- 逐项比对两轮 `adapter_trace`：8 路 `prepare_dac_bank`（均 `verified: true`）、`prepare_ch_clk`、`prepare_ch_table` 与通道映射 **100% 一致**，排除主机脚本加载错误或波形差异。
- 关键冷启动差异：Epoch 460 `bringup.log` 记录 **`LMK_POST: reg6=0x20 reg182=0x00 (PLL1=0) reg183=0x02 (PLL2=1)`**，即 RFDC `DAC_T0..T3` / `ADC_T0..T3` 启动与校准在 LMK PLL1 未锁状态下执行（后续 `lmk_status.log` 才恢复 `0x182=0x06`）。`slot 400` 在 0–1.5 s 内平滑衰减（`21,879 → 11,974`，镜像抑制比由 `-32 dB` 收敛至 `-37 dB`）而 `slot 599` 稳定维持 `~870k`，符合 RFDC ADC 边带／QMC 背景校准在反相边带上的收敛行为。
- 保留冻结的 `25,000` 门槛与八路独立签名检查。
- **下一步现场判别观察**：不碰同轴线，先确认 `LMK 0x182=0x06 (PLL1=1)` 后重跑 RFDC tile restart，读回 `ch=3` `slot 400` vs `slot 599`；若恢复正常则坐实冷启动时钟／RFDC 初始化状态，若仍翻转再对调 `ch=3` 与 `ch=0` 同轴环回以区分板端 RFDC 与外部接线。

### 2. 主机约第 60.52 秒出现首个 199,162 帧大缺口 —— 4/4 `user_gap_ms` 停顿与 `TELEM` `fflush(stderr)` 写 `/dev/sda4 (ext4)` 精确对齐

从原始 `_reader.stderr.log`（`t_start=205814.883128`）独立重算：
- 全部 4 次 `user_gap_ms` 读间停顿均满足 `seq_lo == prev_telem.last_seq + 1` 且 `(t_enter - prev_telem.t_mono) * 1000 == user_gap_ms`（误差 `< 1 µs`），同时 `ring_occ=16`、`overruns=0`、`ring_hwm=303`（零写端反压），且 `idx=0..2` 期间 `nivcsw=545` 不变（非 CPU 24 抢占，而是用户态自愿阻塞系统调用）：
  1. `idx=0`：`TELEM 205875.397781` (`last_seq=4841199`) → `t_enter=205877.891733` (`seq_lo=4841200`)，**`user_gap_ms=2,493.952 ms`**，随后 `read_dur_ms=0.196 ms`，2 ms 后 `idx=1` `seq_missing=199,162`（桥缓存排空 342 帧后出现缺口）。
  2. `idx=2`：`user_gap_ms=135.441 ms`、`read_dur_ms=0.110 ms` → `idx=3` `seq_missing=10,482`。
  3. `idx=4`：`user_gap_ms=10.545 ms`、`read_dur_ms=0.066 ms` → `idx=5` `seq_missing=486`。
  4. `idx=6`：`user_gap_ms=35.934 ms`、`read_dur_ms=0.182 ms` → `idx=7,8` `seq_missing=2,525 + 1`。
- 同期旁证：`sysmon_live.jsonl`（同写 `/dev/sda4 ext4`）在同一窗口（`14:09:23.325 → 14:09:29.476 UTC`，`t≈60.5..65.5 s`）出现全轮最长采样间隔 **`6.1511 s`**（常规 `4.55 s`）；`start.bin`（3.21 GB）刚于 `t=0..5 s` 写入且 `/dev/sda4` 配置 `dirty_expire_centisecs=3000`（30 s）。
- 另 2 次事件（`idx=9`: `read_dur_ms=3.052 ms`，`idx=10`: `read_dur_ms=3.429 ms`，`user_gap_ms=0.041/0.043 ms`，`seq_missing=0`）为真正的内核 `read()` 毛刺。
- 因非 root 无法读取完整 `dmesg`，内核 `ext4` 日志／脏页回写阻塞保持为**待证假设**；已在 `scripts/af_dma_supervisor.py` 集成低扰动 `HostProcTracer`（1 Hz 采集 `/proc/<pid>/task/*/{schedstat,wchan,status}` 与 `/proc/vmstat` `nr_dirty`/`nr_writeback` 到 `{tag}_host_trace.jsonl`）及 `classify_reader_host_stalls()`，并经离线注入独立验证可区分 `inter_read_pause`、`slow_read` 与 `writer_backpressure`。

### 3. 第 352.6842 秒失锁提前停机

从原始寄存器与 `sysmon_live.jsonl` 独立重算：
- 停机寄存器：`0x48=0x0001000D`（`align_lost_cnt=1`、`align_lost_sticky=1`、`dp_rst_sticky=0`、`fault_sidx_valid=1`、`cmac_rx_aligned=1`）；`0x4C=0x0035D0BA`（`FAULT_FIRST_SIDX=3,526,842`，即 `352.6842 s`）；`0x60=0x00126216`（`1,204,758` 拍 @ `322.265625 MHz` = **`3.738401 ms`**）；`0x54=0`、`0x58=7`（T510 RX 不可纠 FEC）；`0x24=0x108`（源 FIFO 丢弃 `264`）；`0x5C=0x03D540FF`（含 `local_fault`/`hi_ber`/`aligned_err`/`block_lock_lost`/`am_lock_lost`/`gt_rxbuf_err` 及基线恒置 `gt_txbuf_err`）。KU5P RX FEC corr=`0`、uncorr=`3`。
- 告警到确认停机：`14:14:20.876950 UTC → 14:14:26.095507 UTC`（**`5.218819 s`**），停机后 `CTRL=0x01CC0080`（空闲）、`DAC_CTRL=0x00000000`、`HOST_IDLE`、`refcnt=0`。
- 温压记录：77 次有效采集轮询，峰值 `Tj=68.05 °C`，最低 `VCCINT=0.8237 V`（33 次 `< 0.825 V`），故障行 `67.31 °C / 0.8242 V`。两端 QSFP28 壳温与整板 12 V 输入功率继续标为**未测**，不作为 60 s 短诊断前置条件，也不据此推断失锁成因。

## 二、逐级账本独立复算与失效对账修复

- 原始账本严格闭环：`T510 TX 28,760,568` == `KU5P UDP 28,760,568` →（`-7` FCS/UDP 错）→ `Bridge IN 28,760,561` →（`-212,656` 桥丢弃）→ `Bridge OUT / XDMA / Verifier 28,547,905`。
- 总缺口 **`212,663`** = `212,656`（`t=60.52..65.54 s` 五次 `seq_gap`：`199,162 + 10,482 + 486 + 2,525 + 1`）+ `7`（`t=352.6878 s` `idx=11..17` 七次单帧缺口，对应 `FAULT_FIRST_SIDX=3,526,842`）。提前停机未覆盖帧 **`19,239,432`**（`240.4929 s`）。
- **代码修复**（`scripts/af_sync_multich.py`、`scripts/af_dma_supervisor.py`）：
  - 无有效停流边界时，`tail_drop_attribution_status` 固定为 `"unknown"`，`verified_post_stop_tail_drops=None`，`estimated_post_stop_tail_drops=None`（消除原 `212,649` 误报）。
  - 独立拆分报告 `confirmed_mid_capture_drops`、`unattributable_drops`、`early_stop_uncovered_frames` 及 `host_stall_classification`、`host_trace_summary`。

## 三、离线独立复验、D0 刷新与冻结产物哈希（全部 `OFFLINE`）

| 项目 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| Epoch 460 对账与反例（9 项） | `python3 scripts/test_a3_epoch460_reconciliation.py --out-dir /home/dingjl/apertureforge/build/gem-epoch460-reconcil-20261217-01` | `0` | **9/9 PASS** |
| 主机多通道单测 | `python3 scripts/test_af_sync_multich.py` | `0` | **PASS** |
| RF 表征与守卫 | `python3 scripts/test_a3_rf_char_and_guards.py` | `0` | **10/10 PASS** |
| Epoch 450 停机守卫 | `python3 scripts/test_a3_epoch450_guards.py --out-dir /home/dingjl/apertureforge/build/gem-guards-post460-20261217-01` | `0` | **15/15 PASS** |
| 600 s 入口与人工停机 | `AF_TEST_OUT_ROOT=/home/dingjl/apertureforge/build/gem-entry-manual-post460-20261217-01 python3 scripts/test_a3_600s_entry_and_manual_stop.py` | `0` | **17/17 PASS** |
| D0 `guard-test` / `stop-test` / `dma-test` | `python3 -B af.py guard-test && stop-test && dma-test` | `0` | **全部刷新通过** |
| `node --test "tests/*.test.mjs"` | `node --test "tests/*.test.mjs"` | `0` | **37/37 PASS** |

冻结主机脚本与入口 SHA-256（`/home/dingjl/apertureforge/build/gem-t510-8t8r-post460-cand-20261217-01/a3-short-signoff.json`）：
- `scripts/af_sync_multich.py`: `bf9f6a5585768e7e584056cf1b8b461a87e91399494cede05d5c90e43542c2ad`
- `scripts/af_dma_supervisor.py`: `b4639cc6ccf29dff6659c0cf0cba1fdd0e0a83a2e41b24bf5127cbd807f2917a`
- `scripts/af_sync_diag.py`: `82c53ae1c4991dbf465fae8d3ff3ceabd4877e490dc7b9fad1c9de40b433c551`
- `scripts/test_a3_epoch460_reconciliation.py`: `784441d78ec73730bd1f05cbecb32a14f14d588e8d2a53192c5a2e4ed8a66e75`
- `field/capture_60s_short_diag.sh`: `614b41e946606f8409e9dd7e63d6b8f83c1e9430c98fd564c4dd68f731b09591`
- `field/capture_600s_thermal_diag.sh`: `aa2c24319ee3d485008512fa2ec80f399a252f47ce5b456fcc28fe19fa660ee2`

## 四、下一步现场执行前置（等待明确现场授权与值守）

1. 先按恢复步骤确认 `LMK 0x182=0x06 (PLL1=1)`，再核对 RFDC tile 状态与 `ch=3` `slot 400` vs `slot 599` 镜像关系（必要时对调 `ch=3` 与 `ch=0` 同轴环回）。
2. 使用冻结候选包 `/home/dingjl/apertureforge/build/gem-t510-8t8r-post460-cand-20261217-01/field/capture_60s_short_diag.sh` 执行一次 60 s 8T8R 短测（自动带 `HostProcTracer`），复验 `ch=3` 签名、主机零秒级停顿与零失锁后再评估 600 s 热测；1,800 s 正式长测继续暂停。
