# Codex M4接续：双缓冲与L1一束科学路径

2026-11-06，Vivado 2025.1，`xcku5p-ffvb676-1-i`。分支`codex/m4-science-closure-20261106`，基线`e4e40a7`。用户已批准继续M4路线；opencode的未提交成果原样保留。不提交/推送、不上板。

## 已完成的新功能与SIM证据

外部根目录`D:/work/build/apertureforge-fpga/`，每轮新cx目录和冻结源码。只读重收机器摘要：`node scripts/m4-cx-science-evidence.mjs`，见[JSON](m4-cx-science-progress.json)。

| 构建 | 范围 | 实际结果 |
|---|---|---|
| `cx-m4-tile-stream-20261106-01` | 两份32KiB微片、完整block所有权、缺源读零、输出停顿与flush | 独立SIM PASS：10个完整块的两阶段测试，包含满/交替/稀疏/全缺失mask、双份同时占有、生产者反压；flush后不输出旧数据 |
| `cx-m4-pipeline-tile-20261106-01` | 非停顿真实接收pipeline＋reader＋双微片 | 4096包/8192完整512bit读、32768个128bit片段逐项PASS，20µs实际下游停顿；无CMAC/GT |
| `cx-m4-beam-l1-20261106-03` | 完整1024物理天线、双极化、一束任意I/Q16运行时权重 | 24帧精确BigInt参考PASS，含−128/−32768最坏累加、缺源/全缺失、输出反压、并行加载inactive权重并持有commit至T8块边界、flush重新配置 |
| `cx-m4-pipeline-beam-20261106-04` | 真接收pipeline＋reader＋双微片＋完整波束＋16项输出FIFO | 4096包/8192读/32768片段/128组双极化复电压PASS，215853端到端周期，FIFO入口峰值871、ring峰值256源、20µs下游停顿 |
| `cx-m4-science-faults-20261106-01` | 实际同一consumer wrapper＋真实接收pipeline | 16组精确波束PASS；故意缺一源、坏尾再少一源、重复包、全缺失deadline输出零；旧科学输出及微片未排空时切换epoch/config并重新加载权重，generation不串代；有限队列停读20µs后正确恢复 |

上面均为RTL功能仿真，不当作CMAC串行或布局布线PASS。所有源号、样本、极化与权重均运行时可变，四路36bit整数输出不靠常量裁剪。36bit和保留全部复乘/累加精度，尚未做对外产品的舍入/饱和及数值单位封装。

## 实现与正在运行的任务

双微片01独立ROUTED：809 LUT、1323 FF、16 BRAM36、0 URAM/DSP；125MHz WNS +3.913ns/WHS +0.044ns、内部no_clock/未约束0、DRC checks0。原单微片是8 BRAM36，此处是实际双份64KiB逻辑数据，不混同两者。

标准硬件候选`cx-m4-cmac-beam-20261106-02`：真实1 CMAC/4GT/1common＋完整上述science consumer，FAST_SIM_MODE=0，L1/T8/5槽。SIM专用候选`cx-m4-cmac-beam-fast-20261106-02/serial_beam_verification`：FAST_SIM_MODE=1缩短对齐时间，真实串行peer，目标4096包/8192读/128组独立BigInt波束输出。两者的终态以机器摘要和原始run状态为准，未收齐不得称完成。

## 问题与保留的失败证据

- 波束01推导系数RAM时出现ram_style block不适用告警；新02改用显式XPM SDPRAM，03只增强TB的并行更新/中途commit测试，RTL与02一致。
- pipeline-beam01为生成TB wire初始化语法错误；02/03定位`paused`在实例端口表达式内先用后声明，隐式net为z，导致有限输出队列不排空。04前移声明并启用default_nettype none后通过；不是硬件算力或RAM边界。
- 首轮CMAC wrapper亦在实例之后才声明内部consumer连线。标准/串行02已把声明前移并启用default_nettype none。01原始状态不覆盖、不计入当前验收；旧串行若仍live，只有用户允许后才结束。
- 额定完整流水测试中没有出现两个tile同时占有；并发/满时反压由独立压力测试证明，不能把额定运行的overlap_cycles=0写成并发实测非零。

## 下一步与边界

先收集修正版标准CMAC的SYNTH/ROUTED、黑盒/硬核/时钟/CDC/DRC/route/bus-skew，以及真实串行科学联测终态。仍需完整科学路径post-route功能网表、有效读比例/槽占有周期的更细账本、复位中断用例与科学输出元数据/缩放封装。

目前产品只是L1一束双极化的宽位复电压；全Stokes和K8积分已独立实现并通过SIM，尚未接入此CMAC候选，FFTT/EPIC及更大L/多束未开发。M4-01/02及整个M4均不提前整体验收。科学消费者已不同于M3的测试sink，不能继承旧接收WNS，也不能把独立核资源相加作为完整shell结果。

## 追加持续负荷与极化产品证据

- `cx-m4-pipeline-beam-20261106-05`：32768包/65536完整读/262144片段/1024组双极化复电压PASS，128块、16个20µs停顿窗、1649454周期；不含真实CMAC。
- `cx-m4-products-20261106-02`：24帧/3个K8窗，全Stokes与独立BigInt计算一致；36bit极值、零曝光、反压、非连续谱拒绝、flush丢弃半窗PASS。独立SIM，无SYNTH/ROUTED。

## 标准硬件02最终ROUTED

`cx-m4-cmac-beam-20261106-02`：21512 LUT、20753 FF、84.5 BRAM36、8 URAM、44 DSP；125MHz WNS +0.030ns、WHS +0.023ns、WPWS +0.003ns。内部no_clock/未约束0，CDC unsafe/unknown0，route errors0，DRC61项均为Warning（DSP输入/输出流水及无可路由负载），无Error/Critical。OOC外部端口未给板级时序，不代表上板验收；输出为复电压，未包含Stokes积分。时序余量很小，不外推多束或更高频。原始报告与hash见JSON。

## 2026-12-09补查历史串行终态

修正版`cx-m4-cmac-beam-fast-20261106-02/serial_beam_verification`于2026-11-06 14:36:40北京时间自然完成：4096包、8192完整读、128组波束、215886端到端周期、入口峰值870字、20µs停顿，fresh marker PASS。实际生成TB/Tcl的SHA-256与generated_config一致，收集器fresh判定通过。此为Windows历史结果，不是本轮Linux测试；旧01仍不进入保留版本验收，且已自然结束，无需终止。M4整体及功率积分完整组合仍未验收。
