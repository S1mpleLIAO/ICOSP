"""Library and immutable experiment settings for interactive E1 simulations."""
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4
import json

import numpy as np
from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from .motion import MAX_INPUT_BYTES, load_motion
from .storage import catalog, load_asset, playback_spec
from .terrain import Terrain

router = APIRouter(prefix="/robotics")
FLAT = dict(id="flat", name="E1 平地实验场", environment="flat", body="e1", position=[0, 0, 0], yaw=0)
ASSET_COLUMNS = "id, name, kind, format, details"
Offset = Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]
Key = Annotated[str, Field(min_length=1, max_length=128)]


class World(Terrain):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    position: tuple[Offset, Offset, Offset]
    yaw: float = Field(ge=-3600, le=3600, allow_inf_nan=False)


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_id: Key
    asset_id: Key
    mode: Literal["reference", "physics"]
    policy_id: Key | None = None
    session_id: Key | None = None
    frame: int | None = Field(default=None, ge=0, le=35999)


def asset_metadata(conn, owner, asset_id):
    for item in catalog():
        if item["id"] == asset_id:
            return item
    row = conn.execute(text(f"SELECT {ASSET_COLUMNS} FROM robotics_asset WHERE id=:id AND owner=:owner"),
                       dict(id=asset_id, owner=owner)).mappings().first()
    if not row:
        raise ApiError(404, "ROBOTICS_ASSET", "找不到此资产")
    return dict(row)


@router.get("/workspace")
def workspace(request: Request):
    with engine.connect() as conn:
        owner = {"owner": current_session(conn, request)["user_id"]}
        assets = conn.execute(text(f"SELECT {ASSET_COLUMNS} FROM robotics_asset WHERE owner=:owner ORDER BY created_at DESC"), owner)
        worlds = conn.execute(text("SELECT id, config FROM robotics_world WHERE owner=:owner ORDER BY created_at DESC"), owner)
        runs = conn.execute(text("SELECT id, config, created_at FROM robotics_run WHERE owner=:owner ORDER BY created_at DESC LIMIT 100"), owner)
        bodies = conn.execute(text("""SELECT id, name, version FROM robotics_body_draft
            WHERE owner=:owner AND config->>'status'='published' ORDER BY created_at DESC"""), owner)
        return success(request, dict(bodies=[dict(b) for b in bodies.mappings()], assets=catalog() + [dict(r) for r in assets.mappings()],
                                     worlds=[FLAT] + [dict(id=r.id, **r.config) for r in worlds],
                                     runs=[dict(id=r.id, created_at=r.created_at, **r.config) for r in runs]))


@router.post("/assets", status_code=201)
def upload(request: Request, file: UploadFile = File()):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
    name = Path((file.filename or "").replace("\\", "/")).name.strip()
    fmt = Path(name).suffix.lower()[1:]
    if not name or len(name) > 180 or fmt not in {"csv", "npz", "onnx"}:
        raise ApiError(400, "ROBOTICS_FORMAT", "请选择 E1 CSV、NPZ 或 ONNX 文件")
    blob = file.file.read(MAX_INPUT_BYTES + 1)
    if not 0 < len(blob) <= MAX_INPUT_BYTES:
        raise ApiError(400, "ROBOTICS_SIZE", "单个文件须在 64 MiB 以内且不能为空")
    digest = sha256(blob).hexdigest()
    with engine.begin() as conn:
        keys = dict(owner=owner, format=fmt, digest=digest)
        existing = conn.execute(text(f"SELECT {ASSET_COLUMNS} FROM robotics_asset WHERE owner=:owner AND format=:format AND digest=:digest"), keys).mappings().first()
        if existing:
            return success(request, dict(existing))
    try:
        if fmt == "onnx":
            from .policy import inspect_policy
            details = inspect_policy(blob)
            kind = "policy"
        else:
            if (fmt == "npz") != blob.startswith(b"PK"):
                raise ValueError("文件内容与动作扩展名不一致")
            trajectory, fps = load_motion(blob)
            duration = (len(trajectory) - 1) / fps
            if not 1 <= fps <= 240 or len(trajectory) > 36000 or duration > 600:
                raise ValueError("查看器支持 1–240 Hz、最长 600 秒、最多 36000 帧")
            if np.max(np.abs(trajectory[:, :3])) > 1000 or np.max(np.abs(trajectory[:, 7:])) > 20:
                raise ValueError("位移或关节角超出支持范围")
            details = dict(frames=len(trajectory), fps=fps, duration=duration, joints=24)
            kind = "motion"
    except ValueError as exc:
        raise ApiError(400, "ROBOTICS_FORMAT", str(exc)) from exc
    with engine.begin() as conn:
        row = conn.execute(text(f"""INSERT INTO robotics_asset(id, owner, name, kind, format, details, content, digest)
            VALUES (:id,:owner,:name,:kind,:format,cast(:details AS jsonb),:content,:digest)
            ON CONFLICT(owner, format, digest) DO NOTHING RETURNING {ASSET_COLUMNS}"""),
            dict(**keys, id=uuid4().hex, name=name, kind=kind, details=json.dumps(details), content=blob)).mappings().first()
        if not row:
            row = conn.execute(text(f"SELECT {ASSET_COLUMNS} FROM robotics_asset WHERE owner=:owner AND format=:format AND digest=:digest"), keys).mappings().one()
        return success(request, dict(row))


@router.get("/assets/{asset_id}/file")
def download(asset_id: str, request: Request):
    with engine.connect() as conn:
        blob, name = load_asset(conn, current_session(conn, request)["user_id"], asset_id)
    return Response(blob, media_type="application/octet-stream",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe="")})


@router.post("/worlds", status_code=201)
def create_world(body: World, request: Request):
    exclude = set() if body.objects else {"objects"}
    if body.environment != "custom":
        exclude.add("boxes")
    config = dict(body.model_dump(exclude=exclude), body="e1")
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        key = uuid4().hex
        conn.execute(text("INSERT INTO robotics_world(id,owner,config) VALUES (:id,:owner,cast(:config AS jsonb))"),
                     dict(id=key, owner=owner, config=json.dumps(config)))
        return success(request, dict(id=key, **config))


@router.post("/runs", status_code=201)
def save_run(body: Experiment, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        world = FLAT
        if body.world_id != FLAT["id"]:
            config = conn.execute(text("SELECT config FROM robotics_world WHERE id=:id AND owner=:owner"),
                                  dict(id=body.world_id, owner=owner)).scalar_one_or_none()
            if config is None:
                raise ApiError(404, "ROBOTICS_WORLD", "找不到此世界实例")
            world = dict(id=body.world_id, **config)
        motion = asset_metadata(conn, owner, body.asset_id)
        if motion["kind"] != "motion":
            raise ApiError(400, "ROBOTICS_MOTION", "请选择参考动作")
        if body.policy_id:
            policy = asset_metadata(conn, owner, body.policy_id)
            if body.mode != "physics" or policy["kind"] != "policy" or not policy["details"].get("compatible"):
                raise ApiError(400, "ROBOTICS_POLICY", "请选择与当前仿真兼容的策略")
        config = dict(world=world, asset_id=body.asset_id, asset_name=motion["name"], mode=body.mode,
                      policy_id=body.policy_id, engine="MuJoCo", model_revision="5a1d62d57d26499f10fc840df7b9f9d0331f5c72")
        if (body.session_id is None) != (body.frame is None):
            raise ApiError(400, "ROBOTICS_RECORDING", "请同时指定查看器和已显示的帧")
        recording = None
        if body.session_id is not None:
            from .viewer import snapshot
            recording, count = snapshot(owner, body.session_id, body.frame, playback_spec(config))
            config["recorded_frames"] = count
            if body.policy_id:
                config["profile"] = policy["details"].get("profile")
        key = uuid4().hex
        when = conn.execute(text("""INSERT INTO robotics_run(id, owner, config, recording)
            VALUES (:id,:owner,cast(:config AS jsonb),:recording) RETURNING created_at"""),
            dict(id=key, owner=owner, config=json.dumps(config), recording=recording)).scalar_one()
        return success(request, dict(id=key, created_at=when, **config))
