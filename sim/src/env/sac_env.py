"""SAC task using the same robot and physics as the DDPG demo."""
import time

import numpy as np
import pybullet as p

from quadruped_env import QuadrupedEnv


def score(delta, height, rpy, change, fallen):
    """Per 0.1 s control interval, in metres and radians. Forward is -Y."""
    roll, pitch, yaw = rpy
    return {
        "progress": np.clip(-delta[1] / 0.006, -2, 2),
        "drift": -0.4 * abs(delta[0]) / 0.006,
        "height": -0.08 * ((height - 0.0522) / 0.01) ** 2,
        "tilt": -0.05 * (roll**2 + pitch**2) / 0.1**2,
        "heading": -0.08 * (yaw / 0.1) ** 2,
        "smoothness": -0.1 * np.mean(change**2),
        "upright": 0.0 if fallen else 0.25,
        "fall": -10.0 if fallen else 0.0,
    }


class Walk(QuadrupedEnv):
    def position(self):
        return np.array(p.getBasePositionAndOrientation(self.robot)[0])

    def observation(self):
        height = (self.position()[2] - 0.0522) / 0.01
        return np.concatenate((self._get_obs(), [height], self.previous)).astype(np.float32)

    def reset(self):
        super().reset()
        self.previous = np.full(8, -1.0)
        self.start = self.position()
        return self.observation()

    def step(self, action, *, ddpg=False):
        # -1 is neutral and +1 fully flexed on both mirrored sides.
        fraction = action.copy() if ddpg else (np.clip(action, -1, 1) + 1) * 0.5
        if ddpg:
            action = 2 * fraction - 1
        limits = np.where(np.array(self.upper_lims) > 0, self.upper_lims, self.lower_lims)
        targets = fraction * limits
        if ddpg:
            # Match the original in-place float32 scaling exactly.
            targets = np.array([a * limit for a, limit in zip(fraction, limits)], dtype=np.float32)
        before = self.position()
        p.setJointMotorControlArray(self.robot, self.pos_array, self.mode, targets)
        for _ in range(24):
            p.stepSimulation()
            if self.render_mode == "GUI":
                time.sleep(1 / 240)
        self.step_count += 1
        pos = self.position()
        rpy = p.getEulerFromQuaternion(p.getBasePositionAndOrientation(self.robot)[1])
        fallen = bool(pos[2] < 0.0455 or np.any(np.abs(rpy) > [0.3, 0.2, 0.2]))
        terms = score(pos - before, pos[2], rpy, action - self.previous, fallen)
        self.previous = action.copy()
        return self.observation(), float(sum(terms.values())), fallen, self.step_count >= self.total_steps, terms
