# Ubuntu 81迁移验证

日期：2026-12-09。服务器`dingjl@10.204.14.125`，Vivado 2025.1 Build6140274，器件`xcku5p-ffvb676-1-i`。基线`e4e40a7`加原有未提交M4成果；分支`codex/linux-migration-20261209`。没有commit/push、上板或操作JTAG/DDR/PCIe/驱动。

## 已完成

- Git历史与工作树已迁入`/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`。首轮232文件原始字节SHA-256一致，包含未提交文件，不只包含GitHub基线；Linux源码随后将CRLF规范为LF，冻结实验仍保留自己的源和hash。后续增量另记录传输manifest。
- 改为可配置构建根目录，仿真后台runner兼容BAT/SH，Tcl不再要求Windows的许可证环境变量。未复制任何许可证或Windows IP/DCP。
- Linux的28项Node参考测试全部通过。

## 本轮实际仿真

外部构建根目录`/home/dingjl/apertureforge/build`。每轮均新目录、新IP/仿真产物、新marker。详见[机器证据](linux-migration-20261209.json)。

| 构建 | 结果与范围 |
|---|---|
| `cx-linux-beam-20261209-01` | SIM PASS：1024天线双极化一束24帧；运行时权重、极值、缺源、边界commit、反压、flush |
| `cx-linux-pipeline-20261209-01` | SIM PASS：32768包、65536完整读、262144片段、1024组波束、128块、16个20µs停顿窗；1649454周期，入口峰值871字；周期及峰值与Windows长测一致 |
| `cx-linux-products-20261209-01` | SIM PASS：24帧全Stokes与3个K8积分窗，含36bit极值、零曝光、反压、不连续拒绝及半窗flush；独立核 |
| `cx-linux-faults-20261209-01` | SIM PASS：16组精确波束；坏尾、重复、缺2源、全缺失、配置切换、20µs停顿 |
| `cx-linux-cmac-20261209-01` | 标准FAST_SIM_MODE=0真实CMAC科学组合；IP与完整组合综合后继续ROUTED，终态见JSON及追加记录 |
| `cx-linux-serial-20261209-01/serial_beam_verification` | FAST_SIM_MODE=1 真实CMAC/GT串行peer，SIM PASS。4096包、8192读字、128帧波束，215886周期，入口峰值870字，1次2500周期停顿。终态与新鲜marker均经机器摘要核验。 |

## 需要继续跟踪

完整串行任务已于 13:23 CST 自然结束，原日志与marker保留在新的外部目录。范围为一束复电压，Stokes 串行、网表及 SDF 未在此任务执行。

M4整体仍未验收。功率与积分仅独立仿真，未接入完整CMAC；有效读比例/槽占有周期细账、科学路径网表和输出合同等原有缺项保留。读入口及复现命令见[Linux迁移文档](../docs/linux-migration-20261209.zh-CN.md)。

## 继续开发：全Stokes闭环与reader测量

- 复电压CMAC标准候选终态：21464 LUT/20753 FF/84.5 BRAM36/8 URAM/44 DSP，125MHz ROUTED WNS+0.047/WHS+0.019/WPWS+0.003ns；CDC unsafe/unknown0、无内部无时钟/未约束、routing error0，无严重DRC。新Stokes候选另算。
- `cx-linux-stokes-20261209-01`及`cx-linux-metrics-20261209-01`真实接收科学流水线SIM PASS：32768包/65536完整读/1024电场帧/128个K8全Stokes窗；1649455周期，入口峰值871字、16次20µs停顿。无真实CMAC/GT；新Stokes完整硬件在cx-linux-cmac_stokes-20261209-01重建。
- `cx-linux-output-20261209-01`队列4项实际堵满，反压上游、592bit输出稳定、flush丢弃旧队列、重新接入generation10：88个保留电场帧/11窗PASS，另24帧被测试故意flush。
- reader每块512字/518忙周期，0.988417字/忙周期（SIM条件测量）。descriptor handshake至done固定518周期=4.144µs；首次成功payload预留至done固定4860周期=38.880µs。128块reader总忙66304周期，sample反压0。后者不等于元数据槽从预分配起的寿命，也不代表更大L/缺源deadline/更长停顿的上限。
- 详细接口与限制见docs/m4-stokes-output.zh-CN.md；整个M4、Stokes完整CMAC串行/网表、外部输出、科学归一化尚未验收。

新Stokes完整标准候选已SYNTH：24234 LUT/23980 FF/84.5 BRAM36/8 URAM/76 DSP，强校验零黑盒、1CMAC4GT1common；impl_1正在运行。这是实际综合资源，不是ROUTED时序通过，也不等于该shell完整串行SIM通过。
