"""Standalone reader double for D0. Only synthetic stdout, no input device."""
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, os.environ["D0_SOURCE"])
from tools.d0.vectors import generate

case = os.environ["D0_CASE"]
if case == "broken_json" and "--out" in sys.argv:
    target = Path(sys.argv[sys.argv.index("--out") + 1])
    sys.stdin.buffer.read()
    with target.open("xb") as out:
        out.write(b'{"status":')
    sys.exit(1)

if case == "reader_dead":
    print("ERROR: synthetic init failure", file=sys.stderr, flush=True)
    sys.exit(2)
time.sleep(.12)
if case != "reader_silent":
    print("READY mode=sync read_sz=131072 strict_align=1", file=sys.stderr, flush=True)
if case == "reader_silent":
    print("D0 silent reader", file=sys.stderr, flush=True)
    time.sleep(1.5)
    sys.exit(1)

base = Path(os.environ["D0_DIR"])
limit = time.monotonic() + 2
while not (base / "started").exists():
    if time.monotonic() > limit:
        sys.exit(4)
    time.sleep(.005)
time.sleep(.15)
data = b"".join(generate("valid_wrap", 4))
sys.stdout.buffer.write(data)
sys.stdout.buffer.flush()
print("STATS mode=sync t_start=10.0 t_end=10.0016 good=64 reads=4 submitted=4 completed=4 "
      "bad_len=0 short_reads=0 neg_reads=0 seq_gaps=0 overruns=0 ring_hwm=32 min_b=128512 "
      "max_b=128512 avg_b=128512.0 max_gap_ms=0.4 bytes_written=514048 reached_end=1 "
      "writer_failed=0 timed_out=0 read_err=0 last_errno=0 signaled=0 sig=0 inflight_at_exit=0 "
      "stop_reason=target_reached first_err=none", file=sys.stderr, flush=True)
