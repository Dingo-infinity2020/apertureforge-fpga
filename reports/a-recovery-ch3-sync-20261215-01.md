# A 恢复清单 CH3 同步实板首轮报告（2026-12-15）

- **用户决策记录**：用户明确要求**跳过 `CH2` 直接推进 `CH3`**。
- **结论**：`CH3`（三路 `ch_mask=0x07`，1,000 点/路，10 kHz，600 秒连续采集 + 卸载观察）**FAIL（未打勾）**——**硬件发包、100GbE 链路、热/供电与安全停机 100% 正常**，但在主机侧同步 `read()` 上发生 **2 次缺号（共丢 40 / 18,000,000 帧，`2.2 ppm`）**，根因已由 `GAP_EVENT` 与 KU5P 计数器交叉锁定。
- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch3-600s-20261215-01`
  - 汇总：`a_rec_ch3_600s_multich_summary.json`
  - 校验：`a_rec_ch3_600s_rx.json`
  - 遥测与 `GAP_EVENT`：`a_rec_ch3_600s_reader.stderr.log`

## 1. 全链路对账

| 观测点 | 实测结果 | 判定 |
| --- | --- | --- |
| T510 TX 发包 (`0x80080020`) | `18,074,814` 帧，`fifo_drops=0`，`CMAC=0x00000007` | PASS |
| KU5P 100GbE RX & Bridge IN | `udp_rx_ok=18,074,814 == bridge_in=18,074,814`（100% 守恒），`fcs_and_udp_errors=0`，`fec_corr=0`，`fec_uncorr=0` | PASS |
| 主机同步读 (`af_xdma_sync_read`) | `good=17,999,960 / 18,000,000`（`144.576 GB`，`229.80 MB/s`），`frames_bad=0`，`overruns=0`，`short_reads=0`，**`seq_gaps=2`**，`max_gap_ms=5.070` | FAIL（主机侧抖动丢 40 帧） |
| 主机逐拍校验 (`af_a0_verify`) | `complete_timestamps=5,999,986`，`incomplete_timestamps=1`，`timestamp_jump_errors=2`，`first_anomaly=seq_gap_exp=293234_got=293253` | FAIL |
| T510 SYSMON（39 次采样） | `T_C = 33.51 °C ~ 45.07 °C`（停机回读 `43.47 °C`）；`VCCINT = 0.8436 V ~ 0.8488 V` | PASS |
| 卸载冷却观察（停机后 ~90 s） | `CTRL=0x00160080`，`pkts=18,074,814` 保持静止，`drops=0`，`T_C` 回落至 `33.65 °C`，`VCCINT=0.8479 V` | PASS |
| 停机与内核回收 | `safe_stop` `CTRL=0x00160080`，采后 `af.py doctor` `HOST_IDLE`，`refcnt=0`，`readers=[]`，`restart_inhibited=false` | PASS |

## 2. 根因定量定位

- KU5P PCIe bridge FIFO 深度为 `128` 帧：
  - 在 `CH1`（`10,000 fps`）下可吸收 **`12.8 ms`** 主机读停顿，因此 `CH1 300 s` 零丢帧通过。
  - 在 `CH3`（`30,000 fps`）下仅可吸收 **`4.27 ms`** 主机读停顿。
- `af_xdma_sync_read` 当前为**单线程同步 `read(128 KB)`（队列深度=1，每次 16 帧 / `0.533 ms`）**、未绑核且普通优先级 `SCHED_OTHER`，且 `xdma` `poll_mode=0`：
  - 本次 600 秒共记录 14 次 `> 3.0 ms` 的 `GAP_EVENT`（含以 `10.24 s` 周期出现的 `3.01–3.73 ms` 抖动，均 `< 4.27 ms`，未丢帧）。
  - 仅在 2 次超过 `4.27 ms` 的尖峰处（`t=+9.77 s` 丢 `19` 帧；`t=+325.79 s` 实测 `GAP_EVENT idx=13 gap_ms=5.070 ms`，超出 `0.80 ms` 丢 `21` 帧）触发 KU5P `bridge_drop`。
- **关键工程结论**：若不消除主机同步读的 `3–5 ms` 调度/唤醒抖动，后续 `CH4`（FIFO 缓冲仅 `3.20 ms`）和 `CH8`（仅 `1.60 ms`）必然无法在单队列同步 `read()` 下实现长窗零丢帧。

## 3. 下一步建议（均严格零 Linux AIO）

1. **优先低成本验证（不改驱动/不改读数器代码）**：给 `af_xdma_sync_read` 绑核并提升调度优先级（如 `taskset` + `nice`/`chrt`），同时排查 81 上 `10.24 s` 周期 `3.1 ms` 抖动源（CPU 调频 `powersave`、后台服务或中断亲和性），先做 60 s 三路短窗对比 `max_gap_ms`。
2. **若仍需更深主机缓冲（需 Codex 或用户审批代码变更）**：评估将 `xdma` 切至 `poll_mode=1`（消除 IRQ 唤醒抖动）或在 KU5P 侧/读数器侧增大单次 EOP 批次与安全零-AIO 流水深度。

## 4. 路线变更与供电/硬件链路复核结论（用户授权）

- **用户路线决定（2026-12-15）**：用户明确要求本轮优先聚焦并完成 **CH1–CH8 供电与硬件链路阶梯测试**，容忍**严格归因于主机侧同步读调度抖动**的少量 KU5P bridge 丢帧，并授权 Gemini 替 Codex 复核本次路线变更。
- **双轨判据**：
  - **`HW_POWER_LINK_PASS`（供电与硬件链路）**：**PASS**（`T510 TX_PKTS 18,074,814 == KU5P udp_rx_ok == bridge_in`，`drops=0`，`fcs_and_udp_errors=0`，`fec_uncorr=0`，`SYSMON T_C 33.51–45.07 °C` / 冷却 `33.65 °C`，`VCCINT 0.8436–0.8488 V`，`frames_bad=0`，`safe_stop` 回读 `0x00160080`，`HOST_IDLE` / `refcnt=0`）。
  - **`HOST_E2E_ZERO_DROP`（主机端到端零丢帧）**：**未通过（主机侧另案跟踪）**，归因 100% 锁定在主机侧同步 `read()` `5.070 ms` 抖动触发 KU5P `bridge_drop`（丢 `40 / 18,000,000` 帧，`2.2 ppm`），待供电阶梯全部测完后专项收口。
