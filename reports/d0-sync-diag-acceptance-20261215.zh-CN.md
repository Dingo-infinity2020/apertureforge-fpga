# 单路同步诊断独立验收

2026-12-15 11:40 北京时间 · Codex · 81 分支 codex/linux-migration-20261209，基线 53c8443，含未提交代码。

## 放行结论

- OFFLINE PASS。监督器上一轮三个反例已修复，常规单路模拟通过。
- 单路同步实测 BLOCKED。真实现场适配器仍为占位实现，启动控制字和三项独立故障注入均需修正。STOP、LINK 和正式 CH1 保持待验证。
- 主机恢复有一次受控热重启的依据。旧任务持续 D / exit_aio，XDMA 引用 1。若维护本身需要释放通道，可在维护窗口单独处理。若目的是紧接着做同步短测，先完成现场入口和故障反例，再安排窗口。重启后实际加载模块须按 Build ID 核对。BOARD NOT RUN。

## 独立证据

- 在 /home/dingjl/apertureforge/build/cx-sync-review-20261215-LsU2XC 冻结实际使用的源码。其 inputs.json 及五组 Gemini D0 的冻结文件、当前工作树和快照哈希一致。Gemini 单路原始 summary.json 的五个源哈希也与当前文件一致，原目录只提供哈希，本次从独立冻结副本复跑。
- D0 guard 独立复跑 19/19，目录 cx-d0-guard-20261215-113811-a8452636。stop 独立复跑 6/6，目录 cx-d0-stop-20261215-113811-1a1a2982。单路套件从冻结副本运行 14/14，原件位于 cx-sync-review-20261215-LsU2XC/diag/summary.json。
- Gemini 冻结的双实现回放四路、八路各 24/24，DMA 离线矩阵 9+11，通过 D0 的现有结果复核。AIO 三个排空失败反例仍在，aio_release=false。CH1 检查退出 3，缺 STOP、LINK、D0。
- 现场 11:37–11:38 两次只读检查有同一 boot_id 9c0e74b8-b193-4525-9aad-bc836aedeed7，PID 361233 D / exit_aio，引用 1，设备 10ee:9038、C2H 238:36。目前加载 Xilinx XDMA 2025.2.0，Build ID e77d456b474cdb569da739dad155fd4c64eff354。裸 modinfo xdma 查到系统自带同名模块，srcversion 不同。仍有 hw_server、SSH 会话与两个容器。维护前按 CH4 审阅记录核对现场与服务是否可中断。

## 阻塞缺陷与修复验收

1. **现场入口未实现。** scripts/af_sync_diag.py 的 LiveBoardAdapter 在 151–180 行，读基线、启动、停止与回读、监控均抛异常。切换 LIVE_ADAPTER_REVIEWED 开关也没有真实控制实现。补齐真实适配和主机预检，核对设备、固件、时钟、版本、计数基线与实际控制工具时限。在测试中用假外部控制工具驱动该适配器本身，覆盖真实命令构造和返回解析。
2. **启动控制字少目的路由位。** scripts/af_sync_diag.py 第 49 行产生低字 0x0109。rtl/t510_rfdc_r4_engine.sv 第 132 行用 bit 7 选择 KU5P，旧成功直连流程低字为 0x0189。停机低字 0x0080 与旧流程一致。按确认的固件契约和实际 RF0 启用、配表、预热顺序验证启动与停机全字，离线用例断言实际下发的参数。
3. **不合规 READY 仍触发启动。** 监督器在 af_dma_supervisor.py 164、441 行仅匹配模式前缀。af_sync_diag.py 616 行在采集返回后才查 strict_align。独立用假 reader 输出严格标志 0，观察到启动写发生一次。将精确的严格读就绪条件提前到发流门槛。实板入口应在启动前核对已验证的 reader/verifier，文件名规则和事后哈希只能辅助留证。
4. **停机无法确认时可重新发流。** 同一独立模拟用错误 CTRL 回读，首轮 safe_stop_executed=false 但无锁，同一 state_dir 再调用又写了一次启动。证据在 cx-sync-review-20261215-LsU2XC/independent/result.json 与 run0/run1。任何可能已启动且停机未验证的结果，应阻断后续发流。现场状态应绑定板卡和设备而脱离输出目录，互斥应在启动前获得。补异常退出、错误读回、不同输出目录和并发调用的离线用例。
5. **撤销先唤醒后撤权。** af_sync_diag.py 344–349 行先唤醒，再取锁置 _revoked。独立模拟让启动线程在唤醒时先运行，观察到 cancel_enter 之后仍写一次使能，随后走不可确认路径并尝试停机。证据在 cx-sync-review-20261215-LsU2XC/independent/cancel_wakeup.json。先明确撤掉未派发请求的写资格，再唤醒。若已发出或状态未知，留证并锁定。另核查安全停机拿不到写锁仍派发的冲突路径，及启动适配器返回失败却被调用者忽略的分支。

后续优先让现场适配器和上述反例闭环。独立复核后，若届时旧 D 态与引用仍在，在用户确认的维护窗口安排一次正常热重启。使用 doctor --after-boot 对照维护前编号，核对旧等待消失、引用归零、正确驱动、两板固件、时钟、链路、停止态与服务恢复。现场授权确认后再按一条线、1,000 点、10 kHz 的短诊断验证真实关闭、停止回读和显式重开。短测原件与正式 CH1 独立保存。
