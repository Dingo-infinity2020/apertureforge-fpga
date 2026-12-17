"""ApertureForge D0. 81 only. No board control or driver operations."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from tools.d0 import build, host, replay, evidence, status, dma, suite, stop_probe, guard


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", help="check live kernel, module and tasks read-only")
    doctor.add_argument("--after-boot", metavar="PREVIOUS_BOOT_ID",
                        help="also require boot ID to differ from the recorded pre-maintenance ID")
    for name in ("prepare", "inspect"):
        parser = commands.add_parser(name)
        parser.add_argument("target", choices=build.TARGETS)
        if name == "inspect":
            parser.add_argument("run", type=Path)
    commands.add_parser("status", help="machine-readable D0 preflight and current replay")
    commands.add_parser("guard-test", help="isolated start, stop, monitoring, JSON and strict reads")
    commands.add_parser("stop-test", help="stop and launch callbacks with fake children")
    commands.add_parser("dma-test", help="isolated offline mock DMA suite, new directory")
    matrix = commands.add_parser("matrix", help="audit Gemini offline DMA supervisor matrix")
    matrix.add_argument("directory", type=Path)
    audit = commands.add_parser("audit", help="recheck existing P3/P4 summaries without hardware")
    audit.add_argument("directory", type=Path)
    audit.add_argument("--channels", type=int, choices=range(1, 9), required=True)
    audit.add_argument("--seconds", type=int, required=True)
    audit.add_argument("--epoch", type=int, required=True)
    test = commands.add_parser("replay", help="generated stream, no XDMA access")
    test.add_argument("--with-c", action="store_true")
    test.add_argument("--channels", type=int, choices=(2, 4, 8), default=4)
    args = ap.parse_args()
    if args.command == "guard-test":
        return guard.execute()
    if args.command == "stop-test":
        return stop_probe.execute()
    if args.command == "dma-test":
        return suite.execute()
    if args.command == "matrix":
        return dma.audit_dma(args.directory)
    if args.command == "audit":
        return evidence.audit(args.directory, args.channels, args.seconds, args.epoch)
    if args.command == "status":
        return status.status()
    if args.command == "doctor":
        return host.doctor(previous=args.after_boot)
    if args.command == "prepare":
        return build.prepare(args.target)
    if args.command == "inspect":
        return build.inspect(args.target, args.run.resolve(strict=True))
    if args.command == "replay":
        return replay.replay(args.with_c, args.channels)


if __name__ == "__main__":
    try:
        data = main()
        print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
        sys.exit(0 if data["status"] in ("HOST_IDLE", "EVIDENCE_ONLY", "PREPARED", "OFFLINE_PASS",
                                         "WINDOW_CONSISTENT", "PREFLIGHT_ONLY") else 3)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, AttributeError, IndexError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "ERROR", "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
