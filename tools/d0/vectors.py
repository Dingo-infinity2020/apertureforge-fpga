"""Independent v1.2 test vectors. Output on stdout, diagnostics on stderr."""
import os
import signal
import struct
import sys
import time

CASES = ("valid_wrap", "foreign_board", "lost", "duplicate", "epoch", "offset", "sequence",
         "time_jump", "zero", "frozen", "truncated", "format")
STEPS = 16
EPOCH = 15


def generate(case, channels):
    if case not in CASES or channels not in (2, 4, 8):
        raise ValueError("unknown test")
    for tick in range(STEPS):
        for rf in range(channels):
            idx = tick * channels + rf
            hit = tick == 3 and rf == 1
            if case == "lost" and hit:
                continue
            chan = 0 if case == "duplicate" and hit else rf
            header = struct.pack(
                "<HHIQHHHHHHI", int(case == "foreign_board"), 0x0403,
                (idx - 4 + int(case == "sequence" and hit)) & 0xffffffff,
                tick + int(case == "time_jump" and tick >= 4),
                EPOCH + int(case == "epoch" and hit),
                1000 * chan + int(case == "offset" and hit), 1000, 1,
                0 if case == "format" and hit else 2, chan, 0)
            value = 0 if case == "zero" and hit else (tick + 1 - int(case == "frozen" and hit))
            payload = struct.pack("<ii", value, -value) * 1000
            frame = header + payload
            if case == "truncated" and idx == channels * STEPS - 1:
                frame = frame[:-17]
            yield frame


if __name__ == "__main__":
    case = sys.argv[1]
    print("reader started", case, file=sys.stderr, flush=True)
    if case == "stall":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(30)
    elif case == "crash":
        sys.exit(7)
    else:
        data = b"".join(generate(case, int(sys.argv[2])))
        for pos in range(0, len(data), 13931):
            block = data[pos:pos + 13931]
            while block:
                block = block[os.write(1, block):]
