"""Substitute XSDB for the independent field probe. Only modifies run-local files."""
import json
import os
from pathlib import Path
import re
import sys
import time

work = Path(os.environ["AF_PROBE_WORK"])
fault = os.environ["AF_PROBE_FIELD_CASE"]
code = Path(sys.argv[1]).read_text()
control = work / "simulated_ctrl"
ledger = work / "xsdb.jsonl"
base = 0x80080000


def record(event, **fields):
    with ledger.open("a") as out:
        out.write(json.dumps({"event": event, "pid": os.getpid(), **fields}) + "\n")


record("begin", tcl=code)
word = int(control.read_text(), 16)
for line in code.splitlines():
    match = re.fullmatch(r"\s*mwr\s+(0x[\da-fA-F]+)\s+(0x[\da-fA-F]+)\s*", line)
    if not match:
        continue
    address, value = map(lambda token: int(token, 16), match.groups())
    if address == base:
        is_stop = (value & 0xffff) == 0x0080 and bool(word & 0x100)
        if is_stop and fault == "stop_slow_ack":
            time.sleep(.65)
        if is_stop and fault == "stop_command_timeout":
            record("stop_wait", ctrl=word)
            time.sleep(60)
        temp = work / "simulated_ctrl.next"
        temp.write_text(f"{value:08x}")
        temp.replace(control)
        word = value
    record("write", addr=address, value=value)
    if address == base and (value & 0xffff) == 0x0189:
        (work / "started").touch()
    if address == base + 0x14 and fault == "prep_partial_table":
        print("probe: table write failed after changing board state", file=sys.stderr)
        sys.exit(7)

if re.search(r"\bmrd\s+0x80080000\s+16\b", code, re.I):
    regs = {0: word, 4: 1, 8: 38400000, 12: 0xAF510004, 32: 1000, 36: 0, 40: 7, 44: 1000}
    for offset in range(0, 64, 4):
        print(f"{base + offset:08X}: {regs.get(offset, 0):08X}")
if "T510_CTRL=" in code:
    print(f"T510_CTRL=0x{word:08x}")
record("finish", ctrl=word)
