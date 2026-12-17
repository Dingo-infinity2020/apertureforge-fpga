# A1–A3 物理 8T8R 实板联调与长跑根因报告（2026-12-16）

- **状态**：`BOARD PARTIAL_PASS`（10s / 60s #2 / 300s `PASS`；60s #1 仅 `fec_uncorr=3` 失败；1,800s 在 950.47s 安全停机，查出 100G 瞬断清零 `sample_idx` 根因）
- **固件与现场配置**：
  - T510：`t510_board_r4_8t8r_top.bit`（`ENG_VERSION=0xAF510005`, `CAP_INFO=0x08080001`, SHA-256 `ea7761e242444b045cf019ec98e67d03813aabae77e77a91b09c6d635e3d403a`）
  - KU5P：`0xAF000016`（`vio_cmd=0x618c00`）
  - 主机接收：同步读候选 E `/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf/af_xdma_sync_read`，NUMA 1 绑核（`--numa-node 1 --reader-cpus 26 --verifier-cpus 28`）
  - 模拟回环：8 路 SMA 回环各串联两枚 `5 dB` 衰减器（共 `10 dB`），无外置整板输入功率表（仅板内 SYSMON 遥测）

## 1. 分级实板验收结果

| 窗口 | 目录（81） | 结论 | 收帧 / 坏帧 / 断号 | 吞吐 | KU5P 守恒 & 误码 | 8 路 RF 签名 (`100..800`) | SYSMON (°C / V) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `10s` (`epoch=51`) | `/home/dingjl/apertureforge/build/af-sync-8t8r-10s-formal-20261216-05` | **PASS** | `800,000 / 0 / 0` | `612.82 MB/s` | `diff=0`, 残余 `358`, `fec_uncorr=0` | `8/8` 路 0 失败 | `39.46–54.91` / `0.8374–0.8474` |
| `60s #1` (`epoch=52`) | `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-formal-20261216-01` | FAIL (`ku5p_after_ok`) | `4,800,000 / 0 / 0` | `612.80 MB/s` | `diff=0`, 残余 `358`, **`fec_uncorr=3`** | `8/8` 路 0 失败 | `38.73–64.08` / `0.8359–0.8478` |
| `60s #2` (`epoch=53`) | `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-formal-20261216-02` | **PASS** | `4,800,000 / 0 / 0` | `612.80 MB/s` | `diff=0`, 残余 `358`, `fec_uncorr=0` | `8/8` 路 0 失败 | `41.91–64.16` / `0.8362–0.8481` |
| `300s` (`epoch=54`) | `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-formal-20261216-01` | **PASS** | `24,000,000 / 0 / 0` | `612.79 MB/s` | `diff=0`, 残余 `358`, `fec_uncorr=0` | `8/8` 路 0 失败 | `41.46–71.43` / `0.8351–0.8470` |
| `1,800s` 试跑 (`epoch=55`) | `/home/dingjl/apertureforge/build/af-sync-8t8r-1800s-formal-20261216-01` | FAIL (950.47s 中断) | `76,037,456 / 0 / 0` | `612.79 MB/s` | `udp=in=out=76,037,456`, **`fec_uncorr=3`** | `8/8` 路 (`9,504,682` 帧/路) 0 失败 | `44.63–73.72` / `0.8348–0.8471` |

注：`scripts/af_sync_multich.py` 本轮已修复 `run_sync_multich()` 内 `physical_dac_banks` 与 `rf_loopback_comb` 透传缺失，离线回归 `test_af_sync_multich.py` `30/30 PASS`。

## 2. 1,800s 试跑（950.47s）与温度、根因排查

1. **温度平台实测（219 个 SYSMON 采样点）**：
   - `t=2.6s` `50.09 °C` → `t=134.6s` `62.57 °C` → `t=323.5s` `70.50 °C` → `t=449.4s` `72.02 °C`；
   - `t=450s..1016s` 稳定在 **`71.21–72.55 °C`**（峰值 `73.72 °C`），`VCCINT` 稳在 `0.835–0.836 V`，距离 `85.0 °C` 停机门限有 `>11 °C` 裕度。
2. **`timestamp_jump_errors=1` 根因（发生于 `frame=73,860,384` / `~923.25 s`）**：
   - `rx.json` 记录 `first_anomaly: frame=73860384: timestamp_jump prev=9232547 got=0`（随后继续递增至 `272133`）。
   - 核对 RTL：`rtl/t510_board_r4_8t8r_top.sv:507` 为 `mux_enable_tx <= tx_en_sync && stat_rx_aligned_r`，且 `rtl/t510_r4_icd_mux8.sv:141–143` 为 `if (!en_ch) ch_frame_idx <= 64\x27d0`。
   - 因此 **100GbE 链路在 `923.25 s` 发生 `fec_uncorr=3` 并伴随 `stat_rx_aligned_r` 瞬断**，拉低 `enable` 将 `ch_frame_idx` 清零（`seq_num` 未清零故 `seq_gaps_b0=0`）。
3. **停机原因**：
   - `950.47 s`（`16:13 CST`）因排查温度另开 `xsdb` 与脚本内 `monitor_poll` 抢占同一 `hw_server`/PSU JTAG 通道，导致 `monitor_cmd_failed:rc=1` 并触发安全停机；`DAC_CTRL` 正常归零、`restart_inhibited=false`。

## 3. 待 Codex 审阅与下一步建议

1. **物理检查**：核查 T510 ↔ KU5P 100G QSFP28 光模块/线缆插接与局部风冷，消除热态偶发 `fec_uncorr=3`。
2. **软件安全加固**：将 `af_sync_multich.py` 默认热保护阈值由 `85.0 °C` 收紧至 `78–80 °C`，并由 `monitor_poll` 直接落盘 `sysmon_live.jsonl` 以杜绝 JTAG 并发冲突。
3. **RTL 改进评估**：考虑 `t510_r4_icd_mux8.sv` 将 `ch_frame_idx` 清零条件与 `stat_rx_aligned_r` 瞬断解耦（仅在软件 `tx_en`/`dsp_rst` 时清零），避免链路瞬断重置样本时标。
