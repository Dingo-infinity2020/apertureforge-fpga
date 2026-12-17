# 81 一次热重启与 RF0 同步短测

2026-12-15 · Codex 独立复核。**可安排一次维护窗口。窗口内先恢复，再按检查结果决定是否短测。** 用户当前要求先不重启。本文件记录候选和可执行检查，当前两块板的重启后状态仍待实测。

## 独立证据与已备产物

- 14 项独立探针从实际源码冻结后复跑全过，原件在 /home/dingjl/apertureforge/build/cx-d0-sync-probe-20261215-122338-112139d4。上一版新增五项失败已闭环。正常慢停机先读回再返回，真正超时按失败并锁定。Gemini 的 26 项自测、D0 19 项、6 项停机、双档回放和 DMA 矩阵原件见 [交接报告](../reports/a-recovery-sync-diag-20261215.md)。
- /home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf 保留维护前 boot_id、主机检查、候选源码、实际同步 reader 和 C verifier 的编译产物与 SHA-256。两者以 GCC -Werror 通过构建，reader 未带 AF_TEST_MOCK_SYNC。rf-dac0.bin、rf-dac1.bin 来自原 R4 CH1 的波形算法、频点网格、种子和幅度，每份 64 KiB。它们用于比对与必要时恢复。
- /home/dingjl/apertureforge/build/cx-sync-preflight-20261215-nrZzm1 存放 t510_readonly.tcl、历史 KU5P 读出 helper 的独立副本、ku5p_check.py 与哈希。T510 用假 Tcl 目标测试正确值、活跃 CTRL、错误 DAC 响应。KU5P 解析器以历史 CH1 记录重建好例，并拒绝错过滤、失锁和缺探针。DAC 抽样每个 bank 七个分散字，仅筛查已知波形，完整波形仍以生成物及授权恢复记录为准。两个早期夹具调试目录保留，实际执行使用本段路径。

## 维护窗口操作顺序

1. **重启前保全。** 确认会话和容器可以中断，能用现场控制台恢复。复查当前 boot_id 与旧 D / exit_aio、XDMA 引用。若旧占用自行消失，按已恢复路径复核，省去这次重启。当前 81 仍为原启动、引用 1。核对预先准备的镜像、参考时钟和服务恢复途径。维护窗口获准后做一次正常热重启，保留板卡供电。
2. **先核主机。** 在 81 仓库执行 python3 -B af.py doctor --after-boot，旧编号取维护前实际记录。等旧等待消失、引用归零、模块参数符合原基线且 C2H 字符节点匹配 sysfs。KU5P PCIe 10ee:9038，最近实测枚举为 b1:00.0，Gen3 x8。当前磁盘模块为 /home/dingjl/apertureforge/build/xdma-driver-20261210/dma_ip_drivers/XDMA/linux-kernel/xdma/xdma.ko，vermagic 与当前内核相符，Build ID 为 e77d456b474cdb569da739dad155fd4c64eff354。裸 modinfo xdma 指向内核自带同名模块，使用 doctor 的实际加载标识。若预检未通过，维护人员按已核实的恢复路径处理后再核，保持当前窗口内暂停采集。核管理口、hw_server 3146 和需要恢复的容器。
3. **读两板基线。** 仅在授权读取实板后执行下方读命令。T510 核对序列号、USR_ACCESS 0xAF510005 与 AXI VERSION 0xAF510004，384 MHz、CMAC 就绪、空闲 CTRL，DAC0/1 波形匹配同一已验证单路基线。T510 探针读取 AXI VERSION、控制字、计数、SYSMON 原值和 DAC 抽样。USR_ACCESS 用硬件管理器补核。KU5P 核对 USR_ACCESS 0xAF000014、vio_cmd 0x0618c00、四条 lane 对齐、桥接与过滤计数，PCIe 同时按上一步核。读两次，确认错误计数无异常增长，保留基线差分。原 R4 / R5 位流及 probes 文件存在，详情见 [直连报告](../reports/a-recovery-link-20261214.md)。如波形或配置丢失，按已核实的受控恢复步骤处理，复查后再发流。同窗能否完成取决于枚举和恢复结果。
4. **单路短测。** 预检通过并取得现场执行许可后，由维护者启用本轮已审阅的候选入口，LIVE_ADAPTER_REVIEWED 当前保持 False。使用冻结的同步 reader 与 verifier，RF0、1,000 点、10 kHz、8,032 B；先做 5 秒，预期 50,000 帧。配表与发流使用本轮核准的 epoch。记录完整帧、错帧缺口、计数前后差分与空闲停机字 0x{epoch}0080。运行期间按现行电源规程做现场监护。读取器结束至停流间的尾帧与科学窗口的丢失分开记。驱动引用回到零且无残留 reader 后，显式再开一次短窗检验回收。异常就保留证据和设备锁，暂停后续采集。STOP、LINK 与正式 CH1 另按恢复清单收证。

## 81 上的只读命令

以下仅供获准维护窗口使用。日志使用独立新目录。KU5P helper 的参数固定为 read，Vivado 只关联本地 .ltx、刷新读回。T510 Tcl 目标访问只有 mrd。

~~~bash
p=/home/dingjl/apertureforge/build/cx-sync-preflight-20261215-nrZzm1
a=/home/dingjl/apertureforge/build/cx-sync-maintenance-20261215-5v2qPf
v=/opt/amd/vivado-2025.1/2025.1/Vivado/bin
out=$(mktemp -d /home/dingjl/apertureforge/build/cx-rf0-recovery-XXXXXX)
python3 -B af.py doctor --after-boot "$(cat "$a/pre-boot-id")" > "$out/host.json"
timeout 45s "$v/xsdb" "$p/t510_readonly.tcl" "$a" > "$out/t510.log"
timeout 45s "$v/vivado" -mode batch -nojournal -nolog -source "$p/ku5p_vio_helper.tcl" -tclargs read 0618c00 0 > "$out/ku5p.log"
python3 -B "$p/ku5p_check.py" "$out/ku5p.log" > "$out/ku5p.json"
~~~

命令按步核查退出结果。T510 与 KU5P 真正回读要留到授权窗口，离线夹具结果记录为 BOARD NOT RUN。
