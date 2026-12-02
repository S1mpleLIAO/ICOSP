"""Authenticated, bounded CPU sessions for the parametric four-wheel chassis."""
from math import atan2, cos, degrees, hypot, radians, sin
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import uuid4
import xml.etree.ElementTree as ET

from fastapi import APIRouter, Request, Response
import mujoco as mj
import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from .router import FLAT
from .scene_objects import SceneState, add_objects
from .terrain import BLOCKS, Terrain, display_blocks, terrain_blocks
from .wheel_spec import WHEELS, wheel_dimensions

router = APIRouter(prefix="/robotics/wheels")
SESSION_TTL = 900
sessions = {}
registry = Lock()


class Instance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body_id: str = Field(min_length=1, max_length=128)
    world_id: str = Field(min_length=1, max_length=128)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["forward", "backward", "left", "right", "brake", "wheel", "goal"]
    wheel: Literal[0, 1, 2, 3] = 0


def vector(values):
    return " ".join(format(float(value), ".12g") for value in values)


def make_model(dims, world, *, objects=None):
    d = dims
    radius = d["wheel_radius"]
    tire_width = min(.55 * radius, d["track"] - d["width"])
    xyz = world["position"]
    heading = radians(world["yaw"])
    root = ET.Element("mujoco", model="reviewed_four_wheel_chassis")
    ET.SubElement(root, "option", timestep=".002", integrator="implicitfast", cone="elliptic")
    scene = ET.SubElement(root, "worldbody")
    ET.SubElement(scene, "geom", name="floor", type="plane", size="0 0 .03", friction=".85 .005 .0001")
    blocks = terrain_blocks(world)
    for i, (pos, size) in enumerate(blocks):
        ET.SubElement(scene, "geom", name=f"obstacle_{i}", type="box", pos=vector(pos), size=vector(size))
    mount_z = -d["height"] / 2
    start_z = xyz[2] + radius - mount_z
    if xyz[2] < -0.001:
        raise ValueError("此世界的初始 Z 偏移使轮子进入地面，请选择非负 Z 偏移的世界")
    base = ET.SubElement(scene, "body", name="base", pos=vector((xyz[0], xyz[1], start_z)),
                         quat=vector((cos(heading / 2), 0, 0, sin(heading / 2))))
    ET.SubElement(base, "freejoint")
    ET.SubElement(base, "geom", name="chassis", type="box",
                  size=vector(d[key] / 2 for key in ("length", "width", "height")), mass=str(d["mass"]))
    drives = ET.SubElement(root, "actuator")
    mounts = []
    # Select a wheel torque relative to the reviewed mass; controls are rad/s.
    torque = (d["mass"] + 4 * d["wheel_mass"]) * 9.81 * radius / 2
    for i, name in enumerate(WHEELS):
        x = d["wheelbase"] / 2 * (1 if i < 2 else -1)
        y = d["track"] / 2 * (1 if i % 2 == 0 else -1)
        mounts.append([x, y, mount_z])
        wheel = ET.SubElement(base, "body", name=name + "_link", pos=vector(mounts[-1]))
        ET.SubElement(wheel, "joint", name=name, type="hinge", axis="0 1 0")
        ET.SubElement(wheel, "geom", name=name + "_tire", type="cylinder",
                      size=vector((radius, tire_width / 2)), quat=".707106781186548 .707106781186548 0 0",
                      mass=str(d["wheel_mass"]), friction=".85 .005 .0001")
        ET.SubElement(drives, "velocity", joint=name, kv=str(torque / 3),
                      forcerange=vector((-torque, torque)))
    spec = mj.MjSpec.from_string(ET.tostring(root, encoding="unicode"))
    if objects is None:
        objects = Terrain.model_validate(world).objects
    add_objects(spec, objects)
    model = spec.compile()
    geometry = dict(dimensions=d, mounts=mounts, tire_width=tire_width, wheels=WHEELS,
                    blocks=display_blocks(blocks), objects=[obj.model_dump() for obj in objects])
    return model, geometry


class WheelSession:
    def __init__(self, owner, config, world):
        self.owner = owner
        self.lock = Lock()
        self.seen = monotonic()
        objects = Terrain.model_validate(world).objects
        self.model, self.geometry = make_model(wheel_dimensions(config), world, objects=objects)
        self.data = mj.MjData(self.model)
        self.scene = SceneState(self.model, objects)
        self.heading = radians(world["yaw"])
        self.origin = self.model.qpos0[:2].copy()
        self.target = self.origin + np.array([cos(self.heading), sin(self.heading)])
        self.reset()

    def reset(self):
        mj.mj_resetData(self.model, self.data)
        mj.mj_forward(self.model, self.data)
        self.goal_elapsed = 0.
        self.goal_status = "idle"
        self.revision = 0

    def state(self):
        data = self.data
        w, x, y, z = data.qpos[3:7]
        yaw = atan2(2*(w*z + x*y), 1-2*(y*y + z*z))
        displacement = data.qpos[:2] - self.origin
        contacts = {int(g) for pair in data.contact.geom for g in pair}
        return dict(pose=data.qpos[:7].tolist(), angles=data.qpos[7:11].tolist(),
                    speeds=data.qvel[6:10].tolist(), speed=float(np.linalg.norm(data.qvel[:2])),
                    wheel_contacts=[self.model.geom(name + "_tire").id in contacts for name in WHEELS],
                    yaw=degrees(yaw), travel=float(displacement @ [cos(self.heading), sin(self.heading)]),
                    distance=float(np.linalg.norm(self.target-data.qpos[:2])), target=self.target.tolist(),
                    goal_status=self.goal_status, time=float(data.time), revision=self.revision,
                    **self.scene.sample(data))

    def step(self, command):
        radius = self.geometry["dimensions"]["wheel_radius"]
        rates = {"forward": (1,1,1,1), "backward": (-1,-1,-1,-1),
                 "left": (-1,1,-1,1), "right": (1,-1,1,-1), "brake": (0,0,0,0)}
        if command.mode == "goal":
            if self.goal_status in ("arrived", "timeout"):
                return self.state()
            self.goal_status = "running"
            # Slow down on approach and measure arrival after braking.
            remaining = self.target - self.data.qpos[:2]
            longitudinal = remaining @ [cos(self.heading), sin(self.heading)]
            distance = hypot(*remaining)
            speed = 0 if distance < .018 else np.clip(longitudinal * 2.5, -.35, .35)
            self.data.ctrl[:] = speed / radius
        else:
            self.goal_elapsed = 0.
            self.goal_status = "idle"
            if command.mode == "wheel":
                self.data.ctrl[:] = 0.
                self.data.ctrl[command.wheel] = 3.
            else:
                self.data.ctrl[:] = np.array(rates[command.mode]) * min(.4 / radius, 12.)
        mj.mj_step(self.model, self.data, nstep=40)
        mj.mj_forward(self.model, self.data)
        if not np.isfinite(self.data.qpos).all() or self.data.warning.number[4:].any():
            self.reset()
            raise ValueError("此组参数导致物理求解不稳定，已复位。请复核尺寸和质量")
        self.revision += 1
        if command.mode == "goal":
            self.goal_elapsed += .08
            if np.linalg.norm(self.data.qpos[:2] - self.target) <= .02 and np.linalg.norm(self.data.qvel[:2]) <= .025:
                self.goal_status = "arrived"
            elif self.goal_elapsed >= 15:
                self.goal_status = "timeout"
        return self.state()


def owner_id(request):
    with engine.connect() as conn:
        return current_session(conn, request)["user_id"]


def expire():
    cutoff = monotonic() - SESSION_TTL
    for key in [key for key, sim in sessions.items() if sim.seen < cutoff]:
        del sessions[key]


def owned(key, owner):
    expire()
    sim = sessions.get(key)
    if sim is None or sim.owner != owner:
        raise ApiError(404, "WHEEL_SESSION", "仿真会话已关闭或过期，请重新载入")
    sim.seen = monotonic()
    return sim


@router.post("/sessions", status_code=201)
def create(body: Instance, request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        args = dict(owner=owner, body=body.body_id, world=body.world_id)
        row = conn.execute(text("""SELECT name, version, config FROM robotics_body_draft
            WHERE owner=:owner AND id=:body AND config->>'status'='published'"""), args).first()
        if row is None:
            raise ApiError(404, "WHEEL_BODY", "找不到已发布的机体版本")
        world = FLAT if body.world_id == "flat" else conn.execute(text(
            "SELECT config FROM robotics_world WHERE owner=:owner AND id=:world"), args).scalar_one_or_none()
        if world is None:
            raise ApiError(404, "ROBOTICS_WORLD", "找不到此世界实例")
    with registry:
        expire()
        if len(sessions) >= 64 or sum(sim.owner == owner for sim in sessions.values()) >= 6:
            raise ApiError(429, "WHEEL_CAPACITY", "仿真会话已满，请关闭空闲视窗后重试")
        try:
            sim = WheelSession(owner, row.config, world)
        except ValueError as exc:
            raise ApiError(400, "WHEEL_MODEL", str(exc)) from exc
        key = uuid4().hex
        sessions[key] = sim
    return success(request, dict(id=key, name=row.name, version=row.version, world_id=body.world_id,
                                 engine="MuJoCo " + mj.__version__, geometry=sim.geometry, state=sim.state()))


@router.post("/sessions/{key}/step")
def step(key: str, body: Command, request: Request):
    owner = owner_id(request)
    with registry:
        sim = owned(key, owner)
    with sim.lock:
        try:
            return success(request, sim.step(body))
        except ValueError as exc:
            raise ApiError(400, "WHEEL_MODEL", str(exc)) from exc


@router.post("/sessions/{key}/reset")
def reset(key: str, request: Request):
    owner = owner_id(request)
    with registry:
        sim = owned(key, owner)
    with sim.lock:
        sim.reset()
        return success(request, sim.state())


@router.delete("/sessions/{key}", status_code=204)
def close(key: str, request: Request):
    owner = owner_id(request)
    with registry:
        owned(key, owner)
        del sessions[key]
    return Response(status_code=204)
