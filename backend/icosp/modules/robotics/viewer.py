"""Session-authenticated E1 geometry and bounded CPU MuJoCo playback."""
from base64 import b64encode
from contextlib import contextmanager
from functools import cache
from io import BytesIO
from math import cos, radians, sin
import struct
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request, Response
import mujoco as mj
import numpy as np
from pydantic import Field

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from .motion import load_motion
from .scene_objects import SceneState, add_objects, is_dynamic
from .storage import asset_root, load_asset
from .terrain import BLOCKS, Environment, Terrain, display_blocks, terrain_blocks


router = APIRouter(prefix="/robotics/viewer")
MODEL_PATH = asset_root() / "mjcf/e1_24dof.xml"
MODEL_LOCK = Lock()
MAX_SIM_STEPS = 1000
TTL_SECONDS = 900
build_slot = BoundedSemaphore(1)
compute_slots = BoundedSemaphore(3)


@contextmanager
def admission(slot):
    if not slot.acquire(blocking=False):
        raise ApiError(429, "VIEWER_BUSY", "仿真资源正在使用，请稍后重试")
    try:
        yield
    finally:
        slot.release()


def _compile_model(custom_blocks=None, objects=()):
    spec = mj.MjSpec.from_file(str(MODEL_PATH))
    if custom_blocks is None:
        # The original two movable barriers support both preset worlds with one model.
        for index, (position, size) in enumerate(BLOCKS):
            body = spec.worldbody.add_body(name=f"icosp_barrier_{index}", mocap=True, pos=position)
            body.add_geom(type=mj.mjtGeom.mjGEOM_BOX, size=size, rgba=[0.73, 0.46, 0.25, 1])
    else:
        for index, (position, size) in enumerate(custom_blocks):
            spec.worldbody.add_geom(name=f"terrain_{index}", type=mj.mjtGeom.mjGEOM_BOX,
                                    pos=position, size=size, rgba=[0.73, 0.46, 0.25, 1])
    add_objects(spec, objects)
    model = spec.compile()
    expected_nq = 31 + 7 * sum(is_dynamic(obj) for obj in objects)
    if (model.nq != expected_nq or model.nu != 24
            or not np.array_equal(model.actuator_trnid[:, 0], np.arange(1, 25))):
        raise RuntimeError("E1 模型与动作接口不匹配")
    return model


@cache
def _load_model():
    return _compile_model()


def get_model(custom_blocks=None, objects=()):
    # Keep the preset model shared. Custom geometry belongs to its bounded session.
    with MODEL_LOCK:
        try:
            return _load_model() if custom_blocks is None else _compile_model(custom_blocks, objects)
        except (ValueError, OSError, RuntimeError) as exc:
            raise ApiError(503, "VIEWER_MODEL", "E1 模型暂时无法加载") from exc


def authenticate(request):
    with engine.connect() as conn:
        return current_session(conn, request)["user_id"]


def compact_mesh(model, idx):
    # Cluster nearby CAD vertices at 2 mm for network display only. MuJoCo
    # continues to use the original model, including its full collision mesh.
    start = model.mesh_vertadr[idx]
    vertices = model.mesh_vert[start:start + model.mesh_vertnum[idx]]
    start = model.mesh_faceadr[idx]
    faces = model.mesh_face[start:start + model.mesh_facenum[idx]]
    _, representatives, remap = np.unique(np.rint(vertices / .002).astype(np.int32),
                                           axis=0, return_index=True, return_inverse=True)
    triangles = remap[faces]
    a, b, c = triangles.T
    triangles = triangles[(a != b) & (a != c) & (b != c)]
    return (struct.pack("<II", len(representatives), len(triangles))
            + vertices[representatives].astype("<f4").tobytes()
            + triangles.astype("<u4").tobytes())


@cache
def _geometry_binary():
    model = get_model()
    meshes = sorted(set(int(i) for i in model.geom_dataid[model.geom_type == mj.mjtGeom.mjGEOM_MESH]))
    return b"".join(struct.pack("<I", idx) + compact_mesh(model, idx) for idx in meshes)


geometry_lock = Lock()


@router.get("/geometry")
def geometry(request: Request):
    authenticate(request)
    with geometry_lock:
        blob = _geometry_binary()
    return Response(blob, media_type="application/octet-stream")


@router.get("/model.xml")
def xml_source(request: Request):
    authenticate(request)
    return Response(MODEL_PATH.read_bytes(), media_type="application/xml")


@router.get("/model")
def model_info(request: Request):
    authenticate(request)
    model = get_model()
    geoms = []
    for i in range(model.ngeom):
        geom = model.geom(i)
        if geom.type[0] == mj.mjtGeom.mjGEOM_PLANE:
            continue
        geoms.append({"body": int(geom.bodyid[0]) - 1, "mesh": int(geom.dataid[0]),
                      "size": geom.size.tolist(), "rgba": geom.rgba.tolist(),
                      "pos": geom.pos.tolist(), "quat": geom.quat.tolist(),
                      "obstacle": int(geom.bodyid[0]) > 25})
    joints = [{"name": model.joint(i).name, "min": float(model.jnt_range[i, 0]),
               "max": float(model.jnt_range[i, 1])} for i in range(1, model.njnt)]
    return success(request, {"geoms": geoms, "joints": joints, "bodies": model.nbody - 1,
                             "robot_bodies": model.nbody - model.nmocap - 1, "engine": f"MuJoCo {mj.__version__}"})


Offset = Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]


class PlaybackSpec(Terrain):
    motion_id: str = Field(default="dance1", min_length=1, max_length=128)
    run_id: str | None = Field(default=None, min_length=1, max_length=128)
    mode: Literal["kinematic", "tracking"] = "kinematic"
    environment: Environment = "flat"
    position: tuple[Offset, Offset, Offset] = (0., 0., 0.)
    yaw: float = Field(default=0, ge=-3600, le=3600, allow_inf_nan=False)
    policy_id: str | None = Field(default=None, min_length=1, max_length=128)


def place_motion(trajectory, body):
    angle = radians(body.yaw)
    c, s = cos(angle), sin(angle)
    trajectory[:, :2] = trajectory[:, :2] @ np.array([[c, s], [-s, c]])
    trajectory[:, :3] += body.position
    w, x, y, z = trajectory[:, 3:7].T.copy()
    c, s = cos(angle / 2), sin(angle / 2)
    trajectory[:, 3:7] = np.stack([c*w - s*z, c*x - s*y, c*y + s*x, c*z + s*w], axis=1)


class Playback:
    def __init__(self, owner, spec, trajectory, fps, policy, *, recorded=False):
        self.owner = owner
        self.spec = spec
        self.recorded = recorded
        self.profile = None
        self.delivered = -1
        self.lock = Lock()
        self.seen = monotonic()
        self.qpos, self.fps = trajectory, fps
        self.blocks = terrain_blocks(spec.model_dump())
        self.model = get_model(self.blocks, spec.objects) if spec.environment == "custom" else get_model()
        self.scene = SceneState(self.model, spec.objects)
        self.display = self.make_data(spec)
        self.dynamics = self.make_data(spec) if spec.mode == "tracking" and not recorded else None
        self.controller = None
        if policy is not None:
            from .policy import make_mimic_controller
            self.controller = make_mimic_controller(policy, self.model, trajectory, fps)
            self.profile = self.controller.profile
        self.history = None
        self.controls = None
        self.last = 0
        self.steps = 0
        if self.dynamics is not None:
            self.history = np.empty((len(trajectory), self.model.nq), dtype=np.float64)
            self.target = trajectory[0, 7:]
            # PD gains are ordered by the E1 motor groups (legs, waist, arms).
            self.kp = np.array([120, 100, 120, 150, 50, 35] * 2 + [90, 90] + [35, 30, 25, 25, 12] * 2)
            self.kd = np.array([4, 4, 5, 6, 3, 2] * 2 + [4, 4] + [1.2, 1, 1, 1, .6] * 2)
            if self.controller is not None:
                self.controller.initialize(self.dynamics)
                self.kp, self.kd = self.controller.kp, self.controller.kd
                self.target = self.dynamics.qpos[7:31].copy()
                self.controls = np.empty((len(trajectory), 24), dtype=np.float32)
                self.controls[0] = self.target
            self.history[0] = self.dynamics.qpos
            self.force = self.model.jnt_actfrcrange[1:25].T

    def make_data(self, spec):
        data = mj.MjData(self.model)
        if spec.environment == "flat":
            data.mocap_pos[:, 2] = -100
        data.qpos[:31] = self.qpos[0]
        mj.mj_forward(self.model, data)
        return data

    def advance(self, goal):
        dt = self.model.opt.timestep
        budget = self.steps + MAX_SIM_STEPS
        # At the default 2 ms timestep, policy invocation is 50 Hz.
        period = round(.02 / dt)
        data = self.dynamics
        for index in range(self.last + 1, goal + 1):
            end_step = round(index / (self.fps * dt))
            while self.steps < end_step and self.steps < budget:
                ref = min(len(self.qpos) - 1, int(self.steps * dt * self.fps))
                if self.controller is None:
                    self.target = self.qpos[ref, 7:]
                elif self.steps % period == 0:
                    self.target = np.asarray(self.controller(data, ref), dtype=float)
                    if self.target.shape != (24,) or not np.isfinite(self.target).all():
                        raise ValueError("策略输出必须是 24 个有限关节目标值")
                data.ctrl[:] = np.clip(self.kp * (self.target - data.qpos[7:31]) - self.kd * data.qvel[6:30], *self.force)
                mj.mj_step(self.model, data)
                self.steps += 1
            if self.steps < end_step:
                return
            if not np.isfinite(data.qpos).all() or abs(data.time - self.steps * dt) > dt:
                raise ValueError("物理积分失稳，请检查动作或策略输出")
            if self.controls is not None:
                self.controls[index] = self.target
            self.history[index] = data.qpos
            self.last = index

    def reference_pose(self, index):
        # The overlay needs only the robot links. Pack root XYZ as float32
        # followed by int16 millimetre offsets and unit quaternions per link.
        self.display.qpos[:31] = self.qpos[index]
        mj.mj_kinematics(self.model, self.display)
        last = 26  # World body followed by the 25 E1 links.
        root = self.display.xpos[1]
        offsets = (self.display.xpos[1:last] - root) * 1000
        quats = self.display.xquat[1:last] * 32767
        links = np.rint(np.column_stack((offsets, quats))).astype("<i2")
        return b64encode(root.astype("<f4").tobytes() + links.tobytes()).decode("ascii")

    def frames(self, start, count):
        final = min(len(self.qpos) - 1, start + count - 1)
        if start > final:
            raise ApiError(400, "VIEWER_FRAME", "帧编号超出动作范围")
        if self.dynamics is not None:
            self.advance(final)
            final = min(final, self.last)
        frames = []
        for i in range(start, final + 1):
            qpos = self.history[i] if self.history is not None else self.qpos[i]
            self.display.qpos[:len(qpos)] = qpos
            mj.mj_kinematics(self.model, self.display)
            last = 26 if self.spec.environment == "custom" else self.model.nbody
            poses = np.column_stack((self.display.xpos[1:last], self.display.xquat[1:last]))
            frames.append({"pose": poses.round(6).ravel().tolist(), "actual": qpos[7:31].round(6).tolist(),
                           "reference": self.qpos[i, 7:].round(6).tolist(), **self.scene.sample(self.display)})
            if self.spec.mode == "tracking":
                frames[-1]["reference_pose"] = self.reference_pose(i)
            if self.controls is not None:
                frames[-1]["target"] = self.controls[i].astype(float).round(6).tolist()
        if frames:
            self.delivered = max(self.delivered, final)
        return {"start": start, "frames": frames, "computed": self.last if self.dynamics is not None else len(self.qpos)-1}


sessions: dict[str, Playback] = {}
sessions_lock = Lock()


def expire_sessions():
    now = monotonic()
    for key, sim in list(sessions.items()):
        if now - sim.seen > TTL_SECONDS and not sim.lock.locked():
            del sessions[key]


def active_session(owner, key):
    with sessions_lock:
        expire_sessions()
        sim = sessions.get(key)
        if not sim or sim.owner != owner:
            raise ApiError(404, "VIEWER_EXPIRED", "查看器已关闭或已过期，请重新加载")
        sim.seen = monotonic()
        return sim


def snapshot(owner, key, frame, expected_spec):
    """Capture the displayed prefix of a user's live experiment."""
    sim = active_session(owner, key)
    if sim.recorded or sim.spec != PlaybackSpec.model_validate(expected_spec):
        raise ApiError(409, "VIEWER_CONFIG", "当前视窗与要保存的实验配置不一致")
    with admission(compute_slots):
        # Requests for playback may be prefetching subsequent frames.
        if not sim.lock.acquire(timeout=2):
            raise ApiError(429, "VIEWER_BUSY", "视窗正在计算，请稍后重试")
        try:
            if frame < 0 or frame > sim.delivered:
                raise ApiError(409, "VIEWER_FRAME", "请等待所选帧加载完毕后再保存")
            count = frame + 1
            if sim.history is None:
                return None, count
            arrays = {"qpos": sim.history[:count].copy()}
            if sim.controls is not None:
                arrays["target"] = sim.controls[:count].copy()
        finally:
            sim.lock.release()
        output = BytesIO()
        np.savez_compressed(output, **arrays)
        return output.getvalue(), count


def restore_history(sim, payload):
    # Only the server's own immutable recordings are stored in this column.
    if not payload:
        raise ValueError("已保存的物理轨迹缺少姿态数据")
    with np.load(BytesIO(payload), allow_pickle=False) as saved:
        history = saved["qpos"]
        controls = saved["target"] if "target" in saved else None
    if history.shape != (len(sim.qpos), sim.model.nq) or not np.isfinite(history).all():
        raise ValueError("已保存的物理轨迹与参考动作不匹配")
    if controls is not None and (controls.shape != (len(history), 24) or not np.isfinite(controls).all()):
        raise ValueError("已保存的控制目标与参考动作不匹配")
    sim.history = history
    sim.controls = controls
    sim.last = len(history) - 1


@router.post("/sessions")
def start_session(body: PlaybackSpec, request: Request):
    owner = authenticate(request)
    with admission(build_slot):
        with sessions_lock:
            expire_sessions()
            if len(sessions) >= 8 or sum(sim.owner == owner for sim in sessions.values()) >= 3:
                raise ApiError(429, "VIEWER_CAPACITY", "查看器数量已达上限，请关闭其他查看器后重试")
        restoring = body.run_id is not None
        recorded_count = None
        recording = None
        profile = None
        with engine.connect() as conn:
            if restoring:
                from .storage import load_recording
                spec, recorded_count, recording, profile = load_recording(conn, owner, body.run_id)
                body = PlaybackSpec.model_validate(spec)
            if body.policy_id and body.mode != "tracking":
                raise ApiError(400, "VIEWER_MODE", "ONNX 策略需要物理仿真模式")
            motion, filename = load_asset(conn, owner, body.motion_id)
            policy = load_asset(conn, owner, body.policy_id)[0] if body.policy_id and not restoring else None
        try:
            trajectory, fps = load_motion(motion)
            if not 1 <= fps <= 240 or len(trajectory) > 36000 or (len(trajectory)-1) / fps > 600:
                raise ValueError("交互查看器支持 1–240 Hz、最长 600 秒、最多 36000 帧的动作")
            if np.max(np.abs(trajectory[:, :3])) > 1000 or np.max(np.abs(trajectory[:, 7:])) > 20:
                raise ValueError("动作超出查看器支持的位移或关节范围")
            if restoring:
                if not isinstance(recorded_count, int) or not 1 <= recorded_count <= len(trajectory):
                    raise ValueError("实验记录的帧数与参考动作不匹配")
                trajectory = trajectory[:recorded_count].copy()
            place_motion(trajectory, body)
            sim = Playback(owner, body, trajectory, fps, policy, recorded=restoring)
            if restoring:
                sim.profile = profile
                if body.mode == "tracking":
                    restore_history(sim, recording)
        except ValueError as exc:
            raise ApiError(400, "VIEWER_INPUT", str(exc)) from exc
        key = uuid4().hex
        with sessions_lock:
            sessions[key] = sim
        return success(request, {"id": key, "count": len(trajectory), "fps": fps,
                                 "blocks": display_blocks(sim.blocks), "objects": [obj.model_dump() for obj in body.objects],
                                 "profile": sim.profile,
                                 "motion_format": filename.rsplit(".", 1)[-1].upper()})


@router.get("/sessions/{key}/frames")
def frames(key: str, request: Request, start: int = Query(ge=0), count: int = Query(ge=1, le=32)):
    owner = authenticate(request)
    sim = active_session(owner, key)
    with admission(compute_slots), admission(sim.lock):
        try:
            return success(request, sim.frames(start, count))
        except ValueError as exc:
            raise ApiError(400, "VIEWER_FRAME", str(exc)) from exc


@router.delete("/sessions/{key}", status_code=204)
def close_session(key: str, request: Request):
    owner = authenticate(request)
    with sessions_lock:
        sim = sessions.get(key)
        if sim and sim.owner == owner:
            del sessions[key]
    return Response(status_code=204)
