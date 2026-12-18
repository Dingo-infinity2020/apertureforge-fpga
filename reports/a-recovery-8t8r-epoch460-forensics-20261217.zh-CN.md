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


---

## 七、2026-12-17 23:35–23:55 实板 60 s A/B 短诊断结果（Epoch 461 & Epoch 462）

在获得用户实板短诊断授权后，保持冻结位流 `T510 0xAF510008`、`KU5P 0xAF000016`、`LPM`、同步 XDMA `poll_mode=0`、NUMA 1 绑核、原有供电及 `25,000` 射频门槛不变，在完全不动任何同轴线缆的前提下，执行了两次 60 s 8T8R 正式短诊断 A/B 对照（Epoch 461：RFDC 重启前；Epoch 462：确认 `LMK reg182=0x06 (PLL1=1)`、`reg183=0x02 (PLL2=1)` 后执行完整 4×DAC + 4×ADC Tile 重启与 DSA/Nyquist Zone 2/VOP 重配后）。

### 7.1 核心对照结果表

| 指标 | Epoch 450（300 s 基线） | Epoch 460（600 s 失败） | Epoch 461（60 s 重启前） | Epoch 462（60 s RFDC 重启后） |
| --- | --- | --- | --- | --- |
| 输出目录 | `af-sync-8t8r-300s-20261217-01` | `cx-thermal-600s-epoch460-20261217-RlcyQQ` | `gem-diag-60s-epoch461-20261217-01` | `gem-diag-60s-epoch462-20261217-01` |
| 源端发送 / 主机实收 | `24,000,000 / 24,000,000` | `28,760,568 / 28,547,905` | **`4,800,000 / 4,800,000`**（全零丢帧） | `4,800,000 / 4,798,598`（`bridge_drop=1,402`） |
| 链路 / FEC / 失锁 | 0 不可纠 / 0 失锁 | 7/3 不可纠 / 352.68 s 失锁 | **0 不可纠 / 0 失锁** | **0 不可纠 / 0 失锁** |
| SYSMON 温压 | 最高 68.1 °C / 最低 0.8242 V | 最高 68.05 °C / 最低 0.8237 V | `33.72–60.99 °C` / `0.8249–0.8469 V`（1 次 `<0.825 V`） | `34.83–61.09 °C` / `0.8251–0.8474 V`（0 次 `<0.825 V`） |
| `ch=2`（`exp=300` vs `mirror=699`） | `552k` vs **`1,073k`** | `489k` vs **`951k`** | `513k` vs **`997k`** | `258k` vs **`502k`** |
| `ch=3`（`exp=400` vs `mirror=599`） | `950k` vs **`326k`**（仅 9.3 dB） | `21.5k→12.5k` vs **`872k`** | `21.3k→12.3k` vs **`883k`** | **`19.5k→3.8k`** vs **`505k`** |
| 其他 6 路（Tile 0/2/3） | 全部主峰在预期槽，抑镜像 32–53 dB | 全部主峰在预期槽 | 全部主峰在预期槽 | 全部主峰在预期槽 |
| 主机最大脏页 `max_nr_dirty` | 未记录 | 未记录 | **`1,540,375` 页（5.88 GiB）** | **`1,540,230` 页（5.88 GiB）** |
| 主机最大读停顿 / 归类 | `4.483 ms` | `2,493.952 ms` (`inter_read_pause`) | `4.069 ms` (`slow_read`, 0 丢帧) | `22.119 ms` (`slow_read`, 1,402 桥丢弃) |

### 7.2 三项关键实证结论

1. **射频时间线（重大发现：已排除"仅因冷启动 LMK PLL1=0"，锁定至整个 Tile 1 的 `f_s/2` 镜像折叠与 ADC 后台校准收敛）**：
   - 在 `LMK reg182=0x06 (PLL1=1)` 锁定后重启全部 8 路 RFDC Tile，Epoch 462 中 `ch=3` **仍停留在镜像槽 `slot 599`（`505k`）**，而预期槽 `slot 400` 反而从起段 `19.5k` 进一步衰减至中/末段 `3.8k`——直接**证伪**"仅由冷启动时 LMK PLL1=0 导致"的单一假设。
   - 跨 4 轮（Epoch 450/460/461/462）全槽重算暴露出此前未注意到的系统性规律：**不仅是 `ch=3`，同属 Tile 1（`ADC1 / DAC1`，亦是唯一启用 `ADC1_PLL_Enable=true` 并向 `ADC0..3` 分发 3.072 GHz 时钟的 Tile）的 `ch=2` 在 Epoch 450 基线中就已处于镜像主峰状态**（`slot 699 = 1,073k` 远大于 `slot 300 = 552k`，仅因 `552k > 25k` 未触发验收失败），且 `ch=3` 在 Epoch 450 中的镜像抑制比也仅 `9.3 dB`（`950k` vs `326k`），远差于 Tile 0/2/3 的 `32–53 dB`。
   - 每一轮采集开始后 0–30 s 内 `ch=3 slot 400` 均呈单调收敛衰减（Epoch 460/461：`21.5k → 12.4k`；Epoch 462：`19.5k → 3.8k`），高度吻合 ZU47DR 3.072 GSPS 时间交织 ADC 后台校准在单音注入后将强镜像当作主信号、把真实槽位当作 `f_s/2` 交织杂散抵消的行为。
   - **待证区分实验（下一步）**：需现场对调 `ch=3` 与 `ch=0` 外部同轴线（或用 `DAC_T0 -> ADC_T1` 交叉回环）区分异常源自 **`ADC_T1` 接收侧** 还是 **`DAC_T1` 发射侧**，并检查 `ADC_T1` 校准模式 / 冻结设置与 Tile 重启顺序（`t510_r4_8t8r_bringup.tcl` 中目前在 `ADC_T3/T2` 之后才重启 PLL 主节点 `ADC_T1`）。

2. **主机时间线（`HostProcTracer` 实测坐实 `ext4` 切片脏页风暴）**：
   - 两轮 60 s 实测的 `_host_trace.jsonl` 首次完整抓到主机内存脏页曲线：每写一段 5 s 切片（`start.bin`/`mid.bin`/`end.bin` 各 3.21 GiB），`/proc/vmstat` `nr_dirty` 瞬间飙升约 `757k` 页（`~2.9 GiB`），至 `mid.bin` 达到峰值 **`1,540,375` 页（`5.88 GiB`）**；30 s 后（Linux `dirty_expire_centisecs=3000` 到期）触发 `ext4`/`jbd2` 持续 20 s 的大流量刷盘（`nr_writeback` 持续 `2,048–4,096` 页）。
   - Epoch 462 在 `t+59.51 s`（正值 `end.bin` 写入叠加脏页攀升至 `5.64 GiB`）触发一次 **`22.119 ms` `slow_read`**，导致 KU5P 桥丢弃 **`1,402` 帧**（与 D0 桥缓存模型 `(22.119 - 4.49) ms × 80,000 fps = 1,410` 帧吻合度 `99.4%`）。
   - 该机制与 Epoch 460 第 `60.52 s`（`start.bin` 脏页到期刷盘窗口）`fflush(stderr)` 写同盘 `/dev/sda4 (ext4)` 阻塞 `2.494 s` 完全一致。主机具备充裕内存（`nr_dirty_threshold = 47.4 GiB`），将采集期 `TELEM` 日志与 5 s 切片先写入 `/dev/shm`、停流后再落盘 `/dev/sda4`，即可零侵入彻底切断采集期磁盘写回扰动（不改动 XDMA `poll_mode=0` 与绑核）。

3. **板卡当前现场状态说明**：
   - Epoch 461 与 Epoch 462 结束时均已确认安全停机：`CTRL` 回到空闲（`0x01CE0080`）、`DAC_CTRL=0x00000000`、`restart_inhibited=false`、主机 `HOST_IDLE`、`refcnt=0`、无残留锁或读进程。
   - 在 Epoch 462 结束后的只读寄存器排查中，一次临时脚本误读了未映射地址 `0xB001400C`，触发 T510 ZynqMP `DAP (AXI AP transaction error, DAP status 0x30000021)`（已确认单 `hw_server :3146` 正常、`xcku5p` 不受影响）。**下次对 T510 做任何 JTAG/实板测试前，需先对 T510 做一次冷上下电，再运行 `tcl/t510_r4_8t8r_bringup.tcl` 恢复冻结位流 `0xAF510008`**。


---

## 八、2026-12-18 09:50–10:10 T510 恢复后根因定位与 `CAL_MODE1` 60 s 实板复验（Epoch 463 / 464 / 465）

用户对 T510 冷上下电恢复后，经安全护栏 `scripts/t510_safe_xsdb.py` 全程零失误完成 Tile 0 vs Tile 1 全量 RFDC 寄存器比对（`0x000..0x3FC`、含奇偶子块 `B0..B3`），并在 Xilinx `rfdc_v12_2` 官方源码 `xrfdc_ap.c` / `xrfdc.h` 中定位到 ZU47DR Gen3 奈奎斯特二区校准模式的硅级根因：

### 8.1 硅级根因定位（Gen3 `0x168` 停留在 `CAL_MODE2 = ABS_DIFF`）

- 全量只读比对证实：4 组 ADC 与 4 组 DAC 的静态配置寄存器完全一致，但全部 16 个 ADC 子块（`ADC_T0..T3 × B0..B3`）的 `XRFDC_ADC_TI_TISK_CRL5_OFFSET (0x168)` 均停留在上电默认值 **`0x0001`（`XRFDC_CALIB_MODE_ABS_DIFF` = `CAL_MODE2`，仅适用于奈奎斯特一区 `f_in < 0.4 f_s`）**，而非 ZU47DR 奈奎斯特二区（`1.536–3.072 GHz`）要求的 **`0x0002`（`XRFDC_CALIB_MODE_NEG_ABS_SUM` = `CAL_MODE1`）**。
- 在奈奎斯特二区误用 `ABS_DIFF` 时，时间交织 ADC 后台时间偏斜校准（TSCB）误差检测器极性反转，将单音信号的 `f_s/2` 镜像当作主信号并把真实槽位当作交织杂散抵消——直接导致 Epoch 460/461/462 中 `ch=3 slot 400` 在采集前 30 s 内单调跌至 `12.4k` / `3.8k`，并导致 `ch=5/6/7` 在重启后幅度骤降 2–5 倍。

### 8.2 三轮递进实板验证（全部通过 `t510_safe_xsdb.py` 安全执行，零 DAP 锁死）

| 轮次 | 条件与目录 | 结果 | `ch=3` (`slot 400` vs `599`) | `ch=2` (`slot 300` vs `699`) | 其他 6 路与数据面 |
| --- | --- | --- | --- | --- | --- |
| **Epoch 463**（5 s） | 冷启 `LMK PLL1=1`、原 `CAL_MODE2 (0x168=1)`<br>`gem-diag-5s-epoch463-20261217-02` | `PASS`（`400,000/400,000`） | `293k→325k` vs `405k→471k`（仍偏镜像） | `252k→242k` vs `497k→506k` | `ch=6/7` 偏弱（`247k/129k`） |
| **Epoch 464**（5 s） | 切至 **`CAL_MODE1 (0x168=2)` + 主从序重启 `ADC_T1→T0/T2/T3`**<br>`gem-diag-5s-epoch464-calmode1-20261217-01` | **`PASS`**（`400,000/400,000`、`0` 丢帧） | **`889k→831k`** vs `308k→300k`（恢复至 Epoch 450 水平） | `482k→488k` vs `923k→990k`（稳定 0.50 比值） | `ch=5/6/7` 全部回升至 `566k–630k`（抑镜像 `47–53 dB`） |
| **Epoch 465**（60 s 正式 A3） | **`CAL_MODE1 (0x168=2)`** 完整 60 s 正式短诊断<br>`gem-diag-60s-epoch465-calmode1-20261217-01` | **`BOARD PASS`**（`failed_checks=[]`、`4,800,000/4,800,000` 四段全零守恒） | 起 **`862.8k`** / 中 **`817.2k`** / 末 **`804.4k`**（60 s 稳定，> 32× 门槛） | 起 `520.8k` / 中 `480.9k` / 末 `474.4k`（vs `1,007k→962k`） | 双向 `0` 纠错/`0` 不可纠 FEC、`0` 失锁、`max_read_dur_ms=2.355 ms`、`max_gap_ms=2.377 ms`、`0` 主机停顿 |

### 8.3 已固化的启动脚本修复与剩余两项聚焦收口

1. **已固化 `tcl/t510_r4_8t8r_bringup.tcl`**：① 上电后轮询 `LMK reg182/183` 直至 `PLL1=1 && PLL2=1`（最长 2.5 s，未锁直接报错）；② 按 PLL 主从顺序重启（`DAC_T2 → T0/T1/T3`，`ADC_T1 → T0/T2/T3`）；③ 重启前后均写入 Gen3 奈奎斯特二区 `0x154 |= 0x4` 与 **`CAL_MODE1 (0x168 = 0x2)`** 并强制回读核验。
2. **剩余待收口项**：
   - **`ch=2` 固定 `0.50` 镜像比（`480k` vs `975k`）与 `ch=3` `~9 dB` 残余镜像**：六轮测试（450/460/461/462/463/464/465）下 `ch=2` 比值始终锁定在 `0.48–0.52`，提示 Tile 1 可能存在固定板级/子 ADC 偏斜或前端差分不对称；当前 `ch=2 (474k–521k)` 与 `ch=3 (804k–863k)` 均远高于 `25,000` 门槛（19×–34×），后续可做一次 `ch=3` 与 `ch=0` 同轴对调确认是否源自 `ADC_T1` 还是 `DAC_T1`。
   - **主机 `ext4` 切片脏页峰值（Epoch 465 仍达 `1,540,327` 页 = `5.88 GiB`）**：60 s 内虽零停顿，但 600 s / 1,800 s 长测仍存在 `dirty_expire_centisecs=30 s` 刷盘叠加 `stderr` 阻塞风险，建议下一步将采集期 `TELEM` 日志与 5 s 切片暂存 `/dev/shm`、停流后再落盘 `/dev/sda4`。

---

## 九、主机 `ext4` 脏页隔离（`/dev/shm` 采集期暂存）与 Epoch 466 60 s 实板验收（2026-12-18）

### 9.1 改动内容与不变量
针对 Epoch 461/462/465 中 `HostProcTracer` 均捕获到 5 s 切片直写 `/dev/sda4` 产生 `~1.54×10^6` 页（`5.88 GiB`）`ext4` 脏页风暴的问题，在 `scripts/af_sync_multich.py` 中实现了采集期 RAM 暂存（`_setup_capture_stage` / `_flush_capture_stage`）：

- **默认策略**：当 `slice_sec > 0` 或 `--formal-a3` 启用（且未显式传 `--no-stage-capture`）时，自动检查 `/dev/shm` 可写性与可用空间（须满足所有计划切片 + 异常切片预留 + `256 MiB` 日志裕度；当前 `/dev/shm` 可用 `126 GiB`），创建独立临时目录 `/dev/shm/af_stage_<tag>_<rand>`。
- **采集期零磁盘写入**：采集期间将 `af_a0_verify --slice-dir` 与 `run_supervised_capture` 的 `out_dir`（含 `reader.stderr.log`、`verifier.stderr.log`、`rx.json`、`host_trace.jsonl`、`summary.json`）统一指向该 tmpfs 暂存目录；仅保留约 `200 B / 4.6 s` 的 `sysmon_live.jsonl` 直写 `--out-dir` 以防极端断电丢热保护日志。
- **停流后搬迁、路径重写与异常保底清理**：
  - 正常停流后，将暂存目录内全部文件搬迁至 `--out-dir`，重写 `sup` 与 `<tag>_summary.json` 中指向暂存目录的路径字段（`reader_log_path`、`verifier_log_path`、`rx_json_path`、`host_trace_summary.path/jsonl_path`、`verifier_summary.slices[*].path`、`anomaly_slice.path`），随后在持久化的 `--out-dir/slices/` 上计算 `SHA256SUMS`（同步校验跨文件系统搬迁完整性），并删除 `/dev/shm` 临时目录。
  - 若搬迁发生任何 I/O 错误，保留暂存目录不删并将 `checks["capture_staging_flushed"] = False`（拒绝判 `PASS`）。
  - 在 `except`（含 `ManualStopInterrupt` / `SIGINT` / `SIGTERM`）及外层 `finally` 均挂载幂等 `_flush_capture_stage`，确保异常中断时既不丢失故障日志/切片，也不在 `/dev/shm` 残留临时目录。
- **保持不变项**：`T510 0xAF510008`、`KU5P 0xAF000016`、`LPM (0x64=1)`、同步 XDMA `poll_mode=0`、NUMA 1 绑核（reader `24,26` / verifier `28,30`）、`af_xdma_sync_read` 与 `af_a0_verify` 二进制、以及 `25,000` 冻结 RF 门槛和 8 路独立签名检查均未改动。

### 9.2 离线回归与反例验证（84/84 PASS）
在实板测试前，对改动后的 `scripts/af_sync_multich.py` 运行了全部 6 个离线测试套件，均 100% 通过且 `/dev/shm` 零残留：

| 套件 | 结果 | 说明 / 证据目录 |
| --- | --- | --- |
| `scripts/test_capture_staging.py`（新增） | **5/5 PASS** | 覆盖正常搬迁与路径重写、不可用/禁用回退、空间不足回退、搬迁失败保留暂存拒绝 PASS、以及 `ManualStopInterrupt` 中断路径搬迁与清理 |
| `scripts/test_t510_safe_xsdb.py` | **6/6 PASS** | 四层防 DAP `0x30000021` 护栏回归 |
| `scripts/test_a3_epoch450_guards.py` | **15/15 PASS** | `/home/dingjl/apertureforge/build/gem-guards-epoch450-20261217-01`（自动经 `/dev/shm` 暂存路径） |
| `scripts/test_a3_epoch460_reconciliation.py` | **9/9 PASS** | `/home/dingjl/apertureforge/build/gem-reconcile-ep460-stage-20261218-01` |
| `scripts/test_a3_600s_entry_and_manual_stop.py` | **17/17 PASS** | `/home/dingjl/apertureforge/build/gem-600s-entry-stage-20261218-01` |
| `scripts/test_af_sync_multich.py` | **32/32 PASS** | 全套多通道同步守护与反例回归（0 FAIL） |

### 9.3 Epoch 466 60 s 实板短诊断验收（vs Epoch 465 同参数对比）
- **原始证据目录**：`/home/dingjl/apertureforge/build/gem-diag-60s-epoch466-shmstage-20261218-01`
- **关键对比**：

| 指标 | Epoch 465（直写 `/dev/sda4`） | Epoch 466（自动 `/dev/shm` 暂存） | 变化 |
| --- | --- | --- | --- |
| 整轮结论 | `BOARD PASS` (`failed_checks=[]`) | **`BOARD PASS`** (`failed_checks=[]`) | 连续 2 轮 60 s 通过 |
| 四段守恒（T510 → UDP → Bridge → Host） | `4,800,000` 全等，`0` drop | **`4,800,000` 全等，`0` drop** | 零丢帧 |
| 双向 FEC（corr / uncorr）与失锁 | `0 / 0`，`0` 失锁 | **`0 / 0`，`0` 失锁** | 零误码 |
| **`HostProcTracer.max_nr_dirty`** | **`1,540,327` 页（`5.88 GiB`）** | **`287` 页（`1.12 MiB`）** | **下降 99.981%** |
| `HostProcTracer.max_nr_writeback` | — | **`3` 页（`12 KiB`）** | 零写回拥塞 |
| `host_stall_classification` | `none`（`max_read_dur=2.355 ms`, `max_gap=2.377 ms`） | **`none`**（`max_user_gap=0.136 ms`, `max_read_dur=2.758 ms`, `max_gap=2.784 ms`, `ring_hwm=289`） | 无停顿 |
| 停流后搬迁耗时与清理 | 不适用 | **`5.4408 s`**（8 文件，含 3×3 GiB 切片），`move_errors=[]`，`stage_dir_cleaned=true`，`slices_verified=true` | `/dev/shm` 零残留 |
| PL SYSMON (`max_temp_c` / `min_vccint_v`) | — | **`58.56 °C` / `0.8252 V`**（全程 ≥ `0.825 V`） | 正常 |
| `ch=3` (slot 400) 均值（起→中→末） | `862.8k → 817.2k → 804.4k` | **`834.9k → 817.5k → 806.4k`**（最小帧 `805.2k`，漂移 `-0.30 dB`） | 稳定 > 32× 门槛 |

- **8 路切片 `SHA256SUMS`**（已落盘 `/dev/sda4` 并验完）：
  - `start.bin`: `04c5a51751dba2e754f2e55e372fe8e3b85dcd170b36bf716307ba52c0cbce97`
  - `mid.bin`: `42b712085ea2b022ed1f109282b29960e0be62781d47aec08024aea7c477ba33`
  - `end.bin`: `36d96b531b389e767615636a55f2fc8e13ba46f043699de6e007f23195af1b68`
- **停测后板卡终态**（`scripts/t510_safe_xsdb.py status`）：`0x0C=0xAF510008`、`0x00=0x01D20080`（空闲）、`0x34=0x00000000` (`DAC_CTRL=0`)、`0x64=0x00000001` (`LPM`)、`0x54/0x58/0x60=0`、`dap_locked=false`、`/dev/shm` 无残留。

### 9.4 提请 Codex 独立审阅清单
1. **代码审阅**：
   - `scripts/t510_safe_xsdb.py` 与 `scripts/test_t510_safe_xsdb.py`（四层防 DAP `0x30000021` 护栏）
   - `tcl/t510_r4_8t8r_bringup.tcl`（LMK `PLL1/PLL2` 轮询、PLL 主从序重启、Gen3 Nyquist Zone 2 `0x154 |= 0x4` + `CAL_MODE1 0x168=0x2` 写入与回读校验）
   - `scripts/af_sync_multich.py` 与 `scripts/test_capture_staging.py`（`/dev/shm` 采集期暂存、路径重写、异常保底清理与 `capture_staging_flushed` 门禁）
2. **独立复算与回归**：
   - 核对 Epoch 465（`gem-diag-60s-epoch465-calmode1-20261217-01`）与 Epoch 466（`gem-diag-60s-epoch466-shmstage-20261218-01`）原始日志、四段计数、8 路切片 `SHA256SUMS` 与 `HostProcTracer` 脏页曲线。
   - 复核上述 6 套离线测试（84/84）。
3. **600 s 正式热测前仍须完成的前置项**（本轮未越权执行）：
   - Codex 审阅通过后，刷新因 `af_sync_multich.py` 改动而需更新的 D0 与 600 s 冻结候选签核哈希；
   - 按 `onsite_600s_thermal_checklist.zh-CN.md` 落实双端 QSFP28 壳温监控与独立授权后再跑 600 s 热测（1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`）；
   - （可选现场排查）方便时对调 `ch=3` 与 `ch=0` 同轴线跑一次 5 s 短测，确认 Tile 1 残余固定镜像（`ch=2` `0.50` 比值、`ch=3` `~9 dB` 抑制）归属 `ADC_T1` 还是 `DAC_T1`。

---

## 十、600 秒前软件加固收尾、新冻结候选预检与 Epoch 467 60 s 实板验收（2026-12-18 11:25 CST）

对照 Codex 独立复核报告 `reports/a-recovery-8t8r-epoch466-review-20261218.zh-CN.md`，本轮一次性完成四项软件与初始化加固、全套离线回归、D0 刷新、新冻结候选签核预检及 60 s 实板回归验证（保留 `T510 0xAF510008`、`KU5P 0xAF000016`、`LPM`、同步 XDMA `poll_mode=0`、NUMA 1 绑核与 `25,000` 冻结门槛，未重综合未变更 RTL）。

### 10.1 四项加固落地与关键源码哈希
1. **`/dev/shm` 采集暂存硬门禁与搬迁完整性（`scripts/af_sync_multich.py` `330d984cafe56c4e…`、`scripts/test_capture_staging.py` `6600f2c85adeb915…`）**：
   - 在硬件接触前新增 `Gate 3b`，核验暂存根是否为 `tmpfs`、`/dev/shm` 与目标盘 `--out-dir` 剩余空间是否满足需求；正式入口（`formal_a3` 或显式指定暂存根）容量不足或不可用时直接拒绝启动，彻底消除静默回退直写磁盘。
   - 收口顺序强制为「先确认安全停机、回读 `CTRL/DAC_CTRL` 与子进程回收，再执行 `_flush_capture_stage` 搬迁大文件」；若停机或回收未确认，先写入重开锁并保留暂存目录（`preserved_on_unconfirmed_stop=true`），整轮不得判 `PASS`。
   - 搬迁前拒绝覆盖已有目标文件（`target_exists`），逐文件计算搬迁前/后 SHA-256 并比对一致；仅对校验通过的文件重写路径，任一搬迁或校验失败即保留暂存证据并将 `capture_staging_flushed=false`。
2. **JTAG 护栏防绕过与全局互斥（`scripts/t510_safe_xsdb.py` `0214cdfa6e2a44db…`、`scripts/test_t510_safe_xsdb.py` `d1f3c0306d98a391…`）**：
   - 改为语句级 Tcl 解析器并校验 `mrd`/`mwr` 整段跨度落在单一合法白名单窗口内，彻底封堵 Codex 复现的 5 类绕过（同行 `; mrd`、`; mwr`、`source`、`fpga`、非 `:3146` `connect`）及跨窗读越界。
   - 新增哈希锁定 `bringup` 子命令；在 `t510_safe_xsdb.py` 与 `af_sync_multich.py`（`Gate 0a`）间共享全局 `flock`（`AF_JTAG_LOCK_PATH` / `/tmp/af_jtag_3146.lock`），进程卫生检查置于持锁后执行且 `--dry-run` 同样受锁约束；若子进程强杀后仍未回收，保持持锁以阻止后续工具触发并发 DAP 锁死。
3. **全 16 路有效 ADC 子块校准读回（`tcl/t510_r4_8t8r_bringup.tcl` `2d84f29024942230…`）**：
   - 保留 LMK `PLL1/PLL2` 轮询、`CAL_MODE1 (0x168=0x2)` 与 PLL 主从序（`DAC_T2`/`ADC_T1` 优先）初始化；在 `bringup` 末尾对全部 4 个 ADC Tile × 4 个子块（`B0..B3`，共 16 个有效子块）逐一回读校验 `0x154`（bit 2 奈奎斯特二区）与 `0x168`（`& 0x3 == 2`）以及 `COMMON_STATUS`（主 tile 掩码 `0xF`、从 tile 掩码 `0x7`），任一失配即报错退出。
   - 只读实板 `python3 scripts/t510_safe_xsdb.py rfdc-dump` 已确认当前在线板卡全部 16 个 ADC 子块均为 `NYQ=0xD44F (bit2=1)`、`CALMODE=2`，且主 PLL `ADC_T1`/`DAC_T2` 锁定正常。Tile 1 残余固定镜像继续作为独立射频质量项记录。
4. **全套离线回归、D0 刷新与新冻结候选预检**：
   - 离线套件全部通过：`test_t510_safe_xsdb.py` **10/10 PASS**、`test_capture_staging.py` **7/7 PASS**、`test_a3_epoch450_guards.py` **15/15 PASS**、`test_a3_epoch460_reconciliation.py` **9/9 PASS**、`test_af_sync_multich.py` **72/72 PASS**、`node --test tests/*.test.mjs` **37/37 PASS**。
   - D0 全量刷新通过（`guard-test 19/19`、`stop-test`、`replay 4ch/8ch`、`dma-test`、`status` `blockers=[]`）。
   - 新冻结候选目录：`/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-01`（符号链接原 `0xAF510008` 位流 `c5ddbd8d054d0d38…`、`field/capture_600s_thermal_diag.sh` `021616a7c55ee414…`、`a3-short-signoff.json` `bb9f8af523269ca6…`）。
   - 双预检均退出 `0`：`node scripts/agent-brief.mjs --before A3-60S /home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-01`（exit `0`）、`--before A3-300S`（exit `0`）；针对新候选跑通 `test_a3_600s_entry_and_manual_stop.py` **17/17 PASS**（含 5/5 预设备拒绝用例：缺授权、目标目录已存在、缺签核、哈希不符、D0 过期）。

### 10.2 Epoch 467 60 s 实板回归验收（新冻结候选入口）
- **原始证据目录**：`/home/dingjl/apertureforge/build/gem-diag-60s-epoch467-hardened-20261218-01`
- **整轮结论**：**`34/34 BOARD PASS`**（`failed_checks=[]`、`abort_reasons=[]`、`restart_inhibited=false`）。
- **核心指标**：
  - 全链路四段守恒：`4,800,000 == 4,800,000 == 4,800,000 == 4,800,000`（`600,000` 个完整八路时刻、`incomplete_timestamps=0`、`bridge_drop=0`、`bridge_inflight_residual=0`、`fcs_and_udp_errors=0`、`seq_gaps_b0=0`）。
  - 双向 RS-FEC 与链路：T510 RX `corr=0 / uncorr=0 / align_lost=0`、KU5P RX `corr=0 / uncorr=0`。
  - 主机与 `/dev/shm` 暂存：`host_stall_classification="none"`（`max_user_gap_ms=0.138 ms`、`max_read_dur_ms=2.856 ms`、`max_gap_ms=2.878 ms`、`ring_hwm=271`、`overruns=0`）；`HostProcTracer.max_nr_dirty=719` 页（`2.81 MiB`）、`max_nr_writeback=1` 页；停机确认后 8 个文件（含 3×3 GiB 切片）在 `22.0688 s` 内完成搬迁及搬迁前/后 SHA-256 校验（`8/8 verified=true`、`move_errors=[]`、`stage_dir_cleaned=true`）。
  - 切片 `SHA256SUMS`（`slice_ring_drops=0`、`3/3 ok=true`）：
    - `start.bin`: `31917b68f3b58e75d4d6086ede98379704322cca945a6e6a7dc74295987351a8`
    - `mid.bin`: `6e90cb4fed3a641ce5209254e32af1d2f9bd8f576cb7d844b897646e1f4323e5`
    - `end.bin`: `67802a24f2c3cd4a8a153cd39c9c79d0f2591aebc509b2eda208fbfdc6a47663`
  - PL SYSMON：`32.08 → 59.13 °C`、`VCCINT 0.8247–0.8466 V`（23 采样，无热/压越限）。
  - 停测后主机与板卡终态：`af.py doctor` 返回 `HOST_IDLE / refcnt=0 / poll_mode=0 / blockers=[]`；`t510_safe_xsdb.py status` 返回 `0x0C=0xAF510008`、`0x00=0x01D30080`（空闲）、`0x34=0x00000000` (`DAC_CTRL=0`)、`0x64=0x00000001` (`LPM`)、`0x54/0x58/0x60=0`、`dap_locked=false`；`/dev/shm` 零残留。
- **600 s 正式热测待启动命令**（待用户明确确认现场值守与 600 s 授权后执行；1,800 s 继续暂停；`DETECTOR NOT VERIFIED`；光模块壳温与整板 12 V 功率允许记为未测）：
  ```bash
  LIVE_THERMAL_DIAG_AUTHORIZED=1 /home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-01/field/capture_600s_thermal_diag.sh --epoch 468
  ```

---

## 十一、Epoch 468 600 s 实板热测结果与归因（2026-12-18 11:50 CST · `BOARD DIAGNOSTIC FAIL` 于 551.0222 s）

获用户明确授权后，使用新冻结候选 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-01/field/capture_600s_thermal_diag.sh --epoch 468` 执行唯一一次 600 s 实板热测（未自动重试）。

- **原始证据目录**：`/home/dingjl/apertureforge/build/gem-thermal-600s-epoch468-20261218-01`
- **整轮结论**：**`BOARD FAIL`（`20/34` checks 通过，提前安全停机，未自动重试）**。1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`；双端 QSFP28 壳温与整板 12 V 功率记为未测。
- **两项历史主机/射频根因已在 558 s 长窗口下彻底验证消除**：
  1. **八路射频签名 100% 全通（含 `ch=3`）**：实收全部 `44,639,412` 帧（`5,579,925` 完整八路时刻，`ch=3` 占 `5,579,926` 帧）经受 `25,000` 冻结门槛检验，**`rf_stimulus_failures = 0`（8 路全 0 失败）**（`formal_a3_rf_signatures_ok` 仅因提前停机总帧数 `< 48,000,000` 未通过）。
  2. **主机脏页风暴与桥丢帧彻底归零**：558 s 全程 `ku5p_bridge_drop = 0`、`overruns = 0`、`inter_read_pause_count = 0`、`unattributable_drops = 0`、`HostProcTracer.max_nr_dirty = 372` 页（`1.45 MiB`）、`max_user_gap_ms = 0.215 ms`。`/dev/shm` 暂存在停机确认后 `15.0211 s` 内完成 8 个文件（含 `start.bin` `5cae44b5…`、`mid.bin` `d6fd95f5…` 各 3.0 GiB 及 `anomaly_window.bin` 513 帧）的搬迁与搬迁前/后 SHA-256 校验（`8/8 verified=true`、`stage_dir_cleaned=true`）。
- **唯一物理故障（551.0222 s 双向 100GbE 瞬时失锁，跨过原 353 s 与 526 s 点后复现同类特征）**：
  - **首错与时间轴**：前 `551.06 s` 期间双向 FEC 均为 `0/0`、零失锁；在样点 **`FAULT_FIRST_SIDX = 5,510,222`（`551.0222 s`）** 突发单次 CMAC 失锁（`link_fault_stat=0x0001000d`、`align_lost_cnt=1`、`dp_rst_sticky=false`），持续 **`3.430388 ms`（`1,105,496` 拍）**。
  - **双向计数精确守恒**：源端实发 `44,639,416` 帧（源 FIFO 丢弃 `240` 帧），KU5P `udp_rx_ok = 44,639,416`、`fcs_and_udp_errors = 4`、`bridge_in = bridge_out = frames_good = 44,639,412`（`bridge_drop = 0`、`in_window_missing_frames = 4`、`unattributable_drops = 0`、`early_stop_uncovered_frames = 3,360,584`）；首错帧 `frame=44081803`（`sidx≈5,510,225`）与 `FAULT_FIRST_SIDX` 精准对应。双向不可纠 FEC 同时跳变为 **T510 RX `0/7`** 与 **KU5P RX `0/3`**（`corr` 均保持 `0`）。
  - **温压与停机确认**：失锁前后 PL SYSMON 平稳维持在 `65.53–65.63 °C`、`VCCINT 0.8249–0.8257 V`（全轮 `max_temp_c = 65.94 °C`、`min_vccint_v = 0.8241 V`，均未触及 `75 °C` / `0.820 V` 门限）。监控捕获锁存故障后于 `5.106 s` 内完成安全停机并回读确认 `CTRL=0x01d40080`、`DAC_CTRL=0`、`restart_inhibited=false`；停测后 `af.py doctor` 为 `HOST_IDLE / refcnt=0 / poll_mode=0`，`t510_safe_xsdb.py status` 为 `0xAF510008 / LPM=1 / dap_locked=false`，`/dev/shm` 零残留。
- **现有证据支持的归因与下一步方向**：
  - **深度跨轮复核（Epoch 405 @ 522.1 s / Epoch 460 @ 352.68 s / Epoch 468 @ 551.02 s）**：
    - 三轮失锁前均连续 `352–551 s`（$>6\times 10^{10}$–$10^{11}$ 个 RS-FEC 码字）保持**双向可纠 FEC `corr = 0`**，且 DFE（Epoch 405）与 LPM（Epoch 460/468）复现了完全同构的 `3.43–3.74 ms` 瞬时失锁（Epoch 460/468 均为 `0x5C = 0x03D540FF`，`sticky.remote_fault = false`、`sticky.gt_rxbuf_err = true`、`rsfec_lane_err_mask = 0`、`dp_rst_sticky = false`，T510/KU5P 不可纠 FEC 均为 `7/3`）。
    - `t510_cmac_rsfec_wrapper.v` 核实 `rxusrclk2` 已正确接自 `rxoutclk_out[0]`；`anomaly_window.bin` 逐帧分析证实 `sidx=5,510,222` 失锁后通道 FIFO 缓存 4 时刻（`5,510,223..5,510,226`），3.43 ms 恢复发包瞬间产生 4 帧 `fcs_and_udp_errors` 与 `KU5P fec_uncorr=3`，随后跳过 30 时刻（`240` 帧 = `r3_fifo_drops`）。
    - 对比同链路同吞吐的 `2T8R 600 s`、`CH3/CH4 600 s`（均零失锁）及 `Epoch 460 (68.05 °C → 353 s)` vs `Epoch 468 (65.94 °C → 551 s)`，故障强绑定 **T510 满载 8T8R 高功耗与高温平台期**，并已彻底排除主机 DMA、脏页、RFDC、逻辑复位与稳态眼图劣化；核心嫌疑收敛为 **T510 端 QSFP28 光模块热/CDR/3.3 V 轨瞬态** 与 **T510 12 V 供电/板载 DC-DC 满载压降（PL `VCCINT` 满载跌至 `0.8237–0.8241 V`）**。
  - **面向保留 100G 光模块的可实施方案（不要求改用无源 DAC 铜缆；实验室稳压源上限 3 A 不可直带满载，现场备有 12 V / 6.67 A 电源）**：
    1. **优先零 RTL 改动**：核对现用电源铭牌与接口极性/规格后，按电源规程评估换用 `12 V / 6.67 A`（80 W，微相曾确认支持 `12 V / 6 A` 档，先待机再 60 s 短测后 600 s）并将风道定向覆盖 T510 QSFP28 光模块笼子与板载供电区。
    2. **免重综合降功耗与微调**：在 `bringup` 中下调 8 路 DAC VOP（当前默认满额 ~20 mA，回环幅度为门槛 32–40 倍）降低 RFDC 模拟功耗与发热；必要时利用 `0xAF510008` 内置 CSR `0x64` 在线微调 GTY TX EQ。
    3. **工程级可观测补齐（小改 RTL）**：在 T510 增加 QSFP28 I2C DOM/DDM 只读监测（壳温、3.3 V、光功率、告警位，解决当前 `qsfp_0_intl` 恒低不可见问题）与 GTY `rxbufstatus` 逐 lane / `qpll0lock` 锁存。
    4. **模块升级备选**：若供电与散热改善后现用商用光模块（0–70 °C）仍偶发抖动，改换工业级（-40–85 °C）100GBASE-SR4 光模块继续保持光纤架构。
