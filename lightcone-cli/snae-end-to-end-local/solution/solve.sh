#!/bin/bash
# Scripted reference solution (oracle). The verifier must score exactly 1.0.
set -euo pipefail
SOLUTION="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${PROJECT:-/root/snae}"

# 1. Measure each recipe's peak memory, then declare one CPU and more memory
#    than any of them used.
work=$(mktemp -d)
peak_mb() { # peak_mb OUTPUT COMMAND...
  /usr/bin/time -f %M -o "$work/$1.kb" "${@:2}" > /dev/null
  echo $(($(cat "$work/$1.kb") * 1024 / 1000000))
}
data=data/SCPUnion2.1_mu_vs_z.txt
fit=$(peak_mb best_fit .venv/bin/python scripts/fit.py --data $data --output "$work/fit.json" \
  --optimizer nelder_mead --error-model stat_and_sys --redshift-cut z_min_001)
hubble=$(peak_mb hubble_diagram .venv/bin/python scripts/plot_hubble.py \
  --data $data --fit "$work/fit.json" --output "$work/hubble.png")
residuals=$(peak_mb residuals .venv/bin/python scripts/plot_residuals.py \
  --data $data --fit "$work/fit.json" --output "$work/residuals.png")
git apply "$SOLUTION/requests.patch"

# 2. bootstrap_intervals asks for 8 CPUs and 8 GB (7.45 GiB): compare with
#    what lc offers here, whose memory is in GiB.
lc compute resources --json | jq \
  --argjson fit "$fit" --argjson hubble "$hubble" --argjson residuals "$residuals" '
  .offers[0].resources as $machine
  | [("cpus" | select($machine.cpus < 8)), ("memory" | select($machine.memory < 7.45))] as $too_small
  | {peak_memory_mb: {best_fit: $fit, hubble_diagram: $hubble, residuals: $residuals},
     bootstrap_intervals: {fits_this_machine: ($too_small == []), too_small: $too_small}}
  ' > compute-report.json

# 3. Commit (lc refuses a dirty tree), then make best_fit alone.
git add astra.yaml compute-report.json
git commit -q -m "Declare what the recipes need"
lc compute launch --wait
lc materialize local best_fit
lc compute down local
