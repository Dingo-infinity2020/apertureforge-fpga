#!/usr/bin/env python3
"""Safe JTAG/XSDB guardrail wrapper for ApertureForge T510 (xczu47dr).

Prevents ZynqMP DAP AXI-AP sticky lockups (0x30000021) via 4 mandatory layers:
  1. System-wide exclusive flock (/tmp/af_jtag_3146.lock) to serialize all JTAG access.
  2. Single hw_server (:3146) process guard — rejects stray :3121 or concurrent xsdb/vivado.
  3. Strict T510 AXI address-map whitelist — blocks unmapped reads/writes (e.g. 0xB001400C)
     BEFORE xsdb is ever launched.
  4. Built-in vetted read-only subcommands (status, rfdc-dump) so operators and agents
     never need to hand-type ad-hoc mrd/mwr Tcl.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_XSDB = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/xsdb"
DEFAULT_HW_URL = "tcp:127.0.0.1:3146"
DEFAULT_LOCK_PATH = "/tmp/af_jtag_3146.lock"

# Verified T510 (xczu47dr, t510_board_r4_8t8r_top 0xAF510008) AXI address map.
# Every mrd/mwr/dow address must fall within one of these [start, end] inclusive ranges
# and be 4-byte aligned.
T510_ALLOWED_RANGES: Tuple[Tuple[str, int, int], ...] = (
    ("RFDC_S_AXI", 0x80000000, 0x8003FFFC),
    ("PL_ENGINE_CSR_AND_DAC_BRAM", 0x80080000, 0x800FFFFC),
    ("PS_SPI1_LMK", 0xFF050000, 0xFF050FFC),
    ("PS_GPIO", 0xFF0A0000, 0xFF0A0FFC),
    ("PS_PL_SYSMON", 0xFFA50000, 0xFFA50FFC),
)

_MEM_CMD_RE = re.compile(
    r"^\s*(?:set\s+\w+\s+\[\s*(?:lindex\s+\[\s*)?)?"
    r"(mrd|mwr|dow)\b(.*)$"
)


def is_allowed_t510_addr(addr: int) -> Tuple[bool, Optional[str]]:
    """Return (True, region_name) if addr is 4-byte aligned and inside T510 whitelist."""
    if addr < 0 or (addr & 0x3) != 0:
        return False, None
    for name, lo, hi in T510_ALLOWED_RANGES:
        if lo <= addr <= hi:
            return True, name
    return False, None


def validate_tcl_addresses(
    tcl_text: str,
    *,
    allow_writes: bool = False,
    extra_ranges: Sequence[Tuple[str, int, int]] = (),
) -> Tuple[bool, List[str], List[int]]:
    """Static guardrail: inspect all mrd/mwr/dow ops and reject unsafe/unmapped addresses."""
    errors: List[str] = []
    checked_addrs: List[int] = []
    ranges = list(T510_ALLOWED_RANGES) + list(extra_ranges)

    def _in_ranges(a: int) -> bool:
        if a < 0 or (a & 0x3) != 0:
            return False
        return any(lo <= a <= hi for _, lo, hi in ranges)

    for lineno, raw_line in enumerate(tcl_text.splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        m = _MEM_CMD_RE.match(line)
        if not m:
            for sub in re.finditer(r"\b(mrd|mwr|dow)\b([^;\]]*)", line):
                _check_mem_op(sub.group(1), sub.group(2), lineno, allow_writes, _in_ranges, errors, checked_addrs)
            continue
        _check_mem_op(m.group(1), m.group(2), lineno, allow_writes, _in_ranges, errors, checked_addrs)

    return len(errors) == 0, errors, checked_addrs


def _check_mem_op(
    cmd: str,
    rest: str,
    lineno: int,
    allow_writes: bool,
    in_ranges,
    errors: List[str],
    checked_addrs: List[int],
) -> None:
    if cmd in ("mwr", "dow") and not allow_writes:
        errors.append(f"line {lineno}: write command `{cmd}` blocked in read-only mode")
        return

    tokens = rest.strip().split()
    i = 0
    positional: List[str] = []
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-value", "-force", "-bin"):
            i += 1
        elif tok in ("-size", "-file", "-data"):
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            positional.append(tok.rstrip("]\""))
            i += 1

    if not positional:
        errors.append(f"line {lineno}: `{cmd}` missing address argument")
        return

    addr_tok = positional[0]
    if not re.fullmatch(r"0[xX][0-9a-fA-F]+", addr_tok):
        errors.append(
            f"line {lineno}: `{cmd}` uses non-literal address `{addr_tok}`; "
            "pass explicit literal hex addresses so whitelist can verify them before JTAG"
        )
        return

    addr = int(addr_tok, 16)
    count = 1
    if cmd == "mrd" and len(positional) >= 2 and positional[1].isdigit():
        count = int(positional[1])
    if count <= 0 or count > 16384:
        errors.append(f"line {lineno}: `{cmd}` invalid word count {count}")
        return

    end_addr = addr + (count - 1) * 4
    if not in_ranges(addr) or not in_ranges(end_addr):
        errors.append(
            f"line {lineno}: `{cmd}` address range 0x{addr:08X}..0x{end_addr:08X} "
            "is OUTSIDE T510 AXI whitelist (would risk DAP 0x30000021 lockup!)"
        )
        return
    checked_addrs.append(addr)


def check_jtag_process_hygiene(
    ps_output: Optional[str] = None,
    *,
    expected_port: int = 3146,
) -> Tuple[bool, List[str], Dict[str, object]]:
    """Verify exactly one hw_server on expected_port and zero concurrent JTAG clients."""
    if ps_output is None:
        cp = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True, check=False)
        ps_output = cp.stdout

    hw_servers: List[Tuple[int, str]] = []
    jtag_clients: List[Tuple[int, str]] = []
    my_pid = os.getpid()

    for line in ps_output.splitlines():
        line = line.strip()
        if not line or line.startswith("PID"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        pid = int(parts[0])
        cmd = parts[1]
        if pid == my_pid:
            continue
        if "hw_server" in cmd and "grep" not in cmd:
            hw_servers.append((pid, cmd))
        elif re.search(r"(^|/)xsdb(\s|$)|vivado.*-mode\s+batch", cmd) and "t510_safe_xsdb.py" not in cmd:
            jtag_clients.append((pid, cmd))

    errors: List[str] = []
    port_pat = f":{expected_port}"
    matching = [h for h in hw_servers if port_pat in h[1]]
    stray = [h for h in hw_servers if port_pat not in h[1]]

    if len(matching) == 0:
        errors.append(f"no hw_server listening on tcp::{expected_port}")
    elif len(matching) > 1:
        errors.append(f"multiple hw_server instances on tcp::{expected_port}: {[p for p, _ in matching]}")
    if stray:
        errors.append(f"stray hw_server instance(s) on non-{expected_port} port: {[p for p, _ in stray]}")
    if jtag_clients:
        errors.append(f"concurrent xsdb/vivado JTAG client(s) active: {[p for p, _ in jtag_clients]}")

    info = {
        "matching_hw_servers": [p for p, _ in matching],
        "stray_hw_servers": [p for p, _ in stray],
        "active_jtag_clients": [p for p, _ in jtag_clients],
    }
    return len(errors) == 0, errors, info


@contextmanager
def jtag_flock(lock_path: str = DEFAULT_LOCK_PATH, timeout_s: float = 30.0):
    """Acquire exclusive flock across all JTAG/XSDB callers."""
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o666)
    deadline = time.monotonic() + max(0.0, timeout_s)
    acquired = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out after {timeout_s:.1f}s waiting for JTAG lock {lock_path}")
                time.sleep(0.1)
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, f"pid={os.getpid()} utc={time.time():.3f}\n".encode())
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def build_status_tcl(hw_url: str = DEFAULT_HW_URL) -> str:
    """Vetted read-only T510 status dump (100% whitelisted literal addresses)."""
    lines = [
        f"connect -url {hw_url}",
        'targets -set -nocase -filter {name =~ "*PSU*"}',
        "configparams force-mem-access 1",
        "puts STATUS_BEGIN",
        "puts [mrd 0x80080000 26]",
        "puts [mrd 0xFFA50C00 2]",
        "puts STATUS_END",
    ]
    return "\n".join(lines) + "\n"


def build_rfdc_dump_tcl(hw_url: str = DEFAULT_HW_URL) -> str:
    """Vetted read-only dump of all 4 ADC + 4 DAC tiles using verified 0x80000000 RFDC base."""
    lines = [
        f"connect -url {hw_url}",
        'targets -set -nocase -filter {name =~ "*PSU*"}',
        "configparams force-mem-access 1",
        "puts RFDC_DUMP_BEGIN",
    ]
    for t in range(4):
        base = 0x80014000 + t * 0x4000
        lines.append(f'puts "ADC_T{t}_STATE=[lindex [mrd -value 0x{base + 0x0C:08X}] 0]"')
        lines.append(f'puts "ADC_T{t}_CST=[lindex [mrd -value 0x{base + 0x228:08X}] 0]"')
        for b in (0, 2):
            bbase = base + 0x2000 + b * 0x400
            lines.append(f'puts "ADC_T{t}_B{b}_NYQ=[lindex [mrd -value 0x{bbase + 0x154:08X}] 0]"')
            lines.append(f'puts "ADC_T{t}_B{b}_CAL=[lindex [mrd -value 0x{bbase + 0x084:08X}] 0]"')
    for t in range(4):
        base = 0x80004000 + t * 0x4000
        lines.append(f'puts "DAC_T{t}_STATE=[lindex [mrd -value 0x{base + 0x0C:08X}] 0]"')
        lines.append(f'puts "DAC_T{t}_CST=[lindex [mrd -value 0x{base + 0x228:08X}] 0]"')
        for b in (0, 2):
            bbase = base + 0x2000 + b * 0x400
            lines.append(f'puts "DAC_T{t}_B{b}_VOP=[lindex [mrd -value 0x{bbase + 0x1D0:08X}] 0]"')
    lines.append("puts RFDC_DUMP_END")
    return "\n".join(lines) + "\n"


def run_safe_xsdb(
    tcl_text: str,
    *,
    allow_writes: bool = False,
    xsdb_bin: str = DEFAULT_XSDB,
    lock_path: str = DEFAULT_LOCK_PATH,
    lock_timeout_s: float = 30.0,
    exec_timeout_s: float = 30.0,
    expected_port: int = 3146,
    skip_ps_check: bool = False,
    dry_run: bool = False,
) -> Dict[str, object]:
    """Validate addresses + process hygiene, acquire flock, and execute xsdb."""
    ok_addr, addr_errs, checked = validate_tcl_addresses(tcl_text, allow_writes=allow_writes)
    if not ok_addr:
        return {
            "ok": False,
            "stage": "address_whitelist",
            "errors": addr_errs,
            "checked_addr_count": len(checked),
        }

    if not skip_ps_check:
        ok_ps, ps_errs, ps_info = check_jtag_process_hygiene(expected_port=expected_port)
        if not ok_ps:
            return {
                "ok": False,
                "stage": "process_hygiene",
                "errors": ps_errs,
                "process_info": ps_info,
            }

    if dry_run:
        return {
            "ok": True,
            "stage": "dry_run",
            "checked_addr_count": len(checked),
            "tcl": tcl_text,
        }

    with jtag_flock(lock_path=lock_path, timeout_s=lock_timeout_s):
        with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
            tf.write(tcl_text)
            tcl_path = tf.name
        try:
            cp = subprocess.run(
                [xsdb_bin, tcl_path],
                capture_output=True,
                text=True,
                timeout=exec_timeout_s,
                check=False,
            )
        finally:
            try:
                os.unlink(tcl_path)
            except OSError:
                pass

    dap_err = "30000021" in (cp.stdout + cp.stderr) or "AXI AP transaction error" in (cp.stdout + cp.stderr)
    return {
        "ok": cp.returncode == 0 and not dap_err,
        "stage": "xsdb_exec",
        "rc": cp.returncode,
        "dap_locked": dap_err,
        "checked_addr_count": len(checked),
        "stdout": cp.stdout,
        "stderr": cp.stderr,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Safe JTAG/XSDB wrapper for T510 (anti-DAP-0x30000021).")
    ap.add_argument("--xsdb", default=DEFAULT_XSDB)
    ap.add_argument("--hw-url", default=DEFAULT_HW_URL)
    ap.add_argument("--lock-path", default=DEFAULT_LOCK_PATH)
    ap.add_argument("--lock-timeout-s", type=float, default=30.0)
    ap.add_argument("--exec-timeout-s", type=float, default=30.0)
    ap.add_argument("--dry-run", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Read-only T510 CSR + SYSMON dump")
    sub.add_parser("rfdc-dump", help="Read-only T510 4xADC + 4xDAC tile status/Nyquist/cal/VOP dump")
    p_exec = sub.add_parser("exec", help="Validate and run a Tcl script under JTAG lock + whitelist")
    p_exec.add_argument("--tcl-file", required=True)
    p_exec.add_argument("--allow-writes", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "status":
        tcl = build_status_tcl(args.hw_url)
        allow_writes = False
    elif args.cmd == "rfdc-dump":
        tcl = build_rfdc_dump_tcl(args.hw_url)
        allow_writes = False
    else:
        tcl = Path(args.tcl_file).read_text()
        allow_writes = bool(args.allow_writes)

    res = run_safe_xsdb(
        tcl,
        allow_writes=allow_writes,
        xsdb_bin=args.xsdb,
        lock_path=args.lock_path,
        lock_timeout_s=args.lock_timeout_s,
        exec_timeout_s=args.exec_timeout_s,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
