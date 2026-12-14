# A 恢复 STOP 故障注入与安全停机报告（2026-12-14）

- 验证层级：`SIM / OFFLINE`（`AF_TEST_MOCK_AIO` FIFO 异步 I/O 模拟器 + `scripts/af_xdma_read.c`）
- 结论：`PASS`（`5/5`）
- 覆盖机制：`SIGTERM/SIGINT` 信号处理、200 ms `io_getevents` 有界轮询、5.0 s 上游断流超时、1.5 s 有界排空、`inflight > 0` 跳过 `sys_io_destroy` 与 `free(slot_buf)` 防止 UAF / `xdma` `D` 态卡死、下游 `SIGPIPE` 检测。

| 用例 | 结果 | 退出码 | stop_reason | inflight_at_exit | io_destroyed | drain_ms / stop_latency_s |
|---|---|---|---|---|---|---|
| `normal_drain` | PASS | 0 | `target_reached` | 0 | 1 | 18.9 |
| `upstream_stall_timeout` | PASS | 1 | `upstream_timeout` | 57 | 0 | 1600.89 |
| `blocked_read_sigterm` | PASS | 1 | `signal` | 64 | 0 | 1.665 |
| `hang_inflight_aio_ownership` | PASS | 1 | `signal` | 64 | 0 | 1.564 |
| `downstream_sigpipe_writer_fail` | PASS | 1 | `writer_failed` | 0 | 1 | 12.25 |
