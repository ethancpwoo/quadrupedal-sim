"""MuJoCo walking task with the original SAC reward."""
import time
from pathlib import Path

import mujoco as mj
import numpy as np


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


def build_model():
    folder = Path(__file__).resolve().parents[1] / "robot"
    xml = (folder / "robot.urdf").read_text().replace("package:///", f"{folder}/")
    xml = xml.replace('<link name="chassis">',
                      '<link name="world"/><joint name="root" type="floating">'
                      '<parent link="world"/><child link="chassis"/></joint><link name="chassis">')
    spec = mj.MjSpec.from_string(xml)
    spec.compiler.boundmass = 0.001  # four massless tips in the CAD export
    spec.compiler.boundinertia = 1e-8
    spec.option.timestep = 0.002
    spec.option.integrator = mj.mjtIntegrator.mjINT_IMPLICITFAST
    # Match the original ground-only collisions, excluding overlapping CAD parts.
    for geom in spec.geoms:
        geom.contype, geom.conaffinity = 1, 2
    spec.add_texture(name="tiles", type=mj.mjtTexture.mjTEXTURE_2D,
                     builtin=mj.mjtBuiltin.mjBUILTIN_CHECKER, width=128, height=128,
                     rgb1=[0.32, 0.40, 0.48], rgb2=[0.42, 0.51, 0.58])
    floor = spec.add_material(name="floor", texuniform=True, texrepeat=[5, 5])
    floor.textures[mj.mjtTextureRole.mjTEXROLE_RGB] = "tiles"
    spec.worldbody.add_light(pos=[0, 0, 1], dir=[0, 0, -1], type=mj.mjtLightType.mjLIGHT_DIRECTIONAL)
    spec.worldbody.add_geom(type=mj.mjtGeom.mjGEOM_PLANE, size=[0, 0, 0.05],
                            contype=2, conaffinity=1, material="floor")
    for joint in spec.joints:
        if joint.name == "root":
            continue
        joint.armature = 0.00005
        servo = spec.add_actuator(name=joint.name, target=joint.name,
                                  trntype=mj.mjtTrn.mjTRN_JOINT,
                                  forcelimited=True, forcerange=[-1, 1])
        servo.set_to_position(kp=2, kv=0.025)
    return spec.compile()


class Walk:
    total_steps = 150

    def __init__(self, render_mode):
        self.model = m = build_model()
        self.data = d = mj.MjData(m)
        names = [f"{part}_{leg}" for leg in ("leftfront", "leftback", "frontright", "backright")
                 for part in ("thigh", "foot")]
        self.act = [m.actuator(n).id for n in names]
        self.q = [m.joint(n).qposadr[0] for n in names]
        self.low, self.high = np.array([m.joint(n).range for n in names]).T
        self.limits = self.low + self.high
        d.qpos[2] = 0.0585
        mj.mj_step(m, d, nstep=500)
        self.initial = d.qpos.copy(), d.qvel.copy()
        self.viewer = None
        if render_mode == "GUI":
            from mujoco.viewer import launch_passive
            self.viewer = launch_passive(m, d)
            self.viewer.cam.distance = 0.38
            self.viewer.cam.elevation = -20

    def close(self):
        if self.viewer:
            self.viewer.close()

    def position(self):
        return self.data.body("chassis").xipos.copy()

    def orientation(self):
        r = self.data.body("chassis").xmat.reshape(3, 3)
        return np.array([np.arctan2(r[2, 1], r[2, 2]), np.arcsin(np.clip(-r[2, 0], -1, 1)),
                         np.arctan2(r[1, 0], r[0, 0])])

    def observation(self):
        vel = np.zeros(6)
        mj.mj_objectVelocity(self.model, self.data, mj.mjtObj.mjOBJ_BODY,
                             self.model.body("chassis").id, vel, 0)
        joints = 2 * (self.data.qpos[self.q] - self.low) / (self.high - self.low) - 1
        return np.concatenate((joints, self.orientation() / 0.1745, vel[3:] / 0.06,
                               vel[:3] / 1.5, [(self.position()[2] - 0.0522) / 0.01],
                               self.previous)).astype(np.float32)

    def reset(self):
        mj.mj_resetData(self.model, self.data)
        self.data.qpos[:], self.data.qvel[:] = self.initial
        mj.mj_forward(self.model, self.data)
        self.previous = np.full(8, -1.0)
        self.start = self.position()
        self.step_count = 0
        return self.observation()

    def step(self, action):
        action = np.clip(action, -1, 1)
        self.data.ctrl[self.act] = (action + 1) * 0.5 * self.limits
        before = self.position()
        for _ in range(5 if self.viewer else 1):
            mj.mj_step(self.model, self.data, nstep=10 if self.viewer else 50)
            if self.viewer:
                self.viewer.cam.lookat[:] = self.position()
                self.viewer.sync()
                time.sleep(0.02)
        mj.mj_forward(self.model, self.data)
        self.step_count += 1
        pos, rpy = self.position(), self.orientation()
        fallen = bool(pos[2] < 0.0455 or np.any(np.abs(rpy) > [0.3, 0.2, 0.2]))
        terms = score(pos - before, pos[2], rpy, action - self.previous, fallen)
        self.previous = action.copy()
        return self.observation(), float(sum(terms.values())), fallen, self.step_count >= self.total_steps, terms
