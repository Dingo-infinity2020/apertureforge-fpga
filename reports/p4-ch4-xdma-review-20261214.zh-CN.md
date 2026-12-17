# P4 四路采集卡在 exit_aio · 81 独立复核与恢复决策

2026-12-14 21:54 CST · Codex · 分支 codex/linux-migration-20261209，基线 53c8443，含现存未提交交接。供 Gemini 开工。保留[事故原报告](a-recovery-ch4-incident-20261214.md)和[原模拟停机报告](a-recovery-stop-20261214.md)。以下结论取代其中的驱动身份、根因定论和“必须立即重启”。

## 决策

**现在不重启。暂停 CH4 和后续实板升档，先做离线修复。** 81 仍可 SSH、查证、编译和做离线回归。卡住的是采集进程退出路径。不能把机器还能用理解为该 C2H 通道已可用。

| 复查结果 | 动作 |
|---|---|
| 当前只需离线开发，或修复候选尚未就绪 | 保留现场，不重启，不继续送流“解锁” |
| 原任务自然消失、无同类等待且模块引用恢复空闲基线 | 重新核对版本、绑定和系统日志，不为原事故重启。低风险诊断通过前仍不恢复长测 |
| 确实需要使用同一通道，仍 D / exit_aio 且引用未释放 | 目前没有验证过的在线释放办法。先归档，再经用户确认维护窗口安排一次正常热重启。这个建议依赖现场状态，未证明重启是理论唯一解 |
| 故障复发或等待任务增加 | 立即停试，保存首次故障信息，回到离线分析。禁止自动重启、参数轮试和反复冲击 |

前置维护检查包括其他用户、存储写入、容器及构建、可恢复的网络与易失位流、现场人员和控制台。正常关机也可能等待被阻塞的 I/O，不能承诺热重启一定完成。未授权不要强制重启、断电、强卸模块、unbind/remove、重配 FPGA 或执行总线复位。当前 reset_method 只列 bus。驱动 offline 停引擎和中断，未证明会完成每个挂起的异步请求。反复 kill 无法补齐完成通知。**本文件不新增授权。**

## 每次开工先核对当前启动实例

在 81 只读执行。历史 PID 不作操作目标。双次采样并记时间，确认是否有进展。

~~~bash
date -Is
cat /proc/sys/kernel/random/boot_id
uname -r
ps -C af_xdma_read -o pid,ppid,stat,etime,wchan:28,comm
grep -H . /sys/module/xdma/{version,srcversion,taint,refcnt,parameters/*}
od -An -tx1 /sys/module/xdma/notes/.note.gnu.build-id
readlink -f /sys/class/xdma/xdma0_c2h_0
cat /sys/bus/pci/devices/0000:b1:00.0/{reset_method,aer_dev_*}
node scripts/agent-brief.mjs --before CH4
~~~

21:50–21:54，boot_id `9c0e74b8-b193-4525-9aad-bc836aedeed7`，内核 6.14.0-29-generic。361233 单线程、PPid 1、D / exit_aio，进程已存在约 105 分钟，连续观察未恢复，模块引用 1。进程寿命不等于阻塞时长。C2H0 对应 b1:00.0，端点 AER 三项总数均为零。当前普通账号看不到内核 journal、该进程 stack/fd，调用栈来自 Gemini 转录的用户 dmesg，未独立获得完整原件。未打开设备试探 EBUSY，未读板。历史 T510 安全态 0x000F0080 需按授权复核。

若现场具备权限，在维护前保存本次启动的带单调时间内核日志、挂起任务栈、fd 链接、调度计数、模块信息和两端计数，不把私人日志原件入库。重启后复查 boot_id 变化、旧等待消失、PCIe 枚举、绑定、实际模块、C2H 节点、网络、位流和停止控制。禁止自动恢复上次采集。

## Gemini 判断的复核

**已证实**。P3 三路 600 s 收齐 18,000,000 帧。P4 四路 60 s 收齐 2,400,000 帧，inflight_at_exit=0。四路 600 s 未验收，`ch4_600s.log` 只证实 Python 的接收子进程等待在 645 s 超时，缺该轮 reader stderr、最终统计和连续设备快照。当前程序确实滞留在内核退出时等待 AIO 回收。[Linux 6.14 的 exit_aio](https://github.com/torvalds/linux/blob/v6.14/fs/aio.c#L829-L870) 会等相关上下文释放，即使用例跳过 io_destroy，仍需走[退出清理](https://github.com/torvalds/linux/blob/v6.14/kernel/exit.c)。aio-nr=0 不能证明请求已完成。驱动对流式 C2H 采用独占打开，仍应按不可用处理。显式关 stdout 只能帮助下游看到 EOF。

**驱动身份需改正**。运行实例为外部构建的 Xilinx XDMA Reference Driver 2025.2.0，taint OE，srcversion `E2C680AF6D8BF5E3A2F6ACB`。运行模块 GNU Build ID `e77d456b474cdb569da739dad155fd4c64eff354` 与 81 构建的 xdma.ko 一致。裸 `modinfo xdma` 查到平台驱动 `platform:xdma`、intree=Y、srcversion `D62376BBE38C2E006B7869B`，与运行实例不同。无需把“换回官方驱动”列为首步。poll_mode=0，c2h_timeout=10，enable_st_c2h_credit=0。

**尚未确定第一次停流原因**。按原报告所录，25,901,572 进桥，18,311,696 出桥，7,589,746 丢弃，差 130 帧，符合接收端停止消耗后积压。已知 FEC/FCS 和端点 AER 未见相关错误，优先查主机与桥接，不能排除所有硬件/时序因素。457.8 秒是输出帧数按额定速率折算，不能由单个终点证明连续断流 187 秒。seq_gap=5 是序号不连续事件，不能直接推出五次特定原因的溢出。短测也出现 6.193 ms 的主机取事件间隔且窗口完整，不能等同 FPGA 的 tready 拉低时长。60 s 摘要还记录了收尾后的桥丢弃计数，下一轮要区分科学窗口与停采尾流。

**主机余量很小**。Python 队列峰值 2047/2048，14,580 次未立即拿到空槽。C 侧另有独立环，满时计数并丢弃。值得优化，不能由此断定 Python 引起内核等待，也不能由此证明 CPU 满载。next_slot 等待早期未完成槽确有队头阻塞风险，缺少故障轮逐请求证据。不要乱序输出科学数据。

## Gemini 下一步，按顺序执行

1. **留住第一现场**。把外部 run_ch_level.py 的修订版放到受版本管理的入口，保留原件。启动时将 reader stderr 直接写到新实验文件，独立监督两个子进程，取消第 238–240 行先等 RX 再无界读 stderr 的串行等待。周期保存单调时间、提交/完成/在途数、最老请求年龄、槽号及代次、短读/负返回、队列水位、序号、首错和停机回读。超时也生成 FAIL 摘要。安全停机不得等待 EOF、join 或下一块数据。正常结束先停新提交、按事先定义的有限尾流排空、关闭输出并核实回收；控制异常以现场安全预案为先。不能用追加实板发流试图救回旧进程。
2. **先在离线环境验证退出和校验**。用同一生产编排入口覆盖无数据、单槽迟到、乱序、提交失败、下游不读、监控失联、子进程不退出。监督器必须有界返回失败、留下日志、不启动下一轮。复用 A0 反例，先用合成流或回放比较 C 校验与 Python 参考，测 40k/80k 帧每秒。任何计数缺失、数据缺口、在途未清或线程未退出都不得放行。mock 不能证明真实内核回收。
3. **先准备同步读对照**。新建可切换的单读者同步 read 路径，保持原帧长、16 帧 EOP、对齐和 O_TRUNC 语义，校验短读、errno、顺序、停止时限。该驱动 .read 走 char_sgdma_read → xdma_xfer_submit，区别于 .read_iter 的异步路径。同步读可能有提交空隙，吞吐与异常返回均待验证。不要直接上 600 s，不将 poll_mode、credit、mmap 或调小队深视为已修复。
4. **并行做源码复核**。检查 [cdev_sgdma.c](https://github.com/Xilinx/dma_ip_drivers/blob/a918c5196a09f95756af244a607d543d9dce5bfb/XDMA/linux-kernel/xdma/cdev_sgdma.c) 的 cdev_aio_read 和 [libxdma.c](https://github.com/Xilinx/dma_ip_drivers/blob/a918c5196a09f95756af244a607d543d9dce5bfb/XDMA/linux-kernel/xdma/libxdma.c) 的 xdma_xfer_submit_nowait。81 源码第 574–583 行接收返回值后统一回报已排队，检查第 3824–3997 行每个错误与回调分支是否恰好完成一次。异步入口传入 10 秒参数，但没有同步路径同等的等待超时保证。64 个请求 × 128 KiB 在 4 KiB 页且每页一个描述符的假设下可达 2048 个，与非 credit 配置上限相同。核对实际映射段数、回绕及在途余量。以上均为检查线索，本轮未观察到具体错误分支。
5. **复测和放行分开**。前述准备就绪后按决策表处理占用。获准后单独进行低负载停机诊断，先单路短窗，正常停止、再次打开和受控异常退出均有证据，核实无残留 D 任务、引用恢复、主机可控、停机读回正确。不要在生产机刻意制造不可恢复挂死。满足后才更新 STOP，按[清单](../docs/a-recovery.zh-CN.md)复核 LINK、CH1–3，再做 CH4 60 s 与独立 600 s。每轮重新核实电源规程。任何再次挂起停止，禁止进入 CH5。旧配置有效结果保留，不能代替新接收路径。

## 81 证据索引

- 工作区 `/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01`。核查时 scripts/af_xdma_read.c SHA-256 为 `dfa8f0692d17174e81b4614c1f2fece9395a8e1c1ca9d2cc0de526ff836842cd`。事故现场没有独立的构建绑定记录。
- `/home/dingjl/apertureforge/build/a-recovery-ch-20261214-01/` 下的 run_ch_level.py、ch3_600s_summary.json、ch4_60s_{rx,summary}.json、ch4_600s.log。后者 SHA-256 为 `648acbbc22e50b5ffc8c71ad0929bb45512193225af1a139e8d2972964cc11cd`。
- `/home/dingjl/apertureforge/build/xdma-driver-20261210/dma_ip_drivers/XDMA/linux-kernel/xdma/`，Git a918c5196a09f95756af244a607d543d9dce5bfb，xdma.ko SHA-256 为 `12682947cedbc5e64331f29b8ef4b4cca5be53201c18afe2c0cfabb108eeb6ca`。用 readelf -n 与运行模块 note 比对。
