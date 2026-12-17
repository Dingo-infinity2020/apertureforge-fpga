# 物理 8T8R 60 秒主机余量加固与 A3 原始切片闭环实板报告（2026-12-17）

- **执行写者**：AGY（全部操作于 Ubuntu 81 `10.204.14.125` 本机执行）
- **固件组合**：T510 `0xAF510007`（签核目录 `/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj`，`CAP_INFO = 0x08080001`）+ KU5P `0xAF000016`（`/home/dingjl/apertureforge/build/af-ku5p-r5-bridge-4p5m-hybrid-20261215`，未重烧）
- **主机冻结产物**：`/home/dingjl/apertureforge/build/agy-sync-host-20261217-03`
  - `af_xdma_sync_read`：`6f9bafc2eeb6808c327785b6f13f9233a251fe248f8423995196d7621feb3ca7`
  - `af_a0_verify`：`c3a87bfe4b29bbf6c9c0f6b41da64b0f51e955f6fdff282ccd1ebcdc5147c504`
- **通过运行标签**：`af-sync-8t8r-60s-20261217-04`（`epoch 407`，`--formal-a3 --slice-sec 5`）
- **对照失败标签（保留留痕）**：`af-sync-8t8r-60s-20261217-03`（`epoch 406`，暴露三项根因后保留原件）
- **总判**：**`BOARD PASS`（`33/33` 检查全过，含 `slices_verified = True`）**；无真实 KIDs 器件测试，保持 **`DETECTOR NOT VERIFIED`**。

## 1. 复测前后对比（`-03` 根因定位 → `-04` 闭环通过）

| 维度 | `-03`（epoch 406，FAIL） | `-04`（epoch 407，**PASS**） | 根因与修复 |
|---|---|---|---|
| **总检查项** | `FAIL` | **`33/33 PASS`** | 三项根因逐一闭环 |
| **端到端守恒** | `4,799,966 / 4,800,000`（`bridge_drop=34`） | **`4,800,000 / 4,800,000`（`bridge_drop=0`）** | 后台 Vivado 绑核至 NUMA 0，NUMA 1 专供 XDMA |
| **主机用户态读抖动** | `max_user_gap_ms=0.156 ms`，`ru_nivcsw=41` | **`max_user_gap_ms=0.100 ms`，`ru_nivcsw=1`** | `--watchdog-thread --mlock --reader-cpu 24 --writer-cpu 26`，1 MB 管道 |
| **读耗时 `<0.25 ms` 占比** | `99.90%`（`299,687 / 299,998`） | **`99.93%`（`299,798 / 300,000`）** | `cpu_migrations=0`，`ring_hwm=335 / 16,384` |
| **A3 5 s×3 原始切片** | `slice_ring_drops=925,211`（内联标量 SHA 占核） | **`slice_ring_drops=0`，3×3.0 GiB 齐全** | 改 `--slice-no-hash`（16,384 槽/4 MB 缓冲）+ 双核 `28,30` + 停后硬件 `sha_ni` `sha256sum` |
| **SYSMON 热压监测** | PS SYSMON `0xFFA50800` 冷启冻结于 `25.07 °C` | **PL SYSMON `0xFFA50C00/04` 实时刷新** | 改读实时 PL SYSMON：`35.32 → 61.50 °C`，`VCCINT 0.8476 → 0.8245 V` |
| **KU5P 链路与误码** | `fec_corr=0, fec_uncorr=0, fcs=0` | **`fec_corr=0, fec_uncorr=0, fcs=0, seq_gap=0`** | `t510_tx = udp_rx_ok = bridge_in = bridge_out = 4,800,000` |
| **8 路射频签名** | `4,799,966 / 0` 失败 | **`4,800,000 / 0` 失败** | `min_mag = 500.00`，`active_rf_mask = 0x00ff` |
| **停机恢复** | `DAC_CTRL=0`，`restart_inhibited=false` | **`DAC_CTRL=0`，`restart_inhibited=false`，`post_doctor_idle=true`** | 停机即回落至 `53.51 °C / 0.8459 V` |

## 2. A3 起/中/末 5 秒原始数据切片与 SHA-256 索引（`-04`）

- 目录：`/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/slices/`
- `start.bin`（`sample_idx 0..49,999`，`400,000` 帧，`3,212,800,000` B）：`5484d212d28907303ab4d1249528c20f2c9383aa839879f1f8e1594aead33ec0`
- `mid.bin`（`sample_idx 275,000..324,999`，`400,000` 帧，`3,212,800,000` B）：`dee6364c5f6203a28be0bb30b04c15d179a376dd2e632c0c895344add3d67b54`
- `end.bin`（`sample_idx 550,000..599,999`，`400,000` 帧，`3,212,800,000` B）：`65a80b1e2a60d4bac219c0d8dcb9d7a07cb6b71c65563651fa88474f0c6e57b9`
- 校验索引：`/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/slices/SHA256SUMS`

## 3. 离线切片 8 路物理 RF 表征与两项余量发现

使用 `scripts/analyze_a3_raw_slices.py` 离线解析 `-03/slices/start.bin`（真实 8T8R 物理回环，0 削顶）：

| 通道 | 激励槽位 | 单音均值幅度 | 中位底噪 | 估算单音 SNR | 最差跨路串扰 | 备注 |
|---|---:|---:|---:|---:|---:|---|
| CH0 | 100 | 962,503 | 602.4 | 61.52 dB | -54.41 dB | 镜像槽 899 抑制 -40 dB |
| CH1 | 200 | 1,125,879 | 610.4 | 63.42 dB | -60.20 dB | 镜像槽 799 抑制 -44 dB |
| **CH2** | **300** | **469,912** | **574.1** | 23.81 dB* | -54.17 dB | **发现镜像槽 `699` 强峰 `961,686`，待排查** |
| CH3 | 400 | 913,297 | 597.9 | 62.40 dB | -54.48 dB | 正常 |
| CH4 | 500 | 363,828 | 603.3 | 54.41 dB | -52.06 dB | 正常 |
| CH5 | 600 | 550,052 | 594.0 | 57.98 dB | -47.43 dB | 正常 |
| CH6 | 700 | 619,739 | 606.0 | 58.91 dB | -51.43 dB | 正常 |
| CH7 | 800 | 625,004 | 602.2 | 59.24 dB | -34.96 dB | 正常 |

- **热电余量新发现**：切至实时 PL SYSMON 后确认满载 PL `VCCINT` 压降至 **`0.8245 V`**（紧贴 Xilinx `-3% / 0.825 V` 规格下限），同时 8 路单音幅度富裕（`36.4 万–113.4 万`），后续可实测下调 DAC VOP（`40.5 → 20 mA`）及 `0xAF510008` GTY RX LPM 模式以降低 T510 与被动散热 100G 光模块热负荷。
- **主机内核尾延迟发现**：`-04` 虽零丢包，但内核 `xdma`（`poll_mode=0`）仍出现 12 次踩中 `CONFIG_HZ=1000` 精确 `1.000 ms` tick 边界的 `2.0–3.96 ms` `read_dur_ms`（距 KU5P `4.49 ms` 桥仅余 ~0.5 ms），为 1,800 s 长窗留余量需评估 `xdma poll_mode=1` 或进一步加深 KU5P 桥。

## 4. 原始证据路径（Ubuntu 81）

- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/af-sync-8t8r-60s-20261217-04_multich_summary.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/af-sync-8t8r-60s-20261217-04_rx.json`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/af-sync-8t8r-60s-20261217-04_reader.stderr.log`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/sysmon_live.jsonl`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/slices/SHA256SUMS`
- `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-03/rf_slice_analysis.json`
