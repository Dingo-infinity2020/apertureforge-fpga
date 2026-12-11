"""Read already captured reference-clock data; never connect to hardware."""
import datetime
import hashlib
import json
import pathlib

repo = pathlib.Path('/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01')
root = pathlib.Path('/home/dingjl/apertureforge/build')
build = root / 'cx-board-refclk-program-20261209-02'
state = json.loads((build / 'job_status.json').read_text())
if state['status'] != 'COMPLETE':
    raise RuntimeError('Observation not complete')
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
approved = json.loads((build / 'approved_candidate.json').read_text())
candidate = pathlib.Path(approved['candidate'])
for name, digest in approved['sha256'].items():
    if sha(candidate / name) != digest:
        raise RuntimeError('Candidate changed')
snapshot = json.loads((build / 'source_snapshot.json').read_text())
for name, digest in snapshot['source_sha256'].items():
    if hashlib.sha256((build / 'source' / name).read_text().replace('\r\n', '\n').encode()).hexdigest() != digest:
        raise RuntimeError('Frozen source changed')
log = (build / 'vivado.stdout.txt').read_text()
if not all(marker in log.splitlines() for marker in ['AF_REFCLK_SRAM_PROGRAMMED', 'AF_REFCLK_OBSERVATION_COMPLETE']):
    raise RuntimeError('Actual runtime markers missing')
samples = []
for row in (build / 'reference_samples.tsv').read_text().strip().splitlines()[1:]:
    host_us, window, sys_count, a, b, c = map(int, row.split('\t'))
    samples.append({'host_us': host_us, 'window_id': window, 'sys_count': sys_count, 'deltas': [a, b, c]})
if len(samples) != 6 or any(s['window_id'] < 3 for s in samples) or any(b['window_id'] <= a['window_id'] for a, b in zip(samples, samples[1:])):
    raise RuntimeError('Six distinct stable windows required')
channels = []
for n, pins in enumerate([['K7', 'K6'], ['P7', 'P6'], ['V7', 'V6']]):
    values = [s['deltas'][n] for s in samples]
    mean = sum(values) / len(values)
    channels.append({'index': n, 'pins': pins, 'source': f'Si5338 CLK{n}', 'window_deltas': values,
                     'activity': 'NO_EDGES_DETECTED' if max(values) == 0 else 'EDGES_DETECTED',
                     'mean_ratio_to_sys_clock': mean * 16 / 10000000,
                     'mean_hz_assuming_sys100MHz': mean * 160,
                     'min_hz_assuming_sys100MHz': min(values) * 160,
                     'max_hz_assuming_sys100MHz': max(values) * 160})
first_job = root / 'cx-board-refclk-program-20261209-01'
first_log = (first_job / 'vivado.stdout.txt').read_text()
if 'AF_REFCLK_SRAM_PROGRAMMED' in first_log.splitlines():
    raise RuntimeError('Unexpected first-job programming marker; inspect history')
names = ['job_status.json', 'approved_candidate.json', 'source_snapshot.json', 'reference_samples.tsv', 'vivado.stdout.txt', 'vivado.stderr.txt']
data = {'schema': 1, 'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'status': 'MEASUREMENT_COMPLETE', 'scope': 'BOARD_PASSIVE_REFERENCE_CLOCK_ACTIVITY_ONLY',
        'observer_health': 'PASS', 'firmware_identity': 'AF000002', 'sram_programs_completed': 1, 'flash_written': False,
        'cable_connected': False, 'samples': samples, 'channels': channels, 'candidate': str(candidate),
        'candidate_sha256': approved['sha256'],
        'history': {'first_job': str(first_job), 'first_job_status': 'FAILED_CONNECT_BEFORE_TARGET_OPEN',
                    'actual_first_job_sram_program_marker': False,
                    'note': 'Launcher server port3123 vs client3125; fixed in fresh02. Original worker substring field could match echoed source; actual runtime line check proves no first download. Original files retained.'},
        'artifacts': [{'path': str(build / f), 'sha256': sha(build / f)} for f in names],
        'limits': ['Zero counts mean no activity detected by this observation path, not a diagnosis of Si5338 failure',
                   'Hz estimates assume SYS_CLK=100MHz; actual result is a ratio, no calibrated frequency or jitter claim',
                   'No GT PLL, CMAC, internal/external loopback, Ethernet/IB driver, PCIe, DDR or science-throughput BOARD result',
                   'Current SRAM is AF000002 passive observer; Flash unchanged']}
repeat = root / 'cx-board-refclk-capture-20261209-01'
if (repeat / 'reference_repeat.tsv').exists():
    repeat_log = (repeat / 'vivado.stdout.txt').read_text()
    if 'AF_REFCLK_REPEAT_COMPLETE' not in repeat_log.splitlines():
        raise RuntimeError('Read-only repeat not complete')
    repeat_rows = [list(map(int, row.split('\t'))) for row in (repeat / 'reference_repeat.tsv').read_text().strip().splitlines()[1:]]
    if len(repeat_rows) != 30 or any(b[1] <= a[1] for a, b in zip(repeat_rows, repeat_rows[1:])):
        raise RuntimeError('Repeat windows invalid')
    for n in range(3):
        values = [row[3 + n] for row in repeat_rows]
        mean = sum(values) / len(values)
        span = (max(values) - min(values)) / mean if mean else None
        assessment = ('NO_ACTIVITY_DETECTED' if max(values) == 0 else
                      'SPARSE_ACTIVITY_NOT_100G_REFERENCE' if mean * 160 < 1000000 else
                      'VARIABLE_ACTIVITY_NOT_STABLE_REFERENCE' if span > 0.01 else
                      'GROSS_STABLE_ACTIVITY_ONLY_NO_JITTER_OR_PLL_PROOF')
        channels[n]['read_only_repeat'] = {'windows': 30, 'deltas': values, 'min_delta': min(values), 'max_delta': max(values),
             'nominal_rate_min_hz': min(values) * 160, 'nominal_rate_max_hz': max(values) * 160,
             'relative_span': span, 'gross_stability_threshold': 0.01, 'assessment': assessment}
    data['repeat'] = {'scope': 'CAPTURE_ONLY_NO_DOWNLOAD', 'programmed': False,
                     'artifacts': [{'path': str(repeat / name), 'sha256': sha(repeat / name)} for name in
                                   ['source_snapshot.json', 'reference_repeat.tsv', 'vivado.stdout.txt', 'vivado.stderr.txt']]}
    data['reference_qualification'] = 'NOT_ESTABLISHED_FOR_CMAC'
    data['limits'].append('Numerical nominal rates for sparse/variable activity must not be interpreted as a valid clock frequency')
(repo / 'reports/board-refclk-observation-20261209.json').write_text(json.dumps(data, indent=2) + '\n')
print(json.dumps({'status': data['status'], 'channels': channels}))
