# 8T8R 60 秒短测候选独立复验

2026-12-16 20:02 北京时间，81 共享工作区，`codex/linux-migration-20261209` / `2849cad1e55f9d9ac8f49899d2d88271a35a7eb2`。按 [Gemini 离线交接清单](a-recovery-8t8r-60s-preflight-checklist-20261216.zh-CN.md) 核对。证据范围为离线，60 秒短测 `BLOCKED`。

## 已复核

- 主机入口 `233ae7fb…`、控制 `107aa40e…`、监督器 `d6e991d1…`、项目测试 `faaa9a9c…` 和 KU5P 解析校验器 `ac2ffc1b…` 的实际 SHA-256 均与交接相符。独立同源重编 reader 与 verifier 的哈希也匹配。
- 项目多路回归 62/62、Node 35/35，D0 DMA、stop、guard 19/19 通过。只读预检 `PREFLIGHT_ONLY / HOST_IDLE`、XDMA 引用数 0。
- 同一正式入口、真实监督器、真实生成 Tcl 和受控离线传输中，独立正例无损 400、可证尾流 32、零尾流但缺停前计数均通过。缺边界 32、无法定位 500、错 epoch 69 对 epoch 70、停前 TX 已超过窗口的 500 均正确拒收。停前读抛错和超时的用例仍执行停流且读回 DAC 0，数据保持 FAIL。
- 用文件锁模拟共享 JTAG，最后一次监控确实占用通道。实际停机先回收后取得该通道，读回 CTRL idle、DAC 0，锁碰撞数为零。这条链保护了停机，运行本身仍把主动取消的监控读记为 `monitor_abort:…rc=-15`。如需把它当正常收尾，须只抑制可证明由正常停机主动取消的那一条，真实监控故障仍拒收。

## 本轮实证及签核缺项

1. **发送运行位用错。** 停前控制字 `0x0046ff81` 的 TX 位 `CTRL[3]` 为零，DAC 播放位 `CTRL[0]` 仍为一。当前 `scripts/af_sync_multich.py:1369` 用位 0 判 `pre_stop_running=True`，把 32 帧错误记为已验证尾流，最终 `PASS`。应按 RTL 寄存器契约检查 TX 位及预期的活动控制掩码，用相同 epoch 的 TX-disabled 反例守住。已证实代次错配拒收。
2. **停流与 DAC 写入仍会被单点错误同时截断。** 真实生成 Tcl 的第一条 CTRL 停流写入报错时，后续 DAC 归零写入完全没执行。独立模拟允许 DAC 寄存器写操作，结果仍停在 `CTRL=0x0046ff89`、`DAC_CTRL=0xff`。锁已写，但物理输出未得到独立关闭尝试。两次安全动作应分别尝试、读回、留证。任一未经确认仍保持锁定。
3. **源停后的接收排空尚未独立证实。** 更新后的门禁确实要求 KU5P 最终快照守恒且残余为 0。实际正常流程仍等 reader/verifier 退出才停源。主机完整窗口、退出与单次守恒快照无法证明接收端在停源后排空。要么确定源在共同采样边界停发并维持接收至排空，要么用现有硬件可观测量证明源端和桥均已静止并对账。保留科学窗结束后源仍在发包的反例，分别核对末样本、源停确认与排空终态。
4. **构建与现场条件。** `-04` 的 35 项冻结输入与清单、当前工作树匹配。清单 `c951ca9a…`，综合 DCP `55d3fb6f…`，布局 DCP `a7f38d64ba6f5329f7af53421fedb35fb82d53e10605c6aa0476621c14e6bc5d`。19:43:09 布局完成，19:46:59 进入 Stage 3，20:02 仍在运行，暂无最终 DCP、布线、时序、DRC、CDC 或位流。布局报告 WNS −0.354 ns、WHS −0.917 ns 只作中间读数。现有构建继续运行。 `agent-brief --before CH8` 返回 3，列出 CH2–CH7。已批准的历史跳步在清单中有记录，旧路径数据未达标的条目仍列真实状态。现场路径与授权待按当前候选确认。

## 复现

在 `/home/dingjl/apertureforge/build/cx-8t8r-short-gate-independent-20261216-R06J4V` 保留冻结的主机入口、独立 Tcl/锁与数据模拟、编译产物、`independent_results.json` 和 `SHA256SUMS`。将脚本和冻结输入复制到新外部目录后，以 `python3 -B independent.py` 复跑。多路与 Node 原始日志在 `cx-8t8r-short-gate-regression-20261216-pppwWY`，D0 目录索引在 `cx-8t8r-short-gate-d0-20261216-VVJKqG`。工作树既有 `scripts/af_sync_multich.py:717` 行尾空白，审阅未改产品代码。

本轮没有上板、烧写、重启、停止其他构建或提交推送。
