"""Read-only acceptance of the exact board-clock BIT/LTX; never programs hardware."""
import datetime
import hashlib
import json
import pathlib
import re

base = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-clock-20261209-03')
repo = pathlib.Path('/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01')
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
artifact = lambda p: {'path': str(p), 'sha256': sha(p)}
stdout = (base / 'vivado.stdout.txt').read_text()
timing = (base / 'reports/timing.rpt').read_text()
drc = (base / 'reports/drc.rpt').read_text()
route = (base / 'reports/route.rpt').read_text()
properties = (base / 'reports/design_properties.txt').read_text()
row = re.search(r'WNS\(ns\)[^\n]*\n[^\n]*\n\s*([^\n]+)', timing)
if row is None:
    raise RuntimeError('Timing summary missing')
numbers = [float(s) for s in row.group(1).split()]
source = json.loads((base / 'source_snapshot.json').read_text())
source_match = all(hashlib.sha256((base / 'source' / f).read_text().replace('\r\n', '\n').encode()).hexdigest() == h
                   for f, h in source['source_sha256'].items())
checkpoint = json.loads((base / 'input_checkpoint.json').read_text())
checkpoint_match = sha(pathlib.Path(checkpoint['path'])) == checkpoint['sha256']
severe = re.findall(r'^\|[^|]+\|\s*(?:Error|Critical Warning)\s*\|.*$', drc, re.M)
route_errors = int(re.search(r'nets with routing errors[^:]*:\s*(\d+)', route).group(1))
pullnone = bool(re.search(r'^BITSTREAM.CONFIG.UNUSEDPIN\s+enum\s+false\s+Pullnone$', properties, re.M))
ready = ('AF_BOARD_CLOCK_FINAL_READY_NOT_PROGRAMMED' in stdout and source_match and checkpoint_match
         and all(numbers[n] >= 0 for n in [0, 4, 8]) and not severe and route_errors == 0 and pullnone)
data = {'schema': 1, 'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'candidate': str(base), 'status': 'READY_FOR_USER_APPROVAL' if ready else 'NOT_ACCEPTED',
        'tool': 'Vivado 2025.1', 'part': 'xcku5p-ffvb676-1-i', 'identity': 'AF000001',
        'pins': [{'name': 'SYS_CLK', 'package_pin': 'AB21', 'iostandard': 'LVCMOS18', 'direction': 'INPUT'}],
        'unused_pins': 'Pullnone', 'external_outputs': 0,
        'routed': {'wns_ns': numbers[0], 'whs_ns': numbers[4], 'wpws_ns': numbers[8], 'route_errors': route_errors,
                   'severe_drc_rows': severe, 'drc_warnings': '3 debug-hub LUT equation warnings; 1 no-routable-loads warning'},
        'source_match': source_match, 'input_checkpoint_verified': checkpoint_match,
        'artifacts': [artifact(base / f) for f in ['af_board_clock.bit', 'af_board_clock.ltx', 'source_snapshot.json',
                      'input_checkpoint.json', 'reports/design_properties.txt', 'reports/utilization.rpt', 'reports/timing.rpt',
                      'reports/route.rpt', 'reports/drc.rpt', 'vivado.stdout.txt']],
        'programming': {'performed': False, 'flash_write': False, 'approval_required': True,
                        'effect': 'Replace currently unknown SRAM configuration with clock observer; Flash stays untouched'},
        'limits': ['No board clock measurement until actual approved download and VIO samples',
                   'No 100G, GT, PCIe, DDR, Si5338 configuration or NIC driver actions',
                   'Original SRAM image unidentified; exact rollback file not established'],
        'history': [{'build': 'cx-board-clock-20261209-01', 'status': 'ROUTED_BIT_CREATED_NOT_PROGRAMMED',
                     'note': 'Parent logic/route; superseded by explicit unused-pin configuration in 03'},
                    {'build': 'cx-board-clock-20261209-02', 'status': 'STOPPED_BY_DESIGN_NAME_GUARD',
                     'note': 'Checkpoint NAME differs from top; corrected to inspect TOP in new directory 03'}]}
(repo / 'reports/board-clock-candidate-20261209.json').write_text(json.dumps(data, indent=2) + '\n')
print(json.dumps({'status': data['status'], 'routed': data['routed'], 'bit': data['artifacts'][0]}))
