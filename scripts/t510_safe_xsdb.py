#!/usr/bin/env python3
"""Safe JTAG/XSDB guardrail wrapper for ApertureForge T510 (xczu47dr).

Prevents ZynqMP DAP AXI-AP sticky lockups (0x30000021) via 4 mandatory layers:
  1. System-wide exclusive flock (AF_JTAG_LOCK_PATH or /tmp/af_jtag_3146.lock)
     shared by auxiliary queries, approved bringup, and formal sync captures.
  2. Single hw_server (:3146) process hygiene guard (run inside the flock to
     eliminate TOCTOU races) — rejects stray :3121 or concurrent xsdb/vivado.
  3. Strict statement-level Tcl command & T510 AXI address-range whitelist —
     blocks multi-command ';' injection, external 'source'/'fpga'/'dow'/'rst',
     non-3146 ports, unmapped addresses, and cross-window mrd ranges BEFORE
     xsdb is ever launched.
  4. Built-in vetted read-only subcommands (status, rfdc-dump) and hash-pinned
     bringup entry so operators and agents never hand-type ad-hoc mrd/mwr Tcl.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_XSDB = "/opt/amd/vivado-2025.1/2025.1/Vivado/bin/xsdb"
DEFAULT_HW_URL = "tcp:127.0.0.1:3146"
DEFAULT_LOCK_PATH = "/tmp/af_jtag_3146.lock"

# Verified T510 (xczu47dr, t510_board_r4_8t8r_top 0xAF510008) AXI address map.
# Every mrd/mwr address range [addr, addr + (count - 1) * 4] must lie ENTIRELY
# inside a SINGLE window below and be 4-byte aligned.
T510_ALLOWED_RANGES: Tuple[Tuple[str, int, int], ...] = (
    ("RFDC_S_AXI", 0x80000000, 0x8003FFFC),
    ("PL_ENGINE_CSR_AND_DAC_BRAM", 0x80080000, 0x800FFFFC),
    ("PS_SPI1_LMK", 0xFF050000, 0xFF050FFC),
    ("PS_GPIO", 0xFF0A0000, 0xFF0A0FFC),
    ("PS_PL_SYSMON", 0xFFA50000, 0xFFA50FFC),
)

_ALLOWED_READONLY_CMDS = frozenset({"connect", "targets", "configparams", "puts", "after", "mrd"})
_ALLOWED_WRITE_CMDS = _ALLOWED_READONLY_CMDS | frozenset({"mwr"})
_FORBIDDEN_META_CHARS = ("$", "`", "\x00")


def get_jtag_lock_path(override: Optional[str] = None) -> str:
    if override:
        return str(override)
    return os.environ.get("AF_JTAG_LOCK_PATH", DEFAULT_LOCK_PATH)


def get_jtag_fault_lock_path(lock_path: Optional[str] = None) -> Path:
    """Return the persistent fault-lock file path associated with the shared JTAG lock."""
    return Path(f"{get_jtag_lock_path(lock_path)}.fault.json")


class JtagFaultLockError(RuntimeError):
    """Raised when a persistent JTAG fault lock blocks further JTAG access until cleared."""


def read_jtag_fault_lock(lock_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    fp = get_jtag_fault_lock_path(lock_path)
    if not fp.exists():
        return None
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"raw": str(data), "fault_lock_path": str(fp)}
    except Exception as exc:  # noqa: BLE001
        return {"corrupt_fault_lock": str(exc), "fault_lock_path": str(fp)}


def write_jtag_fault_lock(
    lock_path: Optional[str] = None,
    *,
    reason: str,
    owner: str,
    child_pid: Optional[int] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Path:
    """Persistently record an unreaped-child / DAP fault lock that survives parent process exit."""
    fp = get_jtag_fault_lock_path(lock_path)
    fp.parent.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {
        "status": "FAULT_LOCKED",
        "reason": reason,
        "owner": owner,
        "parent_pid": os.getpid(),
        "child_pid": child_pid,
        "lock_path": get_jtag_lock_path(lock_path),
        "fault_lock_path": str(fp),
        "utc_epoch": round(time.time(), 3),
        "recovery_hint": (
            "Verify no stray xsdb/vivado JTAG client is running and T510 DAP is healthy, "
            "then clear with `python3 scripts/t510_safe_xsdb.py clear-fault-lock`."
        ),
    }
    if details:
        payload["details"] = details
    tmp = fp.with_name(f".{fp.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, fp)
    return fp


def clear_jtag_fault_lock(lock_path: Optional[str] = None) -> bool:
    fp = get_jtag_fault_lock_path(lock_path)
    try:
        fp.unlink()
        return True
    except FileNotFoundError:
        return False


def is_allowed_t510_addr(addr: int) -> Tuple[bool, Optional[str]]:
    """Return (True, region_name) if addr is 4-byte aligned and inside T510 whitelist."""
    if addr < 0 or (addr & 0x3) != 0:
        return False, None
    for name, lo, hi in T510_ALLOWED_RANGES:
        if lo <= addr <= hi:
            return True, name
    return False, None


def _in_single_range(
    addr: int,
    end_addr: int,
    ranges: Sequence[Tuple[str, int, int]],
) -> Tuple[bool, Optional[str]]:
    if addr < 0 or end_addr < addr or (addr & 0x3) != 0 or (end_addr & 0x3) != 0:
        return False, None
    for name, lo, hi in ranges:
        if lo <= addr <= end_addr <= hi:
            return True, name
    return False, None


def _split_tcl_statements(line: str) -> Tuple[Optional[List[str]], Optional[str]]:
    """Split a physical Tcl line into statements on unquoted ';' while rejecting malformed quoting."""
    stmts: List[str] = []
    cur: List[str] = []
    in_quotes = False
    brace_depth = 0
    bracket_depth = 0
    for ch in line:
        if ch == "\\":
            return None, "backslash escapes/continuations are forbidden in safe Tcl"
        if ch == '"' and brace_depth == 0:
            in_quotes = not in_quotes
            cur.append(ch)
        elif ch == "{" and not in_quotes:
            brace_depth += 1
            cur.append(ch)
        elif ch == "}" and not in_quotes:
            brace_depth -= 1
            if brace_depth < 0:
                return None, "unmatched closing brace '}'"
            cur.append(ch)
        elif ch == "[" and brace_depth == 0:
            bracket_depth += 1
            cur.append(ch)
        elif ch == "]" and brace_depth == 0:
            bracket_depth -= 1
            if bracket_depth < 0:
                return None, "unmatched closing bracket ']'"
            cur.append(ch)
        elif ch == ";" and not in_quotes and brace_depth == 0 and bracket_depth == 0:
            seg = "".join(cur).strip()
            if seg:
                stmts.append(seg)
            cur = []
        elif ch == ";" and (in_quotes or brace_depth > 0 or bracket_depth > 0):
            return None, "embedded ';' inside quotes/braces/brackets is forbidden in safe Tcl"
        else:
            cur.append(ch)
    if in_quotes or brace_depth != 0 or bracket_depth != 0:
        return None, "unclosed quote/brace/bracket in safe Tcl"
    tail = "".join(cur).strip()
    if tail:
        stmts.append(tail)
    return stmts, None


def _check_mem_op(
    cmd: str,
    rest: str,
    lineno: int,
    allow_writes: bool,
    ranges: Sequence[Tuple[str, int, int]],
    errors: List[str],
    checked_addrs: List[int],
) -> None:
    if cmd != "mrd" and not (cmd == "mwr" and allow_writes):
        errors.append(f"line {lineno}: command `{cmd}` blocked in {'write' if allow_writes else 'read-only'} mode")
        return

    tokens = rest.strip().split()
    positional: List[str] = []
    allowed_flags = {"-value", "-force"} if cmd == "mrd" else {"-force"}
    for tok in tokens:
        if tok.startswith("-"):
            if tok not in allowed_flags:
                errors.append(f"line {lineno}: `{cmd}` uses disallowed flag `{tok}`")
                return
        else:
            positional.append(tok)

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
    if cmd == "mrd":
        if len(positional) > 2:
            errors.append(f"line {lineno}: `mrd` has unexpected extra arguments: {positional[2:]}")
            return
        if len(positional) == 2:
            if not positional[1].isdigit():
                errors.append(f"line {lineno}: `mrd` count must be a positive integer, got `{positional[1]}`")
                return
            count = int(positional[1])
        if count <= 0 or count > 16384:
            errors.append(f"line {lineno}: `mrd` invalid word count {count}")
            return
    else:
        if len(positional) != 2 or not re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", positional[1]):
            errors.append(f"line {lineno}: `mwr` requires literal <hex_addr> <literal_val>")
            return

    end_addr = addr + (count - 1) * 4
    ok_rng, _ = _in_single_range(addr, end_addr, ranges)
    if not ok_rng:
        errors.append(
            f"line {lineno}: `{cmd}` address range 0x{addr:08X}..0x{end_addr:08X} "
            "is OUTSIDE a single T510 AXI whitelist window (would risk DAP 0x30000021 lockup!)"
        )
        return
    checked_addrs.append(addr)


def _validate_puts_stmt(
    rest: str,
    lineno: int,
    allow_writes: bool,
    ranges: Sequence[Tuple[str, int, int]],
    errors: List[str],
    checked_addrs: List[int],
) -> None:
    s = rest.strip()
    if not s:
        errors.append(f"line {lineno}: empty `puts` argument")
        return
    if "[" not in s and "]" not in s:
        return
    m_direct = re.fullmatch(r"\[\s*mrd\s+([^\[\]]+)\s*\]", s)
    if m_direct:
        _check_mem_op("mrd", m_direct.group(1), lineno, allow_writes, ranges, errors, checked_addrs)
        return
    m_lindex = re.fullmatch(r'"([A-Za-z0-9_.:=\- ]+)\[lindex\s+\[\s*mrd\s+([^\[\]]+)\s*\]\s+0\]"', s)
    if m_lindex:
        _check_mem_op("mrd", m_lindex.group(2), lineno, allow_writes, ranges, errors, checked_addrs)
        return
    errors.append(f"line {lineno}: `puts` contains disallowed bracket/command substitution: `{s}`")


def _validate_single_statement(
    stmt: str,
    lineno: int,
    *,
    allow_writes: bool,
    expected_port: int,
    ranges: Sequence[Tuple[str, int, int]],
    errors: List[str],
    checked_addrs: List[int],
) -> None:
    for bad in _FORBIDDEN_META_CHARS:
        if bad in stmt:
            errors.append(f"line {lineno}: forbidden metacharacter `{bad}` in safe Tcl")
            return

    parts = stmt.split(None, 1)
    cmd = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""
    allowed = _ALLOWED_WRITE_CMDS if allow_writes else _ALLOWED_READONLY_CMDS
    if cmd not in allowed:
        if cmd == "mwr" and not allow_writes:
            errors.append(f"line {lineno}: write command `mwr` blocked in read-only mode")
        else:
            errors.append(f"line {lineno}: disallowed command `{cmd}` in safe Tcl")
        return

    if cmd == "connect":
        ok_urls = {f"-url tcp:127.0.0.1:{expected_port}", f"-url tcp:localhost:{expected_port}"}
        if rest not in ok_urls:
            errors.append(
                f"line {lineno}: `connect` must target local port {expected_port} "
                f"({sorted(ok_urls)}), got `{rest}`"
            )
        return

    if cmd == "configparams":
        if rest != "force-mem-access 1":
            errors.append(f"line {lineno}: only `configparams force-mem-access 1` is allowed, got `{rest}`")
        return

    if cmd == "after":
        if not re.fullmatch(r"[0-9]+", rest) or not (1 <= int(rest) <= 10000):
            errors.append(f"line {lineno}: `after` requires integer ms in 1..10000, got `{rest}`")
        return

    if cmd == "targets":
        if "[" in rest or "]" in rest:
            errors.append(f"line {lineno}: `targets` cannot contain bracket substitutions")
            return
        if not (
            re.fullmatch(r"-set\s+(?:-nocase\s+)?-filter\s+\{[A-Za-z0-9_*=~&\"' \-]+\}", rest)
            or re.fullmatch(r"[0-9]+", rest)
        ):
            errors.append(f"line {lineno}: `targets` syntax not in safe whitelist: `{rest}`")
        return

    if cmd == "puts":
        _validate_puts_stmt(rest, lineno, allow_writes, ranges, errors, checked_addrs)
        return

    if cmd in ("mrd", "mwr"):
        if "[" in rest or "]" in rest:
            errors.append(f"line {lineno}: `{cmd}` uses non-literal bracket expression `{rest}`")
            return
        _check_mem_op(cmd, rest, lineno, allow_writes, ranges, errors, checked_addrs)
        return


def validate_tcl_addresses(
    tcl_text: str,
    *,
    allow_writes: bool = False,
    expected_port: int = 3146,
    extra_ranges: Sequence[Tuple[str, int, int]] = (),
) -> Tuple[bool, List[str], List[int]]:
    """Strict statement-level static guardrail for safe Tcl execution."""
    errors: List[str] = []
    checked_addrs: List[int] = []
    ranges = list(T510_ALLOWED_RANGES) + list(extra_ranges)

    for lineno, raw_line in enumerate(tcl_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        code_line = raw_line.split("#", 1)[0].strip() if "#" in raw_line else stripped
        if not code_line:
            continue
        stmts, split_err = _split_tcl_statements(code_line)
        if split_err is not None or stmts is None:
            errors.append(f"line {lineno}: {split_err}")
            continue
        for stmt in stmts:
            _validate_single_statement(
                stmt,
                lineno,
                allow_writes=allow_writes,
                expected_port=expected_port,
                ranges=ranges,
                errors=errors,
                checked_addrs=checked_addrs,
            )

    return len(errors) == 0, errors, checked_addrs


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
            # Exclude pure offline Vivado synthesis/implementation builds (never touch hw_server/JTAG)
            if re.search(r"vivado.*-mode\s+batch", cmd) and re.search(
                r"(-source\s+\S+(_build|task_worker)\.tcl(\s|$)|-log\s+\S+\.(vds|vdi)(\s|$))", cmd
            ):
                continue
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


class JtagLockHandle:
    """Held process-level exclusive flock on the shared JTAG lock file."""

    def __init__(self, fd: int, path: str, owner: str) -> None:
        self.fd: Optional[int] = fd
        self.path = path
        self.owner = owner
        self.poisoned = False

    def mark_poisoned(self, reason: str, *, child_pid: Optional[int] = None) -> None:
        self.poisoned = True
        try:
            write_jtag_fault_lock(
                self.path,
                reason=reason,
                owner=self.owner,
                child_pid=child_pid,
            )
        except OSError:
            pass
        if self.fd is not None:
            try:
                os.ftruncate(self.fd, 0)
                os.lseek(self.fd, 0, os.SEEK_SET)
                os.write(
                    self.fd,
                    f"POISONED pid={os.getpid()} owner={self.owner} reason={reason} child_pid={child_pid} utc={time.time():.3f}\n".encode(),
                )
            except OSError:
                pass

    def release(self, *, keep_held_if_unreaped: bool = False, child_pid: Optional[int] = None) -> bool:
        """Release flock and close fd unless keep_held_if_unreaped=True (which also writes persistent fault lock)."""
        if self.fd is None:
            if keep_held_if_unreaped:
                self.mark_poisoned("unreaped_jtag_child", child_pid=child_pid)
                return False
            return True
        if keep_held_if_unreaped:
            self.mark_poisoned("unreaped_jtag_child", child_pid=child_pid)
            return False
        fd = self.fd
        self.fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        return True


def acquire_jtag_lock(
    lock_path: Optional[str] = None,
    *,
    timeout_s: float = 0.0,
    owner: str = "t510_safe_xsdb",
) -> JtagLockHandle:
    """Acquire exclusive flock across all JTAG callers (formal capture, bringup, helpers)."""
    eff_path = get_jtag_lock_path(lock_path)
    Path(eff_path).parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(eff_path, os.O_CREAT | os.O_RDWR, 0o666)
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
                    holder = ""
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        holder = os.read(fd, 256).decode("utf-8", errors="replace").strip()
                    except OSError:
                        pass
                    raise TimeoutError(
                        f"JTAG lock busy ({eff_path}) after {timeout_s:.1f}s"
                        + (f": holder=[{holder}]" if holder else "")
                    )
                time.sleep(0.05)
        fault_info = read_jtag_fault_lock(eff_path)
        if fault_info is not None:
            raise JtagFaultLockError(
                f"JTAG persistent fault lock active ({get_jtag_fault_lock_path(eff_path)}): "
                f"reason={fault_info.get('reason')} owner={fault_info.get('owner')} "
                f"child_pid={fault_info.get('child_pid')}"
            )
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, f"pid={os.getpid()} owner={owner} utc={time.time():.3f}\n".encode())
        return JtagLockHandle(fd, eff_path, owner)
    except BaseException:
        if acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass
        raise


@contextmanager
def jtag_flock(lock_path: Optional[str] = None, timeout_s: float = 30.0, owner: str = "t510_safe_xsdb"):
    """Context manager wrapper around acquire_jtag_lock."""
    handle = acquire_jtag_lock(lock_path=lock_path, timeout_s=timeout_s, owner=owner)
    try:
        yield handle
    finally:
        handle.release(keep_held_if_unreaped=handle.poisoned)


def _run_bounded_jtag_proc(
    cmd: Sequence[str],
    *,
    timeout_s: float,
    kill_grace_s: float = 2.0,
) -> Dict[str, Any]:
    """Run xsdb in its own process group; on timeout killpg and verify reaping."""
    p = subprocess.Popen(
        list(cmd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    timed_out = False
    stdout = ""
    stderr = ""
    try:
        stdout, stderr = p.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            stdout, stderr = p.communicate(timeout=kill_grace_s)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                stdout, stderr = p.communicate(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
    still_alive = p.poll() is None
    return {
        "pid": p.pid,
        "rc": p.returncode,
        "timed_out": timed_out,
        "still_alive": still_alive,
        "stdout": stdout or "",
        "stderr": stderr or "",
    }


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
    """Vetted read-only dump of all 4 ADC (B0..B3) + 4 DAC tiles using verified 0x80000000 RFDC base."""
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
        for b in (0, 1, 2, 3):
            bbase = base + 0x2000 + b * 0x400
            lines.append(f'puts "ADC_T{t}_B{b}_NYQ=[lindex [mrd -value 0x{bbase + 0x154:08X}] 0]"')
            lines.append(f'puts "ADC_T{t}_B{b}_CALMODE=[lindex [mrd -value 0x{bbase + 0x168:08X}] 0]"')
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
    lock_path: Optional[str] = None,
    lock_timeout_s: float = 0.0,
    exec_timeout_s: float = 30.0,
    expected_port: int = 3146,
    skip_ps_check: bool = False,
    dry_run: bool = False,
    owner: str = "t510_safe_xsdb",
) -> Dict[str, object]:
    """Validate statements/addresses, acquire global JTAG flock, check process hygiene, and run xsdb."""
    ok_addr, addr_errs, checked = validate_tcl_addresses(
        tcl_text,
        allow_writes=allow_writes,
        expected_port=expected_port,
    )
    if not ok_addr:
        return {
            "ok": False,
            "stage": "address_whitelist",
            "errors": addr_errs,
            "checked_addr_count": len(checked),
        }

    try:
        lock_handle = acquire_jtag_lock(lock_path=lock_path, timeout_s=lock_timeout_s, owner=owner)
    except JtagFaultLockError as exc:
        return {
            "ok": False,
            "stage": "jtag_fault_lock",
            "errors": [str(exc)],
            "fault_lock": read_jtag_fault_lock(lock_path),
            "checked_addr_count": len(checked),
        }
    except TimeoutError as exc:
        return {
            "ok": False,
            "stage": "jtag_lock",
            "errors": [str(exc)],
            "checked_addr_count": len(checked),
        }

    keep_lock_held = False
    unreaped_child_pid: Optional[int] = None
    try:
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

        with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
            tf.write(tcl_text)
            tcl_path = tf.name
        try:
            proc_res = _run_bounded_jtag_proc([xsdb_bin, tcl_path], timeout_s=exec_timeout_s)
        finally:
            try:
                os.unlink(tcl_path)
            except OSError:
                pass

        if proc_res["still_alive"]:
            keep_lock_held = True
            unreaped_child_pid = proc_res.get("pid")
            return {
                "ok": False,
                "stage": "xsdb_exec",
                "rc": proc_res["rc"],
                "timed_out": proc_res["timed_out"],
                "still_alive": True,
                "child_pid": unreaped_child_pid,
                "lock_kept_held": True,
                "fault_lock_path": str(get_jtag_fault_lock_path(lock_path)),
                "dap_locked": False,
                "errors": ["xsdb child still alive after bounded kill; holding JTAG lock and writing persistent fault lock"],
                "stdout": proc_res["stdout"],
                "stderr": proc_res["stderr"],
            }

        combined = proc_res["stdout"] + proc_res["stderr"]
        dap_err = "30000021" in combined or "AXI AP transaction error" in combined
        return {
            "ok": (proc_res["rc"] == 0) and (not proc_res["timed_out"]) and (not dap_err),
            "stage": "xsdb_exec",
            "rc": proc_res["rc"],
            "timed_out": proc_res["timed_out"],
            "still_alive": False,
            "dap_locked": dap_err,
            "checked_addr_count": len(checked),
            "stdout": proc_res["stdout"],
            "stderr": proc_res["stderr"],
        }
    finally:
        lock_handle.release(keep_held_if_unreaped=keep_lock_held, child_pid=unreaped_child_pid)


def run_approved_bringup(
    *,
    bringup_tcl: Path,
    expected_script_sha256: str,
    bit_file: Path,
    expected_bit_sha256: Optional[str] = None,
    xsdb_bin: str = DEFAULT_XSDB,
    lock_path: Optional[str] = None,
    lock_timeout_s: float = 0.0,
    exec_timeout_s: float = 120.0,
    expected_port: int = 3146,
    skip_ps_check: bool = False,
    dry_run: bool = False,
) -> Dict[str, object]:
    """Run an approved hash-pinned bringup script under the shared global JTAG lock."""
    if not bringup_tcl.is_file():
        return {"ok": False, "stage": "bringup_verify", "errors": [f"bringup script missing: {bringup_tcl}"]}
    if not bit_file.is_file():
        return {"ok": False, "stage": "bringup_verify", "errors": [f"bitstream missing: {bit_file}"]}
    actual_script_sha = hashlib.sha256(bringup_tcl.read_bytes()).hexdigest()
    if actual_script_sha.lower() != expected_script_sha256.strip().lower():
        return {
            "ok": False,
            "stage": "bringup_verify",
            "errors": [f"bringup script sha256 mismatch: actual={actual_script_sha} expected={expected_script_sha256}"],
        }
    if expected_bit_sha256:
        actual_bit_sha = hashlib.sha256(bit_file.read_bytes()).hexdigest()
        if actual_bit_sha.lower() != expected_bit_sha256.strip().lower():
            return {
                "ok": False,
                "stage": "bringup_verify",
                "errors": [f"bitstream sha256 mismatch: actual={actual_bit_sha} expected={expected_bit_sha256}"],
            }
    try:
        lock_handle = acquire_jtag_lock(lock_path=lock_path, timeout_s=lock_timeout_s, owner="t510_approved_bringup")
    except JtagFaultLockError as exc:
        return {"ok": False, "stage": "jtag_fault_lock", "errors": [str(exc)], "fault_lock": read_jtag_fault_lock(lock_path)}
    except TimeoutError as exc:
        return {"ok": False, "stage": "jtag_lock", "errors": [str(exc)]}

    keep_lock_held = False
    unreaped_child_pid: Optional[int] = None
    try:
        if not skip_ps_check:
            ok_ps, ps_errs, ps_info = check_jtag_process_hygiene(expected_port=expected_port)
            if not ok_ps:
                return {"ok": False, "stage": "process_hygiene", "errors": ps_errs, "process_info": ps_info}
        if dry_run:
            return {"ok": True, "stage": "dry_run", "script_sha256": actual_script_sha, "bit_file": str(bit_file)}
        proc_res = _run_bounded_jtag_proc([xsdb_bin, str(bringup_tcl), str(bit_file)], timeout_s=exec_timeout_s)
        if proc_res["still_alive"]:
            keep_lock_held = True
            unreaped_child_pid = proc_res.get("pid")
            return {
                "ok": False,
                "stage": "bringup_exec",
                "rc": proc_res["rc"],
                "timed_out": proc_res["timed_out"],
                "still_alive": True,
                "child_pid": unreaped_child_pid,
                "lock_kept_held": True,
                "fault_lock_path": str(get_jtag_fault_lock_path(lock_path)),
                "errors": ["bringup xsdb child still alive after bounded kill; holding JTAG lock and writing persistent fault lock"],
            }
        combined = proc_res["stdout"] + proc_res["stderr"]
        dap_err = "30000021" in combined or "AXI AP transaction error" in combined
        return {
            "ok": (proc_res["rc"] == 0) and (not proc_res["timed_out"]) and (not dap_err),
            "stage": "bringup_exec",
            "rc": proc_res["rc"],
            "timed_out": proc_res["timed_out"],
            "still_alive": False,
            "dap_locked": dap_err,
            "script_sha256": actual_script_sha,
            "stdout": proc_res["stdout"],
            "stderr": proc_res["stderr"],
        }
    finally:
        lock_handle.release(keep_held_if_unreaped=keep_lock_held, child_pid=unreaped_child_pid)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Safe JTAG/XSDB wrapper for T510 (anti-DAP-0x30000021).")
    ap.add_argument("--xsdb", default=DEFAULT_XSDB)
    ap.add_argument("--hw-url", default=DEFAULT_HW_URL)
    ap.add_argument("--lock-path", default=None)
    ap.add_argument("--lock-timeout-s", type=float, default=0.0)
    ap.add_argument("--exec-timeout-s", type=float, default=30.0)
    ap.add_argument("--expected-port", type=int, default=3146)
    ap.add_argument("--dry-run", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Read-only T510 CSR + SYSMON dump")
    sub.add_parser("rfdc-dump", help="Read-only T510 4xADC (B0..B3) + 4xDAC tile status/Nyquist/CAL_MODE/VOP dump")
    p_exec = sub.add_parser("exec", help="Validate and run a strict whitelisted Tcl script under JTAG lock")
    p_exec.add_argument("--tcl-file", required=True)
    p_exec.add_argument("--allow-writes", action="store_true")
    p_bring = sub.add_parser("bringup", help="Run a hash-pinned approved T510 bringup script under shared JTAG lock")
    p_bring.add_argument("--script", required=True)
    p_bring.add_argument("--expected-script-sha256", required=True)
    p_bring.add_argument("--bit-file", required=True)
    p_bring.add_argument("--expected-bit-sha256", default=None)
    sub.add_parser("fault-status", help="Inspect persistent JTAG fault lock state")
    sub.add_parser("clear-fault-lock", help="Clear persistent JTAG fault lock after manual verification")
    args = ap.parse_args(argv)

    if args.cmd == "fault-status":
        fl = read_jtag_fault_lock(args.lock_path)
        print(json.dumps({"fault_locked": fl is not None, "fault_lock": fl}, indent=2, ensure_ascii=False))
        return 1 if fl is not None else 0
    if args.cmd == "clear-fault-lock":
        removed = clear_jtag_fault_lock(args.lock_path)
        print(json.dumps({"cleared": removed, "fault_lock_path": str(get_jtag_fault_lock_path(args.lock_path))}, indent=2))
        return 0

    if args.cmd == "bringup":
        res = run_approved_bringup(
            bringup_tcl=Path(args.script),
            expected_script_sha256=args.expected_script_sha256,
            bit_file=Path(args.bit_file),
            expected_bit_sha256=args.expected_bit_sha256,
            xsdb_bin=args.xsdb,
            lock_path=args.lock_path,
            lock_timeout_s=args.lock_timeout_s,
            exec_timeout_s=max(args.exec_timeout_s, 120.0),
            expected_port=args.expected_port,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    if args.cmd == "status":
        tcl = build_status_tcl(args.hw_url)
        allow_writes = False
    elif args.cmd == "rfdc-dump":
        tcl = build_rfdc_dump_tcl(args.hw_url)
        allow_writes = False
    else:
        tcl = Path(args.tcl_file).read_text(encoding="utf-8")
        allow_writes = bool(args.allow_writes)

    res = run_safe_xsdb(
        tcl,
        allow_writes=allow_writes,
        xsdb_bin=args.xsdb,
        lock_path=args.lock_path,
        lock_timeout_s=args.lock_timeout_s,
        exec_timeout_s=args.exec_timeout_s,
        expected_port=args.expected_port,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
