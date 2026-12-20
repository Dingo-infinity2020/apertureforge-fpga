# ApertureForge｜2 线 × 百量级谐振器 1 MS/s 声子识别与处理路线单

- **分支与独立工作树**：`feat/phonon-2x128-readout` @ `/home/dingjl/apertureforge/workspaces/feat-phonon-2x128-1msps`
- **基线切分点**：`a6a021b`（tag `a-8t8r-300s-pass-pause`，原 `codex/linux-migration-20261209` 保持干净，支持两路 AI 并行推进）
- **决策与分工**：用户统领方向与指标拍板；本分支专注 **方向 3（T510 1 MS/s 高速读出 + KU5P 实时声子/内应力事件识别与跨像元符合）**；Codex / AGY 在关键里程碑做独立审阅。

> **2026-12-18 用户决定：声子分支优先。** 下一工作包以 [独立审阅与真实射频闭环执行书](../reports/phonon-2x128-phase3-review-and-acceptance-20261218.zh-CN.md) 为准。Phase 1 已测数字仿真通过，Phase 2 双片已布局布线但 CDC 未最终签核，历史数字传输及在片 HIL 报告待补端到端证据，真实 DAC/ADC 脉冲闭环尚待验证。优先两线各 1–4 个实测频点，逐步至 8–16；2×128 是数字容量和后续扩展目标。原 8T8R A 分支继续冻结。

---

## 1. 物理背景与目标指标

亚毫米波 MKIDs 阵列在低温下会受到衬底（Si/蓝宝石）封装热失配微裂纹引发的**内应力弛豫（stress relaxation）**及宇宙线轰击，产生微秒级**非热声子暴发（athermal phonon bursts）**：
- **时间尺度**：上升沿 $\tau_r \approx 1\text{–}10\,\mu\text{s}$，准粒子复合衰减 $\tau_{\text{qp}} \approx 20\text{–}200\,\mu\text{s}$。在 10 kHz（100 µs/点）下会被抹平，必须瞄准 **`1.000 MS/s`（`1 µs` 分辨）**。
- **空间特征**：弹道/准弹道声子在 `0–30 µs` 内扫过衬底上多个物理相邻谐振器，形成**多像元微秒级时间符合（coincidence cluster）**；而单像元 TLS/读出噪声或孤立事件不具备多通道同步特征。
- **目标规模**：**2 条物理读出线 × 百量级谐振器（目标每线 64–128 点，共 128–256 点）@ `1.000 MS/s`**，具体上限按实测 DSP/BRAM/时序与功耗摸顶确定。

---

## 2. 硬件与吞吐预算（T510 ZU47DR + KU5P + 主机 81）

| 环节 | 2 × 16 点 @ 1 MS/s（Phase 2 闭环） | 2 × 64 点 @ 1 MS/s | 2 × 128 点 @ 1 MS/s（Phase 3 目标上限） | 关键约束与架构对策 |
|---|---|---|---|---|
| **T510 RFDC & PFB** | 2 线（关 6 线） | 2 线（关 6 线） | 2 线（关 6 线） | 仅开 2 路 PFB（3.000 MSPS/子带），预计功耗低于 8T8R 满载，实际负载及热稳态待测 |
| **T510 高速 DDC** | 每线 16 点，3×抽取至 1 MS/s | 每线 64 点，TDM 16-tap 线性相位 FIR | 每线 128 点，TDM 16-tap 线性相位 FIR | ZU47DR 4,272 DSP48；128 点×16 tap / 128 clk = 16 路复 MAC/线（2 线 32 路，资源充裕） |
| **100GbE 原始流 (`int32 I/Q`)** | `256 MB/s` (`2.05 Gb/s`) | `1.024 GB/s` (`8.19 Gb/s`) | `2.048 GB/s` (`16.38 Gb/s`) | 远低于 100GbE 线速；采用版本化 `FAST_IQ` 包格式（`flags[3:0]=4'h4` 扩展支持 `n_tones <= 128`） |
| **KU5P 实时识别核 (`250 MHz`)** | 32 MS/s 总样本 | 128 MS/s 总样本 | 256 MS/s 总样本 | **双线并行 2 条 `int32` TDM 流水线**（每条 128 MS/s < 250 MHz），后接统一跨像元符合引擎 |
| **KU5P → 主机 PCIe XDMA** | 原始全量 + 32 B 事件包 | 事件包 + 触发抓窗（可选原始全量） | **事件包（~MB/s）+ 触发前后抓窗（Pre/Post-trigger）** | 规避 2 GB/s 长时间连续写盘瓶颈，同时保留声子事件的完整微秒级原始波形用于离线科研复核 |

---

## 3. KU5P 实时声子识别流水线（升级自 `af_kids_core`）

1. **`af_kids_unpack_i32`**：解包 `FAST_IQ` `int32 I/Q` 流（支持每线 `1..128` 通道、2 线独立 `stream_id/line_id`），保留 `0xC001` 逐通道校准与 `0xC002` 匹配滤波器系数在线下发。
2. **`af_kids_proj_i32`**：逐通道去基线 $(I-I_0, Q-Q_0)$ 并沿谐振环切向 $(\cos\theta, \sin\theta)$ 投影为高动态标量相位响应 $p[n]$（带饱和标记）。
3. **`af_kids_fir_i32`**：16-tap TDM 匹配滤波器（面向 `1 MS/s` 典型 $\tau_r \approx 2\,\mu\text{s},\ \tau_{\text{qp}} \approx 40\text{–}80\,\mu\text{s}$ 声子脉冲模板，支持运行期在线重载）。
4. **`af_kids_trig_i32`**：逐通道过阈触发、峰值搜索、死区抑制，并额外记录**上升沿时间 `t_rise`**与**过阈持续宽度 `t_over`**，辅助区分极快电学毛刺（`1–2 µs`）与真实声子脉冲（`>10 µs` 衰减尾）。
5. **`af_phonon_coinc`（新增跨像元符合引擎）**：
   - 在可配滑动时间窗 `COINC_WIN_US`（默认 `20 µs`）内聚合 2 条线全部通道的触发事件；
   - 按 `hit_count`（命中通道数）与 `width` 实时打标：
     - `CLASS_SINGLE_EVENT`（单像元独立脉冲，如单光子/局部 TLS）
     - `CLASS_PHONON_BURST`（`hit_count >= cfg_coinc_min_hits`，默认 `>= 3` 通道在 `20 µs` 内符合，判定为衬底内应力/宇宙线声子暴发）
     - `CLASS_FAST_GLITCH`（极窄单拍/饱和电学尖峰）
   - 输出 32 B 硬件事件包（含 `burst_id`、`coinc_hits`、`dt_from_first_us`、`rise_us`、`peak_val`、`sample_idx`）。

---

## 4. 三阶段爬坡实施计划与并行安全底线

- **Phase 1（离线物理建模 + KU5P `int32` 识别与声子符合 RTL 仿真）**：
  - 建立 `scripts/phonon_1msps_model.py` 真值脉冲生成器 + 硬件位精确参考模型 + 自动化单测；
  - 升级 `af_kids_*` 至 `int32` 并新增 `af_phonon_coinc.sv`，跑通 XSim 联合仿真（对比 Python 黄金参考零误差）。
- **Phase 2（2 线 × 8–16 点 @ 1 MS/s 实板物理闭环）**：
  - T510 DAC 直接合成带真实上升沿、衰减常数与跨像元微秒级延迟的模拟声子脉冲，经物理 RF 回环进 ADC → 100GbE → KU5P 实时识别 → 81 主机对照真值验证漏检率、误报率与到达时间误差。
- **Phase 3（容量摸顶至 2 线 × 64–128 点 @ 1 MS/s）**：
  - 扩展 T510 高速 TDM DDC 与 KU5P 双流水线，实测资源、时序、温升与实板最大稳定通道数。
- **双分支并行防冲突底线**：
  1. 两分支分别在独立 worktree 中开发，互不修改对方目录；
  2. 任何时候只允许一个分支访问实板硬件，T510 JTAG 必须走 `scripts/t510_safe_xsdb.py`（共用 `/tmp/af_jtag_3146.lock` 防 DAP 锁死）；
  3. 实板验证与离线仿真结果严格分列，不混淆。
