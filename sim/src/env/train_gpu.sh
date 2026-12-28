#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python_bin="${VIRTUAL_ENV:-../../../../.venv-quadrupedal-sim}/bin/python"
run="sac_runs/mujoco/gpu-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$run"
echo "Run directory: $PWD/$run"
"$python_bin" -Bu sac.py train --device cuda --steps 100000 --output "$run/best.pt" 2>&1 | tee "$run/train.log"
"$python_bin" -Bu sac.py eval --device cuda --horizon 150 --output "$run/best.pt" 2>&1 | tee "$run/eval.log"
