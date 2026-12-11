"""Single approved SRAM download of candidate 03, then read-only clock capture.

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
build = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-clock-program-20261209-01')
candidate = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-clock-20261209-03')
expected = {
    'af_board_clock.bit': 'b9fcf84e9623df664415a43b98580bdbfe2160749dc0dc3f605855b30e6e06d7',
    'af_board_clock.ltx': '48171fd31fd2b62474d952880a6fb392b933c384ff9b0de6697b936fbab92273',
}
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
if sys.argv[1:] == ['--start']:
    for name, digest in expected.items():
        if sha(candidate / name) != digest:
            raise RuntimeError('Approved artifact changed: ' + name)
    build.mkdir()
    files = ['scripts/run-board-clock-program.py', 'tcl/board_clock_program.tcl']
    for name in files:
        p = build / 'source' / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((root / name).read_bytes().replace(b'\r\n', b'\n'))
    subprocess.run(['node', str(root / 'scripts/phase2-snapshot.mjs'), str(build), *files], cwd=root, check=True)
    (build / 'approved_candidate.json').write_text(json.dumps({'candidate': str(candidate), 'sha256': expected,
                'authorization': 'User explicitly allowed candidate 03 SRAM download and counter reads on 2026-12-09',
                'flash_write': False}, indent=2) + '\n')
    child = subprocess.Popen([sys.executable, str(build / 'source/scripts/run-board-clock-program.py'), '--worker'],
                             cwd=build, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    print(json.dumps({'worker_pid': child.pid, 'build': str(build)}))
elif sys.argv[1:] == ['--worker']:
    status = build / 'job_status.json'
    if status.exists():
        raise RuntimeError('Fresh worker required')
    state = {'started_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'scope': 'SINGLE_APPROVED_SRAM_CLOCK_OBSERVATION',
             'program_attempts': 1, 'flash_written': False}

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
        test.bind(('127.0.0.1', 3123))
        test.close()
        with open(build / 'hw_server.stdout.txt', 'xb') as out, open(build / 'hw_server.stderr.txt', 'xb') as err:
            server = subprocess.Popen(['/opt/amd/vivado-2025.1/2025.1/Vivado/bin/hw_server', '-s', 'TCP:127.0.0.1:3123', '-p0', '-I180'],
                                      cwd=build, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        record(status='RUNNING', phase='server_start', hw_server_pid=server.pid, hw_server_port=3123)
        for attempt in range(50):
            try:
                with socket.create_connection(('127.0.0.1', 3123), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError('Own hw_server did not start')
        with open(build / 'vivado.stdout.txt', 'xb') as out, open(build / 'vivado.stderr.txt', 'xb') as err:
            p = subprocess.Popen(['/usr/local/bin/vivado-2025.1', '-mode', 'batch', '-source', str(build / 'source/tcl/board_clock_program.tcl'),
                                  '-tclargs', str(candidate), str(build), expected['af_board_clock.bit'], expected['af_board_clock.ltx']],
                                 cwd=build, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            record(status='RUNNING', phase='program_and_capture', phase_pid=p.pid)
            code = p.wait()
        log = (build / 'vivado.stdout.txt').read_text(errors='replace')
        programmed = 'AF_BOARD_CLOCK_SRAM_PROGRAMMED' in log
        if code != 0 or 'AF_BOARD_CLOCK_OBSERVED_PASS' not in log:
            record(sram_program_completed=programmed)
            raise RuntimeError('Program/capture failed; inspect logs; DO NOT automatically program again')
        record(status='COMPLETE', phase='done', phase_pid=None, sram_program_completed=True, clock_observation_pass=True)
    except Exception as exc:
        record(status='FAILED', error=str(exc), phase_pid=None)
        raise
else:
    raise SystemExit('Use --start or --worker')
