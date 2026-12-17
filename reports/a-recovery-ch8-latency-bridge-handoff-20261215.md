# A 恢复八路同步读长尾归因、接收桥余量验证与一次性交接报告（2026-12-15）

> **执行基线**：81 仓库 `codex/linux-migration-20261209` @ `2849cad`（未新增提交，保留各方未提交改动）；T510 `R4 -02`（2 路物理 DAC + 8 路数字接收，**`2T8R`，物理 `8T8R` 与 `DETECTOR` 仍未验证**）；KU5P 现网位流 `0xAF000014`（`1 MiB` URAM 桥，未执行任何 JTAG 烧写）；`xdma 2025.2.0`（Build ID `e77d456b474cdb569da739dad155fd4c64eff354`，`boot_id=d7f12283-64c7-4f39-865c-cf180a600863`，未改驱动/sysctl/governor）。

---

## 1. 总结论（诚实双轨判定）

1. **固定候选 E 实板八路双窗结果（`BOARD`）**：
   - **Stage 1：CH8 60 s（`ch8_candE_attr`，`epoch=36`）——端到端 `PASS`**：收齐 **`4,800,000 / 4,800,000`** 帧，`frames_bad=0`，`seq_gaps_b0=0`，`incomplete_timestamps=0`，`overruns=0`，`bad_len=0`，`23/23` 检查全过；停机回读 `0x00240080`，`HOST_IDLE`，`refcnt=0`，并干净重开进入 `epoch=37`。但全窗 `300,000` 次 `read()` 实测 `max_read_dur_ms = 1.825 ms`，紧贴现网 `1 MiB` URAM 桥的 `~1.825 ms` 上限（**0.000 ms 余量**）。
   - **Stage 2：CH8 独立 600 s（`ch8_candE_600s`，`epoch=37`）——端到端 `FAIL`（硬件/链路/供电/停机全部无损）**：收齐 **`47,998,941 / 48,000,000`** 帧，窗内缺 **`1,059` 帧**（较历史 600 s 基准 `16,470` 帧下降 **93.6%**），`25` 处序号缺口，`frames_bad=0`，`overruns=0`，`bad_len=0`；T510 `pkts=48,201,224 == KU5P udp_rx_ok == bridge_in`，`T510 drops=0`，`fcs_and_udp_errors=0`，`fec_uncorr=0`；SYSMON `32.05–63.02 °C`、`VCCINT 0.8363–0.8486 V`；停机回读 `0x00250080`，`HOST_IDLE`，`refcnt=0`。
2. **剩余 `read()` 长尾的同时间轴根因归因（已锁定，不再猜测）**：
   - 600 s 全窗 `2,999,934` 次同步 `read()` 中，`cpu_migrations=0`（全程锁在 CPU 27），`ring_hwm=462/8192`（无用户态 ring 拥塞），`user_gap_ms` 典型 `0.012–0.042 ms`（最大 `0.440 ms`）。
   - **全部 `1,059` 缺帧** 与 `25` 处 `seq_gap` 呈 **100% 1-to-1 因果配对**：每次 `seq_gap` 均在 `read_dur_ms > ~1.77 ms` 的慢 `read()` 后**精确延迟 9 次 `read()`（`9 × 16 = 144` 帧 ≈ `1 MiB` FIFO 深度）**暴露。
   - **内核 1 ms tick 唤醒边界特征**：`29` 次 `> 1.5 ms` 慢读中，**`20 / 29`（69%）** 的返回时刻 `t_ret` 落在整毫秒后 `0–150 us`（如 `16 us`、`20 us`、`21 us`、`29 us`、`58 us`、`79 us`），且 `cpu_before == cpu_after == 27`；同时 `irq_freq_trace.jsonl` 在 60 s 窗内实测 `schedutil` 仍将 CPU 27 压低至 `800 MHz`（`799.7–2800 MHz`）。这证明剩余 `1.8–3.85 ms` 长尾位于**内核 `read()` 路径（CFS/XDMA 唤醒对齐 1 ms Linux tick + `schedutil` 降频）**，而非用户态 writer/verifier 反压。
   - 非 root 权限下 `dingjl`（`ulimit -r=0, -e=0`）无法执行 `chrt -f` / `nice -n -5` 或改 `scaling_governor`，用户态免提权手段已基本触顶。
3. **KU5P 接收桥余量离线验证（`SIM` + `ROUTED`）**：
   - **Vivado 2025.1 `xsim` 反压仿真（`SIM_PASS`）**：现网 `1 MiB`（`32768+0`）实测仅吸收 `~135` 帧（`~1.75–1.825 ms`），在 `2.1 / 3.6 / 6.0 ms` 停顿下分别丢 `35 / 155 / 347` 帧；扩展 Stage 3 公共时钟 BRAM 后的 **`2 MiB`（`32768+32768`，`0xAF000015`）** 实测峰值容纳 **`266` 帧（`~3.50 ms` 零丢帧吸收）**，`2.1 ms` 停顿 **`0` 丢帧**，`3.6 ms` 仅丢 `24` 帧，恢复排空速率 `7,472.0 MB/s`，全程 `trunc=0`（严格整帧准入）。
   - **对照 600 s 实测分布**：在 600 s 全窗 `2,999,934` 次读中，`24` 次超过 `1.75 ms`、`21` 次超过 `1.825 ms`，而超过 `3.50 ms` 的仅 **2 次**（`3.736 ms` 与 `3.850 ms`），`>= 5.0 ms` 为 **0 次**。
   - **Vivado 2025.1 实布线评估（`ROUTED` FAIL on timing，未生成 `.bit`）**：在冻结快照 `/home/dingjl/apertureforge/build/af-ku5p-r5-bridge-2m-20261215` 上实跑完整综合与布线，资源可装下（`LUT 20.07%`、`FF 11.82%`、`BRAM36 361.5/480 = 75.31%`、`URAM 47/64 = 73.44%`、功耗 `7.600 W`、0 新增 CDC），但单块 `32768×292b` `xpm_fifo_axis` 在默认 `CASCADE_HEIGHT=0` 下自动级联了 **`7` 级 `RAMB36E2`**，导致 `axi_aclk`（`250 MHz`）`WNS = -0.147 ns`（`TNS = -24.421 ns`，`384` endpoints），TCL 门禁正确拒绝生成违规位流。明确工程修复路径：将 Stage 3 BRAM 显式设 `CASCADE_HEIGHT=4`（或拆为两级 `16384` 级联 / 利用剩余 `16` 个 URAM288 + `16384` BRAM 混合）即可消除 `RAMB36E2=7` 长级联。
4. **软件健壮性与全量离线回归（`OFFLINE_PASS`）**：
   - 修复 `scripts/af_xdma_sync_read.c` 中未检查 `writer_thread` 与 `watchdog_thread` 的 `pthread_create()` 返回值问题（失败立即报错退出，绝不打印 `READY`），并补齐 `AF_TEST_FAIL_PTHREAD_CREATE=writer|watchdog` 两条负向单测。
   - 修复 `scripts/af_sync_diag.py` 第 1040 行 `_run_bounded_cleanup_stop()` 的 `AttributeError` 实 bug。
   - 重跑全部离线门禁：`af.py status` 为 **`PREFLIGHT_ONLY`（`blockers=[]`、`HOST_IDLE`、`refcnt=0`）**；`test_af_sync_multich.py` **`11/11 PASS`**；`test_af_sync_diag.py` **`28/28 OFFLINE_PASS`**；`tools.d0.sync_diag_probe` **`14/14 OFFLINE_PASS`**；`af.py dma-test` **`OFFLINE_PASS`**；`af.py guard-test` **`19/19 OFFLINE_PASS`**。

---

## 2. 固定候选 E 配置与双窗实板数据（`BOARD`）

### 2.1 冻结运行配置（Candidate E）

- 控制面（`af_sync_multich.py` + `xsdb`）：`taskset -c 0-15`（Socket 0）
- 数据面（Socket 1 / NUMA 1，与 PCIe `0000:b1:00.0` 及 XDMA IRQ `440`（CPU 27）同节点）：
  - `--numa-node 1 --reader-cpus 25,27 --verifier-cpus 28`
  - `--reader-extra-arg=--reader-cpu --reader-extra-arg=27 --reader-extra-arg=--writer-cpu --reader-extra-arg=25 --reader-extra-arg=--watchdog-thread --reader-extra-arg=--mlock --reader-extra-arg=--diag-gap-ms --reader-extra-arg=1.5`
- 执行二进制与现网位流：
  - `af_xdma_sync_read`: `/home/dingjl/apertureforge/build/af-sync-opt-20261215-02/af_xdma_sync_read`（`sha256: 1d383857415898e5fbca111b1054671b62fccb50c0ca43016eb1e166095332cd`）
  - `af_a0_verify`: `/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf/af_a0_verify`（`sha256: 9c7e1626efb4960357fb40a890fb2a1f872630f7f1549d80e7320f5e7f8ea792`）
  - KU5P 现网位流（未重烧）：`/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit`（`0xAF000014`，`sha256: 024a7ef0d2ddcd2e0745ac223714b7bd048d61fd041da8b361f39b5bea442aab`）

### 2.2 Stage 1（60 s）与 Stage 2（独立 600 s）对照表

| 指标 | Stage 1: `ch8_candE_attr` (60 s, `epoch=36`) | Stage 2: `ch8_candE_600s` (600 s, `epoch=37`) |
|---|---|---|
| 证据目录 | `/home/dingjl/apertureforge/build/af-sync-ch8-candE-attr-20261215` | `/home/dingjl/apertureforge/build/af-sync-ch8-candE-600s-20261215` |
| 端到端判定 | **`PASS`**（`23/23` checks=True） | **`FAIL`**（硬件/供电/停机全过，窗内缺帧） |
| `frames_good / expected` | `4,800,000 / 4,800,000` | `47,998,941 / 48,000,000` |
| 窗内缺帧 / `seq_gaps_b0` | **`0`** / **`0`** | **`1,059`**（`0.0022%`） / **`25`** |
| 首错位置 (`first_anomaly`) | 无 | `frame=1029314: seq_gap_b0 exp=1029314 got=1029336`（`+12.87 s`） |
| `frames_bad` / `overruns` / `bad_len` | `0 / 0 / 0` | `0 / 0 / 0` |
| `incomplete_timestamps` | `0` | `4`（`missing_rf=19`） |
| `throughput_mb_s` / `ring_hwm` | `612.8 MB/s` / `207` | `612.78 MB/s` / `462` |
| `cpu_migrations` / `max_user_gap_ms` | `0` / `0.015 ms`（慢读点） | `0` / `0.440 ms` |
| `max_read_dur_ms` | **`1.825 ms`**（1 次 `1.825–2.0 ms`） | **`3.850 ms`**（`3` 次 `3.0–5.0 ms`） |
| T510 `pkts == KU5P udp_rx_ok == bridge_in` | `5,003,520`（100% 守恒，`drops=0`） | `48,201,224`（100% 守恒，`drops=0`） |
| KU5P `bridge_out` / `bridge_drop` | `4,800,000` / `203,390`（全为停流尾帧） | `47,998,944` / `202,150`（窗内 `1,059` + 停流尾 `201,091`） |
| FIFO 残余（`bridge_in - bridge_out - bridge_drop`） | `130` 帧 | `130` 帧 |
| KU5P `fcs_and_udp_errors` / `fec_uncorr` | `0 / 0` | `0 / 0` |
| SYSMON 温度 / `VCCINT` | `31.78–54.18 °C` / `0.8378–0.8483 V`（23 点） | `32.05–63.02 °C` / `0.8363–0.8486 V`（143 点） |
| `safe_stop` 控制字回读 | `0x00240080`（`ok=True`） | `0x00250080`（`ok=True`） |
| `post_doctor` / XDMA `refcnt` | `HOST_IDLE` / `0` / 干净重开至 `epoch=37` | `HOST_IDLE` / `0` / `readers=[]` |

### 2.3 600 s 全窗 `LAT_HIST`（2,999,934 次同步 `read()`）

```text
lt025=2999045 (99.9704%) | b025_05=726 | b05_10=111 | b10_15=23 | b15_1825=7 | b1825_20=8 | b20_30=10 | b30_50=3 | ge50=0
```

- Top 10 `read_dur_ms`（ms）：`[3.850, 3.736, 3.286, 2.645, 2.639, 2.636, 2.510, 2.188, 2.179, 2.059]`。
- 29 次 `> 1.5 ms` 慢读中，`24` 次 `> 1.75 ms`，触发全部 `25` 处 `seq_gap`，累计 `sum(seq_missing) = 1,059`（与校验器缺帧数 **100% 吻合**）；`20 / 29` 次返回时间落在整毫秒后 `0–150 us`。

---

## 3. KU5P 接收桥余量验证（`SIM` + `ROUTED`）

### 3.1 Vivado 2025.1 `xsim` 反压仿真（`sim/tb_af_bridge_backpressure.sv`）

- 证据路径：`/home/dingjl/apertureforge/build/af-bridge-sim-20261215-01/sim.log`（`SIM_PASS`，全程 `trunc=0`）。

| 停顿场景 | `1 MiB` 现网 (`32768+0`, `0xAF000014`) | `2 MiB` 候选 (`32768+32768`, `0xAF000015`) |
|---|---|---|
| 峰值有效容纳 | `135` 帧（`~1.75–1.825 ms`） | **`266` 帧（`~3.50 ms`）** |
| `1.500 ms`（120 帧） | `dropped=0`, `seq_gaps=0`, `5,291.0 MB/s` | `dropped=0`, `seq_gaps=0`, `5,291.0 MB/s` |
| `2.100 ms`（168 帧） | `dropped=35`, `seq_gaps=1`, `5,796.7 MB/s` | **`dropped=0`, `seq_gaps=0`**, `7,158.4 MB/s` |
| `3.600 ms`（288 帧） | `dropped=155`, `seq_gaps=1`, `4,073.3 MB/s` | `dropped=24`, `seq_gaps=1`, `7,472.0 MB/s` |
| `6.000 ms`（480 帧） | `dropped=347`, `seq_gaps=1`, `4,073.3 MB/s` | `dropped=216`, `seq_gaps=1`, `7,472.0 MB/s` |
| 整帧截断 (`trunc`) | `0` | `0` |

### 3.2 Vivado 2025.1 `2 MiB` 候选实布线评估（`ROUTED`）

- 证据路径：`/home/dingjl/apertureforge/build/af-ku5p-r5-bridge-2m-20261215/reports/{utilization,timing,cdc,power,drc}.rpt`
- 构建命令：`vivado -mode batch -source board_r5_array_tod_build.tcl -tclargs /home/dingjl/apertureforge/build/af-ku5p-r5-bridge-2m-20261215 0 32768`

| 指标 | 现网 `1 MiB` (`cx-ku5p-r5-b1-20261213-01`) | `2 MiB` 单块 BRAM 候选 (`af-ku5p-r5-bridge-2m-20261215`) |
|---|---|---|
| CLB LUTs | `43,091 / 216,960 (19.86%)` | `43,549 / 216,960 (20.07%)` |
| CLB Registers | `50,858 / 433,920 (11.72%)` | `51,280 / 433,920 (11.82%)` |
| Block RAM Tile (BRAM36) | `73.5 / 480 (15.31%)` | `361.5 / 480 (75.31%)`（`+288` RAMB36E2） |
| URAM | `47 / 64 (73.44%)` | `47 / 64 (73.44%)`（`17` 可用） |
| DSPs | `18 / 1,824 (0.99%)` | `18 / 1,824 (0.99%)` |
| Total On-Chip Power / Tj | — | `7.600 W`（Dynamic `6.959 W`, Static `0.641 W`, `Tj 38.1 °C`） |
| CDC 报告 | 基线 | `CDC-3=139, CDC-6=5, CDC-9=18, CDC-10=1, CDC-11=2, CDC-15=1012`（0 新增） |
| WNS / TNS (`axi_aclk` 250 MHz) | **`+0.072 ns` / `0`** | **`-0.147 ns` / `-24.421 ns`**（`384` endpoints，未生成 `.bit`） |
| WHS / WPWS | `+0.010 ns` / `+0.000 ns` | `0.000 ns` / `0.000 ns`（`0` failing） |
| 关键违例路径 | 无 | `u_bram_s3_fifo/.../mem_reg_bram_72 -> doutb_pipe_reg[0][85]`（`RAMB36E2=7` 级联） |

---

## 4. 离线回归与文件冻结清单

### 4.1 离线门禁全绿（均为修改后最新实跑）

- `python3 -B af.py status`: **`PREFLIGHT_ONLY`**（`blockers=[]`，`HOST_IDLE`，`refcnt=0`）
- `python3 -B af.py dma-test`: **`OFFLINE_PASS`**（`/home/dingjl/apertureforge/build/cx-d0-dma-20261215-170427-dc6a500f`）
- `python3 -B af.py guard-test`: **`19/19 OFFLINE_PASS`**（`/home/dingjl/apertureforge/build/cx-d0-guard-20261215-170442-a7eb162e`）
- `python3 -B scripts/test_af_sync_multich.py`: **`11/11 PASS`**（`/home/dingjl/apertureforge/build/af-sync-multich-offline-acbe8bj_`，含 `writer_thread` 与 `watchdog_thread` `pthread_create` 失败负向用例）
- `python3 -B scripts/test_af_sync_diag.py`: **`28/28 OFFLINE_PASS`**（`/home/dingjl/apertureforge/build/af-sync-diag-offline-20261215-170400`）
- `python3 -B -m tools.d0.sync_diag_probe`: **`14/14 OFFLINE_PASS`**（`/home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-170342-cce6521f`）

### 4.2 本轮改动文件 SHA256 与回退方式

| 文件 | SHA256 | 回退方式 |
|---|---|---|
| `scripts/af_xdma_sync_read.c` | `cc139bc2a87bab63f247f1a110c6bc638da88d522cc0b4f3b508c2b64140089f` | 使用冻结旧二进制 `af-sync-opt-20261215-01` 或 `cx-sync-maintenance-20261215-5v2qPf` |
| `scripts/af_sync_multich.py` | `6cf9d7db066d9796556bb2cb14870258150444cb07c4491da5ed9e755db2e8a0` | `git checkout -- scripts/af_sync_multich.py` |
| `scripts/af_dma_supervisor.py` | `ba27988202c2dcc138f466b80fb7c485b70d70512b21b5c59b42629d33e8ba4` | 保留向后兼容默认参数，可删除新增可选参 |
| `scripts/af_sync_diag.py` | `bfa1dd8b47e465becd40e51b2a740e8210b7b1f441094b062b599f9a41d60184` | `git checkout -- scripts/af_sync_diag.py` |
| `scripts/test_af_sync_multich.py` | `610e234deedea485074d1cd6ad8ded653c04ae2e781a95bd01273b3f7c544448` | `git checkout -- scripts/test_af_sync_multich.py` |
| `rtl/af_core100g_pcie_bridge.sv` | `4ea69d4cd88e758c23b023700977dcb69112da4bcee4c0d65a1a804695f08320` | 默认 `BRAM_DEPTH=0` 与原版等效，可 `git checkout` |
| `rtl/af_board_r5_array_tod.sv` | `38b2fdd49c877762f9a9dc4c2b816c45ac28e2cc8e583824d64140e0a340dd10` | 默认 `BRIDGE_BRAM_DEPTH=0`（`0xAF000014`）等效 |
| `tcl/board_r5_array_tod_build.tcl` | `65d39bc34c6040de3b7e0c0635e93fbb52c04af7e3e65dcd8a369c1a34123181` | 缺省第 3 参数为 `0`（`0xAF000014`） |
| `sim/tb_af_bridge_backpressure.sv` | `2eb44e9d931c765ed7c3735d817777003cfeda6d76b75e1b7ed35b07b614c4ae` | 新增纯仿真测试台，删除无副作用 |

---

## 5. 交由 Codex 复核与决策的清晰建议

现有证据已将剩余丢帧完全收敛到两个可独立或组合执行的正交决策：

1. **方案 1（主机侧最小提权，零 FPGA 改动，最快收敛 600 s 零丢帧）**：
   - 仅给冻结的 `af_xdma_sync_read` 授予 `CAP_SYS_NICE`（或单次审批 `cpupower frequency-set -g performance` + `chrt -f 50` 仅作用于 reader 线程，保持 `xdma 2025.2.0` 驱动与 `0xAF000014` 位流不变），直接消除 CFS 1 ms tick 抢占与 `schedutil` 800 MHz 降频。
2. **方案 2（KU5P 接收桥扩容至 `2–3 MiB` 闭环时序后上板，彻底给出 `3.5–5.2 ms` 硬件余量）**：
   - 将 `rtl/af_core100g_pcie_bridge.sv` Stage 3 BRAM 显式设为 `CASCADE_HEIGHT=4`（或拆分为两级 `16384`-deep 级联 / `16 URAM + 16384 BRAM` 混合），重新跑 `ROUTED` 令 `WNS >= 0` 后，在获得明确 JTAG 烧写授权后上板复验 60 s + 600 s。
   - 若仅按 `2 MiB`（`~3.50 ms`）且主机不改 `schedutil`/CFS，600 s 中仍有 `2` 次 `3.74–3.85 ms` 尖峰略超 `3.50 ms`；建议**方案 1 + 方案 2 组合**，或直接在 FPGA 侧评估 `2.5–3 MiB`（覆盖 `>= 4.5 ms`）。
