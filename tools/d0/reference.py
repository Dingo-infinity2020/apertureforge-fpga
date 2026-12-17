"""Offline-only adapter for the project's Python verifier. No synthetic rate claims."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from icd_v12_codec import ArrayTodExpectation, ArrayTodStreamVerifier

if __name__ == "__main__":
    channels, frames, epoch = map(int, sys.argv[1:])
    exp = ArrayTodExpectation(expected_rf_channels=tuple(range(channels)),
                              expected_cfg_epoch=epoch, expected_total_frames=frames,
                              check_rate=False, content_mode="nonzero_nonfrozen")
    checker = ArrayTodStreamVerifier(exp)
    while block := os.read(0, 13001):
        checker.feed(block)
    result = checker.finalize()
    print(json.dumps(result, allow_nan=False))
    sys.exit(0 if result["status"] == "PASS" else 1)
