"""Bounded, two-process supervision. Readers and consumers have separate log files."""
import os
from pathlib import Path
import signal
import subprocess as sp
import time

from .common import now, save


def pipe_run(folder: Path, producer, consumer, *, timeout, grace=0.4, env=None):
    """Run foreground workers without a shell. One owner per new logs directory.

    The deadline covers both children. Never wait indefinitely for EOF or a
    non-reapable child. Only signal private session groups created in this call.
    No driver or board stop is performed here.
    """
    if not 0 < timeout <= 86400 or not 0 < grace <= 10:
        raise ValueError("invalid timeout")
    folder.mkdir(exist_ok=False)
    active = {}
    start = time.monotonic()
    record = dict(status="RUNNING", started=now(), timeout_s=timeout,
                  argv={"reader": producer, "verifier": consumer}, pids={}, events=[])
    summary = folder / "processes.json"

    def checkpoint(event):
        record["events"].append([round(time.monotonic() - start, 4), event])
        save(summary, record)

    def spawn(key, cmd, stdin, stdout):
        with (folder / (key + ".stderr")).open("xb") as err:
            child = sp.Popen(cmd, stdin=stdin, stdout=stdout, stderr=err, cwd=folder,
                             env=env, start_new_session=True)
        active[key] = child
        record["pids"][key] = child.pid
        checkpoint("started " + key)
        return child

    def stop(sig):
        # Send to the child's own group even if its parent died leaving a pipe open.
        for child in active.values():
            try:
                os.killpg(child.pid, sig)
            except ProcessLookupError:
                pass
        end = time.monotonic() + grace
        while time.monotonic() < end and any(p.poll() is None for p in active.values()):
            time.sleep(0.01)

    checkpoint("start")
    issue = None
    try:
        reader = spawn("reader", producer, sp.DEVNULL, sp.PIPE)
        with reader.stdout as stream, (folder / "verifier.stdout").open("xb") as out:
            spawn("verifier", consumer, stream, out)
        while True:
            codes = {k: p.poll() for k, p in active.items()}
            if any(v not in (None, 0) for v in codes.values()):
                issue = "worker_error"
                break
            if time.monotonic() - start >= timeout:
                issue = "timeout"
                break
            if None not in codes.values():
                break
            time.sleep(0.01)
    except (OSError, ValueError) as exc:
        issue = type(exc).__name__ + ": " + str(exc)
    finally:
        if issue is not None or any(p.poll() is None for p in active.values()):
            stop(signal.SIGTERM)
            stop(signal.SIGKILL)
        codes = {k: p.poll() for k, p in active.items()}
        record.update(status="ERROR" if issue or len(codes) != 2 or any(v != 0 for v in codes.values())
                      else "EXITED", issue=issue, rc=codes, ended=now(),
                      unreaped=[k for k, v in codes.items() if v is None],
                      elapsed_s=round(time.monotonic() - start, 5))
        checkpoint(record["status"])
    return record
