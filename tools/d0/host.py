"""Read-only 81 preflight. Never open device nodes or invoke modprobe."""
import os
import platform
import stat
from uuid import UUID
import struct
from pathlib import Path

from .common import now

BDF = "0000:b1:00.0"
MODULE = {"version": "2025.2.0", "srcversion": "E2C680AF6D8BF5E3A2F6ACB",
          "build_id": "e77d456b474cdb569da739dad155fd4c64eff354"}
SLOTS = {"poll_mode": "0", "enable_st_c2h_credit": "0", "c2h_timeout": "10"}


def read(path):
    return path.read_text().strip()


def module_id(note):
    n, size, kind = struct.unpack_from("<III", note)
    if (n, size, kind) != (4, 20, 3) or note[12:16] != b"GNU\0" or len(note) != 36:
        raise ValueError("bad GNU build-id")
    return note[16:].hex()


def readers(proc):
    result = []
    for folder in proc.iterdir():
        if not folder.name.isdigit():
            continue
        try:
            comm = read(folder / "comm")
            if "xdma" not in comm.lower() and not comm.startswith("af_dma"):
                continue
            state = read(folder / "stat").rsplit(")", 1)[1].split()[0]
            result.append(dict(pid=int(folder.name), comm=comm, state=state,
                               wait=read(folder / "wchan")))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return result


def blockers(data):
    errors = []
    for key, expected in {
        "vendor": "0x10ee", "device": "0x9038", "driver": "xdma",
        "endpoint": BDF, "module": MODULE, "parameters": SLOTS, "refcnt": 0,
        "initstate": "live", "kernel": "6.14.0-29-generic"
    }.items():
        if data.get(key) != expected:
            errors.append(f"{key}={data.get(key)} expected {expected}")
    if not data.get("boot_id"):
        errors.append("boot_id unknown")
    for task in data["readers"]:
        errors.append(f"{task['comm']} PID {task['pid']} {task['state']} / {task['wait']}")
    return errors


def changed_boot(previous, current):
    try:
        old, new = UUID(previous), UUID(current)
    except (AttributeError, TypeError, ValueError):
        return ["invalid boot identifier"]
    if not old.int or not new.int or old == new:
        return ["boot change not verified"]
    return []


def check_node(info, expected):
    actual = f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
    if not stat.S_ISCHR(info.st_mode) or actual != expected:
        raise ValueError("C2H character node does not match sysfs")
    return actual


def doctor(proc=Path("/proc"), sys=Path("/sys"), nodes=Path("/dev"), previous=None):
    result = dict(scope="HOST_ONLY", checked=now(), hostname=platform.node(),
                  kernel=platform.release(), permission_granted=False)
    try:
        result["boot_id"] = read(proc / "sys/kernel/random/boot_id")
        result["readers"] = readers(proc)
        pci = sys / "bus/pci/devices" / BDF
        result.update({k: read(pci / k) for k in ("vendor", "device")})
        dev = (sys / "class/xdma/xdma0_c2h_0").resolve(strict=True)
        result["endpoint"] = dev.parent.parent.name
        result["c2h_node"] = check_node((nodes / "xdma0_c2h_0").lstat(), read(dev / "dev"))
        mod = (pci / "driver/module").resolve(strict=True)
        result["driver"] = mod.name
        result["module"] = dict(version=read(mod / "version"), srcversion=read(mod / "srcversion"),
                                build_id=module_id((mod / "notes/.note.gnu.build-id").read_bytes()))
        result["parameters"] = {k: read(mod / "parameters" / k) for k in SLOTS}
        result["initstate"] = read(mod / "initstate")
        result["refcnt"] = int(read(mod / "refcnt"))
        errors = blockers(result)
    except (OSError, ValueError, IndexError, struct.error) as exc:
        errors = [f"unverified host: {exc}"]
    if previous is not None:
        result["previous_boot_id"] = previous
        errors += changed_boot(previous, result.get("boot_id"))
    return dict(result, status="BLOCKED" if errors else "HOST_IDLE", blockers=errors)
