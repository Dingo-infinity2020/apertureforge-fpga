# A 恢复 START 逐路开钟、配表与统一起采 RTL 仿真报告（2026-12-14）

- 验证层级：`SIM`（Vivado `xvlog`/`xelab`/`xsim` 2025.1 + `unisims_ver` `BUFGCE` + 真实 RTL）
- 结论：`PASS`（`6/6`，`FAIL=0`）
- 仿真目录（81）：`/home/dingjl/apertureforge/build/a-recovery-start-sim-20261214/`（含 `sim.log` 与 `tb_a_recovery_start.vcd`）
- 仿真平台：`sim/tb_a_recovery_start.sv`（例化 `t510_rfdc_r4_engine`、`t510_board_r4_top` 的 8 路 `g_rf_ch` `BUFGCE` + `ch_ce_q`/`ch_rst_cnt`/`ch_run_q` + 2 级中继寄存器 + `t510_pfb2048_2x_fir` + `t510_fft1024_r2c` + `t510_ddc1000_tdm` + `t510_r4_icd_mux8`）

## 1. 根因定位与脚本修复

- **根因**：`rtl/t510_board_r4_top.sv` 第 213–238 行规定 `if (dsp_rst_rf) ch_ce_q <= 1'b0; ch_rst_cnt <= 4'd0; ch_run_q <= 1'b0;`。旧控制顺序（`a3_rf_loopback_xdma_verify.py` 与 `t510_r4_live_verify.py`）在逐路预热与配表之后再次写入 `r3_dsp_rst=1`（`ctrl_rst`），导致已逐路开启的 8 路 `ch_ce_q` 全部清零并在写 `ctrl_tx` 时于同一 `rf_clk` 周期同时冷启动。
- **修复**：
  - `scripts/t510_r4_live_verify.py`：将全局 `dsp_rst=1, ch_mask=0` 复位前移到逐路开钟之前；进入直播流前仅写 `ctrl_pause`（`dsp_rst=0, tx_en=0, dac_en=1`）保持 `ch_ce_q=1`，再写 `ctrl_live`（`dsp_rst=0, tx_en=1, dac_en=1`）。
  - `scripts/a3_rf_loopback_xdma_verify.py`：将 `set_ctrl_seq([(ctrl_rst, 30), (ctrl_tx, 0)])` 改为 `set_ctrl_seq([(ctrl_idle, 20), (ctrl_tx, 0)])`，避免 `tx_en` 拉高前脉冲 `dsp_rst=1` 抵消逐路预热。

## 2. RTL 仿真与反例结果（`PASS=6 FAIL=0`）

| 场景 | 目的 | 实测关键波形 / 寄存器结果 | 结论 |
|---|---|---|---|
| `S1` 旧 `ctrl_rst -> ctrl_tx` 反例 | 复现最后一次全局复位抵消逐路预热 | 写 `ctrl_rst` 后 `obs_ch_ce_q` 清零；写 `ctrl_tx` 后 `ce_rise_cyc[0..7]` 全部同拍为 `616`（`all_same=1`） | PASS（反例复现） |
| `S2` 关钟写表反例 | 验证未开钟通道写 LUT 不生效 | `ch_mask=0x01` 时向 `ch1` 写 `{bin=77, step=0xDEAD01}`，因 `rf_clk_ch[1]` 门控关闭，`cfg_l0[0]` 仍为原值 `0x3f32aaaab` | PASS（反例拦截） |
| `S3a/b` 逐路开钟 + 不同码型配表 | 先全局复位（`ch_mask=0`）释放，再逐路开钟并写入不同 `cfg_bin`/`cfg_step` | `ce_rise_cyc[0..7]=877,980,1084,1192,1295,1403,1506,1610`（严格递增）；`ch0/ch3/ch7` `cfg_l0[0]` 分别回读为 `{10,0x010000}`、`{13,0x013333}`、`{17,0x017777}` | PASS |
| `S3c` 统一起采（无 `dsp_rst=1`） | 验证 `tx_en 0->1` 保持 `ch_ce_q=0xFF` 且 8 路同拍起采 | `ce_dip=0`；`acq_en_ch[0..7]` 全部在 `rf_clk` 第 `1719` 拍同拍拉高；`tod_tvalid` 首拍跨度 `733` 拍（`< 1024`，源于逐路启动后 PFB 128 拍相位差，`1.9 us / 100 us`）；`sidx=0,1` 均收齐 `0xFF` 全 8 路，`stat_fifo_drops=0` | PASS |
| `S4` 缺路反例（`ch_mask=0xDF`） | 验证屏蔽 `ch5` 时接收端可检出缺路 | `obs_ch_ce_q=0xDF`，`sidx=2` 仅发 `ch 0,1,2,3,4,6,7`，`ch5` 缺席 | PASS |
| `S5` 复位重入 | 验证停机复位后可再次逐路预热并统一起采 | 复位重入后 `sidx` 归零，8 路在 `epoch=3` 再次对齐发出 `sidx=0`（跨度 `403` 拍 `< 1024`），`stat_fifo_drops=0` | PASS |
