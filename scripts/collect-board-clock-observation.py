"""Collect the completed single SRAM clock test, never access hardware."""
import datetime
import hashlib
import json
import pathlib

repo = pathlib.Path('/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01')
build = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-clock-program-20261209-01')
state = json.loads((build / 'job_status.json').read_text())
if state['status'] != 'COMPLETE':
    raise RuntimeError('Wait for terminal status; do not publish a premature hardware pass')
approved = json.loads((build / 'approved_candidate.json').read_text())
candidate = pathlib.Path(approved['candidate'])
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
if any(sha(candidate / f) != h for f, h in approved['sha256'].items()):
    raise RuntimeError('Candidate hash mismatch')
source = json.loads((build / 'source_snapshot.json').read_text())
if any(hashlib.sha256((build / 'source' / f).read_text().replace('\r\n', '\n').encode()).hexdigest() != h
       for f, h in source['source_sha256'].items()):
    raise RuntimeError('Frozen source mismatch')
raw = (build / 'clock_samples.tsv').read_text().strip().splitlines()
samples = []
for line in raw[1:]:
    host_us, counter, identity = line.split('\t')
    samples.append({'host_us': int(host_us), 'counter_hex': counter, 'counter': int(counter, 16), 'firmware_id': identity})
if len(samples) != 3 or any(s['firmware_id'] != 'af000001' for s in samples):
    raise RuntimeError('Incomplete capture')
intervals = []
for a, b in zip(samples, samples[1:]):
    delta = (b['counter'] - a['counter']) % (1 << 32)
    time_us = b['host_us'] - a['host_us']
    if delta == 0 or time_us <= 0:
        raise RuntimeError('No clock activity')
    intervals.append({'delta_counter': delta, 'host_interval_us': time_us, 'coarse_frequency_hz': delta * 1e6 / time_us})
log = (build / 'vivado.stdout.txt').read_text()
if 'AF_BOARD_CLOCK_OBSERVED_PASS' not in log or 'AF_BOARD_CLOCK_SRAM_PROGRAMMED' not in log:
    raise RuntimeError('Fresh programming/capture markers missing')
names = ['job_status.json', 'approved_candidate.json', 'source_snapshot.json', 'clock_samples.tsv', 'vivado.stdout.txt', 'vivado.stderr.txt']
data = {'schema': 1, 'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'scope': 'BOARD_JTAG_SRAM_SYSTEM_CLOCK_ACTIVITY_ONLY', 'status': 'PASS', 'tool': 'Vivado 2025.1',
        'part_from_jtag': 'xcku5p', 'idcode_hex': '04A62093', 'candidate': str(candidate),
        'approved_artifact_sha256': approved['sha256'], 'sram_programs_completed': 1, 'flash_written': False,
        'clock_activity_confirmed': True, 'samples': samples, 'intervals': intervals,
        'artifacts': [{'path': str(build / n), 'sha256': sha(build / n)} for n in names],
        'limits': ['Host timestamps are taken after VIO refresh; frequency estimates are coarse, not calibrated or jitter measurements',
                   'Firmware ID plus three changing counter samples only; no CMAC/GT/network, PCIe, DDR or science-throughput BOARD claim',
                   'Current SRAM now contains clock observer; previous SRAM image unidentified, Flash unchanged']}
(repo / 'reports/board-clock-observation-20261209.json').write_text(json.dumps(data, indent=2) + '\n')
print(json.dumps({'status': data['status'], 'samples': samples, 'intervals': intervals}))
