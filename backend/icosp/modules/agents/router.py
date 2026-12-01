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
from icosp.modules.identity.auth import current_session
from icosp.modules.identity.schemas import Input


router = APIRouter(prefix="/agent-apps")
FIELDS = "id,kind,name,description,status,revision,created_at,updated_at"
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Description = Annotated[str, Field(max_length=1000)]
RequestKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")]


class CreateDraft(Input):
    kind: Literal["agent", "workflow"]
    name: Name
    description: Description = ""


class EditDraft(Input):
    revision: int = Field(ge=1, le=9223372036854775807)
    name: Name | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        changes = self.model_fields_set - {"revision"}
        if not changes or any(getattr(self, field) is None for field in changes):
            raise ValueError("请填写要更新的名称或描述")
        return self


class CopyDraft(Input):
    pass


def get_owned(conn, owner, draft_id):
    row = conn.execute(text(f"""
        SELECT {FIELDS} FROM agent_app WHERE owner_id=:owner AND id=:id
    """), {"owner": owner, "id": draft_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "DRAFT_NOT_FOUND", "草稿不存在")
    return dict(row)


def insert_draft(conn, owner, fields, key, operation):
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
        return dict(row)
    existing = conn.execute(text(f"""
        SELECT {FIELDS},request_digest FROM agent_app WHERE owner_id=:owner AND request_key=:key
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
        return success(request, insert_draft(conn, owner, body.model_dump(), key, operation))


@router.get("")
def list_drafts(request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        rows = conn.execute(text(f"""
            SELECT {FIELDS} FROM agent_app WHERE owner_id=:owner ORDER BY updated_at DESC,id DESC
        """), {"owner": owner}).mappings()
        return success(request, {"items": [dict(row) for row in rows]})


@router.get("/{draft_id}")
def read_draft(draft_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        return success(request, get_owned(conn, owner, draft_id))


@router.patch("/{draft_id}")
def edit_draft(draft_id: str, body: EditDraft, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        row = conn.execute(text(f"""
            UPDATE agent_app SET name=coalesce(:name,name),description=coalesce(:description,description),
                revision=revision+1,updated_at=clock_timestamp()
            WHERE owner_id=:owner AND id=:id AND revision=:revision RETURNING {FIELDS}
        """), {**body.model_dump(), "owner": owner, "id": draft_id}).mappings().one_or_none()
        if row is None:
            get_owned(conn, owner, draft_id)
            raise ApiError(409, "DRAFT_REVISION_CONFLICT", "草稿已更新，请重新打开后再保存")
        return success(request, dict(row))


@router.post("/{draft_id}/copy")
def copy_draft(draft_id: str, body: CopyDraft, request: Request, key: RequestKey = None):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        original = get_owned(conn, owner, draft_id)
        suffix = "（副本）"
        fields = {"kind": original["kind"], "name": original["name"][:80-len(suffix)] + suffix,
                  "description": original["description"]}
        return success(request, insert_draft(conn, owner, fields, key, ["copy", draft_id]))
