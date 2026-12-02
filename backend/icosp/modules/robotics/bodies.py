"""Versioned joint tree drafts, including unresolved dimensions and limits."""
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError, BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from .body_files import filename, image_type, read_upload
from .wheel_spec import wheel_dimensions
from icosp.modules.identity.auth import current_session

router = APIRouter(prefix="/robotics/body-drafts")
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Joint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    parent: Name
    axis: Literal["X", "Y", "Z", "unknown"]
    lower: FiniteFloat | None
    upper: FiniteFloat | None


ParameterKey = Literal["length", "width", "height", "wheel_radius", "wheelbase", "track", "mass", "wheel_mass"]


class Parameter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Annotated[FiniteFloat, Field(gt=0, strict=True)] | None
    source: Literal["drawing", "table", "estimated", "unknown", "manual"]
    evidence: Annotated[str, StringConstraints(strip_whitespace=True, max_length=768)]

    @model_validator(mode="after")
    def validate_source(self):
        if (self.value is None) != (self.source == "unknown"):
            raise ValueError("未知参数应留空，有数值的参数应注明来源")
        if self.value is not None and not self.evidence:
            raise ValueError("请填写参数依据")
        return self


RobotType = Literal["biped", "quadruped", "wheeled", "other"]


class BodyDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    robot_type: RobotType
    sources: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]] = Field(max_length=4)
    joints: list[Joint] = Field(max_length=128)
    parameters: dict[ParameterKey, Parameter] = Field(default_factory=dict)
    model: Literal["deepseek-flash"] | None = None
    notes: list[Annotated[str, StringConstraints(max_length=500)]] = Field(default_factory=list, max_length=32)
    status: Literal["draft", "published"] = "draft"
    accept_estimates: bool = False
    source_version: Name | None = None

    @model_validator(mode="after")
    def validate_tree(self):
        parents = {j.name: j.parent for j in self.joints}
        if "base" in parents or len(parents) != len(self.joints):
            raise ValueError("关节名称重复或使用了根节点名称")
        for joint in self.joints:
            if joint.lower is not None and joint.upper is not None and joint.lower > joint.upper:
                raise ValueError("关节下限高于上限")
            node = joint.name
            visited = set()
            while node != "base":
                if node in visited or node not in parents:
                    raise ValueError("关节父节点缺失或存在循环")
                visited.add(node)
                node = parents[node]
        return self


@router.get("")
def drafts(request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        rows = conn.execute(text("""SELECT id, name, version, config, created_at FROM robotics_body_draft
            WHERE owner=:owner ORDER BY created_at DESC"""), dict(owner=owner))
        return success(request, dict(items=[dict(id=r.id, name=r.name, version=r.version, created_at=r.created_at,
                                                 **public_config(r.config)) for r in rows]))


def public_config(config):
    return {**{k: v for k, v in config.items() if k != "source_version"}, "has_files": bool(config.get("source_version"))}


@router.get("/{version_id}/files/{kind}")
def source_file(version_id: str, kind: Literal["drawing", "sheet"], request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        column = "f.drawing" if kind == "drawing" else "f.sheet"
        row = conn.execute(text(f"""SELECT {column} AS content, f.mime FROM robotics_body_draft d
            JOIN robotics_body_files f ON f.version_id=d.config->>'source_version'
            WHERE d.owner=:owner AND d.id=:version"""), dict(owner=owner, version=version_id)).first()
        if not row or row.content is None:
            raise ApiError(404, "ROBOTICS_BODY_SOURCE", "找不到此版本的资料")
        return Response(bytes(row.content), media_type=row.mime if kind == "drawing" else "text/csv",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/with-files", status_code=201)
def version_with_files(request: Request, draft: Annotated[str, Form()], drawing: UploadFile, sheet: UploadFile | None = None):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        try:
            body = BodyDraft.model_validate_json(draft)
        except ValidationError:
            raise ApiError(400, "ROBOTICS_BODY_DRAFT", "本体参数或关节树无效，请检查后保存") from None
        content = read_upload(drawing, 8 * 1024 * 1024)
        mime = image_type(content)
        names = [filename(drawing)]
        table = None
        if sheet is not None:
            names.append(filename(sheet))
            table = read_upload(sheet, 256 * 1024)
            try:
                if not names[-1].lower().endswith(".csv") or not table.decode("utf-8-sig").strip() or b"\x00" in table:
                    raise ValueError()
            except ValueError:
                raise ApiError(400, "ROBOTICS_SHEET", "请使用有效的 UTF-8 CSV 文件") from None
        key = uuid4().hex
        config = body.model_dump(exclude={"name", "source_version"})
        config.update(sources=names, source_version=key)
        result = save_version(conn, owner, key, body, config, request)
        conn.execute(text("""INSERT INTO robotics_body_files(version_id, mime, drawing, sheet)
            VALUES (:id, :mime, :drawing, :sheet)"""), dict(id=key, mime=mime, drawing=content, sheet=table))
        return result


@router.post("", status_code=201)
def version(body: BodyDraft, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        config = body.model_dump(exclude={"name", "source_version"})
        if body.source_version is not None:
            original = conn.execute(text("""SELECT config FROM robotics_body_draft
                WHERE owner=:owner AND id=:version"""), dict(owner=owner, version=body.source_version)).scalar_one_or_none()
            if not original or not original.get("source_version"):
                raise ApiError(404, "ROBOTICS_BODY_SOURCE", "找不到此版本的资料")
            config.update(source_version=original["source_version"], sources=original["sources"])
        return save_version(conn, owner, uuid4().hex, body, config, request)


def save_version(conn, owner, key, body, config, request):
    if body.status == "published":
        try:
            wheel_dimensions(config)
        except ValueError as exc:
            raise ApiError(400, "ROBOTICS_BODY_GEOMETRY", str(exc)) from None
        if any(p.source == "estimated" for p in body.parameters.values()) and not body.accept_estimates:
            raise ApiError(400, "ROBOTICS_BODY_ESTIMATES", "请先复核并确认估算参数")
    args = dict(owner=owner, name=body.name, id=key, config=json.dumps(config))
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:owner), hashtext(:name))"), args)
    row = conn.execute(text("""INSERT INTO robotics_body_draft(id, owner, name, version, config)
        SELECT :id, :owner, :name, COALESCE(MAX(version), 0)+1, cast(:config AS jsonb)
        FROM robotics_body_draft WHERE owner=:owner AND name=:name RETURNING version, created_at"""), args).one()
    return success(request, dict(id=key, name=body.name, version=row.version, created_at=row.created_at, **public_config(config)))
