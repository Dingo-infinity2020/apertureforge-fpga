#!/usr/bin/env bash
# Run only on Ubuntu 81 in a fresh frozen capture directory.
set -euo pipefail
umask 077
if [[ $# -lt 5 || $# -gt 6 ]]; then
    echo 'Usage: run-board-clock-diagnostic.sh candidate bit_sha ltx_sha port capture|program-and-capture [expanded]' >&2
    exit 2
fi
candidate=$1
bit_sha=$2
ltx_sha=$3
port=$4
action=$5
profile=${6:-}
work=$PWD
vivado_bin=/opt/amd/vivado-2025.1/2025.1/Vivado/bin
[[ $work == "$HOME"/apertureforge/build/cx-* && -f source_snapshot.json ]]
[[ $port =~ ^31[0-9]{2}$ ]]
[[ $action == capture || $action == program-and-capture ]]
[[ -z $profile || ( $profile == expanded && $action == capture ) ]]
[[ ! -e status.txt && ! -e si5338_reads.tsv ]]
grep -qx AF_CLOCK_DIAGNOSTIC_CANDIDATE_READY "$candidate/vivado.stdout.txt"

printf 'RUNNING\n' > status.txt
trap 'rc=$?; if (( rc != 0 )); then printf "FAILED %d\n" "$rc" > status.txt; fi' EXIT
python3 - "$port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    sock.bind(('127.0.0.1', int(sys.argv[1])))
PY
"$vivado_bin/hw_server" -s "TCP:127.0.0.1:$port" -p0 -I180 > hw_server.stdout.txt 2>&1 &
server_pid=$!
ready=0
for ((attempt=0; attempt<50; attempt++)); do
    kill -0 "$server_pid"
    if (echo > "/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
        ready=1
        break
    fi
    sleep 0.2
done
[[ $ready == 1 ]]
vivado-2025.1 -mode batch -source "$work/source/tcl/board_clock_diagnostic_capture.tcl" \
    -tclargs "$candidate" "$work" "$bit_sha" "$ltx_sha" "localhost:$port" "$action" "$profile" \
    > capture.stdout.txt 2>&1
grep -qx AF_CLOCK_DIAGNOSTIC_CAPTURE_COMPLETE capture.stdout.txt
printf 'COMPLETE\n' > status.txt
