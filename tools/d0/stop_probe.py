"""Independent offline tests for Gemini's stop callback. Never spawn a DMA process."""
import importlib.util
import sys
import subprocess
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.d0.common import ROOT, freeze, new_run, save, now, strict_json

SOURCE = "scripts/af_dma_supervisor.py"
IDLE = "0x000F0080"
CASES = ("valid_ctrl", "wrong_ctrl", "missing_ctrl", "stop_error", "start_error", "second_spawn_error")


class FakeChild:
    """Synthetic reader/verifier pair with a closeable mock pipe and no OS PID."""
    pid = None
    returncode = 0

    def __init__(self, started):
        self.started = started
        self.stdout = self
        self.returncode = None

    def poll(self):
        if self.started or self.returncode is not None:
            self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode

    def send_signal(self, sig):
        self.returncode = -int(sig)

    def terminate(self):
        self.send_signal(15)

    def kill(self):
        self.send_signal(9)

    def close(self):
        pass


def scenario(module, name, out):
    calls = []
    count = 0
    started = []

    def spawn(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2 and name == "second_spawn_error":
            raise OSError("synthetic verifier spawn failure")
        if count == 1:
            kwargs["stderr"].write("READY mode=sync read_sz=131072 strict_align=1\n")
            kwargs["stderr"].flush()
        return FakeChild(started)

    def start():
        started.append(True)
        if name == "start_error":
            raise RuntimeError("synthetic start failure")

    def stop(reason):
        calls.append(reason)
        if name == "stop_error":
            raise RuntimeError("synthetic readback failure")
        if name == "missing_ctrl":
            return {}
        return {"ctrl_readback": "0x000F00FF" if name == "wrong_ctrl" else IDLE}

    data = {}
    error = None
    # No real reader, device, driver, process termination or stream.
    dummy = out / "nonexistent"
    with (patch.object(module.subprocess, "Popen", side_effect=spawn),
          patch("os.kill", side_effect=AssertionError("unexpected signal")),
          patch("os.killpg", side_effect=AssertionError("unexpected signal"))):
        try:
            data = module.run_supervised_capture(
                tag=name, out_dir=out, dev_path=str(dummy), rx_mode="sync", verifier_mode="c",
                reader_bin=dummy, verifier_bin=dummy, n_ch=4, duration_s=.05, expected_frames=2000,
                epoch=15, start_stream_cb=start, safe_stop_cb=stop)
        except (RuntimeError, OSError) as exc:
            error = str(exc)
    flag = data.get("checks", {}).get("safe_stop_executed")
    summary_exists = (out / (name + "_summary.json")).is_file()
    expected = name in ("valid_ctrl", "start_error") or (name == "second_spawn_error" and bool(calls))
    # Only evaluate stop evidence. Other capture gates must fail on this empty input.
    ok = (len(started) == int(name != "second_spawn_error") and flag is expected and summary_exists and data.get("status") == "FAIL"
          and (len(calls) == 1 or (name == "second_spawn_error" and not calls)))
    return dict(case=name, matched=ok, stop_flag=flag, expected=expected,
                calls=calls, saved_summary=summary_exists, error=error)


def execute():
    run = new_run("stop")
    src = freeze(run, {SOURCE: ROOT / SOURCE})
    report = dict(run=str(run), scope="OFFLINE_CALLBACK_ONLY", release=False,
                  status="RUNNING", started=now(), source_sha256=src["raw_sha256"][SOURCE], cases=[])
    dest = run / "result.json"
    save(dest, report)
    with (run / "probe.log").open("xb") as log:
        try:
            subprocess.run([sys.executable, "-I", "-B", str(run / "source/tools/d0/stop_probe.py")],
                           cwd=run, stdout=log, stderr=log, stdin=subprocess.DEVNULL, timeout=15, check=True)
        except subprocess.SubprocessError as exc:
            report = strict_json(dest)
            report.update(status="ERROR", error=str(exc), ended=now())
            save(dest, report)
    return strict_json(dest)


if __name__ == "__main__":
    run = Path(__file__).resolve().parents[3]
    dest = run / "result.json"
    report = strict_json(dest)
    # Load the frozen copy in a bounded worker.
    spec = importlib.util.spec_from_file_location("af_mock_supervisor", run / "source" / SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for case in CASES:
        report["cases"].append(scenario(mod, case, run))
        save(dest, report)
    report["failed"] = [x["case"] for x in report["cases"] if not x["matched"]]
    report.update(status="FAIL" if report["failed"] else "OFFLINE_PASS", ended=now())
    save(dest, report)
