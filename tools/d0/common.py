"""Shared D0 paths, immutable input records and atomic result updates."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from datetime import datetime, timezone
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT.parents[1] / "build"
SNAPSHOT = ROOT / "scripts/phase2-snapshot.mjs"


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def git(*args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", *args], cwd=ROOT, text=True, timeout=10
    ).strip()


def strict_json(path):
    def reject(value):
        raise ValueError(f"non-finite value {value}")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate field {key}")
            result[key] = value
        return result
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"missing or invalid JSON file {path}")
    return json.loads(path.read_text(), parse_constant=reject, object_pairs_hook=unique)


def save(path, data):
    tmp = path.with_name(f".{path.name}.{uuid4().hex}")
    with tmp.open("x") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def new_run(label):
    if not BUILD.is_dir() or BUILD.resolve().is_relative_to(ROOT):
        raise ValueError("81 external build root required")
    run = BUILD / ("cx-d0-" + label + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-")
                   + uuid4().hex[:8])
    run.mkdir(mode=0o700)
    return run


def freeze(run, inputs):
    """Use the project snapshot tool and check that all copied bytes still match."""
    files = {str(f.relative_to(ROOT)): f for f in [
        ROOT / "af.py", SNAPSHOT, *sorted((ROOT / "tools/d0").glob("*.py"))
    ]}
    files.update(inputs)
    local = [k for k, p in files.items() if p == ROOT / k]
    subprocess.run(["node", str(SNAPSHOT), str(run), *local], check=True,
                   cwd=ROOT, timeout=20, stdout=subprocess.DEVNULL)
    snap = strict_json(run / "source_snapshot.json")
    hashes = {}
    for key, path in files.items():
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise ValueError(f"invalid input {key}")
        if Path(key).is_absolute() or ".." in Path(key).parts:
            raise ValueError("invalid relative path")
        data = path.read_bytes()
        dest = run / "source" / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)
        if key in local:
            actual = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
            if snap["source_sha256"].get(key) != actual:
                raise ValueError(f"source changed during freeze: {key}")
        hashes[key] = digest(dest)
    if git("rev-parse", "HEAD") != snap["baseline_commit"]:
        raise ValueError("HEAD changed during freeze")
    record = dict(schema=1, created=now(), commit=snap["baseline_commit"],
                  raw_sha256=hashes, snapshot_sha256=digest(run / "source_snapshot.json"))
    save(run / "inputs.json", record)
    return record
