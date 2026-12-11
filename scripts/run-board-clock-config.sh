#!/usr/bin/env bash
# Run in a fresh frozen apply directory on Ubuntu 81.
set -euo pipefail
umask 077
if [[ $# != 6 ]]; then
    echo 'Usage: run-board-clock-config.sh candidate simulation bit_sha ltx_sha plan_sha port' >&2
    exit 2
fi
candidate=$1
simulation=$2
bit_sha=$3
ltx_sha=$4
plan_sha=$5
port=$6
work=$PWD
vivado_bin=/opt/amd/vivado-2025.1/2025.1/Vivado/bin
[[ $work == "$HOME"/apertureforge/build/cx-* && -f source_snapshot.json && ! -e status.txt ]]
[[ $port =~ ^31[0-9]{2}$ ]]
grep -qx AF_CLOCK_CONFIG_CANDIDATE_READY "$candidate/vivado.stdout.txt"
grep -qx 'PASS i2c_readonly_checks=10 completed_slave_transactions=7' "$simulation/sim-readonly.txt"
grep -qx 'PASS write_ack=1 write_nack=1' "$simulation/sim-write.txt"
cmp "$candidate/source/rtl/i2c_register_readonly.sv" "$simulation/source/rtl/i2c_register_readonly.sv"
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
vivado-2025.1 -mode batch -source "$work/source/tcl/board_clock_config_apply.tcl" \
    -tclargs "$candidate" "$work" "$bit_sha" "$ltx_sha" "$plan_sha" "localhost:$port" \
    > apply.stdout.txt 2>&1
grep -qx AF_CLOCK_CONFIG_CAPTURE_COMPLETE apply.stdout.txt
node "$work/source/scripts/check-board-refclk.mjs" reference_windows.tsv > clk0_result.json
printf '%s\n' COMPLETE > status.txt
