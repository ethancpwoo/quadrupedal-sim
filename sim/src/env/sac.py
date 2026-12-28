"""Soft Actor-Critic for eight continuous leg commands."""
import argparse
import math
from copy import deepcopy
from pathlib import Path

import numpy as np
import pybullet as p
import torch
from torch import nn
from torch.nn import functional as F

from sac_env import Walk


def network(inputs, outputs):
    return nn.Sequential(nn.Linear(inputs, 128), nn.ReLU(), nn.Linear(128, 128),
                         nn.ReLU(), nn.Linear(128, outputs))


class Policy(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = network(26, 16)

    def forward(self, obs, deterministic=False):
        mean, log_std = self.net(obs).chunk(2, dim=-1)
        if deterministic:
            return mean.tanh()
        dist = torch.distributions.Normal(mean, log_std.clamp(-5, 2).exp())
        z = dist.rsample()
        # Stable log Jacobian of tanh, including saturated samples.
        log_det = 2 * (math.log(2) - z - F.softplus(-2 * z))
        return z.tanh(), (dist.log_prob(z) - log_det).sum(-1, keepdim=True)


class SAC:
    def __init__(self, device="cpu"):
        self.policy = Policy().to(device)
        self.q = nn.ModuleList([network(34, 1) for _ in range(2)]).to(device)
        self.target = deepcopy(self.q).requires_grad_(False)
        self.log_alpha = torch.tensor(math.log(0.1), requires_grad=True, device=device)
        self.actor_opt = torch.optim.Adam(self.policy.parameters(), lr=3e-4)
        self.q_opt = torch.optim.Adam(self.q.parameters(), lr=3e-4)
        self.alpha_opt = torch.optim.Adam([self.log_alpha], lr=3e-4)

    @staticmethod
    def optimize(opt, loss):
        opt.zero_grad()
        loss.backward()
        opt.step()

    def update(self, batch):
        obs, act, reward, nxt, fallen = batch.split([26, 8, 1, 26, 1], dim=1)
        alpha = self.log_alpha.detach().exp()
        with torch.no_grad():
            a, logp = self.policy(nxt)
            x = torch.cat((nxt, a), 1)
            value = torch.minimum(self.target[0](x), self.target[1](x)) - alpha * logp
            # Time limits still bootstrap. Physical failures are terminal.
            target = reward + 0.99 * (1 - fallen) * value
        x = torch.cat((obs, act), 1)
        self.optimize(self.q_opt, sum(F.mse_loss(q(x), target) for q in self.q))

        self.q.requires_grad_(False)
        a, logp = self.policy(obs)
        x = torch.cat((obs, a), 1)
        q = torch.minimum(self.q[0](x), self.q[1](x))
        self.optimize(self.actor_opt, (alpha * logp - q).mean())
        self.q.requires_grad_(True)
        self.optimize(self.alpha_opt, -(self.log_alpha * (logp.detach() - 8)).mean())
        with torch.no_grad():
            for dest, src in zip(self.target.parameters(), self.q.parameters()):
                dest.lerp_(src, 0.005)


@torch.no_grad()
def evaluate(env, policy, steps, ddpg=False):
    obs = env.reset()
    total = 0
    for i in range(steps):
        x = torch.from_numpy(obs).to(next(policy.parameters()).device)
        action = policy(x[:17]) if ddpg else policy(x, deterministic=True)
        obs, reward, fallen, timeout, _ = env.step(action.cpu().numpy(), ddpg=ddpg)
        total += reward
        if fallen or timeout:
            break
    dx, dy, _ = env.position() - env.start
    print(f"steps={i+1} forward={-dy:.4f}m lateral={dx:.4f}m fallen={fallen} return={total:.3f}")
    return (not fallen, total)


def train(env, args):
    device = args.device
    agent = SAC(device)
    replay = torch.empty(100_000, 62, device=device)
    obs = env.reset()
    best = (False, -math.inf)
    for t in range(1, args.steps + 1):
        with torch.no_grad():
            action = (np.random.uniform(-1, 1, 8).astype(np.float32) if t <= args.warmup
                      else agent.policy(torch.from_numpy(obs).to(device))[0].cpu().numpy())
        nxt, reward, fallen, timeout, _ = env.step(action)
        replay[(t-1) % len(replay)] = torch.from_numpy(
            np.concatenate((obs, action, [reward], nxt, [fallen])).astype(np.float32))
        if t >= max(args.warmup, 128):
            indices = torch.randint(min(t, len(replay)), (128,), device=device)
            agent.update(replay[indices])
            if t == max(args.warmup, 128):
                if device == "cuda":
                    torch.cuda.synchronize()
                print(f"First update at {t}: actor={next(agent.policy.parameters()).device} "
                      f"critics={next(agent.q.parameters()).device} replay={replay.device}", flush=True)
        obs = env.reset() if fallen or timeout else nxt
        if t % args.interval == 0 or t == args.steps:
            print(f"training step={t} alpha={agent.log_alpha.exp().item():.4f}")
            result = evaluate(env, agent.policy, env.total_steps)
            if result > best:
                best = result
                torch.save(agent.policy.state_dict(), args.output)
            obs = env.reset()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["train", "eval", "ddpg"])
    parser.add_argument("--steps", type=int, default=100000)
    parser.add_argument("--warmup", type=int, default=1000)
    parser.add_argument("--interval", type=int, default=2000)
    parser.add_argument("--horizon", type=int, default=40)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", type=Path, default=Path("sac_runs/best.pt"))
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--device", choices=["cpu", "cuda"])
    args = parser.parse_args()
    if args.device is None:
        args.device = "cuda" if args.mode == "train" and torch.cuda.is_available() else "cpu"
    if args.device == "cuda":
        if not torch.cuda.is_available():
            parser.error("CUDA unavailable. Run in a GPU-enabled terminal. No CPU fallback.")
        torch.ones(1, device="cuda").square().item()
        print(f"GPU: {torch.cuda.get_device_name(0)}", flush=True)
    print(f"Neural networks: {args.device}, PyBullet: CPU", flush=True)
    if min(args.steps, args.interval, args.horizon) < 1 or args.warmup < 0:
        parser.error("Use positive counts and a nonnegative warmup.")
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    env = Walk("GUI" if args.gui else "DIRECT")
    try:
        if args.mode == "train":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            train(env, args)
        else:
            if args.mode == "ddpg":
                from models.actor import Actor
                policy, path = Actor(), "saved_models/actor_target.pt"
            else:
                policy, path = Policy(), args.output
            policy.load_state_dict(torch.load(path, weights_only=True, map_location="cpu"))
            evaluate(env, policy.to(args.device).eval(), args.horizon, args.mode == "ddpg")
    finally:
        p.disconnect()


if __name__ == "__main__":
    main()
