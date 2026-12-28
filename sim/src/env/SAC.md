# Soft Actor-Critic walking experiment

Run from `sim/src/env` with the project's Python environment active.
Training defaults to CUDA when available. Evaluation defaults to CPU. The implementation uses PyTorch, NumPy and PyBullet. No ROS or GPU is needed.

```bash
python -B -m unittest test_sac
python -B sac.py ddpg
python -B sac.py train --steps 2000 --warmup 256 --interval 500
python -B sac.py eval
python -B sac.py eval --gui --horizon 150
```

Both evaluation modes default to the original 40 decisions (4 seconds).
Use `--horizon 150` for a full episode. A fall ends either run early.
The DDPG mode replays the saved target actor, with its original scaling,
and scores it using the same reward as SAC.

Training starts from scratch. For a longer run use
`python -B sac.py train --steps 100000 --output sac_runs/long.pt`.
Pass the same output path to eval. Each run overwrites its selected path.
Files contain inference weights only. The default seed is 0.
At each evaluation interval training resets the simulator and begins a new rollout.
A full 150-step rollout ranks above a failed rollout, then total reward breaks ties.
For comparisons use several seeds and report distance, drift and survival separately.

## Task

The policy receives the original 17 observations, normalized height and eight
previous motor commands. A tanh Gaussian produces eight independent bounded
targets, mirrored by side. Each is held for 24 physics ticks. The learner uses
twin critics, slowly updated target critics, learned entropy temperature and
uniform replay. Time limits bootstrap and physical failures do not.

Forward is negative Y. Six millimetres per decision earns one point, capped at
two to limit rewards for sudden lunges. Absolute sideways travel costs 0.4 per
six millimetres. Upright steps earn 0.25 and a fall costs 10. Quadratic costs
discourage height error relative to 52.2 mm, roll, pitch, yaw and abrupt command
changes. These are initial tuning choices. Command changes measure smoothness,
not mechanical energy. Inspect the gait visually before interpreting movement
as walking. The task does not directly penalize foot sliding.

## GPU run

Run `./train_gpu.sh` from this directory in a GPU-enabled terminal with the
project environment active. It requires CUDA, prints the GPU name and first
update devices, and saves logs and the best policy under a timestamped
`sac_runs/gpu-*` folder. This starts a fresh 100,000-step run with 1,000
random actions and evaluation every 2,000 steps. PyBullet physics uses CPU.
Use `--device cuda` on direct CLI calls to require GPU execution.
