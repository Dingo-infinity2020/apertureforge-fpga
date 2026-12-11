# M4 L1 真实接收流水线 + 科学读适配器联测

日期：2026-11-05。代理：opencode。状态：**L1真实core/ring+reader全512bit联测通过；科学核未开始**。

本页对应内存复核的第二类证据：把`af_science_reader`接到真实`af_receive_pipeline`的descriptor/read/data/done边界，用L1、T8、5槽、256源、20µs停顿做逐字检查。

## 1. 实现与修正

连接：

- `af_receive_pipeline`（非停顿入口、XPM CDC、真实ring、核心）直接驱动reader的descriptor/read/data/done。
- reader按source 0..255、word 0..WPP-1顺序读取；block header提供mask/count/sequence/generation；done在样本排空后返回。

联测中发现并修正一处真实问题：

1. `af_science_reader`的`WW`原为`$clog2(WORDS)`，L1下1bit；接收核`read_word`为`$clog2(WPP+1)`=2bit。端口宽度不一致使读地址高位为X，store的`m_valid`被X锁死。改为`$clog2(WORDS+1)`后匹配。
2. parser复位初始化`p_keep/p_last/p_data`的实验在调试中试过，但最终版本已回退；本联测使用未改动的parser，仍通过。

## 2. 仿真结果

外部构建：`D:/work/build/apertureforge-fpga/oc-m4-l1-reader-20261105-03`；snapshot SHA256 `1c16728adb8a966fac7672e448c996aa2d826dae1f29111ed530ccf90f2c1056`。

| 项 | 结果 |
|---|---:|
| 包数 | 4096 |
| 读/样本字 | 8192 |
| block数 | 16 |
| end-to-end周期 | 209682 |
| 入口峰值字 | 871 |
| 峰值驻留源 | 256 |
| 20µs停顿 | 2500周期/1窗 |
| 结果 | PASS |

检查内容：

- reader输出的**完整512bit**与`pipeline_gold.mem`逐字一致，不是只看低32bit。
- source/word/sequence/generation逐样本检查。
- block mask=全1、count=256、sequence/generation检查。
- reader done与pipeline done握手、ring计数守恒、最终resident/pending/active为0。

这一轮是source-major读取；`sample_ready`固定为1。输出反压已在独立reader TB中覆盖，但尚未在本联测中重复。

## 3. 证据

- 原始构建：`project/m4_pipeline_reader.sim/...`、`vectors/m4_pr_pass.txt`。
- 源快照：`source_snapshot.json`。
- 紧凑机器摘要：[reports/m4-l1-reader-integration.json](m4-l1-reader-integration.json)。

## 4. 边界与下一步

未做：

- time/frequency microtile与4快照临时缓冲。
- 缺源零填、天线-极化映射、XX/YY/XY*/YX*、积分、有限输出FIFO。
- 科学波束/FFTT/EPIC核。
- 集成设计的SYNTH/ROUTED、post-route网表、SDF。
- 真实CMAC/GT、板卡、DDR、RFSoC开发。

下一步按内存复核：

1. 在reader后增加time/frequency microtile和全512bit有效读比例/槽占有时间账本。
2. 接零填/极化产品/积分/有限输出FIFO。
3. 然后做L1、全1024天线、双极化、一束的真实闭环。
