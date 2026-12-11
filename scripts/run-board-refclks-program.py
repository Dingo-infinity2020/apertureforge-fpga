"""Continued board-verification SRAM download: passive AF000002 reference clocks.

No retry, flash commands, root operations or process termination. Long program
and capture phases run detached and retain their original logs and status.
"""
import datetime
import hashlib
import json
import pathlib
import socket
import subprocess
import sys
import time

root = pathlib.Path(__file__).resolve().parents[1]
build = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-refclk-program-20261209-02')
candidate = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-refclk-20261209-02')
expected = {
    'af_board_refclks.bit': 'bd70e7eb336c49cc3f7cbf58f58902e6906ad585f747637010fcda2761761cb1',
    'af_board_refclks.ltx': 'd7d034e9ea61ed21c427e8be20e6c1822c74370134a67464a31ed9e0ad39b78c',
}
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
if sys.argv[1:] == ['--start']:
    for name, digest in expected.items():
        if sha(candidate / name) != digest:
            raise RuntimeError('Approved artifact changed: ' + name)
    build.mkdir()
    files = ['scripts/run-board-refclks-program.py', 'tcl/board_refclks_program.tcl']
    for name in files:
        p = build / 'source' / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((root / name).read_bytes().replace(b'\r\n', b'\n'))
    subprocess.run(['node', str(root / 'scripts/phase2-snapshot.mjs'), str(build), *files], cwd=root, check=True)
    (build / 'approved_candidate.json').write_text(json.dumps({'candidate': str(candidate), 'sha256': expected,
                'authorization': 'User requested continued board verification on 2026-12-09 and stated no 100G cable. This input-only reference-clock SRAM measurement proceeds within that continuation scope; no separate candidate-specific reply is claimed.',
                'flash_write': False}, indent=2) + '\n')
    child = subprocess.Popen([sys.executable, str(build / 'source/scripts/run-board-refclks-program.py'), '--worker'],
                             cwd=build, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    print(json.dumps({'worker_pid': child.pid, 'build': str(build)}))
elif sys.argv[1:] == ['--worker']:
    status = build / 'job_status.json'
    if status.exists():
        raise RuntimeError('Fresh worker required')
    state = {'started_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'scope': 'CONTINUED_PASSIVE_REFERENCE_CLOCK_OBSERVATION',
             'maximum_program_attempts': 1, 'flash_written': False}

    def record(**extra):
        state.update(extra)
        state['observed_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        tmp = status.with_suffix('.tmp')
        tmp.write_text(json.dumps(state, indent=2) + '\n')
        tmp.replace(status)

    try:
        for name, digest in expected.items():
            if sha(candidate / name) != digest:
                raise RuntimeError('Artifact changed before programming')
        test = socket.socket()
        test.bind(('127.0.0.1', 3125))
        test.close()
        with open(build / 'hw_server.stdout.txt', 'xb') as out, open(build / 'hw_server.stderr.txt', 'xb') as err:
            server = subprocess.Popen(['/opt/amd/vivado-2025.1/2025.1/Vivado/bin/hw_server', '-s', 'TCP:127.0.0.1:3125', '-p0', '-I180'],
                                      cwd=build, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        record(status='RUNNING', phase='server_start', hw_server_pid=server.pid, hw_server_port=3125)
        for attempt in range(50):
            try:
                with socket.create_connection(('127.0.0.1', 3125), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError('Own hw_server did not start')
        with open(build / 'vivado.stdout.txt', 'xb') as out, open(build / 'vivado.stderr.txt', 'xb') as err:
            p = subprocess.Popen(['/usr/local/bin/vivado-2025.1', '-mode', 'batch', '-source', str(build / 'source/tcl/board_refclks_program.tcl'),
                                  '-tclargs', str(candidate), str(build), expected['af_board_refclks.bit'], expected['af_board_refclks.ltx']],
                                 cwd=build, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            record(status='RUNNING', phase='program_and_capture', phase_pid=p.pid)
            code = p.wait()
        log = (build / 'vivado.stdout.txt').read_text(errors='replace')
        programmed = any(line.strip() == 'AF_REFCLK_SRAM_PROGRAMMED' for line in log.splitlines())
        if code != 0 or not any(line.strip() == 'AF_REFCLK_OBSERVATION_COMPLETE' for line in log.splitlines()):
            record(sram_program_completed=programmed)
            raise RuntimeError('Program/capture failed; inspect logs; DO NOT automatically program again')
        record(status='COMPLETE', phase='done', phase_pid=None, sram_program_completed=True, observation_completed=True)
    except Exception as exc:
        record(status='FAILED', error=str(exc), phase_pid=None)
        raise
else:
    raise SystemExit('Use --start or --worker')
