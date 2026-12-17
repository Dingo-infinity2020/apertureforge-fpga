# ApertureForge Stage A3：`0xAF510008` CDC 签核、四档射频限窗复验与 300 s 正式预检报告

- **日期**：2026-12-17（北京时间）
- **执行代理**：AGY（全部构建、实板与离线回归均在 Ubuntu 81 `10.204.14.125` 执行）
- **基线配置**：T510 `0xAF510008`（`agy-t510-8t8r-cmac-diag-20261217-01`）、KU5P `0xAF000016`、GTY RX **LPM**、冻结主机 `agy-sync-host-20261217-03`（`xdma poll_mode=0`、NUMA 1 绑核 `--reader-cpu 24 --writer-cpu 26 --verifier-cpus 28,30 --watchdog-thread --mlock`）
- **当前状态**：
  - **Item 1（CDC 签核与正式预检）**：**`OFFLINE PASS`**（`A3-60S` 与 `A3-300S` 正式预检均退出 `0`）
  - **Item 2（四档射频停流、限窗与对账）**：离线 `5/5 PASS`；实板 4 档 × 2 s 精确复验 **`4/4 BOARD PASS`**（原 `af-a3-rf-char-20261217-01` `FAIL` 及 `e432` 预检拒跑记录完整保留）
  - **Item 3（供电量测方案与严化停机门槛）**：离线反例 **`5/5 PASS`**（硬停机门槛收紧至 `PL VCCINT < 0.820 V` / `PL Tj > 75.0 °C` / 监控缺失 / 失锁 / 不可纠 FEC），**现场整板输入供电量测与值守条件待用户确认，按规则停在正式 300 s 预检门禁前等待授权**
  - **`DETECTOR NOT VERIFIED`**：当前仍为物理 DAC→ADC 射频回环（真实探测器数 = `0`）。

---

## 1. Item 1：`0xAF510008` Routed DCP CDC 签核与正式预检

独立审计目录：`/home/dingjl/apertureforge/build/agy-8t8r-signoff-20261217-01/`（含 `check_0xaf510008.tcl`、`audit.log`、`audit.exit = 0`、`cdc_diff.txt`、`review.zh-CN.md`、`candidate-signoff.json`、`a3_60s_preflight_final.log`、`a3_300s_preflight_final.log`）。
候选签核文件：`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01/a3-short-signoff.json`。

### 1.1 Routed DCP 实测核对（对照已签核 `0xAF510007`）
保留 Vivado 全部原始告警分类（详见 `cdc_diff.txt` 与 `review.zh-CN.md`）：

| 审计分组 | 端点 / 同步对数 | 约束与实测最差余量 | `ASYNC_REG` | 说明 |
|---|---:|---|---|---|
| `status_data` (`status_hold_tx → status_snapshot_axi`) | `339`（较 `-07` `+128` bit） | `10.000 ns` / **`+9.155 ns`** | 握手选通 | 新增 `0x54..0x60` 4×32-bit CSR；`bus_skew` 18/18 `MET`（最小 `+1.217 ns`） |
| `status_request` / `status_ack` | `1` / `1` | `4.000 ns` / **`+3.728` / `+3.648 ns`** | 2-FF | 两相握手请求/回执 |
| `window_config` (`reg_window_limit → window_limit_m1`) | `256` | `4.000 ns` / **`+2.628 ns`** | 2-FF | 空载写入回读后再启流 |
| `dac_command` (`u_req_we_axi → u_*_rf`) | `3` | `4.000 ns` / **`+1.574 ns`** | 握手保护 | 请求-回执协议 |
| **15 条新增 `epoch` `CDC-10`** (`reg_ctrl[16..30] → epoch_m1[0..14]`) | `15`（`epoch_sync` `16` 对） | `4.000 ns` / **`+2.556 ns`**；级间 **`+2.415 ns`** | 32/32 `TRUE` | `r3_cfg_epoch_out` 零值保护 `LUT5+LUT6` 导致 Vivado 标为 `CDC-10`；正式入口空载写定代次并回读后才启流 `tx_en=1` |
| **复位树 `CDC-10`** (`FDRE_PER_N → u_mux8/rf_rst_m1`) | `1`（`rf_rst_sync` `1` 对） | `False Path`；级间 **`+2.775 ns`** | 2/2 `TRUE` | 一对一替换 `-07` `FDRE_PER_N_replica_2`（复制后缀变化，复位树与同步结构一致） |
| 既有 8 路 RF 启用同步器 (`en_ch_m1 → en_ch`) | `8` 对 | 级间 **`+2.191 ns`** | 16/16 `TRUE` | 保留与 `-07` 一致 |
| 新增 `gt_eq_sys` (`reg_gt_eq_ctrl → gt_eq_sys_m1 → gt_eq_sys`) | `18` / `18` 对 | `4.000 ns` / **`+3.502 ns`**；级间 **`+19.560 ns`** | 36/36 `TRUE` | GTY EQ 配置至 `board_sys_clk` |
| 新增 `gt_eq_tx` (`reg_gt_eq_ctrl[0,2] → gt_eq_tx_m1 → gt_eq_tx`) | `2` / `2` 对 | `4.000 ns` / **`+3.321 ns`**；级间 **`+2.692 ns`** | 4/4 `TRUE` | `gt_rxlpmen` / `rx_diag_clr` 至 `txusrclk2` |
| 新增 `diag_rst` (`ctrl_rf[4] → diag_rst_m1 → diag_rst_tx`) | `1` / `1` 对 | `False Path`；级间 **`+2.709 ns`** | 2/2 `TRUE` | RF 复位清除诊断计数器 |
| 新增 `gt_rxbuf` (`GTYE4 → gt_rxbuf_m1[2,5,8,11] → gt_rxbuf_tx`) | `4` / `4` 对 | `False Path`；级间 **`+2.708 ns`** | 8/8 `TRUE` | 4-lane RX 缓冲状态 |
| `BLACK_BOXES` | `0` | `ROUTED_CDC_AUDIT_0XAF510008_PASS` | — | `audit.exit = 0` |

### 1.2 正式预检更新与反例自测
- 更新 [agent-brief.mjs](../scripts/agent-brief.mjs) 的 `a3ShortGate`：保留 `0xAF510007` 既有校验，同时支持已签核 `0xAF510008`（`--before A3-60S` 与 `--before A3-300S`），强制校验 `cdc_audit`、全部构建产物/报告/现场脚本、主机源码、独立证据与冻结二进制（`af_xdma_sync_read`、`af_a0_verify`、`ku5p_vio_helper.tcl`、`psu_init.tcl`）SHA-256。
- [agent-brief.test.mjs](../tests/agent-brief.test.mjs) 新增单元自测并通过（`node --test` **`37/37 PASS`**）：验证 `0xAF510007` 放行、`0xAF510008` 放行，以及**缺签核、错版本（`0xAF510009`）、位流哈希篡改、主机脚本哈希篡改、主机二进制哈希篡改**五类反例全部严格拒绝。
- 实际 `0xAF510008` 构建目录实跑预检：
  - `node scripts/agent-brief.mjs --before A3-60S /home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01` → **退出 `0`**
  - `node scripts/agent-brief.mjs --before A3-300S /home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01` → **退出 `0`**

---

## 2. Item 2：四档射频限窗修复、离线自测与 2 s 实板精确复验

- **根因与修复**：
  - [af_sync_multich.py](../scripts/af_sync_multich.py) 原第 1340 行在 `formal_a3=False` 时强制清空 `adapter.capture_last_sample_idx = None`，导致上轮 `af-a3-rf-char-20261217-01` 未编程 `0x50`、停机后源端续发且 KU5P 各遗留 358 帧（历史 `FAIL` 原样保留）。
  - 新增显式 `--enforce-source-window` / `enforce_source_window=True` 与 `require_source_window`：强制验证限窗边界、编程并回读 `0x50 = 0x80000000 | last_sidx`、停后二次核对 `0x50` 与四段严格守恒（`T510 TX == KU5P bridge_in == KU5P bridge_out == host frames_good`、`drop=0`、`residual=0`）。
  - 重构 [af_a3_rf_char.py](../scripts/af_a3_rf_char.py) 为 `run_rf_char_suite()` 统一入口，离线测试与上板复验共用同一套传输/排空/切片哈希/DAC 归零及分档 RF 验收逻辑。

### 2.1 离线自测（`10/10 PASS`，同一入口）
产物：`/home/dingjl/apertureforge/build/agy-a3-rfchar-guards-offline-_ktbhyo1/summary.json`（含 Item 2 五项 + Item 3 五项）：
- `rf_char_4modes_normal_pass`：四档全通过，`0x8000004f` 精确限窗、`[640, 640, 640, 640]` 严格守恒、切片哈希与 `DAC=0` 全通过；
- `rf_char_rejects_window_limit_misread`：写窗被忽略 → `capture_window_readback_failed` 拒跑；
- `rf_char_rejects_missing_window_firmware`：旧 `0xAF510006` 无限窗固件 → `capture_window_unsupported_firmware` 拒跑；
- `rf_char_rejects_excess_tx_past_window`：源端超窗多发 64 帧 → `source_window_verified=False` 拒绝；
- `rf_char_rejects_nonzero_ku5p_residual`：KU5P 停后残余 358 帧 → `stop_drain_verified=False` / `ku5p_after_ok=False` 拒绝。

### 2.2 上板 2 s 精确复验（`4/4 BOARD PASS`）
目录：`/home/dingjl/apertureforge/build/af-a3-rf-char-20261217-02`（`dark_noise`、`single_tone`、`comb_1000`；其中 `e432` 在触碰 T510 前因前序 Vivado `cs_server` 退出瞬态发生一次 `ku5p_dp_reset rc=1` 预检拒跑，原样保留）及 `/home/dingjl/apertureforge/build/af-a3-rf-char-20261217-03-sparse`（`sparse_multitone` epoch `434` 独立复验）。

| 档位 | Epoch | 样本范围 / 限窗回读 | T510 TX / KU5P 入 / 出 / 主机 | 丢帧 / 残余 | 切片 SHA-256 / DAC 归零 | RF 命中与原始 SSB NSD (`P50`) | PL 峰值温度 | 判定 |
|---|---:|---|---|---:|---|---|---:|---|
| `dark_noise` | `430` | `0–19,999` / `0x80004e1f` | `160,000 / 160,000 / 160,000 / 160,000` | `0 / 0` | `True` / `0x0` | `0` 削顶，暗底噪有效 | `45.85 °C` | **`PASS`** |
| `single_tone` | `431` | `0–19,999` / `0x80004e1f` | `160,000 / 160,000 / 160,000 / 160,000` | `0 / 0` | `True` / `0x0` | `8/8 (100%)`，SNR `59.64 dB`，`-112.37 dBc/Hz` | `46.61 °C` | **`PASS`** |
| `sparse_multitone` | `434` | `0–19,999` / `0x80004e1f` | `160,000 / 160,000 / 160,000 / 160,000` | `0 / 0` | `True` / `0x0` | `64/64 (100%)`，SNR `46.68 dB`，`-100.85 dBc/Hz` | `46.03 °C` | **`PASS`** |
| `comb_1000` | `433` | `0–19,999` / `0x80004e1f` | `160,000 / 160,000 / 160,000 / 160,000` | `0 / 0` | `True` / `0x0` | `7,494/8,000 (93.675%)`（506 未达标槽位全保留），SNR `25.12 dB`，`-79.49 dBc/Hz` | `45.77 °C` | **`PASS`** |

---

## 3. Item 3：供电量测方案、严化停机门槛与离线反例

### 3.1 停机门槛与误差余量依据
保持现用电源设置与 `xdma poll_mode=0` 不变，片上 PL SYSMON（`0xFFA50C00/04`）与外置整板输入供电严格分列：

| 监测维度 | 器件/板卡规格 | 传感器/仪表误差与采样间隔 | 告警阈值 | **硬停机阈值**（触发即安全停机 + `DAC=0`） |
|---|---|---|---|---|
| 片上 PL `VCCINT` | AMD DS926 `-2I` 标称 `0.850 V`，推荐下限 **`0.825 V`**，上限 `0.875 V` | SYSMON 电压误差 `±1%`（`±8.5 mV`）；监控周期 `2.0 s` | `< 0.825 V` 写实时告警 | **`< 0.820 V`** 或 `> 0.900 V`（较旧 `0.80 V` 严化 `20 mV`，兼顾实测稳态 `0.8245–0.8251 V` 与 `±1%` 误差） |
| 片上 PL 结温 `Tj` | AMD DS926 `-2I` 最大 `100 °C`；T510 仅板载风扇、QSFP28 被动散热 | SYSMON 温度误差 `±3 °C`；监控周期 `2.0 s` | `≥ 70.0 °C` 写实时告警 | **`> 75.0 °C`**（较旧 `85 °C` 严化 `10 °C`，留足 `22 °C+` 余量并防 100GbE 光模块过热） |
| 链路与关键遥测 | `0xAF510008` CMAC RX + PL SYSMON | 每 `2.0 s` 轮询 | — | SYSMON 任一原始字缺失、监控超时、`cmac_rx_aligned=0`、`align_lost_sticky=1` 或 **`rx_fec_uncorr > 0`** |
| **整板输入 12 V 供电（独立外置记录）** | 用户转述厂家限值 `12 V / 6 A`（`72 W`） | **待用户开跑前登记**：外置直流电源数显 / 功率计型号、精度、采样间隔（建议 `≤ 5 s` 或起/中/末峰值人工登记）与风道/光模块散热状态 | `I_in > 5.2 A` / `P_in > 62 W` | **`V_in < 11.4 V` 或 `> 12.6 V`、`I_in > 5.5 A`、`P_in > 66 W`**（由现场值守立即中止） |

### 3.2 离线反例验证（`5/5 PASS`，均实证自动中止并回读 `DAC_CTRL=0` 与 `CTRL=idle`）
- `guard_vccint_below_0820v_aborts_and_safe_stops`：注入 `0.8181 V`（高于旧门槛 `0.80 V`、低于新门槛 `0.820 V`）→ `monitor_abort:sysmon_vccint_out_of_range:0.8181V:range=[0.82,0.9]` + `dac_ctrl=0`；
- `guard_temp_above_75c_aborts_and_safe_stops`：注入 `76.76 °C`（低于旧门槛 `85 °C`、高于新门槛 `75.0 °C`）→ `monitor_abort:sysmon_temp_out_of_range:76.76C:max=75.0C` + `dac_ctrl=0`；
- `guard_missing_sysmon_aborts_and_safe_stops`：缺 `SYSMON_V_RAW` → `monitor_abort:sysmon_missing:monitor` + `dac_ctrl=0`；
- `guard_link_unlock_aborts_and_safe_stops`：失锁 → `monitor_abort:cmac_not_ready:0x00000006` + `dac_ctrl=0`；
- `guard_uncorr_fec_aborts_and_safe_stops`：`rx_fec_uncorr=1` → `monitor_abort:t510_rx_fec_uncorr_nonzero:1` + `dac_ctrl=0`。

---

## 4. 离线全量回归汇总与 300 s 放行门禁状态

- `node --test "tests/*.test.mjs"`：**`37/37 PASS`**
- `python3 scripts/test_a3_rf_char_and_guards.py`：**`10/10 PASS`**（`/home/dingjl/apertureforge/build/agy-a3-rfchar-guards-offline-_ktbhyo1`）
- `python3 scripts/test_af_sync_multich.py`：**`72/72 PASS`**（`/home/dingjl/apertureforge/build/af-sync-multich-offline-s_pxf9_z`）
- `node scripts/agent-brief.mjs --before A3-60S /home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`：**退出 `0`**
- `node scripts/agent-brief.mjs --before A3-300S /home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`：**退出 `0`**
- **当前停在 300 s 正式窗预检放行前**：T510 `0xAF510008` 空载冷态（`33.65 °C / 0.8472 V`），KU5P `0xAF000016` 在线，Ubuntu 81 `HOST_IDLE`（`xdma refcnt = 0`）。待用户登记板端输入供电仪表/记录方式与风道/光模块散热状态并明确授予本次 300 s 现场执行权后，即以冻结脚本 `field/capture_300s.sh`（epoch `450`、`24,000,000` 帧、`--slice-sec 5`、`--min-vccint-v 0.820 --max-temp-c 75.0`）运行一次正式 300 s。
