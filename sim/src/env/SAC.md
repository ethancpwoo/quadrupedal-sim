# MuJoCo SAC

Run from `sim/src/env` in an active Python 3.10 environment. Keep your CUDA
build of PyTorch installed for GPU training.

```bash
uv pip install -r requirements-mujoco.txt
python -B -m unittest test_sac
python -Bu sac.py train --device cuda --steps 2000 --warmup 256 --interval 500
python -B sac.py eval --horizon 150
python -B sac.py eval --gui --horizon 150
```

The short trial writes `sac_runs/mujoco/best.pt`. For a fresh 100,000-step run
use `./train_gpu.sh`. It requires CUDA and writes a separate timestamped run
under `sac_runs/mujoco/`. Use `--output PATH` on eval to load another policy.
Checkpoints are policy weights only. Training starts from scratch.
For the PyBullet implementation switch to the SAC branch.

## Physics and control

The original URDF and STL files are imported at runtime. A floating root
and a stationary ground plane replace the fixed base. Overlapping CAD parts
cannot collide with each other. The four zero-mass tips use a 1 g mass floor
and inertia is bounded below by 1e-8 kg m². These are simulation assumptions.
Hip and tip servos hold zero. Eight position commands use mirrored URDF joint
limits, with torque limited to 1 Nm. Servo gains and armature are estimates.
Chassis height and displacement use its centre of mass. The 26 inputs, eight
actions, reward and 150-decision horizon follow the SAC branch. Each decision
spans 50 MuJoCo steps at 2 ms each. MuJoCo runs on CPU. The networks and
replay buffer use GPU when requested. Friction and contact dynamics differ
between engines. Evaluate transferred weights before relying on them.

Forward is negative Y. Six millimetres per decision earns one point, capped at
two. Lateral motion, height error, attitude and command changes incur costs.
A step earns 0.25 for remaining upright or loses 10 on termination.
The evaluator labels a height below 45.5 mm or roll/pitch/yaw beyond
0.3/0.2/0.2 radians as fallen. Full episodes outrank truncated-by-fall runs,
then higher total reward wins. A normal time limit still bootstraps.

## Assisted replay

`python -Bu replay_mujoco.py sac_runs/mujoco/best.pt` runs a hand-tuned
1 Hz diagonal leg pattern plus a small SAC adjustment on CUDA. The pattern
supplies the stride. The checkpoint was trained without assistance. Use
`--raw` for an unmodified policy evaluation or `--headless` to skip the GUI.
Assisted results are separate from training scores.
