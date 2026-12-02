"""Authenticated, user-owned Shanju text-to-video jobs."""
import json
import os
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Request, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, StringConstraints, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session

from .inputs import prepare

router = APIRouter(prefix="/aigc/videos")
PUBLIC = "id, params, status, message, created_at"


def generation_prompt(scene, soundscape=None, music=None):
    parts = [scene]
    if soundscape:
        parts.append(f"声音描述：{soundscape}")
    if music:
        parts.append(f"配乐描述：{music}")
    return "\n".join(parts)


class Video(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: Literal["video-fast", "video-cinema-a", "video-cinema-b", "seedance2.0", "seedance2.5"]
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    soundscape: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    music: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    duration: int = Field(ge=1, le=15)
    width: int | None = Field(default=None, ge=64, le=4096, multiple_of=2)
    height: int | None = Field(default=None, ge=64, le=4096, multiple_of=2)
    aspect_ratio: Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"] | None = None
    seed: int | None = Field(default=None, ge=0, le=2147483647)

    @model_validator(mode="after")
    def match_model(self):
        if len(generation_prompt(self.prompt, self.soundscape, self.music)) > 5000:
            raise ValueError("Combined generation prompt exceeds 5000 characters")
        if self.model.startswith("seedance"):
            if self.width or self.height or not self.aspect_ratio or self.duration < 4:
                raise ValueError("Invalid Seedance geometry or duration")
            if self.model == "seedance2.0" and self.seed is not None:
                raise ValueError("Invalid Seedance 2.0 parameters")
        elif (not self.width or not self.height or self.aspect_ratio or
              self.width * self.height > 8294400):
            raise ValueError("Invalid H3 geometry or duration")
        return self


def media_path(job_id):
    return Path(os.getenv("ICOSP_VIDEO_DIR", "/research/ICOSP/data/aigc-video")) / f"{job_id}.mp4"


@router.post("", status_code=202)
def create(body: Video, request: Request, idempotency_key: Annotated[UUID, Header()]):
    return enqueue(body, request, idempotency_key)


@router.post("/materials", status_code=202)
def create_with_materials(request: Request, idempotency_key: Annotated[UUID, Header()],
                          parameters: Annotated[str, Form(max_length=32000)],
                          mode: Annotated[Literal["reference", "frames"], Form()],
                          reference_images: list[UploadFile] = File(default=[]),
                          reference_audio: list[UploadFile] = File(default=[]),
                          first_image: list[UploadFile] = File(default=[]),
                          last_image: list[UploadFile] = File(default=[])):
    with engine.connect() as conn:
        current_session(conn, request)
    try:
        body = Video.model_validate_json(parameters)
    except ValidationError as exc:
        raise ApiError(400, "VIDEO_PARAMETERS", "请检查模型、画面描述、时长与画幅") from exc
    groups = (("reference_images", reference_images), ("reference_audio", reference_audio),
              ("first_image", first_image), ("last_image", last_image))
    descriptors, contents = prepare(body, mode, [(role, upload) for role, group in groups for upload in group])
    return enqueue(body, request, idempotency_key, mode, descriptors, contents)


def enqueue(body, request, idempotency_key, mode=None, descriptors=None, contents=()):
    params = body.model_dump(exclude_none=True)
    if mode:
        params.update(mode=mode, inputs=descriptors)
    if body.model.startswith("seedance"):
        params["resolution"] = "480p"
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        bindings = dict(owner=owner, key=idempotency_key, id=uuid4(), params=json.dumps(params))
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:owner), 217)"), bindings)
        row = conn.execute(text(f"SELECT {PUBLIC} FROM aigc_video WHERE owner=:owner AND request_key=:key"),
                           bindings).mappings().first()
        if row and row["params"] != params:
            raise ApiError(409, "VIDEO_CONFLICT", "相同提交编号的参数已更改")
        if not row:
            count = conn.execute(text("SELECT count(*) FROM aigc_video WHERE owner=:owner AND status NOT IN ('completed','failed')"), bindings).scalar_one()
            if count >= 10:
                raise ApiError(429, "VIDEO_QUEUE_FULL", "已有十条未完成的视频任务，请稍后再提交")
            row = conn.execute(text(f"""INSERT INTO aigc_video(id, owner, request_key, params)
                VALUES (:id,:owner,:key,cast(:params AS jsonb)) RETURNING {PUBLIC}"""), bindings).mappings().one()
            if contents:
                conn.execute(text("""INSERT INTO aigc_video_input(job_id,position,content)
                    VALUES (:job,:pos,:content)"""), [dict(job=row["id"], pos=i, content=value)
                                                      for i, value in enumerate(contents)])
        return success(request, dict(row))


@router.get("")
def history(request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        rows = conn.execute(text(f"SELECT {PUBLIC} FROM aigc_video WHERE owner=:owner ORDER BY created_at DESC LIMIT 50"), {"owner": owner})
        return success(request, {"items": [dict(row) for row in rows.mappings()]})


@router.get("/{job_id}/media")
def media(job_id: UUID, request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        state = conn.execute(text("SELECT status FROM aigc_video WHERE owner=:owner AND id=:id"), {"owner": owner, "id": job_id}).scalar()
    if not state:
        raise ApiError(404, "VIDEO_MISSING", "找不到此视频任务")
    if state != "completed" or not media_path(job_id).is_file():
        raise ApiError(409, "VIDEO_NOT_READY", "成片尚未就绪")
    return FileResponse(media_path(job_id), media_type="video/mp4", filename=f"影作-{job_id}.mp4")
