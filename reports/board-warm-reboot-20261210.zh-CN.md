# Ubuntu 81 热重启后核验

2026-12-10，Ubuntu 启动时间 12:00:30 CST，启动标识与重启前不同。SSH 已恢复，管理默认路由仍走 `eno2np1`。Elasticsearch 与 SurrealDB 容器均已恢复运行。

- **PCIe 枚举通过**。KU5P 在 `0000:b1:00.0`，设备 ID `10ee:9038`。sysfs 实读 8.0 GT/s、8 lanes，即 Gen3 ×8。端点暂未绑定 PCIe XDMA 驱动，未测试 H2C/C2H。系统自带 `xdma` 的模块别名为 `platform:xdma`，不能据模块名认定它能绑定此 PCI 端点。
- **板卡固件与参考时钟保留**。将 JTAG 当前 USB 节点的临时 ACL 恢复后，只读复查 `USR_ACCESS=0xaf000010`、`DONE=1`。AF000010 VIO 显示参考时钟 161.133 MHz、CMAC 状态及 RS-FEC 对齐均为 1、PCIe `lnk_up=1`、`axi_rstn=1`、AXI 250.000 MHz。无需重刷或重配时钟。
- **100GbE 主机配置需要恢复**。PCIe 仍可见 SLOT9 网卡的两个 `17:00.*` 功能，但 `mlx5_core` 未加载，两个网口尚未出现。后续先加载内核模块，再按 PCI 地址确认接口名，复设固定 100G、RS-FEC、MTU 9000 和 `10.100.0.1/24`，最后实测主机侧链路和 Echo。

原始核验记录在 Ubuntu `/home/dingjl/apertureforge/build/cx-warm-reboot-20261210-01` 的 `after.txt`、`probe.stdout.txt` 和 `probe-pcie.stdout.txt`。
