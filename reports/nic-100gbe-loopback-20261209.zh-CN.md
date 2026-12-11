# Ubuntu 81 的 100GbE 网卡光纤回环

2026-12-09。SLOT9 的 ConnectX-5 `MCX516A-CCAT` 两个 QSFP28 口经用户接好的光模块和跳线相连。`mlx5_core` 驱动下两口均协商到 100000 Mb/s、全双工，实际 FEC 为 RS。

将两口分别放入临时网络命名空间，设置 MTU 9000 和独立的测试地址，确保流量走物理端口。每个方向发送 5 个 8972 字节 ICMP 请求，设置不分片，均 5/5 成功。TCP 使用 iperf3、4 并行流、每方向约 10 秒、先后运行。下表为接收端净吞吐。

| 方向 | TCP 接收吞吐 | TCP 重传 |
|---|---:|---:|
| `ens9f0np0` → `enp23s0f1np1` | 92.57 Gb/s | 0 |
| `enp23s0f1np1` → `ens9f0np0` | 94.52 Gb/s | 0 |

两口的物理 TX/RX 包数交叉一致，为 13,810,113 和 14,085,234 包。测试前后 CRC、符号错误、可见 FEC 修正位及 PHY 丢弃计数均为 0。命名空间已移除，两口恢复原 MTU、无地址且启用。默认路由仍经 `eno2np1`。

原始数据在 `/home/dingjl/apertureforge/build/cx-nic-loop-20261209-01`，包括 `iperf-lr.json`、`iperf-rl.json`、`physical-before.txt`、`physical-after.txt`、`ping-lr.txt`、`ping-rl.txt` 和 `result.txt`。本次结果覆盖网卡、光模块和跳线回环。KU5P 外部联测时需核对双方 FEC。现有 CMAC 回环候选关闭 RS-FEC，本次网卡实测启用了 RS-FEC。
