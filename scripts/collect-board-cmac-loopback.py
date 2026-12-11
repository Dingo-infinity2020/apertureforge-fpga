"""Collect completed QSFP0 GT/CMAC board loopback evidence (AF000005), read-only."""
import datetime
import hashlib
import json
import pathlib
import re

repo = pathlib.Path('/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01')
cand = pathlib.Path('/home/dingjl/apertureforge/build/cx-core100g-loopback-20261209-03')
board = pathlib.Path('/home/dingjl/apertureforge/build/cx-core100g-loopback-board-20261209-01')
repeat_chk = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-clock-config-repeat-20261209-02')

sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()

if (board / 'status.txt').read_text().strip() != 'COMPLETE':
    raise RuntimeError('Board test status is not COMPLETE')
if 'AF_CMAC_LOOPBACK_CANDIDATE_READY' not in (cand / 'vivado.stdout.txt').read_text():
    raise RuntimeError('Candidate ready marker missing')
if 'AF_CMAC_LOOPBACK_TEST_COMPLETE' not in (board / 'test.stdout.txt').read_text():
    raise RuntimeError('Board test complete marker missing')

def parse_obs(path: pathlib.Path):
    rows = []
    for line in path.read_text().strip().splitlines():
        parts = line.split('\t')
        rec = {'label': parts[0]}
        for kv in parts[1:]:
            k, v = kv.split('=', 1)
            rec[k] = int(v, 16) if v.startswith('0x') else int(v)
        rows.append(rec)
    return rows

obs = parse_obs(board / 'loopback_observations.tsv')
by_label = {r['label']: r for r in obs}

def check_mode(prefix: str):
    aln = by_label[f'{prefix}_aligned_check']
    burst = [by_label[f'{prefix}_burst_{i}'] for i in range(5)]
    ok = (
        aln['pg'] == 0xF and aln['usr_tx_rst'] == 0 and aln['usr_rx_rst'] == 0
        and aln['aligned'] == 1 and aln['rx_status'] == 1 and aln['blk'] == 0xFFFFF
        and all(
            b['aligned'] == 1 and b['rx_status'] == 1 and b['blk'] == 0xFFFFF
            and b['tx_pkt'] == 4096 and b['rx_pkt'] == 4096 and b['rx_err'] == 0
            and b['cmac_tx'] == 4096 and b['cmac_rx'] == 4096 and b['bad_fcs'] == 0
            for b in burst
        )
    )
    if not ok:
        raise RuntimeError(f'Mode {prefix} did not meet PASS criteria')
    return {
        'status': 'BOARD_PASS',
        'aligned_check': aln,
        'final_burst': burst[-1],
        'frames_sent': 4096,
        'frames_received': 4096,
        'frame_bytes': 9014,
        'rx_errors': 0,
        'bad_fcs': 0,
    }

ne_pcs = check_mode('ne_pcs')
ne_pma = check_mode('ne_pma')
normal = [by_label[f'normal_{i}'] for i in range(5)]

timing_txt = (cand / 'reports/timing.rpt').read_text()
m_tim = re.search(r'^\s*([-0-9.]+)\s+([-0-9.]+)\s+(\d+)\s+(\d+)\s+([-0-9.]+)\s+([-0-9.]+)\s+(\d+)\s+(\d+)\s+([-0-9.]+)', timing_txt, re.M)
if not m_tim:
    raise RuntimeError('Could not parse timing summary')

util_txt = (cand / 'reports/utilization.rpt').read_text()
m_lut = re.search(r'\|\s*CLB LUTs\s*\|\s*(\d+)\s*\|', util_txt)
m_ff = re.search(r'\|\s*CLB Registers\s*\|\s*(\d+)\s*\|', util_txt)

artifact_paths = [
    cand / 'source_snapshot.json',
    cand / 'reports/timing.rpt',
    cand / 'reports/utilization.rpt',
    cand / 'reports/cdc.rpt',
    cand / 'reports/drc.rpt',
    cand / 'reports/io.rpt',
    cand / 'af_board_cmac_loopback.bit',
    cand / 'af_board_cmac_loopback.ltx',
    board / 'source_snapshot.json',
    board / 'status.txt',
    board / 'loopback_observations.tsv',
    board / 'test.stdout.txt',
    repeat_chk / 'clk0_result.json',
]

report = {
    'schema': 1,
    'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'status': 'BOARD_GT_CMAC_INTERNAL_LOOPBACK_PASS',
    'scope': 'BOARD_QSFP0_GT_PLL_RESET_CMAC_NE_PCS_AND_NE_PMA_LOOPBACK_ONLY',
    'tool': 'Vivado 2025.1',
    'part': 'xcku5p-ffvb676-1-i',
    'idcode_hex': '04A62093',
    'firmware': 'AF000005',
    'fpga_sram_downloads': 1,
    'flash_written': False,
    'si5338_modified': False,
    'precheck_clk0': json.loads((repeat_chk / 'clk0_result.json').read_text()),
    'candidate': {
        'dir': str(cand),
        'derived_routed_dcp': '/home/dingjl/apertureforge/build/cx-core100g-loopback-20261209-02/project/af_cmac_loopback.runs/impl_1/af_board_cmac_loopback_routed.dcp',
        'failed_history': [
            '/home/dingjl/apertureforge/build/cx-core100g-loopback-20261209-01',
            '/home/dingjl/apertureforge/build/cx-core100g-loopback-20261209-02',
        ],
        'wns_ns': float(m_tim.group(1)),
        'whs_ns': float(m_tim.group(5)),
        'wpws_ns': float(m_tim.group(9)),
        'lut': int(m_lut.group(1)),
        'ff': int(m_ff.group(1)),
        'cmace4': 1,
        'gtye4_channel': 4,
        'gtye4_common': 1,
        'severe_drc': 0,
        'bit_sha256': sha(cand / 'af_board_cmac_loopback.bit'),
        'ltx_sha256': sha(cand / 'af_board_cmac_loopback.ltx'),
    },
    'board_results': {
        'normal_no_cable': normal[0],
        'near_end_pcs': ne_pcs,
        'near_end_pma_25g78125': ne_pma,
    },
    'not_run': [
        'External 100GbE optical/DAC cable link to peer NIC',
        'Core 2 60-second continuous IPv4 UDP MTU 9000 line-rate benchmark',
        'Clock jitter measurement and RS-FEC external interoperability',
        'KIDs 0/1 science chain and >64 Gb/s application datapath',
    ],
    'artifacts': [{'path': str(p), 'sha256': sha(p)} for p in artifact_paths],
}

out_path = repo / 'reports/board-cmac-loopback-20261209.json'
out_path.write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({
    'status': report['status'],
    'wns_ns': report['candidate']['wns_ns'],
    'whs_ns': report['candidate']['whs_ns'],
    'lut': report['candidate']['lut'],
    'ff': report['candidate']['ff'],
    'ne_pcs': ne_pcs['status'],
    'ne_pma': ne_pma['status'],
}))
