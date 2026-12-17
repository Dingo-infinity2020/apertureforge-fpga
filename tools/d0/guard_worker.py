"""One isolated offline supervisor challenge with a simulated start and stop."""
import inspect
import json
import os
from pathlib import Path
import sys
import threading
import time

source = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(source / "scripts"))
from af_dma_supervisor import run_supervised_capture

case = sys.argv[1]
base = Path.cwd()
os.environ.update(D0_DIR=str(base), D0_SOURCE=str(source), D0_CASE=case)
helper = base.parent / "helper"
ready_log = base / (case + "_reader.stderr.log")
release = threading.Event()
begin = time.monotonic()
delayed = case in ("late_start", "cancel_error")
finished = threading.Event()
control = threading.Lock()
revoked = running = False


def event(key, **values):
    with (base / "events").open("a") as f:
        f.write(json.dumps(dict(event=key, elapsed=time.monotonic() - begin, **values)) + "\n")


def cancel_start():
    """Model the writer's atomic invalidation of this run's pending command."""
    global revoked
    with control:
        event("cancel", acknowledged=case != "cancel_error")
        revoked = True
        if case == "cancel_error":
            raise RuntimeError("synthetic loss of cancellation acknowledgement")
        return True


def start():
    global running
    ready = ready_log.exists() and any(
        line.startswith("READY mode=sync ") for line in ready_log.read_text().splitlines())
    event("start", ready=ready)
    if delayed:
        # Stop samples idle before we permit the delayed writer to resume.
        resumed = release.wait(2.1)
        with control:
            event("attempt", released=resumed, revoked=revoked)
            if not revoked:
                running = True
                event("write_enable")
            event("start_return")
        finished.set()
        return
    (base / "started").touch(exist_ok=False)
    if case == "start_blocked":
        release.wait(3.5)
    event("start_return")


def stop(reason):
    global running
    with control:
        running = False
        event("stop", reason=reason)
    if delayed:
        release.set()
    return {"ctrl_readback": {
        "mask_one": "0x000F0180", "mask_all": "0x000FFF80", "wrong_epoch": "0x000E0080",
        "invalid_width": "0x1000F0080", "fraction": 983168.5, "padded_wrong": "000983424",
    }.get(case, "0x000F0080")}


def monitor(_):
    event("monitor")
    if case == "monitor_blocked":
        release.wait(3.5)
    event("monitor_return")


options = {}
if delayed and "cancel_start_cb" in inspect.signature(run_supervised_capture).parameters:
    options["cancel_start_cb"] = cancel_start
try:
    run_supervised_capture(
        **options,
        tag=case, out_dir=base, dev_path=str(base / "synthetic-input"), rx_mode="sync",
        verifier_mode="c", reader_bin=helper, verifier_bin=helper if case == "broken_json"
        else base.parent / "verifier", n_ch=4, duration_s=.0016, expected_frames=64, epoch=15,
        wall_grace_s=.85, idle_timeout_s=.5, stop_grace_s=.15, monitor_interval_s=.025,
        stop_cb_timeout_s=.35, start_stream_cb=start, safe_stop_cb=stop, monitor_cb=monitor)
    event("returned")
    if delayed:
        done = finished.wait(.65)
        with control:
            event("observed", finished=done, running=running)
finally:
    release.set()
