# 8T8R 长窗恢复第三轮离线修复与冻结交接（2026-12-16）

> **状态**：`OFFLINE_PASS` / `SIM_PASS` / `BUILD_04_RUNNING`（严格离线，未烧写、未上板、未重跑实板长窗，未提交/推送 Git）。保留 `af-t510-r4-8t8r-20261216-02`（`PID 1311688`）、`af-t510-r4-8t8r-20261216-03`（`PID 1325579`）以及历史实板证据（300 s 通过、60 s #1 失败、1,800 s @ 950.47 s 失败）不动。

## 1. 三项离线修复与复现证据

### 1.1 同代次复位（`rtl/t510_r4_icd_mux8.sv`、`rtl/t510_board_r4_8t8r_top.sv`、`sim/tb_t510_8t8r.sv`）
- **根因**：多拍 `dp_reset` 期间，板顶层 `t510_board_r4_8t8r_top.sv` 将 `epoch_m1`/`epoch_sync` 强行复位为 `16'd1`，覆盖了 `u_mux8` 锁存的 `killed_epoch=55`；同时 `tx_rst` 分支将 `rf_rst_tx` 强置 `1` 并在释放期清除了 `fault_first_sidx`/`fault_sidx_valid`，导致同代次软件 DSP 复位后重新从 `seq=0, sample_idx=0` 发包。
- **修复**：
  - `rtl/t510_r4_icd_mux8.sv`（SHA-256 `4640679c4fcbf10f4177fbd67e6c30dfcb0aed201b2d5420c4b041a0f065b376`）：`rf_rst_tx` 仅由 `rf_rst` 2 拍同步驱动（`tx_rst` 不再伪造 `rf_rst_tx`）；新增 `active_epoch_val` 并用 `!epoch_killed_by_rst` 保护 `tx_rst` 锁存，避免多拍复位或默认 `1` 覆写 `killed_epoch`；`fault_first_sidx`/`fault_sidx_valid`/`align_lost_sticky`/`align_lost_cnt` 仅在 `!tx_rst && rf_rst_tx && !enable && (!epoch_killed_by_rst || cfg_epoch != killed_epoch)` 时清零。
  - `rtl/t510_board_r4_8t8r_top.sv`（SHA-256 `bcbaa7b762a97071454fea5240a48f3b28a113588c34f2ad1b3105ced9f8d1ff`）：`dp_reset` 期间 `epoch_m1`/`epoch_sync` 持续跟踪 `r3_cfg_epoch_axi`，不再强行复位置 `16'd1`。
- **仿真回归**（`sim/tb_t510_8t8r.sv`，SHA-256 `ab76ed436dae9fe4096b455da453dac3081b91e4f2e392363e5dce1c9709159a`）：
  - 复现命令：
    ```bash
    source /opt/amd/vivado-2025.1/2025.1/Vivado/settings64.sh
    xvlog -sv rtl/af_refclk_meter.sv rtl/t510_rfdc_r4_8t8r_engine.sv rtl/t510_r4_icd_mux8.sv sim/tb_t510_8t8r.sv
    xelab -L xpm -timescale 1ns/1ps tb_t510_8t8r -s sim_t510_8t8r
    xsim sim_t510_8t8r -runall
    ```
  - 结果：**`T510_8T8R_SIM_PASS (0 errors)`**（`PASS_STEP1`..`PASS_STEP10` 全通过），覆盖：1 拍短脉冲 `dp_reset` + 同代次 DSP 复位（`STEP 10a`）、24 拍多拍 `dp_reset` 期间外部 `epoch=1` 注入 + 同代次 DSP 复位（`STEP 10b`）、包边界与包中复位（`STEP 9`）、AXI `0x48[2]`（`fault_sidx_valid=1`）与 `0x4C`（`fault_first_sidx=1`）保留回读，以及新代次 `epoch=57/59` 从零干净起流（零半包/跨代拼包）。

### 1.2 正式对账与尾流分窗证据（`scripts/af_sync_multich.py`）
- **根因**：`auto_tail_drops` 仅凭 `stop_elapsed_s` 加上硬编码 `+ 25000` 额度（20 ms 给出 26,600 额度），导致缺少分窗边界的 500 帧桥丢包反例被放行。
- **修复**：`scripts/af_sync_multich.py`（SHA-256 `67d96fb724142032c96bb06de98c692f742f550ddd85687c149aaa8c982720e0`）移除 `+ 25000` 与纯耗时推算；仅当存在实际停源前计数值（`pre_stop_t510_tx_packets == frames_good`）且可算出 `post_stop_tail_tx = t510_tx_delta - pre_stop_t510_tx_packets >= 0` 时，才允许把该实测尾流包数归为尾流额度；`reconciliation_evidence` 明确分栏记录 `science_window_cutoff`、`stop_source_evidence`、`drain_evidence` 与 `residual_evidence`（保留 `ku5p_granularity: "end_of_run"`）。

### 1.3 监控缺失源端计数与真实监督器回归（`scripts/af_sync_multich.py`、`scripts/test_af_sync_multich.py`）
- **修复**：`_validate_regs_health` 强制校验 `0x20`、`0x24`、`0x2C` 存在且为非负整数；缺失或无效时标记 `source_counters_valid: false` 与 `missing_source_counters`，在 `read_baseline`、`read_monitor_status`、`issue_stop_write_and_readback` 落盘 `sysmon_live.jsonl` 时保留 `raw_stdout`/`raw_stderr`，并在 `checks["source_counters_ok"]` 拒收该窗。
- **自测复现**（`scripts/test_af_sync_multich.py`，SHA-256 `9f13828a41d962032d9212bc9aa24990922e088d0fbd50b0e688cc1799d8b392`）：
  - 复现命令：`python3 -B scripts/test_af_sync_multich.py`
  - 原始结果路径：`/home/dingjl/apertureforge/build/af-sync-multich-offline-v847xhq6/summary.json`（**`52/52 PASS`**）
  - 新增正反例：
    - `codex_500_drop_counterexample_rejected`：复跑 Codex 500 帧反例（`xdma=400, verifier=400, bridge_in=900, bridge_out=400, bridge_drop=500, stop_elapsed_s=0.02` 无分窗边界）-> 拒收（`unexplained_bridge_drop:500:allow=0:drain=True`）。
    - `split_window_tail_drop_evidenced_positive`：`pre_stop_t510_tx_packets=400, total=432, bridge_drop=32` -> 通过并验证 `split_window_boundary_verified=True`。
    - `xsdb_rc0_missing_0x20_0x24_0x2C_marked_and_rejected`：XSDB `rc=0` 遗漏 `0x20`/`0x24`/`0x2C` -> `sysmon_live.jsonl` 标出缺失字段、保留 `raw_stdout` 并拒收。
    - `real_supervisor_normal_monitor_timeout_and_stop_timeout`：真实 `run_supervised_capture` + 离线模拟 `reader`/`verifier` 与 mock XSDB，验证正常采样 `PASS`、监控超时单次有界停机（`DAC_CTRL=0x00000000` + 子进程回收）、停机超时锁存 `safe_stop_executed=False`（配合 `run_sync_multich` 写 `restart.lock`）。
  - 其余离线套：`python3 -B scripts/test_dma_rx_offline.py`（`OFFLINE_PASS`）、`node --test tests/*.test.mjs`（`35/35 PASS`）、`python3 -B af.py status`（`PREFLIGHT_ONLY / HOST_IDLE`）。

## 2. 新冻结候选构建与 SHA-256 核对

- **构建目录**：`/home/dingjl/apertureforge/build/af-t510-r4-8t8r-20261216-04`（`PID 1496525`，Vivado 2025.1 批处理运行中，`source_snapshot.json` 基线提交 `2849cad1e55f9d9ac8f49899d2d88271a35a7eb2`）。
- **关键源码与入口 SHA-256**：
  - `rtl/t510_r4_icd_mux8.sv`: `4640679c4fcbf10f4177fbd67e6c30dfcb0aed201b2d5420c4b041a0f065b376`
  - `rtl/t510_board_r4_8t8r_top.sv`: `bcbaa7b762a97071454fea5240a48f3b28a113588c34f2ad1b3105ced9f8d1ff`
  - `sim/tb_t510_8t8r.sv`: `ab76ed436dae9fe4096b455da453dac3081b91e4f2e392363e5dce1c9709159a`
  - `scripts/af_sync_multich.py`: `67d96fb724142032c96bb06de98c692f742f550ddd85687c149aaa8c982720e0`
  - `scripts/test_af_sync_multich.py`: `9f13828a41d962032d9212bc9aa24990922e088d0fbd50b0e688cc1799d8b392`
- **剩余缺项（待 `-04` 构建落地与 Codex 复核）**：
  - `-04` 仍在综合/实现中，最终时序（WNS/WHS）、布线、DRC、CDC（含新 DAC 握手 CDC-1）、总线偏斜与 `.bit` 产物哈希待 `-04` 完成后核对；KU5P FEC 仍仅在收尾读取（`ku5p_granularity: "end_of_run"`）。
