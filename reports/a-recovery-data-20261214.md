# A 恢复清单 · DATA 验收误判修复与回归证据

- 时间 (UTC): `2026-12-14T09:39:42Z`
- 结论: `PASS`（10/10）
- 变更范围: `scripts/host_r5_pcie_tod_rx.py`（修复 `--self-test`、`--stdin` 流式接入 `ArrayTodStreamVerifier`、严格 `evaluate_run_summary_strict` 禁止缺项默认零与少帧放行）、`scripts/test_a_recovery_data.py`。
- 历史原件保留: `/home/dingjl/apertureforge/build/t510-power-trial-20261214-01/p3_p4_resume_summary.json` 未修改。

| 用例 | 输入摘要 | 预期 | 实得 | 退出码 | 首错/原因 | 回归结果 |
| --- | --- | --- | --- | --- | --- | --- |
| `hist_reject:p3_72w_3ch_600s` | old_result=PASS, rx_frames=17993763, expected=18000000, timed_out=0 | FAIL | FAIL | `1` | `frame_count_mismatch(got=17993763,expected=18000000,delta=-6237); missing_seq_gaps_and_per_beat_verifier; hw_counters_unreadable_or_missing` | `OK` |
| `hist_reject:p4_72w_4ch_300s` | old_result=PASS, rx_frames=11878122, expected=12000000, timed_out=0 | FAIL | FAIL | `1` | `frame_count_mismatch(got=11878122,expected=12000000,delta=-121878); missing_seq_gaps_and_per_beat_verifier; hw_counters_unreadable_or_missing` | `OK` |
| `hist_reject:p4_72w_5ch_300s` | old_result=FAIL, rx_frames=2723261, expected=15000000, timed_out=1 | FAIL | FAIL | `1` | `reached_end=0; timed_out=1; frame_count_mismatch(got=2723261,expected=15000000,delta=-12276739)` | `OK` |
| `cli_valid_1ch_seq_wrap_paced_10kpps` | 1ch x 10000 steps = 10,000 frames @ 10,000 pps, seq_start=0xFFFFFFEC | PASS (rc=0) | PASS (rc=0) | `0` | `` | `OK` |
| `cli_throttled_rate_5kpps` | 1ch x 10000 steps = 10,000 frames throttled to 5,000 pps | FAIL (rc=1) | FAIL (rc=1) | `1` | `rate_out_of_tol(got=5007.3,expected=10000.0,tol=5.0%)` | `OK` |
| `cli_short_frames_392_of_400` | 8ch x 49 steps = 392 frames when 400 expected | FAIL (rc=1) | FAIL (rc=1) | `1` | `early_eof(got=392,expected=400); rate_out_of_tol(got=42163.3,expected=80000.0,tol=5.0%)` | `OK` |
| `cli_dup_rf0_missing_rf1_same_total` | 400 frames total, step=10 has RF0 twice and RF1 missing | FAIL (rc=1) | FAIL (rc=1) | `1` | `rate_out_of_tol(got=49989.7,expected=80000.0,tol=5.0%); timestamp_frozen_errors=1; timestamp_jump_errors=1` | `OK` |
| `cli_channel_skewed_by_1_step` | 400 frames total, RF7 sample_idx skewed +1 | FAIL (rc=1) | FAIL (rc=1) | `1` | `rate_out_of_tol(got=54385.0,expected=80000.0,tol=5.0%); incomplete_timestamps=2(missing_rf_total=8)` | `OK` |
| `cli_truncated_trailing_frame` | 400 valid frames + 4016 B truncated frame | FAIL (rc=1) | FAIL (rc=1) | `1` | `trailing_truncated_bytes=4016; early_eof(got=400,expected=401); rate_out_of_tol(got=42525.3,expected=80000.0,tol=5.0%)` | `OK` |
| `cli_missing_hw_counters_unverified` | 400 valid frames, --require-hw-counters with no hw_counters JSON | UNVERIFIED (rc=1) | UNVERIFIED (rc=1) | `1` | `hw_counters_missing` | `OK` |
