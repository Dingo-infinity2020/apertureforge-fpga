#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 3 ]; then
  echo "Usage: $0 <run_dir> <bit_path> <ltx_path> [port]" >&2
  exit 2
fi

RUN_DIR="$1"
BIT_PATH="$2"
LTX_PATH="$3"
PORT="${4:-3133}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

mkdir -p "$RUN_DIR"
HW_LOG="$RUN_DIR/hw_server.log"
VIVADO_LOG="$RUN_DIR/vivado_board_test.log"

if ! command -v hw_server >/dev/null 2>&1; then
  source /opt/amd/vivado-2025.1/2025.1/Vivado/settings64.sh
fi

hw_server -s "tcp::${PORT}" -L "$HW_LOG" >/dev/null 2>&1 &
HW_PID=$!
cleanup() {
  kill "$HW_PID" >/dev/null 2>&1 || true
  wait "$HW_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT

sleep 2
set +e
vivado-2025.1 -mode batch -nojournal -log "$VIVADO_LOG" \
  -source "$REPO_ROOT/tcl/board_core100g_base_test.tcl" \
  -tclargs "$RUN_DIR" "$BIT_PATH" "$LTX_PATH" "localhost:${PORT}"
RC=$?
set -e

if [ "$RC" -eq 0 ] && grep -q "AF_CORE100G_BASE_BOARD_TEST_COMPLETE" "$VIVADO_LOG"; then
  echo "COMPLETE" > "$RUN_DIR/status.txt"
else
  echo "FAILED $RC" > "$RUN_DIR/status.txt"
  exit 1
fi
