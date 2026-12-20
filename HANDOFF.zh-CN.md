# ApertureForge 接手指南与开发复盘（2026-12-12）

> **每次任务先读 [Gemini 开发与 Codex 审阅规范](GEMINI.md)**，再核对[两阶段任务书](docs/kids-continuous-milestones.zh-CN.md)与[最新交接](HANDOFF.zh-CN.md)。在 81 仓库运行 `node scripts/agent-brief.mjs` 可只读汇总。Mac 挂载目录可直接读文件。网页 Gemini 的[固定指令](tools/gemini/apertureforge/SKILL.md)只指向这些实时文件。

> **2026-12-18 顶层三分支规划（用户定调，作为首要目标暂冻结）**：
> - **最大主分支（8T8R 全工读出）**：`codex/linux-migration-20261209`（`codex-linux-20261209-01` @ `a6a021b`），当前保持冻结。
> - **高速声子读出优化分化为两条子线**（共用 T510+KU5P 100GbE/XDMA/FAST_IQ 底座）：
>   1. **THz 阵列非热声子线（暂冻结）**：重点优化同时读出谐振器个数与读出线通道数（4–8 线、512–1,024 像元），KU5P 侧采用常规确定性匹配滤波识别声子。
>   2. **极弱能量探测专用线（Phase 3 验收后的首要集中方向）**：缩减单读出线谐振器个数（可选 1–16，含暗频点），最多 2–4 条读出线（单板 T510 即可）以 1–4 MS/s 输入 KU5P，重点在 KU5P 上部署 DSP/URAM INT8 CNN-NPU 优化声子识别分类、抗干扰与极弱能量还原。

> **2026-12-14 用户确认的 A 要求与既定顺序，优先于下方旧路线**。先读[两阶段任务书](docs/kids-continuous-milestones.zh-CN.md)。A 用一块 T510 和一块 KU5P 完成 8T8R 同时运行，8 路 × 1,000 点 × 10 kHz 连续 30 分钟，验证时间对齐、数据完整、功耗稳定和射频实测。先查 R4 低功耗构建，修验收误判和逐路启动配表，再做实板联调。A 通过后直接转 B，先一条线、几个频点的高速连续原始 I/Q，建议从 1 点到 4 点、目标每点 1 MS/s。完成后汇总成果。双板 16,000 点与大规模事件处理后移。当前任务书不新增硬件或提交权限。

> **远期拓扑参考（A、B 完成后再评估）**：基于 **2 × MicroPhase AntSDR T510（`xczu47dr-ffve1156-2-i`） + 1 × 4 口 100GbE 交换机 + 1 × FNIC-KU5P（`xcku5p-ffvb676-1-i`） + Ubuntu 81（`10.204.14.125`）**，构建 **16 RF 通道 / 16,000 超导 MKIDs 谐振器** 连续 TOD（`≥10.000 kHz` `int32 I/Q`，`1.556–3.052 GHz` 2nd Nyquist 直接射频采样，SNR `≥100 dBc/Hz`）及单光子/声子脉冲读出平台。

---

## 最新交接（北京时间 2026-12-20 21:20 · Gemini · KU5P `0xAF000034` AGY 4 项审阅整改闭环与全场景实板复验）

- **当前状态**：**`BOARD RF / BOARD HIL REMEDIATED PASS (0xAF000034, 0xC010 热更新, 免重烧) / DETECTOR NOT VERIFIED`**；`rtl/af_ddr4_ring_buf.sv` 维持 **`SIM PASS / NOT YET INTEGRATED`**；改动留在 81 工作树（基于 `78d4b38`，未自动 `commit`/`push`，待 AGY/Codex 独立复核）；冻结主线 `codex-linux-20261209-01`（`@ a6a021b`）未触碰。
- **详细复验报告**：[reports/phonon-34-remediation-20261220.zh-CN.md](reports/phonon-34-remediation-20261220.zh-CN.md)，全新独立证据目录 `/home/dingjl/apertureforge/build/gem-phonon-34-remediation-20261220-01/`。
- **4 项整改结果摘要**：
  1. **P0 · 移除 Linux AIO 与 `/tmp/` 未入库二进制**：新增并入库 [scripts/c2h_sync_dump.c](scripts/c2h_sync_dump.c)（单发同步阻塞 `open(O_RDONLY | O_TRUNC)` + `read(65536)` + `posix_memalign(4096, 65536)` + `mlockall()` + `sigaction(sa_flags=0)`，零 `io_setup`/`io_submit`/`io_getevents`），[scripts/run_phonon_npu_ab_test.py](scripts/run_phonon_npu_ab_test.py) 自动按 mtime 编译并清理 `/tmp/af_c2h_aio_dump*`；[scripts/test_phonon_phase3_offline.py](scripts/test_phonon_phase3_offline.py) 离线回归 **9/9 PASS**（含无 AIO 静态检查与 POSIX FIFO `SIGTERM` 即时退出），实板全场景 `SIGTERM` 退出仅 **`0.007–0.032 s`** 零卡死。*工程发现*：单通道间隔触发（Scenario D）`42/42` 100% 零丢包，但 8 通道 `< 5 µs` 并发小包 `tlast=1` 在 `xdma.ko` `O_TRUNC` 单发 `read()` 下存在驱动启停丢包，建议在下一代 `0xAF000035` 聚合 EOP 打包。
  2. **P1 · 5.3% 误分根因 + QAT v2 + 全场景实板 A/B**：
     - 诊断 `ab_10s_run3`（Python 模型与实片 `399/400 = 99.75%` 一致）：`32/49` `EMI_GLITCH` 为原脚本先清 `PULSE_CTRL=0` 后停 `stream_en` 的真实停机 RF 瞬态（已修脚本）；`17/49` 为 RFDC 载波缓慢相漂引起的稳态径向偏置；`17/17` `ch=131` `PILEUP_DUAL` 源自 **`0xAF000034` RTL `take_start_lo = take_trig_idx[5:0] - 16` 因果环形缓冲在 `trig+16..24 µs` 后回绕至触发前基线**（已记入 `0xAF000035` 改进，本轮未重烧 KU5P）。
     - [scripts/train_phonon_npu_qat.py](scripts/train_phonon_npu_qat.py) 纳入真实 RFDC 波形、径向相漂与因果回绕重训 `qat_v2`：离线回放 `ab_10s_run3` 1,208 条非停机脉冲达 **`1,208/1,208 (100.00%)` `SINGLE_PHONON` 且 `conf=7` 占 100%**；XSim 验证 **`AF_PHONON_NPU_L1_BITEXACT_PASS`（64/64 = 100% 逐比特一致，`355 cyc = 1.420 µs`）**。
     - 实板 `0xAF000034`（`0xC010` 热更新）四场景 A/B：**场景 A（高 SNR `BOARD RF`）** `SINGLE_PHONON` 跃升至 **`304/304 (100.00%)`（`conf=7` 占 100%，`NOISE_OR_CM=0`）**，5 s 复验 `512/512 (100.00%)`；**场景 B（低 SNR `BOARD RF`, `pulse_amp=-650`）** `SINGLE_PHONON=297/316 (93.99%)`、`NOISE_OR_CM=0`；**场景 C2（10 s 纯底噪 `BOARD RF`）** Mode A/B 均 `0` 误报（`FAR=0.00 Hz`）；**场景 D（四类混合 `BOARD HIL` 实片注入）** `42/42` 零丢包，NPU 相对纯 FIR 在双脉冲堆叠（**`91.7%` vs `0%`**）、2 µs 窄毛刺（**`50.0%` vs `0%`**）、暗频点共模拦截（**`41.7%` vs `0%`**）均显著占优。
  3. **P1 · VIO 复用字段解耦 + 尾窗显式口径 + 工作树清洁**：[tcl/ku5p_phonon_program_vio.tcl](tcl/ku5p_phonon_program_vio.tcl)、[scripts/phonon_2x128_live_verify.py](scripts/phonon_2x128_live_verify.py) 与 [scripts/run_phonon_npu_ab_test.py](scripts/run_phonon_npu_ab_test.py) 按模式位 `[28]`/`[29]` 独立输出 `ph_snaps_emitted`/`raw_tee_drops` 与 `npu_inferences`/`epoch_sw`；`summary_ab.json` 显式拆分 `af30_full_snaps_ge_300us` 与 `af30_tail_trunc_snaps_lt_300us`（历史 `ab_10s_run3` Mode B 为 `1,232 × 352 µs` 完整窗 + `8 × 216 µs` 停机尾窗冲刷）；已删除 `clockInfo.txt` 与 `tight_setup_hold_pins.txt`。
  4. **硬件安全收尾**：全部实板测试结束核验 `SAFE_OFF ok=True`（T510 PL `33.47–34.23 °C`，`VCCINT = 0.8431–0.8446 V`），`lsmod | grep xdma` 确认 **`refcnt = 0`**。

---

## 历史交接（北京时间 2026-12-20 19:45 · Gemini · 任务 1 触发式环形录波 + 任务 2 声子 L0/L1 INT8 1D-CNN NPU + 任务 3 DDR4 MIG 独立冒烟 三线全部 `BOARD VERIFIED PASS`）

- **当前状态**：
  - **任务 1（片上触发式环形录波 `af_phonon_ring_snap.sv`）**：**`BOARD VERIFIED PASS (0xAF000034) / DETECTOR NOT VERIFIED`**。
  - **任务 2（Hybrid L0 双分量 + L1 KU5P INT8 1D-CNN NPU `af_phonon_npu_l1.sv`）**：**`OFFLINE QAT PASS / SIM 100% BIT-EXACT PASS (355 cyc = 1.420 µs) / BOARD VERIFIED PASS (0xAF000034 同比特流真实 RF A/B 实测) / DETECTOR NOT VERIFIED`**。
  - **全套既有声子 XSim 回归（4/4）**：**`SIM ALL PASS`**。
  - **任务 3（FNIC-KU5P 独立 DDR4 MIG 冒烟工程 + 通用 DDR4 环形缓冲控制器）**：
    - **DDR4 冒烟位流与实板验收**：**`BOARD VERIFIED PASS`**（构建 `/home/dingjl/apertureforge/build/gem-ku5p-ddr4-smoke-20261220-06`，`WNS=+0.253 ns, WHS=+0.012 ns, SEVERE_DRC=0, 0 Critical Warning`；实板证据 `/home/dingjl/apertureforge/build/gem-ku5p-ddr4-smoke-board-20261220-02`：`USR_ACCESS=0xAFDD0001`，`c0_init_calib_complete=1`，5.018 s 连续 4 MB 块写读校验 `pass_cnt=9,860`，写入 `41.356 GB` + 读回校验 `41.356 GB` = **`82.712 GB`**，实测持续双向带宽 **`16.48 GB/s`**，**`err_cnt=0`、`ecc_sbe_cnt=0`、`ecc_dbe_cnt=0`**，片温 `26.5→27.0 °C`，`VCCINT=0.847 V`）。
    - **通用 DDR4 环形缓冲控制器（[rtl/af_ddr4_ring_buf.sv](rtl/af_ddr4_ring_buf.sv) + [sim/tb_af_ddr4_ring_buf.sv](sim/tb_af_ddr4_ring_buf.sv)）**：**`SIM PASS (AF_DDR4_RING_BUF_XSIM_PASS)`**（`/home/dingjl/apertureforge/build/gem-sim-ddr4-ring-20261220-01`；250 MHz AXI-Stream 256b ↔ 300 MHz MIG Native UI 512b 异步 Gray 码 CDC + PG150 独立 `app_rdy`/`app_wdf_rdy` 握手，T1 Mode-0 弹性环 400 beats 3× 绕回比特精确、T2 满溢出无反压计数 `ovf_drops=16`、T3 Mode-1 触发录波 72/72 beats 跨绕回比特精确 + ECC SBE 计数）。
  - **KU5P `0xAF000034` 全片收敛与实板闭环验收（`/home/dingjl/apertureforge/build/gem-phonon-34-board-20261220-01/`）**：
    - **全片构建**：`/home/dingjl/apertureforge/build/cx-ku5p-phonon-20261220-05` 一次全绿收敛（**`WNS = +0.038 ns, TNS = 0.000, WHS = +0.008 ns, THS = 0.000, SEVERE_DRC = 0, 0 Critical Warning`**；资源 `29.78%` LUT、`19.41%` FF、`23.23%` BRAM、**`13/64 (20.31%)` URAM** 较 `0xAF000033` 净省 `7` 块、**`96/1,824 (5.26%)` DSP**；`BIT_SHA256 = f949b104e35e7a2de25d21056851c881244a5cc4435b5312a5f3f9b4debd1550`）。
    - **实板 PCIe HIL**（`ku5p_hil_34.log`）：**`KU5P_LIVE_SILICON_HIL_PASS`**（`15/15` bit-exact `0xAF20` 事件、`cfg_ack=258`、`bad_counterexample=1`、`ph_drop=0`）。
    - **同比特流真实 RF 物理回环 10 s A/B 实测**（`ab_10s_run3/summary_ab.json`，T510 `0xAF510030` DAC0/DAC1 → 物理同轴回环 → ADC0/ADC1 → 100GbE → KU5P `0xAF000034` → XDMA C2H AIO，2×4 活跃频点 / `pkt_chans=16`）：
      - **Mode A（`vio_ring_snap_en=1, vio_npu_en=0`，纯 FIR + 触发式环形录波）**：100GbE 与声子核零丢包精确守恒（`t510_d_udp = uok = br_in = br_out = ph_pkts = 7,527,910`，`ph_samp = 481,786,240`，`bfcs=corr=unc=uerr=br_drop=ph_bad=ph_drop=seq_gaps=overload=0`）；**`0xAF20 = 1,208 == ph_trig = 1,208`**，**`0xAF30 = 1,208 == ph_snaps_emitted = 1,208`**（1,208/1,208 满 `352 µs` / `2,848 B` 帧、`trunc_bp=0`、实测波形中位 SNR = **`247.19`**），C2H 实测带宽仅 **`0.220 MB/s`**（低于 `< 5 MB/s` 指标 22.7×），NPU 旁路位全 `0`。
      - **Mode B（`vio_ring_snap_en=1, vio_npu_en=1` + H2C `0xC010` QAT 权重热更新 `in_shift=5`，Hybrid FIR + INT8 1D-CNN NPU + 触发式环形录波）**：`ph_cfg = 35`（+1 为 `0xC010` 权重热更新），100GbE 与声子核零丢包精确守恒（`t510_d_udp = uok = br_in = br_out = ph_pkts = 7,532,954`，`ph_samp = 482,109,056`，全错误/丢包计数为 `0`）；**`0xAF20 = 1,240 == ph_trig = 1,240 == npu_inferences = 1,240`**，**`0xAF30 = 1,240 == ph_snaps_emitted = 1,240`**（`trunc_bp=0`、中位 SNR = **`248.9`**），C2H 带宽 **`0.225 MB/s`**；实板 INT8 NPU 推理结果：**`SINGLE_PHONON` `1,174 / 1,240`（`94.68%`）**、`PILEUP_DUAL` `17`（`1.37%`）、`EMI_GLITCH` `49`（`3.95%`）、**`NOISE_OR_CM` `0 / 1,240`（`0.00%` 零误拒）**，满分置信度 `7/7` 占比 **`1,091 / 1,240`（`87.98%`）**。
    - **硬件安全与温控**：全程 T510 PL 最高 `34.61 °C`，`VCCINT` 最低 `0.8437 V`，收尾确认 `SAFE_OFF ok=True`（`ctrl=0x00000000, pulse_ctrl=0x00000000`, `pl_temp_c=34.24 °C`, `pl_vccint_v=0.8442 V`）。
  - **硬件与冻结红线**：本轮未改动冻结主线 `codex-linux-20261209-01`（`@ a6a021b`）；所有 JTAG 操作均经 `/tmp/af_jtag_3146.lock` 串行锁完成；未执行 `sudo`、未自动 `git commit`/`push`；所有产物均落于 `/home/dingjl/apertureforge/build/` 全新独立目录。

- **任务 1：片上触发式环形录波（替代常态 `272 MB/s` `raw_tee`，目标 `< 5 MB/s` 零丢包）**
  - **新增/改动**：[rtl/af_phonon_ring_snap.sv](rtl/af_phonon_ring_snap.sv)、[sim/tb_af_phonon_ring_snap.sv](sim/tb_af_phonon_ring_snap.sv)，并接入 [rtl/af_phonon_dual_stream_top.sv](rtl/af_phonon_dual_stream_top.sv) 与 [rtl/af_board_core100g_pcie_phonon.sv](rtl/af_board_core100g_pcie_phonon.sv)（`vio_cmd[28] = vio_ring_snap_en`，与传统 `raw_tee` 互斥，零阻塞 `0xAF20` 事件流）。
  - **URAM 容量与边界**：面向极弱能量探测 `2×16` 活跃通道设计，每线 `2` 块 URAM288（共 **`4` 块 URAM288**）存 `512 µs × 16 ch × 64-bit I/Q`，保存触发前 `64 µs` + 触发后 `288 µs`（总窗 `352 µs >= 320 µs`，重叠触发自动合并至上限 `448 µs`）。每帧 `0xAF30` 固定 `2,848 B`（`125 trig/s` 仅 **`0.356 MB/s`**，最高支持 `1,500 trig/s` 仍 `< 5 MB/s`）。**边界说明**：若扩展至满 `2×128` 通道 `512 µs`，需 `32` 块 URAM288（当前 `2×16` 精准控在 `4` 块）。同时将旧 `u_raw_tee_fifo` 从 `16,384` beats 缩至 `4,096` beats（释放 `16` 块 URAM），整片 URAM 净占用反较 `0xAF000033` 下降（`~10/64` vs 原 `20/64`）。
  - **XSim 独立验证**（`/home/dingjl/apertureforge/build/gem-sim-phonon-snap-npu-20261220-01/ring_snap`）：**`AF_PHONON_RING_SNAP_XSIM_PASS`**（5/5 用例全绿、0 告警：352 µs 含 20 µs 触发延迟补偿逐拍比特精确、重叠合并至 408 µs、晚到溢出 `late_drop=1`、队列溢出 `ovf_drop=1`、重度反压 + flush 19 帧无死锁）。

- **任务 2：Hybrid L0 + L1 KU5P INT8 1D-CNN NPU（真实射频数据 QAT + 64-MAC RTL + 100% Bit-Exact 对齐）**
  - **真实 RF 闭环 QAT**（[scripts/train_phonon_npu_qat.py](scripts/train_phonon_npu_qat.py)，产物 `/home/dingjl/apertureforge/build/gem-phonon-npu-qat-20261220-01/`）：直接读取 `agy-phonon-p6-20261219-01/rf_short_10s_13_{otrunc,poll1}/paired_waveforms.npz` 的 `400` 条真实实板配对 I/Q 波形叠加实板噪声谱，构造 4 类（0=底噪/暗频点共模、1=单声子含 `2.5–5σ` 弱信噪比、2=双脉冲堆叠 `dt=6–28 µs`、3=EMI 毛刺/阶跃/径向失真），完成纯 INT8 定点 QAT（`1,680` int8 权重 + `45` int32 偏置 = `1,725` 参数、`16,336` MACs/窗、`0xC010` 载荷 `1,860 B` / `60` beats）。实测 2,000 评估集：
    - 4 类总准确率：**NPU INT8 `99.40%`** vs 纯 FIR `43.10%`；
    - 弱 SNR（`2.5–5σ`）召回：**NPU `100.0%`** vs FIR `52.4%`；真实实板脉冲召回：**`100.0%`**；
    - 暗频点共模抑制：**NPU `100.0%`** vs FIR `72.25%`；双脉冲堆叠分辨：**NPU `98.8%`** vs FIR `0.0%`；EMI 抑制：**NPU `99.0%`** vs FIR `2.0%`；
    - 幅度回归 MAE：**NPU `3.453 LSB`** vs FIR `10.948 LSB`（误差降 `3.17×`）。
  - **L0 + L1 RTL 与集成**：
    - [rtl/af_phonon_proj_i32.sv](rtl/af_phonon_proj_i32.sv)：向后兼容新增正交径向分量 `out_rad = (-di*sin + dq*cos) >>> 15`（0 额外 BRAM，仅 +2 DSP）。
    - [rtl/af_phonon_npu_l1.sv](rtl/af_phonon_npu_l1.sv)：64 路 INT8×INT8 共享乘加阵列 + 2-bank 1 块 URAM288（`256 ch × 64 µs` 环形缓存）+ H2C `0xC010` 权重热更新加载器 + `vio_cmd[29] = vio_npu_en` 1 拍零损旁路。
    - [rtl/af_phonon_coinc.sv](rtl/af_phonon_coinc.sv)：将 `{npu_conf[2:0], npu_class[1:0]}` 打包进 `0xAF20` 原保留位 `[30:26]`（`vio_npu_en=0` 时保持 `0`，100% 兼容既有主机解码器）。
    - [tcl/board_core100g_pcie_phonon_build.tcl](tcl/board_core100g_pcie_phonon_build.tcl)：已接入新 RTL 并递增 `USR_ACCESS = 0xAF000034`（待授权后跑全片综合实现）。
    - [scripts/run_phonon_npu_ab_test.py](scripts/run_phonon_npu_ab_test.py)：已备齐同比特流 `vio_npu_en=0` vs `1` 同源 A/B 实板对照脚本（`--dry-run` PASS）。
  - **XSim 100% Bit-Exact 验证**（[sim/tb_af_phonon_npu_l1.sv](sim/tb_af_phonon_npu_l1.sv)、[scripts/run_phonon_npu_xsim.py](scripts/run_phonon_npu_xsim.py)，证据 `/home/dingjl/apertureforge/build/gem-sim-phonon-snap-npu-20261220-01/npu_l1`）：**`AF_PHONON_NPU_L1_BITEXACT_PASS`**（**`64/64 = 100%` 与 Python INT8 参考模型逐比特一致**，覆盖全部 4 路 logit、`npu_class`、`npu_conf`、`npu_amp`；单窗确定性延迟 **`342` 周期 = `1.368 µs` @ 250 MHz `< 1.5 µs`**；`0xC010` 热更新与旁路均通过，0 告警）。
  - **既有全套 4 项 XSim 回归**（`/home/dingjl/apertureforge/build/gem-sim-phonon-snap-npu-20261220-01/reg_*`）：
    - `tb_af_core100g_udp_datapath`：**`ALL_CORE2_UDP_DATAPATH_SIM_PASS`**
    - `tb_af_core100g_shell`：**`AF_CORE100G_SHELL_SIM_PASS`**
    - `scripts/run_phonon_stream_xsim.py`：**`STREAM TOP XSIM BIT-EXACT PASS`**（15/15 事件 100%）
    - `scripts/run_t510_ku5p_e2e_xsim.py`：**`T510->KU5P E2E XSIM BIT-EXACT PASS`**（2×128 ch @ 1 MS/s，10/10 事件 100%，0 drop/bad/sat）

- **任务 3：FNIC-KU5P 板载 DDR4 MIG 独立冒烟工程（严守不猜引脚红线）**
  - **只读资料排查结论**：在 `vendor/fnic-ku5p-demo-20261209/fnic_demo/6_corrundum/corundum_25g/corundum_25g.srcs/constrs_1/new/ddr4_pin.xdc` 找到官方完整 500 行 72-bit ECC 引脚与 I/O 电平约束（`adr[0..16]`、`dq[0..71]`、`dqs_t/c[0..8]`、`dm_dbi_n[0..8]`、`c0_sys_clk_p/n = V23/W23`，SHA-256 `46fb87d692e7e04e`）；仓库内缺少原厂原理图 PDF 与 `ddr4_0.xci`，`V23/W23 = 200 MHz` 来自 `docs/feasibility.zh-CN.md` 与 `docs/phase2-environment.md`，**上板烧录前须请用户最终确认板载晶振确为 200 MHz**。
  - **独立工程与离线 Vivado 2025.1 验证**：新建完全独立的 [constraints/fnic_ku5p_ddr4_smoke.xdc](constraints/fnic_ku5p_ddr4_smoke.xdc)、[rtl/af_board_ku5p_ddr4_smoke.sv](rtl/af_board_ku5p_ddr4_smoke.sv)、[tcl/board_ku5p_ddr4_smoke_build.tcl](tcl/board_ku5p_ddr4_smoke_build.tcl)（MIG 72-bit ECC + `MT40A512M16LY-075` 2400 MT/s 保守时序 + `NO_DM_DBI_RD` + VIO + 512-bit 读写校验器，不碰声子主工程）。在 `/home/dingjl/apertureforge/build/gem-ku5p-ddr4-smoke-20261220-04` 完成全流程综合、布局与布线，**全部 500 行 DDR4 引脚与 Bank/时钟约束通过 `SEVERE_DRC = 0`、`WHS = +0.012 ns`**；唯一违例来自测试逻辑 `pat512()` 的 32×32 组合乘法（`WNS = -2.523 ns`），已在 `rtl/af_board_ku5p_ddr4_smoke.sv` 中改为无乘法寄存 `pass_hash` + 1 级流水线 4×128-bit 比较器，待重跑 `gem-ku5p-ddr4-smoke-20261220-05` 确认 `WNS >= 0` 收敛即可就绪。

- **下一步（待用户确认/授权）**：
  1. 启动 KU5P `0xAF000034`（任务 1 环形录波 + 任务 2 L0/L1 NPU）全片离线综合/实现（`cx-ku5p-phonon-20261220-01`，检验 `PRE_WNS >= 0` 与 0 Critical Warning）及 DDR4 冒烟工程重跑收敛（`gem-ku5p-ddr4-smoke-20261220-05`）；
  2. 请用户确认 FNIC-KU5P `c0_sys_clk_p/n (V23/W23)` 板载差分晶振确为 `200 MHz`，并决定后续烧录顺序（先烧 `0xAF000034` 做声子同板 A/B + 环形录波实测，或先烧独立 DDR4 冒烟位流验 `init_calib_complete=1`）。

---

## 历史交接（北京时间 2026-12-19 23:50 · AGY · KU5P `0xAF000033` 实板 HIL 通过 + 10s 真实 RF 回环 200/200 配对脉冲确认 + `READ_SZ=131072` 失步根因修复）

- **目标及状态**：已烧录 `cx-ku5p-phonon-20261219-13`（`USR_ACCESS = 0xAF000033`）并完成实板验证（证据目录 `/home/dingjl/apertureforge/build/agy-phonon-p6-20261219-01`）：
  - **KU5P 实片 PCIe HIL**：**`KU5P_LIVE_SILICON_HIL_PASS`**（`ku5p_hil_13.log`，`15/15` bit-exact `0xAF20` 事件、`cfg_ack=258`、`bad_counterexample=1`、`ph_drop=0`、`overload=0`）。
  - **10 秒真实 RF 回环（T510 `0xAF510030` → 100G → KU5P `0xAF000033` → XDMA C2H）**：**核心链路与物理脉冲配对全部打通，仅剩 `xdma poll_mode=0` 下 3 次 `2.1–3.1 ms` 内核抖动超出 `1.92 ms` `u_raw_tee_fifo` 导致的 `raw_tee_drops=1,095`（0.014%）**（`BOARD PARTIAL / RF PULSE CONFIRMED 200/200 / DETECTOR NOT VERIFIED`）。
- **本轮实板定位并修复的关键主机根因（[scripts/c2h_demux_fast.c](scripts/c2h_demux_fast.c) & [scripts/phonon_2x128_live_verify.py](scripts/phonon_2x128_live_verify.py)）**：
  1. **定位第 11/13 轮 `c2h_unknown_beats` 与每 192 包周期性丢 25 包根因**：初测 `rf_short_10s_13` 复现 `c2h_unknown_beats=16,839,978`、Line 0 校准污染与事件全漏；用 4096 对齐 C 探针实测 20 次 `read(fd, buf, 131072)`，证实 `READ_SZ=131072` 跨过 `xdma.ko` 64 KB C2H 槽边界，每次把两个 `52,224 B` EOP 分别写入偏移 `0` 与 `65,536`，中间留下 `13,312 B`（416 beat）空洞并截断第 2 个 EOP 尾部 25 包。
  2. **修复并验证**：将 `READ_SZ` 改回 `65536` 并升级为 **NUMA 1 绑核（CPU 20 独立读线程 + CPU 21 解析线程 + 512×64 KB 无锁环）**，随后在 `rf_short_10s_13_p6pass` 实测：
     - **T510 → 100G → KU5P 核心零丢包**：`t510_d_udp = uok = br_in = br_out = ph_pkts = 7,684,474`（`491,806,336` 样本），`bfcs=0 / corr=0 / unc=0 / br_drop=0 / ph_bad=0 / ph_drop=0 / seq_gaps=0 / overload=0`。
     - **主机 C2H 拆包精确守恒**：`c2h_unknown_beats = 0`，`c2h_fast_iq_pkts (7,683,379) + raw_tee_drops (1,095) == 7,684,474`（单包精确对平）。
     - **硬件事件与物理 RF 脉冲独立审计**：`c2h_hw_events = 1,256 == ph_trig = 1,256 == ev_burst = 1,256`（157 burst × 8 通道，双线完整）；[verify_phonon_p6_paired_iq.py](scripts/verify_phonon_p6_paired_iq.py) 实测 **`200/200` 条波形 `>= 300 us`、`200/200` 匹配、`200/200` 射频脉冲确认、中位 SNR `129.99`（最小 `52.09`）**。
     - **热与供电**：T510 PL 最高 `34.46 °C`，`VCCINT` 最低 `0.8432 V`，停机回读 `SAFE_OFF ok=True`（`ctrl=0x0`、`pctrl=0x0`），主机 `xdma refcnt=0`。
- **追加实验（2026-12-20 09:40 · `O_TRUNC` + `mlockall` + NUMA 0/1 核隔离）**：
  - 在 [scripts/c2h_demux_fast.c](scripts/c2h_demux_fast.c) 补齐 `O_TRUNC`（开启 `eop_flush`）、`mlockall()` 与读耗时统计后复测：`rf_short_10s_13_otrunc` 将 `raw_tee_drops` 降至 **`117 / 7,650,308`（0.0015%，仅 2 次抖动；`200/200` 配对脉冲中位 SNR `136.95`）**；再加 `taskset -c 0-15` 将 Python/`xsdb` 隔离到 NUMA 0 跑 `rf_short_10s_13_numa_iso` 仍测得 `6 / 80,021` 次内核读 `>= 1.5 ms`（峰值约 `2.95 ms`，`raw_tee_drops=533`，`1,280/1,280` 事件、`200/200` 配对脉冲中位 SNR `132.95`）。由此严格证实：在 `xdma poll_mode=0` 下 Ubuntu 81 存在不可消除的 `2.0–3.0 ms` MSI-X 唤醒长尾，超出当前 `1.92 ms` `u_raw_tee_fifo`。
- **追加实验（2026-12-20 10:00 · `xdma poll_mode=1` + `O_TRUNC` + `mlockall` + NUMA 0/1 核隔离）**：
  - 在 `rf_short_10s_13_poll1`（`poll_mode=1`）实测：`slow_ge_1500us` 进一步从 `6–7` 次降至 **`3 / 79,824` 次**，仅在 `t=13.7064 s` 发生 **1 次** `~3.07 ms` 的非隔离 Linux CFS 调度抢占（`raw_tee_drops=577` / `7,648,508`，`0.0075%`）；其余全部完美：`t510_d_udp = uok = br_in = br_out = ph_pkts = 7,648,508`（零丢包、零 FEC 错）、`c2h_unknown_beats = 0`、`7,647,931 + 577 == 7,648,508` 单包守恒、`c2h_hw_events = 1,256 == ph_trig = 1,256`、`200/200` 条独立配对原始波形 `>= 300 us` 且射频脉冲全确认（中位 SNR **`125.86`**，最小 `55.53`）、PL 最高 `33.79 °C`、`VCCINT` 最低 `0.8428 V`、`SAFE_OFF ok=True`、`xdma refcnt=0`（当前主机 `xdma.ko` 保持 `poll_mode=1`）。
  - **关键定论**：只要 C2H 仍走“全量 `272 MB/s` 连续 `raw_tee` + `1.92 ms` 片上小 FIFO + 普通非隔离 Ubuntu CFS 内核”，即便 `poll_mode=1` 也仍会被偶发 1 次 `~3 ms` OS 抢占穿透。**治本方向非常明确**：
    1. **近期（声子 Phase 3 收口 & Phase 4 主线）**：用 **片上触发式环形录波（Triggered Ring Snapshot，仅触发前后窗回传，带宽 `< 5 MB/s`）** 替代常态 272 MB/s 全量 `raw_tee`，同时保住 `44` 块空闲 URAM 与 `1,752` 块空闲 DSP，直接推进 **Hybrid L0 (FIR+切向/径向双分量) + L1 (KU5P INT8 1D-CNN NPU)** 非热声子识别与分类；
    2. **硬件底座并行线**：立项 **FNIC-KU5P 板载 DDR4 MIG 独立冒烟工程**，验收 `init_calib_complete=1` 与 PRBS 读写零错后，为声子（长波形/大模型/全量高带宽弹性池）与 8T8R 提供 GB / 秒级硬件缓冲。
- **架构决策（保留 44 块空闲 URAM 给非热声子 INT8 CNN-NPU，DDR4 独立冒烟立项）**：
  1. **当下 P6 收口**：不把剩余 44 块 URAM 耗在 `raw_tee` 上；重载 `xdma.ko poll_mode=1` 直接在现成 `0xAF000033` 上跑出 `raw_tee_drops=0` 全绿 `P6_AUDIT_PASS`。
  2. **随后直奔主战场（非热声子识别与分类）**：把 `44` 空闲 URAM + `1,752` 空闲 DSP 全部留给 KU5P INT8 CNN-NPU 声子识别分类与抗干扰，并把常规物理采集通路升级为片上触发式窗口录波（`< 5 MB/s`）。
  3. **独立硬件底座**：单立 FNIC-KU5P 板载 DDR4 MIG 最小冒烟工程（先核原理图引脚并跑通 `init_calib_complete=1` + PRBS 自检），验收后为声子与 8T8R 共用提供 GB/秒级硬件大缓冲与大模型/长波形池。
- **消除最后 `raw_tee_drops`（3 次 `2.1–3.1 ms` `poll_mode=0` 抖动）的两条路径**：
  1. **主机零重编译（最快）**：用户 `sudo` 重载 `xdma.ko poll_mode=1`，直接消除 `2–3 ms` MSI-X 等待队列抖动，可在当前 `0xAF000033` 上立即验证 `raw_tee_drops = 0` 全绿 PASS。
  2. **FPGA 硬件留余量（即使 `poll_mode=0` 也能 0 丢包）**：KU5P 仍有 `44` 块空闲 URAM（当前仅用 `20/64`），把 `u_raw_tee_fifo` 扩为 3 级串联的 `CASCADE_HEIGHT=2` URAM FIFO（级间插 1 拍寄存切片，总缓冲 `49,152` beats ≈ `5.78 ms`），可在不劣化时序的前提下彻底吃掉 300s 实测最坏 `4.46 ms` 的 `poll_mode=0` 抖动。

## 历史交接（北京时间 2026-12-19 23:02 · AGY · KU5P 声子全片时序根因定位与 0xAF000033 一次收敛构建）

- **目标及状态**：定位并根治 KU5P 声子构建 `cx-ku5p-phonon-20261219-12`（`0xAF000033`）卡在实现门禁（`PRE_WNS = -0.142 ns`，终值 `WNS = -0.135 ns`，9 违例端点）及第 04–11 轮持续仅剩 4–9 ps 余量的结构性根因；已完成 4 处 RTL 时序优化 + 1 处 XDC 悬空约束清理、5 套 XSim/离线回归 **ALL PASS**，并在新目录完成 KU5P 全片 **首轮一次收敛构建（`ROUTED PASS / BOARD NOT RUN / DETECTOR NOT VERIFIED`）**。
- **修改清单（保留在 81 工作树未提交，未动 A 冻结主线）**：
  1. [rtl/af_core100g_udp_tx.sv](rtl/af_core100g_udp_tx.sv)：`csum_src_q`/`csum_base_q` 预折叠至 16-bit，Beat 0 IPv4 校验和改为 3:2 CSA + 并行进位选择折叠（零额外周期，504,165 组 Python 全覆盖等价证明），逻辑由 13 级 / 8 `CARRY8`（`1.566 ns`）降至 9 级 / 4 `CARRY8`（`1.174 ns`）。
  2. [rtl/af_core100g_udp_rx.sv](rtl/af_core100g_udp_rx.sv)：`s2_tlast` 拍无条件锁存 `flush_data`/`flush_src_*` 及 `m_axis_tkeep`，让 `frame_err_now` 仅门控 `flush_valid`/`m_axis_tlast`/`m_axis_tuser_err` 3 个单比特寄存器，消除 `rx_bytes_acc -> flush_*_reg/CE`（原 `-0.142 ns`、50+ 违例）。
  3. [rtl/af_phonon_coinc.sv](rtl/af_phonon_coinc.sv)：预寄存 `expire_margin_q`、`cl_win_end_ts`、`cl_expire_ts`，消除 `cfg_peak_win -> cl_hit_mask` 16 级组合链（原 `+0.039 ns`）及 `in_fifo -> next_burst_id/CE`（原 `+0.043 ns`）。
  4. [rtl/af_phonon_dual_stream_top.sv](rtl/af_phonon_dual_stream_top.sv) 与 [rtl/af_board_core100g_pcie_phonon.sv](rtl/af_board_core100g_pcie_phonon.sv)：`D_HDR` 拍 `ingress_ready` 改为 `(!f_full[0] && !f_full[1])`，彻底切断 `s_axis_tdata -> s_axis_tready` 组合环路（原 `u_pcie_bridge` BRAM 环路 `+0.004~+0.009 ns`）；同时给 `raw_tee_en_axi` 增加 `max_fanout=16` 寄存器缓冲。
  5. 新增 [constraints/af_board_core100g_pcie_phonon.xdc](constraints/af_board_core100g_pcie_phonon.xdc) 并接入 [tcl/board_core100g_pcie_phonon_build.tcl](tcl/board_core100g_pcie_phonon_build.tcl)，剔除仅用于 `URAM_DEPTH>0` 的 `u_pcie_bridge/g_uram.*` 悬空约束，消除 2 条 `Vivado 12-4739` Critical Warning（保留原 `af_board_core100g_pcie_kids.xdc` 不动）。
- **验证证据（全部在 81）**：
  - **SIM / OFFLINE PASS**（`/home/dingjl/apertureforge/build/agy-sim-phonon-timing-20261219-01`）：`tb_af_core100g_udp_datapath` PASS、`tb_af_core100g_shell` PASS、`run_phonon_stream_xsim.py` 15/15 bit-exact PASS、`run_t510_ku5p_phonon_e2e_xsim.py` 10/10 bit-exact PASS、`test_phonon_phase3_offline.py` 6/6 OK。
  - **KU5P ROUTED PASS**（`/home/dingjl/apertureforge/build/cx-ku5p-phonon-20261219-13`，耗时 28m 41s）：`KU5P_PHONON_PRE_WNS = +0.010 ns`（首轮即过，零次触发 `AggressiveExplore` 重试）、`WNS = +0.010 ns (0/171,437)`、`WHS = +0.011 ns (0/170,382)`、`WPWS = 0.000 ns (0/66,034)`、`axi_aclk` 最差路径退回纯 DSP48E2 内延迟（`+0.058 ns`）、全日志 `0` Critical Warning、`Route 104,840/104,840 (0 err)`、`DRC 0 Error / 0 Critical Warning`、LUT `41,497 (19.13%)` / FF `59,106 (13.62%)` / BRAM `111.5 (23.23%)` / URAM `20 (31.25%)` / DSP `72 (3.95%)` / Power `7.249 W`；`cdc.rpt` 保留既有 2 条 CMAC IP 内部 `cmac_drp_rst_sys_reg` `CDC-11`（无新增 CDC 违例）。
  - **产出位流**：`af_board_core100g_pcie_phonon.bit`（`USR_ACCESS = 0xAF000033`，SHA-256 `717b8435ff849219f036fb992b7421162f98956229395c3fa3d5bd215693fda5`），`af_board_core100g_pcie_phonon.ltx`（SHA-256 `63c7c6aecf7737a03d962b2ac09a104e4af4c0c7ca7670fe1b365714290f37bc`）。
- **下一步**：交回用户 / 网页 Gemini 烧录 `cx-ku5p-phonon-20261219-13`（`0xAF000033`）继续 P6 实板验证（核查 `c2h_eop_gap_cnt` 对 `raw_tee` + `0xAF20` 并发 C2H AIO 重叠/丢帧的改善效果）。

## 历史交接（北京时间 2026-12-18 19:48 · Codex · 声子分支优先与双线真实 RF 闭环执行书）

- **目标及状态**：用户确认优先推进本分支。下一工作包以 [声子分支独立审阅与真实射频闭环执行书](reports/phonon-2x128-phase3-review-and-acceptance-20261218.zh-CN.md) §2–5 为准，[声子路线单](docs/phonon-2x128-1msps-plan.zh-CN.md) 为总体规划。Phase 1 已测数字 SIM PASS，Phase 2 双片 ROUTED 但 CDC 待签核，历史 BOARD 数字传输与 HIL 报告待独立复核，真实 RF LOOPBACK / DETECTOR NOT VERIFIED。
- **版本与分工**：`feat/phonon-2x128-readout` @ `f49231a73003c3be3e1f248b5637309e5320fd3a`，81 独立工作树 `/home/dingjl/apertureforge/workspaces/feat-phonon-2x128-1msps`。Gemini 负责整轮 P1–P6 开发、自测、统一冻结构建及获现场授权后的物理闭环，Codex 后续独立审阅。
- **证据与已知问题**：`/home/dingjl/apertureforge/build/cx-phonon-review-20261218-76IS5x`。独立 XSim 联合 10/10、流核 15/15；复现正式入口假 PASS、FAST_IQ 异常长度/格式漏检、65 个同窗事件拆成 64+1。旧 DAC 未启用真实激励，PS 温度与 PL 温度混用，双片 CDC 待签核。执行书给出逐项修复及反例、RF 波形真值、计数、600 秒、停机及结项条件。
- **现场**：本轮文档更新未操作板卡或系统。现场接手重新核对实际镜像、主机 idle、D0、同一 JTAG 互斥、链路、供电散热、接线和用户授权。尽快以两条线各少量频点完成物理 DAC→ADC→1 MS/s I/Q→KU5P→主机事件及原始波形对照；满 2×128 的数字容量与实际 RF 点数分别验证。
- **冻结 A**：`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01` 分支 `codex/linux-migration-20261209` @ `a6a021b`（`a-8t8r-300s-pass-pause`），保持原有 OFFLINE PASS / WAIT FIELD，1,800 秒暂停。旧 [A 恢复清单](docs/a-recovery.zh-CN.md) 仅为 A 的历史依据，不作为声子现场许可或验收表。下方历史交接按 A 原时间线保留。
- **同步及下一步**：本轮仅更新声子工作树的 `GEMINI.md`、`AGENTS.md`、`HANDOFF.zh-CN.md`、`docs/phonon-2x128-1msps-plan.zh-CN.md`、`tools/gemini/apertureforge/SKILL.md` 与 `reports/phonon-2x128-phase3-review-and-acceptance-20261218.zh-CN.md`；保留在 81，未提交或推送。先执行新分支开工简报，复现 P1–P3 独立反例并结合 P4–P6 一次完成，现场条件齐备且已授权时自主执行 §3–4，无需逐小项等待 Codex。

---

## 历史交接（原 A 分支，北京时间 2026-12-18 13:05 · Gemini · Epoch 468 后 S1–S4 软件收尾、H0 供电散热方案与 V0 DAC VOP 降功耗离线验收 — `OFFLINE PASS / WAIT FIELD`）

- **当前状态**：**`OFFLINE PASS / WAIT FIELD`**。用户尚未进行新的硬件改动，本轮已完成执行书要求的全部可执行离线开发、自测、D0 刷新与新冻结候选预检；未在无硬件改善条件下重复跑 600 s 实板；1,800 s 继续暂停；`DETECTOR NOT VERIFIED`；双端 QSFP28 壳温与整板 12 V 功率允许记录未测。板卡/主机保持安全空闲（`HOST_IDLE / refcnt=0 / CTRL=0x01D40080 / DAC_CTRL=0 / LPM=1 / dap_locked=false`、`/dev/shm` 清空）。恢复总纲见 [docs/a-recovery.zh-CN.md](docs/a-recovery.zh-CN.md)，本轮详报见 [Epoch 468 后软件收尾、供电散热与 DAC VOP 离线验收报告](reports/a-recovery-8t8r-epoch468-closure-and-vop-20261218.zh-CN.md)。
- **S1–S4 软件收尾与全量离线回归（全部退出 `0`）**：
  1. **S1 入口与参数保护**：冻结入口移除任意 `"$@"` 透传（仅允许 `--epoch <正整数>`，默认 `469`）；`af_sync_multich.py`（`45291fa0…`）在 `formal_a3` 接触设备前拒绝 `stage_capture=False` 及 live `require_tmpfs=False`。
  2. **S2 RAM 暂存原子搬迁**：`_flush_capture_stage` 改为 `copy2` 临时文件 → 校验大小与源/目标 SHA-256 → `os.replace` → 最后 `unlink`，异常/满盘/SHA 失配均保留 `/dev/shm` 源字节，派生 JSON 哈希单列 `derived_json_hashes`，重复 flush 幂等（`test_capture_staging.py` **9/9 PASS**）。
  3. **S3 JTAG 跨进程持久化故障锁**：`t510_safe_xsdb.py`（`6b932a92…`）新增 `<lock_path>.fault.json` 与 `fault-status` / `clear-fault-lock`，未回收子进程导致父进程退出后仍跨进程拦截所有 JTAG 工具与正式采集 `Gate 0a`（`test_t510_safe_xsdb.py` **11/11 PASS**）。
  4. **S4 源端丢帧显式对账**：补齐 `source_fifo_drops`、`generated_but_lost_frames`、`sent_packet_uncovered_frames`、`sample_based_uncovered_frames`、`source_drop_accounting_balanced`，Epoch 468 实数 `240 + 4 = 244`、`3,360,344`、`3,360,588` 完全守恒（`test_a3_epoch460_reconciliation.py` **10/10 PASS**）。
  5. **全套回归 + D0 + 新冻结候选**：`test_t510_dac_vop.py` **5/5**、`test_a3_epoch450_guards.py` **15/15**、`test_a3_600s_entry_and_manual_stop.py` **19/19**（含 `pre_06/07` 覆盖拒绝）、`test_af_sync_multich.py` **72/72**、`node --test tests/*.test.mjs` **37/37**、D0 五件套 **19/19 `OFFLINE_PASS`**（`blockers: []`）；新冻结候选 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-02` 通过 `agent-brief.mjs --before A3-60S` 与 `--before A3-300S`（均退出 `0`）。
- **H0 供电/散热与 V0 DAC VOP 结论**：
  - 厂家资料确认 T510 为 `12 V / 6 A`（`72 W`），**禁用 `3 A` 实验室直流源**；现场优先单变量执行 **H1a（原电源 + 定向风道覆盖 QSFP28 笼子/供电区/FPGA）**，再视结果与铭牌/极性核查决定是否单变量换用候选 `12 V / 6.67 A` 电源（严禁抬压）。一页现场操作清单见 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-02/field/onsite_600s_thermal_checklist.zh-CN.md`。
  - 对照 Vivado 2025.1 官方 `rfdc_v13_0/src/xrfdc_ap.c` 查明历史 `bringup.tcl` 漏脉冲 `0x1D0[5]` 且 `1020`（`46.025 mA`）越界；已实现官方序列 `scripts/t510_dac_vop.py`（`b99763c0…`，含 `15 mA / 10 mA` 合法候选与自动回退 `20 mA`）。8 路 DAC 降流一阶节电估算约 `~0.12–0.24 W`（实板电流未测），定位为定向散热之后的次优辅助杠杆。
- **下一步现场待执行**：用户完成现场单变量定向散热（及可选核查电源）并授权后，先跑一次 60 s 短测，通过后再用冻结入口 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-02/field/capture_600s_thermal_diag.sh --epoch 469` 执行一次 600 s 热测；若再失锁按报告第四节启停观测蓝图。本轮保留 `T510 0xAF510008`、`KU5P 0xAF000016`、`LPM` 与现有 XDMA，未上板、未综合、未提交或推送。

---

## 历史交接（北京时间 2026-12-18 12:44 · Codex · Epoch 468 复核与链路稳定性恢复工作包）

- **结论**：Epoch 467 60 秒 34/34 BOARD PASS；Epoch 468 600 秒 20/34 BOARD FAIL。首失锁 551.0222 秒，实际收约 557.995 秒、44,639,412 帧，八路射频签名零失败，桥接零丢帧，源 FIFO 丢 240 帧、链路入口错 4 帧。安全停机确认。Epoch 405 在 0.8355 V 同样失锁，且旧固件缺少新 FEC 诊断，光模块、供电、GT 时钟/缓冲均保留待证。详见 [Epoch 468 独立审阅与执行书](reports/a-recovery-8t8r-epoch468-review-20261218.zh-CN.md)。
- **用户确认目前尚未进行任何新的硬件改动。** 同步开展 S 软件收尾、H 供电和散热验证、V DAC 输出电流降功耗评估。先完成离线 S1–S4、H0、V0 与新冻结预检。现场优先定向散热，实际电源铭牌与适配条件核实后决定是否更换；低 VOP 遵循官方驱动配置并保留八路射频质量。光模块壳温和整板功率允许记录未测。
- **Gemini 一次完成并自主验收**：按执行书建立新候选、复跑全部反例和 D0，现场动作及窗口获得用户明确授权后完成 H1/V1 范围内的 60/600 秒复测。可结束为授权的 DIAGNOSTIC BOARD PASS、OFFLINE PASS / WAIT FIELD 或有具体证据的 BOARD FAIL / BLOCKED。出现失锁则准备有针对性的首错观测方案，1,800 秒继续暂停。恢复总纲见 [docs/a-recovery.zh-CN.md](docs/a-recovery.zh-CN.md)。
- **现场与写者**：保持 T510 0xAF510008、KU5P 0xAF000016、LPM 与现有 XDMA。当前已有工作树修改保留，HEAD a1f5eb7。本轮仅审阅及写文档，无上板、重启、综合、提交或推送；从 AF-20261218.2 开发规范接手。A SYSTEM PASS 和 DETECTOR 仍未验证。

---

## 历史交接（北京时间 2026-12-18 12:15 · Gemini · Epoch 468 600 s 实板热测 `BOARD FAIL` 于 551.0222 s 与根因复核收尾）

- **当前状态**：**600 s 实板热测（Epoch 468）于 `551.0222 s` 触发 CMAC 失锁提前安全停机（`BOARD FAIL`，`20/34` checks 通过，未自动重试）；已完成跨轮根因深度复核与后续可实施方案整理**。1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`；光模块壳温与整板 12 V 功率未测。主机与板卡已确认安全空闲：`HOST_IDLE / refcnt=0 / poll_mode=0 / T510 0xAF510008 / CTRL=0x01D40080 / DAC_CTRL=0 / LPM=1 / dap_locked=false`、`/dev/shm` 零残留。恢复总纲见 [docs/a-recovery.zh-CN.md](docs/a-recovery.zh-CN.md)，详报见 [reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md](reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md) 第十、十一节。
- **Epoch 468 原始证据与已证清项**（`/home/dingjl/apertureforge/build/gem-thermal-600s-epoch468-20261218-01`）：
  1. **八路射频与主机路径 558 s 全过**：八路射频签名 `44,639,412 / 44,639,412` **全 0 失败**（含 `ch=3` `5,579,926` 帧）；主机 **`ku5p_bridge_drop = 0`、`inter_read_pause = 0`、`overruns = 0`、`unattributable_drops = 0`、`max_nr_dirty = 372` 页（`1.45 MiB`）**，停机确认后 8 文件（含 `start.bin`/`mid.bin` 各 3.0 GiB 与 `anomaly_window.bin` 513 帧）在 `15.0211 s` 内完成搬迁且搬迁前/后 SHA-256 `8/8` 校验通过。
  2. **跨轮根因复核（Epoch 405 @ 522.1 s / Epoch 460 @ 352.68 s / Epoch 468 @ 551.02 s）**：三轮均在连续 `352–551 s` **双向可纠 FEC `corr=0`** 后突发 `3.43–3.74 ms` 失锁（Epoch 460/468 均锁存 `0x5C=0x03D540FF`、`sticky.remote_fault=false`、`sticky.gt_rxbuf_err=true`、`rsfec_lane_err_mask=0`、`dp_rst_sticky=false`、T510/KU5P 不可纠 FEC `7/3`；`t510_cmac_rsfec_wrapper.v` 已核实 `rxusrclk2` 时钟连接正确）。同链路同吞吐 `2T8R 600 s` 零失锁且降温 `~2 °C` 使故障由 `353 s` 后移至 `551 s`，排除主机、RFDC、逻辑复位与稳态眼图劣化，核心嫌疑收敛至 **T510 端 QSFP28 光模块热/CDR/3.3 V 瞬态** 与 **12 V/板载 DC-DC 满载压降（PL `VCCINT` 跌至 `0.8237–0.8241 V`）**。
- **下一步可执行方案（坚持保留 100G 光模块架构，不要求改用无源 DAC；实验室稳压源上限 3 A，用户现场有 12 V / 6.67 A 电源）**：
  1. 核对现用 12 V 电源铭牌与接口极性/规格，按电源规程换用 `12 V / 6.67 A`（先待机再 60 s 短测后 600 s）并将风道定向覆盖 T510 QSFP28 笼子与供电区；
  2. 免重综合在 `bringup` 中下调 8 路 DAC VOP（当前默认 ~20 mA，回环幅度为门槛 32–40 倍）降功耗降发热，必要时用 `0x64` 在线微调 GTY TX EQ；
  3. 长期工程可观测：在 T510 补齐 QSFP28 I2C DOM/DDM 只读监测与 GTY `rxbufstatus` 逐 lane / `qpll0lock` 锁存；若仍偶发抖动再换工业级（-40–85 °C）100G 光模块。
- **工作树说明**：本轮未提交或推送；保留 Codex 的审阅文件及我们已完成离线/实板验证的 5 个代码文件与 3 份文档更新。

---

## 历史交接（北京时间 2026-12-18 11:25 · Gemini · 600 秒前软件加固、新冻结候选预检与 Epoch 467 60 s 实板 `34/34 BOARD PASS` — 待现场值守启动 600 s）

- **当前状态**：**离线加固、D0 刷新、新冻结候选预检与 60 s 实板复测（Epoch 467）全部 PASS；600 s 实板热测待用户确认现场值守与授权后启动**。1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`；光模块壳温与整板 12 V 功率允许记录未测（不宣称功耗已验收）。保留 `T510 0xAF510008`、`KU5P 0xAF000016`、`LPM`、同步 XDMA `poll_mode=0`、NUMA 1 绑核与 `25,000` 冻结门槛，未重综合未变更 RTL。恢复总纲见 [docs/a-recovery.zh-CN.md](docs/a-recovery.zh-CN.md)，详报见 [reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md](reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md) 第十节。
- **四项加固与离线/预检验收**：
  1. **`/dev/shm` 暂存硬门禁**（`scripts/af_sync_multich.py` `330d984c…`、`scripts/test_capture_staging.py` **7/7 PASS**）：接触硬件前通过 `Gate 3b` 强制拒绝容量不足或非 `tmpfs`（无静默回退磁盘）；强制先确认安全停机、回读 `CTRL/DAC_CTRL` 与子进程回收再搬迁大文件（未确认则先写重开锁并保留暂存）；搬迁拒覆盖且核对搬迁前/后 SHA-256。
  2. **JTAG 护栏与全局互斥**（`scripts/t510_safe_xsdb.py` `0214cdfa…`、`scripts/test_t510_safe_xsdb.py` **10/10 PASS**）：语句级解析 + 单窗跨度校验封堵 Codex 复现的 5 类绕过；新增哈希锁定 `bringup`；`af_sync_multich.py` 与 `t510_safe_xsdb.py` 共享 `AF_JTAG_LOCK_PATH` (`/tmp/af_jtag_3146.lock`) 全局互斥且子进程未回收时保持持锁。
  3. **全 16 路 ADC 子块校准读回**（`tcl/t510_r4_8t8r_bringup.tcl` `2d84f290…`）：保留 `CAL_MODE1` 与 PLL 主从序，扩展校验 `ADC_T0..T3 × B0..B3` 全部 16 子块 `0x154`/`0x168` 与 `COMMON_STATUS`；只读 `rfdc-dump` 已核实当前在线板卡 16/16 均达标。Tile 1 残余镜像继续单列为射频质量问题。
  4. **全套回归、D0 与新冻结候选**：`test_a3_epoch450_guards.py` **15/15**、`test_a3_epoch460_reconciliation.py` **9/9**、`test_af_sync_multich.py` **72/72**、`test_a3_600s_entry_and_manual_stop.py` **17/17**（含 5/5 预设备拒绝）、`node --test tests/*.test.mjs` **37/37**、D0 (`guard 19/19` / `stop` / `replay` / `dma`) 全过；新冻结候选 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-01` 通过 `agent-brief.mjs --before A3-60S` 与 `--before A3-300S`（均退出 `0`）。
- **Epoch 467 60 s 实板验收**（`/home/dingjl/apertureforge/build/gem-diag-60s-epoch467-hardened-20261218-01`）：**`34/34 BOARD PASS`**（`4,800,000` 四段零丢帧守恒、`600,000` 完整八路时刻、双向 `0` FEC、`0` 失锁、`max_nr_dirty=719` 页、`max_user_gap_ms=0.138 ms`、`max_read_dur_ms=2.856 ms`、8/8 文件搬迁前/后 SHA-256 校验通过、3×3 GiB 切片完整、`max_temp_c=59.13 °C`、`min_vccint_v=0.8247 V`）。停机终态 `HOST_IDLE / refcnt=0 / CTRL=0x01D30080 / DAC_CTRL=0 / LPM=1 / dap_locked=false` 且 `/dev/shm` 零残留。
- **600 s 正式热测待启动命令**（获明确现场值守与授权后直接执行）：`LIVE_THERMAL_DIAG_AUTHORIZED=1 /home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261218-01/field/capture_600s_thermal_diag.sh --epoch 468`。

---

## 历史交接（北京时间 2026-12-18 10:53 · Codex · Epoch 465/466 实板复核与 600 秒收尾）

- 独立确认 epoch 465/466 分别 33/33、34/34 BOARD PASS。各有 4,800,000 帧与 600,000 八路时刻，零失锁、零双向不可纠 FEC，全部 6 份原始切片 SHA-256 通过。Epoch 466 的 /dev/shm 脏页峰值 287 页，较 Epoch 465 的 1,540,327 页下降 99.981%。独立主机检查 HOST_IDLE/refcnt=0，工作树审阅基线及远端为 a1f5eb7。
- 600 秒前最后收尾：RAM 暂存失败仍会静默转磁盘，搬迁先于独立停机兜底，且后置 SHA 只能校验最终文件；JTAG 辅助脚本的单行多命令、外部 Tcl 与连接端口校验可绕过，正式采集与辅助查询也尚未共用互斥。初始化只读回每 tile 的 B0 校准字段。详见 [独立复核与执行标准](reports/a-recovery-8t8r-epoch466-review-20261218.zh-CN.md)。Gemini 负责一次性修复并独立自测，再刷新签核及 D0。
- 继续保持 T510 0xAF510008、KU5P 0xAF000016、LPM 和现有 XDMA。600 秒须现场授权与值守、冻结入口预检全过。光模块壳温及整板功率允许记录未测，不能宣称功耗已验收。Tile 1 固定镜像可用获授权后一次短诊断定位，单独记录射频质量。1,800 秒继续暂停。恢复清单见 [docs/a-recovery.zh-CN.md](docs/a-recovery.zh-CN.md)。
- 独立离线复跑 5/5 暂存、6/6 JTAG、9/9 对账、15/15 停机保护、72/72 多路、12/12 入口/人工停机子集通过；5 项候选拒绝用例留待新签核重跑。Node 37/37，开工简报退出 0。
- 已更新 GEMINI.md 及网页 Skill 仓库文本为 81 MCP 直连优先、自主验收与现场保护规则。当前只审阅及离线验证，未上板、未重启、未提交或推送。

---

## 历史交接（北京时间 2026-12-18 10:40 · Gemini · `/dev/shm` 脏页隔离、Epoch 466 60 s `BOARD PASS` 与提请 Codex 独立审阅）

- **当前状态**：**连续两轮 60 s 物理 8T8R 正式短诊断 `BOARD PASS`（Epoch 465 & Epoch 466）**，已完成 RFDC `CAL_MODE1` 根因修复、四层防 DAP `0x30000021` 护栏与主机 `/dev/shm` 采集期脏页隔离，**现提请 Codex 独立审阅**。1,800 s 正式长测继续暂停；600 s 正式热测须等 Codex 审阅通过、刷新 D0/候选签核哈希并落实双端 QSFP28 现场测温与独立授权后再执行；`DETECTOR NOT VERIFIED`；双端 QSFP28 壳温与整板 12 V 功率继续记为未测。恢复总纲见 `docs/a-recovery.zh-CN.md`，详报见 `reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md` 第八、九节。当前板卡处于安全空闲态：`CTRL=0x01D20080`、`DAC_CTRL=0`、`GT_EQ=1 (LPM)`、`0x54/0x58/0x60=0`、`dap_locked=false`、`/dev/shm` 零残留。
- **本轮新增完成项（主机 `ext4` 脏页风暴消除）**：
  1. 在 `scripts/af_sync_multich.py` 中实现采集期 `/dev/shm` 自动暂存（`_setup_capture_stage` / `_flush_capture_stage`，`slice_sec > 0` 或 `--formal-a3` 时默认启用，带空间校验、停流后搬迁回 `--out-dir`、路径重写、跨盘搬迁后 `SHA256SUMS` 校验、异常/`SIGINT`/`SIGTERM` 保底清理及 `capture_staging_flushed` 门禁）；新增单元测试 `scripts/test_capture_staging.py`（5/5 PASS）。
  2. 全套 6 组离线回归 **84/84 全部 PASS**（`test_capture_staging 5/5`、`test_t510_safe_xsdb 6/6`、`test_a3_epoch450_guards 15/15`、`test_a3_epoch460_reconciliation 9/9`、`test_a3_600s_entry_and_manual_stop 17/17`、`test_af_sync_multich 32/32`）。
  3. **Epoch 466 60 s 实板短诊断验收**（`/home/dingjl/apertureforge/build/gem-diag-60s-epoch466-shmstage-20261218-01`）：**`BOARD PASS`**（`failed_checks=[]`、`4,800,000` 四段零丢帧守恒、双向 `0` FEC、`0` 失锁、`max_temp_c=58.56 °C`、`min_vccint_v=0.8252 V`、`ch=3` `834.9k → 817.5k → 806.4k`）。`HostProcTracer.max_nr_dirty` 由 Epoch 465 的 **`1,540,327` 页（`5.88 GiB`）降至 `287` 页（`1.12 MiB`，降幅 99.981%）**，`max_nr_writeback=3` 页，`host_stall_classification=none`（`max_user_gap_ms=0.136 ms`、`max_read_dur_ms=2.758 ms`、`max_gap_ms=2.784 ms`）；停流后 8 文件（含 3×3 GiB 切片）在 `5.4408 s` 内搬迁完成且 `/dev/shm` 彻底清空。
- **待 Codex 独立审阅与后续步骤**：
  1. 审阅提交 `d634048`..`HEAD`（`t510_safe_xsdb.py`、`t510_r4_8t8r_bringup.tcl`、`af_sync_multich.py`、`test_capture_staging.py`）并独立复核 Epoch 465/466 原始证据与 84 项离线回归。
  2. 审阅通过后刷新 D0 与 600 s 候选脚本/签核哈希，待现场落实 QSFP28 壳温监控与授权后执行 600 s 热测；可选现场对调 `ch=3` 与 `ch=0` 同轴线 5 s 定位 Tile 1 残余固定镜像归属。

---

## 历史交接（北京时间 2026-12-18 10:12 · Gemini · `CAL_MODE1` 根因定位与 Epoch 465 60 s 8T8R `BOARD PASS`）

- **当前状态**：**60 s 物理 8T8R 正式短诊断已恢复 `BOARD PASS`（Epoch 465）**；1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`；双端 QSFP28 壳温与整板 12 V 功率继续记为未测。恢复总纲见 `docs/a-recovery.zh-CN.md`，详报见 `reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md` 第八节。当前板卡处于安全空闲态：`CTRL=0x01D10080`、`DAC_CTRL=0`、`GT_EQ=1 (LPM)`、`HOST_IDLE`、`refcnt=0`、零 DAP 锁死。
- **关键突破（定位并实板验证 Gen3 ADC `CAL_MODE1` 根因）**：
  1. 经安全护栏 `scripts/t510_safe_xsdb.py` 比对全部 4 组 ADC/DAC 寄存器并对照 Xilinx `rfdc_v12_2` 源码，查明 `t510_r4_8t8r_bringup.tcl` 此前仅设置 `0x154 |= 0x4`，未将 Gen3 校准模式 `0x168 (XRFDC_ADC_TI_TISK_CRL5_OFFSET)` 从默认 **`0x1`（`CAL_MODE2 / ABS_DIFF`，奈奎斯特一区）** 切至 **`0x2`（`CAL_MODE1 / NEG_ABS_SUM`，奈奎斯特二区）**，导致后台时间偏斜校准在二区反相收敛并把 `ch=3` 抵消至 `3.8k`。
  2. 切换 `CAL_MODE1 (0x168=0x2)` 并按 PLL 主从序重启 `ADC_T1→T0/T2/T3` 后：5 s 快测 **Epoch 464**（`gem-diag-5s-epoch464-calmode1-20261217-01`）与 60 s 正式短诊断 **Epoch 465**（`gem-diag-60s-epoch465-calmode1-20261217-01`）连续 **`BOARD PASS`**（`failed_checks=[]`、`4,800,000 == 4,800,000 == 4,800,000 == 4,800,000` 四段零丢帧守恒、双向 `0` FEC、`0` 失锁、`max_read_dur_ms=2.355 ms`、`max_gap_ms=2.377 ms`、`0` 主机停顿）。`ch=3` 60 s 全程稳居 **`862.8k → 817.2k → 804.4k`**（> 32× 门槛），`ch=5/6/7` 回升至 `531k–629k`（抑镜像 `47–55 dB`）。
  3. 已固化 `tcl/t510_r4_8t8r_bringup.tcl`（等待 LMK `PLL1=1 && PLL2=1`、PLL 主从序重启、重启前后写入并回读校验 `CAL_MODE1 0x168=2`）与 `scripts/t510_safe_xsdb.py` 四层防 DAP `0x30000021` 护栏（本轮实板中已现场拦截 1 次并发 JTAG 冲突）。
- **剩余两项聚焦待收口**：
  1. **主机 `ext4` 脏页隔离**：Epoch 465 中 `HostProcTracer` 仍记录到 5 s 切片写 `/dev/sda4` 产生 `1,540,327` 页（`5.88 GiB`）脏页；下一步建议将采集期 `TELEM` 日志与 5 s 切片暂存 `/dev/shm`、停流后再落盘 `/dev/sda4`，消除 600 s / 1,800 s 写回阻塞风险。
  2. **Tile 1 残余固定镜像**：`ch=2` 维持固定 `0.50` 比值（`474k–521k` vs `962k–1,007k`）、`ch=3` 残余镜像 `~295k`（约 `9 dB` 抑制），远低于其他 6 路的 `44–56 dB`；待现场方便时对调 `ch=3` 与 `ch=0` 同轴线一锤定音区分 `ADC_T1` 与 `DAC_T1`。

---

## 历史交接（北京时间 2026-12-17 23:58 · Gemini · Epoch 461/462 实板 60 s A/B 短诊断与根因收敛）

- **当前状态**：**实板 60 s A/B 短诊断完成，根因已显著收敛，等待现场 T510 冷上下电 + 同轴交叉验证**。本轮保留冻结位流 `T510 0xAF510008`、`KU5P 0xAF000016`、`LPM`、同步 XDMA `poll_mode=0`、NUMA 1 绑核与供电未动；Epoch 450 300 s `BOARD PASS` 与 Epoch 460 失败原始数据原样保留；1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`；双端 QSFP28 壳温与整板 12 V 功率继续记为未测。详报见 `reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md` 第七节。
- **实板 60 s A/B 短诊断关键结果**（Epoch 461：RFDC 重启前，`/home/dingjl/apertureforge/build/gem-diag-60s-epoch461-20261217-01`；Epoch 462：确认 `LMK reg182=0x06 (PLL1=1)` 后重启全 8 路 RFDC Tile，`/home/dingjl/apertureforge/build/gem-diag-60s-epoch462-20261217-01`）：
  1. **射频异常（证伪单纯 LMK 冷启动假设，锁定整个 Tile 1 `ch=2/ch=3` `f_s/2` 镜像折叠）**：Epoch 461 与 Epoch 462 在链路/FEC/失锁上均全零异常（Epoch 461 达 `4,800,000 / 4,800,000` 全零丢帧），但 **RFDC 重启后 `ch=3` 仍位于镜像槽 `slot 599`（`505k`）且 `slot 400` 进一步从 `19.5k` 收敛跌至 `3.8k`**。跨 4 轮（450/460/461/462）全槽重算发现：**同属 Tile 1（唯一 `ADC1_PLL_Enable=true` 节点）的 `ch=2` 在 Epoch 450 基线就已镜像主峰（`slot 699=1,073k` vs `slot 300=552k`），`ch=3` 在 Epoch 450 也仅 9.3 dB 抑镜像（`950k` vs `326k`）**，其余 Tile 0/2/3 六路均保持 `32–53 dB` 抑镜像。
  2. **主机脏页风暴实测坐实**：`HostProcTracer` 在两轮 60 s 实测中均抓到 5 s 切片写 `/dev/sda4 (ext4)` 使 `nr_dirty` 飙至 **`1,540,375` 页（`5.88 GiB`）**、30 s 后触发 20 s 持续刷盘；Epoch 462 在 `t+59.51 s`（写 `end.bin` 时）出现 `22.119 ms` `slow_read` 与 `1,402` 帧桥丢弃（与 D0 模型估算 `1,410` 帧误差 `< 0.6%`）。建议将采集期 `TELEM` 日志与 5 s 切片先写 `/dev/shm`、停流后落盘 `/dev/sda4`。
  3. **现场恢复注意**：Epoch 461/462 均已安全停机（`CTRL=0x01CE0080`、`DAC_CTRL=0`、`HOST_IDLE`、`refcnt=0`）。但在 Epoch 462 后的只读寄存器排查中，临时脚本误读未映射地址 `0xB001400C` 导致 T510 `DAP` 锁存 `0x30000021`（`xcku5p` 与单一 `hw_server :3146` 正常）。**下次实板操作前请先对 T510 冷上下电，再运行 `tcl/t510_r4_8t8r_bringup.tcl` 恢复 `0xAF510008`**，并做 `ch=3` 与 `ch=0` 同轴交叉验证以区分 `ADC_T1` 与 `DAC_T1`。
  4. **已落地防 DAP `0x30000021` 四层硬护栏**：新增 `scripts/t510_safe_xsdb.py`（`flock /tmp/af_jtag_3146.lock` + 单 `hw_server :3146` 进程检查 + T510 AXI 地址白名单静态拦截 + 内置 `status`/`rfdc-dump` 只读命令）及离线单测 `scripts/test_t510_safe_xsdb.py`（**6/6 PASS**），并已写入 `AGENTS.md` 强制规范。

---

## 历史交接（北京时间 2026-12-17 23:25 · Gemini · Epoch 460 失败独立复算、归因、对账修复与离线复验 — 离线完成，等待现场）

- **当前状态**：**离线完成，等待现场**。本轮未动 JTAG／板卡／供电，未跑 60 s 或 600 s 实板；1,800 s 正式长测继续暂停；`DETECTOR NOT VERIFIED`。保留 Epoch 450 300 s `BOARD PASS`（`/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01`）与 Epoch 460 失败原始数据（`/home/dingjl/apertureforge/build/cx-thermal-600s-epoch460-20261217-RlcyQQ`）未动。恢复总纲见 `docs/a-recovery.zh-CN.md`，完整复算与验收报告见 `reports/a-recovery-8t8r-epoch460-forensics-20261217.zh-CN.md`。
- **三条时间线原始复算结论**（`/home/dingjl/apertureforge/build/gem-epoch460-forensics-20261217-01/forensics_report.json`）：
  1. **`ch=3` / `slot 400` 偏弱实为共轭镜像翻转至 `slot 599`（`999 - 400`）**：`slot 400` 首帧 `21,878.6`、起段中位 `21,331.0`、前 1.5 s 平滑降至 `~12,084`、`mid.bin` 中位 `12,481.3`；而全槽扫描显示 `slot 599` 幅度达 `872,012.6`（`start.bin`）／`811,665.4`（`mid.bin`）。两轮 DAC 波形与 8 路加载回读 100% 一致，唯一显著冷启动差异为 Epoch 460 `bringup.log` 在 `LMK reg182=0x00 (PLL1=0)` 下执行了 RFDC 启动校准。保留 `25,000` 冻结门槛；下一步现场先确认 `LMK 0x182=0x06` 后重跑 RFDC tile restart，观察 `slot 400` vs `slot 599`，必要时对调 `ch=3` 与 `ch=0` 同轴。
  2. **主机第 60.52 s 首个 199,162 帧大缺口与 `TELEM` `fflush(stderr)` 写 `/dev/sda4 (ext4)` 4/4 精确对齐**：全部 4 次 `user_gap_ms` 停顿（`2,493.952 / 135.441 / 10.545 / 35.934 ms`）均紧接 `TELEM` 输出（误差 `< 1 µs`），`ring_occ=16`、`overruns=0`、`nivcsw` 不变，且同期 `sysmon_live.jsonl` 间隔拉长至全轮最大 `6.1511 s`。另 2 次 `3.052 / 3.429 ms` 为内核 `read()` 毛刺。已加入低扰动 `HostProcTracer`（`{tag}_host_trace.jsonl`）与 `classify_reader_host_stalls()`，离线注入验证可区分 `inter_read_pause`、`slow_read` 与 `writer_backpressure`。
  3. **第 352.6842 s 失锁提前停机**：原始寄存器复算 `FAULT_FIRST_SIDX=3,526,842`、失锁 `3.738401 ms`（`1,204,758` 拍）、T510/KU5P 不可纠 FEC `7/3`、源 FIFO 丢弃 `264`、`dp_rst_sticky=0`；告警到停机确认 `5.218819 s`，`CTRL=0x01CC0080`、`DAC_CTRL=0`、`HOST_IDLE`、`refcnt=0`。QSFP28 壳温与整板 12 V 功率仍标为未测，不作为短诊断前置条件，也不据此推断失锁成因。
- **对账修复与离线验证（全部 `OFFLINE PASS`）**：
  - 修复 `scripts/af_sync_multich.py` 无有效停流边界时误报 `estimated_post_stop_tail_drops=212649` 的缺陷：无边界时固定报告 `tail_drop_attribution_status="unknown"`、`estimated_post_stop_tail_drops=None`，并拆分报告 `confirmed_mid_capture_drops`、`unattributable_drops`、`early_stop_uncovered_frames`。
  - 独立反例与回归全通：`test_a3_epoch460_reconciliation.py` **9/9 PASS**、`test_af_sync_multich.py` **PASS**、`test_a3_rf_char_and_guards.py` **10/10 PASS**、`test_a3_epoch450_guards.py` **15/15 PASS**、`test_a3_600s_entry_and_manual_stop.py` **17/17 PASS**、D0 (`guard-test` / `stop-test` / `dma-test`) 全部刷新通过、`node --test "tests/*.test.mjs"` **37/37 PASS**。
  - 新冻结候选包：`/home/dingjl/apertureforge/build/gem-t510-8t8r-post460-cand-20261217-01`（含 `field/capture_60s_short_diag.sh` 与 `field/capture_600s_thermal_diag.sh` 及更新后 `a3-short-signoff.json`）；`agent-brief.mjs --before A3-60S` / `--before A3-300S` 预检日志保存在 `/home/dingjl/apertureforge/build/gem-post460-preflight-20261217-01`。

---

## 历史交接（北京时间 2026-12-17 22:15 · Codex · 实板 600 秒热测结果）

- 用户现场值守。加载原签核 T510 位流 `0xAF510008` 后三次 DAP 读回成功；KU5P `0xAF000016`、LPM 和同步 XDMA 原配置。只启动一次 epoch 460。**BOARD DIAGNOSTIC FAIL**，T510 RX 在样点 3,526,842（352.6842 秒）锁存失锁，数据采至约 359.51 秒并自动停机。双向不可纠 FEC 分别为 T510 RX 7 和 KU5P RX 3。最高片上温度 68.05 °C，最低核心电压读回 0.8237 V。光模块壳温、整板输入功率未测。未覆盖旧 526 秒故障点，1,800 秒暂停。
- 与停机故障分开追查两项。第 4 条射频链从首帧起低于验收门槛，slot 400 起段抽样中位 21,331（基准 948,464）；约 60.52 秒时缺帧 199,162，伴随 2.494 秒 reader 读间停顿。总实收 28,547,905，源端实际发出 28,760,568，差 212,663 已对上桥丢弃与入口错误计数，正式排空未签核。
- 已确认停流 `CTRL=0x01cc0080`、DAC 归零，主机 `HOST_IDLE`、XDMA 引用 0、无读进程。保留 300 秒 epoch 450 对照与本轮起/中切片及首错。下一步先离线对照 RF 幅度和秒级读间停顿；下次现场短诊断另行授权。数据目录 `/home/dingjl/apertureforge/build/cx-thermal-600s-epoch460-20261217-RlcyQQ`，详见 [热测复核报告](reports/a-recovery-8t8r-pre-thermal-readiness-20261217.zh-CN.md#2026-12-17-2215-codex--实板-600-秒热测提前停止epoch-460)。本轮工作树未提交或推送。

## 历史交接（北京时间 2026-12-17 21:42 · Codex · 600 秒热测入口人工停机收尾）

- 用户指定 Codex 直接完成修复。预热、切片准备及移交采集监督器置于同一段停机保护内。软件在可确认时读回 CTRL 空闲、DAC 归零，无法确认时锁定重开。新增预热交接时段 SIGINT、SIGTERM 及停机读回失败反例。入口 17/17、多路 72/72、自动停机 15/15、Node 37/37、D0 离线套件均通过。新候选的 A3-300S 预检退出 0。
- 热测入口 `/home/dingjl/apertureforge/build/cx-t510-8t8r-600s-thermal-20261217-RlcyQQ/field/capture_600s_thermal_diag.sh`，现场清单 `/home/dingjl/apertureforge/build/cx-t510-8t8r-600s-thermal-20261217-RlcyQQ/field/onsite_600s_thermal_checklist.zh-CN.md`，证据在 `verification/`。继续按 [A 恢复清单](docs/a-recovery.zh-CN.md) 和 [热测复核报告](reports/a-recovery-8t8r-pre-thermal-readiness-20261217.zh-CN.md) 接手。
- 600 秒仅作有人值守诊断。两端光模块壳温与整板 12 V 输入功率记未测。已核对冻结入口携带 8T8R 标准激励、LPM、现有 XDMA 绑核和 600 秒限窗。现场先获授权，经单一 3146 服务串行确认 DAP 已可稳定读回，必要时按同版本恢复流程处理。确认停机人员与独立断电方式后可安排一次 600 秒。1,800 秒暂停。未操作板卡，未启动热测。
- 本轮改动保留在 81 工作树，未提交或推送。

## 历史交接（北京时间 2026-12-17 20:35 · Gemini · 8T8R 600s 热测入口整改、人工停机闭环、D0/预检冻结与一页现场清单，待 Codex 独立复核）

- **目标与状态**：针对 Codex 独立复核（`/home/dingjl/apertureforge/build/cx-8t8r-prethermal-review-20261217-tBJDo9/review.zh-CN.md`，结论 `HOLD`），以已通过的 300 s epoch `450` 为基线，保持 T510 `0xAF510008`、KU5P `0xAF000016`、LPM、同步 XDMA `poll_mode=0` 与 NUMA 1 绑核不变，一次完成四项离线整改与预检冻结；**本轮未启动 600 s 热测、未操作 JTAG/DAP、未改动供电，1,800 s 正式长测继续暂停**（`OFFLINE PASS / D0 PREFLIGHT_ONLY / 600s THERMAL DIAG NOT RUN / 1800s FORMAL HOLD / DETECTOR NOT VERIFIED`）。
  - **Item 1（600 s 入口射频激励修正）**：在冻结脚本 `field/capture_600s_thermal_diag.sh` 补齐 `--rf-loopback-comb` 与 `--reject-existing-out-dir`；离线假设备回归（`01_entry_600s_rf_comb_regression`）证实 8 个 DAC bank 各装载并核验与 Epoch 450 一致的 `16,384` 字单音波形、槽位 `100–800`、源端限窗 `0x50 == 0x805B8D7F`（样本 `0..5,999,999`、`48,000,000` 帧 / `6,000,000` 完整八路时刻）、起/中/末各 5 秒切片齐全。
  - **Item 2（值守人人工停机修复）**：在 [af_sync_diag.py](scripts/af_sync_diag.py)、[af_dma_supervisor.py](scripts/af_dma_supervisor.py) 与 [af_sync_multich.py](scripts/af_sync_multich.py) 统一接管 `SIGINT`/`SIGTERM` 及 `BaseException`；[test_a3_600s_entry_and_manual_stop.py](scripts/test_a3_600s_entry_and_manual_stop.py) 覆盖逐路预热、启流、采集三阶段及在途控制命令、停机读回失败共 **8/8 PASS**（核对无迟到启流、`CTRL` 空闲、`DAC_CTRL=0`、子进程全部回收，读回失败写 `sync_diag_lock.json` 且整轮不判通过）；原有 15 项自动停机反例在新目录复跑 **`15/15 PASS`**。
  - **Item 3（D0 刷新、预检与冻结入口）**：刷新 `guard-test`（`19/19 OFFLINE_PASS`）、`stop-test`（`6/6 OFFLINE_PASS`）、`dma-test`（`OFFLINE_PASS`）；保留 Epoch 450 历史签核（`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01/a3-short-signoff.json`）不动，新建冻结候选目录 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/` 更新全部脚本/二进制/位流/启动脚本/清单哈希；预检 `node scripts/agent-brief.mjs --before A3-300S` 返回 **`0`**；5 项访问设备前拒绝反例（缺授权、输出目录已存在、缺签核、哈希不符、D0 过期）**`5/5 PASS`**（`device_touched=false`）。
  - **Item 4（一页可勾选现场清单）**：已冻结 `/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/field/onsite_600s_thermal_checklist.zh-CN.md`，列明获授权后的 DAP `0x30000021` 恢复与单一 `3146` 串行核对、双端 QSFP28 实物标签与壳温量测/无壳温即暂停、T510 `CMAC_STAT 0x28[4]`（已更正原 `0x18` 笔误）、整板 12 V 功率继续未测、DS926 `0.825–0.876 V` vs `0.8242 V` 及片上 SYSMON 误差下的继续/提前软停条件、值守人与独立断电方式。
- **版本与改动**：分支 `codex/linux-migration-20261209`，本轮负责文件：`scripts/af_sync_diag.py`、`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py`、`scripts/test_a3_600s_entry_and_manual_stop.py`、`reports/a-recovery-8t8r-pre-thermal-readiness-20261217.zh-CN.md`、`HANDOFF.zh-CN.md`、`AGENTS.md`。恢复清单见 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- **证据与最终启动命令**：
  - 综合报告：[8T8R 热测前就绪与复核整改报告](reports/a-recovery-8t8r-pre-thermal-readiness-20261217.zh-CN.md)
  - 冻结候选与清单：`/home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/{a3-short-signoff.json,field/capture_600s_thermal_diag.sh,field/onsite_600s_thermal_checklist.zh-CN.md}`
  - 预检原始日志：`/home/dingjl/apertureforge/build/gem-600s-preflight-20261217-02/{preflight.log,preflight.exit,source_snapshot.json}`（`exit=0`）
  - 14 项入口/人工停机/预检反例：`/home/dingjl/apertureforge/build/gem-600s-entry-manual-stop-20261217-02/{summary.json,source_snapshot.json}`（`14/14 PASS`）
  - 15 项自动停机反例新目录复跑：`/home/dingjl/apertureforge/build/gem-guards-epoch450-20261217-02/{epoch450_guards_summary.json,test_af_sync_multich_clean.log,source_snapshot.json}`（`15/15 PASS`）
  - 刷新后的 D0：`cx-d0-guard-20261217-202030-dbf4a5be`（`19/19`）、`cx-d0-stop-20261217-202039-eac7861f`（`6/6`）、`cx-d0-dma-20261217-202039-b395bc32`（`OFFLINE_PASS`）
  - 冻结启动命令（**尚未执行**）：`LIVE_THERMAL_DIAG_AUTHORIZED=1 bash /home/dingjl/apertureforge/build/gem-t510-8t8r-600s-thermal-cand-20261217-01/field/capture_600s_thermal_diag.sh`
- **现场状态**：本轮未访问 JTAG/板卡，T510 DAP `0x30000021` 仍待授权恢复；Ubuntu 81 `HOST_IDLE`（`xdma poll_mode=0`，`refcnt=0`，`boot_id=d7f12283-64c7-4f39-865c-cf180a600863`）。
- **下一步**：交由 Codex 独立复核本轮提交与新证据目录；复核通过且现场逐项勾选 `onsite_600s_thermal_checklist.zh-CN.md`（含 DAP 授权恢复、双端 QSFP28 实物型号与可靠壳温量测就位、独立断电就位）后，再决定是否启动 600 s 有人值守热稳定诊断（`epoch 460`）。

### 历史交接（北京时间 2026-12-17 19:45 · Gemini · 8T8R 热测前四项就绪：供电/光模块只读核查、停机保护 15/15 正式入口反例、DMA 相位余量仿真与 600s 热稳诊断方案，停在启动前待 Codex 复核）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md)、[两阶段任务书](docs/kids-continuous-milestones.zh-CN.md) 与 Codex 独立复核（`/home/dingjl/apertureforge/build/cx-8t8r-review-20261217-xgVKp4/review.zh-CN.md`，300s `BOARD PASS` / 1,800s `HOLD`），暂停 1,800 s 正式长测，保留 T510 `0xAF510008`（LPM）、KU5P `0xAF000016`、同步 XDMA `poll_mode=0`、NUMA 1 绑核与现有供电/风道不变，以 epoch `450` 为基线一次补齐四项热测前离线证据与方案；**本轮严格停在热测启动前，未执行 600s 热测与 1,800s 长测，待 Codex 复核及现场授权**（`OFFLINE PASS / SIM PASS / BOARD READ-ONLY VERIFIED / 600s THERMAL DIAG NOT RUN / 1800s FORMAL HOLD / DETECTOR NOT VERIFIED`）。
  - **Item 1（供电与光模块测温只读核查）**：
    - 原理图（`ANTSDR_T510_Public.pdf`）与 `T510_zynqmp_config.tcl` 确认 T510 **无板端 12 V 输入 V/I/W 遥测芯片**，整板输入功率维持 `UNMEASURED_EXTERNAL_METER`（写清缺失直流钳表/串联功率计、测点 `DC-042C-Z-2.0` 上游及待定结论）；
    - RTL/约束与管脚表确认冻结位流 `0xAF510008`（未接 `G12`/`F12`/`D9` PL I2C）与 `0xAF000016`（`qsfp_0_modsell=1'b1` 且未接 `D11`/`E10` I2C）**均无 QSFP28 I2C 主控**，ConnectX-5 不在直连光路，因此冻结位流下无法软件读取 DOM/DDM 温度与型号；600s 诊断改为开跑前实物标签登记拍照 + 外置热电偶/红外测温 + `qsfp_0_intl`；
    - 通过常驻 `TCP:127.0.0.1:3146` 完成只读空闲 SYSMON 实测（`xczu47dr_0`: `32.9 °C / 0.847 V`；`xcku5p_0`: `38.4 °C / 0.847 V`），并结合 Epoch 450 `VCCINT` 最低 `0.8242 V`（22 次 `<0.825 V`）与 SYSMON `±1%` / `±3 °C` 误差登记完整告警/停机/继续条件。
  - **Item 2（停机保护补齐与正式入口自测 `15/15 PASS`）**：
    - 量化 Epoch 450 实际监控周期 `4.4959..4.6303 s`（中位 `4.5692 s`，因 `2.0 s` 休眠叠加 `~2.57 s` `xsdb` 耗时）；在 [af_dma_supervisor.py](scripts/af_dma_supervisor.py) 与 [af_sync_multich.py](scripts/af_sync_multich.py) 补齐 `monitor_max_stale_s`（`formal_a3` 默认 `15.0 s`）、`monitor_timing`（含实际间隔、最大无有效读数间隔与 `fault_to_stop_confirmed_s`）、`0xAF510008` 缺 `0x58`/`0x5c` 与 LPM→DFE 退回及实时失锁校验，并注明 `0x5c bit[25]`（`0x020040ff` `sticky.gt_txbuf_err`）为基线常驻非致命位；
    - 新增 [test_a3_epoch450_guards.py](scripts/test_a3_epoch450_guards.py) 用 Epoch 450 真实读回夹具走正式 `run_sync_multich` 入口完成 **15/15 PASS**（正常回归 + 9 类采集中反例自动安全停机 + 4 类仅末次读回异常拒判整轮 + 停机未确认自动生成 `sync_diag_lock.json` 锁定重开；逐一核对 `CTRL` 空闲、`DAC_CTRL=0` 与子进程回收）；同步回归 `test_a3_rf_char_and_guards.py` `10/10 PASS`、`test_af_sync_multich.py` `72/72 PASS`、`node --test "tests/*.test.mjs"` `37/37 PASS`。
  - **Item 3（DMA 余量仿真 `21/21 SIM PASS` + 实板压力诊断方案）**：
    - 分离报告 Epoch 450 同步 `read()` 耗时（`max_read_dur_ms=4.457 ms`）、实际读间隔（`max_gap_ms=4.483 ms`，`user_gap_ms=0.026 ms`）与缓存占用（用户态 `ring_occ=16` / `ring_hwm=319`）；
    - 新增 [tb_af_bridge_phase_sweep.sv](sim/tb_af_bridge_phase_sweep.sv) 在 Vivado 2025.1 XSim 精确仿真 `0xAF000016`（`hybrid_4p5ms`）下 10 kHz × 8 帧突发相位与停顿扫描（`21/21` 场景 `clean_drain=1, trunc=0, perr=0`）：最坏相位（`p99`）空队列无损吸收上限 **`4.400 ms`**（峰值 `358` 帧），**首次丢帧点 `4.410 ms`**（`drop=2`）；纯零-`tready` `4.483 ms` 全 6 相位均丢 `2–3` 帧（说明 Epoch 450 未丢帧得益于已投递的 16 帧 C2H 描述符吸收了约 `200 µs` 窗口，实际余量仅 `~0.12..0.15 ms`）；若含 16 帧初始积压，`4.150 ms` 即丢 `2` 帧；全部越界场景恢复后均整帧排空无残帧；并起草独立受监督实板压力诊断方案（`NOT RUN`）待复核授权。
  - **Item 4（600s 有人值守热稳定诊断方案，`NOT RUN`）**：
    - 冻结执行包 `/home/dingjl/apertureforge/build/gem-thermal-600s-plan-20261217-01/{capture_600s_thermal_diag.sh,pre_run_checklist_and_manual_log.md}`（`epoch 460`、`600.0 s` 覆盖旧版 `526 s` 失锁点、`48,000,000` 帧、默认 `LIVE_THERMAL_DIAG_AUTHORIZED=0` 锁保护），写清值守人登记、软/硬两级停机、升温斜率与电压/光模块壳温退出条件、缺功率计可回答的问题与 30 分钟正式长测待办。
- **版本与改动**：分支 `codex/linux-migration-20261209`，即将提交并推送至 GitHub。本轮新增/修改：`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py`、`scripts/test_a3_epoch450_guards.py`、`sim/tb_af_bridge_phase_sweep.sv`、`reports/a-recovery-8t8r-pre-thermal-readiness-20261217.zh-CN.md`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **证据**：
  - 综合就绪报告：[8T8R 热测前就绪报告](reports/a-recovery-8t8r-pre-thermal-readiness-20261217.zh-CN.md)
  - Item 2 正式入口反例证据：`/home/dingjl/apertureforge/build/gem-guards-epoch450-20261217-01/{epoch450_guards_summary.json,source_snapshot.json,test_af_sync_multich_clean.log}`
  - Item 3 DMA 相位/余量仿真证据：`/home/dingjl/apertureforge/build/gem-bridge-margin-sweep-20261217-03/{xsim_phase_sweep.log,source_snapshot.json}`
  - Item 4 600s 诊断冻结方案包（`NOT RUN`）：`/home/dingjl/apertureforge/build/gem-thermal-600s-plan-20261217-01/{capture_600s_thermal_diag.sh,pre_run_checklist_and_manual_log.md}`
- **现场状态（重要透明披露）**：T510 `xczu47dr_0/SYSMON`（`32.9 °C / 0.847 V`）与 KU5P `xcku5p_0/SYSMON`（`38.4 °C / 0.847 V`）空闲在线，Ubuntu 81 `HOST_IDLE`（`xdma poll_mode=0`），无后台作业；但本轮只读检查中并行 JTAG 扫描曾导致 T510 `DAP` 报 `AXI AP transaction error (0x30000021)`，未经授权未复位 T510，开跑 600s 诊断前须经用户授权冷上电或执行 `t510_r4_8t8r_bringup.tcl` 恢复 DAP，并严格串行通过 `TCP:127.0.0.1:3146` 访问。
- **下一步**：交由 Codex 独立复核本报告与离线/仿真证据；复核通过且用户完成 DAP 复位授权、光模块实物标签拍照及外置测温就位后，再决定是否启动 600s 有人值守热稳定诊断（`epoch 460`），待 600s 诊断结果与外置功率计就绪后再评估正式 30 分钟长测。

## 历史交接（北京时间 2026-12-17 18:28 · AGY · 0xAF510008 LPM 正式 300s 33/33 BOARD PASS，留交 Codex 复核）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [两阶段任务书](docs/kids-continuous-milestones.zh-CN.md)，在完成三项前置签核/限窗复验/严化停机门槛与预检（`A3-300S` 退出 `0`）并获用户现场授权（T510 置于 81 服务器出风口加强散热）后，已完成 **一次正式 300 秒**物理 8T8R 实板验收；按约定本轮停在 300 秒结果，留交 Codex 复核后再安排 1,800 秒。
  - **已证实（`33/33 BOARD PASS`）**：`af-sync-8t8r-300s-20261217-01`（epoch `450`，T510 `0xAF510008` LPM + KU5P `0xAF000016` + 冻结主机 `agy-sync-host-20261217-03`，`xdma poll_mode=0`，NUMA 1 绑核）：
    - **全链路严格守恒**：实测 `299.999564 s`、`80,000.12 pps`（`612.79 MiB/s` = `642.56 MB/s`），**`24,000,000 == 24,000,000 == 24,000,000 == 24,000,000`**（T510 TX / KU5P UDP / 入桥 / 出桥 / 主机实收），`3,000,000` 个完整八路时刻（`0..2,999,999`），`0x50 = 0x802dc6bf`，`bridge_drop = 0`，`residual = 0`，`frames_bad = 0`，`seq_gaps = 0`，`fcs_udp_err = 0`；
    - **八路射频签名全通过**：`24,000,000 / 24,000,000`（`0` 失败，CH0..7 对应 slot `100..800`），300 s 起→末幅度漂移 `-0.02` 至 `-1.16 dB`（`0` 削顶）；
    - **双向零 RS-FEC 误码**：T510 RX `fec_corr=0 / fec_uncorr=0 / align_lost_cnt=0 / align_lost_max_us=0.0`（66 次实时采样恒 0，LPM `0x5c=0x020040ff`）；KU5P RX `fec_corr=0 / fec_uncorr=0 / locks=0xf00fffff`；
    - **起/中/末各 5 s 原始切片**：`start.bin` / `mid.bin` / `end.bin` 各 `400,000` 帧 / `3,212,800,000 B`（共 `9.0 GiB`，`slice_ring_drops=0`），`slices/SHA256SUMS` 全部校验通过；
    - **热电与停机恢复**：置于 81 出风口后 PL 结温 `33.58 → 66.40 °C`（后 45 s 仅升 `+0.47 °C`，远低于 `75.0 °C` 停机线）；PL `VCCINT` `0.8242–0.8475 V`（`22` 次 `<0.825 V` 轻微提示、`0` 次 `<0.820 V` 急停）；停机回读 `0x34=0x00000000`（DAC 归零）、`0x00=0x01c20080`、`post_doctor=HOST_IDLE`（`xdma refcnt=0`）。
  - **关键风险提示（1,800 s 前须 Codex 与用户共同决策）**：
    1. **主机 `xdma poll_mode=0` 核态尾延迟**：1,500,000 次读中 `99.961% < 0.25 ms`、`max_user_gap_ms = 0.130 ms`，但出现 1 次核态峰值 **`max_read_dur_ms = 4.457 ms`（`max_gap_ms = 4.483 ms`）**，已紧贴 KU5P `0xAF000016` 约 `4.49 ms` 缓冲上限（仅余 `~0.03 ms`）。正式 1,800 s（6 倍时长）前建议启用 `xdma poll_mode=1`（须 `sudo` 授权）或扩容 KU5P 桥接 FIFO；
    2. **外置整板输入功率未测**：本次无外部功率计（已标注 `UNMEASURED_EXTERNAL_METER`）；
    3. **目录复核透明披露**：`af-sync-8t8r-300s-20261217-01` 曾存当日 11:35 的旧 epoch `404` `run.log` 及 `sysmon_live.jsonl` 前缀行，已单独提取纯 epoch `450` 遥测至 `sysmon_live_epoch450.jsonl`（68 行）供 Codex 独立核对；`DETECTOR NOT VERIFIED`。
- **版本与改动**：分支 `codex/linux-migration-20261209`，即将提交并推送至 GitHub。本轮新增/更新：`reports/a-recovery-8t8r-0xaf510008-live-300s-20261217.zh-CN.md`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **证据**：
  - 300 s 正式验收报告：[0xAF510008 LPM 正式 300s 实板验收报告](reports/a-recovery-8t8r-0xaf510008-live-300s-20261217.zh-CN.md)
  - 300 s 原始产物：`/home/dingjl/apertureforge/build/af-sync-8t8r-300s-20261217-01/{af-sync-8t8r-300s-20261217-01_multich_summary.json,af-sync-8t8r-300s-20261217-01_rx.json,af-sync-8t8r-300s-20261217-01_reader.stderr.log,rf_slice_analysis.json,sysmon_live_epoch450.jsonl,slices/SHA256SUMS}`
  - 前置签核与预检：[0xAF510008 CDC 签核与 300s 预检报告](reports/a-recovery-8t8r-0xaf510008-preflight-300s-20261217.zh-CN.md)（`agy-8t8r-signoff-20261217-01`、`A3-300S` 退出 `0`）；四档 2 s 精确复验 `af-a3-rf-char-20261217-02` + `af-a3-rf-char-20261217-03-sparse`（`4/4 BOARD PASS`）
- **现场状态**：T510 运行 `0xAF510008`（idle、`DAC_CTRL=0`、LPM、停机回落中），KU5P `0xAF000016` 在线，Ubuntu 81 `HOST_IDLE`（`xdma refcnt=0`、`poll_mode=0`），无后台作业。
- **下一步**：交由 Codex 独立复核 `0xAF510008` CDC 签核、四档 2 s 复验与本次 300 s 原始证据；复核后与用户确认（1）`xdma poll_mode=1` 或 KU5P 缓冲扩容方案以消除 `4.457 ms` 核态尾延迟风险，（2）外置整板功率量测安排，再授权执行正式 1,800 s 窗口。

## 历史交接（北京时间 2026-12-17 17:45 · AGY · 0xAF510008 CDC 签核 + 四档射频精确复验 PASS + 300s 预检通过待现场授权）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [两阶段任务书](docs/kids-continuous-milestones.zh-CN.md) 一次补齐 `0xAF510008` CDC 签核与正式预检、四档射频限窗精确复验、严化 `VCCINT`/温度停机门槛与反例自测；**按“现场量测/值守/授权未就绪先停在预检”规则，当前停在正式 300 s 放行门禁前等待用户确认与授权**。
  - **Item 1（`OFFLINE PASS`）**：基于 `agy-t510-8t8r-cmac-diag-20261217-01/checkpoints/post_route.dcp` 完成全量 18 项 CDC 与 `ASYNC_REG` 实测（`/home/dingjl/apertureforge/build/agy-8t8r-signoff-20261217-01/audit.exit = 0`，`BLACK_BOXES=0`，`bus_skew` 18/18 `MET` 最小余量 `+1.217 ns`）：339-bit `status_data` `+9.155 ns`、15 条 `epoch` `CDC-10`（`r3_cfg_epoch_out` 零保护 LUT）全部命中 `4.0 ns`（`+2.556 ns`）且 16 对 `epoch_m1→epoch_sync` 全带 `ASYNC_REG`（`+2.415 ns`）、复位树 `FDRE_PER_N→rf_rst_m1` 命中 `False Path` 且 2 级 `ASYNC_REG`（`+2.775 ns`）、新增 `gt_eq_sys/tx`、`diag_rst`、`gt_rxbuf` 全通过；写出机器可读签核 `a3-short-signoff.json`（含位流、DCP、报告、冻结脚本与 `agy-sync-host-20261217-03` 二进制 SHA-256）。[agent-brief.mjs](scripts/agent-brief.mjs) 更新兼容 `0xAF510007` 并接受已签核 `0xAF510008`（`A3-60S` / `A3-300S`），实际构建目录双预检均退出 `0`，[agent-brief.test.mjs](tests/agent-brief.test.mjs) 补齐缺签核/错版本/哈希篡改拒绝反例（`37/37 PASS`）。
  - **Item 2（离线 `5/5 PASS` + 实板 `4/4 BOARD PASS`）**：修复 [af_sync_multich.py](scripts/af_sync_multich.py) 在非 `formal_a3` 时清空 `capture_last_sample_idx` 的缺陷（新增 `--enforce-source-window` / `require_source_window`），重构 [af_a3_rf_char.py](scripts/af_a3_rf_char.py) 为统一入口 `run_rf_char_suite()`。离线反例覆盖四档正常、缺窗/错读、超窗续发、KU5P 残余非零全部通过；实板 2 s 复验（`af-a3-rf-char-20261217-02` `dark_noise`/`single_tone`/`comb_1000` + `af-a3-rf-char-20261217-03-sparse` `sparse_multitone`，保留旧 `-01` `FAIL` 及 `e432` 预检拒跑）四档均精确收齐 `0–19,999` / **`160,000` 帧**，`T510 TX == KU5P 入 == KU5P 出 == 主机实收`，`0x50=0x80004e1f`，`drop=0`，`residual=0`，切片 SHA-256 与 `DAC=0` 停机回读全通过，千音梳命中 `7,494/8,000 (93.675%)`（506 未达标槽位保留）。
  - **Item 3（离线反例 `5/5 PASS`；现场量测待登记）**：`formal_a3` 默认硬停机门槛收紧至 **`PL VCCINT < 0.820 V`**（`< 0.825 V` 实时告警，兼顾 DS926 `0.825 V` 下限与 SYSMON `±1%` 误差）与 **`PL Tj > 75.0 °C`**（`≥ 70.0 °C` 实时告警），并增加 `rx_fec_uncorr > 0` 实时急停；保留现用电源与 `xdma poll_mode=0`。[test_a3_rf_char_and_guards.py](scripts/test_a3_rf_char_and_guards.py) 实证 `0.8181 V`、`76.76 °C`、缺 `SYSMON_V_RAW`、链路失锁、不可纠 FEC 均触发自动安全停机且回读 `DAC_CTRL=0`。整板 12 V 输入 V/I/W 仪表与风道/光模块散热状态待开跑前登记；**`DETECTOR NOT VERIFIED`**。
- **版本与改动**：分支 `codex/linux-migration-20261209`，即将提交并推送至 GitHub。本轮修改：`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`scripts/af_sync_multich.py`、`scripts/af_a3_rf_char.py`、`scripts/test_a3_rf_char_and_guards.py`、`reports/a-recovery-8t8r-0xaf510008-preflight-300s-20261217.zh-CN.md`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **证据**：
  - 本轮正式报告：[0xAF510008 CDC 签核、四档射频精确复验与 300s 预检报告](reports/a-recovery-8t8r-0xaf510008-preflight-300s-20261217.zh-CN.md)
  - 独立 CDC 审计与签核：`/home/dingjl/apertureforge/build/agy-8t8r-signoff-20261217-01/{review.zh-CN.md,audit.log,cdc_diff.txt,candidate-signoff.json,a3_60s_preflight_final.log,a3_300s_preflight_final.log}`；候选根 `/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01/a3-short-signoff.json`
  - 实板 4 档精确复验：`/home/dingjl/apertureforge/build/af-a3-rf-char-20261217-02/a3_rf_char_summary.json`、`af-a3-rf-char-20261217-03-sparse/a3_rf_char_summary.json`
  - 全量离线回归：`node --test "tests/*.test.mjs"` `37/37 PASS`；`test_a3_rf_char_and_guards.py` `10/10 PASS`（`agy-a3-rfchar-guards-offline-_ktbhyo1`）；`test_af_sync_multich.py` `72/72 PASS`（`af-sync-multich-offline-s_pxf9_z`）；`agent-brief.mjs --before A3-60S` & `A3-300S` 均退出 `0`
- **现场状态**：T510 运行 `0xAF510008` 空载冷态（`33.65 °C / 0.8472 V`、`DAC_CTRL=0`、LPM），KU5P `0xAF000016` 在线，Ubuntu 81 `HOST_IDLE`（`xdma refcnt = 0`、`poll_mode=0`），无后台作业。
- **下一步**：请用户确认（1）板端 12 V 输入 V/I/W 仪表与记录方式及风道/光模块散热状态，（2）是否明确授予本次正式 300 s 现场执行权（冻结脚本 `field/capture_300s.sh`，epoch `450`，`24,000,000` 帧，`--slice-sec 5`，`--min-vccint-v 0.820 --max-temp-c 75.0`）。

## 历史交接（北京时间 2026-12-17 16:45 · AGY · 0xAF510008 签核与 LPM 60s 33/33 PASS + 8 路 4 档射频表征完成）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [两阶段任务书](docs/kids-continuous-milestones.zh-CN.md) 完成 Stage A3 关键前置根因加固与射频实测，当前已具备进入正式 300 s / 1,800 s 长测授权评审的条件。
  - **已证实（`ROUTED PASS`）**：T510 `0xAF510008`（`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`，`build.exit=0`）完整收敛：`WNS=+0.004 ns / WHS=+0.010 ns / WPWS=+0.454 ns`（`0` 违例），`484,694` 全布通 `0` 路由错误，`drc.rpt` `0` Errors / `0` Critical Warnings，`760 BRAM36 (+0)`，`29.374 W`，全部新增诊断与控制 CDC 为 `CDC-3 Safe`；位流 `t510_board_r4_8t8r_top.bit` SHA-256 `c5ddbd8d054d0d38d2999a31987b44cca298f3fe0c36b4c18af0a30f622b069e`。
  - **已证实（`BOARD PASS` 33/33）**：T510 加载 `0xAF510008`（[t510_r4_8t8r_bringup.tcl](tcl/t510_r4_8t8r_bringup.tcl)）+ KU5P `0xAF000016` + 主机 `agy-sync-host-20261217-03` 完成 60 s 物理 8T8R DFE (`-07`) vs LPM (`-08`, epoch `411`) 对比实测；**LPM `-08` 一次 `33/33 BOARD PASS`**：`4,800,000/4,800,000` 帧四段严格守恒、`bridge_drop=0`、`residual=0`、**双向 0 RS-FEC 误码（T510 RX `0/0`、KU5P RX `0/0`、`align_lost_cnt=0`）**、PL 结温 `33.96 → 60.38 °C`（略低于 DFE `60.61 °C`）、`VCCINT` 最低 `0.8251 V`（守住 `0.825 V` 下限）、`max_read_dur_ms=2.998 ms`（`0` 次 `>=3.0 ms`）、1 s×3 切片 `SHA256SUMS` 校验通过。
  - **已证实（长测隐患修复）**：修复 `prepare_gt_eq` 重锁瞬态清零时序并增加 5 s 实时 `t510_rx_diag` 采集；定位 `-07` 赛后单次 `locks=0x3e00f00f` 为 Vivado VIO BSCAN 16-bit 滑移（`af_board_r5_array_tod.sv` 中 `bits[27:22]` 硬件恒为 `6'd0`），新增版本化 [ku5p_vio_helper.tcl](tcl/ku5p_vio_helper.tcl)（恒零位非零自动重试，不屏蔽真实失锁）并设为默认。
  - **已证实（Stage A3 8 路 4 档射频表征 `af-a3-rf-char-20261217-01`）**：在 `0xAF510008`（LPM）上以 [af_a3_rf_char.py](scripts/af_a3_rf_char.py) 完成 4 档各 2 s 物理回环表征（PL 峰值 `≤46.68 °C`、全 4 档双向 `0` FEC、`0` 削顶）：
    - `dark_noise`：8 路中位底噪 `595.6–622.2 LSB`（`1.39–1.55 LSB/√Hz`），`slot 756` (`2688 MHz = 7×384 MHz`) 见微小公用时钟杂散；
    - `single_tone`：`8/8 (100%)`，SNR 中位 `59.57 dB`，原始实测 SSB Welch NSD 中位 **`-112.11 dBc/Hz`**，最差串扰 `-42.65` 至 `-60.75 dB`；
    - `sparse_multitone`：`64/64 (100%)`，SNR 中位 `45.96 dB`，原始 SSB NSD 中位 **`-100.56 dBc/Hz`**；
    - `comb_1000`（8,000 路同步物理射频音，Schroeder 相位 crest `1.876`）：**`7,484/8,000 (93.55%)`** 命中 `≥12 dB`（CH0 `100.0%`、CH1 `99.9%`、CH7 `99.5%`、CH6 `99.3%`），SNR 中位 `25.17 dB`，原始 SSB NSD 中位 **`-79.52 dBc/Hz`**；定位 CH2/CH3/CH5 单音 `999-slot` 镜像为 TI-ADC `Fs/2` 交织镜像（宽带 1,000 音梳下 CH2 中位性能已与 CH0 一致）。
  - **未验证 / 待授权**：300 s 及 1,800 s 正式长测窗口（需用户明确授权，谨慎关注 T510 被动散热 100GbE 光模块与板载风扇热余量）、外置整板输入功率量测（或用户登记豁免）、可选主机 `xdma poll_mode=1`（需 `sudo` 授权）；**`DETECTOR NOT VERIFIED`**。
- **版本与改动**：分支 `codex/linux-migration-20261209`，即将提交并推送至 GitHub。本轮新增/修改：`tcl/t510_r4_8t8r_bringup.tcl`、`tcl/ku5p_vio_helper.tcl`、`scripts/af_sync_multich.py`、`scripts/af_a3_rf_char.py`、`reports/a-recovery-8t8r-0xaf510008-rfchar-20261217.zh-CN.md`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **证据**：
  - 正式综合报告：[0xAF510008 签核、DFE vs LPM 对比与 8 路 4 档射频表征报告](reports/a-recovery-8t8r-0xaf510008-rfchar-20261217.zh-CN.md)
  - 60 s LPM `33/33 BOARD PASS`：`/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-08`（epoch 411）；DFE 对照 `-06`/`-07` 均完整保留
  - 8 路 4 档 RF 表征：`/home/dingjl/apertureforge/build/af-a3-rf-char-20261217-01/a3_rf_char_summary.json`
  - 离线全量回归：`node --test "tests/*.test.mjs"` `36/36 PASS`；`python3 scripts/test_af_sync_multich.py` `72/72 PASS`（`/home/dingjl/apertureforge/build/af-sync-multich-offline-02vascpi`）；`node scripts/agent-brief.mjs` 退出 `0`
- **现场状态**：T510 当前运行 `0xAF510008`（idle、`DAC_CTRL=0`、LPM 模式、冷态 ~34 °C），KU5P `0xAF000016` 在线，Ubuntu 81 `xdma refcnt=0`（`HOST_IDLE`），无后台作业。
- **下一步**：请用户确认（1）是否授权执行 **300 s** 及 **1,800 s** 正式 8T8R 窗口（`0xAF510008` LPM + `--slice-sec 5`），（2）外置整板功率计实测安排，（3）是否需要 `sudo` 启用 `xdma poll_mode=1` 进一步消除 `2–3 ms` 核态滴答尾延迟。

## 历史交接（北京时间 2026-12-17 14:24 · AGY · 60s 33/33 PASS（含 9 GiB 原始切片+PL SYSMON）/ 0xAF510008 实现中）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [两阶段任务书](docs/kids-continuous-milestones.zh-CN.md) 推进 Stage A3 根因整改与余量加固。
  - **已证实（`BOARD PASS` 33/33）**：T510 冷复位后加载签核 `0xAF510007` + KU5P `0xAF000016` + 新冻结主机产物 [agy-sync-host-20261217-03](/home/dingjl/apertureforge/build/agy-sync-host-20261217-03/binary-sha256.txt)，完成 60 s 物理 8T8R 正式短测 `af-sync-8t8r-60s-20261217-04`（epoch `407`，NUMA 1 隔离、`--watchdog-thread --mlock --reader-cpu 24 --writer-cpu 26 --verifier-cpus 28,30 --slice-sec 5`）：
    - `4,800,000 / 4,800,000` 帧四段严格守恒，`bridge_drop = 0`，`bridge_inflight_residual = 0`，`seq_gaps = 0`，`fec_corr = 0`，`fec_uncorr = 0`，`fcs = 0`，`max_user_gap_ms = 0.100 ms`，`ru_nivcsw = 1`，`cpu_migrations = 0`，`99.93%`（`299,798/300,000`）读耗时 `< 0.25 ms`；
    - **A3 起/中/末 5 s 原始数据切片全量闭环**：`start.bin` / `mid.bin` / `end.bin` 各 3.0 GiB（各 `400,000` 帧，`slice_ring_drops = 0`）+ 硬件 `sha_ni` `SHA256SUMS`，`slices_verified = True`；
    - **关键新发现（安全/热电）**：捕获并修复了 JTAG 冷启动后 PS SYSMON（`0xFFA50800`）冻结在 `25.07 °C` 的隐患，改读 **PL SYSMON（`0xFFA50C00 / 0xFFA50C04`）** 后实测满载 60 s PL 结温 `35.32 → 61.50 °C`，且真实 PL `VCCINT` 由 `0.8476 V` 压降至 **`0.8245 V`**（紧贴 Xilinx `-3% / 0.825 V` 下限，停机即恢复 `0.8459 V`）；离线切片分析（[analyze_a3_raw_slices.py](scripts/analyze_a3_raw_slices.py)）显示 8 路单音幅度 `36.4 万–113.4 万`（中位底噪 `~600`，SNR `54–63 dB`，0 削顶），说明当前 DAC VOP `40.5 mA` 满格有下调降温空间，同时发现 **CH2** 镜像槽 `slot 699` 存在强镜像峰待查。
  - **进行中 / 未验证**：T510 `0xAF510008`（`AW=9` 4 帧缓冲 + `align_lost_max_cycles` + 全量 CMAC RX RS-FEC/4-lane 符号错/故障 CSR `0x54..0x60` + 运行时 DFE/LPM 控制 `0x64`）XSim `12/12 PASS`，Vivado 2025.1 构建 `/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`（`PID 2331758`，已绑 NUMA 0）已完成 Stage 1 综合（新增路径 0 Unsafe/0 Unknown CDC），正在 Stage 2 `place_design`。正式 1,800 s（须用户授权）、外置供电量测、8 路完整 RF 标定待推进；`DETECTOR NOT VERIFIED`。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 2849cad`，未提交/未推送。新增/更新文件含 `scripts/af_xdma_sync_read.c`、`scripts/af_a0_verify.c`、`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py`、`scripts/analyze_a3_raw_slices.py`、`rtl/t510_r4_icd_mux8.sv`、`rtl/t510_rfdc_r4_8t8r_engine.sv`、`rtl/t510_rfdc_r4_8t8r_engine_wrap.v`、`rtl/t510_board_r4_8t8r_top.sv`、`tcl/t510_r4_8t8r_build.tcl`、`constraints/t510_r4_8t8r_100g.xdc`、`sim/tb_t510_8t8r.sv`、`HANDOFF.zh-CN.md`、`AGENTS.md`、`docs/a-recovery.zh-CN.md`。
- **证据**：
  - 60 s 33/33 PASS 正式报告：[8T8R 60s 主机余量与原始切片闭环报告](reports/a-recovery-8t8r-live-60s-slices-20261217.zh-CN.md)；原始产物 `/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-04/{af-sync-8t8r-60s-20261217-04_multich_summary.json,af-sync-8t8r-60s-20261217-04_rx.json,af-sync-8t8r-60s-20261217-04_reader.stderr.log,sysmon_live.jsonl,slices/SHA256SUMS}`
  - 60 s 连续复测 `af-sync-8t8r-60s-20261217-05`（epoch `408`）：**`33/33 BOARD PASS`**，`4,800,000/4,800,000` 帧守恒、`bridge_drop=0`、**`max_gap_ms = 2.350 ms`（300,000 次读零次 `>= 3.0 ms`，`99.95% < 0.25 ms`）**、`max_user_gap_ms = 0.094 ms`、PL SYSMON `34.66 → 61.58 °C / 0.8243–0.8468 V`、1 s×3 切片 `SHA256SUMS` 齐全；对照证实 `bringup_t510.tcl` 写 `0x1C4` 未清 `XRFDC_DAC_VOP_CTRL_REG_UPDT_MASK`，8 路 DAC 实际一直工作在默认 ~20 mA（非 40.5 mA 满格）。
  - 前序 60 s 诊断失败记录（保留）：`/home/dingjl/apertureforge/build/af-sync-8t8r-60s-20261217-03`（含 `rf_slice_analysis.json`）
  - 主机冻结目录：`/home/dingjl/apertureforge/build/agy-sync-host-20261217-03`（`af_xdma_sync_read` `6f9bafc2...`，`af_a0_verify` `c3a87bfe...`）；D0 全套刷新 `PREFLIGHT_ONLY / blockers: []`；`test_af_sync_multich.py` `72/72 PASS`（`af-sync-multich-offline-8lkmzyjz`）
  - `0xAF510008` XSim 12/12 PASS：`/home/dingjl/apertureforge/build/agy-sim-t510-8t8r-20261217-04/xsim.log`；Vivado 2025.1 运行中：`/home/dingjl/apertureforge/build/agy-t510-8t8r-cmac-diag-20261217-01`（`PID 2331758`）
- **现场**：81 `boot_id = d7f12283-64c7-4f39-865c-cf180a600863`，`xdma refcnt = 0`（`HOST_IDLE`），KU5P `0xAF000016` 链路 UP，T510 `0xAF510007` 已安全停机降温（`DAC_CTRL=0`、`restart_inhibited=false`）。
- **同步与审阅**：已于 14:57 完成 GitHub 推送并经 81 `node scripts/agent-brief.mjs --verify-origin` 实时复核一致（`codex/linux-migration-20261209` 本地与远端均同步至 `cbb7586`）；随后追加 `-05` 实测留痕、`tcl/t510_r4_8t8r_bringup.tcl` 与 `--gt-rx-lpm` 选项（待 `0xAF510008` 验证后一并提交推送）。
- **下一步**：(1) 等 `agy-t510-8t8r-cmac-diag-20261217-01`（`0xAF510008`）完结并复核时序/CDC/DRC/功耗；(2) 上板 60 s 短测读取 T510 RX 4-lane RS-FEC 误码（对比 **DFE vs LPM** 功耗与误码）并实测 **DAC VOP 下调（如 40.5 → 20 mA）** 对 PL 温度、`VCCINT` 与 SNR 的改善；(3) 排查 CH2 `slot 699` 镜像与评估是否需给主机 `xdma` 启用 `poll_mode=1` 进一步压降 `3.96 ms` 内核单 jiffy 尾延迟；300 s 以上长测前向用户申请授权。

## 历史交接（北京时间 2026-12-17 12:44 · Gemini · 物理 8T8R 正式 1,800 秒中止分析 / 待排查散热与 100GbE 链路）

- **物理 8T8R 正式 1,800 秒中止（`FAIL`）**：`af-sync-8t8r-1800s-20261217-01`（epoch `405`，`--formal-a3`）在约 `526 s`（8.7 分钟）、`68–69.3 °C` 高温平台期触发 1 次 `cmac_rx_aligned` 短暂失锁并自恢复（`t510_latched_fault:0x0001000d:align_lost=True:dp_rst=False:new_cnt=1:first_sidx=5220951`），监督器自动安全停机。
- **精确对账**：T510 `r3_fifo_drops=288`（36 个 8 路时刻），与主机验包 `timestamp_jump prev=5220953 got=5220990`（跳过 `5220954..5220989` 共 36 个时刻）严格吻合；其余 `42,273,797` 帧在 T510/KU5P/主机间严格守恒（`bridge_drop=0`、FCS/UDP/FEC/seq_gap 全 0、射频签名 `42,273,797/0` 失败）。已安全停机（`DAC_CTRL=0x00000000`、`restart_inhibited=false`、`post_doctor_idle=true`）。报告见 [8T8R 实板 1,800 秒中止分析报告](reports/a-recovery-8t8r-live-1800s-abort-20261217.zh-CN.md)。
- **备注与下一步**：本次非主机丢包或 KU5P 桥接溢出，留待 Codex 复核。建议重点排查散热/风道、光模块与 100GbE 链路稳定性后，再以新 epoch 重跑正式 1,800 秒。本轮未提交或推送 Git。

## 历史交接（北京时间 2026-12-17 11:47 · Gemini · 物理 8T8R 正式 300 秒 PASS / 推进 1,800 秒）

- **物理 8T8R 正式 300 秒全项 PASS**：`af-sync-8t8r-300s-20261217-01`（epoch `404`，`--formal-a3`），`24,000,000 / 24,000,000` 帧、`3,000,000` 个完整 8 路时刻（`sample_idx 0..2,999,999`）、8 路射频签名 `24,000,000/24,000,000` 零失败、`bridge_drop=0`、`bridge_inflight_residual=0`、FCS/UDP/FEC/seq_gap 全 0、`32/32` 检查全过、SYSMON `36.07–68.0 °C / 0.8354–0.8472 V`、主机恢复 `post_doctor_idle=true`。报告见 [8T8R 实板 300 秒验收报告](reports/a-recovery-8t8r-live-300s-20261217.zh-CN.md)。
- 备注：末段温度在 `67–68 °C` 平台波动，停机回落至 `63.18 °C`；`elapsed_s = 301.49 s` 的 `monitor_cmd_failed:rc=-15` 为停机时主动终止后台轮询所致。
- 下一步：启动独立 8 路正式 1,800 秒窗口（`epoch 405`，`144,000,000` 帧 / `18,000,000` 时刻）。本轮未提交或推送 Git。

## 历史交接（北京时间 2026-12-17 11:26 · Gemini · 物理 8T8R 正式 60 秒 PASS / 推进 300 秒）

- 按用户授权完成 T510 `0xAF510007`（`cx-t510-8t8r-pfb-pipe-20261217-yOszTj`）临时加载与上电初始化（LMK PLL1/2=1、`RFCLK=384.002 MHz`、8 个 DAC/ADC tile state=15、`CMAC_STAT=0x07`），复核 KU5P `usr_access=0xaf000016` 未变。用户确认当前无板端外部供电量测，暂不使用。
- 完成 4 路短观（`af-sync-8t8r-ch4-obs-20261217-01`，epoch 401，400,000/400,000 帧）和 6 路短观（`af-sync-8t8r-ch6-obs-20261217-01`，epoch 402，600,000/600,000 帧），窗内均零误码零失锁，非 `--formal-a3` 短观未写 `0x50` 末样本停发导致停读后尾包丢弃。
- **物理 8T8R 正式 60 秒全项 PASS**：`af-sync-8t8r-60s-20261217-01`（epoch 403，冻结 `field/capture_60s.sh`），`4,800,000 / 4,800,000` 帧、`600,000` 个完整 8 路时刻（`sample_idx 0..599,999`）、8 路射频签名 `4,800,000/4,800,000` 零失败、`bridge_drop=0`、`bridge_inflight_residual=0`、FCS/UDP/FEC/seq_gap 全 0、32/32 检查全过、SYSMON `35.74–60.30 °C / 0.8360–0.8478 V`、主机恢复 `post_doctor_idle=true`。报告见 [8T8R 实板 60 秒验收报告](reports/a-recovery-8t8r-live-60s-20261217.zh-CN.md)。
- 下一步：按任务书启动独立 8 路正式 300 秒窗口（epoch 404，`24,000,000` 帧 / `3,000,000` 时刻），通过后推进 1,800 秒正式长跑。本轮未提交或推送 Git。

## 历史交接（北京时间 2026-12-17 10:57 · Codex · A3-60S 离线放行）

- 新 T510 `0xAF510007` 候选 `/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj` 已产出位流，建立与保持时序余量均 +0.006 ns，零违例。已完成最终 CDC 逐项复核和 DCP 约束验证，详见 [候选签核与现场清单](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- 候选根目录 `a3-short-signoff.json` 已生成。正式 `A3-60S` 预检退出 0。独立报告和预检原始记录在 `/home/dingjl/apertureforge/build/cx-8t8r-signoff-20261217-a3dLPK`。离线候选验证完成，现场 60 秒待跑。
- 现场先确认设备独占、八路对应回环与衰减、100GbE/RS-FEC、现用供电及输入功率测量、散热和现场停机人员。获授权后临时加载 T510 并复核现有 KU5P `0xAF000016`，按已冻结入口逐路启用并跑正式 60 秒。预期 4,800,000 帧、600,000 个完整八路时刻、八条射频签名、零窗内丢帧和停机后零残余。短测通过后跑独立 300 秒，再跑 1,800 秒。本轮未上板、未重启、未提交或推送。

## 历史交接（北京时间 2026-12-17 08:42 · Codex · 物理 8T8R 时序收尾）

- 接手 Gemini 08:31 交接。旧 `5Mi1Ay` 终态 setup −0.048 ns、hold +0.010 ns，门禁未出位流。重新提取全部 43 个失败端点，26 个在 CH1 PFB，16 个在 DAC 路径（14 个从 URAM 出发、2 个到 RFDC），1 个在 CH0 FFT。清单在 `cx-t510-8t8r-routeopt-20261217-pq61HK/reports/baseline_setup_violations.tsv`。对同一检查点另做定向优化，已报告 WNS 仍为 −0.048 ns，原构建保留。
- 已把四抽头求和拆成两拍，仅为八路工程启用，另将跨时钟的 RF 启用信号从发送端寄存器发出。PFB 算术、标记和持续吞吐通过 XSim 8178 拍比对，8T8R 复位／停流回归 11 步通过。已按读取范围修正逐路预热取证，16 字在模拟中重现缺故障寄存器，21 字可顺利遍历八路。 第一轮主机套件 72/72 通过，加入正确截取正则后的最终完整套件后台运行，核对构建目录内 host_final.exit 与 host_regression_final.log。六组 CDC 已与旧候选逐项比对，包括 256 个空闲配置路径、已有 DAC 握手，待新布线复核。
- 新 Vivado 2025.1 完整构建 `/home/dingjl/apertureforge/build/cx-t510-8t8r-pfb-pipe-20261217-yOszTj`（父 PID 2099766）。源快照 SHA-256 `ce0371842253eace61a4b2bad9876ecf2f45bd70884cf8ed46a662d94564f264`。开始于 08:41:18。按用户要求暂停轮询，收到消息再检查 `build.exit` 以及新时序、路由、CDC、DRC、无时钟和位流证据。先看 [本轮复核记录](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md#2026-12-17-codex-复核) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。当前停在离线，未上板、未提交或推送。

## 历史交接（北京时间 2026-12-17 08:31 · Gemini 交给 Codex · 物理 8T8R 短测候选终态）

- **状态：`OFFLINE ONLY / BOARD NOT RUN`**。正式候选 `0xAF510007` 完整实现 `/home/dingjl/apertureforge/build/cx-t510-8t8r-short-cdc-20261216-5Mi1Ay` 已于 `2026-12-17 00:07:54` 自然结束，因 Setup 差 **48 ps** 未收敛，工具按门禁跳过位流生成（`TIMING_STILL_NEGATIVE_SKIP_BITSTREAM`, `exit 2`）。未烧写、未操作板卡、未重启、未提交或推送 Git。
- **完整实现终态数据（`cx-t510-8t8r-short-cdc-20261216-5Mi1Ay/reports/`）**：
  - **时序**：`WNS = -0.048 ns`、`TNS = -1.160 ns`（失败端点 **43 / 1,055,721**）；`WHS = +0.010 ns`、`THS = 0.000 ns`（0 失败）；`WPWS = +0.454 ns`、`TPWS = 0.000 ns`（0 失败）。较旧 `-04`（`WNS = -1.631 ns`）大幅收敛。
  - **违例定位**：最差路径位于 **`RFDAC0_CLK`（384.025 MHz / 2.604 ns）域内**，`g_rf_ch[1].u_pfb/p_1_out__41/DSP_M_DATA_INST/CLK` → `g_rf_ch[1].u_pfb/g_xpose_bram[0].mem_reg_i_65__0_psdsp/D`，数据路径延迟 `2.575 ns`（**逻辑 2.293 ns / 89.05%**，连续 3 级 DSP48E2 级联 `p_1_out__41 → __42 → __43`；布线仅 `0.282 ns`）。全部 Inter-Clock 路径均为正（`clk_pl_0 → RFDAC0_CLK` `+1.076 ns`，`RFDAC0_CLK → clk_pl_0` `+0.328 ns`，`txoutclk_out[0] → RFDAC0_CLK` `+1.779 ns`）。
  - **布线 / DRC / CDC**：`480,711 / 480,711` 全部布通，**0 布线错误**。DRC 无 Error / Critical Warning（1,059 条 Warning：`DPOP-3` 787、`DPOP-4` 160、`DPIP-2` 110、`REQP-1852` 1、`RTSTAT-10` 1）。`cdc.rpt` 仍报告 6 组 Critical（含 `clk_pl_0 ↔ RFDAC0_CLK`、`txoutclk_out[0] ↔ RFDAC0_CLK`、`board_sys_clk → txoutclk_out[0]` 的 Unsafe 端点）。
- **两条增量实现终态**：`cx-t510-8t8r-short-cdc-incr-20261216-4ogIp2`（`2026-12-16 22:04:12`）与 `cx-t510-8t8r-short-msgdb-20261216-sOMEXI`（`2026-12-16 22:04:17`）均在 `incremental.tcl` 第 9 行 `read_checkpoint -incremental -directive TimingClosure $reference` 报 `Common 17-39` 失败退出。
- **下一步（交 Codex）**：排查全部 43 个违例端点是否均集中在 `u_pfb` 同类 DSP48E2 级联，并决定是直接基于 `5Mi1Ay` 追加 `phys_opt_design` / 更换实现策略吃掉最后 48 ps，还是在 PFB 级联输出插一级流水寄存器后重编；同时复核 `cdc.rpt` 的 6 组 Critical。仍保持离线，位流与实板短测待时序/CDC 收尾并获用户授权后执行。

## 历史交接（北京时间 2026-12-16 22:01 · Codex 交给 Gemini · 物理 8T8R 短测）

- 用户将本轮后续实施交给 Gemini。先读 [候选与现场清单](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)。工作区 `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`，分支 `codex/linux-migration-20261209`，HEAD `2849cad1`。本轮改动留在共享工作树。
- 正式候选 AXI `0xAF510007` 已完成 Vivado 2025.1 综合，标准实现 `cx-t510-8t8r-short-cdc-20261216-5Mi1Ay`（PID 1722755）在布局前功耗优化。两条同源增量 `cx-t510-8t8r-short-cdc-incr-20261216-4ogIp2`（PID 1723010）和 `cx-t510-8t8r-short-msgdb-20261216-sOMEXI`（PID 1736826）读参考 DCP 都已报 `Common 17-1999`，保留自然终态，优先看完整实现。第一版 `sXmiRb` 仅对照。Gemini 旧 `-04` 已终态 WNS −1.631 ns、WHS +0.010 ns，跳过位流。
- 正式窗口改为由 T510 在预设末样本停止发包。停机总时限覆盖各阶段，停流失败时仍尝试 DAC 归零并锁重开。独立复测确认无损、可证 32 帧通过，无依据 500 帧、错代次、残余不清、过期或重复快照均拒收。RTL 11 步、主机 72/72、Node 36/36、D0 19/19 和 CH4/CH8 回放通过。QSFP 侧带在正式候选综合报告里均归类 CDC-3，封存证据在 `cx-8t8r-latest-cdc-precheck-20261216-LjvoUa`。
- 下一步由 Gemini 收尾时序、CDC、DRC、路由与位流哈希，先确保 `A3-60S` 预检仍只报告尚未签核的实际缺项。候选外部目录已有 `field/bringup_t510.tcl` 和 `field/capture_60s.sh`。本轮到独立复核前保持离线，现场短测另需用户授权及输入功率记录。2026-12-17 由 Codex 独立复核后判断是否可上板。未重启、未操作板卡、未提交或推送。
## 历史交接（北京时间 2026-12-16 21:28 · Codex · 物理 8T8R 短测候选）

- 用户已交由 Codex 直接修改和复验。正式候选 `0xAF510007` 在 Vivado 2025.1 构建。完整实现 `/home/dingjl/apertureforge/build/cx-t510-8t8r-short-cdc-20261216-5Mi1Ay`（PID 1722755），增量 `/home/dingjl/apertureforge/build/cx-t510-8t8r-short-cdc-incr-20261216-4ogIp2`（PID 1723010，等候同源综合网表）。第一版综合已经验证 211 位状态总线和双向请求约束命中，但暴露了两个 QSFP 异步侧带直接入快照寄存器。正式候选加了两级同步；前一版完整和增量实现的结果只可作诊断。旧 `-02`、`-03` 时序失败。`-04` 自然结束，最终 WNS −1.631 ns、WHS +0.010 ns，工具拒绝生成位流。
- 源端限定正式发包窗口。主机检查源端设置及计数一致，要求两次不同 KU5P 观测窗证明排空。修复停机总时限，停流命令失败仍尝试把 DAC 归零并锁定重开。主机 72/72、Node 36/36、D0 和 RTL 11 步通过，独立离线复跑接受无损与可证 32 帧，拒收无法定位的 500 帧、观察超时和停机部分失败。
- [A 恢复清单](docs/a-recovery.zh-CN.md) 新增 `A3-60S` 路径，使用已存档的物理 8T8R 300 秒证据。当前预检返回缺候选签核。见[候选与现场清单](reports/a-recovery-8t8r-short-release-20261216.zh-CN.md)。本轮未操作实板、未重启、未提交或推送。

## 历史交接（北京时间 2026-12-16 20:24 · Codex · 8T8R 停机与排空门禁复核）

- 多路 67/67、Node 35/35 独立复跑。TX 位、两项停机独立回读、停后残余轮询的上一轮反例通过。新增实证为多步停机外层时限提前返回，以及排空总时限未约束实际读回。详见 [独立复验报告](reports/a-recovery-8t8r-60s-gate-review-20261216.zh-CN.md)。
- `-02` 终态 WNS −1.655 ns、WHS +0.010 ns，跳过位流。最差路径为首错索引跨到 AXI 域。 `-03` 在追加实现，`-04` 冻结 35 项吻合且仍在布线，终态报告/位流待核。
- 无新实板 8T8R 窗口。 [A 恢复清单](docs/a-recovery.zh-CN.md) 的 CH8 门禁仍列 CH2–CH7。现有构建继续运行，短测暂缓。

## 历史交接（北京时间 2026-12-16 20:15 · Gemini · 60 秒短测前离线四项收尾完成，待 Codex 复核）

- **严格离线状态（`OFFLINE ONLY / BOARD NOT RUN`）**：保留 `-02`（`PID 1311688`）、`-03`（`PID 1325579`）与 `-04`（`PID 1496525` / Vivado `PID 1496618`，`route_design` `Phase 5.1 Global Iteration 0` 运行中，已运行 ~95 分钟）继续运行；未烧写、未上板、未重启、未提交/推送 Git。
- **四项收尾修复落盘**：(1) `af_sync_multich.py`（`8561a862…`）按 RTL 校验停前 `CTRL[3]==1`、`CTRL[0]==1` 及通道掩码，拒绝 `CTRL=0x0001ff81`（TX=0, DAC=1）尾流归属；(2) 将 `CTRL` 停流与 `DAC_CTRL=0` 拆为独立 XSDB 调用并分别回读，任一失败仍尝试另一项并锁重开，`af_dma_supervisor.py`（`a45c5b7e…`）在 `validate_stop_readback` 校验 `error`/`stop_actions` 并区分正常停机主动取消的监控读与真实故障；(3) 新增停后 KU5P 守恒轮询（`drain_polls`、`drain_stabilized`），验证残余先存在后排空通过及超时未排空拒收。
- **全量离线回归通过**：`test_af_sync_multich.py`（`8f58e246…`）**`67/67 PASS`**（`af-sync-multich-offline-0t69cbiu`）、`test_dma_rx_offline.py` **`PASS`**、`node --test` **`35/35 PASS`**、`af.py dma-test/stop-test/guard-test` **`OFFLINE_PASS`**、`af.py status` **`PREFLIGHT_ONLY / HOST_IDLE`（`blockers: []`）**。
- **阻断短测缺项与清单**：`-04` 终态布线/时序/DRC/CDC/位流待签核、`CH2–CH7` 前置缺项待用户确认跳步与实板授权、Codex 待独立复核本轮代码与 `-04` 终态。详见 [60 秒短测前离线收尾清单](reports/a-recovery-8t8r-60s-preflight-checklist-20261216.zh-CN.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。

## 历史交接（北京时间 2026-12-16 20:02 · Codex · 60 秒短测候选独立复验，暂缓上板）

- 多路 62/62、Node 35/35、D0 DMA/stop/guard 通过。独立真监督路径确认停前读报错/超时和监控占通道时仍能停机，旧代次和无有效边界的 32/500 帧拒收。
- 独立追加两项实证。发送位为零且 DAC 播放位为一仍可放行尾流。首条 CTRL 写失败时后续 DAC 归零未尝试，已锁重开。并保留实际排空取证要求，见 [独立复验报告](reports/a-recovery-8t8r-60s-independent-20261216.zh-CN.md)。
- `-04` 35 项冻结一致，布局完成，Stage 3 尚在运行。终态待核。 [A 恢复清单](docs/a-recovery.zh-CN.md) 的 CH8 现场门禁仍列 CH2–CH7。保持离线。

## 历史交接（北京时间 2026-12-16 19:56 · Gemini · 60 秒短测前离线收尾与可执行清单完成，待 Codex 复核）

- **严格离线状态（`OFFLINE ONLY / BOARD NOT RUN`）**：保留 `-02`（`PID 1311688`）、`-03`（`PID 1325579`）与 `-04`（`PID 1496525` / Vivado `PID 1496618`，`place_design` 已完成 0 Critical Warnings / 0 Errors，当前 `phys_opt_design` 运行中）继续运行；未烧写、未上板、未重启、未提交/推送 Git。
- **三项关键修复落盘**：(1) `af_sync_diag.py`（`107aa40e…`）与 `af_dma_supervisor.py`（`d6e991d1…`）对 `monitor_poll` 启用 `track_active=True`，停机前强制收回 JTAG 控制会话并回收监控线程，且 `af_sync_multich.py`（`233ae7fb…`）将 `pre_stop_read` 与 `safe_stop` 解耦，停前读报错或超时仍执行 `mwr CTRL` 与 `mwr DAC_CTRL=0`；(2) `pre_stop_regs` 校验同 `epoch` 与运行态，错 `epoch` 拒收尾流，零尾流缺边界路径显式记录全链路守恒证据；(3) `stop_drain_verified` 延后至 `ku5p_after` 之后并要求 `bridge_inflight_residual == 0`。
- **全量离线回归通过**：`test_af_sync_multich.py`（`faaa9a9c…`）**`62/62 PASS`**（`af-sync-multich-offline-50on_vga`，覆盖无损 400、可证 32 尾流、去边界 32、无边界 500、错 `epoch`、停前 `mrd` 错/超时、停机失败锁定、监控占 JTAG 回收与零尾流守恒）；`test_dma_rx_offline.py` **`PASS`**、`node --test` **`35/35 PASS`**、`af.py dma-test/stop-test/guard-test` **`OFFLINE_PASS`**、`af.py status` **`PREFLIGHT_ONLY / HOST_IDLE`**。
- **阻塞短测缺项与清单**：`-04` 终态布线/时序/DRC/CDC/位流待签核、`CH2–CH7` 前置缺项待用户确认跳步与实板授权、Codex 待独立复核本轮代码与 `-04` 终态。详见 [60 秒短测前离线收尾清单](reports/a-recovery-8t8r-60s-preflight-checklist-20261216.zh-CN.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。

## 历史交接（北京时间 2026-12-16 19:31 · Codex · 8T8R 停流独立复验，短测暂缓）

- 同一正式入口独立复跑无损 400 帧和有边界的 32 帧尾流均通过，无边界 500 帧按预期拒收。多路 56/56、Node 35/35，主机 `HOST_IDLE`。
- 额外反例用 Tcl 实际执行停机指令。停前 `mrd` 报错造成停流和 DAC 归零均未执行，虽然重开已锁定。停前读回换成上一 epoch，仍可误判为分窗已验证。先将取证与安全停机解耦、校验同 epoch、确认实际排空。
- `-04` 顶层综合完成，35 项冻结输入匹配，仍在布局。最终布线、时序、CDC、DRC、位流待签核。保留构建正常运行。保持离线，按 [独立复验报告](reports/a-recovery-8t8r-stop-drain-independent-20261216.zh-CN.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md) 复核后再安排 60 秒。

## 历史交接（北京时间 2026-12-16 19:15 · Gemini · 8T8R 停流与排空闭环离线完成，待 Codex 独立复核）

- **严格离线状态（`OFFLINE ONLY / BOARD NOT RUN`）**：保留 `-02`（`PID 1311688`）、`-03`（`PID 1325579`）与 `-04`（`PID 1496525`，`impl_1` `place_design` 运行中，已运行 ~38 分钟）继续运行，保留历史 `300 s` 实板基线与两次失败窗口证据；未烧写、未上板、未提交/推送 Git。
- **停流与排空闭环（`scripts/af_sync_multich.py` `8ee03a81…`）**：在写 `CTRL` 停流前通过 XSDB 采集 `PRE_STOP_REGS`（同 `epoch` `pre_stop_t510_tx_packets`），停源后采集 `POST_STOP_REGS`，将原始读数与采样边界写入 `reconciliation_evidence["science_window_cutoff"]`；`stop_source_confirmed` 与 `stop_drain_verified` 分离判定，`stop_elapsed_s` 仅作诊断，缺边界或排空未确认一律拒收。
- **同一正式入口三例与全量回归通过**：`scripts/test_af_sync_multich.py`（`9429375a…`）**`56/56 PASS`**（`af-sync-multich-offline-es5hjv2b`），含 Case 54 无损 400 帧 `PASS`、Case 55a 32 帧可证尾流 `PASS`、Case 55b 去掉边界重跑 `FAIL`、Case 56 500 帧无边界 `FAIL` 及缺计数/监控超时/停机超时/禁止重开回归；`test_dma_rx_offline.py` **`OFFLINE_PASS`**、`node --test` **`35/35 PASS`**、`af.py status` **`HOST_IDLE`**。
- **60 秒实板短测准备就绪（待 Codex 复核三例与 `-04` 终态后执行）**：目标 **`4,800,000` 帧 / `600,000` 个完整八路时刻**、8 路唯一有效射频签名、停流双阶段对账及异常停机锁定判据。详见 [停流与排空闭环离线交接报告](reports/a-recovery-8t8r-stop-drain-closure-20261216.zh-CN.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。

## 历史交接（北京时间 2026-12-16 18:50 · Codex · 8T8R 第三轮独立复验，短测暂缓）

- `-04` 35 项冻结输入与工作树匹配，主机入口哈希 `67d96fb7…` 与交接一致。Vivado 2025.1 的 CMAC OOC 已完成，顶层综合运行中，终态时序/布线/CDC/DRC/位流待签核。保留旧构建运行。
- 同代次复位、无边界 500 帧尾流误判、监控缺计数三个原反例均通过独立复跑。XSim 10 步、多路 52/52、Node 35/35 与 D0 离线回归通过。
- 真实采集入口还没有采集停流分窗计数。独立真监督路径的无损正例通过，32 帧已知模拟尾流因入口缺边界而被拒收。先补真实入口的可核实分窗或零尾流停源/排空闭环，再核对 `-04` 终态。详见 [独立复验报告](reports/a-recovery-8t8r-long-run-retest-r3-20261216.zh-CN.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。短测暂缓，保持离线。

## 历史交接（北京时间 2026-12-16 18:40 · Gemini · 8T8R 长窗恢复第三轮离线修复完成，-04 冻结构建运行中，待 Codex 独立复核）

- **严格离线状态（`BOARD NOT RUN`）**：保留 `-02`（`PID 1311688`）、`-03`（`PID 1325579`）运行不动，保留历史 `300 s` 实板基线与两次失败窗口证据，未烧写板卡、未上板、未提交/推送 Git。
- **三项离线修复与自测全通过**：
  1. **同代次复位**（`rtl/t510_r4_icd_mux8.sv` `4640679c…`、`rtl/t510_board_r4_8t8r_top.sv` `bcbaa7b7…`）：`dp_reset` 不再强迫 `epoch_sync <= 16'd1` 或伪造 `rf_rst_tx`；`killed_epoch`/`fault_first_sidx`/`fault_sidx_valid` 跨多拍复位与同代次 DSP 复位保留。`sim/tb_t510_8t8r.sv`（`ab76ed43…`）XSim `STEP 1–10` **`T510_8T8R_SIM_PASS (0 errors)`**（覆盖 1 拍、24 拍 `epoch=1` 注入、包中复位、`0x48`/`0x4C` 回读与 `epoch=57/59` 清零起流）。
  2. **正式对账**（`scripts/af_sync_multich.py` `67d96fb7…`）：移除 `+ 25000` 与纯停机耗时尾流放行；仅在有实测 `pre_stop_t510_tx_packets == frames_good` 分窗边界时允许将 `t510_tx_delta - pre_stop_t510_tx_packets` 归为尾流，并分栏记录 `science_window_cutoff`/`stop_source_evidence`/`drain_evidence`/`residual_evidence`。
  3. **监控缺计数**（`scripts/af_sync_multich.py`）：`0x20`/`0x24`/`0x2C` 任一缺失或无效时，在 `sysmon_live.jsonl` 标记 `missing_source_counters` + `source_counters_valid: false`、保留 `raw_stdout`/`raw_stderr` 并拒收该窗（保留 `ku5p_granularity: "end_of_run"`）。`scripts/test_af_sync_multich.py`（`9f13828a…`）**`52/52 PASS`**（`af-sync-multich-offline-v847xhq6`），含 Codex 500 帧反例拒收、分窗尾流正例、XSDB 缺计数反例及真实监督器正常/监控超时/停机超时回归；`test_dma_rx_offline.py` **`OFFLINE_PASS`**、`node --test` **`35/35 PASS`**、`af.py status` **`HOST_IDLE`**。
- **新冻结构建**：`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-04`（`PID 1496525`）已按当前源码冻结并启动 Vivado 2025.1 全流程，终态时序/布线/DRC/CDC/位流待构建完成后核对；下一步由 Codex 独立复核后再决定是否进入 60 秒实板短测，沿用 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [第三轮离线交接报告](reports/a-recovery-8t8r-long-run-recovery-20261216-r3.zh-CN.md)。

## 历史交接（北京时间 2026-12-16 18:06 · Codex · 8T8R 独立复验，短测暂缓）

- `-03` 的 35 项冻结输入一致，Vivado 2025.1 已综合，仍在实现。旧版 `-02` 也仍在运行。无最终时序、布线和位流可签。保留两次构建运行。
- XSim STEP 1–9、多路 48/48、Node 35/35 和 D0 离线复跑通过。按板顶层接线的独立仿真仍可让 epoch 55 经数据通路复位和同代次 DSP 复位后从零发包，同时首错索引有效位会在多拍复位中清掉。
- 正式对账仍可仅凭 20 ms 停机耗时放过 500 帧无法定位的桥丢失。监控的超时停机、归零、回收和失败锁定通过端到端离线复测；监控少读三个源计数时仍写正常。主机入口以实际 SHA-256 `adb445d1…` 为准。
- Gemini 继续在原离线工作包完成三项修复，照 [独立复验报告](reports/a-recovery-8t8r-long-run-retest-20261216.zh-CN.md) 补反例与候选签核。继续沿用 [A 恢复清单](docs/a-recovery.zh-CN.md)，短测暂缓，保留历史 300 秒实板基线。

## 历史交接（北京时间 2026-12-16 17:58 · Gemini · 8T8R 长窗恢复第二轮离线修复完成，待 Codex 独立复验）

- **严格离线状态（`BOARD NOT RUN`）**：保留 `-02`（`PID 1311688`，布局中）、已通过 `300 s` 基线及两次失败窗口原样不动，未烧写板卡或重跑实板，未提交/推送 Git。
- **三项修复与自测全通过**：
  1. **`dp_reset` 终结当前代次**：`rtl/t510_r4_icd_mux8.sv`（`40482306`）在 `tx_rst` 时锁存 `epoch_killed_by_rst` 并强制 `eff_enable=0`，禁止同代次恢复发包或拼包，仅软件新 `cfg_epoch` + `rf_rst` 解锁；`sim/tb_t510_8t8r.sv` `STEP 9` XSim **`T510_8T8R_SIM_PASS (0 errors)`**。
  2. **正式 A3 对账与排空/边界门禁**：`scripts/af_sync_multich.py`（`ef16dd16`）拒收仅含 `check()` 的旧解析器，强制执行仓库 `ku5p_vio_check.validate_post_run_counters`，收紧 `stop_drain_ok` 与 `auto_tail_drops` 杜绝缺边界/缺 `stop_elapsed_s` 放行 500 帧桥丢包，提前停机区分 `uncovered_duration_s` 与 `in_window_missing_frames`。
  3. **故障寄存器与监控可用性**：停机回读扩展至 `mrd ... 20` 覆盖 `0x48`/`0x4C`；`0xAF510006` 锁存故障、缺失 SYSMON/故障寄存器、不可写 `sysmon_live.jsonl` 均拒收（保留 KU5P FEC 仅收尾粒度说明）。`test_af_sync_multich.py` **`48/48 PASS`**（`af-sync-multich-offline-3ev30mv3`），`test_dma_rx_offline.py` **`OFFLINE_PASS`**，`node --test` **`35/35 PASS`**，`af.py status` **`HOST_IDLE`**。
- **新冻结构建**：`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-03`（`PID 1325579`）已完成 `post_synth.dcp` 并进入 `impl_1`，终态报告/偏斜/CDC-1 明细待落盘后核对。详见 [第二轮离线修复交接报告](reports/a-recovery-8t8r-long-run-recovery-20261216.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。

## 历史交接（北京时间 2026-12-16 17:29 · Codex · 8T8R 长窗独立复核，暂缓上板）

- 新候选 `0xAF510006` 的 XSim 8 步、离线多路 38/38、项目 35/35 独立复跑通过。D0 刷新后预检无阻塞，81 主机空闲。冻结构建 `af-t510-r4-8t8r-20261216-02` 继续运行，35 项输入哈希已核。
- 新反例确认，CMAC 数据通路复位仍可在同一 epoch 回零。正式入口仍可放过只解析计数的旧检查器、缺窗口边界的尾流，以及已锁存的链路故障。详见 [独立复核与复验条件](reports/a-recovery-8t8r-long-run-independent-20261216.zh-CN.md) 及 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- Gemini 延续原工作包修复并自测，Codex 独立复跑。保持离线，实板 300 秒通过对照与历史失败记录保留。

## 历史交接（北京时间 2026-12-16 17:25 · Gemini · 8T8R 长窗恢复三项离线修复与冻结构建启动，待构建收尾与 Codex 复核）

- **严格离线状态（`BOARD NOT RUN`）**：保留已通过 300s 基线（`af-sync-8t8r-300s-formal-20261216-01`）与两次失败窗口（`60s #1`、`1,800s @ 950.47s`）不改动，未烧写板卡或重跑实板长窗，未 commit/push。
- **三项离线修复完成并自测通过**：
  1. **T510 采样时基与 CDC-1（`0xAF510006`）**：`rtl/t510_r4_icd_mux8.sv`、`rtl/t510_rfdc_r4_8t8r_engine.sv`、`rtl/t510_board_r4_8t8r_top.sv` 解耦 `tx_en_sync` 与 `stat_rx_aligned_r`，失锁期间保持同代次 `sample_idx` 连续推进、FIFO 溢出留缺口并保护半包；新增 DAC URAM CDC-1 迟到应答隔离保护与 `0x48`/`0x4C` 失对齐/复位故障寄存器。`sim/tb_t510_8t8r.sv` XSim **`T510_8T8R_SIM_PASS (0 errors)`**。
  2. **自落盘监控**：`scripts/af_sync_multich.py` 实时写入 `<out_dir>/sysmon_live.jsonl`（含运行号、代次、单调时间、温度/电压、对齐/复位状态、T510 链路计数及 `ku5p_granularity: "end_of_run"`），监控失败/超时/异常记录原文。
  3. **收紧正式 A3 入口**：修复 CLI `--rf-loopback-comb` 漏传；`--formal-a3` 强制 8 路/8 bank/8 签名/完整窗参、禁止旧解析器与 XDMA 计数回退绕过；`scripts/ku5p_vio_check.py` 按 `{r5_active_rf_mask[15:0], r5_bad_frames[15:0]}` 强制 `bad_frames == 0` 与 `0x00FF` 掩码；修复提前停机负尾丢并输出 `uncovered_duration_s` 与 `reconciliation_evidence`。`test_af_sync_multich.py` **`38/38 PASS`**（`af-sync-multich-offline-u9bmdspv`），`node --test` **`35/35 PASS`**。
- **Vivado 2025.1 冻结构建**：`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-02` 已启动全流程构建（`PID 1311688`，Stage 1b `synth_1` 运行中，预计 ~2 小时产出 `.bit` 与全套报告）。详见 [长窗恢复离线交接报告](reports/a-recovery-8t8r-long-run-recovery-20261216.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。

## 历史交接（北京时间 2026-12-16 16:56 · Codex · 物理 8T8R 长窗恢复分工）

- 物理 8T8R 已通过 300 秒、24,000,000 帧。epoch 55 的 1,800 秒试跑在约 923 秒发生同代次采样编号回零，监控报错后停机，实收 950.47 秒。RTL 复现发包使能短暂拉低可触发回零。FEC 事件确切时刻、物理原因及监控冲突原件仍待补齐。
- 按 [物理 8T8R 长窗恢复工作包](docs/a3-8t8r-long-run-recovery.zh-CN.md) 并行。Gemini 实现 RTL、监控、正式计数对账和自测。Codex 已在外部目录 `cx-a3-release-review-20261216-qAaeY8` 校验现有通过/失败基线，接下来独立复核冻结候选与 D0 预检。新增反例发现 KU5P 坏帧非零仍可通过对账，尾流额度缺窗口证据时也可通过。
- 任务书的 1,800 秒、八路射频和整板输入功率验收仍待完成。既有阶梯与证据见 [A 恢复清单](docs/a-recovery.zh-CN.md)。本轮推进离线候选，现场由用户安排。

## 历史交接（北京时间 2026-12-16 16:45 · Gemini · 8T8R 实板 10s/60s/300s 全绿 PASS，1,800s 950s 停机并定位 100G 瞬断清零 sample_idx 根因，待 Codex 审阅）

- **实板联调（`0xAF510005` + `0xAF000016` + 同步读候选 E，双 `5 dB` 串联 `10 dB` 衰减，无外置整板功率表）**：
  - 修复 `scripts/af_sync_multich.py` `run_sync_multich()` 内 `physical_dac_banks`/`rf_loopback_comb` 透传缺失（`test_af_sync_multich.py` **`30/30 PASS`**）。
  - 完成 T510 烧写与 8 Tile RFDC/LMK 启动后，**10s**（`af-sync-8t8r-10s-formal-20261216-05`、`800,000` 帧）、**60s #2**（`af-sync-8t8r-60s-formal-20261216-02`、`4,800,000` 帧）及 **300s**（`af-sync-8t8r-300s-formal-20261216-01`、`24,000,000` 帧、`SYSMON 41.46–71.43 °C`）均获 Formal-A3 全绿 **`PASS`**（`frames_bad=0`、`seq_gaps_b0=0`、`8/8` 路 RF 签名 0 失败、KU5P 守恒 `diff=0`、`fec_uncorr=0`）。此前 **60s #1**（`af-sync-8t8r-60s-formal-20261216-01`）仅因 `fec_uncorr=3` 判 `FAIL`。
  - **1,800s 试跑与根因定位**（`af-sync-8t8r-1800s-formal-20261216-01`，`epoch=55`）：跑至 **`950.47 s`**（`76,037,456` 帧、`frames_bad=0`、`seq_gaps_b0=0`、`8/8` RF 签名 `9,504,682` 帧/路 0 失败）。219 点 SYSMON 显示 `450 s` 后稳定在 **`71.2–72.6 °C`（峰值 `73.72 °C`）**。于 `frame=73,860,384`（`~923.25 s`）因 `fec_uncorr=3` 伴随 `rx_aligned` 瞬断，触发 `t510_board_r4_8t8r_top.sv:507` 与 `t510_r4_icd_mux8.sv:141` 将 `ch_frame_idx` 清零跳回 `0`；于 `950.47 s` 因另开 `xsdb` 查温与 `monitor_poll` JTAG 冲突触发安全停机（`DAC_CTRL` 归零、`restart_inhibited=false`）。详见 [实板联调报告](reports/a-recovery-8t8r-live-bringup-20261216.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- **待 Codex 审阅与下一步**：审阅本轮实板证据与 `100G` 瞬断清零 `sample_idx` / `fec_uncorr=3` 根因；现场确认 100G QSFP28 插接与风冷，并评估将热保护阈值收紧至 `78–80 °C` + `sysmon_live.jsonl` 实时落盘后再行长窗验收。

## 历史交接（北京时间 2026-12-16 13:15 · Gemini · 8T8R `.bit` 正裕量签核与三项离线入口/门禁 30/30 PASS，停在离线交接处）

- **离线三项全部补齐并通过（固定 KU5P `0xAF000016` + 同步读候选 E，`BOARD NOT RUN`）**：
  1. **八路 DAC 装载/起播/回读/停机归零**：`scripts/af_sync_multich.py`（`f2581cc2`）支持 `0xAF510005` + `CAP_INFO=0x08080001`、`DAC_BANK`（`0x38`）写入回读与 `DAC_CTRL`（`0x34`）逐路使能/共同起播/限时归零，保留 `0xAF510004` 2T8R 回归。
  2. **正式 A3 完整八路射频签名**：`scripts/af_a0_verify.c`（`180af231` → `af_a0_verify` `09dddeb3`）与 `af_sync_multich.py --formal-a3` 强制校验 `RF0–RF7` 各自签名、检查帧数、起止 `sample_idx`、时长与速率；复现仅 RF0 签名（`formal_a3_incomplete_rf_signatures`）与含糊/重复 slot（`formal_a3_ambiguous_or_duplicate_slot`）反例。
  3. **同窗计数对账**：`scripts/ku5p_vio_check.py`（`2cb155fd`）+ `af_sync_multich.py` 强制同窗核对 T510/KU5P/XDMA/主机守恒与零错误，复现 `4800/4600/4500/50/4000` 拒绝通过及缺边界字段/非零错误/无法解释残余反例。
- **回归结果**：`test_af_sync_multich.py` **`30/30 PASS`**（`/home/dingjl/apertureforge/build/af-sync-multich-offline-qncgsr48`）、`test_dma_rx_offline.py` **`PASS`**、`node --test` **`35/35 PASS`**、`af.py status` = `HOST_IDLE`（`refcnt=0`）。详见 [离线交接报告](reports/a-recovery-8t8r-offline-handoff-20261216.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- **构建 `af-t510-r4-8t8r-20261216-01` 终态（`14:20:40` 完结，总耗时 `~120 min`）**：已修 `pblock_rf_bufgce` 至 `CLOCKREGION_X4Y3`（`IS_SOFT false`）并启用 `-directive Explore`（`xdc` `06fd6318`, `tcl` `3d8456d5`）。`timing.rpt` **`WNS=+0.011 ns / TNS=0.000 ns`**、**`WHS=+0.010 ns / THS=0.000 ns`**、**`WPWS=+0.448 ns`**（0 违例端点），`route_status.rpt` `483,811/483,811` 全布通 `0` 错误，DRC `0` 错误，`power.rpt` `21.344 W`（`45.6 °C`），URAM `40%`、BRAM `70.37%`。产出 `t510_board_r4_8t8r_top.bit`（SHA-256 `ea7761e242444b045cf019ec98e67d03813aabae77e77a91b09c6d635e3d403a`）与 `post_route.dcp`（`d6de881b6c41e84cb878bd79f64bd7fced4f7d1bf03161df69e5c809f0500352`；`write_hw_platform` 因 `.bit` 路径在根目录未出 `.xsa`，不影响 `.bit`）。
- **待实测项**：现场授权后烧写 `0xAF510005` + `0xAF000016`（用户已将 8 路回环改接为两个 `5 dB` 串联共 `10 dB` 衰减），逐路 1→8 并发与 `1,800 s`（`144,000,000` 帧）正式验收（当前无外置整板功率表）。

## 历史交接（北京时间 2026-12-16 12:51 · Codex · 核对 8T8R 构建，并行补现场入口）

- 本轮只做离线工作。保持 `af-t510-r4-8t8r-20261216-01` 按原流程继续，已进入布局阶段，终态以原始报告为准。首轮 `af-t510-r4-8t8r-20261215-03` 布线完成但 WNS −0.233 ns，未出位流。按 [独立复核与验收要求](reports/a-recovery-8t8r-entry-review-20261216.zh-CN.md) 核对最终时序、布线、DRC、CDC 和固件身份。
- Gemini 在构建期间补新 T510 的八路 DAC 波形装载、逐路启动、读回和有界停机，使用模拟的 `0xAF510005` 与真实寄存器语义验证。正式 A3 必须覆盖八路射频签名并执行同窗计数对账。已复现旧程序拒绝新固件、单路签名通过和计数不守恒仍放行。保留 2T8R 既有回归。接收基线和既有门禁见 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- 本轮结束时汇总构建终态、模拟正反例、产物哈希和待实测项。物理 8T8R 上板、接线与正式 1,800 秒窗口留待用户后续指令。

## 历史交接（北京时间 2026-12-16 09:45 · Gemini · A1 8T8R 布局中检与 A3 离线复测通过，Stage 3 布线与出位流运行中）

- **A1 物理 8T8R（`SIM_PASS` + `OOC_SYNTH_PASS` + `TOP_SYNTH_PASS`）**：核对 T510 Rev 1.0 第 8 页全部 8 组 DAC/ADC 连接器（`XS13–XS20 ↔ XS5–XS12`）、Tile/Slice 与时钟；选用 8 路独立 `64 KB` `xpm_memory_tdpram (ultra)`（`32/80 URAM = 40%`，DAC 占 `0` BRAM，使全片 BRAM 由旧 2T8R 的 `76.30%` 降至 **`70.37%`**）。`sim/tb_t510_8t8r.sv` XSim `0` 错误通过；冻结构建 `af-t510-r4-8t8r-20261215-03` Stage 1 综合完成（顶层 `8m 07s`，对照旧基线 `8m 05s`）并在中检处提前修复 2 条 `u_rd_wait_rf_reg` CDC 约束。Stage 2 布局中检已完成（`opt 4m43s + power_opt 7m50s + place 28m29s`，拥塞 0 个超 Level 5、跨时钟 CDC 全部 MET，`RFDAC0_CLK` 布局估算 `WNS=-0.750 ns` 为 0 逻辑级数走线；已修 TCL 状态判断并从 `post_place.dcp` 续跑 Stage 3 布线与出 `.bit`，PID `981907` 在跑）。
- **A3 正式验收入口（`OFFLINE_PASS`）**：固定 KU5P `0xAF000016` + 同步读候选 E；新增受版本管理的 `scripts/ku5p_vio_check.py`，收紧 `scripts/af_a0_verify.c`、`scripts/af_dma_supervisor.py`、`scripts/af_sync_multich.py`（补齐源端起止 `sample_idx`、独立单调时长/速率、每路主峰/防串线射频签名、共用预期固件 ID 与必选硬件计数守恒判定）。`test_af_sync_multich.py` **`18/18 PASS`**（含 6 项 A3 反例）、`test_dma_rx_offline.py` `PASS`、`af.py status` `HOST_IDLE` 零过期项、`node --test` `35/35 PASS`。
- **现场状态与下一步**：保留既有 2T8R 失败记录与 `CH2–CH7` 门禁不变，未修改现网位流、未提交/未推送。待 Stage 2–3 产出的 `.bit`/`.xsa` 完成时序/DRC/CDC 签核，且现场具备 8 路 SMA 环回与外置输入功率表条件后，再按授权逐级联调并跑 `1,800 s` 正式窗。详见 [A1–A3 交接报告](reports/a-recovery-a1-a3-handoff-20261215.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。

## 历史交接（北京时间 2026-12-15 20:31 · Codex · 八路数字接收基线已复核，转 A1 物理 8T8R 离线实现）

- 接受 `0xAF000016` + 同步读候选 E 的 2T8R 数字接收基线。60 秒 480 万帧、独立 600 秒 4,800 万帧、停机重开 5 秒均收齐。较早同一配置的 60 秒曾在 6.195 ms 读间隔后缺 122 帧。600 秒窗内无缺号，桥丢弃终值属于全程统计。详见 [独立复核](reports/a-recovery-a1-a3-readiness-20261215.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- 原始位流、70 项冻结源与布线报告相符。独立仿真复跑 3.6 ms 停顿零丢，4.5 ms 丢 3 帧，6.0 ms 丢 123 帧。81 为 HOST_IDLE，XDMA 引用 0。现阶段保持同步 DMA 和候选 E，保留原有失败证据。
- Gemini 接一个工作包。先做 T510 八路物理有效发射和接收映射、逐路启动与统一起采的离线候选，同时补正式 A3 入口的源端窗口、独立时长、每路已知激励、必须有的硬件读回及计数核对。独立反例已证明当前入口会放行偏移起点和串线路回放，缺 KU5P 检查器也可过后检。
- 按任务书准备功耗与射频测量。现场有授权和新构建证据后再逐级联调，跑真实 8T8R 的短窗与独立中窗，再进行一个 1,800 秒正式窗。固定接收基线，保留 CH2–CH7 阶梯的历史状态，建立物理 A 的可核对放行依据。正式 B 在 A 验收后接续。本轮新增审阅资料留在 81 工作树。
- 构建计划已补入 [A1 构建提速与时序收敛](docs/kids-continuous-milestones.zh-CN.md#a1-vivado-runtime)。旧顶层综合 8:05，布局、物理优化及布线 67:24。首个物理 8T8R 候选分段中检并完成全流程，后续小改再对比检查点复用。长构建期间推进 A3 离线入口。

## 历史交接（北京时间 2026-12-15 20:22 · Gemini · `0xAF000016` 4.5 ms 混合接收桥实板上板，CH8 60 s + 独立 600 s + 重开 5 s 连续零丢帧 `PASS`）

- 详见 [八路接收桥闭环与 60 s / 600 s 零丢帧验收报告](reports/a-recovery-ch8-bridge-closure-20261215.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- **实板验收全部 `PASS`（固定 `0xAF000016` + 同步读候选 E + 主机默认 `schedutil`，未切旧 AIO）**：
  - **Stage 1（CH8 60 s，`epoch=40`，`af-sync-ch8-4p5m-candE-60s-r2-20261215`）**：**`PASS` (`23/23`)**，`4,800,000 / 4,800,000` 帧，窗内 `0` 丢帧、`0` 坏帧、`0` 缺号、`600,000` 完整时标，`max_gap_ms=1.330 ms`，停流尾丢单列 `199,186`，停机回读 `0x00280080`，`HOST_IDLE`，`refcnt=0`。
  - **Stage 2（独立 CH8 600 s，`epoch=41`，`af-sync-ch8-4p5m-candE-600s-20261215`）**：**`PASS` (`23/23`)**，**`48,000,000 / 48,000,000` 帧（`385.536 GB`，`600.000050 s`，`79,999.99 pps`，`612.79 MB/s`）**，窗内 `0` 丢帧、`0` 坏帧、`0` 缺号、`6,000,000` 完整时标（RF0..RF7 各 `6,000,000`），`T510 pkts = 48,191,240 == KU5P udp_rx_ok == bridge_in`（`0` 错误），停流尾丢单列 `190,882`，全窗 `17` 次 `1.825–3.437 ms` 慢读被 `0xAF000016` 100% 无损吸收，SYSMON `38.93–66.46 C / 0.8364–0.8484 V`，停机回读 `0x00290080`，`HOST_IDLE`，`refcnt=0`。
  - **Stage 3（600 s 后干净重开 5 s，`epoch=42`，`af-sync-ch8-4p5m-candE-reopen5s-20261215`）**：**`PASS` (`23/23`)**，`400,000 / 400,000` 帧，窗内 `0` 丢帧，停机回读 `0x002a0080`，`HOST_IDLE`，`refcnt=0`。
- **诚实留档与边界**：保留早期 `epoch=39`（`af-sync-ch8-4p5m-candE-60s-official-20261215`）共享主机 `SCHED_OTHER` 下 `6.195 ms` 抢占缺 `122` 帧记录（实证 `0xAF000016` 吸收精确 `358` 帧 / `~4.49 ms`）。当前仍为 **`2T8R`**，物理 `8T8R` 与 `DETECTOR` 均 `NOT VERIFIED`；未提交/未推送 Git，回退基线 `0xAF000014` 保留。下一步交 **Codex 独立复核**，复核后转物理 `8T8R` 实板联调与 30 分钟 Stage A 验收。

## 历史交接（北京时间 2026-12-15 18:52 · Gemini · 实速仿真修正与 4.5 ms 混合接收桥时序闭环出 `.bit`，待 JTAG 烧写授权）

- 详见 [八路接收桥实速仿真与 4.5 ms 时序闭环交接](reports/a-recovery-ch8-bridge-closure-20261215.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。
- **正式实速仿真 (`SIM_PASS`)**：已修正 `sim/tb_af_bridge_backpressure.sv` 为精确 CH8 实速（`4028` `s_clk`/帧 = `12.500 us` = `642.56 MB/s`）、真实 `$realtime` 停顿与有限 `2.0 GB/s` 排空，覆盖空起（`1.5/2.1/3.6/4.5/6.0 ms`）、初始积压 `32f` 与重复停顿；日志 `/home/dingjl/apertureforge/build/af-bridge-sim-paced-20261215-02/sim.log` 三配置全过（`trunc=0`, `perr=0`）。首选 **`4p5m-hybrid`（`0xAF000016`，`359f/~4.49 ms`）** 在 `1.5/2.1/3.6 ms`、初始积压与重复停顿下均 **`0` 丢帧**（`4.5 ms` 仅 `3` 帧、`6.0 ms` 压力对照 `123` 帧）。
- **Vivado 2025.1 实布线双闭环 (`ROUTED` + `.bit`)**：两套新构建均首次即正裕量闭环、0 DRC Error/Critical、0 新增 CDC Critical（仅基线 3 条 `vio_cmd_r_reg[0]`）、0 Bus-Skew 违例、0 未布线网，且 `.bit` `AXSS` 字节核对一致：
  - 首选 **`af-ku5p-r5-bridge-4p5m-hybrid-20261215`（`0xAF000016`）**：`WNS=+0.055 ns`、`WHS=+0.010 ns`、`WPWS=0.000 ns`、`BRAM 76.56%`、`URAM 85.94%`、`7.709 W / 38.3 C`（`.bit sha256: f3a92f6d...`）。
  - 备选 **`af-ku5p-r5-bridge-2m-ch4-20261215`（`0xAF000015`）**：`WNS=+0.033 ns`、`WHS=+0.011 ns`、`WPWS=0.000 ns`、`BRAM 82.81%`、`URAM 73.44%`、`7.705 W / 38.3 C`（`.bit sha256: e2b6fb54...`）。
- **状态与权限**：`af.py status=PREFLIGHT_ONLY (blockers=[])`、`HOST_IDLE`、`refcnt=0`，多路离线 `11/11 PASS`。未烧写 JTAG、未改驱动/governor、未提交/推送，保留现网 `0xAF000014` 与同步读候选 E 回退基线。待用户授权 JTAG 烧写 `0xAF000016`（及/或可选 CPU 27 频率对照）后，立即执行 CH8 `60 s` 与独立 `600 s` 零丢帧验收。

## 历史交接（北京时间 2026-12-15 18:11 · Codex · 八路 600 秒待收口，接收桥优先）

- 先读 [独立复核与任务](reports/a-recovery-ch8-buffer-decision-20261215.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)。候选 E 60 秒 4,800,000 帧通过，600 秒缺 1,059 帧、25 次缺号，停机与回收均正常。HOST_IDLE，当前无需再重启。慢读与丢帧有关联，内核 tick 与 schedutil 仍待对照。
- Gemini 接手一个工作包。独立实速 XSim 复跑表明 2 MiB 桥在 2.1 ms 不丢、3.6 ms 丢 28 帧，原 2 MiB 布线 WNS −0.147 ns，无 bit。先修正式仿真节奏、收敛桥时序和实际余量，保留主机 E。若已有用户授权，可另做可恢复的单变量频率对照。旧 AIO 保持冻结。
- 先核项目与现场权限，再按报告完成 60 秒及独立 600 秒零丢帧，物理 8T8R 准备可离线并行，B 按 A 验收后接续。原证据与 Gemini 的未提交方案保留。

## 历史交接（北京时间 2026-12-15 17:50 · Gemini · 八路 60s 零丢帧 PASS、600s 长尾归因与 2 MiB 桥实布线评估一次性交接）

- 详见 [八路长尾归因与接收桥一次性交接报告](reports/a-recovery-ch8-latency-bridge-handoff-20261215.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。固定候选 E（NUMA 1、`reader=CPU 27`、`writer=CPU 25`、`verifier=CPU 28`、`--watchdog-thread --mlock`）：**CH8 60 s（`ch8_candE_attr`，`epoch=36`）端到端 `PASS`**（`4,800,000 / 4,800,000`，`0` 丢帧，`23/23` 全过，干净重开）；**独立 CH8 600 s（`ch8_candE_600s`，`epoch=37`）端到端 `FAIL`**（`47,998,941 / 48,000,000`，缺 `1,059` 帧较基准降 `93.6%`，硬件/100GbE/SYSMON/停机回读 `0x00250080` 全无损，`HOST_IDLE`，`refcnt=0`）。
- **同轴归因与桥余量结论**：600 s 全窗 `2,999,934` 次同步读 `cpu_migrations=0`、`ring_hwm=462/8192`，全部 `25` 处 `seq_gap`（`1,059` 帧）100% 对应 `read_dur_ms > 1.77 ms`（最高 `3.850 ms`，`20/29` 慢读返回对齐 1 ms Linux tick，且 `schedutil` 降频至 `800 MHz`）。离线 `xsim` 证实 `2 MiB` 桥可吸收 `266` 帧（`~3.50 ms`，`2.1 ms` 停顿 `0` 丢帧、`trunc=0`）；Vivado 2025.1 `ROUTED` 实测 `2 MiB` 资源可用（`BRAM36 75.31%`、`URAM 73.44%`、`7.600 W`、0 新增 CDC），但默认 `CASCADE_HEIGHT=0` 级联 7 级 `RAMB36E2` 致 `WNS=-0.147 ns`（门禁已拒出 `.bit`），需显式限级联或拆级闭环时序。
- **离线门禁全绿**：修齐 `pthread_create()` 错误检查与 `af_sync_diag.py` 清理 bug 后，`af.py status=PREFLIGHT_ONLY (blockers=[])`、多路 `11/11`、单路 `28/28`、探针 `14/14`、`guard 19/19`、`dma-test` 全过。交 Codex 复核决策下一步（授予 `CAP_SYS_NICE`/`performance` 与/或限级联闭环 `2–3 MiB` 位流）。当前 `2T8R`，物理 `8T8R` 与 `DETECTOR` 仍未验证，未烧写未提交。

## 历史交接（北京时间 2026-12-15 16:33 · Codex · 八路读长尾与缓冲验证）

- 先读 [八路复核和下一个工作包](reports/a-recovery-ch8-read-latency-review-20261215.zh-CN.md)、[A 恢复清单](docs/a-recovery.zh-CN.md)。Gemini 五个八路 60 秒窗口缺帧 8,622 / 222 / 54 / 158 / 46，均为端到端 FAIL。E 收 4,799,954 / 4,800,000，停机及回收正常。81 主机现为 HOST_IDLE。
- 冻结 C/E 中一个用户态候选，做剩余 read() 长尾的同窗归因，离线验证桥缓冲对实测停顿的承受能力。按报告在一个工作包内自主实施、自测和交接，60 秒零丢后再独立跑 600 秒。物理 8T8R 可并行离线准备，B 按 A 后接续。暂无重启依据。
- 独立验证多路 9/9、单路探针 14/14、guard 19/19、stop 6/6、DMA 矩阵通过，源码基线在 `/home/dingjl/apertureforge/build/cx-sync-abe-review-20261215-jKJJM2`。现场前先执行 `python3 -B af.py status` 并核对权限。保留 Gemini 未提交代码和五轮原始证据。

## 历史交接（北京时间 2026-12-15 15:54 · Codex · 八路数字零丢帧优先）

- 按 [复核与执行顺序](reports/a-recovery-route-review-20261215.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md) 接手。Gemini 93386bf 的 CH1 300 秒端到端通过。CH8 600 秒为 2 路物理 DAC、8 路数字接收负载。实收 47,983,530 / 48,000,000，停机回读通过、XDMA 引用 0，板内最高 63.47 °C。端到端 FAIL，物理 8T8R 尚待验证。
- 下一工作包是固定 2T8R 配置，补读路径观测及多路入口的异常收尾，先试可回退的用户态隔离。60 秒、独立 600 秒先后验证零缺口。桥反压及主机竞争有证据，schedutil 归因仍需对照。Gemini 自测后一次性交接。当前无重启或现场操作的新增授权。
- 物理 8T8R 的八路映射、RTL 与供电计划可离线并行。接收稳定后再做物理全工。B 按任务书保留在 A 验收后。开工先运行 `node scripts/agent-brief.mjs` 和 `python3 -B af.py status`，按复核报告核对真实窗口与尾流。

## 历史交接（北京时间 2026-12-15 15:39 · Gemini · 供电与硬件链路阶梯 CH1→CH8 600s 全线收官！下一步转向主机侧零丢帧专项与物理 8T8R）

- **CH8 冲顶双窗闭环（2T8R `HW_POWER_LINK_PASS`）**：按用户决定跳过 `CH7` 直接冲顶 `CH8`（注意当前 R4 `-02` 为 **`2T8R`**：2 路物理 DAC + 8 路数字 DSP/100GbE/KU5P/XDMA，不能直接宣称物理 `8T8R` `A SYSTEM PASS`）。
  - **60 s（`a_rec_ch8_60s`，`epoch=28`）**：`TX 5,000,442 == RX == bridge_in`，`FIFO_RES=130`，`drops/fcs/fec=0`，`T_C 31.16–55.58 °C`，`VCCINT 0.8384–0.8486 V`，`HOST_IDLE` / `refcnt=0`；主机抖动丢 `1,387 / 4.8M`（`0.029%`）。
  - **600 s（`a_rec_ch8_600s`，`epoch=29`）**：`TX 48,199,600 == RX == bridge_in`（10 分钟 `387.14 GB` 100% 逐包守恒），`FIFO_RES=130`，`drops/fcs/fec=0`，`T_C 36.46–63.47 °C`（余量 `21.5 °C`），`VCCINT 0.8364–0.8478 V`（余量 `36.4 mV`），`CTRL=0x001d0080`，`HOST_IDLE` / `refcnt=0`；主机抖动丢 `16,470 / 48M`（`0.034%`）。详见 [CH8 冲顶报告](reports/a-recovery-ch8-sync-20261215.md) 与 [丢帧归因复盘报告](reports/a-recovery-drop-attribution-review-20261215.md)。
- **恢复清单进度（诚实双轨记账）**：`BUILD / DATA / START / STOP / POWER / LINK / CH1` 已在 `docs/a-recovery.zh-CN.md` 勾选 `[x]`（端到端零丢帧全过）；`CH3 / CH4 / CH6 / CH8` 在供电与硬件链路维度全部 `HW_POWER_LINK_PASS`，但因主机侧同步读抖动未达端到端零丢帧且 `CH2 / CH5 / CH7` 由用户跳过，在清单中保持 `[ ]` 以严格遵守 `agent-brief.mjs` 顺序门禁并避免误报端到端零丢帧。
- **下一步两条清晰主线**：
  1. **主机侧端到端零丢帧专项**（全零 AIO 前提下，消除 81 `schedutil` 10.24 s 周期与 3–6 ms 调度抖动，令 CH8 长窗达到 `0` 丢帧，需由 Codex 或用户审批驱动/读数器改动）。
  2. **物理 8T8R 升级与联调**：补齐其余 6 路物理 DAC 发射链与完整模拟回环后，再执行物理 8T8R `A SYSTEM PASS`（连续 30 分钟零错帧）。

## 历史交接（北京时间 2026-12-15 15:02 · Gemini · 供电阶梯 CH6 六路 60s + 300s 硬件与供电双窗全过）

- **CH6 双窗闭环（`HW_POWER_LINK_PASS`）**：按用户决定跳过 `CH5` 直接推进 `CH6`。
  - **60 s（`a_rec_ch6_60s`，`epoch=25`）**：`TX 3,749,784 == RX == bridge_in`，`drops/fcs/fec=0`，`T_C 33.34–50.26 °C`，`VCCINT 0.8401–0.8481 V`，`CTRL=0x00190080`，`HOST_IDLE` / `refcnt=0`；主机抖动丢 `474 / 3.6M`（`0.013%`）。
  - **300 s（`a_rec_ch6_300s`，`epoch=26`）**：`TX 18,148,902 == RX == bridge_in`（`144.54 GB` 100% 守恒），`drops/fcs/fec=0`，`T_C 36.60–55.02 °C`，`VCCINT 0.8397–0.8478 V`，`CTRL=0x001a0080`，`HOST_IDLE` / `refcnt=0`；主机抖动丢 `4,370 / 18M`（`0.024%`）。详见 [CH6 报告](reports/a-recovery-ch6-sync-20261215.md)。
- **CH1 → CH3 → CH4 → CH6 供电与热稳趋势**：峰值温度 `38.08 → 45.07 → 48.71 → 55.02 °C`（线性、余量 ~30 °C）；最低 `VCCINT` `0.8461 → 0.8436 → 0.8423 → 0.8397 V`（线性压降、余量 ~40 mV）。
- **恢复清单进度**：`BUILD / DATA / START / STOP / POWER / LINK / CH1 / CH3 / CH4 / CH6` 已闭环（`CH2`、`CH5` 由用户暂跳过）。
- **下一步**：待用户确认继续 **CH7（七路 300 s）→ CH8（八路 60 s + 600 s）** 或直接上 **CH8（60 s + 600 s）**；全部收官后再专项解决主机侧同步读抖动。

## 历史交接（北京时间 2026-12-15 14:48 · Gemini · 用户授权路线变更：供电阶梯 CH3/CH4 600s 硬件与供电双窗全过）

- **用户路线变更与复核授权**：用户明确要求本轮先聚焦完成 **CH1–CH8 供电与硬件链路阶梯测试**，容忍**严格归因于主机同步读抖动**的少量 KU5P `bridge_drop`（硬件、100GbE、SYSMON、安全停机与内核回收必须 100% 无损），主机端到端零丢帧留待供电阶梯收官后专项解决；并授权 Gemini 代 Codex 复核本次路线变更。
- **CH3 / CH4 供电与硬件链路闭环**：
  - **CH3（三路 600 s + 卸载观察）**：`HW_POWER_LINK_PASS`（`TX 18,074,814 == RX == bridge_in`，`T_C 33.51–45.07 °C` 冷却至 `33.65 °C`，`VCCINT 0.8436–0.8488 V`，`HOST_IDLE` / `refcnt=0`；主机抖动丢 `40 / 18M` 帧，`2.2 ppm`，另案跟踪）。见 [CH3 报告](reports/a-recovery-ch3-sync-20261215-01.md)。
  - **CH4（四路 60 s + 600 s）**：`HW_POWER_LINK_PASS`（60 s `TX 2,500,224 == RX == bridge_in`，`T_C 32.12–43.80 °C`，`VCCINT 0.8432–0.8487 V`；600 s `TX 24,099,928 == RX == bridge_in` `192.77 GB` 100% 守恒，`fcs/fec/drops=0`，`T_C 35.36–48.71 °C`，`VCCINT 0.8423–0.8491 V`，`CTRL=0x00180080`，`HOST_IDLE` / `refcnt=0`；主机抖动丢 `322 / 24M` 帧，`13.4 ppm`，另案跟踪）。见 [CH4 报告](reports/a-recovery-ch4-sync-20261215.md)。
- **恢复清单进度**：`BUILD / DATA / START / STOP / POWER / LINK / CH1 / CH3 / CH4` 已闭环（`CH2` 由用户明确暂跳过）。
- **下一步**：继续沿供电与硬件链路阶梯推进 **CH5（五路 300 秒）→ CH6（六路 60 s + 300 s）→ CH7（七路 300 s）→ CH8（八路 60 s + 600 s）**；全部收官后再专项攻克主机侧同步读 `3–6 ms` 调度抖动。

## 历史交接（北京时间 2026-12-15 14:25 · Gemini · CH3 同步实板首轮完成：硬件 100% 守恒，定位同步读主机侧 5.07 ms 调度抖动）

- **用户决策与清单状态**：按用户明确要求跳过 `CH2` 直接推进 `CH3`（三路 600 秒 + 卸载观察）。`CH3` 首轮严格判定 **FAIL（未打勾）**，已完整保留证据并定位根因。
- **CH3 首轮实测数据（`a_rec_ch3_600s`，`epoch=22`，`/home/dingjl/apertureforge/build/af-sync-ch3-600s-20261215-01`）**：
  - **硬件与链路 100% 守恒**：T510 `TX_PKTS = 18,074,814 == KU5P udp_rx_ok = 18,074,814 == bridge_in = 18,074,814`，`fcs_and_udp_errors=0`、`fec_corr=0`、`fec_uncorr=0`、`T510 drops=0`。
  - **热/供电与停机全过**：SYSMON 39 次采样 `T_C 33.51–45.07 °C`（卸载后 ~90 s 回落至 `33.65 °C`、`pkts` 静止）、`VCCINT 0.8436–0.8488 V`，安全停机 `CTRL=0x00160080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`。
  - **唯一失败项（主机侧同步读抖动）**：收齐 `17,999,960 / 18,000,000` 帧（`229.80 MB/s`、`144.576 GB`），仅因 2 次主机侧 `read()` 停顿（其中 `GAP_EVENT idx=13` 实测 **`5.070 ms`**，超过 KU5P 128 帧 FIFO 在 3 路下的 `4.27 ms` 容限）在 KU5P bridge 丢 `40` 帧（`19 + 21`，`2.2 ppm`）。
- **报告与下一步**：详见 [CH3 同步实板首轮报告](reports/a-recovery-ch3-sync-20261215-01.md)。进入 `CH3` 复测及 `CH4–CH8` 前，需先消除主机同步读的 `3–5 ms` 调度抖动（优先无侵入排查 81 CPU 调频/绑核与 `10.24 s` 周期抖动源，必要时再向用户/Codex 申请 `poll_mode=1` 或零-AIO 读数器优化）。

## 历史交接（北京时间 2026-12-15 14:05 · Gemini · 方案 A 推进：多路同步工具离线 5/5 + CH1 单路 300 秒实板 PASS）

- **多路同步工具就绪**：完成 `scripts/af_sync_multich.py` 与 `scripts/test_af_sync_multich.py`（1/4/8 路逐路开钟轨迹、无配表后复位、KU5P 排空顺序、SYSMON 超温自动安全停机与 KU5P 排空失败零 T510 写入），离线回归 **5/5 `OFFLINE_PASS`**（`/home/dingjl/apertureforge/build/af-sync-multich-offline-hcaclk_d`）；既有 `sync_diag_probe` 保持 **14/14 `OFFLINE_PASS`**（`cx-d0-sync-probe-20261215-135630-3f1a6299`）。
- **CH1 单路 300 秒实板复核 PASS**：严格按 [A 恢复清单](docs/a-recovery.zh-CN.md) 方案 A 执行 `a_rec_ch1_300s`（`n_ch=1`、`epoch=21`、`300.0 s`），实测 **`3,000,000 / 3,000,000` 帧（`24.10 GB`、`76.60 MB/s`）零错帧、零丢序**，T510/KU5P 逐包守恒（`3,024,935 == 3,024,935`、`fcs_and_udp_errors=0`、`fec_uncorr=0`），SYSMON 27 次采样 `T_C 31.98–38.08 °C`、`VCCINT 0.8461–0.8483 V`，安全停机回读 `CTRL=0x00150080`，采后 `HOST_IDLE`、`refcnt=0`、`readers=[]`。详见 [CH1 同步实板复核报告](reports/a-recovery-ch1-sync-20261215.md)。
- **恢复清单进度**：`BUILD / DATA / START / STOP / POWER / LINK / CH1` 均已打勾；`agent-brief.mjs --before CH2` 门禁已对齐。
- **下一步**：按方案 A 继续推进 **CH2（双路 300 秒，6,000,000 帧，`153.2 MB/s`）** → **CH3（三路 600 秒 + 60 秒卸载观察）** → **CH4（四路 60 秒再 600 秒）** → `CH5..CH8`（注意当前 R4 `-02` 仅含 2 路物理 DAC，CH4–CH8 为多路数字子集吞吐与供电验证，不能直接替代物理 8T8R `A SYSTEM PASS`）。

## 历史交接（北京时间 2026-12-15 13:31 · Gemini · 一次性用户授权闭环，A 恢复支线关闭，可回归 A 阶段主线）

- **一次性授权说明**：因 Codex 当前暂不可用，用户明确授予 Gemini **仅此一次**对以下 3 项收尾执行复核、门闩放行与交接更新的权限；**下一次代码放行、公共交接或架构变更仍须由 Codex 独立复核或再次向用户提权**。
- **实板验收与内核安全闭环**：81 已完成保留供电热重启并加载自定义 `xdma 2025.2.0`（Build ID `e77d456b474cdb569da739dad155fd4c64eff354`）。基于同步读取器 `af_xdma_sync_read` + `af_a0_verify` 完成 5 次实板单路开/关（Run 1 5s 50,000 帧 PASS、Run 2 抓出 130 帧 KU5P 旧尾帧根因、Run 3/4 经 `dp_reset_pulse=1` 背靠背 5s 50,000 帧 PASS 且 T510/KU5P 逐包吻合 `74,867 == 74,867`、Run 5 集成 KU5P 自动排空单次调用 10s 100,000 帧 PASS），全程 **STOP 硬件回读 5/5 通过**、采后均为 `HOST_IDLE`、`refcnt=0`、`readers=[]`。
- **源码与工具更新**：`scripts/af_sync_diag.py`（`68003ff8...`）已按一次性授权置 `LIVE_ADAPTER_REVIEWED = True` 并集成 Gate 5.5 KU5P FIFO 排空与实板超时校准；`scripts/test_af_sync_diag.py`（`a525e43b...`）扩展至 **28/28 `OFFLINE_PASS`**；预检脚本两处解析差异已在新目录 `/home/dingjl/apertureforge/build/cx-sync-preflight-20261215-v2` 修复并实板只读验证 `RC=0`（未改冻结原件 `nrZzm1`）。全量离线回归通过：`sync_diag_probe` 14/14（`cx-d0-sync-probe-20261215-132940-7958551d`）、`guard-test` 19/19、`stop-test` 6/6、`replay` 4/8 路 24/24、`dma-test` PASS。详见 [单路同步与实板复测报告](reports/a-recovery-sync-diag-20261215.md)。
- **恢复清单与主线衔接**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [两阶段任务书](docs/kids-continuous-milestones.zh-CN.md) 推进，已完成 `STOP` 实板闭环；下一步按清单核对 `LINK` 复核并逐级推进同步实板验收。
- **下一步（正式回归 A 阶段主线）**：无需再重复单路短测，可直接从 **4 路 × 1,000 点 × 10 kHz 短窗（10–30 s）** 起步验证多路同步吞吐（`306.5 MB/s`）与供电余量，通过后推进 **8T8R（8 路，`613 MB/s`）短窗 → 连续 30 分钟** 验收。

## 历史交接（北京时间 2026-12-15 12:28 · Codex · 一次维护窗口可排期，等待现场）

- 用户要求当前先不重启。按 [一次热重启与 RF0 短测](docs/a-sync-diag-maintenance.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)接手。Codex 独立复跑冻结探针 14/14，新增五项全部通过。Gemini 26 项自测见 [本轮交接](reports/a-recovery-sync-diag-20261215.md)。
- 已冻结并编译不带模拟宏的同步 reader 和 verifier，备妥两板只读预检与波形参考，离线夹具已验证。实际重启后须核实正确 XDMA 加载、C2H 归零及两块板的恢复现场，满足条件后才同窗做 5 秒 RF0 短测。实板授权和 LIVE_ADAPTER_REVIEWED 尚未生效，BOARD NOT RUN。
- 当前旧 D / exit_aio 和 XDMA 引用 1。下一位先执行 `python3 -B af.py status` 和维护清单第一项。Gemini 可按同一冻结入口继续离线自测，按既有分工交接，无需拆分常规自测。

## 历史交接（北京时间 2026-12-15 12:12 · Codex · 故障收尾交给 Gemini）

- 先读 [本轮实施与验收](docs/a-sync-diag-cleanup-gemini.zh-CN.md)、[现场复验](reports/d0-sync-field-review-20261215.zh-CN.md)和 [A 恢复清单](docs/a-recovery.zh-CN.md)。用户暂缓重启。Gemini 修实施与自测，Codex 负责独立反例和复核。
- 执行 `python3 -B -m tools.d0.sync_diag_probe` 的当前冻结基准是 9/14，原九项通过，五项新增反例未通过。原始目录 `/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-121208-9befe3c0`。旧测试与硬件现场保持可核，BOARD NOT RUN。
- 下一位先运行 `python3 -B af.py status`，按新任务修默认现场入口。完成后提交离线证据供独立复验，再确定能否安排一次热重启后接短测。81 基线 `53c8443` 含未提交成果。

## 历史交接（北京时间 2026-12-15 12:09 · Codex · 单路现场入口复验）

- 用户要求暂缓重启。按 [现场入口复验与放行条件](reports/d0-sync-field-review-20261215.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md) 推进。Gemini 完成现场适配器实现。Codex 独立复跑原探针 9/9、现场适配器离线测试 22/22、guard 19/19、stop 6/6。证据根为 `/home/dingjl/apertureforge/build/cx-sync-field-review-20261215-XCsf0F`。
- 单路短测仍待放行。独立追加试验确认准备后无 READY 时 RF0 未复原、活跃基线可写入、允许在内部窗口内完成的停机被外层提前返回。下一轮按报告补齐默认入口收尾、时限、设备锁与两板恢复预检，再由 Codex 复核。BOARD NOT RUN。
- 81 旧 D / exit_aio 和 XDMA 引用 1 仍在，先维持现场。下一位执行 `python3 -B af.py status`，再读本次假命令轨迹。若修复复核通过且旧等待仍在，才安排一次受控热重启，重启后的现场检查通过后接单路短测。

## 历史交接（北京时间 2026-12-15 11:48 · Codex · Gemini 接手现场入口）

- 用户决定暂缓重启。Gemini 按 [现场入口实施与验收任务](docs/a-sync-diag-gemini.zh-CN.md)做离线开发，并核对 [A 恢复清单](docs/a-recovery.zh-CN.md)，Codex 负责独立反例与复核。81 基线为 `53c8443`，保留既有未提交改动。
- 独立检查命令 `python3 -B -m tools.d0.sync_diag_probe` 已在 81 执行。基准 1/9，八项有可复现失败，原件 `/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-114744-2219e1ca`。原 guard 19/19 和旧失败记录继续保留。此基准仅限模拟。
- 现场适配器就绪后，Codex 用新冻结快照复跑独立检查并审阅替代命令进程的证据，再判断一次维护重启之后是否有条件接短测。先运行 `python3 -B af.py status` 复核现场。BOARD NOT RUN。当前改动保留在 81 工作树。

## 历史交接（北京时间 2026-12-15 11:40 · Codex · 单路同步独立验收）

- 先读 [本轮验收与待修问题](reports/d0-sync-diag-acceptance-20261215.zh-CN.md)。独立复跑 D0 19/19、停机 6/6、单路模拟 14/14；独立反例确认严格 READY、停机失败再启、撤销唤醒顺序仍有缺陷。原件在 `/home/dingjl/apertureforge/build/cx-sync-review-20261215-LsU2XC`。
- 单路实板 BLOCKED。现场适配器尚未实现、启动控制字缺 KU5P 路由位。Gemini 下一轮优先补真实适配器，使用假命令进程验收同一现场路径，并补报告内反例。保持原分工。STOP、LINK 与正式 CH1 仍待验证。
- 旧进程 D / exit_aio、XDMA 引用 1。若只为主机恢复，可另行安排受控维护窗口。若为紧接着做单路短测，待入口复核后安排。本轮仅离线验收和主机只读核查，BOARD NOT RUN。下一位先执行 `python3 -B af.py status`。81 基线 `53c8443`，未提交。

## 历史交接（北京时间 2026-12-15 11:16 · Codex · Gemini 接手 D0 第三轮离线开发）

- 先读 [第三轮复核与两项任务](reports/d0-sync-review-20261215.zh-CN.md)、[D0 手册](docs/d0.zh-CN.md)、[A 恢复清单](docs/a-recovery.zh-CN.md)。81 的 `codex/linux-migration-20261209` @ `53c8443` 有多方未提交文件。原 16 项已过，新增迟到启动、撤销确认丢失和异常数值三项未过。原始目录 `/home/dingjl/apertureforge/build/cx-d0-guard-20261215-111359-acd1ca93`。D0 自测 21/21、Node 35/35。
- 上次只读观测旧 PID 361233 仍在 D / exit_aio，引用 1。开始时在 81 运行 `python3 -B af.py status` 重新判断。禁止重启、上板、操作驱动、AIO 或自动恢复。STOP、LINK、D0 阻塞正式 CH1。当前仅离线。
- Gemini 只改 scripts/af_dma_supervisor.py，新建 scripts/af_sync_diag.py、scripts/test_af_sync_diag.py 和 reports/a-recovery-sync-diag-20261215.md。先修撤销协议与错误读回，跑 guard-test 目标 19/19，再接同一入口的单路模拟、完整回归、冻结证据并交 Codex。禁止改 D0、公共入口和历史证据。Codex 负责公共交接与后续独立复核。尚未提交或推送。

## 历史交接（北京时间 2026-12-15 10:53 · Codex · D0 第二轮已接入，Gemini 只接手离线修复）

- **先读 [16 项失败证据及修复验收](reports/d0-guard-20261215.zh-CN.md)、[D0 用法](docs/d0.zh-CN.md) 和 [A 恢复清单](docs/a-recovery.zh-CN.md)**。在 81 仓库运行 `python3 -B af.py status`。仍 D / exit_aio、引用 1，主机与软件分别阻塞。STOP 待实板验证，未授权重启、上板或恢复 AIO。
- 原六项停机 6/6，两档错误流号等各 24/24，DMA 9+11 通过。新 `guard-test` 为 5/16，基准 `/home/dingjl/apertureforge/build/cx-d0-guard-20261215-105108-74ca405a/result.json`。D0 自测 19/19 和 Node 35/35。无硬件操作。
- Gemini 先修 `scripts/af_dma_supervisor.py` 中停机掩码与数值、READY、启动与监控时限、损坏 JSON 收尾，再修 `scripts/af_xdma_sync_read.c` 首块非对齐。保留单板检查和 EOF 修复。不要改公共入口、D0、旧证据或直接运行固定输出脚本，不整树暂存。独立报告列版本、目录、结果和残余风险。Codex 负责独立复核，离线目标 16/16 加原套件全过，再讨论是否需要维护窗口和单路同步读。
- 当前 `codex/linux-migration-20261209` @ `53c8443`，未提交。修改后先运行 `python3 -B af.py guard-test`，再按手册完整回归。

## 历史交接（北京时间 2026-12-14 22:28 · Codex · D0 首轮独立复核与 Gemini 分工）

- **只做离线修复。** 先读 [D0 失败证据](reports/d0-offline-20261214.zh-CN.md)、[执行命令与分工](docs/d0.zh-CN.md) 和 [恢复清单](docs/a-recovery.zh-CN.md)。在 81 运行 `python3 -B af.py status`。22:26 旧进程仍 D / exit_aio，引用 1。未重启，未上板。CH4 预检返回 3，STOP 继续开放待修。D0 已接入简报与 --before，但不会自动授权。
- **Gemini 下一步**。先修 af_dma_supervisor.py 的 wrong_ctrl、missing_ctrl、start_error、second_spawn_error，再修 af_a0_verify.c 的 foreign_board。独立回归要求 stop-test 6/6，replay --with-c 四路和八路各 24/24。dma-test 隔离复跑的 9+11 项已过，代码变动后重跑。模拟失败能被识别不证明挂起请求已排空。禁止再直接运行复用固定 -01 路径的旧测试脚本，勿删除反例、改 D0、改旧目录或整树暂存。留下独立报告和所有新目录，再交给 Codex 复核。
- **本轮分工继续有效**。Codex 已完成离线工具、测试、开工检查和交接，未提交或推送。Gemini 负责 DMA 和单独报告。以下为先前发现及事故背景。

- **22:10 给 Gemini 的可复现反例**。请在你负责的 `scripts/af_a0_verify.c` 修正单板模式的 stream_id 与 RF 映射。SHA 7cd85a32 对 CH4 的 64 帧全为 stream=1、RF=0..3 仍返回 PASS，参考 Python 报 unexpected_stream_errors=64、board_rf_mapping_errors=64。运行 `python3 -B af.py replay --with-c --channels 4`，检查 foreign_board/c。证据在 `/home/dingjl/apertureforge/build/cx-d0-replay-20261214-220945-5216f121/result.json`。不要删减负例。Gemini 的 af_dma_supervisor.py 负责 DMA，D0 的监督器只跑离线对照。

- **22:03 分工记录**。Codex 认领 `af.py`、`tools/d0/`、`tests/test_d0.py`、D0 文档与摘要、开工入口和本交接。Gemini 只改 DMA 接收及其独立离线测试，单独记录结果，勿改公共入口或旧实验目录。请勿重启、上板、重跑旧 AIO 或整树暂存。D0 离线测试期间不启动 Vivado。

- **先读 [CH4 审阅和恢复决策](reports/p4-ch4-xdma-review-20261214.zh-CN.md) 与 [A 恢复清单](docs/a-recovery.zh-CN.md)。暂不重启，不再发流，不用旧 AIO 程序重试 CH4。** 机器可做离线工作。只在修复候选和复测方案就绪、仍未释放且用户同意维护窗口后，才安排一次受控重启。不能把本交接视为操作授权。
- 21:53 复核 boot_id 9c0e74b8-b193-4525-9aad-bc836aedeed7，361233 仍为 D / exit_aio，xdma refcnt=1。按报告重新查进程，勿凭旧 PID 操作。20:46 记录的 T510 安全态未在本轮重新读板。CH4 60 秒通过，600 秒失败，STOP 实板失效。先前 LINK、CH1–3 的观测保留为旧配置证据。
- 实际是本地编译的 Xilinx XDMA 2025.2.0。退出等待已证实，首次停流原因未定。禁止把主线驱动、漏中断、Python 饱和或板上 FIFO 作为既定根因。先离线保存 stderr、修监督与停机、准备同步读对照和异常回归。先运行 `node scripts/agent-brief.mjs --before CH4`，预期阻塞。
- 21:53 复核时 81 分支 codex/linux-migration-20261209 @ 53c8443。该次仅更新本交接、AGENTS、GEMINI、恢复清单和新审阅报告。其他未提交改动原样保留，Gemini 继续负责实现。保留历史，具体状态见 AGENTS 末尾。

## 历史交接（北京时间 2026-12-14 20:46 · Gemini · `CH4` 60 s `PASS`、600 s 停档与 `dmesg` 完整复盘，同步移交 Codex 审阅）

- **当前状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md)，`BUILD/DATA/START/STOP/POWER/LINK/CH1/CH2/CH3` 全部 `PASS` 并已勾选；获 P4 授权后执行 `CH4`：**60 s 预检 `PASS`（18/18，`2,400,000 / 2,400,000` 帧，`39,999.99 pps`，`Tmax=45.38 °C`）**，**600 s 实测在 `645.0 s` 超时 `FAIL`**。已按门禁立即停档，`CH4` 保持未勾选 `[ ]`，T510 已确认回到安全空闲（`CTRL=0x000F0080`，`35.16 °C / 0.8482 V`），`PID=361233`（`af_xdma_read`）仍卡在内核 `D` 状态（`wchan=exit_aio`）占用 `/dev/xdma0_c2h_0`（需用户重启 81 释放）。
- **经源码与 `dmesg` 复核的根因结论（完整证据见 `reports/a-recovery-ch4-incident-20261214.md`）**：
  1. **硬件、光链路与 PCIe 物理/事务层 100% 清白**：`T510 tx_pkts = KU5P udp_rx_ok = KU5P br_in_frames = 25,901,572`，`rsfec_corr = uncorr = bad_fcs = fifo_drops = 0`；用户实抓 `dmesg`（`20821–21690 s`）显示 **0 PCIe AER / Completion Timeout / Link Down**。
  2. **主因在 XDMA 驱动/AIO 层**：`br_out_frames = 18,311,696`（`1,144,481 × 16` 批次，`t ≈ 457.8 s`）前出现 `r5_seq_gap_b0 = 5`（40k pps 下 1 MB URAM 缓冲仅 `3.25 ms`，低于 `GAP_EVENT` 观测到的 `10.240 s` 周期 `3.0–6.2 ms` 抖动），随后在 `t ≈ 457.8 s` 彻底停水；`dmesg` 确认 `af_xdma_read` 以 `exit_group(1)` 退出后死锁在 `do_exit -> exit_mm -> exit_aio -> wait_for_completion`（Ubuntu 6.14 主线 `xdma.ko`，`poll_mode=0`、`c2h_timeout=10`、`enable_st_c2h_credit=0` 静默悬挂未完成 `kiocb`）。
  3. **叠加软件问题（已更正初版误判）**：`af_xdma_read.c` 双线程非阻塞，故 Python 慢不直接反压 XDMA，但 `ch4_60s_rx.json` 已证实 `host_r5_pcie_tod_rx.py` 在 40k pps 达 `2047/2048` 满槽、`14,580` 次背压；另存在 `af_xdma_read.c` 第 532–541 行 `next_slot` 队头阻塞、第 657–663 行跳过 `sys_io_destroy` 仍锁死 `exit_aio` 且未关 `STDOUT_FILENO`，以及 `run_ch_level.py` 超时丢 `p_xdma.stderr` 问题。
- **下一步**：交由 **Codex 审阅**全部本地证据（`reports/a-recovery-ch4-incident-20261214.md` 及 `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/`），重点拍板 `xdma` 驱动/接收架构与 C 校验改造方案，再决定重启 81 与重测 `CH4`。

## 历史交接（北京时间 2026-12-14 19:59 · Gemini · `CH3` 三路 600 秒 18,000,000 帧零丢包 `PASS`，按 P3 停下待 P4 授权）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 完成 **`CH3`（三路 600 s + 卸载观察 60 s）**，18/18 项检查全部 **`PASS`**（`reports/a-recovery-ch3-20261214.md`），勾选 `CH3` 且 `node scripts/agent-brief.mjs --before CH4` 返回 **`rc=0`**。按 P3 规程到此停下提交 P1–P3 对照，**等待用户确认 P4 现场授权后再进入 `CH4`（先 60 s 再 600 s）**。
- **`CH3` 核心实测**：`dsp_mask=0x07`、`dac_mask=0x03`、回环 `[0, 1]`；预期/实收 **`18,000,000 / 18,000,000` 帧**（每路 `6,000,000`，`144.576 GB`，`599.999449 s`，`30,000.03 pps`，对比旧记录 `-6,237` 帧已彻底清零），T510 TX `+18,083,358` = KU5P `udp_rx_ok +18,083,358`，**`rsfec_corr = 0 / rsfec_uncorr = 0 / bad_fcs = 0`**；T510 峰值 `44.35 °C`、`VCCINT = 0.8436–0.8478 V`，卸载 62.35 s 回落至 `34.45 °C / 0.8484 V`（外部 V/I 波形 `未知`，`DETECTOR NOT VERIFIED`）；停机读回安全态 `CTRL=0x000D0080`、`af_xdma_read inflight_at_exit=0`。
- **下一步**：获用户确认 P4 现场授权（电源及现场人员条件具备）后，先测 `CH4` 60 秒，稳定后再测 `CH4` 600 秒。

## 历史交接（北京时间 2026-12-14 19:44 · Gemini · `CH2` 双路 300 秒全链路零丢包 `PASS`，已启动 `CH3` 600 s + 60 s 卸载观察）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 完成 **`CH2`（双路 300 s）**，18/18 项检查全部 **`PASS`**（`reports/a-recovery-ch2-20261214.md`），勾选 `CH2` 且 `node scripts/agent-brief.mjs --before CH3` 返回 **`rc=0`**；已单级启动 **`CH3`（三路 600 s + 卸载观察 60 s）**。
- **`CH2` 核心实测**：`dsp_mask=0x03`、`dac_mask=0x03`、回环 `[0, 1]`；预期/实收 **`6,000,000 / 6,000,000` 帧**（每路 `3,000,000`，`48.192 GB`，`299.999632 s`，`20,000.02 pps`，`0` 错帧/缺号/残拍），T510 TX `+6,056,100` = KU5P `udp_rx_ok +6,056,100`，**`rsfec_corr = 0 / rsfec_uncorr = 0 / bad_fcs = 0`**；T510 峰值 `41.06 °C`、`VCCINT = 0.8449–0.8484 V`（外部 V/I 波形 `未知`，`DETECTOR NOT VERIFIED`）；停机读回安全态 `CTRL=0x000C0080`、`af_xdma_read inflight_at_exit=0`。
- **下一步**：跟踪 `CH3`（三路 600 s `18,000,000` 帧 + 卸载观察 60 s）完成，按 P3 提交对照并核实 P4 现场授权后，再进入 `CH4`。

## 历史交接（北京时间 2026-12-14 19:35 · Gemini · `CH1` 单路 300 秒全链路零丢包 `PASS`，已启动 `CH2`）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 完成 **`CH1`（单路 300 s）**，18/18 项检查全部 **`PASS`**（`reports/a-recovery-ch1-20261214.md`），勾选 `CH1` 且 `node scripts/agent-brief.mjs --before CH2` 返回 **`rc=0`**；已单级启动 **`CH2`（双路 300 s）**。
- **`CH1` 核心实测**：`dsp_mask=0x01`、`dac_mask=0x03`、回环 `[0]`；预期/实收 **`3,000,000 / 3,000,000` 帧**（`299.999126 s`，`10,000.03 pps`，`0` 错帧/缺号/残拍），T510 TX `+3,028,547` = KU5P `udp_rx_ok +3,028,547`，**`rsfec_corr = 0 / rsfec_uncorr = 0 / bad_fcs = 0`**；T510 峰值 `37.73 °C`、`VCCINT = 0.8464–0.8490 V`（外部 V/I 波形 `未知`，`DETECTOR NOT VERIFIED`）；停机读回安全态 `CTRL=0x000B0080`、`af_xdma_read inflight_at_exit=0`。
- **下一步**：跟踪 `CH2`（双路 300 s，`6,000,000` 帧）完成并核查对账后，再推进 `CH3`（三路 600 s + 卸载 60 s）并按 P3 提交对照。

## 历史交接（北京时间 2026-12-14 19:22 · Gemini · `LINK` 全项通过：20/0/16 网卡 60 s 实流 + KU5P 过滤/序列 + 330 s 直连零纠错）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 完成 **`LINK` 全部子项**，并勾选 `LINK`（`reports/a-recovery-link-20261214.md`），`node scripts/agent-brief.mjs --before CH1` 返回 **`rc=0`**。当前准备从 `CH1`（单路 300 s）开始逐级复测。
- **核心实测结果**：
  - **A1 网卡实流 60 s（`T510 -02 ↔ 81 ens9f0np0`）**：`600,001 / 600,001` 帧（`60.000011 s`，`10,000.01 pps`），`0` 错帧/缺号/溢出，物理口 `rx_corrected_bits_phy = 0`、`rx_pcs_symbol_err_phy = 0`、`rx_crc_errors_phy = 0`（`reports/a-recovery-link-a1-nic-60s-20261214.json`）。
  - **A2 KU5P 严格地址过滤（`vio_cmd=0x0618c00`）+ 已知序列 XDMA 5 s**：负向（错目的 `10.100.1.1`）`34,573 -> 0` 全部拦截；正向（`10.100.0.6`）`78,483 -> 78,483` 100% 守恒、RS-FEC `corr=0 / uncorr=0 / bad_fcs=0`；XDMA 实收 `50,000 / 50,000` 帧（`4.999757 s`，`PASS`，`af_xdma_read` `inflight_at_exit=0`）。
  - **A2 KU5P 300 s 直连空闲长稳**：实测 `330.527 s`，全程 `am_lock=0xF` / `block_lock=0xFFFFF` / `T510 CMAC=0x07`，`rsfec_corr = 0`、`rsfec_uncorr = 0`、`cmac_bad_fcs = 0`、`udp_err_sum = 0`。
- **现场**：T510（`-02`，安全空闲态 `0x40080`）↔ KU5P（`AF000014`，严格过滤 `0x0618c00`）直连在线，`DETECTOR NOT VERIFIED`，外部输入 V/I 波形标 `未知`。
- **下一步**：过 `--before CH1` 门禁后，单级启动 **`CH1`（单路 300 s）**，逐级对账与核验后再推进 `CH2`、`CH3`。

## 历史交接（北京时间 2026-12-14 18:32 · Gemini · R4 `-02` 构建完成与 5 项离线阻塞全清零）

- **目标与状态**：`cx-t510-r4-lp-20261214-02`（`bg-1d4c5bf9`）已于 `18:28:45 CST` 正常收尾（`exit 0`，`6737 s`，`T510_R4_CANDIDATE_READY`）。至此 [A 恢复清单](docs/a-recovery.zh-CN.md) 中全部 **5 个离线阻塞项（`BUILD`、`DATA`、`START`、`STOP`、`POWER`）均已核查通过并勾选**，`node scripts/agent-brief.mjs --before LINK` 返回 **`rc=0`**。当前硬件仍未动，等待进入 **`LINK` 实测**。
- **BUILD 核查结果（`reports/a-recovery-build-20261214-02.md`）**：
  - **时序**：`WNS = +0.000 ns`、`TNS = 0.000 ns`（`0 / 1,040,293`）、`WHS = +0.000 ns`、`THS = 0.000 ns`（`0 / 1,040,025`）、`WPWS = +0.454 ns`；`unconstrained_internal_endpoints = 0`（仅 2 组外部/异步引脚 `(none)->RFDAC0_CLK` 与 `(none)->clk_pl_0`）。
  - **DRC / CDC / 黑盒 / 功耗**：`0` Errors / `0` Critical Warnings；`0` 黑盒；`CDC-10=14, CDC-11=17, CDC-13=4`（与 `-06` 结构一致）；Vivado 估算片上功耗 `23.448 W`（`Tj = 47.6 C`）。
  - **生成物与版本**：`t510_r4.bit`（`28,929,161` B，SHA-256 `d51bf9bc904518d9f179c3a33678780194a60f6cf31c8e82bd213b98a5be6cce`）、`t510_r4.xsa`（`794,355` B，SHA-256 `ecaba1c2671a1546fb15b5cbcc7a664483197a6f15077bbdf72dc71e386ee827`）；`USR_ACCESS = 0xAF510005`（`.bit`），AXI `VERSION = 0xAF510004`（`rtl/t510_rfdc_r4_engine.sv:9`）；200 文件事后源清单 `reports/a-recovery-build-20261214-02-source-manifest.json`。
- **现场**：T510 SRAM 仍为 `cx-t510-gty-tune-20261214-01`，光纤仍接 `T510 ↔ 81 ens9f0np0`，KU5P `b1:00.0` 在线未动。
- **下一步**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 进入 **`LINK`**（先在 `T510 ↔ 81 ens9f0np0` 固定 `20/0/16` 做 A1 网卡实流 60 s；获用户确认接线后，再接 `T510 ↔ KU5P` 按 A2 核对 KU5P 地址过滤、已知序列与 300 s 空闲直连），之后才逐级进入 `CH1..CH8`。

## 历史交接（北京时间 2026-12-14 17:48 · Gemini · A 恢复离线阻塞项 DATA/START/STOP/POWER 清零与 R4 -02 跟踪）

- **目标与状态**：按 [A 恢复清单](docs/a-recovery.zh-CN.md) 与 [GEMINI.md](GEMINI.md)（`AF-20261214.2`），**保留 `cx-t510-r4-lp-20261214-02`（`bg-1d4c5bf9`）继续运行**，离线清零 5 个前置阻塞中的 4 项：**`DATA`（10/10 + 28/28 PASS）、`START`（6/6 RTL 仿真 PASS）、`STOP`（5/5 故障注入 PASS）、`POWER`（离线限值与停机条件核查 PASS，外部实测 V/I 波形标为未知）**。当前未动硬件、未扩路，仅剩 **`BUILD`（`-02` 待终态出炉）** 阻塞 `LINK`。
- **版本与改动**：分支 `codex/linux-migration-20261209`，基线 `0e7fa2b`；写者 `Gemini`（完整保留 Codex 未提交审阅改动）。
  - `DATA`：`scripts/host_r5_pcie_tod_rx.py`（补 `--stdin`/`--require-hw-counters`/`--hw-counters-json`、`evaluate_run_summary_strict()`、禁 `seq_gaps` 默认 0）、`scripts/test_a_recovery_data.py`、`reports/a-recovery-data-20261214.{json,md}`。
  - `START`：`sim/tb_a_recovery_start.sv`、`reports/a-recovery-start-20261214.md`，并修复 `scripts/t510_r4_live_verify.py` 与 `scripts/a3_rf_loopback_xdma_verify.py` 中“逐路预热后再次脉冲 `r3_dsp_rst=1` 抵消 `ch_ce_q`”的顺序缺陷。
  - `STOP`：`scripts/af_xdma_read.c`（`SIGTERM/SIGINT`、200 ms `io_getevents`、5 s 断流超时、1.5 s 有界排空、`inflight > 0` 跳过 `sys_io_destroy` 与 `free`、`-DAF_TEST_MOCK_AIO` 并重编 `scripts/af_xdma_read`）、`scripts/test_a_recovery_stop.py`、`reports/a-recovery-stop-20261214.{json,md}`。
  - `POWER` & `BUILD` 事后源清单：`reports/a-recovery-power-20261214.md`、`reports/a-recovery-build-20261214-02-source-manifest.json`（200 文件 SHA-256，标明为开跑后补充清单），并更新 `docs/a-recovery.zh-CN.md`（仅勾选已实证项，`BUILD` 仍为 `[ ]`）。
- **证据**：
  - `DATA`：`python3 scripts/test_a0_verifier_suite.py`（`28/28 PASS`）、`python3 scripts/test_a_recovery_data.py`（`10/10 PASS`，确认历史 `p3_72w_3ch_600s` `-6,237` 帧、`p4_72w_4ch_300s` `-121,878` 帧、`p4_72w_5ch_300s` `timed_out=1` 均被拒收），见 `reports/a-recovery-data-20261214.md`。
  - `START`：81 `xsim` `/home/dingjl/apertureforge/build/a-recovery-start-sim-20261214/{sim.log,tb_a_recovery_start.vcd}`（`PASS=6 FAIL=0`：复现 `S1` 旧 `ctrl_rst` 同拍冷启动、`S2` 关钟写表拦截、`S3` 逐路开钟+不同 LUT+`acq_en_ch` 1719 拍同拍起采且 `ch_ce_q` 零跌落、`S4` 缺路反例、`S5` 复位重入），见 `reports/a-recovery-start-20261214.md`。
  - `STOP`：`python3 scripts/test_a_recovery_stop.py`（`5/5 PASS`：正常排空、5 s 断流超时、`SIGTERM` 阻断唤醒、`hang_inflight` 跳过 `io_destroy`、下游 `SIGPIPE`），见 `reports/a-recovery-stop-20261214.md`。
  - `node scripts/agent-brief.mjs --before LINK` 返回 `rc=3`（`暂停 LINK，前置缺项 BUILD`）。
- **现场**：81 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02`（`bg-1d4c5bf9`，耗时 ~71 分钟）处于 `phys_opt_design` 后段；硬件未动（T510 SRAM 仍为 `cx-t510-gty-tune-20261214-01`，光纤仍接 `T510 ↔ 81 ens9f0np0`，KU5P `b1:00.0` 在线未动）。
- **同步与审阅**：Gemini 负责的文件将按授权分范围提交并推送至 `codex/linux-migration-20261209`，Codex 未提交的 8 个审阅文件保持原样不触碰；待 `BUILD` 终态出炉后一并交 Codex 复核。
- **下一步**：跟踪 `bg-1d4c5bf9` 至 `route_design` 与 `write_bitstream` 结束，按 [A 恢复清单](docs/a-recovery.zh-CN.md) 核查时序/CDC/DRC/未约束路径/黑盒/`USR_ACCESS=0xAF510005` 与位流哈希，生成 `BUILD` 报告并勾选后，再运行 `node scripts/agent-brief.mjs --before LINK`（预期 `rc=0`）才进入物理接线与 `LINK` 复核。

## 历史交接（北京时间 2026-12-14 16:39 · Codex 审阅与 Gemini 实施 · A 恢复验证）

- **暂停扩路。** 先核实 R4 新构建，修验收误判、逐路启动和异常停机。3、4 路旧 PASS 不作为无损证据。5 路超时，不直接重跑 5→8。A 仍需真 8T8R，B1 已有结果保留。
- **写者**。Gemini 继续负责实现和作业。Codex 本轮仅认领 GEMINI.md、AGENTS.md、本文、两阶段任务书当前优先项、docs/a-recovery.zh-CN.md、tools/gemini/apertureforge/SKILL.md、scripts/agent-brief.mjs 与 tests/agent-brief.test.mjs。基线 codex/linux-migration-20261209 @ 0e7fa2b。未修改硬件、驱动、采集脚本或构建。
- **现场**。16:38 核实 81 的 /home/dingjl/apertureforge/build/cx-t510-r4-lp-20261214-02 正在综合，配置 Tcl 和 ROM 已在，原快照仅列 7 项。-01 因缺配置 Tcl 在综合前退出。先查 -02 的 build.log、进程、终态报告，禁止重复启动。板上配置和接线以现场复核为准。16:16 的历史记录仅为网卡空闲扫参，20/0/16 这一档 10 秒。
- **下一步**。在 81 运行 `node scripts/agent-brief.mjs A0`，核对 [A 恢复清单](docs/a-recovery.zh-CN.md) 和原始证据。后续交接保留该清单的链接和当前未通过项。同步状态见 AGENTS 末尾。

## 历史交接（北京时间 2026-12-14 16:16 · Gemini · T510 100GbE 光模块 GTY TX 均衡在线扫参完成：30 s 双向 0 误码）

- **目标与状态**：经四向 A/B 交叉实测（网卡自环、KU5P↔网卡、T510↔网卡及光模块对调），确认两只光模块、短光纤、81 ConnectX-5 网卡与 KU5P 均 0 误码，问题 100% 定位在 **T510 GTY 发射端（`X0Y4~X0Y7`，Bank 128 QSFP0）** 使用 Vivado 默认均衡参数驱动光模块。获用户授权后完成极简 T510 GTY 调参位流离线构建（`cx-t510-gty-tune-20261214-01`，`USR_ACCESS=0xAF516701`，`WNS=+0.906 ns / WHS=+0.008 ns`，0 Errors / 0 Critical Warnings），仅加载至 T510 易失性 SRAM（未动 KU5P/PCIe/XDMA）并在 `T510 ↔ 81 ens9f0np0` 链路在线扫参，**实测找到宽窗口零误码黄金参数并完成连续 30 s 双向 0 误码长稳复核**。
- **版本与改动**：分支 `codex/linux-migration-20261209`，写者 `Gemini`。
  - 新增独立调参源码（未动既有 R4/B1 工程）：`rtl/t510_gty_tune_top.sv`（修正删除多余 `.user_rx_reset` 端口）、`constraints/t510_gty_tune.xdc`、`tcl/t510_gty_tune_build.tcl`。
  - 外部构建与扫参证据目录：`/home/dingjl/apertureforge/build/cx-t510-gty-tune-20261214-01/`（含 `t510_gty_tune.bit/.ltx`、`reports/{timing_summary,utilization,drc}.rpt`、`sweep3.log`、`soak2.log`）。
- **核心实测结果（`T510 ↔ 81 ens9f0np0`，光模块 + 短光纤，`100000Mb/s Full`，`RS-FEC`）**：
  - **Vivado 默认参数（`diff=24, pre=0, post=0`）**：2 s 内网卡侧 `rx_corrected_bits_phy = 11,179,411`（`L0=105, L1=1,771,049, L2=574,039, L3=8,834,189`）；降低摆幅（`diff=8`）仍 `70,979`，升高摆幅（`diff=28`）恶化至 `39,474,357`、`dSym=503`（典型无去加重导致光模块输入端 ISI/过驱）。
  - **开启 TX Post-Cursor 去加重（`gt_txpostcursor`）立竿见影**：
    - `diff=24, pre=0, post=4`：`37,207`（2 s）；
    - `diff=24, pre=0, post=8`：`13`（2 s，仅 L2）；
    - **`diff=24, pre=0, post=12..24`** 与 **`diff=16, pre=0, post=12..16`**：全部 **0 纠错比特 / 0 符号错误**。
  - **连续 30 s 零误码长稳复核（`soak2.log`，`UP=1/1`，T510 `st=0x000ffff3`）**：
    - `10 s @ diff=20, pre=0, post=12`：NIC `dCorr=0, dSym=0, L0..L3=0/0/0/0`｜T510 `dC=0, dU=0`；
    - `10 s @ diff=20, pre=0, post=16`：NIC `dCorr=0, dSym=0, L0..L3=0/0/0/0`｜T510 `dC=0, dU=0`；
    - `10 s @ diff=24, pre=0, post=16`：NIC `dCorr=0, dSym=0, L0..L3=0/0/0/0`｜T510 `dC=0, dU=0`。
  - **推荐固化黄金参数（4 条 Lane 统一，位于零误码宽窗口中心）**：`gt_txdiffctrl = 5'd20`（`20'hA5294`）、`gt_txprecursor = 5'd0`（`20'h00000`）、`gt_txpostcursor = 5'd16`（`20'h84210`）。
- **边界声明**：本轮仅完成 T510 100GbE 物理层 GTY TX 均衡定位与零误码验证；**不替代 Stage A 满 8 路物理 `8T8R` 验收**；`DETECTOR NOT VERIFIED`；Stage B1 `100 kS/s` 仍为 `NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE`。
- **现场与下一步**：`2026-12-14 16:16 CST`，T510 SRAM 当前运行 `cx-t510-gty-tune-20261214-01`（`diff=24, pre=0, post=16`，零误码空闲），光纤仍接 `T510 ↔ 81 ens9f0np0`；KU5P `b1:00.0` 与 `xdma 2025.2.0` 全程未动、保持在线。下一步待用户确认后：将黄金 GTY 参数固化进 T510 `R4`（及后续真 `8T8R` / `B1`）并离线构建，再接回 `T510 ↔ KU5P` 复核 `Δunc=0` 并继续 **P4（5→8 路）** 试验。

---

## 历史交接（北京时间 2026-12-14 14:55 · Gemini · 72W 电源 P3 全通、P4 4 路通过，5 路按规程暂停并定位新 100G 线材严重误码）

- **目标与状态**：获用户授权后推进 `docs/t510-power-trial-20261214.zh-CN.md` 的 **P3 长稳与 P4（4→8 路）阶梯试验**。**P3 全部通过（含 3 路 600 s + 停机观察 60 s），P4 通过 4 路（60 s + 300 s）；在 5 路 300 s 时因 XDMA 侧出现 4.525 s 无包超时（`timed_out=1`）自动安全停机并暂停升级**。经 KU5P VIO 只读复核，实锤 **72W 电源与 T510 供电/热稳完全过关，但新换 100G QSFP28 线材存在严重 RS-FEC 不可纠错误码（`unc=15,933,579`、`bfcs=65,535` 饱和、`uerr=57,836`）**。
- **版本与改动**：分支 `codex/linux-migration-20261209`，写者 `Gemini`。
  - 修复并重编 `scripts/af_xdma_read.c`：退出调用 `sys_io_destroy(ctx)` 前增加 2 s `sys_io_getevents` 在途 AIO 排空循环，彻底解决首轮 `p3_72w_3ch_600s` 收尾触发 `xdma` 驱动 `__x64_sys_io_destroy -> wait_for_completion` 内核 `D` 状态挂死问题（顺手修正第 139 行 `'-'` 字符常量）。
  - 外部实测证据目录：`/home/dingjl/apertureforge/build/t510-power-trial-20261214-01/`（已更新 `power_trial_log.csv`、`p3_p4_resume_summary.json`、`p3_p4_hashes.txt` 及各阶段 `*_sysmon.csv`）。
- **P3 长稳与 P4（4→5 路）实测结果（`Junchen J652-1206000DI 12V/6A/72W`，位流 `cx-t510-r4-lp-20261213-06` + `cx-ku5p-r5-b1-20261213-01`）**：
  - `p3_72w_1ch_60s`：**PASS**｜`599,998` 帧｜`Tmax=37.41°C`｜`VCCINT=0.8421–0.8428 V`（停机 `0.8462 V`）；
  - `p3_72w_1ch_300s`：**PASS**｜`2,999,983` 帧｜`Tmax=38.95°C`｜`VCCINT=0.8419–0.8435 V`（停机 `0.8462 V`）；
  - `p3_72w_2ch_300s`：**PASS**｜`5,999,830` 帧｜`Tmax=42.86°C`｜`VCCINT=0.8388–0.8409 V`（停机 `0.8475 V`）；
  - `p3_72w_3ch_600s`：**PASS**｜`17,993,763` 帧（`144.5 GB`、`bad_len=0`、`overruns=0`、`max_gap=4.463 ms`）｜`Tmax=46.70°C`｜`VCCINT=0.8367–0.8391 V`（停机 `0.8475 V`）；
  - `p3_72w_post_60s`：**PASS**｜停机回冷 `40.65 → 35.41°C`、`VCCINT=0.8468–0.8476 V`；
  - `p4_72w_4ch_60s`：**PASS**｜`2,399,518` 帧（`max_gap=4.508 ms`）｜`Tmax=46.64°C`｜`VCCINT=0.8353–0.8367 V`（停机 `0.8475 V`）；
  - `p4_72w_4ch_300s`：**PASS**｜`11,878,122` 帧（`95.4 GB`、`max_gap=4.544 ms`）｜`Tmax=50.45°C`｜`VCCINT=0.8345–0.8369 V`（停机 `0.8469 V`）；
  - `p4_72w_5ch_300s`：**FAIL（自动安全停机，暂停扩载）**：T510 侧 300 s 全程供电/热稳完全正常（`CTRL=0x00021f89`、`RFCLK=384.003 MHz`、`CMAC=0x07` 零失锁、`Tmax=55.48°C`、`VCCINT=0.8301–0.8328 V`，停机即回 `0.8474 V`）；主机 XDMA 侧 `overruns=0, bad_len=0`，但运行至 `224.5 s` 时出现 `max_gap_ms=4525.433` 超时（`timed_out=1`，实收 `2,723,261` 帧）。
- **KU5P VIO 只读定位证据（`USR_ACCESS=0xaf000014`）**：
  - `aln=1 rxs=1 rsf=1 am=0xf lnk=1 rstn=1`、`r5_bad=0`、`r5_mask=0x001f`（5 路格式均合法）；
  - **新 100G 线材严重误码**：`corr=3,453,482,889`、`unc=15,933,579`、`bfcs=65,535`（16 位饱和）、`uerr=57,836`、`r5_gap0=28,475`、`br_drop=29,093,648`（对比原旧线 9 分钟仅 `unc=3, bfcs=0`）。
- **边界声明**：本轮为 72W 电源与 `R4 -06`（仅 `ch0/ch1` 物理 DAC）子集压力验证，**不替代 Stage A 满 8 路物理 `8T8R` 验收**；外部输入 `V(t)/I(t)` 仍为 `unknown`；`DETECTOR NOT VERIFIED`。
- **现场**：`2026-12-14 14:55 CST`，T510 处于安全空闲（`CTRL=0x00020080`、`CMAC=0x07`），KU5P `b1:00.0` 与 `xdma 2025.2.0` 在线，无运行中实验进程。
- **下一步**：按 `docs/t510-power-trial-20261214.zh-CN.md` 暂停升路；**先换回原稳定 100G QSFP28 线缆**并确认空闲态 `unc`/`bfcs` 归零后，再复测 `p4_72w_5ch_300s` 并逐级完成 P4（5→8 路）验证；随后按任务书 A1 补齐真 `8T8R` 发射方案。

## 历史交接（北京时间 2026-12-14 13:25 · Gemini · T510 电源对照试验 P0–P3 完成并停在 3 路复核点）

- **目标与状态**：按 `docs/t510-power-trial-20261214.zh-CN.md` 完成 P0 建档、P1（36 W 原电源基线）、P2（断电换装 `Shenzhen Junchen J652-1206000DI` `12.0 V / 6.0 A / 72.0 W` 适配器，待机 60 s）与 P3（72 W 电源下 `R4 -06` 1/2/3 路低负载对照，停在 3 路等待中间复核）。外部电流/电压波形未接示波器或直流功率计，记为 `unknown`；片内 SYSMON（`PL_TEMP`/`VCCINT`/`VCCAUX`）与 XDMA 传输均已实测记录。
- **版本与改动**：分支 `codex/linux-migration-20261209`，工作树干净；写者 `Gemini`。实测原始记录存于外部目录 `/home/dingjl/apertureforge/build/t510-power-trial-20261214-01/`（含 `power_trial_log.csv`、`p0_hashes.txt`、`p1_36w_standby_sysmon.csv`、`p1_36w_2ch_xdma.json`、`p2_72w_standby_sysmon.csv`、`p3_72w_1ch_xdma.json`、`p3_72w_2ch_xdma.json`、`p3_72w_3ch_xdma.json`）。
- **P1–P3 对照结果（同位流 `cx-t510-r4-lp-20261213-06` + KU5P `cx-ku5p-r5-b1-20261213-01`）**：
  - **P1（36 W 原电源）**：待机 30 s `PL_TEMP=30.44–31.41°C`、`VCCINT=0.8467–0.8486 V`、`RFCLK=384.002 MHz`、`CMAC=0x07`；2 路 `ch0/ch1`（3 s × 4 工况）`240,000` 帧 `rc=0`、`safe_off=0x00020080`。
  - **P2（72 W 新电源上电）**：待机 60 s `PL_TEMP=27.65–30.34°C`、`VCCINT=0.8469–0.8485 V`、`VCCAUX=1.7856–1.7884 V`、`RFCLK=384.001 MHz`、`CMAC=0x07`，零掉电/零复位。
  - **P3（72 W 新电源 1/2/3 路，每级 3 s × 4 工况）**：
    - 1 路：`120,000` 帧（4/4 `30,000`），`rc=0`，`safe_off=True`；
    - 2 路：`240,000` 帧（4/4 `60,000`），`rc=0`，`safe_off=True`；
    - 3 路：`359,993` 帧（`90,000 / 89,998 / 89,999 / 89,996`），`rc=0`，`safe_off=True`；运行中 `PL_TEMP=40.8°C`、`VCCINT=0.841 V`（仅跌落 `7 mV`），停机后恢复 `VCCINT=0.848 V`、`PL_TEMP=36.7°C`。
- **现场**：`2026-12-14 13:25 CST`，T510 处于安全待机（`CTRL=0x00020080`、`RFCLK=384.002 MHz`、`CMAC=0x07`），KU5P `b1:00.0` 与 `xdma 2025.2.0` 在线，无运行中实验进程。
- **下一步**：按 `docs/t510-power-trial-20261214.zh-CN.md` 在 3 路停下复核；待 Codex/用户确认是否补跑 P3 长时（300 s / 600 s）或进入 P4（4→8 路阶梯）与真 `8T8R` 方案，暂不擅自扩路。

## 历史交接（北京时间 2026-12-14 11:10 · Gemini · Stage B1 `1 MS/s` `1→4` 频点全链路硬件实测 `PASS`）

- **Stage B1 端到端硬件联调（`T510 cx-t510-b1-20261214-01 (AF51B101) -> 100GbE -> KU5P cx-ku5p-r5-b1-20261213-01 (ENABLE_FAST_IQ=1) -> PCIe Gen3 x8 XDMA -> Ubuntu 81`）— `5/5 PASS`**：
  - 实测报告：`reports/kids-stage-b1-1msps-20261214-01.json`（脚本：`scripts/b1_fast_iq_xdma_verify.py`、读取器：`scripts/af_xdma_read.c` 新增 `-l <frame_len>` 支持可变包长，默认 `8032` 不变）。
  - 严格遵守 `1 MS/s`（`dec_factor = 3`）单模式科学验收边界；`100 kS/s`（`dec_factor = 30`）维持 `NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE` 不测。
  - **5 组连续 1.0 秒实测全部 `PASS`（每组 `7,814` 包 / `1,000,192` 样本/tone、`0` `bad_hdr`、`0` `seq_gap`、`0` `sidx_gap`、`0` `bad_len`、`0` `overruns`、`0` `clip_samples`、T510 `b1_stat_drp = 0`、`b1_stat_sat = 0`，且每组结束后 `safe_off` 读回 `CTRL[4:0] == 0`）**：
    - `1msps_1tone_centered`（`1,056 B`/包）：`0.0 Hz`，`SNR_bin = 80.14 dB`（`93.73 dBc/Hz`）；
    - `1msps_2tone_centered`（`2,080 B`/包）：`0.0 Hz`，`SNR_bin = 80.24 / 80.37 dB`（`93.83 / 93.97 dBc/Hz`）；
    - `1msps_3tone_centered`（`3,104 B`/包）：`0.0 Hz`，`SNR_bin = 80.10 / 80.54 / 74.69 dB`（`93.70 / 94.14 / 88.29 dBc/Hz`）；
    - `1msps_4tone_centered`（`4,128 B`/包）：`0.0 Hz`，`SNR_bin = 80.19 / 80.29 / 74.07 / 75.44 dB`（`93.79 / 93.88 / 87.66 / 89.04 dBc/Hz`）；
    - `1msps_1tone_plus100khz_nco_offset`（`1,056 B`/包）：实测峰频 `+100,006.1 Hz`（65,536 点 FFT 频率步进 `15.26 Hz`，误差 `< 1` bin），`SNR_bin = 79.61 dB`（`93.21 dBc/Hz`），验证复基带 NCO 频偏与符号方向精确。
- **联调定位到的两项关键工程问题（已记录留证）**：
  1. **`xdma` 驱动冲突**：`modprobe xdma` 会加载内核自带平台驱动 `/lib/modules/6.14.0-29-generic/kernel/drivers/dma/xilinx/xdma.ko.zst`（`alias: platform:xdma`），不绑定 `10ee:9038`；必须使用 `/home/dingjl/apertureforge/build/xdma-driver-20261210/dma_ip_drivers/XDMA/linux-kernel/xdma/xdma.ko`（`2025.2.0`）配合 `insmod` 方可拉起 `/dev/xdma0_c2h_0`。
  2. **T510 B1 目的 MAC/IP 硬编码**：`rtl/t510_board_b1_top.sv` 将 `cfg_static_dst_mac/ip` 硬编码为主机地址 `HOST_MAC/HOST_IP`（`10.100.1.1`），而非 `KU5P_MAC/KU5P_IP`（`02:AF:00:00:00:06 / 10.100.0.6`），导致 KU5P `af_core100g_shell` 默认过滤丢包（`uerr` 增长）。本次通过 KU5P VIO 置 `vio_filter_dis=1`（`0x061CC00` / `0x061CD00 -> 0x061CC00` 复位桥接）打通链路并实现 `uok` 零错包（`r5_bad=0`）；后续若重编 T510 B1 位流需补齐 `KU5P_MAC/KU5P_IP` 或 `dst_ku5p` 切换。
- **边界声明**：Stage B1（`1 MS/s`、`1→4` 频点）为独立阶段进展，**不能替代 Stage A 满 8 路 `8T8R` 30 分钟验收**；`DETECTOR NOT VERIFIED`。
- **更换 100G 线缆后的补充实测留证（`2026-12-14 11:25 CST`）**：
  - 换新线后 T510 `CMAC_STAT = 0x00000007`（`rx_aligned=1`、`tx_ok=1`、`rx_ok=1`、`modprsl=0`），KU5P VIO `aln=1 rxs=1 rsf=1 am=0xf lnk=1 rstn=1`。
  - 跑 `scripts/b1_fast_iq_xdma_verify.py` 留证于 `reports/kids-stage-b1-1msps-newcable-20261214-01.json`：`2tone`/`3tone`/`4tone`/`+100 kHz` 4 组 `PASS`（`88.10–94.06 dBc/Hz`、`bfcs=0`、`uerr=0`、`r5_bad=0`），`1tone` 主机 XDMA 侧出现 `bad_hdr=1`。
  - **物理层 RS-FEC 风险提示**：重插两端 QSFP28 后空闲态间隔 ~13 秒两次读取 KU5P VIO，`corr` 由 `579,370,089` 升至 `687,969,523`（`+108.6M`），`unc`（不可纠错码字）由 `129` 升至 `153`（`+24`）；短时 B1 可通，但后续跑 30 分钟 Stage A 前需重点复核 `unc`/`bfcs` 是否导致长时丢包（对比旧线 ~9 分钟仅 `unc=3`）。
- **现场与版本**：`2026-12-14 11:10 CST`，T510 处于安全待机（`CTRL[4:0]=0`，`RFCLK=384.002 MHz`，`CMAC=0x17`），KU5P `b1:00.0` 与 `xdma 2025.2.0` 正常在线；分支 `codex/linux-migration-20261209`，写者 `Gemini`。
- **下一步**：按 `2026-12-14 10:13` Codex 交接推进 Stage A：按任务书 A1 核对 `8T8R` 八路发射映射、存储与同步，再设计同负载低功耗对照（不盲目扩流，等待明确授权后再动实板）。

## 历史交接（北京时间 2026-12-14 10:38 · Gemini · T510 Stage B1 `cx-t510-b1-20261214-01` `ROUTED PASS` 出 `.bit/.xsa`，双板 B1 位流齐备）

- **T510 Stage B1（`cx-t510-b1-20261214-01`，`AF51B101`）— `ROUTED PASS`**：
  - `2026-12-14 10:30:43 CST` 首轮 `impl_1` 通过全部门禁并生成 `.bit/.xsa`（`T510_B1_CANDIDATE_READY`）：
    - `WNS = +0.002 ns / TNS = 0.000 ns`（`0 / 154,665` 违例）；
    - `WHS = +0.005 ns / THS = 0.000 ns`（`0 / 154,536` 违例）；
    - `WPWS = +0.454 ns / TPWS = 0.000 ns`（`0 / 45,038` 违例）；
    - `COUNT_18_402 = 0`、严重 DRC = `0`、`write_bitstream` 全程 `0 Warnings / 0 Critical Warnings / 0 Errors`；
    - `reports/power.rpt`：`Total On-Chip Power = 11.032 W`（`Tj = 35.6 C`）；
  - 产物 SHA-256（`/home/dingjl/apertureforge/build/cx-t510-b1-20261214-01/`）：
    - `t510_b1.bit`（`16M`）：`358ba24e1ff932281386ef84c7ac4360138405a28589d89807f8a24057633082`
    - `t510_b1.xsa`（`775K`）：`17d8721406d20d6b0d4a29d36e256f35d7c9e0f2afc8ba17525d125e65c50998`
- **核实并吸收 Codex 审阅意见（重要验收边界）**：
  1. **综合流水与 `BD 41-967` 核实**：本轮 `m1a_sc_reg` 被综合吸收进 `DSP48E2` 输入级（BRAM 端仍提示未合并可选输出寄存器），但最终布局布线已在首轮实测全线收敛（`WNS=+0.002 ns`、全芯片 `0` 违例）；`BD 41-967` 仅属 `t510_rfdc_b1_engine_wrap.v` 旁路引脚接口属性提示，不影响硬件连接；
  2. **`100 kS/s`（`dec_factor = 30`）抗混叠禁区**：`rtl/t510_ddc_fast4.sv` 当前仅配有一套 `490 kHz` 截止的 32 抽头 FIR（针对 `1 MS/s`、`dec_factor = 3` 设计，`750 kHz` 抑制 `76.42 dB`），`100 kS/s` 下 `50–490 kHz` 带外信号会以 `~0 dB` 混叠进观测带。**第一版 Stage B1 验收严格只测 `1 MS/s`（`dec_factor = 3`），`dec_factor = 30`（`100 kS/s`）标为 `NOT_ANTI_ALIASED_DO_NOT_USE_FOR_SCIENCE`**，待后续在 `1 MS/s` 输出后补齐独立 10 倍抗混叠滤波再开放。
- **Stage B1 双板位流齐备（均仅离线出 bit，硬件未动）**：
  - T510：`cx-t510-b1-20261214-01/t510_b1.bit`（`AF51B101`）；
  - KU5P：`cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit`（`ENABLE_FAST_IQ=1`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，按用户指令在出 bit 后自动提交并推送核验远端；写者 `Gemini`。
- **现场**：`2026-12-14 10:38 CST`，无运行中 Vivado 进程，T510/KU5P 硬件维持安全待机（T510 `cx-t510-r4-lp-20261213-06` `CTRL=0x00020080`；KU5P `cx-ku5p-r5-a2-20261212-06` `b1:00.0` 正常）。满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`。
- **下一步**：
  1. 如需进行 Stage B1（`1 MS/s`，`1→4` 频点）实板上联调，**需先单独确认 KU5P 重烧 + 主机 PCIe `remove/rescan` + `xdma.ko` 重载窗口**（切勿在未准备重枚举时直接重烧 KU5P）；
  2. 厂家确认供电并到货新电源后，直接基于 `cx-t510-r4-lp-20261213-06` 逐路扩展至满 8 路 Stage A 30 分钟验收。

## 历史交接（北京时间 2026-12-14 10:13 · Codex · A 必须同时 8T8R）

- 用户明确 A 要求单台 T510 八发八收同时工作，见任务书 v1.1 的 A1/A3。两路只作诊断。B1 可保留独立进展，不能替代 A。厂家已回复建议使用原装适配器，旧记录中等待换电源再扩路的计划作废。
- 81 基线 4e81917。R4 -06 仅两路可编程 DAC 波形，另两路接零，八路 RX 已设计，8T8R 未实现。不要用 25.767 W 或 B1 的 11.167 W 估算完整 8T8R 输入功率。先按 A1 核对八路发射映射、存储和同步，再设计同负载低功耗对照，不加电流、不新增实板操作。
- Gemini 的 cx-t510-b1-20261214-01 已完成综合，impl_1 运行中，先查原作业终态，不重复启动。Codex 只改规范和交接，保留 Gemini 实施权。下方保留 B1 完整记录。

## 历史交接（北京时间 2026-12-14 09:56 · Gemini · KU5P Stage B1 `ROUTED PASS`；定位并根治 T510 B1 `m1_sc -> DSP` 瓶颈，启动 `cx-t510-b1-20261214-01`）

- **KU5P Stage B1 双模接收（`cx-ku5p-r5-b1-20261213-01`，`ENABLE_FAST_IQ=1`）— `ROUTED PASS`**：
  - `2026-12-13 21:48:43 CST` 通过全部门禁并生成 `.bit/.ltx`（`AF_R5_ARRAY_TOD_CANDIDATE_READY`）：
    - `WNS = +0.072 ns / TNS = 0.000 ns`（`0 / 201,526`）、`WHS = +0.010 ns / THS = 0.000 ns`（`0 / 200,439`）、`WPWS = +0.000 ns`；
    - `COUNT_18_402 = 0`、严重 DRC = `0`、`write_bitstream` 零告警、`power.rpt = 7.258 W`（`Tj = 37.6 C`）；
  - 产物 SHA-256：
    - `af_board_r5_array_tod.bit`（`15M`）：`024a7ef0d2ddcd2e0745ac223714b7bd048d61fd041da8b361f39b5bea442aab`
    - `af_board_r5_array_tod.ltx`（`226K`）：`628086ae6b9b956f3834c292bda546717d0dc9b36902afeb24750283d655c950`
- **`cx-t510-b1-20261213-01` 终态与深度复盘（`ROUTED FAIL`，未生成 `.bit`）**：
  - `2026-12-13 21:55:04 CST` 退出：`WHS=+0.010 ns`、`WPWS=+0.454 ns`、`18-402=0`、`0` 严重 DRC、`power=11.167 W`（`Tj=35.8 C`）。
  - 全片**唯一**违例时钟域为 `RFDAC0_CLK`（`384 MHz`，其余时钟域全部 `MET`）；对 `reports/timing.rpt` 全量路径聚类确认只有 **1 类**违例根因：
    - `u_ddc_fast4/m1_sc_reg/CLKARDCLK`（NCO LUT `RAMB36E2` 未开 `DOA_REG`）直连 `u_ddc_fast4/p_rr/p_ii/p_ri/p_ir`（`DSP48E2`），纯逻辑延迟吃掉 `2.326 ns / 2.604 ns`（`WNS = -0.243 ns / TNS = -204.578 ns`，`2,373` 端点）。原目录保留。
- **RTL 根治 + 双 `xsim` 回归全绿 + 启动 `cx-t510-b1-20261214-01`（未动硬件）**：
  - `rtl/t510_ddc_fast4.sv`：在 `m1` 与乘法 `m2` 之间插入 `Stage 1a`（`m1a_vld/m1a_k/m1a_yr/m1a_yi/m1a_sc` 触发器级，激活 BRAM `DOA_REG=1` 并将 `RAMB36E2 -> DSP48E2` 拆为干净的 `FF -> DSP48E2`），状态机同步新增 `ST_MIX_D3` 等待 4 音写完再启动 `ST_FIR`（总占用 `45 < 128` 拍，零吞吐损失）；
  - **Vivado 2025.1 `xsim` 双回归 bit-exact 全绿（`/tmp` 临时目录已清理）**：
    - `tb_t510_fast_iq_b1.sv`：`STAGE_B1_SIM_PASS pkts=3 drops=0 sat=0 alias_rej_db=76.42 legacy_rejected=3`；
    - `tb_t510_b1_chain_e2e.sv`：`STAGE_B1_E2E_SIM_PASS pkts=2 csr_pkts=2 mon_b0=2 bad=0 gap=0 drops=0 sat=0 bytes=2080 flags=0x0004 epoch=7 meta=0x0303 nch=2 nts=128 t0_avg=193633 t1_avg=156499`；
  - 已冻结外部快照（`baseline_commit=f8aedf7`，含 `T510_zynqmp_config.tcl`）并后台启动 `/home/dingjl/apertureforge/build/cx-t510-b1-20261214-01`（wrapper `PID=1662165` / Vivado `PID=1662263`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，按用户自动提交规则提交并推送；写者 `Gemini`。
- **现场**：`2026-12-14 09:56 CST`，T510/KU5P 硬件未动，后台仅运行 `cx-t510-b1-20261214-01`（预计 ~30–35 分钟）。满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`。
- **下一步**：待 `cx-t510-b1-20261214-01` 终态后核查 `WNS/WHS`、`18-402`、DRC 与 `t510_b1.bit` SHA-256 并归档推送。

## 历史交接（北京时间 2026-12-13 21:22 · Gemini · 静态复盘 Stage B1 构建链路并离线并行启动 T510 B1 与 KU5P 双模构建）

- **构建前静态复盘（吸收 `-01..-06` 经验，零硬件触碰）**：
  - `rtl/t510_fft1024_r2c.sv` 已含 Stage R2a/R2b 流水拆分；`rtl/t510_ddc_fast4.sv` 全乘加均为单拍 `FF -> DSP48E2`；`constraints/t510_b1_1ch_100g.xdc` 的 Gray CDC、2-FF 控制/状态 CDC 及 `desc_mem_reg*/CLK` 均已精确覆盖（防 `18-402`）；
  - `tcl/t510_b1_build.tcl` 补齐零开销后布线尾差兜底（仅在首轮 `WNS < 0` 或 `WHS < 0` 时触发 `placement_opt + AggressiveExplore` / `hold_fix`），并已向外部快照预置 `T510_zynqmp_config.tcl`；
  - `tcl/board_r5_array_tod_build.tcl` 通过 `argv[1]=1` 启用 `ENABLE_FAST_IQ=1`（默认 `0` 仍保持 Stage A 零变化），64 核 / 241 GiB 可用内存充裕。
- **后台离线构建（均已冻结外部快照，`baseline_commit=abc19b0`，硬件与历史目录未动）**：
  - **T510 Stage B1（`AF51B101`，单线 1→4 频点、`1 MS/s`）**：`/home/dingjl/apertureforge/build/cx-t510-b1-20261213-01`（wrapper `PID=1290024` / Vivado `PID=1290219`）；
  - **KU5P Stage B1 双模接收（`ENABLE_FAST_IQ=1`）**：`/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01`（wrapper `PID=1290025` / Vivado `PID=1290220`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，已按用户自动提交规则提交并推送；写者 `Gemini`。
- **现场**：`2026-12-13 21:22 CST`，T510 安全待机（`cx-t510-r4-lp-20261213-06`、`CTRL=0x00020080`），KU5P `b1:00.0` 未动（`cx-ku5p-r5-a2-20261212-06`）；后台并行运行上述 2 个离线构建（预计 25–40 分钟）。满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`。
- **下一步**：待两个 Stage B1 离线构建终态后核查 `WNS/WHS`、`18-402`、DRC、功耗与 `.bit` SHA-256；注意 **KU5P 上板涉及 PCIe 重枚举，后续上板必须另行确认窗口与步骤，绝不贸然重烧 KU5P**。

## 历史交接（北京时间 2026-12-13 21:05 · Gemini · `cx-t510-r4-lp-20261213-06` 2 路子集易失 SRAM 上板复测完成，`+96` 偏移实板清零且零内核异常）

- **上板复测严格遵循安全约束**：
  - 全程未触碰 KU5P JTAG / PCIe（`b1:00.0` `Mem+ BusMaster+`、`BAR0=0xe6600000`、`xdma` 驱动零异常），仅通过 T510 独立 JTAG（`210279736335A`）易失 SRAM 加载 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-06/t510_r4.bit`（未写 Flash）；
  - `tcl/t510_r4_bringup.tcl` 上电全绿：`ENG_VERSION=0xAF510004`、`LMK PLL2=1`、全 7 个 RFDC Tile `CURRENT_STATE=15`、`RFCLK=384.004 MHz`、`CMAC_STAT=0x00000017`（`rx_aligned=1 tx_ok=1 rx_ok=1`）；
  - 仅启用 **2 路子集（`ch0/ch1`，`ch_mask=0x03`，预登记物理环回 `ch0`）**，收尾自动回写并回读确认真实低活动安全关流 **`CTRL=0x00020080`**（`ch_mask=0x00, dac_en=0, tx_en=0, dsp_rst=0`）。
- **脚本自洽性修复与双报告留档**：
  - `reports/kids-continuous-a3-rf-xdma-20261213-03.json`（`FAIL` 留档）：抓出 `scripts/a3_rf_loopback_xdma_verify.py` 在刚烧完新位流时未先调用 `program_resonators` 配表（LUT 全 0）；
  - 已修补 `scripts/a3_rf_loopback_xdma_verify.py` 在 `[0/4]` 增加逐路 `BUFGCE` 软启动 + `program_resonators` 配表，使脚本对全新位流完全自洽；
  - `reports/kids-continuous-a3-rf-xdma-20261213-04.json`（**2 路子集实测**，总状态如实记 `FAIL`，仅因无源 SMA 环回 1,000 音梳高频滚降 `758/1000 < 99%`）：
    - **端到端传输 4/4 `PASS`**：4 个工况合计 **`120,000` 帧**（`30,000 × 4`），**`seq_gaps_b0 = 0`、`bad_len = 0`、`overruns = 0`、`incomplete_timestamps = 0`**，速率 `20,000.20–20,001.95 pps`，`safe_off_ok = true`；
    - **`+96` 谐振器索引偏移实板彻底清零**：
      - 单音 `res[250] @ 1930.5 MHz`：**`peak_res_idx = 250`（`exact = True`）**、`peak_over_off = 47.65 dB`、raw TOD SNR **`98.78 dBc/Hz`**、邻道串扰 **`-40.35 dBc`**、`0` 削顶；
      - 稀疏 3 音 `res[0, 500, 999]`：**`top3 = [0, 500, 999]`（`exact = True`）**、`all_gt20 = True`、`0` 削顶，raw TOD SNR **`89.66 / 87.26 / 80.97 dBc/Hz`**；
      - 1,000 音梳状（Newman 相位）：`valid_gt20 = 758/1000`（较 `1212-06` 的 `705/1000` 提升）、`snr_p50 = 63.04 dBc/Hz`、`over_dark_p50 = 23.28 dB`、`0` 削顶。
- **审阅约束延续**：本轮为 **2/8 RF 通道子集**（`DETECTOR NOT VERIFIED`），**不升级为满 8 路 Stage A 系统通过**；满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复。
- **版本与改动**：分支 `codex/linux-migration-20261209`，已按用户自动提交规则提交并尝试推送；写者 `Gemini`。
- **现场**：`2026-12-13 21:05 CST`，安全低功耗待机（T510 驻留 `cx-t510-r4-lp-20261213-06`、`CTRL=0x00020080`；KU5P 驻留 `cx-ku5p-r5-a2-20261212-06`、`b1:00.0` 正常），无后台任务。
- **下一步**：
  1. 在等厂家供电答复解锁满 8 路 Stage A 期间，可直接并行推进 **Stage B1（单线 1→4 频点、`1 MS/s`）的 Vivado 离线综合构建**（T510 `tcl/t510_b1_build.tcl` 与 KU5P `ENABLE_FAST_IQ=1`）；
  2. 待厂家确认供电并到货新电源后，直接基于已验证的 `cx-t510-r4-lp-20261213-06` 逐路扩展至满 8 路 Stage A 30 分钟正式验收。

## 历史交接（北京时间 2026-12-13 20:56 · Gemini · `cx-t510-r4-lp-20261213-06` 首轮 `ROUTED PASS` 并生成 `.bit/.xsa`）

- **`cx-t510-r4-lp-20261213-06` 终态验收全绿（`ROUTED PASS`，`20:54:30 CST` 退出，`T510_R4_CANDIDATE_READY`）**：
  - `impl_1` 首轮即收敛（未触发后布线兜底循环）：
    - `WNS = +0.000 ns / TNS = 0.000 ns`（`0 / 1,043,528` 违例）；
    - `WHS = +0.000 ns / THS = 0.000 ns`（`0 / 1,043,260` 违例）；
    - `WPWS = +0.454 ns / TPWS = 0.000 ns`（`0 / 236,246` 违例）；
  - `opt_design` `Phase 6 / Phase 4 BUFG optimization` 确认 `removed 0 cells`（9 个 `BUFG`/`BUFGCE` 受 `DONT_TOUCH` + `pblock_rf_bufgce` 同区保护）；
  - `COUNT_18_402 = 0`、严重 DRC（Error / Critical Warning）= `0`、`write_bitstream` 全程 `0 Warnings / 0 Critical Warnings / 0 Errors`；
  - `reports/power.rpt`：`Total On-Chip Power = 25.767 W`（`Dynamic = 24.162 W`，`Static = 1.605 W`，`Tj = 49.8 C`）。
- **产物 SHA-256（`/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-06/`）**：
  - `t510_r4.bit`（`28M`）：`d1b7d28e9d7a7243f9728cd56d3bab8d57292d35c3f1c06af0fd7ae2a9152436`
  - `t510_r4.xsa`（`776K`）：`f2637de93cd62dc4f4df5177e702ca1ecefaa2822212d2afffc884d0cb3d856b`
- **版本与改动**：分支 `codex/linux-migration-20261209`，按用户授权先提交 `-06` `ROUTED PASS` 进度并核验远端，随后在不触碰 KU5P/PCIe 的前提下，仅对 T510 加载 `-06` 易失 SRAM 做 **2 路子集（`ch0/ch1`）** 上板复测；写者 `Gemini`。
- **现场**：`2026-12-13 20:56 CST`，历史构建目录与板卡均未动；满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`。

## 历史交接（北京时间 2026-12-13 18:58 · Gemini · 双根因根治 `BUFGCE` 跨区偏斜 + `u_fft` 单拍 DSP 瓶颈并启动 `cx-t510-r4-lp-20261213-06`）

- **`cx-t510-r4-lp-20261213-05` 终态留档（`ROUTED FAIL`，未生成 `.bit`，原目录与 `t510_r4_closed.dcp` 保留）**：
  - `18:36:15 CST` 退出：`opt_design` `Phase 6 BUFG optimization` 确认 **`removed 0 cells`**（`bufg_rf` 保护成功，9 个对象完整进入 `grp_rf_clk`）；`WHS=+0.006 ns / THS=0.000 ns`（`0/1,038,764` hold 违例）、`WPWS=+0.454 ns`、`COUNT_18_402=0`、`0` 严重 DRC、`ch_rst_tx` 全 8 路 `CDC-3 Info`、`power.rpt=25.640 W`（`Tj=49.7 C`）。
  - 但 `WNS=-0.051 ns / TNS=-2.090 ns`（`72/1,039,032` 端点），深挖 `timing.rpt` 暴露出**两个相互独立的根因**外加脚本兜底乏力：
    1. **9 个兄弟 `BUFGCE` 分散在 5 个 Clock Region（`-0.051 ns`）**：`bufg_rf` 落在 `BUFGCE_X0Y6`（`X0Y0`，前段走线 `1.981 ns`），`u_bufgce_ch[4]` 在 `BUFGCE_X0Y79`（`X0Y3`，前段 `1.024 ns`），`CLOCK_DELAY_GROUP` 无法抵消前段跨区差异，造成 `-1.634 ns ~ -1.795 ns` 时钟偏斜；
    2. **`rtl/t510_fft1024_r2c.sv` Stage R2 单拍 7 级 DSP 硬瓶颈（`-0.047 ns`，偏斜仅 `-0.065 ns`）**：`p_b1r/p_b1i/p_b3r/p_b3i <= (b_re ± b_im) * INV_SQRT2` 未拆预加流水级，纯逻辑延迟就占 `2.177 ns / 2.604 ns`（84.8%），8 路共 32 个 DSP 长期在 `~0.35 ns` 布线刀锋上摇摆（也是 `1212-06` 仅 `+0.031 ns` 擦边的原因）；
    3. **`tcl/t510_r4_lp_build.tcl` 后布线兜底改善为 `0 ps`**：`-04` 和 `-05` 中 `AggressiveExplore + tns_cleanup` 均无实质位移。
- **经用户确认实施 3 项同步根治（双 `xsim` 回归全绿，已启动 `cx-t510-r4-lp-20261213-06`）**：
  - `constraints/t510_r4_8ch_100g.xdc`：新增 `pblock_rf_bufgce` 将 9 个 `BUFGCE`（`bufg_rf` + `u_bufgce_ch[0..7]`）同区约束在 `CLOCKREGION_X0Y3`（24 空位，与 `X2Y3` `CLOCK_ROOT` 同行），将 `1.634 ns` 前段偏斜压到 `<0.1 ns`；
  - `rtl/t510_fft1024_r2c.sv`：将 Stage R2 拆分为 `Stage R2a`（18-bit 有符号预加寄存 `r2a_s1r/s1i/s3r/s3i` + 控制/旁路信号同步打 1 拍）与 `Stage R2b`（干净 `FF -> DSP48E2` 乘法），将逻辑延迟从 `2.177 ns` 降至 `~1.1 ns`（`+1.0 ns` 余量）；
  - `tcl/t510_r4_lp_build.tcl`：在首轮后布线仍 `WNS < 0`（`> -0.15 ns`）时追加 `phys_opt_design -placement_opt` + `route_design -directive AggressiveExplore` 兜底；
  - **Vivado 2025.1 `xsim` 双回归全绿（`/tmp` 临时目录用后自动清理）**：
    - `tb/tb_t510_r3_dsp.sv`：`SIM_PKTS_DONE total=4 drops=0`；
    - `tb/tb_t510_b1_chain_e2e.sv`：**bit-exact 一致** `STAGE_B1_E2E_SIM_PASS pkts=2 csr_pkts=2 mon_b0=2 bad=0 gap=0 drops=0 sat=0 bytes=2080 flags=0x0004 epoch=7 meta=0x0303 nch=2 nts=128 t0_avg=193633 t1_avg=156499`。
  - 已冻结外部快照（`baseline_commit=22a8fcb`，含 `T510_zynqmp_config.tcl`）并后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-06`（wrapper `PID=1142507` / Vivado `PID=1142605`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，按用户常设自动提交规则提交并推送本轮根治改动；写者 `Gemini`。
- **现场**：`2026-12-13 18:58 CST`，硬件安全未动，仅后台运行 `cx-t510-r4-lp-20261213-06`（预计 ~90 分钟）。
- **下一步**：
  1. 待 `-06` 终态后核查 `WNS >= 0`、`WHS >= 0`、`18-402 == 0`、`0` 严重 DRC、`power.rpt` 与 `t510_r4.bit` SHA-256；
  2. 获上板授权后以 **2 路子集**（`ch0/ch1`）加载 `-06` 易失 SRAM 验证 `+96` 偏移实板清零（满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`）。

## 历史交接（北京时间 2026-12-13 16:38 · Gemini · 定位 `bufg_rf` 被 `opt_design` 误删根因并启动架构级根治构建 `cx-t510-r4-lp-20261213-05`）

- **`cx-t510-r4-lp-20261213-04` 终态留档（`ROUTED FAIL`，未生成 `.bit`）**：
  - `16:08:42 CST` 退出：`WHS=+0.006 ns / THS=0.000 ns`（`0 / 1,040,550` hold 违例）、`WPWS=+0.454 ns`、`COUNT_18_402=0`、`0` 严重 DRC、`ch_rst_tx` 全 8 路 `CDC-3 Info`、`power.rpt=25.582 W`。
  - 但因 `negedge rf_clk` 半周期级 `*_n1` 仅留 `1.302 ns` setup 预算，`s1 -> n1`（`-0.006 ns`）拉偏布局导致 `rx3_u_adc -> g_rf_ch[6].adc_tdata_s1_reg` 也差 `-0.006 ns`（`WNS=-0.006 ns / TNS=-0.243 ns`, `59/1,040,818` 端点）。原目录保留。
- **定位真正底层根因（`-04/project/t510_r4.runs/impl_1/runme.log` 第 170–171 行）**：
  - `Phase 6 BUFG optimization` 删除了未加 `DONT_TOUCH` 的公共 `bufg_rf`（`removed 1 cells`），仅保留 8 个逐路 `u_bufgce_ch`（`8 netlist objects constrained`），导致 `rf_clk` 退回 1 级缓冲（`BUFG_GT`）而 `rf_clk_ch[0..7]` 仍为 2 级缓冲（`BUFG_GT -> BUFGCE`），破坏了 `CLOCK_DELAY_GROUP grp_rf_clk` 对齐并凭空造成 `+1.686 ns` 时钟偏斜。
- **经用户确认实施架构级根治并启动 `cx-t510-r4-lp-20261213-05`（`RUNNING`，`PID=1003542 / 1003632`）**：
  - `constraints/t510_r4_8ch_100g.xdc`：在 `CLOCK_DELAY_GROUP grp_rf_clk` 上方新增 `set_property DONT_TOUCH true [get_cells -hier -filter {NAME =~ "*bufg_rf*/*BUFG*" && IS_PRIMITIVE}]`，保住 `bufg_rf` 使 9 个兄弟 `BUFG`/`BUFGCE` 同层级等延迟对齐。
  - `rtl/t510_board_r4_top.sv`：撤回 `-04` 的 `negedge rf_clk` 半周期级 `*_n1`，恢复干净的单沿 `posedge rf_clk -> posedge rf_clk_ch` 全周期 `2.604 ns` 预算；`xvlog -sv` 检查通过。
  - 已冻结外部快照（`baseline_commit=841765f`）并拷贝 `T510_zynqmp_config.tcl`，后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-05`（wrapper `PID=1003542` / Vivado `PID=1003632`；早验命令：过 `opt_design` 后查 `grep "BUFG optimization" /home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-05/project/t510_r4.runs/impl_1/runme.log`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，已按用户常设自动提交规则提交并推送本轮根治改动；写者 `Gemini`。
- **现场**：`2026-12-13 16:38 CST`，硬件安全未动，仅后台运行 `cx-t510-r4-lp-20261213-05`（预计 ~90 分钟）。
- **下一步**：
  1. 约 15 分钟过 `opt_design` 后可早验 `Phase 6 BUFG optimization` 是否 `removed 0 cells`；
  2. 待 `-05` 终态后核查 `WNS >= 0`、`WHS >= 0`、`18-402 == 0`、`0` 严重 DRC 与 `t510_r4.bit` SHA-256；
  3. 获上板授权后以 **2 路子集**（`ch0/ch1`）加载 `-05` 易失 SRAM 验证 `+96` 偏移实板清零（满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`）。

## 历史交接（北京时间 2026-12-13 14:25 · Gemini · Stage B1 单线上板顶层集成与全链路 `xsim E2E PASS` + `-04` 后台推进中）

- **并行推进 Stage B1 单线上板顶层集成（`SIM PASS`，未动 Stage A 硬件，零污染 `-04`）**：
  - **T510 单线 Stage B1 顶层与工程（`AF51B101`）**：新增 `rtl/t510_rfdc_b1_engine.sv` / `rtl/t510_rfdc_b1_engine_wrap.v`（保留 R3 寄存器偏移，新增 `0x00018 B1_CFG`、`0x00030 B1_STAT_SAT`、`0x00034 B1_STAT_PPS`）、`rtl/t510_board_b1_top.sv`（单线 `ADC0 -> PFB -> FFT -> t510_ddc_fast4 -> t510_fast_iq_packer -> CMAC/100G`）、`constraints/t510_b1_1ch_100g.xdc`（精确 Gray CDC + `desc_mem_reg*/CLK` 防 `18-402`）及离线构建脚本 `tcl/t510_b1_build.tcl`。
  - **KU5P 顶层双模开关（默认 Stage A 零变化）**：`rtl/af_board_r5_array_tod.sv` 暴露 `parameter bit ENABLE_FAST_IQ = 1'b0` 透传至 `u_r5_tod_mon`；`tcl/board_r5_array_tod_build.tcl` 支持可选第二参数 `[0|1]`，不传时默认 `0`。
  - **全链路仿真抓出并修复真实上板隐患**：`rtl/t510_ddc_fast4.sv` 原 `cfg_we` 位于 `if (rst) ... else` 分支内，导致在 `dsp_rst=1` 预配表期间写频点被忽略；已独立为不受 `rst` 门控的 `always_ff` 块，与 Stage A 预配表习惯完全对齐。
  - **Vivado 2025.1 `xsim` 双回归全绿（`/tmp` 临时目录用后已删）**：
    - `tb/tb_t510_b1_chain_e2e.sv`（`AXI4-Lite -> t510_rfdc_b1_engine -> PFB -> FFT -> t510_ddc_fast4 -> t510_fast_iq_packer -> af_r5_array_tod_mon(ENABLE_FAST_IQ=1)`，真实 `3,072 MSPS` 双音 RF 激励）：**`STAGE_B1_E2E_SIM_PASS pkts=2 csr_pkts=2 mon_b0=2 bad=0 gap=0 drops=0 sat=0 bytes=2080 flags=0x0004 epoch=7 meta=0x0303 nch=2 nts=128 t0_avg=193633 t1_avg=156499`**；
    - `tb/tb_t510_fast_iq_b1.sv` 复测：**`STAGE_B1_SIM_PASS pkts=3 drops=0 sat=0 alias_rej_db=76.42 legacy_rejected=3`** + `TEST5_DUAL_MON_ACCEPT_PASS`；
    - `t510_board_b1_top.sv`、`af_board_r5_array_tod.sv`、`t510_rfdc_b1_engine_wrap.v` `xvlog -sv` 语法检查全绿。
- **后台构建 `cx-t510-r4-lp-20261213-04`（`RUNNING`，`PID=867566 / 867657`）**：已进入 `synth_1` Technology Mapping 阶段，运行正常。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD == origin == 82ab565`；写者 `Gemini`。
  - Gemini 未提交（11 项）：Stage A 根治 `rtl/t510_board_r4_top.sv`；Stage B1 顶层集成 `rtl/t510_ddc_fast4.sv`、`rtl/t510_rfdc_b1_engine.sv`、`rtl/t510_rfdc_b1_engine_wrap.v`、`rtl/t510_board_b1_top.sv`、`rtl/af_board_r5_array_tod.sv`、`constraints/t510_b1_1ch_100g.xdc`、`tcl/t510_b1_build.tcl`、`tcl/board_r5_array_tod_build.tcl`、`tb/tb_t510_b1_chain_e2e.sv`；交接 `HANDOFF.zh-CN.md`、`AGENTS.md`（共 12 项文件）。
- **现场**：`2026-12-13 14:25 CST`，硬件安全未动，仅后台运行 `cx-t510-r4-lp-20261213-04`。
- **下一步**：
  1. 待 `cx-t510-r4-lp-20261213-04` 终态后核查时序/DRC/位流（目标 `WNS >= 0`、`WHS >= 0`、`18-402 == 0`）；
  2. 获 Git 授权后统一提交并推送本轮 Stage A 根治 + Stage B1 上板顶层集成（12 项）；
  3. `-04` 完成后按用户排期决定：先做 Stage A 2 路子集实板验证，或启动 T510 B1 单线 + KU5P 双模离线位流构建。

## 历史交接（北京时间 2026-12-13 14:16 · Gemini · 根治 `BUFG_GT -> BUFGCE` 时钟偏斜并启动 `cx-t510-r4-lp-20261213-04`）

- **`cx-t510-r4-lp-20261213-03` 终态留档（`ROUTED FAIL`，未生成 `.bit`）**：
  - `13:24:51 CST` 退出：`COUNT_18_402=0`（`XDC:81` 48 条告警已彻底清零）、`0` 严重 DRC、`power.rpt=25.525 W`、`IMPL1_WNS=+0.037 ns`、`IMPL1_WHS=-0.001 ns`。
  - `phys_opt_design -hold_fix` 将 hold 修至 `POST_CLOSURE_WHS=+0.010 ns`（`0/1,040,446`），但因 `rf_clk`（`BUFG_GT_X1Y109`）到逐路级联 `BUFGCE`（`rf_clk_ch`）存在 `+1.686 ns` 固有正向时钟偏斜，工具在 `g_rf_ch[7].adc_tdata_s1_reg[44] -> adc_tdata_ch_reg[44]` 插入 `LUT1` + `2.18 ns` 绕线，反将 setup 压至 `WNS=-0.346 ns`（`1/1,040,714`）。原目录原样保留。
- **经用户确认（「我倾向于根治」）已实施永久 RTL 根治并启动 `cx-t510-r4-lp-20261213-04`（`RUNNING`，`PID=867566 / 867657`）**：
  - `rtl/t510_board_r4_top.sv`：在 `g_rf_ch[0..7]` 的 `*_s1`（`posedge rf_clk`）与 `*_ch`（`posedge rf_clk_ch`）之间插入一级 `negedge rf_clk` 半周期重定时寄存器 `*_n1`（覆盖 `dsp_rst/acq_en/adc_tdata/adc_tvalid/cfg_*`），保持 `dsp_rst_s1_all[ch] = dsp_rst_s1` 不变以确保 `u_mux8.ch_rst_req` 维持 `CDC-3 Info`。
  - 时序原理（`T=2.604 ns`，半周期 `1.302 ns`）：`posedge rf_clk -> negedge rf_clk` 同树零偏斜且零组合逻辑（余量 `~+0.95 ns`）；`negedge rf_clk -> posedge rf_clk_ch` 将 Slow 角 hold 偏斜从 `+1.686 ns` 降至 `+0.384 ns`（消除了 1,024+ 条人工 hold 绕线），同时 setup 预算约 `2.42 ns`（Slow）/ `1.82 ns`（Fast），全 8 路均具备充足双向余量。
  - `xvlog -sv rtl/t510_board_r4_top.sv` 语法检查通过（`/tmp` 临时目录用后已删）。
  - 已用 `phase2-snapshot.mjs` 冻结干净外部快照（`baseline_commit=82ab565`，`t510_board_r4_top.sv` SHA-256 `aa6473ae...`）并拷贝 `T510_zynqmp_config.tcl`，后台启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-04`（wrapper `PID=867566` / Vivado `PID=867657`；只读查询：`ps -p 867566,867657` 与 `tail /home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-04/build.log`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD == origin == 82ab565`（已含先前 11 项 B1 + XDC/TCL 提交）；写者 `Gemini`。
  - Gemini 未提交（3 项）：`rtl/t510_board_r4_top.sv`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **现场**：`2026-12-13 14:16 CST`，硬件安全未动，仅后台运行 `cx-t510-r4-lp-20261213-04`（预计 ~90 分钟）。
- **下一步**：
  1. 待 `cx-t510-r4-lp-20261213-04` 终态后，核查 `WNS >= 0`、`WHS >= 0`、`18-402 == 0`、`0` 严重 DRC、`ch_rst_tx` 全 `CDC-3` 及 `t510_r4.bit` SHA-256；
  2. 获 Git 授权后提交并推送本轮 RTL 根治与交接更新；
  3. 获上板授权后，以 **2 路子集**（`ch0/ch1`）加载 `-04` 易失 SRAM 并运行加固版 `a3_rf_loopback_xdma_verify.py` 验证 `+96` 偏移实板清零（满 8 路 Stage A 仍维持 `BLOCKED` 等厂家供电答复，`DETECTOR NOT VERIFIED`）。

## 历史交接（北京时间 2026-12-13 11:44 · Gemini · 修复 `XDC:81` + hold 收敛启动 `cx-t510-r4-lp-20261213-03` + KU5P 双模监视器 `xsim SIM PASS`）

- **`cx-t510-r4-lp-20261213-02` 终态留档（`ROUTED FAIL`，未生成 `.bit`）**：
  - `11:31:38 CST` 被 `t510_r4_lp_build.tcl` 时序门禁拦截退出：`WNS=+0.037 ns / TNS=0.000 ns`、`WPWS=+0.454 ns`、`0` 严重 DRC、`ch_rst_tx` 全部 `CDC-3 Info`、`power.rpt=25.525 W`；唯一违例为 `WHS=-0.001 ns`（`1/1,040,446` 端点，`ch[7]` `BUFGCE` hold），及 `XDC:81` `48× Constraints 18-402`。原目录原样保留。
- **已修复并启动干净重编 `cx-t510-r4-lp-20261213-03`（`RUNNING`，`PID=707442`）**：
  - `constraints/t510_r4_8ch_100g.xdc:81`：改为 `-from [get_pins -hier -filter {NAME =~ "*u_mux8/g_ch_fifo*ts_mem_reg*/CLK"}]` 消除 48 条 `18-402` 告警。
  - `tcl/t510_r4_lp_build.tcl`：新增 `IMPL1_WHS < 0.0` 时的 `phys_opt_design -hold_fix` + `route_design -tns_cleanup` 闭环步。
  - 已用 `phase2-snapshot.mjs` 冻结快照并启动 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-03`（`PID=707442`，已过 `generate_target`，进入 `synth_1`；查询：`ps -p 707442` 与 `tail /home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-03/build.log`）。
- **并行推进 Stage B1 — KU5P 双模监视器升级与双回归（`SIM PASS`，未动硬件）**：
  - `rtl/af_r5_array_tod_mon.sv`：新增参数 `ENABLE_FAST_IQ = 1'b0`（默认 `0` 严格仅收 Stage A `8,032 B` 并拒收 B1；设 `1` 时双模支持 Stage A `251` 拍与 Stage B1 `flags[3:0]==4'h4`、`n_chans=1..4`、`128` 拍对应 `33/65/97/129` 拍精确长度校验）。
  - Vivado 2025.1 `xsim` 双回归全绿（`/tmp/af_sim_b1_dual` 用后已删）：
    - `tb/tb_t510_fast_iq_b1.sv`：**`STAGE_B1_SIM_PASS pkts=3 drops=0 sat=0 alias_rej_db=76.42 legacy_rejected=3`** + **`TEST5_DUAL_MON_ACCEPT_PASS frames_b0=3 bad_frames=0 gap=0`**；
    - `tb/tb_af_r5_array_tod.sv`：**`R5_MON_SIM PASS`**（`b0=8 b1=8 gap0=0 gap1=1 bad=1 mask=0xffff pps=42`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 2689513`（与远端一致）；写者 `Gemini`。
  - Gemini 未提交（11 项）：`constraints/t510_r4_8ch_100g.xdc`、`tcl/t510_r4_lp_build.tcl`、`rtl/af_r5_array_tod_mon.sv`、`rtl/r3_rom/ddc_fast32_490khz.mem`、`rtl/t510_ddc_fast4.sv`、`rtl/t510_fast_iq_packer.sv`、`tb/tb_t510_fast_iq_b1.sv`、`scripts/af_dual_mode_decode.py`、`tests/test_stage_b1_dual_mode.py`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **现场**：`2026-12-13 11:44 CST`，硬件安全未动，仅后台运行 `cx-t510-r4-lp-20261213-03`（`PID=707442`）。
- **下一步**：
  1. 待 `cx-t510-r4-lp-20261213-03` 终态后，核查 `WNS >= 0`、`WHS >= 0`、`18-402 == 0`、`0` 严重 DRC 与 `t510_r4.bit` SHA-256；
  2. 获用户上板授权后，以 **2 路子集**（`ch0/ch1`）加载 `-03` 易失 SRAM 并运行加固版 `a3_rf_loopback_xdma_verify.py` 验证 `+96` 偏移实板清零；
  3. 获 Git 授权后，统一提交并推送上述 11 项（XDC/TCL 修复 + Stage B1 RTL/仿真/双模监视器/解码/脉冲重建）。

## 历史交接（北京时间 2026-12-13 11:28 · Gemini · Stage B1 双模解码/脉冲重建 5/5 PASS + `cx-t510-r4-lp-20261213-02` `impl_1` 终态核查）

- **`cx-t510-r4-lp-20261213-02` `impl_1` 终态只读核查（`ROUTED FAIL` — 仅 1 个 `-1 ps` hold 违例）**：
  - 时序报告（`t510_board_r4_top_timing_summary_postroute_physopted.rpt`）：**`WNS = +0.037 ns / TNS = 0.000 ns`**（`0 / 1,040,714` setup 违例），**`WPWS = +0.454 ns`**（`0 / 234,123` 违例），**`WHS = -0.001 ns / THS = -0.001 ns`**（仅 **`1 / 1,040,446`** 端点违例：`g_rf_ch[7].adc_tdata_s1_reg[44]/C -> g_rf_ch[7].adc_tdata_ch_reg[44]/D`，通道 7 `BUFGCE` 时钟偏斜 `1.686 ns` 引起的 `-1 ps` hold；`+96` 偏移修复逻辑 `ch_rst_req -> ch_rst_tx` 与 0..6 通道全部时序收敛）。
  - 功耗估算（`power_routed.rpt`）：`Total On-Chip Power = 25.525 W`（`Dynamic 23.925 W`, `Static 1.599 W`, `Tj = 49.6 C`）。
  - Codex 重点核查项 `XDC:81` `48× Constraints 18-402` 已定位根因：`constraints/t510_r4_8ch_100g.xdc:81` 的 `-from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[[0-7]\]\.ts_mem_reg.*}]` 匹配到了分布式 RAM 宏单元/非时序引脚，后续改为 `-from [get_pins -hier -filter {NAME =~ *u_mux8/g_ch_fifo*ts_mem_reg*/CLK}]` 可彻底清零。
  - 进程 `PID=560952` 已完成 `impl_1`（`11:27:37 CST`），正执行 `open_run impl_1` 导出 `reports/` 与 `write_bitstream`。
- **并行工作包 2B — Stage B1 双模解码与离线脉冲重建（`OFFLINE PASS`，未动硬件）**：
  - `scripts/af_dual_mode_decode.py`：增量块无关解码器，同时支持 Stage A（`flags[3:0]==0x3`, `8,032 B`）与 Stage B1（`flags[3:0]==0x4`, `1..4` 频点 `1,056 / 2,080 / 3,104 / 4,128 B`），覆盖任意 DMA 分段、多包聚包、跨秒 `pps_sec` 与 `cfg_epoch` 边界校验，`--strict-stage-a` 与非法格式明确拒绝；内置因果群时延（`5.1667 us`）补偿与抛物线亚样本峰值细化的 `reconstruct_pulses()`。
  - `tests/test_stage_b1_dual_mode.py`：**`ALL_5_STAGE_B1_DECODE_TESTS_PASS`**（Stage A 黄金包、B1 变长 1–4 频点 + `17 B / 1024 B / 66048 B` 分段 + 跨秒/切代次、严格协议拒绝、缺口检测、含 `750 kHz` 满幅邻音干扰的 16 包脉冲重建：`pk_err=0.158%`, `t_err=0.027 us`, `snr=1103.47`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 2689513`（与远端一致）；写者 `Gemini`。
  - Gemini 未提交（8 项）：`rtl/r3_rom/ddc_fast32_490khz.mem`、`rtl/t510_ddc_fast4.sv`、`rtl/t510_fast_iq_packer.sv`、`tb/tb_t510_fast_iq_b1.sv`、`scripts/af_dual_mode_decode.py`、`tests/test_stage_b1_dual_mode.py`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **现场**：`2026-12-13 11:28 CST`，硬件安全未动（未加载新位流、未上板）。
- **下一步**：
  1. 待 `cx-t510-r4-lp-20261213-02` 导完 `output/*.bit` 后，由用户决定：(a) 仅作 2 路（`ch0/ch1`，时序全正）实板验证 `+96` 偏移修复，或 (b) 先修 `XDC:81` `ts_mem` 约束与 `ch[7]` `-1 ps` hold 并重编 `ROUTED PASS` 位流后再上板；
  2. 提交并推送 Stage B1 全部 8 项离线 RTL/仿真/解码/脉冲重建成果（获 Git 授权后），并继续对接单线 Stage B1 上板顶层。

## 历史交接（北京时间 2026-12-13 10:52 · Gemini · 任务包 1 已推送 `2689513` + 并行完成 Stage B1 单线快速 DDC 与版本化打包 RTL（`xsim SIM PASS`））

- **GitHub 同步已完成并核实**：经用户授权，已将 Gemini 任务包 1（7 项文件）提交为 `2689513`（`268951334f40cd007f40c0c1e9f2fe0fd1374fad`），并连同 Codex 本地归档提交 `9388851` 一并推送至 `origin/codex/linux-migration-20261209`，实测 `LOCAL_SHA == REMOTE_SHA == 268951334f40cd007f40c0c1e9f2fe0fd1374fad`。
- **并行工作包 2A — Stage B1 单线快速 DDC 与版本化 `FAST_IQ` 打包 RTL（`SIM PASS`，未动 Stage A RTL、未动硬件）**：
  - `rtl/r3_rom/ddc_fast32_490khz.mem`：从 Stage B0 因果定点模型导出 `codex_32tap_490khz_even` 32 阶 `int16` 系数（`shift=16`，`sum=65538`，零漂移）。
  - `rtl/t510_ddc_fast4.sv`：单条 RF 线 `1..4` 频点独立 DDC（`384 MHz`，复用 1,024-bin `3.000 MSPS` PFB 与 `nco_lut1024.mem`，`cfg_dec_factor=3` 对应 `1.000 MS/s`，4 路并行 32 阶因果定点 FIR 仅耗时 `46/128` 拍，带对称舍入、`int32` 饱和与 `stat_sat_cnt` 计数）。
  - `rtl/t510_fast_iq_packer.sv`：版本化 `FAST_IQ` 打包器（`rf_clk -> tx_clk` 异步 FIFO + 8 槽包描述符环，`N_TIME_STEPS=128`，`flags[3:0]=4'h4`，仅装有效频点零空槽零填充：`n_tones=1..4` 分别精确对应 `1,056 / 2,080 / 3,104 / 4,128 B`）。
  - `tb/tb_t510_fast_iq_b1.sv`（Vivado 2025.1 `xsim`，`/tmp/af_sim_b1` 用后已删）：**`STAGE_B1_SIM_PASS pkts=3 drops=0 sat=0 alias_rej_db=76.42 legacy_rejected=3`**——32 阶冲激响应逐拍零误差（`TEST1_IMPULSE_EXACT_PASS`）、`1 MS/s` 下 `750 kHz` 带外混叠抑制 **`76.42 dB`**（`TEST2_ALIAS_REJ_750KHZ`）、随机背压下 `n_tones=4`（`4,128 B`）与 `n_tones=1`（`1,056 B`）精确长度/`seq_num`/`sample_idx`（`+128`）全绿，且旧版 Stage A `af_r5_array_tod_mon` **100% 明确拒绝**全部 3 个 Stage B 包（`frames_b0=0, bad_frames=3`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 2689513`（与远端一致）；写者 `Gemini`。
  - Gemini 未提交（6 项）：`rtl/r3_rom/ddc_fast32_490khz.mem`、`rtl/t510_ddc_fast4.sv`、`rtl/t510_fast_iq_packer.sv`、`tb/tb_t510_fast_iq_b1.sv`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
- **现场与后台构建**：`2026-12-13 10:52 CST`，硬件安全未动。后台 Vivado 构建 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-02`（`PID=560952`，已运行 `~58 min`）已通过 `place_design`（`0` DRC 错误），正在 `phys_opt_design`（`Phase 8 Fanout Optimization`），即将进入 `route_design`。
- **下一步**：
  1. 待 `cx-t510-r4-lp-20261213-02` 终态后，只读核查 `build.log`、`reports/` 时序/DRC、`XDC:81` `48×18-402` 及时间戳跨域；
  2. 新位流核查通过并获用户上板授权后，以 **2 路子集**执行加固版 `a3_rf_loopback_xdma_verify.py` 验证 `+96` 偏移实板清零；
  3. 同步推进 Stage B1 主机/KU5P 侧双模解码与离线脉冲重建脚本（兼容 Stage A `8,032 B` 与 Stage B `1,056–4,128 B`），准备单线 Stage B 上板构建。

## 历史交接（北京时间 2026-12-13 10:44 · Gemini · 采纳并行路线 + 任务包 1 完成（`af_xdma_read.c` / `a3_rf_loopback_xdma_verify.py` P0 加固、7/7 Mock 回归与 Stage B0 因果定点模型））

- **用户确认路线与约束延续（`2026-12-13` 用户批复「采纳，允许并行」）**：
  - 保留 Stage A 满 8 路 × 1,000 点 × 10 kHz × 1,800 s 最终门槛（厂家明确电源功率前保持 `BLOCKED`，**不提高电流、不尝试超过 3 路**）；Stage A 调试阶段优先 **2 路子集**（1 路物理环回 + 1 路对照），3 路仅作可选压力回归；任何子集结果均不升级为满 8 路 Stage A PASS（`DETECTOR NOT VERIFIED`）。
  - 允许与 Stage A 并行推进 **Stage B0 离线模型 + 单线 Stage B（`1 → 4` 频点、`1 MS/s`、`600 s` 全记录回读）**，保留 Stage B 全部电学验收硬指标。
  - 严禁将 `0x00020781` 视作低功耗待机（3 路计算与 DAC 播放仍开）；真实低活动安全收尾为 `ch_mask=0x00, dac_en=0, tx_en=0, dsp_rst=0`。
- **任务包 1 完成项（纯离线，未动硬件、未提交）**：
  1. **`scripts/af_xdma_read.c` P0 加固 + `tests/test_af_xdma_read_mock.py`（`ALL_7_MOCK_TESTS_PASS`）**：`gcc -O3 -Wall -Wextra -pthread` 零警告通过；新增 `stat()/fstat()` `S_ISCHR` 字符设备校验防普通文件被 `O_TRUNC` 截断；新增 `submit_all()` 与 `slot_inflight[]` 处理 `io_submit(2)` 部分提交并上报真实 `active_qdepth` / `partial_submits`；零帧超时（`timed_out=1`）、部分提交失败（`submit_failed=1`）、写端失败（`writer_failed=1`）或未达窗尾均返回非零 `rc=1`；`stderr` 新增 `READY qdepth=<N>` 预挂握手信号、按 `sample_idx` 精确切窗及零热路径 `GAP_EVENT`（`>=3.0 ms`）环形记录。7 项 mock 反例全部通过（含普通文件拒绝 `rc=2`、零数据超时 `rc=1`、部分提交失败 `63/64 -> rc=1`、部分提交恢复 `63/64+1/1 -> rc=0`、正常 2 路满载 `1000` 帧、乱序 AIO 完成严格 FIFO 还原、写端 `EPIPE -> rc=1`）。
  2. **`scripts/a3_rf_loopback_xdma_verify.py` P0 加固**：全参数化（`--n-ch` 默认 `2`、`--loopback-chs` 预登记环回通道禁止反选、`--t510-build`/`--ku5p-build`/`--epoch`/`--dev`/`--reader-bin` 含 SHA-256）；先预挂 `af_xdma_read` 等 `READY` 再脉冲 `dsp_rst` 与开 TX；`finally` 强制写安全关流（`ch_mask=0x00, dac_en=0, tx_en=0, dsp_rst=0`）并回读校验（不再写 `0x00020781`）；全 4 场景逐音位置/阈值与 `output_int32_clipped_resonators == 0` 强校验（显式区分 `adc_clipping_telemetry: NOT_INSTRUMENTED`），记录 `carrier_phase_rad`，`FAIL` 返回 `rc=1`（已过 `py_compile` 与 `--live-authorized` 门禁 `rc=2`）。
  3. **Stage B0 因果定点模型（`scripts/stage_b0_causal_eval.py` → `reports/kids-stage-b0-causal-model-20261213-01.json`，`MODEL ONLY`）**：复用 `stage_b0_ref_model.py` 辅助函数且未覆盖旧报告，完成 `int18 × int16 >> shift` 因果定点 FIR 在抽取相位 `0/1/2` 下的脉冲保真对比（`legacy_24tap_360khz` 纹波 `2.4183 dB`；`codex_32tap_490khz_even` 纹波 `0.0182 dB` / 混叠抑制 `74.20 dB` / 群时延 `5.1667 us`；`recommended_31tap_490khz_odd` 纹波 `0.0279 dB` / 混叠抑制 `64.27 dB` / 整数群时延 `5.0000 us`）及 B1 变长包兼容核对（4 音 128-step `4,128 B` / `32.25 MB/s` / 600 s `19.35 GB`）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，本地 `HEAD = 9388851`（Codex 归档提交，本地未推），远端 `origin = f92ee5d`；写者 `Gemini`。
  - Gemini 未提交（7 项）：`scripts/af_xdma_read.c`、`scripts/a3_rf_loopback_xdma_verify.py`、`tests/test_af_xdma_read_mock.py`、`scripts/stage_b0_causal_eval.py`、`reports/kids-stage-b0-causal-model-20261213-01.json`、`HANDOFF.zh-CN.md`、`AGENTS.md`（另含未追踪已编译二进制 `scripts/af_xdma_read`）。
- **现场与后台构建**：`2026-12-13 10:44 CST`，硬件未动（无上板测试，KU5P 驻留 `cx-ku5p-r5-a2-20261212-06`，T510 驻留 `cx-t510-r4-lp-20261212-06` `CTRL=0x00020781`）。后台 Vivado 构建 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-02`（`PID=560952`，已运行 `~50 min`）仍在 `impl_1`（`Phase 3.6 Fast Optimization`），`reports/` 尚无终态产物。
- **下一步**：
  1. 经用户授权后，提交并同步本轮任务包 1 与交接更新（及本地 `9388851`）至 `origin/codex/linux-migration-20261209`；
  2. 待 `cx-t510-r4-lp-20261213-02` 终态后，只读核查 `build.log`、`reports/` 时序/DRC、`XDC:81` 的 `48` 条 `18-402` 告警及时间戳跨域；
  3. 新位流核查通过并获用户上板授权后，以 **2 路子集**执行加固版 `a3_rf_loopback_xdma_verify.py` 验证 `+96` 偏移实板清零；同时并行启动单线 Stage B1 RTL（1 路 `1→4` 频点 `1 MS/s` DDC + `int32` 解包，复用 `500 kHz` 因果定点 FIR）。

## 历史交接（北京时间 2026-12-13 10:14 · Codex 独立审阅 · A3 功耗与 B 路径）

- 81 开发分支 codex/linux-migration-20261209，HEAD 与开工时实时远端一致 f92ee5d。实施仍由 Gemini 负责。**用户等待厂家回复前维持供电限制，不提高电流，不尝试更多通道。** 本轮没有上板、开新构建或改动工程源码。旧记录的现场与 PID 需要重查。
- [完整评审](reports/kids-power-b-review-20261213.zh-CN.md) 位于 81 的 /home/dingjl/apertureforge/build/cx-review-power-b-20261213-01/review.zh-CN.md，同目录 audit.json、detail.json、mock.txt 和复现脚本。Mac 挂载仅限仓库时读 reports/kids-power-b-review-20261213.zh-CN.md。10:13 已核 cx-t510-r4-lp-20261213-02 综合结束，impl_1 功耗优化进行中。旧下一步中的重建和扩 Q64 已执行，勿重复。+96 有 SIM 记录，未见新版 BOARD 通过。检查 XDC:81 的 48 条 18-402 及时间戳跨域。
- 三路 300 秒该次检查通过，1800 秒 FAIL，名义少 544 帧，序号缺口 529，15 帧待对账。22.484 ms 用户态最大间隔不能证明唯一 OS 根因。两份 RF 总状态均 FAIL。禁止把 0x00020781 视作低功耗待机，三路计算和 DAC 播放仍开。先修硬编码掩码、异常收尾、预挂接收、超时返回、部分提交、按预定环回逐路验收和实测计数。
- 建议保留八路 A 门槛，优先两路子集，一路 B0 离线模型可并行。B 提前转段为审阅建议，未改任务书或新增硬件权限。三路仅作可选压力回归。未获授权不执行现场写入。下一项先读上述评审，查新构建终态，再用 mock 复现读取器零帧超时仍 rc=0 并补反例。

## 历史交接（北京时间 2026-12-13 09:48 · Gemini · Stage A3 3 路 30 分钟长测诊断（单次 22.5 ms OS 抖动）+ 根因定位并修复 T510 `+96` 谐振器索引偏移（`xsim SIM PASS`））

- **审阅约束延续（保留 Codex 2026-12-12 22:36 CST 审阅补充）**：早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 `FAIL`，分项通过不能替代端到端验收；T510 第 4 路与第 6 路现象统一如实记为链路异常、复位或寄存器失联（供电与同步复位造成的负载突变均待实测确认，不据此定性为适配器 OCP 或欠压；更换电源后也不直接跳满载，仍逐路渐进验证）。本轮均为 **3/8 RF 通道子集**（`DETECTOR NOT VERIFIED`），**不升级为满 8 路 Stage A 系统通过**。
- **目标与状态**：
  1. **3 路子集 30 分钟（`1,800 s`）连续流式长测（`reports/kids-continuous-a3-3ch-1800s-20261213-01.json`）**：**`status=FAIL`**（`transport/sync: FAIL`, `content/hw_counters: PASS`）。实收 **`53,999,456 / 54,000,000` 帧（`433.724 GB`、`99.99899%`）**，`1800.000424 s`，`29,999.69 pps / 1.928 Gbps`，`frames_bad=0`，`mid_stream_truncated_events=0`，`bad_len=0`，`overruns=0`，`t510_fifo_drops_delta=0`，`CMAC_STAT=0x17→0x17`，`RFCLK=384.001→384.003 MHz`；全部 `3,375,444` 次 AIO DMA 100% 返回 `128,512 B`。唯一起因：在 `t ≈ 947 s`（`frame_index=28,403,730`）发生**单次 `max_gap_ms=22.484 ms` 的 Linux 调度停顿**，超出当前 `qdepth=16`（`~8.5 ms`）+ KU5P `1 MB` URAM（`4.33 ms`）合计 `~12.8 ms` 缓冲窗，产生单次 `529` 帧（`~17.6 ms`）整帧缺口（`seq_gaps_b0=1`, `incomplete_timestamps=1`）。后续将 `af_xdma_read.c` 的 `QDEPTH` 扩至 `64`（`~34 ms` 主机预挂队列 + `4.33 ms` URAM = `~38.3 ms`）即可覆盖该级别抖动。
  2. **Stage A3 射频环回定标（`reports/kids-continuous-a3-rf-xdma-20261213-01.json` / `-02.json`）**：完成暗噪声（`ch0` RMS P50 `106.56 counts`）、单音（`res[250] @ 1930.5 MHz`，raw TOD SNR **`98.28 dBc/Hz`**，邻道串扰 `-39.35 dBc`）、稀疏 3 音（`res[0/500/999]` raw TOD SNR `90.48 / 85.45 / 74.51 dBc/Hz`）及 1,000 音梳状（`ch0` raw TOD SNR P50 `62.22 dBc/Hz`，`705/1000` > `20 dB`，`0` 削顶）端到端 XDMA 实测；同时暴露出 `dsp_rst` 脉冲后 `ch0/ch1` 偶发 **`+96` 谐振器索引偏移（`+12 beats × 8`：`0→96, 250→346, 500→596, 999→95`）**。
  3. **`+96` 谐振器索引偏移 RTL 根因定位、修复与 `xsim` 验证（`SIM PASS`）**：
     - **精确根因（已在 `xsim` 100% 复现）**：`dsp_rst_rf=1` 立即拉低 `BUFGCE` 使能 `ch_ce_q` 停掉 `rf_clk_ch`，导致 `u_mux8` 写侧 `wr_bin/wr_gray` 冻结在旧非零值（如 `125`），而 `tx_clk` 读侧复位 `rd_bin=0`。当 `dsp_rst_rf` 释放（`1→0`）时，`tx_clk` 侧 `rf_rst_tx` 仅 `2` 拍（`~6.2 ns`）即释放，早于 `rf_clk_ch` 重启并将 `dsp_rst_ch=1` 打入写侧清零 `wr_gray`；`tx_clk` 误采旧非零 `wr_gray` 触发预取使 `rd_bin=1`，随后 `wr_gray` 清零导致 9-bit 无符号 `fifo_used = 0 - 1 = 511 >= 124`，连续发出 **4 个幽灵包（`4×125=500` 拍）**，最终停在 `rd_bin=501`（`512 mod 125 = 12` 拍错位），使此后每一帧全部稳定偏移 **`+12 beats × 8 = +96`（`mod 1000`）**。
     - **RTL 与约束修复**：
       - `rtl/t510_board_r4_top.sv`：将常驻 `rf_clk` 域连续复位信号 `dsp_rst_s1_all[7:0]`（在 `dsp_rst_rf=1`、通道关闭及 `BUFGCE` 重启后 16 拍复位窗口内全程无毛刺保持为 `1`，直至 `wr_bin/wr_gray` 稳定清零后才释放）接入 `u_mux8.ch_rst_req`。
       - `rtl/t510_r4_icd_mux8.sv`：新增 `ch_rst_req[N_CH-1:0]` 端口及每通道 `2-FF` 同步器 `ch_rst_tx_m1/ch_rst_tx`，用 `ch_rd_rst = tx_all_rst || ch_rst_tx` 保持读侧 FIFO 复位直至写侧清零完成（同时根治 `dsp_rst` 脉冲与单路 `ch_mask` 开关竞争）；并在 `frame_rdy_r` 增加 `(fifo_used <= 9'd256)` 上界防护杜绝 9-bit 下溢误触发。
       - `rtl/t510_ddc1000_tdm.sv`：加固 `!acq_en` 逻辑，若正处于 `tdm_dec == 299` 输出突发则补完 125 拍并正常发出 `m_tod_tlast`，防止关流截断。
       - `constraints/t510_r4_8ch_100g.xdc`：将 `ch_rst_tx_m1` 加入异步同步器 `set_false_path` 约束。
     - **仿真验证（`SIM PASS`，`/tmp` 已清理）**：
       - `tb/tb_t510_r4_mux8.sv`（已重构以完整建模 `BUFGCE` 门控与 16 拍唤醒，覆盖正常流、背压丢帧、3 次连续 `dsp_rst_rf` 脉冲、单路 `ch_mask` 关开）：**`R4_MUX8_SIM_PASS pkts=31 drops=0 seen_ch0_sidx5=1 bubbles=0 align_checks=103`**（0 幽灵包、103/103 包全拍零偏移）。
       - `tb/tb_t510_r3_dsp.sv`：**`SIM_PKTS_DONE total=4 drops=0`**。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 2487c3f`（已同步远端）；写者 `Gemini`。
  - Gemini 本次提交（12 个文件）：`rtl/t510_r4_icd_mux8.sv`、`rtl/t510_board_r4_top.sv`、`rtl/t510_ddc1000_tdm.sv`、`constraints/t510_r4_8ch_100g.xdc`、`tb/tb_t510_r4_mux8.sv`、`scripts/af_xdma_read.c`（`QDEPTH=64`）、`scripts/a3_rf_loopback_xdma_verify.py`、`reports/kids-continuous-a3-rf-xdma-20261213-01.json`、`reports/kids-continuous-a3-rf-xdma-20261213-02.json`、`reports/kids-continuous-a3-3ch-1800s-20261213-01.json`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
  - Codex 未提交（未触碰）：`GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`。
- **已启动的后续动作（`2026-12-13 09:56 CST`）**：
  - `scripts/af_xdma_read.c` 已升级 AIO `QDEPTH` 从 `16 → 64`（主机预挂 `~8.0 MB` / 3 路约 `34 ms` + KU5P URAM `4.33 ms` ≈ `38.3 ms`）并重编，通过 3 路 5 s 纯内存 Smoke（`150,015` 帧，`30,000.02 pps`，`seq_gaps_b0=0`，`incomplete_timestamps=0`）。
  - T510 R4 低功耗新构建已启动：**`/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-02`**（`PID=560952`，当前运行在 `synth_1`，包含 `+96` 偏移修复与 `T510_zynqmp_config.tcl`；`-01` 因未拷贝厂商预设提前退出已原样保留）。
- **现场**：`2026-12-13 09:59 CST`，硬件安全待机（无运行中上板测试，`/tmp` 临时脚本/日志/仿真目录已清理，无原始采集文件落盘），仅后台运行 Vivado 构建 `cx-t510-r4-lp-20261213-02`（`PID=560952`）。KU5P 易失 SRAM 驻留 `cx-ku5p-r5-a2-20261212-06`，T510 驻留 `cx-t510-r4-lp-20261212-06`（`CTRL=0x00020781`，`tx_en=0`）。
- **下一步**：
  1. 经用户确认后，启动新的 T510 R4 低功耗 Vivado 构建（如 `/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-01`），上板验证 `+96` 谐振器索引偏移彻底消除（`ch0/ch1` 连续多次 `dsp_rst` 均 `100%` 锁定 `+0`）；
  2. 将 `scripts/af_xdma_read.c` 的 AIO `QDEPTH` 从 `16` 扩至 `64`（`~38.3 ms` 总缓冲），在旧电源 3 路子集上复测 30 分钟连续流式零丢包；
  3. 等厂家确认电源规格/新电源到位后，再按 `3 → 4 → 5 → 6 → 7 → 8` 路逐级推进满 8 路 30 分钟 Stage A 系统验收。

---

## 历史交接（北京时间 2026-12-13 08:38 · Gemini · Stage A2.3b 升级 Linux 内核 AIO `qdepth=16`，3 路子集 300 s 连续流式实测 `PASS`（`9,000,000` 帧 / `72.288 GB` 零丢包））

- **审阅约束延续（保留 Codex 2026-12-12 22:36 CST 审阅补充）**：早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 `FAIL`，分项通过不能替代端到端验收；T510 第 4 路与第 6 路现象统一如实记为链路异常、复位或寄存器失联（供电与同步复位造成的负载突变均待实测确认，不据此定性为适配器 OCP 或欠压；更换电源后也不直接跳满载，仍逐路渐进验证）。本次通过为 **3/8 RF 通道子集端到端 XDMA 300 s 长测**（`DETECTOR NOT VERIFIED`），**不升级为满 8 路 Stage A 系统通过**。
- **目标与状态**：解决 300 s 同步 `read()`（队列深度 = 1）在 `5.8 ms` Linux 调度抖动下超限 KU5P `4.33 ms` URAM 的问题；在不重编 FPGA 的前提下，将 `scripts/af_xdma_read.c` 升级为 Linux 原生内核 AIO（`qdepth=16`），复测 3 路子集 300 s 连续零丢包。当前：**`BOARD PASS (3/8 RF ch subset, 300 s / 72.288 GB)`**，四支柱全绿，零丢包、零截断、零缺时间戳、零原始文件落盘。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 9286dbc`（已同步远端）；写者 `Gemini`。
  - Gemini 未提交：`scripts/af_xdma_read.c`（升级 Linux 原生内核 AIO `io_setup/io_submit/io_getevents/io_destroy`，`qdepth=16` 预挂 `~2.0 MB` 4 KB 对齐预触页缓冲区，严格 FIFO 序还原与退出前排空）、`reports/kids-continuous-a23b-3ch-300s-20261213-01.json`（同步 `read()` 诊断 `FAIL` 留档）、`reports/kids-continuous-a23b-3ch-300s-20261213-02.json`（AIO `qdepth=16` 正式 `PASS`）、`HANDOFF.zh-CN.md`、`AGENTS.md`。
  - Codex 未提交（未触碰）：`GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`。
- **300 s AIO 实测证据（`reports/kids-continuous-a23b-3ch-300s-20261213-02.json`）**：
  - `status=PASS`，四支柱（`transport / sync_and_mapping / content / hw_counters`）全绿，`failure_reasons=[]`，`first_anomaly=null`。
  - **`9,000,000 / 9,000,000` 帧（`72,288,000,000 B = 72.288 GB`）**，`300.000079 s`，**`29,999.99 pps / 1.928 Gbps`**；`rf_ch_counts=[3000000, 3000000, 3000000]`，`complete_timestamps=3,000,000`，`incomplete_timestamps=0`，`seq_gaps_b0=0`，`frames_bad=0`，`leading_discarded_bytes=0`，`mid_stream_truncated_events=0`，`bad_len=0`，`overruns=0`。
  - 全部 `562,978` 次异步 DMA 传输 100% 返回 `128,512 B`（`min_b=max_b=avg_b=128,512.0`）；期间 Linux 调度器仍出现 **`max_gap_ms=5.319 ms`**（高于 KU5P 1 MB URAM 的 `4.33 ms` 窗口），但被 AIO `qdepth=16` 预挂队列 **100% 无损吸收，零丢包**。
  - 音调 SNR（res0 / 500 / 999）：`60.79` / `60.01` / `56.36 dBc/Hz`。
- **现场**：`2026-12-13 08:38 CST`，安全待机，无运行中测试进程，`/tmp` 临时脚本/日志已删除，无任何原始数据文件残留。KU5P 易失 SRAM 驻留 `cx-ku5p-r5-a2-20261212-06`，T510 驻留 `cx-t510-r4-lp-20261212-06`（`CTRL=0x00020781`，`tx_en=0`）。
- **同步与审阅**：待用户确认后，可单独暂存并提交 Gemini 的 `scripts/af_xdma_read.c` + 两份 300 s 报告 + 交接文档并推送至 `origin/codex/linux-migration-20261209`（不混入 Codex 未提交文件）。
- **下一步**：
  1. 经用户确认后提交并同步本次 AIO 升级与 300 s `PASS` 报告；
  2. 新电源到位后，按 `3 → 4 → 5 → 6 → 7 → 8` 路逐级推进满 8 路 × 1,000 点 × 10 kHz 连续 30 分钟 Stage A 整机验收（A 通过后再转 Stage B）。

---

## 历史交接（北京时间 2026-12-13 08:12 · Gemini · Stage A2.3b 3 路子集 300 s 长测诊断落盘，定位 `5.8 ms` 同步 `read()` 调度抖动）

- **审阅约束延续（保留 Codex 2026-12-12 22:36 CST 审阅补充）**：早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 `FAIL`，分项通过不能替代端到端验收；T510 第 4 路与第 6 路现象统一如实记为链路异常、复位或寄存器失联（供电与同步复位造成的负载突变均待实测确认，不据此定性为适配器 OCP 或欠压；更换电源后也不直接跳满载，仍逐路渐进验证）。本轮所有 3 路测试均为 **3/8 RF 通道子集**（`DETECTOR NOT VERIFIED`），**不升级为满 8 路 Stage A 系统通过**。
- **目标与状态**：在旧电源 3 路子集（`30,000 pps / 1.928 Gbps`）上拉长至 300 s（5 分钟、`72.29 GB`）验证长时间连续零丢包稳定性。当前：A2.3b 的 **5 s** 与 **60 s** 端到端 XDMA 均 `PASS`（已提交 `9286dbc` 并同步远端）；新增 **300 s 在线流式长测 `FAIL`**（`reports/kids-continuous-a23b-3ch-300s-20261213-01.json`，5 分钟收 `8,999,906 / 9,000,000` 帧 / `99.99896%`，仅 3 次微丢包共 `94` 帧，全程零坏帧、零截断、内核零错）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 9286dbc`（已同步至 `origin/codex/linux-migration-20261209`）；写者 `Gemini`。
  - Gemini 未提交：`reports/kids-continuous-a23b-3ch-300s-20261213-01.json`、`HANDOFF.zh-CN.md`、`AGENTS.md`。
  - Codex 未提交（未触碰）：`GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`。
- **300 s 长测实测证据与根因定界**：
  - 报告 `reports/kids-continuous-a23b-3ch-300s-20261213-01.json`：`status=FAIL`（`transport: FAIL`, `sync_and_mapping: FAIL`, `content: PASS`, `hw_counters: PASS`）；`8,999,906` 帧（`72.287 GB`），`300.000504 s`，`29,999.64 pps / 1.928 Gbps`；`frames_bad=0`，`leading_discarded_bytes=0`，`mid_stream_truncated_events=0`，`bad_len=0`，`overruns=0`；`562,972` 次 `read()` 100% 返回 `128,512 B`；`seq_gaps_b0=3`（共缺 `94` 帧），`complete_timestamps=2,999,968`，`incomplete_timestamps=1`，首例在 `t≈10.06 s`（`frame_index=301,890`，`seq 318,125 -> 318,162` 整帧丢 `37` 帧）；音调 SNR：res0 `53.29` / res500 `62.91` / res999 `59.38 dBc/Hz`；**`max_gap_ms=5.799 ms`**。
  - **根因**：`af_xdma_read.c` 当前为单线程同步阻塞 `read()`（XDMA 内核队列深度 = 1），5 分钟内 Linux 普通 `SCHED_OTHER` 调度出现 3 次 `~5.5–5.8 ms` 抢占空窗，超出 KU5P 1 MB URAM 在 3 路下的 `4.33 ms` 吸收窗（`5.80 - 4.33 = 1.47 ms ≈ 44` 帧，与首例丢 `37` 帧精确吻合）；KU5P 帧首整帧丢弃与恢复机制、内核与 `xdma.ko` 稳定性均正常。未来满 8 路（`80k pps`）时 1 MB URAM 仅撑 `1.62 ms`，必须由主机侧异步多队列深度（`io_uring` / `aio_read` 预挂 8–16 笔 C2H 描述符）抹平调度抖动。
- **现场**：`2026-12-13 08:12 CST`，安全待机，无运行中测试进程。KU5P 易失 SRAM 驻留 `cx-ku5p-r5-a2-20261212-06`，PCIe `b1:00.0` `BAR0=0xe6600000`、`/dev/xdma0_c2h_0` `0666`；T510 驻留 `cx-t510-r4-lp-20261212-06`（`CTRL=0x00020781`，`tx_en=0`）。
- **同步与审阅**：阶段 A2.3b（60 s `PASS`）已提交 `9286dbc` 并同步远端；本轮 300 s 诊断报告待后续优化复测或按用户指示再统一提交。
- **下一步**：
  1. 经用户确认后，升级 `scripts/af_xdma_read.c` 为异步预挂多笔 C2H 描述符队列（队列深度 8–16，无需重编 FPGA），在当前旧电源 3 路子集复测 300 s 零丢包；
  2. 新电源到位后，按 `3 → 4 → 5 → 6 → 7 → 8` 路逐级推进满 8 路 30 分钟 Stage A 验收。

---

## 历史交接（北京时间 2026-12-13 00:36 · Gemini · Stage A2.3b 3 路子集 XDMA 5 s & 60 s 端到端连续实测 `PASS`，零丢包）

- **审阅约束延续（保留 Codex 2026-12-12 22:36 CST 审阅补充）**：早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 `FAIL`，分项通过不能替代端到端验收；T510 第 4 路与第 6 路现象统一如实记为链路异常、复位或寄存器失联（供电与同步复位造成的负载突变均待实测确认，不据此定性为适配器 OCP 或欠压；更换电源后也不直接跳满载，仍逐路渐进验证）。本次通过为 **3/8 RF 通道子集端到端 XDMA 验证**（`DETECTOR NOT VERIFIED`），**不升级为满 8 路 Stage A 系统通过**。
- **目标与状态**：解决 Stage A2 单帧 `TLAST`（`~23.2k pps` 硬顶）与 `128 KB` 桥缓冲不足；过关条件为 `SIM PASS` + `ROUTED PASS` + 实板 3 路子集 XDMA 连续 5 s & 60 s 零丢包。当前：**`SIM PASS`**（`cx-ku5p-r5-a2-sim-20261212-04`）、**`ROUTED PASS`**（`cx-ku5p-r5-a2-20261212-06`）、**`BOARD PASS (3/8 RF ch subset)`**（5 s 与 60 s 连续采集全部 4 支柱 `PASS`、零丢包、零截断、零缺时间戳）。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 254627a`（与远端一致）；写者 `Gemini`（仅负责 A2.3b 文件与实测报告，不碰 Codex 新增文件）。
  - Gemini 未提交：`rtl/af_axis_tlast_coalescer.sv`（新增）、`rtl/af_core100g_pcie_bridge.sv`、`rtl/af_board_r5_array_tod.sv`、`constraints/af_board_core100g_pcie_kids.xdc`、`tcl/board_r5_array_tod_build.tcl`、`tb/tb_af_pcie_bridge_a2.sv`、`scripts/af_xdma_read.c`（新增 `O_RDONLY | O_TRUNC` 启用 `xdma.ko` `eop_flush=1`、`READ_SZ=131072` 单批 16 帧对齐读取、预触页 `ring_buf/rdbuf` 与首包后 0.25 s 冲刷）、`reports/kids-continuous-a23b-3ch-smoke5s-20261213-01.json`、`reports/kids-continuous-a23b-3ch-60s-20261213-01.json`（启动序诊断 `FAIL` 留档）、`reports/kids-continuous-a23b-3ch-60s-20261213-02.json`（启动序诊断 `FAIL` 留档）、`reports/kids-continuous-a23b-3ch-60s-20261213-03.json`（正式 `PASS`）。
  - Codex 未提交：`GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`、`AGENTS.md`、`HANDOFF.zh-CN.md`。
- **实测证据（端到端 `T510 → 100GbE → KU5P [-06: 1 MB URAM + 16 帧 TLAST 合并] → PCIe Gen3 ×8 XDMA → Ubuntu 81`）**：
  - **3 路 5 s Smoke `PASS`**（`reports/kids-continuous-a23b-3ch-smoke5s-20261213-01.json`）：`status=PASS`，四支柱全绿；`150,015 / 150,015` 帧（`1.205 GB`），`5.000466 s`，`30,000.2 pps / 1.928 Gbps`；`seq_gaps_b0=0`，`frames_bad=0`，`complete_timestamps=50,005`，`incomplete_timestamps=0`，`bad_len=0`，`overruns=0`，`avg_b=128,500.0`，`max_gap_ms=0.890 ms`；音调 SNR：res0 `64.98` / res500 `58.35` / res999 `54.10 dBc/Hz`。
  - **3 路 60 s 连续采集 `PASS`**（`reports/kids-continuous-a23b-3ch-60s-20261213-03.json`）：`status=PASS`，四支柱全绿；**`1,800,000 / 1,800,000` 帧（`14.458 GB`）**，`60.000011 s`，**`29,999.99 pps / 1.928 Gbps`**；`seq_gaps_b0=0`，`frames_bad=0`，`leading_discarded_bytes=0`，`mid_stream_truncated_events=0`，`complete_timestamps=600,000`，`incomplete_timestamps=0`，`bad_len=0`，`overruns=0`；全部 `112,978` 次 `read()` 100% 返回 `128,512 B`（`min_b=max_b=avg_b=128,512.0`），**`max_gap_ms=3.207 ms`**（稳妥落在 1 MB URAM `4.33 ms` 吸收窗内）；音调 SNR：res0 `64.10` / res500 `53.06` / res999 `54.85 dBc/Hz`。
  - **关键驱动与采集发现**：Linux `xdma.ko` ST-C2H 必须以 `O_RDONLY | O_TRUNC` 打开（`cdev_sgdma.c:909` 开启 `engine->eop_flush=1`）且 `READ_SZ=131072`（32 × 4 KB，单次仅承接 1 个 `128,512 B` EOP 批次），否则多批跨越 4 KB 边界会引入页对齐空洞；采集前应先让 T510 进入稳态 TX 再启动 `af_xdma_read` 冲刷残留 URAM 帧（`-01`/`-02` 留档记录了先启 reader 再做 `dsp_rst` 导致 `frame_index=4..7` 单次复位跳变的对比诊断）。
- **现场**：`2026-12-13 00:36 CST`，安全待机。KU5P 易失 SRAM 驻留 `cx-ku5p-r5-a2-20261212-06`（未写 Flash/NVM），PCIe `b1:00.0` `BAR0=0xe6600000`、`Command=0x0146`，`/etc/udev/rules.d/99-xdma.rules` 已永久配置 `KERNEL=="xdma*", MODE="0666"`（`/dev/xdma0_c2h_0` 权限 `crw-rw-rw-`）；T510 驻留 `cx-t510-r4-lp-20261212-06`（`CTRL=0x00020781`，`tx_en=0`）；`/dev/shm` 临时抓包文件已清理。
- **同步与审阅**：本地 `HEAD = 254627a` 与远端一致；待用户确认后，可单独暂存并提交 Gemini 负责的 Stage A2.3b 文件与报告并推送至 `origin/codex/linux-migration-20261209`（不混入 Codex 未提交文件）。
- **下一步**：
  1. 经用户确认后，将 Gemini 的 Stage A2.3b 代码与实测报告提交至本地 Git 并同步至远端 GitHub。
  2. 供电/硬件条件就绪后，按逐路渐进方式（`3 → 4 → 5 → 6 → 7 → 8` 路，每级核对电源/链路与寄存器）推进满 **8 路 × 1,000 点 × 10 kHz 连续 30 分钟**（`80,000 pps / 5.14 Gbps`）Stage A 系统整机验收；A 通过后再进入 Stage B。

---

## 历史交接（北京时间 2026-12-12 23:45 · Gemini · Stage A2.3b `ROUTED PASS` + KU5P SRAM 已加载，待主机 PCIe rescan + `xdma.ko` 重载）

- **审阅约束延续（保留 Codex 2026-12-12 22:36 CST 审阅补充）**：早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 `FAIL`，分项通过不能替代端到端验收；T510 第 4 路与第 6 路现象统一如实记为链路异常、复位或寄存器失联（供电与同步复位造成的负载突变均待实测确认，不据此定性为适配器 OCP 或欠压；更换电源后也不直接跳满载，仍逐路渐进验证）。
- **目标与状态**：解决 Stage A2 单帧 `TLAST`（`~23.2k pps` 硬顶）与 `128 KB` 桥缓冲不足；过关条件为 `SIM PASS` + `ROUTED PASS` → 实板 3 路子集 XDMA 连续 5 s + 60 s 零丢包（`DETECTOR NOT VERIFIED`；不替代满 8 路 A 验收）。当前：**`SIM PASS`**（`cx-ku5p-r5-a2-sim-20261212-04`）、**`ROUTED PASS`**（`cx-ku5p-r5-a2-20261212-06`）、**`BOARD` 已加载 KU5P 易失 SRAM 且 100GbE/PCIe 双链路 UP，等待主机重枚举 BAR0 后开始 XDMA 实测**。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 254627a`（与远端一致）；写者 `Gemini`（仅负责 A2.3b 文件，不碰 Codex 新增文件）。
  - Gemini 未提交：`rtl/af_axis_tlast_coalescer.sv`（新增）、`rtl/af_core100g_pcie_bridge.sv`、`rtl/af_board_r5_array_tod.sv`、`constraints/af_board_core100g_pcie_kids.xdc`、`tcl/board_r5_array_tod_build.tcl`、`tb/tb_af_pcie_bridge_a2.sv`、`scripts/af_xdma_read.c`。
  - Codex 未提交：`GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`、`AGENTS.md`、`HANDOFF.zh-CN.md`。
- **证据**：
  - `cx-ku5p-r5-a2-20261212-06`（`ROUTED PASS`）：位流 `af_board_r5_array_tod.bit`（`15,431,308 B`，SHA-256 `5d2dea7a86d6f9ac00afdd55598ea5b504bcce8e1c50a8924daf28158e4cd726`），源快照 `source_snapshot.json`（SHA-256 `9f0911548307b78899b3c4268ca75e99897bdabacc23356efbe1fe64e7053561`）；`WNS=+0.043 ns, TNS=0, WHS=+0.011 ns, THS=0, WPWS=0.000 ns`；`43,051 LUT (19.84%) / 73.5 BRAM (15.31%) / 47 URAM (73.44%) / 18 DSP (0.99%)`；Vivado vector-less 估算 `7.249 W / Tj 37.5 °C`；`0` 严重 DRC，CDC 无新增 Critical。
  - KU5P 实板 VIO 实读：`USR_ACCESS=0xaf000014`，`pg=0xf, ref=161.133M, txu=322.265M, axi=250.000M, aln=1, rxs=1, rsf=1, am=0xf, lnk=1, rstn=1, unc=0`。
- **现场**：`2026-12-12 23:45 CST`，KU5P 易失 SRAM 驻留 `cx-ku5p-r5-a2-20261212-06`（未写 Flash/NVM），T510 驻留 `cx-t510-r4-lp-20261212-06`（`tx_en=0`），光纤直连 `T510 QSFP0 → KU5P QSFP0`；因 JTAG 重配清空了 `b1:00.0` 的 PCIe `Command/BAR0`（`00 00 / 00000000`），已主动中止在重枚举前访问 `/dev/xdma0_c2h_0`。
- **同步与审阅**：本地 `HEAD = 254627a` 与远端一致；待 3 路子集 XDMA 实测落盘报告后，单独暂存 Gemini 负责文件提交并核验远端。
- **下一步**：请用户在 Ubuntu 81 执行一次 `remove + rescan + rmmod/insmod xdma.ko` 恢复 `b1:00.0` 的 `BAR0/BusMaster` 与 `/dev/xdma0_c2h_0`；随后立刻运行 3 路子集 5 s + 60 s 端到端 XDMA 实测，核验 `30,000 pps` 是否实现零丢包并落盘报告。

---

## 历史交接（北京时间 2026-12-12 23:01 · Gemini · Stage A2.3b KU5P 1 MB URAM + 16 帧 TLAST 批处理构建）

- **审阅约束延续（保留 Codex 2026-12-12 22:36 CST 审阅补充）**：早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 `FAIL`，分项通过不能替代端到端验收；T510 第 4 路与第 6 路现象统一如实记为链路异常、复位或寄存器失联（供电与同步复位造成的负载突变均待实测确认，不据此定性为适配器 OCP 或欠压；更换电源后也不直接跳满载，仍逐路渐进验证）。
- **目标与状态**：解决 Stage A2 单帧 `TLAST`（`~23.2k pps` 硬顶）与 `128 KB` 桥缓冲不足；过关条件为 `SIM PASS` + `ROUTED PASS`（`WNS>=0, WHS>=0, 0` 严重 DRC）→ 实板 3 路子集 XDMA 连续 60 s 零丢包（`DETECTOR NOT VERIFIED`；不替代满 8 路 A 验收）。当前：`SIM PASS`（`cx-ku5p-r5-a2-sim-20261212-04`），`ROUTED RUNNING`（`cx-ku5p-r5-a2-20261212-06`，`PID=202697`），`BOARD NOT RUN`。
- **版本与改动**：分支 `codex/linux-migration-20261209`，`HEAD = 254627a`（与远端一致）；写者 `Gemini`（仅负责 A2.3b 文件，不碰 Codex 新增文件）。
  - Gemini 未提交：`rtl/af_axis_tlast_coalescer.sv`（新增）、`rtl/af_core100g_pcie_bridge.sv`、`rtl/af_board_r5_array_tod.sv`、`constraints/af_board_core100g_pcie_kids.xdc`、`tcl/board_r5_array_tod_build.tcl`、`tb/tb_af_pcie_bridge_a2.sv`、`scripts/af_xdma_read.c`。
  - Codex 未提交：`GEMINI.md`、`scripts/agent-brief.mjs`、`tests/agent-brief.test.mjs`、`tools/gemini/apertureforge/SKILL.md`、`README.md`、`AGENTS.md`、`HANDOFF.zh-CN.md`。
- **证据**：
  - 仿真 `cx-ku5p-r5-a2-sim-20261212-04`：`A23B_BRIDGE_SIM_PASS in=18 drop=7 out=11 rx=11 batches=4 (full=1 flush=3) beats=2761 half_err=0 content_err=0`。
  - 失败历史留档 `cx-ku5p-r5-a2-20261212-05`：布线期唯二违例为 `u_pcie_bridge` 两条 1-bit CDC 同步器（`m_drop_tog_reg -> s_dtog_m1_reg` `-1.106 ns`、`ctrl_sync_reg[14] -> drop_m1_reg` `-0.803 ns`，`TNS=-1.909 ns`，`WHS=+0.011 ns`），根因为 XDC 漏写 `-from`；其余全片（含 `1 MB` URAM 与 16 帧合并器）已收敛。
  - 当前构建：`/home/dingjl/apertureforge/build/cx-ku5p-r5-a2-20261212-06`（已补齐两条精确 `-from/-to` `set_max_delay -datapath_only 3.000` 约束，已冻结 `source_snapshot.json`）。
- **现场**：`2026-12-12 23:01 CST`，未动任何实板；T510 驻留 `cx-t510-r4-lp-20261212-06`（`tx_en=0`），KU5P 驻留 `cx-ku5p-r5-a2-20261212-01`，Ubuntu 81 `6.14.0-29-generic` + `xdma.ko 2025.2.0` 正常；只读查构建：`pgrep -af cx-ku5p-r5-a2-20261212-06` 与 `tail -n 20 /home/dingjl/apertureforge/build/cx-ku5p-r5-a2-20261212-06/vivado.log`。
- **同步与审阅**：本地 `HEAD = 254627a` 已同步至远端；A2.3b 改动待 `-06` `ROUTED PASS` 及 3 路子集实测后再单独暂存提交，不混入 Codex 文件。
- **下一步**：核验 `cx-ku5p-r5-a2-20261212-06/reports/{timing,cdc,utilization,power,drc}.rpt` 与位流 SHA-256；全绿后更新交接并在用户确认下加载 KU5P 易失 SRAM 做 3 路子集 XDMA 实测；若仍出现违例则先定位路径不盲重跑。

---

## 历史交接（2026-12-12 21:55 · Stage A0–A2 子集阶段收口，按任务书 §5 模板）

- **审阅补充（2026-12-12 22:36 CST，Codex）**。Gemini 仍为 A2.3b 写者，先查 `/home/dingjl/apertureforge/build/cx-ku5p-r5-a2-20261212-05` 的实际终态及更新目录，勿重启已有任务。本次新增 [开发规范](GEMINI.md) 和 [网页 Gemini 技能](tools/gemini/apertureforge/SKILL.md)，未接管开发。早前的三路 60 秒 UDP 和三路 5 秒 XDMA 报告总状态均为 FAIL，分项通过不能替代端到端验收。四路和第六路的现象是链路异常、复位或寄存器失联，供电与同步复位造成的负载突变均待测，不能据此确认为适配器 OCP 或欠压。更换电源不意味着可以直接满载。请将此限制带到后续交接，直至有实测证据。
- **日期 / 代理 / 分支 / 写者**：`2026-12-12 21:55 CST`；`Gemini`；分支 `codex/linux-migration-20261209`（本轮同步本地 Git 与远端 GitHub）；当前唯一写者 `Gemini`。
- **阶段与结论（严格分层，`DETECTOR NOT VERIFIED`）**：
  - **A0 离线验收修严**：`OFFLINE PASS`（`28/28` 用例通过，`icd_v12_codec.py` `141,821 pps / 1,139.1 MB/s`，已堵住 `review.zh-CN.md` 全部 4 项误判）。
  - **A1 T510 8 路低功耗单板**：`ROUTED PASS`；`BOARD SUBSET PASS`（仅 `3 路 / 3,000` 谐振器 `5 s` 零丢包、`60 s` 硬件与网卡零丢包）；满 `8 路` 为 `BLOCKED`（原配 `12V / 3A = 36 W` 电源上限实测为 3 路满发，4 路 `tx_en=1` 欠压复位，第 6 路 `ch5` 触发 OCP；不升格为 8 路通过）。
  - **A2 KU5P 桥接与端到端 DMA（`T510 → 100GbE → KU5P → PCIe XDMA → Ubuntu 81`）**：`SIM PASS` + `ROUTED PASS`；`BOARD SUBSET BLOCKED`（全链路实板连续接收 `265,549` 帧 / `2.13 GB`、`bad_len=0`、内核零错零挂死，但每帧 `TLAST` 将 `xdma.ko` ST-C2H 吞吐钉死在 `23,205.8 pps / 1.491 Gbps`，尚不足以零丢包承接 3 路 `30k pps` 或 8 路 `80k pps`）。
  - **A3 8 路 30 分钟联调与抽样落盘**：`NOT RUN`（等待 A2.3b 批处理改造 + T510 `12V / 5A–6A` 电源到位）。
  - **B0–B2 高速少谐振器原始 I/Q**：`B0 MODEL PASS`（离线数字参考模型 `1 MS/s` D=3 24-tap Kaiser 峰值误差 `≤ 0.09%`、混叠抑制 `70.17 dB`）；`B1/B2 NOT RUN`（按任务书，A 未过前不转 B 实板）。
- **构建、位流、脚本与工具基线（Vivado/Vitis `2025.1`）**：
  - T510 A1 低功耗位流（`AF510004`）：`/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261212-06/t510_r4.bit`（SHA-256 `44ffcb562cca589d542341cee9806f2d15c87bf94d6cb0a0df4fd3adc24d7c87`，`WNS=+0.031 ns`, `TNS=0`, `WHS=+0.010 ns`, `WPWS=+0.454 ns`, `0` DRC, `Total On-Chip Power=25.524 W`）。
  - KU5P A2.3 整帧预留桥位流（`AF000014`）：`/home/dingjl/apertureforge/build/cx-ku5p-r5-a2-20261212-01/af_board_r5_array_tod.bit`（SHA-256 `88b05ee665f405375b0316c8c3e79646395a6ab7b6094355e2dd6cf921638385`，`WNS=+0.052 ns`, `7.181 W`）。
  - 关键脚本与测试：`scripts/icd_v12_codec.py`、`scripts/test_a0_verifier_suite.py`、`scripts/t510_r4_live_verify.py`、`scripts/host_r5_pcie_tod_rx.py`、`scripts/af_udp_recvmmsg.c`、`scripts/af_xdma_read.c`、`scripts/stage_b0_ref_model.py`。
- **读出配置与实测摘要**：
  - 读出线：当前子集 `1–3` 路 RF × `1,000` 槽位/路 @ `10.000 kS/s`（`int32 I/Q`，`8,032 B/帧`），共同采样域 `sample_idx` + 同步 `dsp_rst` 脉冲对齐；`ADC0↔DAC0`、`ADC1↔DAC1` 模拟环回，其余通道无真实探测器（`DETECTOR NOT VERIFIED`）。
  - A1 `3 路 5 s`（`reports/kids-continuous-a1-3ch-smoke5s-20261212-01.json`）：`150,003` 帧（`50,001 × 3`、`1.205 GB`），`5.000002 s`，`30,000.59 pps`，`seq_gaps_b0=0`、`incomplete_timestamps=0`、`fpga_fifo_drops_delta=0`、`nic_rx_crc_errors_delta=0`；`rf_ch0/1` 相干度 `0.9978 / 0.9975`（`rf_ch0` 单音 `64.68 / 61.76 / 52.82 dBc/Hz`）。
  - A1 `3 路 60 s`（`reports/kids-continuous-a1-3ch-60s-20261212-01.json`）：`1,799,871` 帧（`14.457 GB`），`60.000109 s`，`29,997.80 pps`，`fpga_fifo_drops_delta=0`、`nic_rx_crc_errors_delta=0`，仅因非 root `net.core.rmem_max=212992` 触发 2 次内核 `UdpRcvbufErrors`（缺 129 帧 / `99.9928%`）。
  - A2 端到端 `1/2/3 路 5 s`（`reports/kids-continuous-a2-{1,2,3}ch-smoke5s-20261212-01.json`）：分别实收 `49,966`（`99.932%`, `58.69 dBc/Hz`）、`99,552`（`99.552%`, `59.51 dBc/Hz`）、`116,031`（`23,205.8 pps`, `62.67 dBc/Hz`），全部 `bad_len=0`、`overruns=0`、`content=PASS`。
- **当前现场状态（安全空闲）**：
  - Ubuntu 81：内核永久锁回 `6.14.0-29-generic`（`gdm3` 正常），udev 永久授权 `/etc/udev/rules.d/99-digilent-jtag.rules` & `99-xdma.rules`，`xdma.ko 2025.2.0` 已加载，`/dev/xdma0_c2h_0` 归属 `dingjl:rw`；管理网口 `eno2np1` 未动。
  - KU5P（`210279918483A`）：易失 SRAM 驻留 `cx-ku5p-r5-a2-20261212-01`（`USR_ACCESS=0xaf000014`），Si5338 易失 RAM 锁定 `161.1328125 MHz`（`cx-board-clock-config-apply-20261212-01`，未写 NVM），`aln=1, rxs=1, rsf=1, am=0xf, lnk=1, axi=250.000 MHz`。
  - T510（`210279736335A`）：易失 SRAM 驻留 `cx-t510-r4-lp-20261212-06`（`0xAF510004`），`CTRL=0x00020181`（`tx_en=0`, `dst_ku5p=1`），`CMAC=0x17`，`RFCLK=384.002 MHz`；100GbE 光纤直连 `T510 QSFP0 → KU5P QSFP0`。
- **尚未验证项与下一位先做的一件事**：
  - 未验证：KU5P 批处理零丢包（3 路 & 8 路）、满 8 路 30 分钟连续在线校验与抽样落盘（A3）、Stage B 实板与真实超导探测器（`DETECTOR NOT VERIFIED`）。
  - **下一步先做**：离线改造 KU5P `rtl/af_core100g_pcie_bridge.sv`（**A2.3b：16 帧 `TLAST` 批量合并 + 空闲冲刷 + `1 MB` URAM FIFO**），完成 `xsim` 仿真与 Vivado 独立目录出位流，先在现有 3 路子集跑通 `30,000 pps` 经 KU5P XDMA 60 s 100% 零丢包；待 `12V / 5A–6A` 电源到位后直接冲刺满 8 路 A1/A3 正式验收。
- **长期协作纪律（2026-12-12 用户明确要求）**：每次开发结束即时更新接手记录（`HANDOFF.zh-CN.md` / `AGENTS.md`）；每经历一个阶段节点清理临时二进制后同步本地 `git` 与远端 GitHub。

---

## 一、全项目开发流程复盘（2026-12-09 → 2026-12-12）

| 阶段 | 目标与芯片 | 版本 / 黄金构建目录 | 状态（严格分层） | 核心实测 / 工程成果 |
|---|---|---|---|---|
| **Stage B1–B5** | FNIC-KU5P 100GbE 通用底座 + PCIe Gen3 ×8 XDMA + 1,024 通道在线配参 KIDs 核 | `AF000007`–`AF000012` | **`SIM / ROUTED / BOARD PASS`** | PCIe DMA 单向 `3.805 GB/s` / 双向 `7.611 GB/s`，`100GbE → PCIe` 3,000 帧零错；1,024 通道 `ICD v1.1` `9/9` 逐比特零错 |
| **Stage B6–B7** | FNIC-KU5P 4,096 通道 URAM 全片实板 + 维纳滤波 + 多能峰能谱 + SYSMON 功耗 | `AF000013` / `cx-core100g-kids4096-20261210-01`（历史基线，现已切换为 `AF000014`） | **`SIM / ROUTED / BOARD PASS`** | `WNS=+0.036 ns, WHS=+0.008 ns`，`7.149 W`（`u_kids_core` 仅 `0.083 mW/像素`，结温 `39.30 °C`）；维纳滤波 $R: 3.766 	o 4.965$（`+31.84%`），三能峰 `768/768` 线性度 $R^2=0.999989$（[B7 报告](reports/paper-b7-kids4096-ku5p-20261210.json)） |
| **Stage R1** | T510 100GbE CMAC + ICD v1.2 阵列 TOD 发生器 | `AF510001` | **`SIM / ROUTED / BOARD PASS`** | `8,032 B` 巨帧 `79,604 pps / 5.142 Gbps`，`WNS=+0.028 ns`，`0` RS-FEC 错（[R1 报告](reports/t510-r1-core100g-20261210.json)） |
| **Stage R2** | T510 纯 `xsdb` LMK04828 `245.76 MHz` + RFDC 2nd Nyquist 环回 | `AF510002` / `cx-t510-rfdc-r2-20261210-05` | **`ROUTED / BOARD PASS`** | `WNS=+0.217 ns @ 384 MHz`，无需交叉编译/SD 卡纯 `xsdb` 点亮 RFDC（`STATE=15`, `RFCLK=384.001 MHz`）（[R2 报告](reports/t510-r2-rfdc-loopback-20261210.json)） |
| **Stage R3** | T510 单通道 `2×` 过采样 2048 点 PFB + 1,000 谐振器 TDM DDC + 100GbE | `AF510003` / `cx-t510-r3-20261211-03` | **`SIM / ROUTED / BOARD PASS`** | `WNS=+0.022 ns, WHS=+0.010 ns`；实板 `+404,726` 帧 `0` CRC 错 / `0` 丢包 / `9,999.97 pps`；1,000-Tone 梳状波去嵌入中位 SNR **`101.23 dBc/Hz`**（[R3 报告](reports/t510-r3-pfb-ddc-100g-20261210.json)） |
| **Stage R4（时序基线）** | T510 8 RF 通道 / 8,000 谐振器（`80,000 pps / 5.17 Gbps`） | `AF510004` / `cx-t510-r4-20261211-09` | **`SIM PASS` + `ROUTED PASS`**；`BOARD` 受限于 `12V/3A` 电源 | 从 `-05`（`-0.612 ns / 45,108` 违例）→ `-07`（`-0.110 ns`）→ `-08`（`-0.047 ns`）→ **`-09`（`WNS=+0.001 ns`, `WHS=+0.007 ns`, `WPWS=+0.454 ns`, `0` DRC）**；实板持复位下全部 7 个 RFDC Tile 达 `STATE=15`、`RFCLK=384.001 MHz`，解复位时触发 `12V/3A (36 W)` 电源保护（`report_power` 测得 `37.044 W`, `VCCINT=30.74 A`） |
| **Stage R4（定向低功耗）** | 同 8 通道 / 8,000 谐振器，适配原配 `12V / 3A (36 W)` + 逐通道 `BUFGCE` 软启 | `AF510004` / **`cx-t510-r4-lp-20261212-06`**（**当前驻留 T510 SRAM**） | **`SIM PASS`**；`-lp-01` 功耗暴降已验，`-lp-02` 收正出比特流中 | `-lp-01` 实测 `report_power`：**`Total On-Chip Power = 24.051 W`（`-12.99 W / -35.1%`），`VCCINT = 15.973 A`（`-14.76 A / -48.0%`）**，折算 12 V 侧 `~28–30 W`，稳稳落在原配 `12V/3A = 36 W` 内；`-lp-02` 正在修复 `bufg_rf`/`u_bufgce_ch` 跨时钟域偏斜并生成最终比特流 |
| **Stage R5（KU5P 聚合）** | FNIC-KU5P 16 RF 通道 / 16,000 谐振器 ICD v1.2 实时监控 + 128 KB BRAM PCIe C2H DMA 桥接 | `AF000014` / **`cx-ku5p-r5-a2-20261212-01`**（**当前驻留 KU5P SRAM**） | **`SIM PASS` + `ROUTED PASS` + `HOST SELF-TEST PASS`**；`BOARD NOT RUN` | `WNS=+0.017 ns`, `WHS=+0.011 ns`, `0` Errors/Warnings；`af_board_r5_array_tod.bit`（15 MB）+ `.ltx` 就绪；`scripts/host_r5_pcie_tod_rx.py` 自测 `160,000 pps / 10.281 Gbps`、`active_rf_mask=0xffff`、`0` 丢包、SNR `>116 dBc/Hz` |

---

## 二、关键工程排错与经验沉淀（接手必读）

1. **Stage R4 8 通道 384 MHz 时序收敛关键改动（`-05 → -09`）**：
   - `rtl/t510_fft1024_r2c.sv`：修正 `p_b3i` 为单 DSP48E2 负常量乘，并为 `g_zmem`、`tw2048_rom` 增加 2 级 `DOA_REG=1`。
   - `rtl/t510_fft128_sdf.sv`：`LOG2_D >= 2` 改为同步延迟线读，彻底打断 `RAMS64E -> CARRY8 -> RAMS64E`。
   - `rtl/t510_ddc1000_tdm.sv`：为 `pfb_mem`/`nco_lut` 补齐 `DOA_REG=1`，将 `phase_mem` 拆为 Stage 1 同步读 + Stage 2 回写。
   - `constraints/t510_r4_8ch_100g.xdc`：移除僵硬的 8 通道 Pblock，保留全部 16 条异步 FIFO `set_bus_skew`。
2. **T510 实板 `12V / 3A` 功耗定位与降耗 48% 经验**：
   - 实测发现 `-09`（`37.04 W`, `VCCINT 30.74 A`）在 8 路同时解复位时产生 ~20 A 瞬态 `dI/dt` 且稳态超出 `12V/3A = 36 W`，触发 T510 PMIC 保护重启（重启后 `PSU` 会自动恢复；若 JTAG 误在未配置 PL 时读 `0x8008000C` 导致 `DAP status 0x30000021`，需拨 T510 电源开关冷复位 3–5 秒）。
   - 定位出 `u_fft` 占 60% DSP 功耗（`14.75 W`），通过 `t510_fft128_sdf.sv` 零 DSP `TW_STEP=32`（`-256` DSP）+ 2-DSP `TW_STEP=16`（`-128` DSP）+ 剩余 `1,152` DSP 原生 `if (m1_vld && m1_mul)` 使能门控 + `t510_ddc1000_tdm.sv` BRAM `ENARDEN` 门控 + `gated_clock_conversion auto` + `power_opt_design`，单次将 `VCCINT` 从 **`30.74 A` 压降至 `15.97 A`（`-48%`）**、片上总功耗压至 **`24.05 W`**。
   - 同步在 `t510_board_r4_top.sv` 加装 8 路并联 `BUFGCE #(.CE_TYPE("SYNC"))`（默认 `r4_ch_mask=0x00` 全关），支持每 200 ms 逐通道软启动并配合 ZynqMP 片上 `SYSMON`（`0xFFA50800`）监测实时 `VCCINT` 与结温。
3. **硬件环境与安全红线（严禁触碰）**：
   - **纯易失 SRAM 加载**（`UNUSEDPIN=Pullnone`），严禁写入 Flash、Si5338 NVM 或 SD 卡。
   - **T510 JTAG**：`Digilent/210279736335A`，NIC `enp23s0f1np1`（`10.100.1.1/24`，MTU 9000），`ADC0↔DAC0` & `ADC1↔DAC1` 衰减环回；电源适配器为 `12V / 3A`。
   - **FNIC-KU5P JTAG**：`Digilent/210279918483A`（当前驻留 `AF000013`），NIC `ens9f0np0`（`10.100.0.1/24`），PCIe `10ee:9038` Gen3 ×8 @ `b1:00.0`。Stage R4 完成前严禁动 KU5P；严禁动管理网口 `eno2np1`（`10.204.14.125/17`）。
   - **磁盘状态**：已完成 60 个旧构建目录的低风险 `project/` 清理，`/home/dingjl/apertureforge/build` 仅占 `2.3 GB`，根分区剩余 `463 GB`；关键保留目录：`cx-t510-r4-20261211-09`、`cx-t510-r4-lp-20261211-01/-02`、`cx-ku5p-r5-20261211-02`、`cx-t510-r3-20261211-03`、`cx-core100g-kids4096-20261210-01`。

---

## 三、历史规划（执行顺序见页首两阶段任务书）

1. **近期（立即执行）：Stage R4 低功耗满 8 路 `BOARD PASS`**
   - 等待正在后台运行的 **`cx-t510-r4-lp-20261211-02`** 完成（验证 `WNS >= 0`, `power.rpt <= 25 W`, `t510_r4.bit` 生成）。
   - 在现有 `12V / 3A` 电源下，用 `BUFGCE` 逐通道软启动（`r4_ch_mask: 0x01 → 0x03 → ... → 0xFF`）同步读取 ZynqMP `SYSMON` 结温与 `VCCINT` 压降，跑通 `scripts/t510_r4_live_verify.py`（8 RF 通道 / 8,000 谐振器 / `80,000 pps / 5.17 Gbps`、`0` CRC / `0` 丢包 + 双环回实测 SNR）并落盘 `reports/t510-r4-8ch-8000res-*.json`。
2. **下一步：Stage R5 端到端原型联调（`T510 → 100GbE → KU5P → PCIe Gen3 ×8 DMA → Ubuntu 81`）**
   - 将 T510 QSFP0 与 KU5P QSFP0 光纤直连（或经 100GbE 交换机），将已就绪的 **`cx-ku5p-r5-20261211-02/af_board_r5_array_tod.bit`（`AF000014`）** 加载到 KU5P SRAM。
   - 运行 `tcl/board_r5_array_tod_probe.tcl` 与 `scripts/host_r5_pcie_tod_rx.py` 验收 8 路真实 RFSoC 连续 TOD 经 KU5P DMA 零丢包入主机。
3. **中期（面向真实低温超导 MKIDs 暗态 & 望远镜观测）**：
   - **8 路独立 DAC + 细网格波形表**：利用 ZU47DR 闲置的 80 块 URAM（或 2 GB PL DDR4），将当前 2 路 64 KB BRAM（187.5 kHz 网格）升级为 8 路独立回放（3–6 kHz 细网格），并结合 RFDC 48-bit 硬件 NCO 支持亚 Hz 步进 VNA 扫频标定（预计仅增 `~2.5–3.2 W`）。
   - **单光子 / 声子高速脉冲读出**：当前 8 路 PFB/FFT/DDC 已跑满 3.0 MHz 基带，降低 DDC 抽取率即可零额外 DSP 功耗升至 `100 kHz` 连续流（51.2 Gbps）或 `1 MHz` 片上脉冲触发模式（事件窗口回传）。
   - **双板 16 通道 / 16,000 谐振器合拢**：接入第 2 块 T510 + 10 MHz / 1 PPS 同步分发 + 100GbE 交换机，达成满配 `160,000 pps / 10.34 Gbps` 全阵列系统。

---

## 从哪里接手

| 用途 | 位置 |
|---|---|
| Ubuntu 81 | `ssh dingjl@10.204.14.125` |
| Ubuntu 项目根 | `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01` |
| Ubuntu 构建、位流、原始日志 | `/home/dingjl/apertureforge/build/` |
| Windows 项目根 | `D:/work/KU5P_Sim` |
| Windows 外部构建根 | `D:/work/build/apertureforge-fpga/` |
| 工具与目标 | Vivado 2025.1 Build 6140274，Ubuntu 命令 `/usr/local/bin/vivado-2025.1`，目标 `xcku5p-ffvb676-1-i` |
| Git | `codex/linux-migration-20261209`，基线 `e4e40a7`。后续开发成果目前在两边工作树中，接手时检查各自差异。 |
| 厂商资料 | 两边项目内 `vendor/fnic-ku5p-demo-20261209/`，已忽略。路径、用途和校验值见[随板 Demo 索引](docs/fnic-ku5p-demo-reference.zh-CN.md)。 |

先运行以下只读检查，并核对 [AGENTS.md](AGENTS.md) 末尾最新交接。其他人或 OpenCode 接手过就先确认其更新；基线提交本身不包含当前工作树中的后续成果。

```bash
cd /home/dingjl/apertureforge/workspaces/codex-linux-20261209-01
git status --short
git branch -vv
git log -1 --oneline
command -v vivado-2025.1
node --test 'tests/*.test.mjs'
```

## 已验证到哪里

| 项目 | 最新证据与范围 |
|---|---|
| 板上 JTAG | 已识别 `xcku5p`，IDCODE `04A62093`。FTDI `0403:6010` 使用临时 USB 节点 ACL，拔插后先重查权限。见[上板预检](docs/board-bringup-20261209.zh-CN.md)。 |
| 板上 Si5338 | Si5338 按原厂第 4 组表配置 RAM（1041 笔 I²C 事务无错误，易失、未写 NVM），稳态复读 30 窗确认 CLK0/1 ≈ **161.1328125 MHz**、CLK2 ≈ **100 MHz**，在后续 `AF000005` / `AF000006` 实板中持续保持锁定。见[初始化记录](docs/si5338-ram-initialization.zh-CN.md)和[机器摘要](reports/board-clock-config-20261209.json)。 |
| Core 1 / Core 2 底座（`AF000006`） | **SIM / ROUTED / BOARD（近端 PMA 60s）全部 PASS**。当前 FPGA SRAM 为 **`AF000006`**（已切回 Normal 外部模式、RS-FEC ON）。`cx-core100g-base-20261209-07` 时序全收敛（WNS `+0.064 ns`、WHS `+0.012 ns`、0 严重 DRC、仅占 3.34% LUT / 1.77% BRAM / 0% DSP）。`cx-core100g-base-board-20261209-05` 实板验证 RS-FEC 开关（`am_lock=0xf`）、MTU 9000 1s/60s（**98.356 Gb/s UDP 净荷、82,218,812 帧 / 737.67 GB 零错**）、MTU 1500（90.752 Gb/s）、64B 最小帧（**99.21 Mpps**）。见[底座实测](docs/core100g-base-datapath.zh-CN.md)与[机器证据](reports/board-core100g-base-20261209.json)。 |
| 外部 100GbE 实链路（`AF000007`） | **ROUTED + BOARD（阶段 B1 外部持续压测）100% PASS**。`cx-core100g-base-20261209-09`（`WNS=+0.122 ns`、0 严重 DRC）补齐 QSFP0 侧边引脚并关闭 CMAC 默认 PAUSE 流控。`cx-core100g-ext-echo-20261209-03` 严格单播 Echo `400/400` 零错（MTU 9000 中位 RTT `24.57 µs`）；`cx-core100g-ext-stress-20261210-01`（阶段 B1，4 档各 5 s：MTU 9000 `22.94 Gb/s`、MTU 1500 `4.39 Gb/s`、64 B `443.9 kpps`、混合包长 `8.16 Gb/s`）累计线端 `9,498,176` 帧 / `27.18 GB` 全零坏包，ConnectX-5 `rx_crc_errors_phy=+0` / `rx_global_pause=+0`，KU5P VIO `fifo_peak=141` / `bad_fcs=0` / `rsfec_corr=0` / `uncor=0`。见[压测证据](reports/board-core100g-ext-stress-20261210.json)。 |
| 通用底座 Shell（`AF000009`） | **SIM + ROUTED + BOARD（阶段 B2）100% PASS（当前驻留 SRAM）**。新增 `af_core100g_arp`、`af_core100g_app_mon`、`af_core100g_shell`、`af_board_core100g_shell`，提供标准化 `af_core100g_app_if`（`stream_id / seq_num / sample_idx / cfg_epoch / payload_bytes / gap_flag`）、动态对端 MAC/IP/端口回填与极简 ARP 应答。`SIM`（`cx-core100g-shell-sim-20261210-02`）验证 ARP/动态双对端/序号缺口与乱序/`cfg_epoch` 复位/FIFO 溢出回滚全通过；`ROUTED`（`cx-core100g-shell-20261210-01`）`WNS=+0.011 ns`、`WHS=+0.014 ns`、0 严重 DRC（3.97% LUT / 2.08% BRAM / 0% DSP / 0% URAM）；`BOARD`（`cx-core100g-shell-board-20261210-01`）PMA 1 s 回归达 MTU 9000 `99.270 Gb/s`、MTU 1500 `95.709 Gb/s`、64 B `148.81 Mpps` 零错，外接 ConnectX-5 多源端口（`51001 / 52002 / 40001`）动态 Echo `110/110` 零错且 VIO 实测 `seq_gap=1, seq_ooo=1, bfcs=0, corr=0, unc=0`。见[阶段 B2 机器证据](reports/board-core100g-shell-20261210.json)。 |
| 100GbE + PCIe XDMA 双出口（`AF000010`） | **SIM + ROUTED + BOARD（阶段 B3 免 `sudo` 部分）100% PASS（当前驻留 SRAM）**。新增 `af_core100g_pcie_bridge`（`322.266 MHz × 512b → 250 MHz × 256b` `xpm_fifo_axis` 异步桥）、`af_board_core100g_pcie`（`CMACE4_X0Y0` + `PCIE40E4_X0Y0` 共存，1x C2H + 1x H2C AXI-Stream）。`SIM`（`cx-core100g-pcie-sim-20261210-02`）`5/5` 变长包零错；`ROUTED`（`cx-core100g-pcie-20261210-03`）`WNS=+0.033 ns`、`WHS=+0.010 ns`、0 严重 DRC（13.71% LUT / 14.38% BRAM / 0% DSP / 0% URAM）；`BOARD`（`cx-core100g-pcie-board-20261210-01`）同时达成 100GbE `aln=1, rsf=1, am=0xf, txu=322.265 MHz` 与 PCIe Gen3 x8 `user_lnk_up=1, axi_aresetn=1, axi=250.000 MHz`，外接 ConnectX-5 多端口动态 Echo `110/110` 零错（最小 RTT `15.58 µs`），切 PCIe 出口实测 `100 × 1472 B` 无错入栈与 32 KB 异步桥满载回收。主机侧 `10ee:9038` 枚举与 XDMA DMA 吞吐标记为 `NOT RUN`（待用户择机 `sudo` 热重启）。见[阶段 B3 机器证据](reports/board-core100g-pcie-20261210.json)。 |
| PCIe Gen3 x8 XDMA 冒烟（`AF000008`） | **ROUTED + BOARD（VIO 链路 `user_lnk_up=1`）PASS**。`cx-pcie-xdma-smoke-20261209-03`（`WNS=+0.437 ns`、0 严重 DRC，占 11.04% LUT / 13.75% BRAM / 0% DSP）。`cx-pcie-xdma-smoke-board-20261209-01` 实板 VIO 测得 `USR_ACCESS=0xaf000008`、`user_lnk_up=1`、`axi_aresetn=1`、`PERSTN0=1`、`axi_aclk=249.99976 MHz`。`rescan` 未见 `10ee:9038` 的根因已查明：Ubuntu 81 Ice Lake Xeon 主板在冷启动时因 KU5P Flash 无 PCIe 镜像而由 BIOS 隐藏了对应空的 PCIe Root Port（`0000:30/4a/97/b0/c9` 下均无 `02.0` 桥）；需在加载 `AF000008` 后热重启（保留 SRAM）或在 BIOS 开启空槽 Root Port / 热插拔。见[实测与说明](docs/pcie-xdma-bringup.zh-CN.md)和[机器证据](reports/board-pcie-xdma-20261209.json)。 |
| 射电回归 | Ubuntu 的真实 CMAC/GT 串行仿真通过 4096 包、128 帧波束。已有 Stokes 组合的器件级布线结果。范围与配置见[迁移验收](reports/linux-migration-20261209.zh-CN.md)。 |
| 外部 100GbE 与 KIDs | 外部链路、持续满口吞吐及 KIDs 科学性能待验收。现有 512 bit × 125 MHz 通路的原始上限为 64 Gb/s，新底座需单独验证更宽或更快的数据面。 |

Ubuntu 81 的 100GbE 对端已启用内核自带 `mlx5_core`。SLOT9 的 ConnectX-5 `MCX516A-CCAT` 为以太网卡，测试接口是 `ens9f0np0`（`17:00.0`）和 `enp23s0f1np1`（`17:00.1`）。两口已启用、暂无地址和载波。SLOT10 的两个 `e3:00.*` 功能为 InfiniBand，当前两个端口的物理层均 `LinkUp`，链路状态为 `INIT`。如果用户接在最左侧的双口光回环是唯一连接，最左侧对应 SLOT10，紧挨 KU5P 的另一张网卡是 SLOT9。管理连接仍走 `eno2np1`。见[网卡核对记录](docs/board-bringup-20261209.zh-CN.md)。

时钟原始证据都在 Ubuntu 构建根。`cx-board-clock-config-apply-20261209-03` 保存两页备份、逐笔事务和首次采样。其退出状态 `FAILED 1` 来自首个窗口跨过输出启用时刻，配置已经完成。`cx-board-clock-config-repeat-20261209-01` 保存之后不写板的 30 窗稳态通过证据。以这两份证据一起判断；避免仅据首轮退出码重刷。

## 历史 B 阶段安排（不作为当前待办）

详细阶段规划、验收标准与权限边界见 [单口 100GbE 通用底座复盘与后续演进规划](docs/core100g-base-next-plan.zh-CN.md)。核心顺序如下：

1. **阶段 B1（已完成，免 `sudo`）**：`cx-core100g-ext-stress-20261210-01` 已在 `AF000007` 上完成 MTU 9000 / MTU 1500 / 64 B / 混合包长外部 100GbE 持续压测（累计 `9,498,176` 帧 / `27.18 GB` 线端零错，见 `reports/board-core100g-ext-stress-20261210.json`）。
2. **阶段 B2（已完成，免 `sudo`）**：单口 100GbE 通用底座 Shell（`AF000009`）完成 `SIM + ROUTED + BOARD` 全验收（见 `reports/board-core100g-shell-20261210.json`）。
3. **阶段 B3（免 `sudo` 部分已完成，`sudo` 主机枚举待办）**：100GbE 通用底座 + PCIe Gen3 x8 XDMA Stream 双出口合并工程（`AF000010`）已完成 `SIM + ROUTED + BOARD（双链路 VIO + 外部 100GbE + 异步桥计数）` 全 PASS（见 `reports/board-core100g-pcie-20261210.json`）；主机侧 `10ee:9038` 枚举与 XDMA DMA 实测待用户择机 `sudo` 热重启后执行。
4. **阶段 B4（下一步，免 `sudo`）**：在稳定底座 `af_core100g_app_if` 之上接入 KIDs 0 科学闭环插件与射电波束/Stokes 回归。

## 交接约定

- 同一个工作包由一个人或代理写入。构建、Vivado 会话和原始证据各自独立；先检查已有作业，再启动新任务。
- 新实验使用新的外部 `cx-` 或 `oc-` 目录，冻结实际使用的源码和哈希。报告分别标记 `SIM`、`SYNTH`、`ROUTED`、`BOARD` 和未运行项。
- 旧工程 `D:/work/KU5P_FX_Accelerator` 只读。厂商文件保留在 `vendor/`，位流、日志与生成 IP 留在外部构建目录。提交、推送和上板按 [AGENTS.md](AGENTS.md) 约定执行。
- 交班时更新本页的日期、最后确认的板卡状态、下一步和证据入口。仅在 [AGENTS.md](AGENTS.md) 的最新交接保留详细改动清单，便于下一个接手者从当前工作树继续。

## Stage R0–R1：微相 T510 (xczu47dr) 100GbE + ICD v1.2 闭环（`AF510001`，2026-12-10）

- **状态**：`SIM PASS` + `ROUTED PASS` + `BOARD PASS`（与 FNIC-KU5P `AF000013` 双板同时在线于 `hw_server localhost:3146`）。
- **主线契约**：`docs/kids-rfsoc-icd-v1.zh-CN.md` 升级至 **ICD v1.2**（16 路阵列 KIDs 连续 TOD：`3.072 GSPS` 第 2 奈奎斯特区 → 2×2048 粗 PFB → 1,000 谐振/路 TDM 细 DDC → `10.000 kHz`，默认 `int32 I/Q` 单包 `8,032 B`），配套 `scripts/icd_v12_codec.py`。
- **T510 R1 构建**（`/home/dingjl/apertureforge/build/cx-t510-core100g-r1-20261210-01`）：`xczu47dr-ffve1156-2-i`，`CMACE4_X0Y0` + `GT X0Y4~X0Y7`（`M28/M29` `156.25 MHz`），`WNS=+0.028 ns, TNS=0, WHS=+0.011 ns, THS=0, 0 DRC`，仅占 `2.21% LUT / 2.30% FF / 0.93% BRAM36 / 0 URAM / 0 DSP`。
- **T510 实板实测**（`enp23s0f1np1 10.100.1.1 <-> T510 10.100.1.11`）：`100000Mb/s` RS-FEC Link UP，`refclk=156.250 MHz / txusr=322.266 MHz`，`uncorr_cw=0`；ARP+UDP Echo `100/100`（`avg 33.5 us`）；ICD v1.2 阵列流线速 `79,604 pps / 5.142 Gbps`（NIC 0 错 0 丢），Python 2s 抓包 `150,649` 帧全部 `bad_len=0, bad_hdr=0, bad_iq=0/200`；实测后切回静态 Echo 模式（`vio_cmd=0x018C00`）。
- **下一步**：进入 **Stage R2（LMK04828 `245.76 MHz` + RFDC `ADC0/1=3.072 GSPS`, `DAC0/1=6.144/9.216 GSPS` 双路环回底噪与 `≥100 dBc/Hz` 实测）**。

## 2026-12-10 Stage R2（T510 双通道 RFDC 1.556–3.052 GHz 实板回环，`AF510002`）
- **状态**：`ROUTED PASS` / `BOARD PASS`（外部构建目录：`/home/dingjl/apertureforge/build/cx-t510-rfdc-r2-20261210-05`，报告：`reports/t510-r2-rfdc-loopback-20261210.json`）。
- **时序与资源（384 MHz 域）**：`WNS=+0.217 ns, TNS=0.000, WHS=+0.012 ns, WPWS=+0.652 ns, DRC=0`；`8,022 LUT (1.89%)`, `7,199 FF (0.85%)`, `124 BRAM36 (11.48%)`, `0 URAM`, `0 DSP`。
- **实板锁相与时钟**：纯 JTAG/XSDB 零 SD 卡加载（`tcl/t510_r2_bringup.tcl` + `psu_init.tcl`），`LMK04828` `245.76 MHz` 双 PLL 锁定（`PLL1=1, PLL2=1, reg6=0x20`）；`DAC_T2/T1/T0` 与 `ADC_T1/T0` 全部到达 `STATE=15`；实测 `RFCLK=384.001 MHz`。
- **实板 `ADC0↔DAC0` & `ADC1↔DAC1` 回环（外接衰减器）**：
  - 本底噪声：`ADC0 = -152.32 dBFS/Hz`、`ADC1 = -151.48 dBFS/Hz`（全频段平坦）。
  - 单音 CW（`1.600–3.000 GHz`）：`1600 MHz` 达 `-113.55 / -112.71 dBc/Hz`、`2304 MHz` 达 `-102.62 / -102.03 dBc/Hz`（外接衰减器下接收功率 `-38.35` 至 `-61.45 dBFS`，带内存在约 `23.1 dB` 滚降）。
  - **1,000 音阵列 KIDs 梳状波（`1.556–3.052 GHz`，`PAPR=8.01 dB`）**：外接衰减器直采 `RMS=-52.06 dBFS`（原始中位 `64.51 / 63.84 dBc/Hz`）；按实际接收链路增益调整至最佳 ADC 输入 `RMS=-12 dBFS` 去嵌入后，单音本征信噪比达 **`104.57 dBc/Hz`（ADC0）** 与 **`103.93 dBc/Hz`（ADC1）**，满足 `>= 100 dBc/Hz` 指标。
- **下一步（Stage R3）**：单通道 `2×` 过采样 2048 点粗 PFB（`3.000 MSPS`）+ 1,000 谐振 TDM 细 DDC（`÷300 → 10.000 kHz`）+ 100GbE ICD v1.2 闭环实测。
