"""Public fixtures are pinned on disk; uploaded data are immutable and private."""
from functools import cache
import os
from pathlib import Path

from sqlalchemy import text

from icosp.core.errors import ApiError


def asset_root():
    return Path(os.getenv("ICOSP_ROBOTICS_DATA", "/research/ICOSP/data/robotics")) / "e1"


@cache
def _sdk_policy(path, mtime):
    from .policy import inspect_policy
    return inspect_policy(path.read_bytes())


def catalog():
    def motion(key, name, fmt, count, fps):
        return dict(id=key, name=name, kind="motion", format=fmt,
                    details=dict(frames=count, fps=fps, duration=(count - 1) / fps, joints=24))
    builtins = [motion("dance1", "dance1.csv", "csv", 6748, 30),
                motion("dance1-npz", "dance1.npz", "npz", 11245, 50)]
    path = asset_root() / "policy_walk.onnx"
    if path.is_file():
        builtins.append(dict(id="sdk-walk", name=path.name, kind="policy", format="onnx",
                             details=_sdk_policy(path, path.stat().st_mtime_ns)))
    return builtins


def load_asset(conn, owner, asset_id):
    builtin = next((item for item in catalog() if item["id"] == asset_id), None)
    if builtin:
        try:
            return (asset_root() / builtin["name"]).read_bytes(), builtin["name"]
        except OSError as exc:
            raise ApiError(503, "ROBOTICS_FIXTURE", "官方示例资源尚未就绪") from exc
    row = conn.execute(text("SELECT content, name FROM robotics_asset WHERE id=:id AND owner=:owner"),
                       dict(id=asset_id, owner=owner)).first()
    if not row:
        raise ApiError(404, "ROBOTICS_ASSET", "找不到此资产")
    return bytes(row.content), row.name


def playback_spec(config):
    world = config["world"]
    return dict(motion_id=config["asset_id"], mode="tracking" if config["mode"] == "physics" else "kinematic",
                environment=world["environment"], boxes=world.get("boxes", []), objects=world.get("objects", []),
                position=world["position"], yaw=world["yaw"],
                policy_id=config.get("policy_id"))


def load_recording(conn, owner, run_id):
    row = conn.execute(text("SELECT config, recording FROM robotics_run WHERE owner=:owner AND id=:id"),
                       dict(owner=owner, id=run_id)).first()
    if not row:
        raise ApiError(404, "ROBOTICS_RUN", "找不到此实验记录")
    count = row.config.get("recorded_frames")
    if not count:
        raise ApiError(409, "ROBOTICS_RECORDING", "此记录只保存了实验配置，可以按配置重新运行")
    payload = bytes(row.recording) if row.recording is not None else None
    return playback_spec(row.config), count, payload, row.config.get("profile")
