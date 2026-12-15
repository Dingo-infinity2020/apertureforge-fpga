# A 恢复清单 CH8 同步实板冲顶报告（2T8R 八路 60 秒 + 600 秒，2026-12-15）

- **形态与范围界定（务必明确）**：本次 CH8 为 **`2T8R`（物理 2 路 DAC 发射回放 `dac_mask=0x03` + 数字 8 路全带宽 DSP/100GbE/KU5P/XDMA 接收处理 `ch_mask=0xff`）**，不是完整物理 `8T8R`（不含 8 路独立物理 DAC 发射功率与 8 路模拟回环，`DETECTOR NOT VERIFIED`），不能直接宣称 `A SYSTEM PASS`。
- **用户决策与双轨判据**：用户要求暂跳过 `CH7` 直接冲顶 `CH8`，沿用双轨判据：
  - **`HW_POWER_LINK_PASS`（供电、热稳与硬件链路）**：**PASS（60 s 与 600 s 双窗全过，五项逐帧守恒恒等式全部精确成立）**。
  - **`HOST_E2E_ZERO_DROP`（主机端到端零丢帧）**：另案专项收口；少量丢帧 100% 归因于主机单队列同步 `read()` 调度抖动导致的 KU5P `bridge_drop`。

## 1. CH8 60 秒短窗（`a_rec_ch8_60s`，`epoch=28`）

- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch8-60s-20261215-01`
- **硬件与五项守恒**：`T510_TX 5,000,442 == KU5P_RX 5,000,442 == BR_IN 5,000,442`；`BR_OUT=4,798,624`（`%16=0`，`OUT-RX=11<16`）；`BR_DROP=201,688`；`FIFO_RES=130`；`KU_GAP == RX_GAP == 139`；`T510 drops = FCS = FEC_corr = FEC_uncorr = frames_bad = 0`；`active_rf_mask=0x00ff`。
- **主机校验与归因**：`4,798,613 / 4,800,000` 帧（`38.54 GB`，`612.62 MB/s`），主机同步读抖动丢 `1,387` 帧（`0.029%`）。
- **SYSMON（14 点）**：`T_C = 31.16 °C ~ 55.58 °C`；`VCCINT = 0.8384 V ~ 0.8486 V`。
- **停机与内核回收**：`safe_stop` `CTRL=0x001c0080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`、`restart_inhibited=false`。

## 2. CH8 600 秒长窗（`a_rec_ch8_600s`，`epoch=29`）

- **证据目录**：`/home/dingjl/apertureforge/build/af-sync-ch8-600s-20261215-01`
- **硬件与五项守恒**：`T510_TX 48,199,600 == KU5P_RX 48,199,600 == BR_IN 48,199,600`（10 分钟、`387.14 GB` 发包 100% 逐包守恒）；`BR_OUT=47,983,536`（`%16=0`，`OUT-RX=6<16`）；`BR_DROP=215,934`；`FIFO_RES=130`；`KU_GAP == RX_GAP == 1,183`；`T510 drops = FCS = FEC_corr = FEC_uncorr = frames_bad = 0`；`active_rf_mask=0x00ff`。
- **主机校验与归因**：`47,983,530 / 48,000,000` 帧（`385.40 GB`，`612.58 MB/s`，`overruns=0`，`short_reads=0`，`inflight_at_exit=0`），主机同步读抖动丢 `16,470` 帧（`0.034%`，`max_gap_ms=6.151 ms`）。
- **SYSMON（44 点）**：`T_C = 36.46 °C ~ 63.47 °C`（距 `85.0 °C` 保护上限余量 `21.5 °C`）；`VCCINT = 0.8364 V ~ 0.8478 V`（距 `0.80 V` 下限余量 `36.4 mV`）。
- **停机与内核回收**：`safe_stop` `CTRL=0x001d0080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`、`restart_inhibited=false`。

## 3. CH1 → CH3 → CH4 → CH6 → CH8 供电与热稳总表

| 路数与窗口 | 硬件吞吐 | 峰值 `T_C`（上限 `85 °C`） | 最低 `VCCINT`（下限 `0.80 V`） | 硬件链路错 (`T510/FCS/FECU`) | 主机侧归因丢帧率 |
| --- | --- | ---: | ---: | --- | ---: |
| `CH1 300 s` | `76.6 MB/s` | `38.08 °C` | `0.8461 V` | `0 / 0 / 0` | `0.000%` |
| `CH3 600 s` | `229.8 MB/s` | `45.07 °C` | `0.8436 V` | `0 / 0 / 0` | `0.00022%` |
| `CH4 600 s` | `306.4 MB/s` | `48.71 °C` | `0.8423 V` | `0 / 0 / 0` | `0.00134%` |
| `CH6 300 s` | `459.5 MB/s` | `55.02 °C` | `0.8397 V` | `0 / 0 / 0` | `0.024%` |
| `CH8 600 s` | `612.6 MB/s` | `63.47 °C` | `0.8364 V` | `0 / 0 / 0` | `0.034%` |

- **供电阶梯结论**：T510（2T8R 满载至 8 路数字 DSP + 100GbE `613 MB/s` 连续 10 分钟）供电与散热完全过关，无过温、无跌压、无任何 100GbE/T510/KU5P 硬件丢包或误码，且全过程零 Linux AIO、内核零挂死。
