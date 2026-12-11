# M4 L1/L4 接收结构资源账本

日期：2026-11-05。代理：opencode。状态：**L1/L4接收闭环已实测；科学核未开始**。

按[内存复核](docs/m4-memory-review-20261105.zh-CN.md)的第一个开发切片执行：保持T8、5槽、256源和现有512bit raw-ring，分别用L=1、L=4重跑非停顿入口、真实ring、20µs停顿、SYNTH和ROUTED。

## 1. 配置

| 项 | L1 | L4 |
|---|---:|---:|
| nf（频率bin） | 1 | 4 |
| T（t_log2=3） | 8 | 8 |
| slots | 5 | 5 |
| words/packet | 2 | 8 |
| descriptor depth | 256 | 256 |
| blocks | 16 | 16 |
| processing clock | 125MHz | 125MHz |

外部构建：

- L1：`D:/work/build/apertureforge-fpga/oc-m4-l1-20261105-01`
- L4：`D:/work/build/apertureforge-fpga/oc-m4-l4-20261105-01`
- 两者源快照SHA256：`9ab3beb1beccdb738093991df05b8cf1d2ca2eaf552914eed09c3b9fd6cd570d`。

## 2. SIM

| 项 | L1 | L4 |
|---|---:|---:|
| 包数 | 4096 | 4096 |
| 读回字 | 8192 | 32768 |
| end-to-end周期 | 209826 | 213328 |
| 入口峰值字 | 871 | 1854 |
| 20µs停顿 | 2500周期/1窗 | 2500周期/1窗 |
| 结果 | PASS | PASS |

两者都通过真实非停顿入口、XPM CDC、真实ring、逐字读回和停顿检查；未接真实CMAC/GT或科学消费者。

## 3. SYNTH / ROUTED

| 项 | L1 | L4 |
|---|---:|---:|
| SYNTH LUT/FF | 16742 / 13174 | 16735 / 13684 |
| routed LUT/FF | 16359 / 13174 | 16366 / 13684 |
| BRAM36 | 64.5 | 64.5 |
| URAM | **8** | **24** |
| DSP | 8 | 8 |
| routed WNS | +0.104ns | +0.098ns |
| routed WHS | +0.038ns | +0.040ns |
| route errors | 0 | 0 |
| DRC Error/Critical | 0 | 0 |
| no_clock / 内部未约束 | 0 / 0 | 0 / 0 |

结果与内存复核的分析映射一致：L1用8个URAM，释放56个；L4用24个，释放40个。相对L12的64个URAM，这是实际布线结果，不是仅分析。

边界：

- 这是OOC接收pipeline，不是板级或完整CMAC shell。
- 没有post-route网表仿真、SDF或科学核。
- DRC有9条warning，无Error/Critical Warning。
- 125MHz余量仍然较小（WNS约0.1ns），加入科学消费者后必须重新布局布线。
- L1/L4只是接收资源账本，不证明对应科学核可处理。

## 4. 证据

- L1：`reports/{utilization_impl_1,timing_impl_1,route_status,drc,cdc,bus_skew}.rpt`，`vectors/pipeline_pass.txt`。
- L4：同上。
- 机器摘要：[reports/m4-l1-l4-memory.json](m4-l1-l4-memory.json)。

## 5. 下一步

按内存复核继续：

1. 把`af_science_reader`接到真实`af_receive_pipeline`的descriptor/read/data/done边界。
2. 增加time/frequency microtile、全512bit独立scoreboard、有效读比例和槽占有时间账本。
3. 然后做L1、全1024天线、双极化、一束、真实core/ring+reader+有限输出的低L闭环。
4. 上述完成前不启动12bin多束或EPIC/FFTT全链。
