# A 恢复 · LINK 同步路径复核报告（2026-12-15）

- **时间**：`2026-12-15 13:05–13:25 CST`
- **结论**：**`PASS`**（保持原位流与固定均衡 `20/0/16` 不变，在 81 热重启并切换至同步读取器 `af_xdma_sync_read` 后完成 KU5P 直连正向实流复核、逐包守恒对账与零误码确认）
- **历史基线引用**：`reports/a-recovery-link-20261214.md`（A1 网卡 `ens9f0np0` 60 秒 `600,001/600,001` 帧、A2 KU5P 严格过滤负向拦截 `34,573 -> 0`、A2 300 秒直连空闲长稳 `330.5 s` 零纠错/零失锁）
- **端点与位流（均未变更）**：
  - T510：`cx-t510-r4-lp-20261214-02/t510_r4.bit`（`USR_ACCESS=0xAF510005`、`AXI VERSION=0xAF510004`、`RFCLK=384.002 MHz`、`CMAC=0x00000007`、固定 GTY TX 均衡 `diff=20, pre=0, post=16`、RS-FEC ON）
  - KU5P：`cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.bit`（`USR_ACCESS=0xAF000014`、`vio_cmd=0x0618c00` 严格地址过滤 ON、RS-FEC ON、PCIe `0000:b1:00.0` `10ee:9038` Gen3 x8）
  - 宿主机：`boot_id=d7f12283-64c7-4f39-865c-cf180a600863`、`xdma 2025.2.0`（Build ID `e77d456b474cdb569da739dad155fd4c64eff354`、`refcnt=0`）

## 同步读取路径 KU5P 直连实流复核证据

1. **Run 4（5 秒 / `epoch=19`，`/home/dingjl/apertureforge/build/cx-rf0-live-reopen-5s-20261215-04`）**：
   - T510 端到端发包 `TX_PKTS = 74,867`（`FIFO_DROPS = 0`）
   - KU5P 采后经 `cx-sync-preflight-20261215-v2/ku5p_check.py` 解析：`udp_rx_ok = 74,867`、`bridge_in = 74,867`、`bridge_out = 50,000`、`fcs_and_udp_errors = 0`、`fec_corr = 0`、`fec_uncorr = 0`、`seq_gap = 0`（100% 逐包守恒，100GbE 链路零丢包零误码）
   - 主机同步校验（`af_xdma_sync_read` + `af_a0_verify`）：`50,000 / 50,000` 帧、`frames_bad = 0`、`seq_gaps = 0`、`rate_pps = 10,003.07`、`throughput_mb_s = 76.62`
   - 停机回读 `CTRL = 0x00130080`，采后 `HOST_IDLE`、`refcnt = 0`。
2. **Run 5（10 秒 / `epoch=20`，`/home/dingjl/apertureforge/build/cx-rf0-live-integrated-10s-20261215-05`）**：
   - 集成 KU5P 自动排空单次调用：`100,000 / 100,000` 帧（`803,200,000 B`）、`frames_bad = 0`、`seq_gaps = 0`、`drops = 0`，停机回读 `CTRL = 0x00140080`，采后 `HOST_IDLE`、`refcnt = 0`。

## 范围声明

- 本报告仅确认 `LINK` 环节（固定均衡、严格过滤、同步 XDMA 直连贯通）；多路负载从 `CH1` 起逐级实测，探测器状态保持 `DETECTOR NOT VERIFIED`。
