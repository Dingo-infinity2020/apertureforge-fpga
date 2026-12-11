# Ubuntu 81 本地桌面登录后黑屏

2026-12-10，用户报告物理屏幕显示 GDM 登录界面，输入密码后变黑，仅有可移动光标。SSH 可用，排查在原会话运行时完成。

| 检查 | 结果 |
|---|---|
| 本地会话 | `dingjl` 的 `gdm-password` 会话活跃，X11、`tty2`、未锁定。Xorg 和 GNOME Shell 进程存在，Shell 的 D-Bus Ping 返回成功。 |
| 显示输出 | ASPEED AST2600，内核使用 `ast`。`VGA-1` 已连接并运行 1920×1080@60，DPMS 显示显示器开启。 |
| 桌面渲染 | Xorg 未加载独立 `ast` 用户空间模块，使用 `modesetting` 并回退至软件 GL。部分桌面组件报 DRI3/EGL 警告。GNOME Shell 当前版本 46.0，Mutter `46.2-1ubuntu0.24.04.10`。 |
| 会话选择 | `/etc/gdm3/custom.conf` 显式 `WaylandEnable=false`。当前排查针对 X11。 |
| 主机 | 根分区可用约 478 GiB，KU5P 的 `10ee:9038` 仍在 `b1:00.0`。 |

目前更像 GNOME/X11 会话启动后未正常重绘。Ubuntu 已有相似的 X11 黑屏问题，当前日志不足以确认同一触发条件，也不足以认定 ASPEED 驱动故障。先在物理键盘按 `Ctrl+Alt+F3` 到文本控制台，再用 `Ctrl+Alt+F2` 切回已确认的 `tty2`，观察桌面是否重绘。如果仅首登触发，可在下一次登录时输入密码后暂时不动鼠标，对照是否复现。[Ubuntu 缺陷 2089709 的复现与分析](https://www.mail-archive.com/ubuntu-bugs@lists.ubuntu.com/msg6325912.html)

本轮未重启 GDM 或服务器，未修改图形配置、软件包、网卡或 FPGA。若仍黑屏，保留当前状态，下轮优先比较 VT 切换前后及第二次登录的会话日志，再决定是重新启动单个图形会话还是排查 Mutter 软件渲染。
