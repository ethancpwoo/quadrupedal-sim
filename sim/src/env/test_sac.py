import unittest

import numpy as np
import torch

from sac import SAC
from sac_env import Walk, score


class TestSAC(unittest.TestCase):
    def test_reward(self):
        def reward(dx=0, dy=0, height=0.0522, angles=(0, 0, 0), change=0, fallen=False):
            return sum(score([dx, dy], height, angles, np.full(8, change), fallen).values())

        idle = reward()
        self.assertGreater(reward(dy=-0.006), idle)
        for cost in (reward(dx=0.006), reward(dy=0.006), reward(height=0.06),
                     reward(angles=(0.1, 0, 0)), reward(change=1)):
            self.assertLess(cost, idle)
        self.assertLess(reward(dy=-1, fallen=True), 0)

    def test_reset_and_timeout(self):
        env = Walk("DIRECT")
        self.addCleanup(env.close)
        env.total_steps = 1
        initial = env.reset()
        self.assertEqual(initial.shape, (26,))
        action = np.full(8, -1.0)
        _, _, fallen, timeout, terms = env.step(action)
        self.assertTrue(timeout)
        self.assertFalse(fallen)
        self.assertAlmostEqual(terms["progress"], -(env.position() - env.start)[1] / 0.006)
        np.testing.assert_allclose(env.reset(), initial)
        self.assertEqual(env.step_count, 0)

    def test_update(self):
        torch.set_num_threads(1)
        agent = SAC()
        batch = torch.randn(32, 62)
        batch[:, -1] = torch.arange(32) % 2
        action, logp = agent.policy(batch[:, :26])
        self.assertTrue((action.abs() <= 1).all())
        self.assertTrue(torch.isfinite(logp).all())
        params = [next(m.parameters()) for m in (agent.policy, *agent.q, *agent.target)]
        params.append(agent.log_alpha)
        before = [x.detach().clone() for x in params]
        agent.update(batch)
        for x, old in zip(params, before):
            self.assertTrue(torch.isfinite(x).all())
            self.assertFalse(torch.equal(x, old))

    @unittest.skipUnless(torch.cuda.is_available(), "requires CUDA")
    def test_cuda_update(self):
        agent = SAC("cuda")
        batch = torch.zeros(128, 62, device="cuda")
        agent.update(batch)
        torch.cuda.synchronize()
        for net in (agent.policy, agent.q, agent.target):
            self.assertTrue(all(x.is_cuda and torch.isfinite(x).all() for x in net.parameters()))
        self.assertTrue(agent.log_alpha.is_cuda)

    def test_mujoco_controls(self):
        env = Walk("DIRECT")
        self.addCleanup(env.close)
        env.reset()
        self.assertGreater(env.data.ncon, 0)
        self.assertAlmostEqual(env.model.body("chassis").mass[0], 0.31717, places=5)
        for _ in range(10):
            obs, _, fallen, _, _ = env.step(-np.ones(8))
            self.assertFalse(fallen)
            self.assertTrue(np.isfinite(obs).all())
        self.assertAlmostEqual(env.data.time, 1.0)
        env.step(np.ones(8))
        np.testing.assert_allclose(env.data.ctrl[env.act], [1.0472]*4 + [-1.0472]*4)
        env.reset()
        np.testing.assert_array_equal(env.data.ctrl, 0)
