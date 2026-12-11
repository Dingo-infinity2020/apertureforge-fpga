# 迁移至 Ubuntu 81：运行和交接

2026-12-09。服务器 `dingjl@10.204.14.125`，Vivado **2025.1 Build 6140274**；Node.js 22.17.1、64逻辑CPU、251GiB内存。仅软件仿真和器件级综合/布局布线，不操作已安装板卡、JTAG、DDR、PCIe或驱动。

## 工作目录

| 用途 | 路径 |
|---|---|
| 当前Linux源码 | `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01` |
| 独立构建根目录 | `/home/dingjl/apertureforge/build` |
| 首轮传输及逐文件hash | `/home/dingjl/apertureforge/transfers/cx-linux-migration-20261209-01` |
| 分支 | `codex/linux-migration-20261209`，基线`e4e40a7`，含未提交成果 |

传输Git历史bundle及当前工作树，不仅仅clone GitHub旧提交。首轮232个源码/文档/紧凑证据文件原始字节SHA-256全部一致；后续迁移脚本及更新文件另行同步并核对。Linux工作区文本统一为LF（Git本地core.autocrlf=input），避免Windows行尾制造整仓差异；实验冻结源仍按归一化hash核对。没有拷贝许可证、厂商资料、Windows生成IP/DCP、日志或波形。原始Windows实验仍在Windows外部构建目录，历史紧凑报告中的Windows路径保留历史含义。

本地和远端均不commit/push/PR。当前写者Codex；opencode接手前先读AGENTS最新交接，同一工作包不能同时修改。此次通过SSH运行独立batch Vivado，不配置或接管其他代理MCP。

## 适配内容

- M4准备脚本和后台仿真runner支持`AF_BUILD_ROOT`。Windows默认仍是`D:/work/build/apertureforge-fpga`；Linux默认`$HOME/apertureforge/build`。只允许新的、根目录直属的`cx-`构建，补充串行验证另受同一父构建限制。
- 仿真runner在Windows用`cmd.exe`执行Vivado生成的BAT，在Linux用`/bin/bash`执行原生SH；不修改厂商模型，不终止长作业，也不设置强制超时。
- M4和串行Tcl允许未定义`XILINXD_LICENSE_FILE`，采用服务器自身的默认许可搜索；没有把Windows许可证迁往服务器。许可是否适用由实际新任务验证，不由版本号推断。
- Linux入口`scripts/run-linux-migration.mjs`冻结专用driver，再后台运行独立Vivado 2025.1；任务状态、stdout、日志、IP、DCP都在外部新构建中。

## 复现和查看状态

以下命令在远端源码目录执行。构建名是示例，已经使用的目录不可重用。

```bash
node --test 'tests/*.test.mjs'
node scripts/run-linux-migration.mjs --start beam /home/dingjl/apertureforge/build/cx-linux-beam-YYYYMMDD-NEW
node scripts/run-linux-migration.mjs --start pipeline /home/dingjl/apertureforge/build/cx-linux-pipeline-YYYYMMDD-NEW
node scripts/run-linux-migration.mjs --start products /home/dingjl/apertureforge/build/cx-linux-products-YYYYMMDD-NEW
node scripts/run-linux-migration.mjs --start faults /home/dingjl/apertureforge/build/cx-linux-faults-YYYYMMDD-NEW
node scripts/run-linux-migration.mjs --start cmac /home/dingjl/apertureforge/build/cx-linux-cmac-YYYYMMDD-NEW
node scripts/run-linux-migration.mjs --start serial /home/dingjl/apertureforge/build/cx-linux-serial-YYYYMMDD-NEW
```

`migration_job_status.json`跟踪父作业；SIM的`job_status.json`、独立fresh PASS marker和原始日志必须同时核对。串行SIM在`serial_beam_verification/`下。CMAC硬件用FAST_SIM_MODE=0；单独串行候选用FAST_SIM_MODE=1，是真CMAC/GT，不是替代数据模型。

首轮固定构建号`20261209-01`的只读证据采集：

```bash
node scripts/linux-migration-evidence.mjs
```

它不启动工具，仅更新紧凑JSON。当前结果见[迁移机器证据](../reports/linux-migration-20261209.json)。SIM、SYNTH、ROUTED分开判定；28项参考测试通过不代表CMAC或布线通过。

## 验收边界

迁移先证明同一份RTL在Linux上重建和运行。原有M4科学功能边界不变：L1、完整1024天线双极化一束、宽位复电压；Stokes/积分独立核，尚未接入完整CMAC组合。器件级OOC的外部端口未给板级时序；无板级、DDR、SDF或RFSoC开发结论。扩大L、波束数和FFTT/EPIC应在迁移结果核对后继续。
