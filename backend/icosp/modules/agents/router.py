"""Private Agent and workflow application drafts."""
import hashlib
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Request
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.agents import materials
from icosp.modules.agents.tools import catalog
from icosp.modules.assets.model_registry import get_model
from icosp.modules.identity.auth import current_session
from icosp.modules.identity.schemas import Input
from icosp.modules.workflow.service import copy_graph


router = APIRouter(prefix="/agent-apps")
FIELDS = "id,kind,name,description,model_id,instructions,tool_ids,status,revision,created_at,updated_at"
WITH_BASES = FIELDS + """, ARRAY(SELECT base_id FROM agent_app_knowledge
    WHERE app_id=agent_app.id ORDER BY base_id) AS knowledge_base_ids"""
for material_kind, alias in (("skills", "skill_ids"), ("files", "file_ids")):
    WITH_BASES += f""", ARRAY(SELECT b.material_id FROM agent_app_material b JOIN agent_material m ON m.id=b.material_id
        WHERE b.app_id=agent_app.id AND m.kind='{material_kind}' ORDER BY b.material_id) AS {alias}"""
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[^\x00]+$")]
BaseIds = list[Identifier]
Instructions = Annotated[str, Field(max_length=16000)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Description = Annotated[str, Field(max_length=1000)]
RequestKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")]


class CreateDraft(Input):
    kind: Literal["agent", "workflow"]
    name: Name
    description: Description = ""
    model_id: Identifier | None = None
    instructions: Instructions = ""
    tool_ids: list[Identifier] = Field(default_factory=list)
    skill_ids: BaseIds = Field(default_factory=list, max_length=materials.MAX_BINDINGS)
    file_ids: BaseIds = Field(default_factory=list, max_length=materials.MAX_BINDINGS)
    knowledge_base_ids: BaseIds = Field(default_factory=list)


class EditDraft(Input):
    revision: int = Field(ge=1, le=9223372036854775807)
    name: Name | None = None
    description: Description | None = None
    model_id: Identifier | None = None
    instructions: Instructions | None = None
    tool_ids: list[Identifier] | None = None
    skill_ids: BaseIds | None = Field(default=None, max_length=materials.MAX_BINDINGS)
    file_ids: BaseIds | None = Field(default=None, max_length=materials.MAX_BINDINGS)
    knowledge_base_ids: BaseIds | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        changes = self.model_fields_set - {"revision"}
        if not changes or any(getattr(self, field) is None for field in changes - {"model_id"}):
            raise ValueError("请填写要更新的草稿配置")
        return self


class CopyDraft(Input):
    pass


def get_owned(conn, owner, draft_id, *, lock=False):
    suffix = " FOR SHARE OF agent_app" if lock else ""
    row = conn.execute(text(f"""
        SELECT {WITH_BASES} FROM agent_app WHERE owner_id=:owner AND id=:id {suffix}
    """), {"owner": owner, "id": draft_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "DRAFT_NOT_FOUND", "草稿不存在")
    return dict(row)


def bind_bases(conn, owner, app_id, kind, ids):
    if ids and kind != "agent":
        raise ApiError(400, "AGENT_REQUIRED", "只有 Agent 草稿可以关联知识库")
    params = {"owner": owner, "app": app_id, "ids": sorted(set(ids))}
    available = conn.execute(text("""
        SELECT id FROM knowledge_base WHERE owner_id=:owner AND id=ANY(:ids)
        ORDER BY id FOR KEY SHARE
    """), params).scalars().all()
    if len(available) != len(params["ids"]):
        raise ApiError(400, "INVALID_KNOWLEDGE_BASE", "所选知识库不存在或无权访问")
    conn.execute(text("DELETE FROM agent_app_knowledge WHERE app_id=:app"), params)
    if available:
        conn.execute(text("INSERT INTO agent_app_knowledge(app_id,base_id) VALUES (:app,:base)"),
                     [{"app": app_id, "base": base} for base in available])


def validate_config(conn, owner, kind, model_id, instructions, tool_ids):
    if kind != "agent" and (model_id or instructions or tool_ids):
        raise ApiError(400, "AGENT_REQUIRED", "只有 Agent 草稿可以配置模型、指令和工具")
    if model_id is not None and get_model(owner, model_id, conn=conn)["kind"] != "llm":
        raise ApiError(400, "MODEL_KIND_INVALID", "请选择语言模型", "model_id")
    if tool_ids and not set(tool_ids).issubset(item["id"] for item in catalog(conn, owner)):
        raise ApiError(400, "INVALID_TOOL", "所选工具不存在", "tool_ids")


def insert_draft(conn, owner, fields, key, operation, *, copy_from=None):
    signature = None
    if key is not None:
        encoded = json.dumps(operation, ensure_ascii=False, separators=(",", ":")).encode()
        signature = hashlib.sha256(encoded).hexdigest()
    row = conn.execute(text(f"""
        INSERT INTO agent_app(id,owner_id,kind,name,description,request_key,request_digest)
        VALUES (:id,:owner,:kind,:name,:description,:key,:digest)
        ON CONFLICT (owner_id,request_key) DO NOTHING
        RETURNING {FIELDS}
    """), {**fields, "id": uuid4().hex, "owner": owner, "key": key, "digest": signature}).mappings().one_or_none()
    if row is not None:
        if fields["model_id"] or fields["instructions"] or fields["tool_ids"]:
            validate_config(conn, owner, row["kind"], fields["model_id"], fields["instructions"], fields["tool_ids"])
            conn.execute(text("""
                UPDATE agent_app SET model_id=:model_id,instructions=:instructions,tool_ids=:tool_ids WHERE id=:id
            """), {**fields, "id": row["id"]})
        if fields["knowledge_base_ids"]:
            bind_bases(conn, owner, row["id"], row["kind"], fields["knowledge_base_ids"])
        for kind, field in (("skills", "skill_ids"), ("files", "file_ids")):
            if fields[field]:
                materials.bind(conn, owner, row["id"], row["kind"], kind, fields[field])
        if copy_from is not None and row["kind"] == "workflow":
            copy_graph(conn, copy_from, row["id"])
        return get_owned(conn, owner, row["id"])
    existing = conn.execute(text(f"""
        SELECT {WITH_BASES},request_digest FROM agent_app WHERE owner_id=:owner AND request_key=:key
    """), {"owner": owner, "key": key}).mappings().one()
    result = dict(existing)
    if result.pop("request_digest") != signature:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该请求标识已用于其他操作")
    return result


@router.post("")
def create_draft(body: CreateDraft, request: Request, key: RequestKey = None):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        operation = ["create", body.kind, body.name, body.description]
        if body.knowledge_base_ids:
            operation.append(sorted(set(body.knowledge_base_ids)))
        fields = body.model_dump()
        fields["tool_ids"] = list(dict.fromkeys(body.tool_ids))
        if body.model_id or body.instructions or body.tool_ids:
            operation.append({name: fields[name] for name in ("model_id", "instructions", "tool_ids")})
        if body.skill_ids or body.file_ids:
            operation.append({"skill_ids": sorted(set(body.skill_ids)), "file_ids": sorted(set(body.file_ids))})
        return success(request, insert_draft(conn, owner, fields, key, operation))


@router.get("")
def list_drafts(request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        rows = conn.execute(text(f"""
            SELECT {WITH_BASES} FROM agent_app WHERE owner_id=:owner ORDER BY updated_at DESC,id DESC
        """), {"owner": owner}).mappings()
        return success(request, {"items": [dict(row) for row in rows]})


@router.get("/tools")
def list_tools(request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        return success(request, {"items": catalog(conn, owner)})


@router.get("/{draft_id}")
def read_draft(draft_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        return success(request, get_owned(conn, owner, draft_id))


@router.patch("/{draft_id}")
def edit_draft(draft_id: str, body: EditDraft, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        params = {"owner": owner, "id": draft_id}
        row = conn.execute(text("""
            SELECT kind,revision FROM agent_app WHERE owner_id=:owner AND id=:id FOR UPDATE
        """), params).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "DRAFT_NOT_FOUND", "草稿不存在")
        if body.revision != row["revision"]:
            raise ApiError(409, "DRAFT_REVISION_CONFLICT", "草稿已更新，请重新打开后再保存")
        validate_config(conn, owner, row["kind"], body.model_id, body.instructions, body.tool_ids)
        conn.execute(text("""
            UPDATE agent_app SET name=coalesce(:name,name),description=coalesce(:description,description),
                model_id=CASE WHEN :set_model THEN :model_id ELSE model_id END,
                instructions=coalesce(:instructions,instructions),tool_ids=coalesce(:tool_ids,tool_ids),
                revision=revision+1,updated_at=clock_timestamp() WHERE id=:id
        """), {**params, **body.model_dump(), "set_model": "model_id" in body.model_fields_set,
               "tool_ids": list(dict.fromkeys(body.tool_ids)) if body.tool_ids is not None else None})
        for kind, ids in (("skills", body.skill_ids), ("files", body.file_ids)):
            if ids is not None:
                materials.bind(conn, owner, draft_id, row["kind"], kind, ids)
        if body.knowledge_base_ids is not None:
            bind_bases(conn, owner, draft_id, row["kind"], body.knowledge_base_ids)
        return success(request, get_owned(conn, owner, draft_id))


@router.post("/{draft_id}/copy")
def copy_draft(draft_id: str, body: CopyDraft, request: Request, key: RequestKey = None):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        original = get_owned(conn, owner, draft_id, lock=True)
        suffix = "（副本）"
        fields = {**original, "name": original["name"][:80-len(suffix)] + suffix}
        return success(request, insert_draft(conn, owner, fields, key, ["copy", draft_id], copy_from=draft_id))
