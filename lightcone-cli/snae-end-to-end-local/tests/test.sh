#!/bin/bash
# Verifier (runs as root after the agent). verify.py scores the project with
# lc's own Python, so requests are read by the same code that lc runs.
# Always exits 0: a scoring problem is a 0.0, not a crash.
LOGS="${LOGS_DIR:-/logs/verifier}"
mkdir -p "$LOGS"
cd "${PROJECT:-/root/snae}" || exit 0
/opt/uv-tools/lightcone-cli/bin/python "$(dirname "${BASH_SOURCE[0]}")/verify.py" "$LOGS" 2>&1 \
  | tee "$LOGS/verify.txt"
cp astra.yaml compute-report.json "$LOGS/" 2>/dev/null
exit 0
