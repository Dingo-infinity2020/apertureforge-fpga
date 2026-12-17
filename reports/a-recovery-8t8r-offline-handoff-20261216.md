# 物理 8T8R 离线入口与构建交接报告（2026-12-16 13:15 CST）

- **状态**：`OFFLINE_PASS + BITSTREAM_SIGNED_OFF`（`af-t510-r4-8t8r-20261216-01` 全流程正裕量签核并产出 `.bit`；三项生产入口与门禁 30/30 PASS；严格停在离线交接处，未上板、未烧写、未改系统配置、未提交/推送）
- **固定接收基线**：KU5P `0xAF000016`（`vio_cmd=0x0618c00`） + 同步读候选 E（`/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf/af_xdma_sync_read`）
- **81 主机状态**：`python3 -B af.py status` = `HOST_IDLE`（`refcnt=0`, `readers=[]`, `permission_granted=false`）

## 1. Vivado 8T8R 构建排查与 `af-t510-r4-8t8r-20261216-01` 进度

1. **上一轮 `af-t510-r4-8t8r-20261215-03` 失败根因（已定位）**：
   - `post_route.dcp` 终态：`WNS = -0.233 ns`、`TNS = -259.824 ns`（`4,128` 个违例端点）、`WHS = +0.010 ns`，门禁跳过 `.bit`。
   - 根因一：`constraints/t510_r4_8t8r_100g.xdc` 中 `pblock_rf_bufgce` 错指 `CLOCKREGION_X0Y3:CLOCKREGION_X0Y3`（`xczu47dr` 该区无 `BUFGCE`，全部 `BUFGCE` 位于 `X4` 列）且 `IS_SOFT=1`，导致 `bufg_rf`（`BUFGCE_X0Y5` / `X4Y0`）与 `u_bufgce_ch`（`X4Y1..X4Y4`）跨区产生 `-1.528 ns` 时钟偏斜。
   - 根因二：`impl_1` 未启用 `-directive Explore`，留下 `-0.189 ns` 域内 PFB/URAM 尾部路径。
2. **修复与新冻结运行 `af-t510-r4-8t8r-20261216-01`**：
   - `constraints/t510_r4_8t8r_100g.xdc`（SHA-256 `06fd6318673d477cce7eff84447927309f8232978332cf3e61523639fe05a33e`）改为 `CLOCKREGION_X4Y3:CLOCKREGION_X4Y3` + `IS_SOFT false`。
   - `tcl/t510_r4_8t8r_build.tcl`（SHA-256 `3d8456d568c35a5e4f5b4db0cb34a7aeca3a76db51873e575d0421395c99da70`）为 `opt_design`/`place_design`/`phys_opt_design`/`route_design` 启用 `-directive Explore`，并将 `write_bitstream` 门禁收紧为 `WNS >= 0 && WHS >= 0`。
   - **最终构建结果（`2026-12-16 14:20:40` 完结，总耗时约 `120 min`，对照旧基线 `~112 min`）**：
     - **分阶段耗时**：Stage 1a（CMAC OOC）`85 s`、Stage 1b（顶层综合）`729 s`、Stage 2（opt+power_opt+place）`2,533 s`、Stage 3（phys_opt+route）`2,891 s`、`write_bitstream` `110 s`。
     - **最终时序（`reports/timing.rpt`）**：**`WNS = +0.011 ns`、`TNS = 0.000 ns`**（`0 / 1,061,165` 违例）、**`WHS = +0.010 ns`、`THS = 0.000 ns`**（`0 / 1,060,826` 违例）、**`WPWS = +0.448 ns`、`TPWS = 0.000 ns`**（`0 / 244,579` 违例）；`RFDAC0_CLK` `WNS=+0.011 ns / WHS=+0.010 ns`，`txoutclk_out[0]` `WNS=+0.087 ns / WHS=+0.010 ns`，`clk_pl_0` `WNS=+3.190 ns / WHS=+0.012 ns`。
     - **布线/DRC/CDC/功耗/资源**：`route_status.rpt` `483,811 / 483,811` 全布通、`0` 布线错误；`write_bitstream` 预检 DRC `0 Errors, 0 Critical Warnings, 0 Warnings`；`cdc.rpt` 维持既有异步跨时钟组（无新增未约束跨时钟违例）；`power.rpt` 总片上功耗 `21.344 W`（动态 `19.833 W` + 静态 `1.511 W`，结温 `45.6 °C`）；`utilization.rpt` LUT `47.50%`、FF `21.08%`、BRAM `70.37%`、URAM `40.00%`（`32/80`）、DSP `59.93%`。
     - **产物身份与说明**：`t510_board_r4_8t8r_top.bit`（`33 MiB`，SHA-256 `ea7761e242444b045cf019ec98e67d03813aabae77e77a91b09c6d635e3d403a`）；`checkpoints/post_route.dcp`（`202 MiB`，SHA-256 `d6de881b6c41e84cb878bd79f64bd7fced4f7d1bf03161df69e5c809f0500352`）。注：末尾 `write_hw_platform -include_bit` 因脚本将 `.bit` 写于构建根目录而非 `impl_1/` 目录而报错未生成 `.xsa`，不影响 `.bit` 自身完整性与时序签核。

## 2. 三项离线入口与正式 A3 门禁升级

### 2.1 八路 DAC 装载、逐路启用、共同起播与双路/异常停机归零
- **实现**：`scripts/af_sync_multich.py`（SHA-256 `f2581cc2bb5d9a8353b8f221372ea4204b8f3221e10cac4c1570e02de8621bd4`）在 `MultiChLiveBoardAdapter` 中支持 `physical_dac_banks=8`（`VERSION=0xAF510005`、`CAP_INFO=0x08080001`），按 `DAC_BANK`（`0x38`）分页写入 `build_dac_bank_waveform` 波形并逐字回读校验，按 `DAC_CTRL`（`0x34`）逐路使能与共同起播，并在正常停机与异常收尾后执行限时 `DAC_CTRL=0` 归零与 `restart_inhibited` 锁存；完整保留 `0xAF510004` 2T8R 回归（cases 1–11）。
- **正/反例与首错**：
  - 正例 `8t8r_full_dac_load_ramp_play_stop_pass`：`dac_banks=[0..7]`、`dac_ctrls=[0x00000000,0x00000001,0x00000003,...,0x000000ff,0x00000000]`、`PASS`。
  - 错版本：`baseline_check_failed:unexpected_t510_version:0xaf510004:expected_0xaf510005`
  - 错能力字：`baseline_check_failed:unexpected_t510_cap_info:0x02080001:expected_0x08080001`
  - 缺波形：`prepare_channels_failed:missing_dac_waveform:ch=5`
  - 错 bank：`prepare_channels_failed:dac_bank0_sel_mismatch:got=1:exp=0`
  - 回读不一致：`prepare_channels_failed:dac_bank3_readback_mismatch:word=2:got=2074081449:exp=0xa5324646`
  - 掩码不符：`prepare_channels_failed:prepare_ch0_dac_ctrl_mismatch:got=0x00000002:exp=0x00000001`
  - 停机未归零：`stop_dac_ctrl_zeroed=False`、`restart_inhibited=True`

### 2.2 正式 A3 门禁强制完整八路射频签名与窗参
- **实现**：`scripts/af_a0_verify.c`（SHA-256 `180af2319ebcc8beeb0e5ab5b379be9989955eaee7543856fc1eeaa66b997d4b`）编译至 `/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf/af_a0_verify`（SHA-256 `09dddeb355e8f831b157c5ad262a388b83c93b5407530c431c8fddbb725448d3`），`parse_rf_signatures` 拒绝重复 `ch` 与重复/含糊 `slot` 并输出 `rf_signature_per_ch`；`af_sync_multich.py --formal-a3` 强制校验 `RF0–RF7` 各自签名、单路检查帧数、预定起止 `sample_idx`、时长和速率。
- **反例与首错**：
  - 仅给 RF0 签名：`formal_a3_incomplete_rf_signatures:missing=[1, 2, 3, 4, 5, 6, 7]`
  - 含糊/重复 slot：`formal_a3_ambiguous_or_duplicate_slot:10:ch=1`（`af_a0_verify` 返回码 `2`）

### 2.3 同窗计数对账参与最终判定
- **实现**：`scripts/ku5p_vio_check.py`（SHA-256 `2cb155fd81c364d98410c356f20280b5546391daa4e246a02`）`validate_post_run_counters` 与 `af_sync_multich.py` 同窗核对 `T510 == UDP == bridge_in == bridge_out + bridge_drop + inflight_residual`、`bridge_out == host + bounded_tail`、`xdma == host` 及零错误计数，明确停源、排空、尾流与在途残余边界。
- **反例与首错**：
  - 复现 `UDP=4800, bridge_in=4600, bridge_out=4500, bridge_drop=50, host=4000`：单元测试触发 `[udp_vs_bridge_in_mismatch:udp=4800!=bridge_in=4600, bridge_conservation_mismatch:in=4600:out=4500:drop=50:residual=50, unexplained_bridge_drop:50:allow=0:drain=False, unexplained_bridge_out_vs_host:bridge_out=4500:host=4000:tail=500:allow=0:drain=False]`；端到端触发 `ku5p_counter_check_failed:t510_vs_udp_mismatch:t510=400!=udp=4800,...`。
  - 另通过精确守恒与合理解释排空尾流正例，并覆盖缺边界字段（`missing_boundary:t510_tx_packets` 等）、非零错误（`nonzero_fcs_and_udp_errors:2`）与残余无法解释反例。

## 3. 离线回归汇总与源码身份

| 项目 | 结果 | 证据路径 / 哈希 |
| :--- | :--- | :--- |
| `python3 -B scripts/test_af_sync_multich.py` | **30/30 PASS** | `/home/dingjl/apertureforge/build/af-sync-multich-offline-qncgsr48`（`/tmp/test_multich3.out`） |
| `python3 -B scripts/test_dma_rx_offline.py` | **PASS**（A 9/9, B 418.7k–437.8k pps, C 11/11） | 81 工作树直跑 |
| `node --test tests/*.test.mjs` | **35/35 PASS** | 81 工作树直跑 |
| `scripts/test_af_sync_multich.py` | 测试集 | `8c1c63ec7525eddac8cb2b31619c3c2bbfb11292062cc2970bc122a91202490c` |

## 4. 仍待实测项目（`BOARD NOT RUN`）

1. 现场授权后，烧写 T510 `t510_board_r4_8t8r_top.bit`（`0xAF510005`）并固定 KU5P `0xAF000016`（同步读候选 E），依次验证 T510→网卡、T510→KU5P、1→8 路逐路并发与 DAC 回读（如需 `.xsa` 可按 `post_route.dcp` 或拷贝 `.bit` 至 `impl_1/` 补导出）。
2. 现场已改为每路两个 `5 dB` 串联（共 `10 dB` 衰减），上板后核对板内遥测电压/温度/锁定/复位（注：当前无外置整板电源测量仪器），执行短窗、独立中窗及连续 `1,800 s`（`144,000,000` 帧零缺失、逐路射频响应与停机重开）正式验收。
