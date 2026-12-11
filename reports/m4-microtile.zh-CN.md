# M4-01 time/frequency microtile 原型

日期：2026-11-05。代理：opencode。状态：**原型SIM/SYNTH/ROUTED通过；XPM强制映射到8个BRAM36**。

按内存复核实现一个L1/T8微片原型：把一个512bit源字中的4个128bit片段拆分到4个bank，形成8个快照×256源×16B=32KiB的时频微片。

## 1. 实现

- `rtl/af_science_microtile.sv`：4个128bit bank，每bank 512×128bit；按`word*256+source`写，按`snapshot=word*4+bank`读。
- `sim/tb_af_science_microtile.sv`：写入512个源字，读回8×256个128bit片段，逐字比较。
- `tcl/m4_microtile.tcl`：2025.1仿真/OOC综合入口。
- `constraints/m4_microtile_ooc.xdc`：8ns。

外部构建：`D:/work/build/apertureforge-fpga/oc-m4-microtile-20261105-03`；snapshot SHA256 `400694c390e1e5430eee8d8f26e54756cf79d27cbc1e66330e3f6ed6e81fbef9`。

## 2. 仿真

| 项 | 结果 |
|---|---:|
| 源字 | 512 |
| 快照 | 8 |
| 读回片段 | 2048 |
| 逻辑字节 | 32768 |
| 结果 | PASS |

全部128bit片段与`source/word/fragment`模式逐字一致；tile metadata检查通过；tile_ready后tile_valid正确清除。

## 3. SYNTH / ROUTED

| 项 | 结果 |
|---|---:|
| SYNTH LUT / FF | 144 / 139 |
| routed LUT / FF | 142 / 139 |
| BRAM36 / URAM / DSP | **8** / 0 / 0 |
| SYNTH 8ns WNS | +6.851ns |
| routed 8ns WNS / WHS | +5.735ns / +0.051ns |
| route errors / DRC checks | 0 / 0 |
| no_clock / 内部未约束 | 0 / 0 |

使用4个`xpm_memory_sdpram`（MEMORY_PRIMITIVE=block）后，4个bank实际映射为8个BRAM36，不再推断LUTRAM。32KiB逻辑微片现在有可审查的BRAM映射；仍不能直接外推到12bin，需按L/快照数重算。

## 4. 边界

- 独立原型，尚未接reader；单缓冲，tile_valid期间reader会停顿，不是ping-pong。
- 没有科学波束/FFT/EPIC、输出FIFO、真实CMAC/GT、板卡、DDR或RFSoC开发。
- 没有post-route网表或SDF。

## 5. 下一步

1. 接reader并加ping-pong，统计有效512bit读比例和槽占有时间。
2. 再补零填/极化产品/积分/输出FIFO，进入L1一束闭环。
3. 按L增加重新计算微片BRAM/URAM预算，不按L1结果线性外推。
