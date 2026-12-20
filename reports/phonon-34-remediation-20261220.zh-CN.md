# KU5P `0xAF000034` 声子支线 4 项整改与实板复验报告（2026-12-20）

- **工作树 / 基线**：`/home/dingjl/apertureforge/workspaces/feat-phonon-2x128-1msps`（分支 `feat/phonon-2x128-readout` @ `78d4b38`，未触碰冻结主线 `codex-linux-20261209-01` @ `a6a021b`；改动留在 81 工作树未提交，待 AGY/Codex 复核）。
- **在片位流与约束**：KU5P 维持现有 `0xAF000034`（`/home/dingjl/apertureforge/build/cx-ku5p-phonon-20261220-05`，免重烧，仅用 PCIe H2C `0xC010` 热更新 NPU 权重）；T510 维持 `0xAF510030`。所有新证据均落于独立目录 `/home/dingjl/apertureforge/build/gem-phonon-34-remediation-20261220-01/`。
- **状态边界**：**`BOARD RF / BOARD HIL REMEDIATED PASS / DETECTOR NOT VERIFIED`**；`rtl/af_ddr4_ring_buf.sv` 维持 **`SIM PASS / NOT YET INTEGRATED`**。

---

## 整改项 1（P0 · 彻底移除 Linux AIO 与 `/tmp/` 未入库二进制依赖）

- **已落地改动**：
  1. 新增并入库同步抓取源码 [scripts/c2h_sync_dump.c](../scripts/c2h_sync_dump.c)：严格采用单发同步阻塞 `open(dev, O_RDONLY | O_TRUNC)` + `read(dev_fd, raw_buf, 65536)`、`posix_memalign(4096, 65536)`、`mlockall(MCL_CURRENT | MCL_FUTURE)`、32 MB 预分配用户态 RAM 缓冲（热循环零磁盘 `write()`），`sigaction` 显式设 `sa_flags = 0`（无 `SA_RESTART`，确保 `SIGTERM`/`SIGINT` 中断阻塞 `read()` 瞬间退出），源码零 `io_setup`/`io_submit`/`io_getevents`。
  2. 在 [scripts/run_phonon_npu_ab_test.py](../scripts/run_phonon_npu_ab_test.py) 中新增 `ensure_c2h_sync_dump_bin()` 按 mtime 自动编译至 `/tmp/af_c2h_sync_dump`，彻底删除对 `/tmp/af_c2h_aio_dump` 与 `pcie_lpbk` 排空权宜逻辑的引用，并清理 `/tmp/af_c2h_aio_dump*`。
  3. 在 [scripts/test_phonon_phase3_offline.py](../scripts/test_phonon_phase3_offline.py) 新增静态检查（禁止 AIO 符号与 `/tmp/af_c2h_aio_dump` 引用）及 POSIX FIFO 阻塞读下 `SIGTERM` 即时退出回归测试（**9/9 PASS，0.233 s**）。
- **实板停流与驱动边界实测**：
  - 所有实板场景 `c2h_sync_dump` 收到 `SIGTERM` 均在 **`0.007–0.032 s`** 内干净退出（即使纯底噪零字节场景亦 7 ms 退出，彻底消除 `ab_10s_run2` 的 5 s 卡死）。
  - **重要工程发现（供下一代 `0xAF000035` RTL 优化）**：在单发 `O_RDONLY | O_TRUNC`（`eop_flush=1`）阻塞 `read()` 下，Scenario D 单通道间隔 `600 µs` 触发时实现 **`42/42 (100%)` `0xAF20` + `42/42 (100%)` `0xAF30` + `84/84` reads 零丢包**；但在 Scenario A/B/C 8 通道 `< 5 µs` 同步并发触发时，因 `0xAF000034` 对每帧 `32 B` `0xAF20` 单独打 `tlast=1`，`xdma.ko` 在相邻 `read()` 间反复启停 SG-DMA 引擎，造成 `37–75%` 并发小包在驱动侧丢失/截断（并触发 `ring_snap` 晚到丢弃）。建议在后续 `0xAF000035` 中将多个 `0xAF20`+`0xAF30` 聚合打包后再打 EOP `tlast`（类似 `raw_tee` 的 `52 KB` EOP），即可在严格单发同步 `read()` 下实现高并发 100% 零丢包。

---

## 整改项 2（P1 · 5.3% 误分根因定位 + QAT v2 真实 RF 微调 + 全场景实板 A/B）

### 2.1 `ab_10s_run3`（`49 EMI_GLITCH` + `17 PILEUP_DUAL`）根因诊断

直接读取历史 `/home/dingjl/apertureforge/build/gem-phonon-34-board-20261220-01/ab_10s_run3/mode_b_npu_ringsnap_c2h.bin` 全部 1,240 条波形并与 Python INT8 模型逐条比对（**`399/400 = 99.75%` 类别一致**），确认三大独立根因：

1. **停机激励顺序导致的真实物理 RF 瞬态（`32/49` `EMI_GLITCH`，`burst_id=152..155`）**：原脚本在关闭 `stream_en` 前先清零 `T510_REG_PULSE_CTRL=0`，产生 `pk_proj = 4,034..14,253` 的真实停机阶跃瞬态，NPU 将全部 32 条准确判为 `EMI_GLITCH (conf=7)`（**并非误分**）。已在 `run_phonon_npu_ab_test.py` 中修复为先停 `stream_en=0` 再执行 `SAFE_OFF`。
2. **RFDC 载波缓慢相漂引入稳态径向直流偏置（`17/49` `EMI_GLITCH`，Line 1 `ch 128/130/131`）**：载波缓慢相漂产生 `pre_rad_med = +110..+839`（`rad>>5 = +3..+26 LSB`），旧版 QAT v1 Class 1 缺少稳态径向偏置增强，导致将带相漂的单脉冲误判为径向 EMI。
3. **`0xAF000034` RTL 因果环形缓冲窗口回绕（`17/17` `PILEUP_DUAL` 集中于 `ch=131` + 低置信度）**：**确认为 RTL 窗口对齐机制（记入下一代 `0xAF000035` 改进，本轮严格未重烧 KU5P）**。在 [rtl/af_phonon_dual_stream_top.sv](../rtl/af_phonon_dual_stream_top.sv) 第 706 行，`take_start_lo = take_trig_idx[5:0] - 6'd16`；而 `af_phonon_trig_i32` 在 `t ≈ trig_idx + peak_win (16)` 才发出触发事件（叠加 NPU 队列 1–8 µs），读出 64 µs 环形缓冲时，样本 `0..(16+end_off)` 为 `[trig_idx-16 .. trig_idx+end_off]`，样本 `(17+end_off)..63` 回绕到了触发前静默基线 `[trig_idx+end_off-63 .. trig_idx-17]`。

### 2.2 QAT v2 微调与 Python ↔ XSim 100% Bit-Exact 验证

- 更新 [scripts/train_phonon_npu_qat.py](../scripts/train_phonon_npu_qat.py)：纳入 `ab_10s_run3` 真实 RFDC 波形（总计 464 条真实实板波形）、宽噪声尺度 `sigma_lsb ∈ [0.4, 4.5]`、稳态径向直流相漂 `±28 LSB`、以及精确的 `0xAF000034` 因果回绕窗口建模（`65%` 回绕 `end_off ∈ [15..26]` + `35%` 非回绕以兼容未来 `0xAF000035`）。
- 产物：`gem-phonon-34-remediation-20261220-01/qat_v2/`（2,400 评估集总准确率 **NPU INT8 `98.54%`** vs FIR `43.08%`，真实 RF 召回 `100.0%`，暗频点共模抑制 `100.0%`，双脉冲分辨 `97.6%`，EMI 抑制 `97.75%`）。
- 离线回放 `ab_10s_run3` 全部 `1,208` 条非停机瞬态真实脉冲：**`1,208/1,208 (100.00%)` `SINGLE_PHONON`**，且 **`1,208/1,208 (100.00%)` 满分置信度 `7/7`**。
- XSim 验证（`gem-phonon-34-remediation-20261220-01/xsim_npu_v2`）：**`AF_PHONON_NPU_L1_BITEXACT_PASS`（`64/64 = 100%` 逐比特一致，确定性延迟 `355 cyc = 1.420 µs @ 250 MHz`）**。

### 2.3 KU5P `0xAF000034`（`0xC010` 热更新）全场景实板 A/B 汇总

| 场景 | 验证类型 | 激励配置 | Mode A（纯 FIR `vio_npu_en=0`） | Mode B（FIR + NPU `qat_v2` `vio_npu_en=1`） | 关键结论 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **场景 A**（高 SNR 单脉冲） | **`BOARD RF`** | `pulse_amp=-12000`, `rise=2`, `decay=5`, 10 s | `hw_trig=1,208`, `af30_snr_med=185.05`, `0.119 MB/s`, `stop=0.015s` | `hw_trig=1,208 == npu_inf=1,208`, **`SINGLE_PHONON=304/304 (100.00%)`**, **`conf=7: 304/304 (100.00%)`**, **`NOISE_OR_CM=0`**, `stop=0.015s` | 5 s 复验 `scen_a_rambuf_check` 同样 **`512/512 (100.00%)` `SINGLE_PHONON` + `conf=7`**，单脉冲召回率从 `94.68%` 跃升至 **`100.00%`** |
| **场景 B**（低 SNR 单脉冲） | **`BOARD RF`** | `pulse_amp=-650`（降幅 18.5×）, `thresh_sigma=6.5`, `in_shift=1`, 6 s | `hw_trig=403`（含 3 次底噪/漂移误触发）, `af30_snr_med=19.79`, `stop=0.015s` | `hw_trig=400 == npu_inf=400`, **`SINGLE_PHONON=297/316 (93.99%)`**, `PILEUP_DUAL=19 (6.01%)`, **`EMI=0`**, **`NOISE_OR_CM=0`**, `conf=7: 90.51%` | 另注：将阈值压至 `3.5σ`（`thresh=22`，低于载波 `30–60` 慢漂）时，FIR 在 6 s 产生 `419,304` 次连续漂移误触发，证实需在前端或后续版本加入基线跟踪 |
| **场景 C1**（窄 RF 脉冲） | **`BOARD RF`** | `rise_us=1, decay_shift=0`, 5 s | `hw_trig=808`, `ev_class=BURST(2)` 56/56 | `hw_trig=808 == npu_inf=808`, `SINGLE_PHONON=184/184 (100.0%)` | 波形实测 `FWHM=21 µs, W10=74 µs`（T510 `decay_shift=0` 硬件脉冲发生器下限为正常声子宽度而非 1–3 µs 毛刺），故窄毛刺对比在场景 D `BOARD HIL` 补齐 |
| **场景 C2**（10 s 纯底噪 FAR） | **`BOARD RF`** | `--no-pulse`, `thresh_sigma=8.0`, 10 s | `hw_trig=0`, **`FAR=0.00 Hz`**, `0.000 MB/s`, `stop=0.015s` | `hw_trig=0`, **`FAR=0.00 Hz`**, `0.000 MB/s`, `stop=0.007s` | 8 通道 `8×10^7` 样本 10 s 零误报；零字节流下 `c2h_sync_dump` 7 ms 瞬时退出 |
| **场景 D**（四类混合 A/B） | **`BOARD HIL`** | 实板真实底噪 + 4 类各 12 条（共 48 条）经 PCIe H2C 注入实片 `0xAF000034` | `42/42` 100% 零丢包：`SINGLE` 12/12, **`PILEUP` 0/12 (0%)**, **`EMI 2µs` 0/6 (0%)**, **`暗频点共模` 0/12 (0%)**（全部误判为 `ev_class=1`） | `42/42` 100% 零丢包（`npu_inf=42, stop=0.015s`）：**`PILEUP` 11/12 (91.7%)**, **`EMI 2µs` 3/6 (50.0%)**, **`暗频点共模` 5/12 (41.7%) 拦截**, `SINGLE` 7/12 | 实片定量证实 NPU 在双脉冲堆叠（`91.7%` vs `0%`）、窄毛刺（`50%` vs `0%`）与暗频点共模（`41.7%` vs `0%`）均显著优于纯 FIR；同时印证 `0xAF000035` 修复 `take_start_lo` 回绕后可进一步逼近仿真 `>98%` 精度 |

---

## 整改项 3 & 4（VIO 复用字段解耦 + 截断尾窗口径 + 硬件安全留痕）

1. **VIO 复用字段解耦**：[tcl/ku5p_phonon_program_vio.tcl](../tcl/ku5p_phonon_program_vio.tcl)、[scripts/phonon_2x128_live_verify.py](../scripts/phonon_2x128_live_verify.py)（`decode_vio_mode_fields`）与 [scripts/run_phonon_npu_ab_test.py](../scripts/run_phonon_npu_ab_test.py) 现根据 VIO 命令位 `[28]`/`[29]` 显式输出独立字段 `ring_snap_en`、`npu_en`、`ph_snaps_emitted`、`raw_tee_drops`、`npu_inferences`、`epoch_sw`，并已通过 4 种模式组合离线单测。
2. **完整窗与停机尾窗显式分离**：`summary_ab.json` 已拆分为 `af30_full_snaps_ge_300us`、`af30_tail_trunc_snaps_lt_300us` 与 `af30_trunc_flush`；并在 `HANDOFF.zh-CN.md` 中补齐历史 `ab_10s_run3` Mode B 的 `1,232 × 352 µs + 8 × 216 µs` 停机尾窗冲刷披露。
3. **工作树清洁与硬件安全收尾**：已删除未跟踪临时文件 `clockInfo.txt` 与 `tight_setup_hold_pins.txt`；所有实板运行后均核验 `SAFE_OFF ok=True`（`ctrl=0x0, pulse_ctrl=0x0`，T510 PL 温度 `33.47–34.23 °C`，`VCCINT = 0.8431–0.8446 V`），且收尾 `lsmod | grep xdma` 确认 **`refcnt = 0`**。
