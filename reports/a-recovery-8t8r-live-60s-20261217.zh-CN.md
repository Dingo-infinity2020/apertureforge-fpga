# 物理 8T8R 实板上电、4/6 路短观与 8 路正式 60 秒验收报告（2026-12-17）

- **候选目录**：`/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj`
- **T510 位流**：`t510_board_r4_8t8r_top.bit`（`ENG_VERSION = 0xAF510007`，`CAP_INFO = 0x08080001`）
- **KU5P 复核**：`usr_access = 0xaf000016`（未重烧 KU5P）
- **板端外部供电量测**：用户明确确认当前无板端输入量测，暂不使用外部功率计；本报告以 T510 SYSMON 内部温度与 `VCCINT` 遥测作为热压观测依据。

## 1. T510 上电初始化结果

使用冻结脚本 `field/bringup_t510.tcl` 通过 XSDB（Vivado 2025.1）仅操作 T510：

- `ENG_VERSION = 0xAF510007`，`CAP_INFO = 0x08080001`
- `LMK_POST`：`reg6=0x20 reg182=0x06 (PLL1=1) reg183=0x06 (PLL2=1)`
- `RFDC`：`DAC_T0..T3`、`ADC_T0..T3` 全部 `CURRENT_STATE=15`
- `RFCLK_METER`：`384.002 MHz`
- `CMAC_STAT`：`0x00000007`（`rx_aligned=1 tx_ok=1 rx_ok=1`），`CMAC_TX_UDP = 0`

## 2. 4 路、6 路短观与 8 路正式 60 秒实测汇总

| 项目 | 4 路短观 (`epoch 401`) | 6 路短观 (`epoch 402`) | 8 路正式 60 秒 (`epoch 403`) |
|---|---:|---:|---:|
| **运行标签** | `af-sync-8t8r-ch4-obs-20261217-01` | `af-sync-8t8r-ch6-obs-20261217-01` | `af-sync-8t8r-60s-20261217-01` |
| **脚本总判** | `FAIL` (`ku5p_after_ok, stop_drain_verified`) | `FAIL` (`ku5p_after_ok, stop_drain_verified`) | **`PASS`**（32/32 全过） |
| **模式** | 非 `--formal-a3` 短观（10 s） | 非 `--formal-a3` 短观（10 s） | 冻结 `field/capture_60s.sh`（`--formal-a3`） |
| **实收好帧 / 坏帧** | `400,000 / 0` | `600,000 / 0` | **`4,800,000 / 0`** |
| **完整 / 不完整时刻** | `100,000 / 0` | `100,000 / 0` | **`600,000 / 0`** |
| **sample_idx 范围** | `0..99999` | `0..99999` | **`0..599999`** |
| **通道掩码** | `0x000f` | `0x003f` | **`0x00ff`** |
| **KU5P `bridge_in / out / drop`** | `598,544 / 400,000 / 198,186` | `896,886 / 600,000 / 296,528` | **`4,800,000 / 4,800,000 / 0`** |
| **桥接残余 `inflight_residual`** | `None` | `None` | **`0`** |
| **FCS/UDP / FEC_corr / FEC_uncorr / seq_gap** | `0 / 0 / 0 / 0` | `0 / 0 / 0 / 0` | **`0 / 0 / 0 / 0`** |
| **射频签名校验** | 短观未启用 `--formal-a3` | 短观未启用 `--formal-a3` | **`4,800,000 / 0` 失败** |
| **实际耗时 / 速率 / 吞吐** | `9.999389 s` / `40002.44 pps` | `9.999527 s` / `60002.84 pps` | **`59.999501 s` / `80000.67 pps` / `612.8 MB/s`** |
| **SYSMON 温度范围 (°C)** | `34.86–44.59` | `36.58–47.32` | **`35.74–60.3`** |
| **SYSMON VCCINT 范围 (V)** | `0.8414–0.8477` | `0.839–0.8477` | **`0.836–0.8478`** |

### 短观 `FAIL` 说明（4 路 / 6 路）

4 路与 6 路短观在窗内无丢包、无误码、无失锁、无复位且停机后 `DAC_CTRL` 归零、`restart_inhibited = false`。脚本报告 `ku5p_after_ok` 与 `stop_drain_verified` 为 `FAIL`，原因是短观未启用 `--formal-a3`，不会写入 `0x50` 末样本精确停发寄存器；主机收满定长帧后 T510 继续发包至下发停机，产生停读后桥接丢包和未排空残余。正式 8 路 60 秒启用 `--formal-a3` 后，源端精确停在 `4,800,000` 包，`bridge_drop = 0`、`bridge_inflight_residual = 0`。

## 3. 8 路正式 60 秒原始证据（Codex 复核）

- `/home/dingjl/apertureforge/build/af-sync-8t8r-ch4-obs-20261217-01/af-sync-8t8r-ch4-obs-20261217-01_multich_summary.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-ch6-obs-20261217-01/af-sync-8t8r-ch6-obs-20261217-01_multich_summary.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-01/af-sync-8t8r-60s-20261217-01_multich_summary.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-01/af-sync-8t8r-60s-20261217-01_rx.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-01/sysmon_live.jsonl`

## 4. 下一步

- 启动独立 **8 路正式 300 秒** 窗口（`epoch 404`，`24,000,000` 帧 / `3,000,000` 个完整 8 路时刻，`--formal-a3`），通过后再推进 `1,800` 秒正式长跑。
