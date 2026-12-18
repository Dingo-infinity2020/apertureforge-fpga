# 8T8R Epoch 468 后软件收尾、供电散热现场方案与 DAC VOP 降功耗离线验收报告（2026-12-18）

- **时间**：北京时间 2026-12-18 13:05
- **执行方**：Gemini（直连 81 MCP，离线独立实现、自测与预检）
- **对应执行书**：[Epoch 468 独立审阅与下一阶段执行书](a-recovery-8t8r-epoch468-review-20261218.zh-CN.md)
- **当前总状态**：**`OFFLINE PASS / WAIT FIELD`**（用户确认尚未实施新的硬件改动；未在无硬件改善条件下重复跑 600 s 实板；1,800 s 继续暂停；`DETECTOR NOT VERIFIED`；双端 QSFP28 壳温与整板 12 V 功率允许记录未测）
- **保持冻结的配置**：`T510 0xAF510008`、`KU5P 0xAF000016`、`LPM`、默认 GT TX EQ、同步 XDMA `poll_mode=0`、NUMA 1 绑核、`25,000` 射频门槛；本轮未重新综合任何 RTL；当前板卡/主机保持安全空闲（`HOST_IDLE / refcnt=0 / CTRL=0x01D40080 / DAC_CTRL=0 / LPM=1 / dap_locked=false`、`/dev/shm` 零残留）。

---

## 一、S1–S4 软件收尾与离线全量回归验收

### 1.1 已落地修复清单与文件指纹

| 项目 | 修改文件（SHA-256 前 16 位） | 核心实现与边界保护 |
|---|---|---|
| **S1 正式入口与参数保护** | `scripts/af_sync_multich.py` (`45291fa0552d5a22`)<br>`gem-t510-8t8r-600s-thermal-cand-20261218-02/field/capture_600s_thermal_diag.sh` (`6f2039cfb107f26c`) | 1. 冻结入口脚本移除任意 `"$@"` 透传，仅允许显式 `--epoch <正整数>`（默认 `EPOCH=469`），拒绝 `--no-stage-capture`、`--min-vccint-v 0.5` 等任意参数覆盖且接触设备前退出 `2`。<br>2. `af_sync_multich.py` 在 `formal_a3` 模式下于接触硬件前直接拒绝 `stage_capture=False`（`formal_a3_cannot_disable_staging`）及 live 模式下 `require_tmpfs=False`（`formal_a3_requires_tmpfs`）；`strict_stage_required = bool(formal_a3) or (stage_capture is True)`。 |
| **S2 RAM 暂存异常与搬迁完整性** | `scripts/af_sync_multich.py` (`45291fa0552d5a22`)<br>`scripts/test_capture_staging.py` (`5a6a78d4f74332ac`) | 重写 `_flush_capture_stage` 为「`shutil.copy2` 至同目录临时文件 → 校验大小与源/目标 SHA-256 → `os.replace` 原子发布 → 仅在校验与发布全部通过后 `os.unlink` 源暂存文件」；任何 SHA 失配、目标满盘（`ENOSPC`）、目标已存在或中途异常均保留 `/dev/shm` 原始字节并阻止删除；路径重写后的 JSON 哈希单列 `derived_json_hashes`；重复 flush 为幂等空操作。 |
| **S3 JTAG 跨进程故障锁** | `scripts/t510_safe_xsdb.py` (`6b932a9291cc59ff`)<br>`scripts/test_t510_safe_xsdb.py` (`b24caf6f9730ac20`) | 新增持久化故障锁 `<lock_path>.fault.json`、`JtagFaultLockError`、`read/write/clear_jtag_fault_lock` 与 CLI 子命令 `fault-status` / `clear-fault-lock`。当 `JtagLockHandle.release(keep_held_if_unreaped=True, child_pid=...)` 检测到未回收子进程时，在父进程退出前写入持久化故障锁；后续任意新进程（辅助查询、bringup、正式采集 `Gate 0a`）均强制拦截（`jtag_fault_lock_active:...`），直至人工核查清理。 |
| **S4 源端丢帧显式对账** | `scripts/af_sync_multich.py` (`45291fa0552d5a22`)<br>`scripts/test_a3_epoch460_reconciliation.py` (`05fa704f999ad1d9`) | 在 `window_vs_tail_drops` 中新增 `source_fifo_drops`、`generated_but_lost_frames`、`sent_packet_uncovered_frames`、`sample_based_uncovered_frames`、`total_missing_from_expected_frames`、`source_drop_accounting_balanced` 与 `source_drop_accounting_note`，把 `240`（源 FIFO 丢弃）+ `4`（KU5P 链路入口错）= `244` 与提前停机未生成帧（`3,360,344`）精确对上期望总帧差额（`3,360,588`）。 |

### 1.2 全套离线回归、D0 与新冻结候选预检结果

| 验收项 | 执行命令 / 证据目录 | 结果 | 关键覆盖 |
|---|---|---|---|
| **S2 RAM 暂存单测** | `python3 -B scripts/test_capture_staging.py` | **9/9 PASS**（exit `0`） | 含 `formal_a3` 禁暂存/非 tmpfs 拒绝、搬迁目标满盘/SHA 失配保留源证据、重复 flush 幂等 |
| **S3 JTAG 安全锁单测** | `python3 -B scripts/test_t510_safe_xsdb.py` | **11/11 PASS**（exit `0`） | 含 5 类白名单绕过拦截、跨进程持久化故障锁（父退出后子进程仍拦截）与显式清除 |
| **S4 对账回归（含 Epoch 468 实数）** | `python3 -B scripts/test_a3_epoch460_reconciliation.py --out-dir /home/dingjl/apertureforge/build/gem-epoch468-reconcil-20261218-03` | **10/10 PASS**（exit `0`） | 含 Epoch 468 实数 `240 + 4 = 244`、`3,360,344`、`3,360,588`、`source_drop_accounting_balanced=True` |
| **V0 DAC VOP 驱动单测** | `python3 -B scripts/test_t510_dac_vop.py -v` | **5/5 PASS**（exit `0`） | 官方 `xrfdc_ap.c` LUT/公式、历史 `600/800/1020` 审计、步进切换、回读异常自动回退 |
| **Epoch 450 停机保护** | `python3 -B scripts/test_a3_epoch450_guards.py`（`gem-guards-epoch450-20261217-01`） | **15/15 PASS**（exit `0`） | 热/电压/FEC/失锁急停与 `HOST_IDLE` |
| **600 s 入口与人工停机** | `AF_FROZEN_CAND=/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-02 AF_TEST_OUT_ROOT=/home/dingjl/apertureforge/build/gem-600s-entry-manual-stop-20261218-03 python3 -B scripts/test_a3_600s_entry_and_manual_stop.py` | **19/19 PASS**（exit `0`） | 含新增 `pre_06_reject_no_stage_capture`、`pre_07_reject_override_vccint`（均为 `device_touched=False`） |
| **多路同步全套离线** | `python3 -B scripts/test_af_sync_multich.py`（`af-sync-multich-offline-pvmwd1n_`） | **72/72 PASS**（exit `0`） | 全链路 mock、停机读回失败锁重开、有界源窗 |
| **Node 工具链与文档护栏** | `node --test tests/*.test.mjs` | **37/37 PASS**（exit `0`） | `agent-brief`、`HANDOFF`、`a-recovery` 规范校验 |
| **D0 离线五件套刷新** | `af.py guard-test / stop-test / replay(4,8) / dma-test / status` | **OFFLINE_PASS 19/19**（`blockers: []`） | `guard` `98386259`、`stop` `a6e97961`、`replay4` `5f181af6`、`replay8` `d448da13`、`dma` `dd0ab389` |
| **新冻结候选预检** | `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-02` | **`A3-60S` & `A3-300S` 均 exit `0`** | 已锁定全部更新后 `host_sources` 哈希与冻结入口 |

---

## 二、H0 供电与散热离线分析与现场操作方案

### 2.1 跨轮失锁统一口径对照（Epoch 405 / 450 / 460 / 467 / 468）

| 轮次 | T510 位流 / GT EQ | 目标 / 实跑时长 | 结果 | 首失锁时刻 / 持续时长 | T510 / KU5P 不可纠 FEC | 源 FIFO 丢帧 | 失锁时 PL Tj / VCCINT（全轮峰值 / 谷值） | 备注 |
|---|---|---|---|---|---|---|---|---|
| **Epoch 405** | `0xAF510007` / DFE | 1,800 s / ~526 s | **FAIL** | `522.0951 s` (`5,220,951`) / 未记录 | T510 旧固件无 / KU5P `0/0` | `288` | `68.37 °C / 0.8355 V`（`69.30 °C`） | 旧固件缺少 T510 FEC/GT 诊断；`0.8355 V` 仍失锁，不能单归因于 `VCCINT` 稳态下限 |
| **Epoch 450** | `0xAF510008` / LPM | 300 s / 300.0 s | **PASS (33/33)** | 无 | `0 / 0` | `0` | 全轮 `max 66.40 °C / min 0.8242 V` | 24,000,000 帧守恒；未触达 350–550 s 失锁窗 |
| **Epoch 460** | `0xAF510008` / LPM | 600 s / ~359.5 s | **FAIL** | `352.6842 s` (`3,526,842`) / `3.738401 ms` | T510 `0/7` / KU5P `0/3` | `264` | `67.31 °C / 0.8242 V`（`68.05 °C / 0.8237 V`） | `0x5C=0x03D540FF`、`gt_rxbuf_err=true`、`remote_fault=false` |
| **Epoch 467** | `0xAF510008` / LPM | 60 s / 60.0 s | **PASS (34/34)** | 无 | `0 / 0` | `0` | 全轮 `max 59.13 °C / min 0.8247 V` | `max_nr_dirty=719` 页、8/8 搬迁前后 SHA 通过 |
| **Epoch 468** | `0xAF510008` / LPM | 600 s / ~558.0 s | **FAIL (20/34)** | `551.0222 s` (`5,510,222`) / `3.430388 ms` | T510 `0/7` / KU5P `0/3` | `240`（+链路错 `4`） | `65.53 °C / 0.8257 V`（`65.94 °C / 0.8241 V`） | 降温约 `2 °C` 使失锁后移 `198 s`；八路 RF `44.64M` 全过、`bridge_drop=0` |

> 关键推论：Epoch 405 在 `VCCINT = 0.8355 V` 同样发生失锁，且三轮失锁均呈现「连续 350–550 s 双向零可纠 FEC → 突发 3.43–3.74 ms 失锁」特征；因此**不可在未验证的情况下把 `VCCINT 0.824 V` 或 12 V 电源当成唯一根因**。但降温约 `2 °C` 使失锁明显后移，说明**热变量（尤其 QSFP28 光模块壳体、T510 供电区与 FPGA 结温）是首优、低风险的单变量现场杠杆**。

### 2.2 供电规格核查与候选 `12 V / 6.67 A` 电源适配条件

- **厂家规格**：MicroPhase AntSDR T510 公开硬件资料（`https://www.microphase.cn/newsinfo/10833568.html`）标注整板输入为 **`12 V / 6 A`（`72 W`）**。
- **实验室 `3 A` 直流稳压源禁用**：`12 V × 3 A = 36 W`，仅约为 8T8R 满载（仅片上估算即 `29.374 W`，叠加板载 DC-DC 损耗、QSFP28 光模块 `~3.5–4.5 W`、风扇与外围后极易接近/超过 `40–45 W`）的一半至八成，**严禁用于 8T8R 满载实测**。
- **候选 `12 V / 6.67 A`（`80 W`）电源核查门槛**（仅在现场人工逐项核实通过后方可作为单变量更换，严禁抬高电压）：
  1. 铭牌确认为稳压 `12 V DC`（空载实测建议 `11.8–12.3 V`，严禁使用 >12.6 V 电源）；
  2. DC 接口物理尺寸、极性（中心正极 / 外圈负极）与原装适配器完全一致，线材与接头无松动发热；
  3. 仅作为**独立单变量**引入：若先做 H1a（原电源 + 定向强散热）已过 600 s，则无需急于换电源；若 H1a 仍失锁或确认原电源铭牌 `< 6 A` / 明显发烫，再执行 H1b（换 `12 V / 6.67 A` + 先待机检查 SYSMON `VCCINT` 与空载温升 → 60 s 短测 → 600 s 热测）。
- **一页现场操作清单**：已生成于 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-02/field/onsite_600s_thermal_checklist.zh-CN.md`（SHA-256 `61384a5064f674cd`），所有现场硬件与环境栏位保留空白，待用户现场确认后填写。

---

## 三、V0 官方 RFDC 驱动 DAC VOP 核查、实现与回退评估

### 3.1 核查结论：彻底澄清历史 `600/800/1020` 与 `20 mA` vs `40.5 mA`

对照主机 Vivado 2025.1 官方驱动源码 `/opt/amd/vivado-2025.1/2025.1/data/embeddedsw/XilinxProcessorIPLib/drivers/rfdc_v13_0/src/xrfdc_ap.c`（以及 `xrfdc_hw.h` / `xrfdc.h`）与 AMD 文档 [PG269 VOP Details Gen 3/DFE](https://docs.amd.com/r/en-US/usp_rf_data_converter/VOP-Details-Gen-3/DFE)、[DS926 RF-DAC Electrical Characteristics](https://docs.amd.com/r/en-US/ds926-zynq-ultrascale-plus-rfsoc/RF-DAC-Electrical-Characteristics)：

1. **官方换算公式**（`XRFdc_GetOutputCurr`, `xrfdc_ap.c` L1148）：
   $$I_{\mu\text{A}} = \left(\frac{\text{MC\_CFG3} \ \& \ \text{0xFFC0}}{64}\right) \times 43.75 + 1400$$
   - 合法范围：AC 耦合 **`2,250–40,500 µA`**（`code = 19..894`）；DC 耦合 **`6,400–32,000 µA`**（`code = 114..699`）。
   - `rfdc_v13_0` 相比 `v12_2` 新增 `01/15/25 Fixed VOP VCM Drop issue`：`0x198` (`VOP_CTRL`) 位 `[1:0]` 必须写 `0x1`（`XRFDC_ENABLED`，清 bit 1 `REG_UPDT_MASK`、置 bit 0）而非 `0x0`。
2. **历史 `tcl/t510_r4_8t8r_bringup.tcl`（L178–187）的四处错误与越界值**：
   - `0x1C4` (`MC_CFG0`) 整字覆写 `($code << 6) | 0x1F`，未按 `CSCBldr[OptIdx]` 仅修改 `CAS_BLDR_MASK (0xE000)`；
   - `0x1CC` (`MC_CFG2`) 硬写 `0x1`，丢失 `BldrOPCBias[OptIdx]` 与 `(code & 0xF) << 6`；
   - `0x1D0` (`MC_CFG3`) 写 `($code << 6) | 0x1F`，**bit 5 (`UPDATE_MASK=0x0020`) 恒为 `0`，从未触发 VOP 锁存脉冲**；
   - `0x198` (`VOP_CTRL`) 仅做 `$v | 0x1`，未清除 bit 1 (`REG_UPDT_MASK=0x2`)；
   - 历史传入的 `code = 600 / 800 / 1020` 分别对应 **`27.65 mA / 36.40 mA / 46.025 mA`**，其中 `1020` 已严重超过 AC 上限 `40.5 mA` 与 DC 上限 `32.0 mA`。
3. **当前实际板卡状态与未实测界限**：
   - `tcl/t510_r4_8t8r_build.tcl` 未改写 RFDC IP 默认 VOP/耦合配置（IP 默认 **`20 mA` / AC 耦合**），且 `bringup` 从未正确脉冲 `0x1D0[5]`；Vivado `power.rpt` 估算 `Total On-Chip Power = 29.374 W`、`RFDAC = 5.144 W`、`DACAVTT = 2.500 V / 0.362 A`（Vivado 默认 2.5 V 模型，非 T510 实测 3.0 V 轨）。
   - **实板当前真实 DAC 电流与各通道 `0x314 / 0x1D0` 寄存器读回尚未实测**，须在获授权的只读查询阶段首次读回确认，不作臆断。

### 3.2 合法低 VOP 候选实现、功耗-射频权衡估算与回退方案

已新增独立模块 `scripts/t510_dac_vop.py`（SHA-256 `b99763c050409ed0`）及单元测试 `scripts/test_t510_dac_vop.py`（`444568770f4f513d`，**5/5 PASS**），完整复刻 `rfdc_v13_0` `XRFdc_SetDACVOP()` 的 64 项 AC/DC LUT、耦合读回 (`0x314`)、Gen1 兼容检查 (`0x1CC`)、`±10%` 步进斜坡、`0x1D0` `UPDATE_MASK=0x0020` 锁存、`0x198` VCM-drop 修复、目标回读校验，以及任意步骤失败或中断时的**自动回退至 `baseline_20ma` (`20,000 µA`, `code=425`)**。

| 候选档位 | 目标 VOP (`code`) | 标称 RF 幅度变化（估算） | 预期回环幅度 vs 冻结 `25,000` 门槛（按 Epoch 467/468 `~800k–1,000k` 估算） | 8 路 DAC 输出级 `AVTT (3.0 V)` 一阶降耗估算 | 定位与实测顺序 |
|---|---|---|---|---|---|
| `baseline_20ma` | `20,000 µA` (`425`) | `0.00 dB`（基线） | `~32–40×` | `0.000 W` | 默认基线与自动回退目标 |
| `cand_15ma` | `15,000 µA` (`310`) | `-2.50 dB` | `~24–30×` | `~0.120 W`（未实测） | V1 优先验证档 |
| `cand_10ma` | `10,000 µA` (`196`) | `-6.02 dB` | `~16–20×` | `~0.240 W`（未实测） | V1 次选验证档 |

> **工程权衡判断**：8 路 DAC 从 `20 mA` 降至 `10 mA` 的输出级一阶节电估算仅约 `~0.24 W`（相对 `~29.4 W` 片上总功耗不足 `1%`，且需实板测温确认是否有非线性旁路收益）。因此 **H0/H1 定向风道散热与电源核查仍是第一优先主杠杆**；V0/V1 降 VOP 作为不改 RTL、零风险可回退的辅助降耗手段，在 H1 定向散热对照后再视需要单变量上板验证（先 60 s 短测核实 8 路射频签名与 `25,000` 门槛余量，再跑 600 s）。

---

## 四、L 失败后有针对性的首错观测蓝图（保持离线，不改现行签核位流）

若在 H1（散热/电源）与 V1（降 VOP）单变量验证后仍发生 CMAC 失锁，不再对原配置盲目重跑，而是按以下最小增量观测方案一次性锁定物理根因：

1. **T510 GTY 与时钟健康细粒度首错冻结（仅当需要重编位流时启用）**：
   - 将现有仅锁存 `gt_rxbuf_err` 综合位扩展为**逐 lane 3-bit `rxbufstatus[2:0]`**（区分 `0b101` 上溢 vs `0b110` 下溢，直接鉴别发/收时钟频偏或局部供电毛刺）、`qpll0lock` / `rxresetdone` / `gtpowergood`、`txusrclk2` / `rxusrclk2` 心跳计数；
   - 全部状态在**源时钟域（`rxusrclk2` / `txusrclk2`）完成首错触发冻结**，再经 `ASYNC_REG` + 握手跨域同步至 `axi_aclk` CSR，确保 CDC 签核零违例。
2. **QSFP28 I2C DOM/DDM 低频只读监测（优先软件侧或独立低速通道）**：
   - 按 SFF-8636 规范每 `1–2 s` 只读采样子模块内部温度（A0h byte 22–23）、`3.3 V` 供电电压（byte 26–27）、4 路 RX 光功率与 TX 偏置电流；与 `sysmon_live.jsonl` 同轴对齐，直接给出光模块过温或 `3.3 V` 跌落硬证据。
3. **单变量替换排查顺序**：若 DOM 显示光模块壳温/内部温度偏高或 `3.3 V` 跌落，优先换工业级（`-40–85 °C`）100G QSFP28 光模块或核查 T510 `3.3 V` 电源轨滤波；若 `rxbufstatus` 呈单向周期性溢出，优先复核双向 `156.25 MHz` 参考时钟频偏与 LMK/Si534x 锁定状态。
