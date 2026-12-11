"""Read-only evidence for the passive reference-clock candidate; no device access."""
import datetime
import hashlib
import json
import pathlib
import re

repo = pathlib.Path('/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01')
root = pathlib.Path('/home/dingjl/apertureforge/build')
build = root / 'cx-board-refclk-20261209-02'
sim = root / 'cx-board-refclk-sim-20261209-02'
read = lambda p: p.read_text(errors='replace')
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
artifact = lambda p: {'path': str(p), 'sha256': sha(p)}
state = json.loads(read(sim / 'job_status.json'))
spec = json.loads(read(sim / 'job_spec.json'))
marker = pathlib.Path(spec['marker'])
fresh = marker.stat().st_mtime >= datetime.datetime.fromisoformat(state['started_utc'].replace('Z', '+00:00')).timestamp()
if state['status'] != 'COMPLETE' or not fresh or read(marker).strip() != state['acceptance']:
    raise RuntimeError('Fresh vendor-model simulation required')
for folder in [build, sim]:
    snapshot = json.loads(read(folder / 'source_snapshot.json'))
    for f, h in snapshot['source_sha256'].items():
        if hashlib.sha256(read(folder / 'source' / f).replace('\r\n', '\n').encode()).hexdigest() != h:
            raise RuntimeError('Frozen source mismatch: ' + f)
for name in ['af_refclk_meter.sv', 'af_refclk_observer.sv', 'af_board_refclks.sv']:
    if sha(build / 'source/rtl' / name) != sha(sim / 'source/rtl' / name):
        raise RuntimeError('SIM/build RTL mismatch')
log = read(build / 'vivado.stdout.txt')
if not re.search(r'^AF_REFCLK_CANDIDATE_READY_NOT_PROGRAMMED$', log, re.M) or not re.search(r'^AF_REFCLK_CONSTRAINTS_VERIFIED$', log, re.M):
    raise RuntimeError('Build and pin/clock/crossing assertions must finish')
timing = read(build / 'reports/timing.rpt')
row = re.search(r'WNS\(ns\)[^\n]*\n[^\n]*\n\s*([^\n]+)', timing)
numbers = [float(s) for s in row.group(1).split()]
if any(numbers[n] < 0 for n in [0, 4, 8]) or not re.search(r'checking no_clock \(0\)', timing) or not re.search(r'checking unconstrained_internal_endpoints \(0\)', timing):
    raise RuntimeError('Timing coverage/slack failed')
drc = read(build / 'reports/drc.rpt')
if re.search(r'^\|[^|]+\|\s*(?:Error|Critical Warning)\s*\|', drc, re.M):
    raise RuntimeError('Severe DRC')
route = read(build / 'reports/route.rpt')
if int(re.search(r'nets with routing errors[^:]*:\s*(\d+)', route).group(1)) != 0:
    raise RuntimeError('Route errors')
clocks = read(build / 'reports/clocks.rpt')
for n in range(3):
    for suffix, period in [('input', '2.000'), ('half', '4.000'), ('mon', '32.000')]:
        if not re.search(r'^ref' + str(n) + '_' + suffix + r'\s+' + re.escape(period) + r'\s', clocks, re.M):
            raise RuntimeError('Clock ratio missing')
cdc = read(build / 'reports/cdc.rpt')
summary = re.findall(r'^(CDC-\d+)\s+(Info|Warning|Critical)\s+(\d+)\s+(.*)$', cdc, re.M)
if {rule: int(count) for rule, _, count, _ in summary} != {'CDC-3': 9, 'CDC-6': 3, 'CDC-9': 2, 'CDC-15': 4}:
    raise RuntimeError('CDC topology changed; review before accepting')
gray_rows = [line.strip() for line in cdc.splitlines() if re.match(r'\s*\d+\s+CDC-6\s', line)]
if len(gray_rows) != 3 or any('  2  Max Delay Datapath Only' not in line for line in gray_rows):
    raise RuntimeError('Gray synchronizer depth/constraint changed')
for n in range(3):
    if not any(f'channels[{n}].meter/gray_reg[31:0]/C' in line and f'channels[{n}].meter/sync1_reg[31:0]/D' in line for line in gray_rows):
        raise RuntimeError('Gray endpoint mismatch')
skew = read(build / 'reports/bus_skew.rpt')
gray_skews = re.findall(r'^\s*Slow\s+2\.000\s+([\d.]+)\s+(-?[\d.]+)\s*$', skew, re.M)
if len(gray_skews) != 3 or any(float(slack) < 0 for _, slack in gray_skews):
    raise RuntimeError('Gray bus skew not met')
props = read(build / 'reports/design_properties.txt')
if not re.search(r'^BITSTREAM.CONFIG.UNUSEDPIN\s+enum\s+false\s+Pullnone$', props, re.M) or not re.search(r'^BITSTREAM.CONFIG.USR_ACCESS\s+string\s+false\s+0xAF000002$', props, re.M):
    raise RuntimeError('Configuration properties changed')
models = pathlib.Path('/opt/amd/vivado-2025.1/2025.1/Vivado/data/verilog/src/unisims')
names = ['af_board_refclks.bit', 'af_board_refclks.ltx', 'source_snapshot.json', 'reports/timing.rpt', 'reports/clocks.rpt',
         'reports/cdc.rpt', 'reports/bus_skew.rpt', 'reports/drc.rpt', 'reports/route.rpt', 'reports/utilization.rpt',
         'reports/design_properties.txt', 'vivado.stdout.txt']
data = {'schema': 1, 'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'candidate': str(build),
        'status': 'READY_FOR_NEW_SRAM_APPROVAL', 'scope': 'PASSIVE_REFERENCE_CLOCK_OBSERVATION_PREPARATION_ONLY',
        'identity': 'AF000002', 'external_outputs': 0, 'gt_channels': 0, 'gt_plls': 0, 'flash_written': False,
        'cable_connected': False, 'board_reference_measurement': 'NOT_RUN',
        'simulation': {'build': str(sim), 'status': 'PASS', 'marker': state['acceptance'], 'marker_fresh': fresh,
                       'artifacts': [artifact(sim / f) for f in ['source_snapshot.json', 'job_status.json', 'compile.stdout.txt', 'elaborate.stdout.txt', 'simulate.stdout.txt']]},
        'routed': {'wns_ns': numbers[0], 'whs_ns': numbers[4], 'wpws_ns': numbers[8], 'no_clock': 0,
                   'unconstrained_internal': 0, 'route_errors': 0, 'severe_drc': 0},
        'cdc_review': {'tool_summary': summary, 'gray_rows': gray_rows, 'gray_bus_skew_ns_and_slack_ns': gray_skews,
                       'warnings_preserved': True, 'waivers_applied': False,
                       'assessment': 'Three registered Gray buses, two ASYNC_REG stages, per-edge single-bit Gray change, 2ns max-delay and bus-skew below 32ns source period; 4 CDC-15 warnings confined to vendor debug hub. Accepted for passive counters, not claimed tool CDC-warning-free.'},
        'divider': {'ibuf_hrow': "2'b01", 'ibuf_divide': 2, 'bufg_div': "3'b111", 'bufg_divide': 8, 'total': 16,
                    'vendor_model_sources': [artifact(models / n) for n in ['IBUFDS_GTE4.v', 'BUFG_GT.v']]},
        'pins': [{'index': n, 'positive': p, 'negative': m, 'source': f'Si5338 CLK{n}'} for n, p, m in [(0, 'K7', 'K6'), (1, 'P7', 'P6'), (2, 'V7', 'V6')]],
        'artifacts': [artifact(build / f) for f in names],
        'limits': ['No reference frequency/activity has been measured on the board yet', 'Frequencies are ratios to SYS_CLK; absolute Hz assumes SYS_CLK=100MHz',
                   'No cable, GT/CMAC, external loop or packet throughput claim', 'No Si5338, NIC-driver, PCIe, DDR or Flash writes'],
        'rejected_builds': [{'build': str(root / 'cx-board-refclk-20261209-01'), 'reason': 'Unsupported for command in XDC; missing IBUF LOC constraints; severe DRC prevented candidate generation'}]}
(repo / 'reports/board-refclk-candidate-20261209.json').write_text(json.dumps(data, indent=2) + '\n')
print(json.dumps({'status': data['status'], 'routed': data['routed'], 'bit': data['artifacts'][0], 'ltx': data['artifacts'][1]}))
