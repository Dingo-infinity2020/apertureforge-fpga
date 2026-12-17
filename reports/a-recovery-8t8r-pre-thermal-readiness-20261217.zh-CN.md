# ApertureForge 8T8R 热测前就绪报告（供电/光模块测温、停机保护自测、DMA 余量与 600s 热稳定诊断方案）

- 日期：2026-12-17
- 状态：`OFFLINE PASS / SIM PASS / BOARD READ-ONLY VERIFIED / 600s THERMAL DIAG NOT RUN / 1800s FORMAL HOLD / DETECTOR NOT VERIFIED`
- 基线：已通过的 300s 8T8R 同步采数 `epoch 450`（`/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01`，Codex 独立复核结论：300s 数据通路 `BOARD PASS`，1,800s 正式长测 `HOLD`）
- 冻结配置（未做任何改动）：T510 `0xAF510008`（LPM）、KU5P `0xAF000016`（`hybrid_4p5ms`）、同步 XDMA `poll_mode=0`、CPU 绑核（NUMA 1，reader=24，writer=26，verifier=28,30）、现有供电与风道

---

## 0. 透明披露：本轮硬件只读检查中的 T510 DAP 状态

在本轮对 81 进行只读检查期间，因并行触发了一次 `xsdb` 访问与默认端口 `3121` 的 Vivado JTAG 扫描，T510 的 `DAP` 出现 `AXI AP transaction error (DAP status 0x30000021)`。
- 实测 `xczu47dr_0/SYSMON`（空闲 `32.9 °C / VCCINT 0.847 V`）与 `xcku5p_0/SYSMON`（空闲 `38.4 °C / VCCINT 0.847 V`）仍可读且处于空闲态；
- 未经用户授权，本轮**未**对 T510 做复位或断电重启；
- **开跑 600s 诊断前前置动作**：须经现场授权冷上电或执行 `t510_r4_8t8r_bringup.tcl` 清除 DAP 错误，并严格串行复用单一常驻 `hw_server`（`TCP:127.0.0.1:3146`）。

---

## 1. 供电遥测与光模块测温方案（Item 1）

### 1.1 T510 板端输入供电遥测核查（只读原理图 + 配置 + SYSMON）
- **核查来源**：`/home/dingjl/apertureforge/T510/01_硬件资料/ANTSDR_T510_Public.pdf`（10 页）、`T510_zynqmp_config.tcl` 及 `xczu47dr_0/SYSMON` 只读实测。
- **结论**：T510 12 V 输入口（Page 2 `VCC_12V` `DC-042C-Z-2.0` + `SS-12D06L5` 开关）**无厂家支持的板端输入电压/电流/功率遥测芯片**（无 INA226/INA219/PMBus 监控器；Bank 0 SYSMON `VP`/`VN` 未连接输入采样）。当前唯一可用的片上供电遥测为 **PL SYSMON**（`0xFFA50C00/04`：结温、`VCCINT`、`VCCAUX`、`VCCBRAM`）。
- **整板输入 V/I/W 状态**：继续标为 **`UNMEASURED_EXTERNAL_METER`**。
  - **缺失仪表**：直流钳形电流表（精度 $\le \pm 2\%$）或串联直流功率计/分流器（采样间隔 $\le 5\text{ s}$），以及万用表/电压表。
  - **测点位置**：T510 12 V 直流输入线缆/接口处（`DC-042C-Z-2.0` 上游），同步记录供电电源输出端电压与板端输入电流 $I_{\text{in}}$、功率 $P_{\text{in}} = V_{\text{in}} \cdot I_{\text{in}}$。
  - **因此待定的结论**：整板 12 V 满载功耗与热设计余量（相对厂家上限 `12 V / 6 A = 72 W`）、外部电源线损/压降与 DC-DC 转换效率、以及 30 分钟正式长测所需的整板功率合规证据，均**待定**，不得用 PL `VCCINT` 替代。

### 1.2 T510 与 KU5P 两端光模块型号与 DOM/DDM 温度读法（只读核查）
- **T510 端（`0xAF510008`）**：
  - 原理图（`ANTSDR_T510_Public.pdf` Pages 6–7）显示 `QSFP0_I2C_SCL`/`SDA` 挂在 `TCA9548APWR`（`0x70`）之后，上游 `I2C0_SCL`（`G12`，Bank 88）、`I2C0_SDA`（`F12`，Bank 88）、`I2C0_RSTn`（`D9`，Bank 89）**仅连至 PL 引脚**。
  - 核查冻结 RTL/约束（`rtl/t510_board_r4_8t8r_top.sv`、`constraints/t510_r4_8t8r_100g.xdc`）：`0xAF510008` **未引出 `G12`/`F12`/`D9`，且无 I2C 主控制器**；仅 `qsfp_0_modprsl`（`K10`）与 `qsfp_0_intl`（`H11`）可通过 `CMAC_STAT`（`0x28[4:3]`）读取。
- **KU5P 端（`0xAF000016`）**：
  - 参考管脚表（`vendor/fnic-ku5p-demo-20261209/fnic_demo/6_corrundum/corundum_25g/.../fpga.xdc`）显示 `qsfp_0_i2c_sda=D11`、`qsfp_0_i2c_scl=E10`、`qsfp_0_modsell=G10`。
  - 核查冻结 RTL（`rtl/af_board_r5_array_tod.sv`）：`0xAF000016` 将 `qsfp_0_modsell` 写死为 `1'b1`（I2C 未选中）且**未引出 `D11`/`E10` 与 I2C 主控制器**；仅 `qsfp_0_modprsl`（`F10`）与 `qsfp_0_intl`（`E11`）可通过 VIO `locks[2:1]` 读取。
- **81 宿主机网卡核查**：ConnectX-5（`17:00.0/1`、`e3:00.0/1`）不在 T510↔KU5P 直连光路中，`ethtool` 确认无对应 100G 宿主网口。
- **结论与读法不可用原因**：在保持 `0xAF510008` + `0xAF000016` 冻结位流不变的前提下，**无法通过软件/JTAG 读取两端 QSFP28 的 SFF-8636 EEPROM/DOM/DDM 温度、厂家型号与模块内置告警阈值**（原因：两块 FPGA 位流均未实现 QSFP I2C 主控，且 KU5P `modsell=1`）。
- **只读实测可用的片上遥测基线**（2026-12-17 通过 `TCP:127.0.0.1:3146` 实测空闲新鲜读数）：
  - `xczu47dr_0/SYSMON`（T510 空闲）：`TEMP=32.9 °C`，`VCCINT=0.847 V`，`VCCAUX=1.784 V`，`VCCBRAM=0.847 V`。
  - `xcku5p_0/SYSMON`（KU5P 空闲，2 次新鲜读数）：`2026-12-17T11:09:49Z` `temp=38.4 °C, vccint=0.847 V, vccaux=1.778 V, vccbram=0.847 V`；`2026-12-17T11:09:50Z` `temp=38.4 °C, vccint=0.847 V, vccaux=1.778 V, vccbram=0.844 V`。
- **600s 诊断替代措施**：开跑前对两端 QSFP28 标签实物拍照登记型号与厂家壳温上限；运行中用外置贴片热电偶或红外测温仪定时测壳温（与 `qsfp_0_intl` 中断位配合）。若后续正式长测需要软件自动读取 DOM/DDM，需单独立项在下一代位流中补齐 PL I2C 控制器（本轮不改位流）。

### 1.3 告警、停机与继续条件（结合 Epoch 450 实测 `VCCINT` 最低 0.8242 V 与测量误差）
- **器件与误差依据**：
  - XCZU47DR（RFSoC Gen3，`VCCINT` 标称 `0.85 V`）数据手册推荐工作范围 `0.825 V .. 0.875 V`（$-3\% / +3\%$）；片上 SYSMON 电压测量总误差约 $\pm 1\%$（约 $\pm 8.5\text{ mV}$），温度测量误差约 $\pm 3\text{ °C}$；商业级/工业级最高结温 $T_{j,\max} = 85\text{ °C} / 100\text{ °C}$。
  - Epoch 450（300s 8T8R 满载）实测：PL 温度 `33.68 °C -> 66.40 °C`（末段仍在缓升）；PL `VCCINT` 空闲 `0.8475 V` -> 满载 `0.8270 V .. 0.8242 V`，共 **22 次**低于 `0.825 V`（最低 `0.8242 V`，距 `0.825 V` 标称下限仅差 `0.8 mV`，处于 SYSMON $\pm 8.5\text{ mV}$ 测量误差带内，但在热态下已有约 `23 mV` 静态/热压降）。
  - 常规商业级 QSFP28 光模块壳温上限为 `70 °C`（具体以开跑前实物标签核对为准；工业级为 `85 °C`）。

| 监控项 | 实际测点与读法 | 继续条件（正常） | 告警条件（人工重点盯防） | 停机条件（自动或人工立即停机） |
|---|---|---|---|---|
| T510 PL 结温 | `xczu47dr_0` SYSMON `0xFFA50C00`（实测 ~4.57s/次） | $\le 70.0\text{ °C}$ 且升温斜率趋缓 | `70.0 .. 75.0 °C`（`temp_warn_c=70.0`），或连续 2 min 斜率 $> 1.0\text{ °C/min}$ | **自动软停**：$> 75.0\text{ °C}$（距 $85\text{ °C}$ 留 $10\text{ °C}$ 含 $\pm 3\text{ °C}$ 误差） |
| T510 PL `VCCINT` | `xczu47dr_0` SYSMON `0xFFA50C04`（实测 ~4.57s/次） | $\ge 0.825\text{ V}$ 且 $\le 0.900\text{ V}$ | `0.820 .. 0.825 V`（`vccint_warn_v=0.825`，Epoch 450 曾出现 22 次，最低 `0.8242 V`；允许继续但须观察是否单调下滑） | **自动软停**：$< 0.820\text{ V}$ 或 $> 0.900\text{ V}$；**人工提前软停**：跌至 `0.820..0.822 V` 且持续单调下探 |
| 两端 QSFP28 壳温 | 冻结位流无 I2C；采用外置热电偶/红外测温 + `qsfp_0_intl` | $< 65.0\text{ °C}$ 且 `qsfp_0_intl` 未触发 | `65.0 .. 68.0 °C`（商业级 `70 °C` 模块） | **人工立即软停**：$\ge 68.0\text{ °C}$（留 $\ge 2\text{ °C}$ 余量；若标签实为工业级 `85 °C` 仍按保守 `70 °C` 告警、`75 °C` 停机） |
| 遥测新鲜度与完整性 | `af_dma_supervisor` 单调时钟监控线程 | 有效轮询间隔 $\le 6\text{ s}$，`0x58`/`0x5c`/SYSMON 齐备 | 单次轮询耗时 $> 5\text{ s}$ | **自动软停**：无有效读数 $> 15.0\text{ s}$（`monitor_max_stale_s=15.0`）、单次 `xsdb` 超时、缺失 `0x58`/`0x5c`/SYSMON |
| 链路与 FEC | T510 `0x28`/`0x48`/`0x58`/`0x5c` | `rx_aligned=1`、`gt_rxlpmen=1`、`0x58=0` | 可纠 FEC `0x54` 突增 | **自动软停**：失锁/复位、LPM 退回 DFE、`0x58` 不可纠 FEC $> 0$ |
| 整板 12 V V/I/W | 本轮 `UNMEASURED_EXTERNAL_METER`（不调电源/风道） | — | — | 待补外部功率计后纳入正式 30 分钟长测准入（`11.4..12.6 V`、$I_{\text{in}} \le 5.5\text{ A}$、$P_{\text{in}} \le 66\text{ W}$） |

---

## 2. 停机保护补齐与正式入口自测（Item 2）

### 2.1 监控实际采样间隔与保护时序
- **Epoch 450 实测监控时序**（`sysmon_live_epoch450.jsonl`，65 次有效 `monitor` 轮询）：
  - 配置值 `monitor_interval_s = 2.0 s`（为每次轮询结束后的 `sleep` 间隔），叠加每次 `xsdb` 读回耗时约 `2.57 s`，实际采样间隔为：**最小 `4.4959 s`、中位 `4.5692 s`、均值 `4.5690 s`、最大 `4.6303 s`**（首轮 `4.6547 s`，末轮 `297.0734 s`）。
- **代码补齐**（`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py`）：
  1. 新增 `monitor_max_stale_s`（`--monitor-max-stale-s`，`formal_a3` 默认 `15.0 s`，即约 `3.2×` 实际轮询周期），在主监督循环中独立监控距上次有效遥测的耗时，超限即触发 `monitor_stale` 安全停机；
  2. 在 `supervisor_summary` 与 `multich_summary` 中新增 `monitor_timing` 字段，精确记录：`configured_interval_s`、`max_stale_s`、`valid_polls`、`actual_interval_{min,median,mean,max}_s`、`poll_duration_max_s`、`max_gap_without_valid_reading_s`、`fault_to_stop_confirmed_s`；
  3. 补齐 `0xAF510008` 的严格健康校验（`_validate_regs_health`）：强制要求 `0x58`（不可纠 FEC）与 `0x5c`（RX 诊断字）存在；运行期与停机末次读回均拒绝 `0x58 > 0` 或增量 `> 0`、拒绝 `gt_rx_lpm=True` 时 `0x5c bit[14]`（`live.gt_rxlpmen`）退回 `0`（DFE）、拒绝 `live.rx_aligned`/`rx_status`/`block_lock_all20` 为 `0`；
  4. 在 `decode_t510_rx_diag()` 中显式输出 `txbuf_sticky_note` 注明 `0x5c bit[25]` 的判读规则。

### 2.2 `0x5c` 中基线恒置 TX 缓冲 Sticky 位的判读说明
- 根据 `rtl/t510_board_r4_8t8r_top.sv`（lines 703–765），`0x5c` 位 `[25]`（`0x0200_0000`，即 `sticky.gt_txbuf_err`）锁存 `r_gt_txbuf[1] | r_gt_txbuf[3] | r_gt_txbuf[5] | r_gt_txbuf[7]`。
- 在 Epoch 450 实测中，`0x5c` 从空闲基线、全部 65 次采集中轮询直到停机末次读回**恒为 `0x020040ff`**（`live.gt_rxlpmen=True`，`sticky.gt_txbuf_err=True`，其余 13 个 sticky 位全为 `False`）。
- **判读口径**：该位在 `0xAF510008` 的 CMAC TX 缓冲配置下从基线起即恒置，属于**非致命基线常驻态**，不可作为运行期新发故障判据；其余 sticky 位（`bits[24:16]` 与 `bits[29:26]`）在基线全为 `0`，连同 `live` 状态位与 `0x48`/`0x58` 共同构成有效故障判据。

### 2.3 正式入口（`run_sync_multich`）Epoch 450 真实读回夹具自测结果（15/15 PASS）
- 测试脚本：`scripts/test_a3_epoch450_guards.py`
- 外部证据目录（含源码快照 `source_snapshot.json` 与 `epoch450_guards_summary.json`）：`/home/dingjl/apertureforge/build/gem-guards-epoch450-20261217-01`
- 同步回归通过：`test_a3_epoch450_guards.py` **15/15 PASS**、`test_a3_rf_char_and_guards.py` **10/10 PASS**、`test_af_sync_multich.py` **72/72 PASS**、`node --test "tests/*.test.mjs"` **37/37 PASS**。

| # | 用例名称 | 注入场景 | 整轮判定 | `CTRL` 空闲 | `DAC_CTRL=0` | 子进程回收 | `sync_diag_lock.json` | 异常到确认停机耗时（离线夹具） | 关键拒绝/中止原因 |
|---|---|---|---|---|---|---|---|---:|---|
| 1 | `01_normal_pass_regression` | Epoch 450 真实读回（含 `0x5c=0x020040ff`） | **PASS** | 是 | 是 | 是 (`reader,verifier`) | 否 | —（`valid_polls=6`） | 无（验证基线 sticky 位不误杀） |
| 2 | `02_missing_0x58_uncorr_fec` | 采集中缺 `0x58` | FAIL | 是 | 是 | 是 | 否 | `0.064 s` | `monitor_abort:missing_t510_rx_fec_uncorr_0x58` |
| 3 | `03_missing_0x5c_rx_diag` | 采集中缺 `0x5c` | FAIL | 是 | 是 | 是 | 否 | `0.070 s` | `monitor_abort:missing_t510_rx_diag_stat_0x5c` |
| 4 | `04_lpm_regressed_to_dfe` | 采集中 `0x5c=0x020000ff`（LPM→DFE） | FAIL | 是 | 是 | 是 | 否 | `0.070 s` | `monitor_abort:t510_gt_rx_lpm_regressed_to_dfe:0x020000ff` |
| 5 | `05_telemetry_timeout` | 采集中遥测超时（`> monitor_timeout_s`） | FAIL | 是 | 是 | 是 | 否 | `0.073 s` | `monitor_abort:monitor_cmd_failed:rc=-15:timed_out=True` |
| 6 | `06_telemetry_stale` | 采集中遥测陈旧（`0.463s > max 0.450s`） | FAIL | 是 | 是 | 是 | 否 | `0.098 s` | `monitor_stale:0.463s>max_0.450s` |
| 7 | `07_temp_oob` | 采集中温度越界（`75.89 °C > 75.0 °C`） | FAIL | 是 | 是 | 是 | 否 | `0.069 s` | `monitor_abort:sysmon_temp_out_of_range:75.89C:max=75.0C` |
| 8 | `08_vccint_oob` | 采集中电压越界（`0.8174 V < 0.820 V`） | FAIL | 是 | 是 | 是 | 否 | `0.064 s` | `monitor_abort:sysmon_vccint_out_of_range:0.8174V` |
| 9 | `09_link_unlock` | 采集中失锁（`0x48=0x00010001`） | FAIL | 是 | 是 | 是 | 否 | `0.068 s` | `monitor_abort:t510_latched_fault:0x00010001` |
| 10 | `10_uncorr_fec_increment` | 采集中 `0x58` 增量 `0 -> 2` | FAIL | 是 | 是 | 是 | 否 | `0.069 s` | `monitor_abort:t510_rx_fec_uncorr_nonzero:2:delta=2` |
| 11 | `11_final_readback_only_lpm_dfe` | **仅停机末次读回** LPM→DFE | FAIL | 是 | 是 | 是 | 否 | —（正常停机后拒判） | 仅 `failed=['t510_fault_regs_ok']` |
| 12 | `12_final_readback_only_missing_0x58` | **仅停机末次读回**缺 `0x58` | FAIL | 是 | 是 | 是 | 否 | —（正常停机后拒判） | 仅 `failed=['t510_fault_regs_ok']` |
| 13 | `13_final_readback_only_uncorr_fec` | **仅停机末次读回** `0x58=3` | FAIL | 是 | 是 | 是 | 否 | —（正常停机后拒判） | 仅 `failed=['t510_fault_regs_ok']` |
| 14 | `14_final_readback_only_vccint_oob` | **仅停机末次读回** `VCCINT=0.8174 V` | FAIL | 是 | 是 | 是 | 否 | —（正常停机后拒判） | 仅 `failed=['sysmon_ok']` |
| 15 | `15_unconfirmed_stop_locks_restart` | 故障停机读回失败（`rc=1`） | FAIL | —（未确认） | —（未确认） | 是 | **是（锁定重开）** | `None`（未确认） | `restart_inhibited=True` + 生成 `sync_diag_lock.json` |

> 注：离线夹具中 `fault_to_stop_confirmed_s` 为 `0.064..0.098 s`；在 81 实板上，`safe_stop_ctrl` + `safe_stop_dac` 两次串行 `xsdb` 约需 `5..6 s`，叠加单次监控周期约 `4.57 s`，预计实板从物理异常出现到确认停机为 `~6..11 s`（遥测卡死最坏为 `15 s + 6 s ≈ 21 s`）。

---

## 3. DMA 余量验证（Item 3）

### 3.1 Epoch 450 实板三个指标的分离报告
从 `/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/af-sync-8t8r-300s-20261217-01_reader.stderr.log`（`1,500,000` 次 `128,512 B` = 16 帧同步 `read()`，全程 `seq_gaps=0`、`overruns=0`、`bad_len=0`）分离统计：
1. **同步 `read()` 耗时（`read_dur_ms`）**：3 次 `>= 3.0 ms` 慢读分别为 `3.003 ms`、`4.457 ms`、`3.436 ms`（最大 `4.457 ms`）。
2. **实际读间隔（`gap_ms = read_dur_ms + user_gap_ms`）**：对应为 `3.024 ms`、`4.483 ms`、`3.465 ms`（最大 `4.483 ms`）；其中用户态线程在两次 `read()` 之间的空隙 `user_gap_ms` 仅为 `0.021 ms`、`0.026 ms`、`0.029 ms`（全程最大 `0.130 ms`），说明瓶颈位于内核 XDMA 同步 `read()` 完成/中断唤醒路径而非用户态调度。
3. **缓存占用分离**：
   - **用户态 reader→writer 环形缓冲**：慢读时刻 `ring_occ = 16` 帧，全程高水位 `ring_hwm = 319` 帧（远未满）；
   - **KU5P `0xAF000016` FPGA 桥缓存**（`hybrid_4p5ms`：`m_clk` 256-bit FIFO 总计 `90,112` beats = `2,883,584 B` $\approx 359$ 帧）：该版本位流无运行期实时水位寄存器，峰值占用由下方 RTL 精确反压仿真量化。

### 3.2 离线 RTL 停顿长度与突发相位扫描（Vivado 2025.1 XSim，`SIM PASS`）
- 仿真平台：`sim/tb_af_bridge_phase_sweep.sv`（针对 `rtl/af_core100g_pcie_bridge.sv` 精确 `0xAF000016` 参数：`URAM_DEPTH=32768, URAM_EXTRA=16384, BRAM_DEPTH=32768, BRAM_EXTRA=8192, BRAM_CASCADE=4, COMPACT_TKEEP=1`，恢复排空率 `2.0 GB/s`）
- 外部证据目录（含源码快照与完整 `xsim_phase_sweep.log`）：`/home/dingjl/apertureforge/build/gem-bridge-margin-sweep-20261217-03`
- 精确建模 T510 8T8R **10 kHz × 8 帧背靠背突发**（精确 `32,226` `s_clk` 周期 = `100.000 µs`），并与 **均匀 12.5 µs** 及 **初始 16 帧积压（1 个 `read()` 块）** 对比：

| 场景类别 | 标签 | 相位 `phase_us` | 初始积压 (帧) | 纯零-`tready` 停顿 (`µs`) | `tx` | `rx` | `drop` | FPGA 峰值占用 (帧) | `trunc` / `perr` | `seq_gaps` | 恢复后整帧排空 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| 10 kHz 突发（最坏相位扫描） | `burst_4350_p99` | 99.0 | 0 | 4350.0 | 584 | 584 | **0** | 352 | 0 / 0 | 0 | `clean_drain=1` |
| 10 kHz 突发（最坏相位扫描） | `burst_4390_p99` | 99.0 | 0 | 4390.0 | 584 | 584 | **0** | 356 | 0 / 0 | 0 | `clean_drain=1` |
| **最坏相位无损边界** | **`burst_4400_p99`** | **99.0** | **0** | **4400.0** | **584** | **584** | **0** | **358** | **0 / 0** | **0** | **`clean_drain=1`** |
| **最坏相位首次丢帧点** | **`burst_4410_p99`** | **99.0** | **0** | **4410.0** | **584** | **582** | **2** | **360** | **0 / 0** | **1** | **`clean_drain=1`** |
| 10 kHz 突发（相位对比） | `burst_4450_p5` / `p99` | 5.0 / 99.0 | 0 | 4450.0 | 592 | 592 / 590 | **0 / 2** | 359 / 360 | 0 / 0 | 0 / 1 | `clean_drain=1` |
| Epoch 450 最长间隔 6 相位扫 | `burst_4483_p0..p99` | 0/5/25/50/75/99 | 0 | 4483.0 | 592 | 589–590 | **2–3** | 360–361 | 0 / 0 | 1–2 | `clean_drain=1` |
| 超界丢帧恢复验证 | `burst_4500_p99` | 99.0 | 0 | 4500.0 | 592 | 585 | **7** | 361 | 0 / 0 | 4 | `clean_drain=1` |
| 超界丢帧恢复验证 | `burst_4600_p99` | 99.0 | 0 | 4600.0 | 600 | 585 | **15** | 361 | 0 / 0 | 4 | `clean_drain=1` |
| 均匀 12.5 µs 对照 | `unif_4450` / `4483` / `4500` | 0.0 | 0 | 4450 / 4483 / 4500 | 592 | 592 / 591 / 590 | **0 / 1 / 2** | 357 / 359 / 359 | 0 / 0 | 0 / 1 / 1 | `clean_drain=1` |
| 含 16 帧初始积压（1 `read()` 块） | `bk16_4150_p99` / `4200` / `4250` | 99.0 | 16 | 4150 / 4200 / 4250 | 584–592 | 582 / 577 / 582 | **2 / 7 / 10** | 360–361 | 0 / 0 | 1 / 4 / 1 | `clean_drain=1` |

- **核心工程结论**：
  1. 在真实 10 kHz × 8 帧突发下，KU5P `0xAF000016` 桥在最坏相位（停顿恰在突发到达前 1 µs 开始）且空队列起停时，**无损吸收停顿上限为 `4.400 ms`**（峰值 `358` 帧），**首次丢帧点为 `4.410 ms`**（`drop=2`）。若停顿前已积压 1 个 `read()` 块（16 帧），无损上限收缩至 **`< 4.150 ms`**（`4.150 ms` 已丢 2 帧）。
  2. **全部 21 组仿真（含丢 15 帧）恢复后均 `trunc=0, perr=0, out_beat_in_frame=0, tx == rx + drop`**，证明桥路丢帧严格发生在整帧边界，恢复后无残帧污染。
  3. **为何 Epoch 450 在 `gap_ms=4.483 ms` 时未丢帧？** 因为该 `4.483 ms` 中 `4.457 ms` 处于同步 `read(128512)` 内部，C2H 描述符在阻塞前已就绪并吸收了该次 `16` 帧（约 `200 µs`）进入主机内存，使得 FPGA 侧实际零-`tready` 停顿约为 `~4.25..4.28 ms`（落在 `4.400 ms` 边界内）。但余量已非常薄（仅 `~0.12..0.15 ms`），若 30 分钟长测中出现一次 `>= 4.6 ms` 的内核调度/中断抖动，即可能触发首帧丢弃。

### 3.3 待审批的单独受监督实板 DMA 压力诊断方案（`NOT RUN`，留待复核及授权）
- **目的**：在不改动驱动（`xdma poll_mode=0`）和位流（`0xAF510008` + `0xAF000016`）的前提下，实测宿主侧人工注入确定性 `user_gap_ms` 停顿时，实板首次出现 `ku5p.bridge_drop > 0` 的实测阈值与恢复后整帧排空行为。
- **操作方式**：在独立的短时诊断（每档 `30 s`，使用新代次如 `epoch 470..474`）中，仅在测试用 `af_xdma_sync_read` 诊断参数（如 `--inject-stall-ms` 在 `t=15 s` 注入单次用户态停顿，**不**影响正式 `af_xdma_sync_read` 默认路径）下，按 `3.0 ms -> 3.8 ms -> 4.1 ms -> 4.3 ms -> 4.5 ms` 阶梯递增注入单次停顿。
- **停机条件**：任一档出现 PL 温度 `> 75 °C`、`VCCINT < 0.820 V`、失锁、不可纠 FEC `> 0`、`bad_len > 0`、残帧（`frames_bad > 0`）或停机无法确认时立即终止全部后续档位；`4.5 ms` 档触发 `bridge_drop > 0` 并确认无残帧后即结束诊断。
- **判据**：
  - `<= 3.8 ms` 档：`bridge_drop == 0`、`seq_gaps == 0`、`frames_bad == 0`；
  - 越界档（预计 `4.1..4.5 ms`）：允许 `bridge_drop > 0` 且与 `seq_gaps` 守恒（`t510_tx == bridge_in == bridge_out + bridge_drop`），但必须严格满足 **`frames_bad == 0`、`bad_len == 0`、`bridge_inflight_residual == 0`**（恢复后整帧排空无污染）。

---

## 4. 有人值守 600s 8T8R 热稳定诊断方案（Item 4，`NOT RUN`）

- **冻结执行包**：`/home/dingjl/apertureforge/build/gem-thermal-600s-plan-20261217-01/`
  - 启动脚本：`capture_600s_thermal_diag.sh`（默认受 `LIVE_THERMAL_DIAG_AUTHORIZED=1` 锁保护，**本轮未运行**）
  - 现场执行清单与人工记录表：`pre_run_checklist_and_manual_log.md`
- **拟定窗口与配置**：`epoch = 460`，时长 **`600.0 s`**（覆盖旧版约 `526 s` 失锁时间点并外推 `+74 s`），预期帧数 `48,000,000`（`sample_idx 0..5,999,999`）；完全沿用 300s 已通过的 8 路物理回环、激励（`0:100..7:800 >= 25000`）、LPM、同步 XDMA、CPU 绑核与风道/供电设置。
- **全程记录项**：T510 PL SYSMON 温度与 `VCCINT`（`sysmon_live.jsonl`，含新增 `monitor_timing`）、两端光模块外壳温度与 `qsfp_0_intl`（人工每 120s 及 526s 节点记录）、双向 FEC（T510 `0x54`/`0x58` + KU5P VIO `fec_corr`/`fec_uncorr`）、失锁/复位（`0x48`/`0x4c`/`0x5c`）、DMA 最坏 `read_dur_ms`/`gap_ms`/`user_gap_ms`、`ring_hwm`、全链路帧数守恒与停机排空。
- **值守与停机方法**：须在开跑前填写现场值守人信息并完成 T510 DAP 恢复核验；软件优先 `Ctrl+C` 触发安全停机（确认 `CTRL` 空闲与 `DAC_CTRL=0`），硬件兜底直接断开 T510 板端 `SS-12D06L5` 开关或 12 V DC 插头。
- **在缺外置功率计前提下，本轮 600s 诊断能回答的问题**：
  1. 切换 LPM 后，600s 连续满载是否彻底消除旧版约 `526 s` 处的 100G CMAC 失锁与不可纠 FEC；
  2. T510 PL 结温在 `300 s -> 600 s` 区间能否收敛于 `70 °C` 以下（还是持续爬升逼近 `75 °C`），以及 `VCCINT` 是否稳定在 `0.820 V` 以上；
  3. 两端 QSFP28 光模块外壳在 600s 下的温升是否仍在商业级 `70 °C` 规格内；
  4. 600s 内同步 XDMA 是否会出现超过 `4.40 ms` 有效停顿的慢读抖动导致首次丢帧。
- **正式 30 分钟（1,800s）长测单独保留的待办（BLOCKED / TODO）**：
  - 补齐 T510 12 V 输入端外置电压/电流/功率连续测量（满足 `11.4..12.6 V`、$I_{\text{in}} \le 5.5\text{ A}$、$P_{\text{in}} \le 66\text{ W}$ 证据）；
  - 依据 600s 诊断的温度收敛斜率、`VCCINT` 最低值与 DMA 最坏读间隔结果，决定是否可直接进入 1,800s 正式长测，或先优化散热/电源/DMA 余量。


## 6. 复核整改与离线终验（针对 Codex `cx-8t8r-prethermal-review-20261217-tBJDo9`）

2026-12-17（北京时间 20:35）针对 Codex 独立复核（`/home/dingjl/apertureforge/build/cx-8t8r-prethermal-review-20261217-tBJDo9/review.zh-CN.md`，结论 `HOLD`）完成四项闭环整改与离线回归，**本轮未启动 600 s 热测，未操作 JTAG、未恢复 DAP、未改动供电，1,800 s 正式长测继续暂停**（`OFFLINE PASS / D0 PREFLIGHT_ONLY / 600s THERMAL DIAG NOT RUN / 1800s FORMAL HOLD / DETECTOR NOT VERIFIED`）。

### 6.1 600 秒入口射频激励修正与假设备回归（Item 1）
- 冻结启动脚本 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/field/capture_600s_thermal_diag.sh` 已补齐漏传的 `--rf-loopback-comb` 与 `--reject-existing-out-dir`，并在访问设备前串联三道门禁：`LIVE_THERMAL_DIAG_AUTHORIZED=1` 授权校验、输出目录非存在校验及 `node scripts/agent-brief.mjs --before A3-300S` 预检。
- 新增 `scripts/test_a3_600s_entry_and_manual_stop.py` 直接解析冻结启动脚本的实际命令行参数走离线状态机假设备回归（`/home/dingjl/apertureforge/build/gem-600s-entry-manual-stop-20261217-02/summary.json`）：
  - 8 个 DAC bank（`0..7`）各自经 `dow -data` 装载并读回核验 **`16,384` 字单音波形**，首尾字与 Epoch 450 `build_rf_loopback_tone_words(ch)` 逐字一致；
  - 八路 RF 签名槽位仍为 **`100–800`**（`0:100:25000..7:800:25000`）；
  - 源端限窗寄存器 `0x50` 写入与回读均为 **`0x805B8D7F`**（`0x80000000 | 5,999,999`），样本范围 `0..5,999,999`，目标 **`48,000,000` 帧 / `6,000,000` 个完整八路时刻**；
  - 保留起/中/末各 5 秒切片（`start:0:49999`、`mid:2975000:3024999`、`end:5950000:5999999`）。

### 6.2 值守人人工停机修复与全阶段信号回归（Item 2）
- 修复 [scripts/af_sync_diag.py](scripts/af_sync_diag.py)（`run_bounded_control_cmd` 捕获 `BaseException` 并在重新抛出前按进程组 `SIGTERM → SIGKILL` 回收在途 `xsdb` 子进程）、[scripts/af_dma_supervisor.py](scripts/af_dma_supervisor.py)（`run_supervised_capture` 在 `READY` 等待、`start_stream` 启流与采集主循环统一响应 `manual_stop_event` 与 `BaseException`）与 [scripts/af_sync_multich.py](scripts/af_sync_multich.py)（主线程统一安装 `SIGINT`/`SIGTERM` 处理器，预热/启流/采集均走同一套有时限安全停机流程；进入清理后屏蔽二次信号干扰，确认 `CTRL` 空闲、`DAC_CTRL=0`、子进程回收，无法确认则写入 `sync_diag_lock.json` 锁定重开且整轮必判 `FAIL`）。
- 8 项人工停机反例全通（`/home/dingjl/apertureforge/build/gem-600s-entry-manual-stop-20261217-02/summary.json`）：
  - `02_sigint_prepare_after_ch0`（复现 Codex 第一路预热后 Ctrl+C 反例）：`CTRL=0x01cc0080`、`DAC_CTRL=0x00000000`、`lock=False`、`status=FAIL`；
  - `03_sigterm_prepare_inflight_cmd`（预热中在途控制命令收到 `SIGTERM`）：在途子进程被立即回收且无迟到写、`CTRL=0x01cc0080`、`DAC_CTRL=0x00000000`；
  - `04_sigint_prepare_stop_readback_fail`（预热中 `SIGINT` + 停机读回失败）：`restart_inhibited=True`、`sync_diag_lock.json` 已写入；
  - `05_sigint_start_stream_inflight_cmd`（启流中在途控制命令收到 `SIGINT`）：`cancel_start` 回收在途子进程、无迟到启流、`CTRL=0x01cc0080`、`DAC_CTRL=0x00000000`；
  - `06_sigterm_start_stream_stop_readback_fail`（启流中 `SIGTERM` + 停机读回失败）：`restart_inhibited=True`、`sync_diag_lock.json` 已写入；
  - `07_sigint_capture_inflight_monitor_cmd`（采集中监控 `xsdb` 在途收到 `SIGINT`）：监控与 reader/verifier 子进程全部回收、`CTRL=0x01cc0080`、`DAC_CTRL=0x00000000`；
  - `08_sigterm_capture_normal_stop`（采集中 `SIGTERM`）：安全停机、`CTRL=0x01cc0080`、`DAC_CTRL=0x00000000`；
  - `09_sigterm_capture_stop_readback_fail`（采集中 `SIGTERM` + 停机读回失败）：`restart_inhibited=True`、`sync_diag_lock.json` 已写入。
- 原有 15 项自动停机反例在新目录复跑 **`15/15 PASS`**（`/home/dingjl/apertureforge/build/gem-guards-epoch450-20261217-02/epoch450_guards_summary.json`），同时 `test_a3_rf_char_and_guards.py` **`10/10 PASS`**、`test_af_sync_multich.py` **`72/72 PASS`**、`node --test "tests/*.test.mjs"` **`37/37 PASS`**。

### 6.3 D0 刷新、冻结候选签核与访问设备前拒绝反例（Item 3）
- 已在独立新目录刷新全部受主机代码变更影响的 D0 检查（`python3 -B af.py status`：`PREFLIGHT_ONLY`、`HOST_IDLE`、`refcnt=0`、`blockers=[]`）：
  - `guard-test`：`19/19 OFFLINE_PASS` → `/home/dingjl/apertureforge/build/cx-d0-guard-20261217-202030-dbf4a5be`
  - `stop-test`：`6/6 OFFLINE_PASS` → `/home/dingjl/apertureforge/build/cx-d0-stop-20261217-202039-eac7861f`
  - `dma-test`：`OFFLINE_PASS` → `/home/dingjl/apertureforge/build/cx-d0-dma-20261217-202039-b395bc32`
- **保留 Epoch 450 历史签核不动**：`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01/a3-short-signoff.json` 保持原样未修改。
- **新建本次 600 s 热测冻结候选目录**：`/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/`，其 `a3-short-signoff.json` 登记本次完整产物哈希：
  - `t510_board_r4_8t8r_top.bit`：`c5ddbd8d054d0d38d2999a31987b44cca298f3fe0c36b4c18af0a30f622b069e`
  - `field/capture_600s_thermal_diag.sh`：`5792ee4d3638cc9be9c8ae7df6fb09da0dced7f1e02a920e8a9a64e26596df79`
  - `field/onsite_600s_thermal_checklist.zh-CN.md`：`3406a5791588bfd7c2e14467c6a2b490ecb273423c253545abf714c4ba391eb4`
  - `scripts/af_sync_multich.py`：`a68f63e638fa1b65f8b44d5a5b4bfc4fd81b1e89eff8cfe6ab34f3f6fe6efb47`
  - `scripts/af_sync_diag.py`：`03c121582c4e02cbd2ad663373d180ac08ae533031dd03147ce32fc812696413`
  - `scripts/af_dma_supervisor.py`：`d8ff951f530b426500d31d4d0b24e79920e7c0a746d7d5ea6ece6f4b71c8aca8`
  - `af_xdma_sync_read`：`6f9bafc2eeb6808c327785b6f13f9233a251fe248f8423995196d7621feb3ca7`
  - `af_a0_verify`：`c3a87bfe4b29bbf6c9c0f6b41da64b0f51e955f6fdff282ccd1ebcdc5147c504`
- **冻结产物预检通过**：`node scripts/agent-brief.mjs --before A3-300S /home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01` 退出码 **`0`**（原始输出与退出码保存在 `/home/dingjl/apertureforge/build/gem-600s-preflight-20261217-02/{preflight.log,preflight.exit,source_snapshot.json}`）。
- **5 项访问设备前拒绝反例全通**（`device_touched=false`，`/home/dingjl/apertureforge/build/gem-600s-entry-manual-stop-20261217-02/summary.json`）：缺授权（`rc=2`）、输出目录已存在（`rc=2`）、缺签核（`rc=3`）、哈希不符（`rc=3`）、D0 过期（`rc=3`）。
- **最终冻结启动命令（未执行，待 Codex 复核与现场授权）**：
  ```bash
  LIVE_THERMAL_DIAG_AUTHORIZED=1 bash /home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/field/capture_600s_thermal_diag.sh
  ```

### 6.4 一页可勾选现场条件清单（Item 4）
- 冻结清单文件：`/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/field/onsite_600s_thermal_checklist.zh-CN.md`（已纳入 `a3-short-signoff.json` 哈希校验）。
- 明确覆盖：
  1. 获授权后的 DAP `0x30000021` 恢复步骤与单一 `TCP:127.0.0.1:3146` 串行连续 3 次只读核对（T510 `0xAF510008`、`RFCLK 384 MHz`、`CTRL` 空闲、`DAC_CTRL=0`、LPM `0x64=1`、链路与 `0x58`/`0x5C` 连续读回）；
  2. 双端 QSFP28 实物标签拍照确认型号、厂家规定壳温测点/上限/仪表误差/高频记录间隔（`<= 15–30 s`）及停机线，明确冻结位流无 DOM/DDM 温度读回、`IntL` 仅为通用告警（T510 对应 **`CMAC_STAT 0x28[4]`**）、禁用笼子温度或未标定裸金属红外替代、**无法可靠取得双端壳温立即暂停**；
  3. 整板 12 V 输入功率继续标为 `UNMEASURED_EXTERNAL_METER`；
  4. 结合 DS926 推荐 `0.825–0.876 V`、Epoch 450 最低 `0.8242 V`（22 次 `< 0.825 V`）与片上 SYSMON 误差不确定性写清继续条件与不等 `0.820 V` 的现场人工软停线（持续 `< 0.823 V` 或 `0.820–0.824 V` 单调下滑即停）；
  5. 值守人登记、统一时钟对齐（预热/起采/PL 温压/光模块壳温/`526 s`）与软件停机失效时的独立物理断电方式。


## 2026-12-17 21:42 Codex 直接修复与现场条件

统一了预热、切片准备、移交采集监督器所用的异常清理。原反例在八路已启用后发送 SIGINT 或 SIGTERM，退出时 DAC 仍为 0xff。新版三项交接边界反例复验通过。两种信号均在启流之前触发停机，确认成功时 CTRL 空闲与 DAC 归零，回读失败保留重开锁。整体入口 17/17、自动停机 15/15、多路 72/72、Node 37/37、D0 守卫 19/19、停机 6/6、DMA 离线通过。用最终哈希复跑 A3-300S 预检退出 0。候选与冻结现场清单在 `/home/dingjl/apertureforge/build/cx-t510-8t8r-600s-thermal-20261217-RlcyQQ`；原始运行数据和旧签核各自留存。射频配表、限窗和启动参数已经离线核对，600 秒的实板数据完整性留待诊断。

本轮 600 秒诊断将光模块壳温和整板输入功率记未测。现场核对 DAP、LPM、链路、值守与独立停机安排，继续观察上轮温压边界与 526 秒附近表现。现场授权前保持离线，1,800 秒继续暂停。

## 2026-12-17 22:15 Codex · 实板 600 秒热测提前停止（epoch 460）

**结论：BOARD DIAGNOSTIC FAIL，约 359.51 秒停流。未覆盖旧故障点 526 秒，1,800 秒正式长测继续暂停。** 保留 epoch 450 的 300 秒 BOARD PASS 作为对照。此次获用户现场授权，仅启动了一次，T510 `0xAF510008`、KU5P `0xAF000016`、LPM、同步 XDMA `poll_mode=0`、NUMA 1 和 reader/writer/verifier 绑核沿用原配置。两端光模块壳温与 T510 整板 12 V 输入功率记录为未测。未做压力注入、改驱动或调整供电。

### 恢复与停机

- 现场确认 T510 重新上电、JTAG 插回。通过单一 3146 会话先加载同一签核位流，随后连续三次 DAP 读回成功。空闲 RF 时钟约 384.001 MHz、VCCINT 0.8473–0.8474 V、DAC 为零。初始化时 LMK PLL1 未立即锁定，随后三次读回确认两颗 PLL 均锁定。冷启动 T510 RX 诊断曾见 FEC 已纠 333、不可纠 5，采集入口设置 LPM 并清计数后从零起跑。
- 发流准备开始于北京时间 22:06:27，采集监督器 22:08:21 启动，故障监控行在 22:14:20.877 落盘，22:14:26 前停机回读确认 `CTRL=0x01cc0080` 与 `DAC_CTRL=0`。停机动作约 5.22 秒。控制、读取与校验进程均回收。事后独立 `af.py doctor` 确认 `HOST_IDLE`、`refcnt=0`、`readers=[]`。有一份终态接收桥快照、计数残余为零。正式排空签核因为失锁、缺帧且无正常停流边界而未通过。

### 证据与归因

| 时间 | 现象 | 已经确认的事实 |
|---|---|---|
| 首帧（验证器索引 3） | 第 4 条射频链（`ch=3`，slot 400）未达到 25,000 的冻结阈值 | 首帧幅度 21,878.6，整轮该路收到的 3,568,487 帧均未通过。其余 7 路签名通过。对起、中段切片各抽取前 128 个八路时刻，slot 400 对该路始终为八个预期 slot 中最强，幅度中位 21,331.0 与 12,481.3。旧 epoch 450 起段相同抽样中位 948,463.7。需定位物理链路、初始化与实际幅度变化。 |
| 约 60.52 秒（按序号和 80,000 帧/秒折算） | 首次 199,162 帧缺口 | 在缺口出现在主机日志前，reader 两次读之间出现 `user_gap_ms=2493.952`，随后一次 `read()` 仅 0.196 ms，记录的前后 CPU 均为 24。此后还有 135.441、10.545、35.934 ms 的读间停顿。主机出现了秒级未读，足以压满毫秒级接收桥。调度、其他负载或执行路径仍待查证。当前账号无权读取完整内核日志。 |
| 352.6842 秒（`FAULT_FIRST_SIDX=3526842`） | T510 RX 出现一次对齐丢失并触发安全停机 | 失锁最长约 3.738 ms，T510 RX 不可纠 FEC 7、KU5P RX 不可纠 FEC 3，双向校正计数均为 0。T510 记录 264 个源端 FIFO 丢弃，未置数据面复位位。事后链路重新锁定，历史故障位仍保留。 |
| 活跃窗至提前停机 | 确认温压读数和限制 | 77 条正常运行监控样本，间隔最大 6.151 秒。最高结温 68.05 °C，最低核心电压读回 0.8237 V，33 条正常运行读数低于 0.825 V。故障行 67.31 °C、0.8242 V，温压保护和独立提前停机监视均未触发。当前读数无法判定失锁的热电成因，也缺乏 600 秒温稳结论。 |

逐级账本为 T510 发出 28,760,568、KU5P UDP 28,760,568、桥接收 28,760,561、桥输出/XDMA/校验器均 28,547,905。桥丢弃 212,656，FCS/UDP 错误计数 7，总缺口 212,663，与 12 个 reader 序号缺口的缺帧数之和一致。原 JSON 的 `estimated_post_stop_tail_drops=212649` 在此处只是没有有效切分边界时的估算，`tail_drop_attribution_verified=false`。早在正常发流时已观测到上述缺口，不将这些帧计作获证停流尾帧。源端因提前停止而少发送的 19,239,432 帧（约 240.493 秒）另列。起、中各 5 秒切片的 SHA-256 独立复核成功，末段未到达，保留异常切片。

### 下次接手

保持当前硬件配置及 1,800 秒暂停。优先并行离线追查两处问题：用 epoch 450/460 原始切片和同期配表确定第 4 条射频链衰减来源，保留 25,000 门槛；按 reader 首错时间轴核对 CPU 24 的可见同核负载、上下文切换、停写/停读链并检查缺乏正常停流边界时的尾流展示。秒级主机停顿远超这版 KU5P 已测的毫秒级桥缓冲，单靠增大现有 FIFO 不能闭环。下轮如单独获现场授权，先用短诊断核对八路 RF 幅度与序号，再研究长窗的双向链路/RX 错误时间线。现次没有重新启动热测。

### 证据路径

- 候选与现场恢复在 `/home/dingjl/apertureforge/build/cx-t510-8t8r-600s-thermal-20261217-RlcyQQ`。位流 SHA-256 `c5ddbd8d054d0d38d2999a31987b44cca298f3fe0c36b4c18af0a30f622b069e`。恢复原始记录在子目录 `field_dap_20261217-tYqGdA`，连续三次读回在 `stable-reads-DmwCXS`；现场启动、监控、LMK 和退出记录在 `onsite-confirmed-w51ueF`。
- 实板数据在 `/home/dingjl/apertureforge/build/cx-thermal-600s-epoch460-20261217-RlcyQQ`。主摘要 SHA-256 `2a2400b99b2cf64d2090c2793ba4bfbd96c1069c60efb3d69c8f325a4fbe864a`，`sysmon_live.jsonl` SHA-256 `f79f94a3f7df47832b6e62ca416ba43ce44ef6cb38eb7d65ba47c2775e485b99`，`slices/SHA256SUMS` 含两份完整切片。
