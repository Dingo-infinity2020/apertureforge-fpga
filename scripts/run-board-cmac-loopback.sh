#!/usr/bin/env bash
# Run QSFP0 GT/CMAC PLL lock, reset, and internal loopback test in a fresh frozen directory on Ubuntu 81.
set -euo pipefail
umask 077
if [[ $# != 4 ]]; then
    echo 'Usage: run-board-cmac-loopback.sh candidate bit_sha ltx_sha port' >&2
    exit 2
fi
candidate=$1
bit_sha=$2
ltx_sha=$3
port=$4
work=$PWD
vivado_bin=/opt/amd/vivado-2025.1/2025.1/Vivado/bin
[[ $work == "$HOME"/apertureforge/build/cx-* && -f source_snapshot.json && ! -e status.txt ]]
[[ $port =~ ^31[0-9]{2}$ ]]
grep -qx AF_CMAC_LOOPBACK_CANDIDATE_READY "$candidate/vivado.stdout.txt"
printf '%s\n' RUNNING > status.txt
trap 'rc=$?; if (( rc != 0 )); then printf "FAILED %d\n" "$rc" > status.txt; fi' EXIT

python3 - "$port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    sock.bind(('127.0.0.1', int(sys.argv[1])))
PY

"$vivado_bin/hw_server" -s "TCP:127.0.0.1:$port" -p0 -I180 > hw_server.stdout.txt 2>&1 &
server_pid=$!
trap 'rc=$?; kill "$server_pid" 2>/dev/null || true; if (( rc != 0 )); then printf "FAILED %d\n" "$rc" > status.txt; fi' EXIT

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

vivado-2025.1 -mode batch -source "$work/source/tcl/board_cmac_loopback_test.tcl" \
    -tclargs "$candidate" "$work" "$bit_sha" "$ltx_sha" "localhost:$port" \
    > test.stdout.txt 2>&1
grep -qx AF_CMAC_LOOPBACK_TEST_COMPLETE test.stdout.txt
printf '%s\n' COMPLETE > status.txt
