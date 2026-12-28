"""Replay the raw SAC policy or demonstrate it with a periodic gait."""
import argparse
import os

import numpy as np
import torch

from sac import Policy, Walk, evaluate


def assisted_targets(step, action):
    # LF, LB, RF, RB. Diagonal pairs move together at one cycle per second.
    phase = 2 * np.pi * (step % 10) / 10 + np.array([0, np.pi, np.pi, 0])
    thigh = 0.33 * (1 - np.cos(phase))
    foot = 0.40 * (1 - np.cos(phase - 2.7))
    pattern = np.column_stack((thigh, foot)).flatten()
    return -1 + pattern + 0.1 * (action + 1)


class AssistedWalk(Walk):
    def step(self, action):
        return super().step(assisted_targets(self.step_count, action))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint")
    parser.add_argument("--raw", action="store_true", help="disable the periodic gait")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    policy = Policy()
    policy.load_state_dict(torch.load(args.checkpoint, weights_only=True, map_location="cpu"))
    policy.cuda().eval()
    print("CUDA policy:", torch.cuda.get_device_name(0))
    print("Mode:", "raw SAC" if args.raw else "assisted (periodic gait + SAC adjustment)")
    task = Walk if args.raw else AssistedWalk
    env = task("DIRECT" if args.headless else "GUI")
    if env.viewer:
        env.viewer.cam.azimuth = 160
    evaluate(env, policy, 150)
    torch.cuda.synchronize()
    if env.viewer:
        # Dedicated WSL replay process: skip native viewer teardown, which
        # crashes on this host even after a successful run.
        os._exit(0)


if __name__ == "__main__":
    main()
