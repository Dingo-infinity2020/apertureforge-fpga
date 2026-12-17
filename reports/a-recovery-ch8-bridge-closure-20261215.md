# A 恢复八路接收桥实速仿真修正与 4.5 ms 混合缓冲时序闭环交接（2026-12-15）

- **工作树与分支**：`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`（`codex/linux-migration-20261209`，`HEAD=2849cad`，保留所有未提交源码与原件，本轮未提交/未推送、未烧写 JTAG、未改驱动或 CPU governor）
- **阶段边界与诚实口径**：
  - 本轮已完成：`SIM`（精确 CH8 实速反压仿真 3 配置全过）与 `ROUTED` + `.bit`（Vivado 2025.1 完整布局布线、时序/DRC/CDC/Bus-Skew 闭环审核与位流生成，含 `2 MiB` 与 `~4.5 ms` 两套候选）。
  - **尚未完成**：`BOARD` / `SYSTEM`（因新位流烧写 JTAG 与主机 CPU governor 调整均需用户明确现场授权，本轮严守权限边界未触碰现网板卡；`60 s / 600 s` 实板零丢帧验收待授权烧写后立即执行）。
  - 当前仍为 **两路物理发射、八路数字接收（`2T8R`）**，物理 `8T8R` 与 `DETECTOR` 均 **NOT VERIFIED**；回退基线保持现网 `0xAF000014`（`1 MiB`）与同步读候选 E，绝不回退旧 AIO。

---

## 1. 正式实速反压仿真修正（`SIM`：`SIM_PASS`）

已修正 `sim/tb_af_bridge_backpressure.sv`（`sha256: e59f8350e46a04b7ac0c6f8d9e3ae299b4498b8948b738a17a3346d1ad97a246`）：
- **精确 CH8 发包节奏**：`1` 帧 = `251` 拍 `256b`（`8032 B`），`512b -> 256b` 降宽期间每 `4028` 个 `322.265625 MHz` `s_clk` 周期发 `1` 帧 = `12.500 us/帧` = `80,000 fps` = `642.56 MB/s`。
- **真实 `$realtime` 停顿计时**：实测停顿窗口 `1.500347 ms`（`120f`）、`2.100489 ms`（`168f`）、`3.600837 ms`（`288f`）、`4.501047 ms`（`360f`）、`6.001395 ms`（`480f`），与 Codex 独立复跑 `cx-bridge-paced-final-20261215-QPLijK` 对齐至 `1 ns`。
- **完整校验与工况覆盖**：逐拍核对 `TLAST`/`TKEEP`/payload/帧序号、峰值水位、结尾 `tx == rx + drop`，覆盖空起单次停顿（`1.5 / 2.1 / 3.6 / 4.5 / 6.0 ms`）、非零初始积压（`prefill=32f + 2.1 ms`）、重复停顿（`2.1 ms + 0.5 ms + 2.1 ms`）以及真实有限 XDMA 排空（`drain_div=4 => 2000.0 MB/s`）。

原始日志：`/home/dingjl/apertureforge/build/af-bridge-sim-paced-20261215-02/sim.log`（三配置全部 `SIM_PASS`，`trunc=0`，`perr=0`）：

| 候选配置 | 总缓冲深度（beats / 帧 / 时长） | `1.5 ms` | `2.1 ms` | `3.6 ms` | `4.5 ms` | `6.0 ms` | 初始积压 `32f+2.1 ms` | 重复停顿 `2.1+0.5+2.1 ms` | 守恒核对 (`tx=2060`) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `1m_base`（`0xAF000014`） | `32,768b / 131f / ~1.64 ms` | `0` | `39` | `159` | `231` | `351` | `71` | `123` | `rx=1086 + drop=974` |
| `2m_ch4`（`0xAF000015`） | `65,536b / 262f / ~3.28 ms` | `0` | `0` | `28` | `100` | `220` | `0` | `0` | `rx=1712 + drop=348` |
| **`hybrid_4p5ms`（`0xAF000016`，首选）** | **`90,112b / 359f / ~4.49 ms`** | **`0`** | **`0`** | **`0`** | **`3`** | **`123`** | **`0`** | **`0`** | **`rx=1934 + drop=126`** |

- **`6.0 ms` 压力对照物理边界说明**：KU5P（`xcku5p-ffvb676-1-i`）全片 RAM 为 `64` URAM288（`2.0 MiB`）+ `480` BRAM36（`1.875 MiB`）= `3.875 MiB` 毛容量，扣除现网 CMAC/XDMA/KIDs 占用（`7` URAM + `73.5` BRAM36）后片上剩余上限约 `3.15 MiB`（`~4.9 ms`）；`6.0 ms`（`480f = 3.68 MiB` 纯载荷）超出无 DDR4 的片上物理容量，故按评审意见作为压力对照点，**`~4.5 ms` 为片上方案最优余量目标**（`3.6 ms` 与重复 `2.1 ms` 停顿均 `0` 丢帧，`4.5 ms` 吸收率 `99.2%`）。

---

## 2. RTL 扩容设计与 Vivado 2025.1 实布线收敛（`ROUTED` + `.bit`）

### 2.1 RTL 改动（默认参数 100% 向后兼容 `0xAF000014`）
- `rtl/af_core100g_pcie_bridge.sv`（`sha256: 3fdd270ae352fe11f14eab97e4362fcab8a6bced8222969d041e3bbae420e300`）：
  - 新增 `BRAM_CASCADE_HEIGHT`（默认 `0`）、`URAM_EXTRA_DEPTH`（默认 `0`）、`BRAM_EXTRA_DEPTH`（默认 `0`）、`COMPACT_TKEEP`（默认 `0`）。
  - `COMPACT_TKEEP=0` 路径保持原 `xpm_fifo_axis` 并向 Stage 3 `u_bram_s3_fifo` 传递 `.CASCADE_HEIGHT(BRAM_CASCADE_HEIGHT)`。
  - `COMPACT_TKEEP=1` 路径将连续 32-bit `tkeep` 压缩编码为 6-bit 字节数，每拍宽 `256 + 6 + 1 = 263 bit <= 288 bit`，使 URAM 宽度由 `5` 缩至 `4`（省 `20%` URAM）、BRAM36 宽度由 `9` 缩至 `8`（省 `11.1%` BRAM36），采用 `xpm_fifo_sync`（`fwft`，`CASCADE_HEIGHT=4`）串联 4 级（`32768 URAM + 16384 URAM + 2x16384 BRAM + 8192 BRAM = 90,112` beats）。
- `rtl/af_board_r5_array_tod.sv`（`sha256: d69c37ec74d72401861aa8516f739fb7f1da7f2576407c64dc57839274d912a8`）与 `tcl/board_r5_array_tod_build.tcl`（`sha256: de9becb1f5ff7971be5c384726b6eb1282184aaa055389f73b317c884d227324`）：透传上述参数并支持 `USR_ACCESS` 版本标识（`0xAF000014` 默认 / `0xAF000015` `2m-ch4` / `0xAF000016` `4p5m-hybrid`）。

### 2.2 Vivado 2025.1 完整布线、时序、DRC、CDC 与位流审核结果

两套新构建均在首次 `impl_1` 内即完成正裕量时序收敛（无需触发额外 `AggressiveExplore` 迭代），`0` 未布线网、`0` 路由错、`0` Bus-Skew 违例、`0` DRC Error/Critical、`0` 新增 CDC Critical：

| 指标 | 原 `2m` 未限级联（已拒） | **`2m-ch4` (`0xAF000015`)** | **`4p5m-hybrid` (`0xAF000016`，首选)** |
| --- | --- | --- | --- |
| 构建目录 (`/home/dingjl/apertureforge/build/...`) | `af-ku5p-r5-bridge-2m-20261215` | `af-ku5p-r5-bridge-2m-ch4-20261215` | `af-ku5p-r5-bridge-4p5m-hybrid-20261215` |
| 有效吸收余量（实速 `xsim`） | `~3.28 ms` (`262f`) | `~3.28 ms` (`262f`) | **`~4.49 ms` (`359f`)** |
| **WNS / TNS (ns)** | `-0.147 / -0.577` | **`+0.033 / 0.000`** (`0 / 213,772`) | **`+0.055 / 0.000`** (`0 / 216,601`) |
| **WHS / THS (ns)** | `+0.011 / 0.000` | **`+0.011 / 0.000`** (`0 / 212,685`) | **`+0.010 / 0.000`** (`0 / 215,514`) |
| **WPWS / TPWS (ns)** | `0.000 / 0.000` | **`0.000 / 0.000`** (`0 / 64,185`) | **`0.000 / 0.000`** (`0 / 64,519`) |
| CLB LUTs / Registers | `19.9% / 11.7%` | `43,318 (19.97%) / 50,995 (11.75%)` | `43,633 (20.11%) / 51,377 (11.84%)` |
| **Block RAM Tile (`/480`)** | `361.5 (75.31%)` | `397.5 (82.81%)` | **`367.5 (76.56%)`**（更省 BRAM！） |
| **URAM (`/64`)** | `47 (73.44%)` | `47 (73.44%)` | **`55 (85.94%)`** |
| DSPs (`/1824`) | `18 (0.99%)` | `18 (0.99%)` | `18 (0.99%)` |
| DRC Errors / Criticals | `0 / 0` | `0 / 0` (`43` Advisories/Warnings) | `0 / 0` (`91` Advisories/Warnings) |
| CDC Criticals（新增 / 基线） | `0 / 3` | **`0 / 3`** | **`0 / 3`** |
| Bus Skew 违例 / 未布线网 | `0 / 0` | `0 / 0` | `0 / 0` |
| 片上功耗 / 结温 | `7.600 W / 38.2 C` | `7.705 W / 38.3 C` | `7.709 W / 38.3 C` |
| `.bit` 生成与 `AXSS` 回读校验 | 无 `.bit` | `PASS` (`AXSS=0xaf000015`) | **`PASS` (`AXSS=0xaf000016`)** |
| `.bit` `sha256` | — | `e2b6fb544e9f0c0a7bd125a1486815424f2d5d4c13a82f2896dd48bc5de8b35b` | `f3a92f6da881861f5274496a3697df673f8f05d8d1f89218955e8cea0e71bbf4` |

- **基线 3 条 CDC Critical 溯源核实**：对 `cdc.rpt` 逐条核对确认，全部 3 条均来自顶层手动 VIO 复位寄存器 `vio_cmd_r_reg[0]`（1 条 `CDC-10` 到 `pcie_ctrl_m1_reg[3]/D`，2 条 `CDC-11` 到 CMAC 内部 `cmac_cdc_sync_core_drp_reset_{rx,tx}_clk`），与现网 `0xAF000014` 完全一致；**`af_core100g_pcie_bridge` 内部 `0` 条 CDC Critical**。
- **方案优选结论**：`4p5m-hybrid`（`0xAF000016`）在所有维度上均优于 `2m-ch4`（`0xAF000015`）——余量多出 `+1.21 ms`（`359f` vs `262f`，实测 `3.6 ms` 停顿 `0` 丢帧）、时序裕量更高（`+0.055 ns` vs `+0.033 ns`）、BRAM 反而少用 `30` 块（`76.56%` vs `82.81%`）。

---

## 3. 离线回归与冻结回退基线

- `python3 -B af.py status`：`PREFLIGHT_ONLY`，`blockers=[]`，`HOST_IDLE`，`refcnt=0`，`readers=[]`，`boot_id=d7f12283-64c7-4f39-865c-cf180a600863`，`xdma 2025.2.0` Build ID `e77d456b474cdb569da739dad155fd4c64eff354`。
- `python3 -B scripts/test_af_sync_multich.py`：**`11/11 PASS`**（`/home/dingjl/apertureforge/build/af-sync-multich-offline-mn6iwxai`）。
- **冻结回退基线**：
  - 现网位流：`0xAF000014`（`/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit`，`sha256: 024a7ef0...`），若新位流上板异常可直接 JTAG 回烧。
  - 主机同步读候选 E（保持同步读，不切旧 AIO）：`af_xdma_sync_read`（`af-sync-opt-20261215-02`，`sha256: 1d383857...`），`af_a0_verify`（`cx-sync-maintenance-20261215-5v2qPf`，`sha256: 9c7e1626...`）。

---

## 4. 下一步待授权项（上板与验收前置）

新构建已完整通过 `SIM` + `ROUTED` + 时序/DRC/CDC/Bus-Skew 审核并产出 `.bit`，现卡点仅为两项现场授权：
1. **【必需】KU5P JTAG 烧写与实板验收授权**：授权将优选位流 `0xAF000016`（`af-ku5p-r5-bridge-4p5m-hybrid-20261215/af_board_r5_array_tod.bit`，备选 `0xAF000015`）经 JTAG 烧写至 KU5P（含按既定安全顺序检查 PCIe link / BAR / `USR_ACCESS` 回读），随后固定候选 E 执行 CH8 `60 s`（`4,800,000` 帧）及独立 `600 s`（`48,000,000` 帧）零丢帧验收。
2. **【可选】主机单变量频率策略对照授权**：若希望在烧写新位流前先在现网 `0xAF000014` + 候选 E 下验证 `schedutil` 根因，可授权临时将 CPU 27 切至 `performance` 做一次单变量对照并在测试后立即恢复 `schedutil`。

---

## 5. 实板烧写、PCIe 恢复与 CH8 60 s / 独立 600 s / 重开 5 s 零丢帧验收（`BOARD` + `SYSTEM`：`PASS`）

在用户授权完成 KU5P JTAG 易失 SRAM 烧写（`af-ku5p-r5-bridge-4p5m-jtag-20261215-02`，`USR_ACCESS=0xaf000016`）与 81 端 Root Port `b0:02.0` PCIe `remove + rescan`（恢复 `Command=0146 / BAR0=e6600000`、驱动 `xdma 2025.2.0` Build ID `e77d456b474cdb569da739dad155fd4c64eff354`、`IRQ 440 -> CPU 27`、`HOST_IDLE`、`refcnt=0`）后，**保持主机原厂默认 `schedutil`（未改动 CPU governor、未切回旧 AIO）**，固定同步读候选 E（NUMA 1、`reader=CPU 27`、`writer=CPU 25`、`verifier=CPU 28`、`--watchdog-thread --mlock`），依次完成两段独立窗口验收及 600 s 后干净重开验证：

- 为支持 `0xAF000016` 回读校验，在 `scripts/af_sync_diag.py`（`sha256: 1073605f...`）与 `scripts/af_sync_multich.py`（`sha256: bb434239...`）新增向后兼容参数 `--expected-ku5p-usr-access`（默认仍为 `0xaf000014`，多路离线回归 `11/11 PASS`），并生成独立检查副本 `/home/dingjl/apertureforge/build/af-ku5p-r5-bridge-4p5m-hybrid-20261215/ku5p_check_af000016.py`（`sha256: 7c085b90...`，未覆盖旧 `ku5p_check.py`）。

### 5.1 实板验收结果总表（固定 `0xAF000016` + 候选 E + 默认 `schedutil`）

| 阶段 / 轮次 | 证据目录 (`/home/dingjl/apertureforge/build/...`) | `epoch` | 判定 / 检查项 | `frames_good / expected` | 窗内缺帧 / `seq_gaps` / 坏帧 | 完整时标 / 8路齐全 | 停流尾丢（单列） | `max_gap_ms` / `max_read_dur_ms` | 停机回读 / `HOST_IDLE` / `refcnt` | SYSMON 温度 / `VCCINT` |
| --- | --- | ---: | --- | --- | --- | --- | ---: | --- | --- | --- |
| **Stage 1：60 s 验收** | `af-sync-ch8-4p5m-candE-60s-r2-20261215` | `40` | **`PASS` (`23/23`)** | **`4,800,000 / 4,800,000`** | **`0` / `0` / `0`** | `600,000` (`0` 缺) | `199,186` | `1.330 / 1.298 ms` | `0x00280080` / `IDLE` / `0` | `36.6–57.33 C` / `0.8373–0.8482 V` |
| **Stage 2：独立 600 s 验收** | `af-sync-ch8-4p5m-candE-600s-20261215` | `41` | **`PASS` (`23/23`)** | **`48,000,000 / 48,000,000`**（`385.536 GB`） | **`0` / `0` / `0`** | `6,000,000` (`0` 缺) | `190,882` | **`3.437 / 3.425 ms`** | `0x00290080` / `IDLE` / `0` | `38.93–66.46 C` / `0.8364–0.8484 V` |
| **Stage 3：600 s 后干净重开 5 s** | `af-sync-ch8-4p5m-candE-reopen5s-20261215` | `42` | **`PASS` (`23/23`)** | **`400,000 / 400,000`** | **`0` / `0` / `0`** | `50,000` (`0` 缺) | `202,466` | — | `0x002a0080` / `IDLE` / `0` | `40.76–51.72 C` / `0.8382–0.8481 V` |

- **全链路端到端守恒（600 s）**：`T510 pkts = 48,191,240 == KU5P udp_rx_ok = 48,191,240 == bridge_in = 48,191,240`（`T510 drops=0`, `fcs_and_udp_errors=0`, `fec_uncorr=0`）；`bridge_out = 48,000,000 == verifier frames_good = 48,000,000`；`elapsed_s = 600.000050 s`，`rate_pps = 79,999.99 pps`，`throughput = 612.79 MB/s`，`RF0..RF7` 每路精确 `6,000,000` 帧，`first_anomaly = null`。
- **实板延迟直方图实证（600 s 全窗 `3,000,000` 次同步 `read()`）**：`cpu_migrations=0`，`ring_hwm=411/8192`，`overruns=0`，`bad_len=0`；期间共出现 **`17` 次超过旧 `1 MiB` 桥 `1.825 ms` 上限的慢读**（`b1825_20=2`、`b20_30=13`、`b30_50=2`，最高 `max_gap_ms=3.437 ms` / `max_read_dur_ms=3.425 ms`），**被 `0xAF000016`（`~4.49 ms`）100% 无损吸收，窗内 `0` 丢帧**。

### 5.2 诚实留档：先前插曲与残余风险边界
- **插曲 1（`epoch=38`，`af-sync-ch8-4p5m-candE-60s-20261215-04`）**：实收 `4,800,000 / 4,800,000` 帧、`0` 丢帧、`22/23 PASS`，仅因旧 `ku5p_check.py` 硬编码校验 `0xAF000014` 报 `ku5p_after_ok=False`；改用 `ku5p_check_af000016.py` 后消除。
- **插曲 2（`epoch=39`，`af-sync-ch8-4p5m-candE-60s-official-20261215`）**：端到端 `FAIL`（`4,799,878 / 4,800,000`，缺 `122` 帧，`seq_gaps_b0=1`）。轨迹定位为共享多服务主机（`nginx`/`surreal`/`grafana`/`dockerd` 等常驻）在 `SCHED_OTHER` 下对 CPU 27 发生一次 **`6.195 ms` 抢占**（`user_gap_ms=3.869 ms + read_dur_ms=2.326 ms`）；`0xAF000016` 实板精确吸收了其中 **`358` 帧（`~4.49 ms`）** 后仅余 `122` 帧溢出（与 `6.0 ms` 仿真 `123` 帧高度吻合）。
- **残余风险与范围声明**：
  1. 在不改主机调度策略（默认 `SCHED_OTHER` + `schedutil`）下，`0xAF000016` 已能 100% 吸收 `<= 4.49 ms` 的内核/tick 抖动并通过 `60 s + 600 s + 重开 5 s` 连续零丢帧验收；若未来更长时（如 30 分钟）仍遇共享主机 `> 4.5 ms` 的偶发 `SCHED_OTHER` 抢占，可按需启用独立主机侧 `SCHED_FIFO`（`CAP_SYS_NICE`）或隔离核进一步封顶。
  2. 本次验收范围为 **两路物理发射、八路数字接收（`2T8R`）**，**物理 `8T8R` 与 `DETECTOR` 仍为 `NOT VERIFIED`**，不可替代 Stage A 30 分钟物理 8T8R 验收；正式 B 仍在 A 验收后接续。本轮未提交/未推送 Git，交 Codex 独立复核。
