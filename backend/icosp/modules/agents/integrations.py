"""Personal and administrator-published configurations of trusted Agent tool sources."""
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from icosp.modules.identity.schemas import Input
from . import tools
from .openapi_tools import Operation


router = APIRouter(prefix="/agent-tools")
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Description = Annotated[str, StringConstraints(max_length=1000)]
Revision = Annotated[int, Field(ge=1, le=9223372036854775807)]
FixedArguments = dict[str, str | int | float | bool]


class Create(Input):
    name: Name
    scope: Literal["personal", "shared"]
    source_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    description: Description = ""
    fixed_args: FixedArguments = Field(default_factory=dict)


class Update(Input):
    revision: Revision
    name: Name | None = None
    description: Description | None = None
    fixed_args: FixedArguments | None = None

    @model_validator(mode="after")
    def changes(self):
        keys = self.model_fields_set - {"revision"}
        if not keys or any(getattr(self, key) is None for key in keys):
            raise ValueError("请填写要更新的工具配置")
        return self


def check_shared(session, scope):
    if scope == "shared" and not session["is_superadmin"]:
        raise ApiError(403, "FORBIDDEN", "管理共享工具需要平台超级管理员权限")


def checked_arguments(source_id, values):
    source = tools.sources().get(source_id)
    if source is None:
        raise ApiError(400, "INVALID_TOOL_SOURCE", "工具来源已不可用", "source_id")
    try:
        source.arguments.model_validate(values)
    except ValidationError as exc:
        if any(error["type"] != "missing" for error in exc.errors()):
            raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "预设参数的名称或取值与来源不匹配", "fixed_args") from exc
    if isinstance(source, Operation):
        source.target(values)
    return json.dumps(values, ensure_ascii=False, allow_nan=False)


def require_editable(conn, session, tool_id, revision):
    row = conn.execute(text(f"""
        SELECT {tools.CONFIG_FIELDS} FROM configured_agent_tool
        WHERE id=:id AND (owner_id=:owner OR scope='shared') FOR UPDATE
    """), {"id": tool_id, "owner": session["user_id"]}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "AGENT_TOOL_NOT_FOUND", "工具不存在或无权访问")
    check_shared(session, row["scope"])
    if row["revision"] != revision:
        raise ApiError(409, "AGENT_TOOL_REVISION_CONFLICT", "工具已更新，请重新载入后再操作")
    return row


@router.get("/sources")
def sources(request: Request):
    with engine.begin() as conn:
        current_session(conn, request)
    items = [{"id": key, "name": source.name, "description": source.description, "group": source.group,
              "parameters": source.arguments.model_json_schema()} for key, source in tools.sources().items()]
    return success(request, {"items": items})


@router.get("")
def list_tools(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        admin = session["is_superadmin"]
        items = [{**row, "can_manage": row["scope"] == "personal" or admin}
                 for row in tools.configurations(conn, session["user_id"])]
        connected = [{k: row[k] for k in ("id", "name", "description", "group", "scope", "input_schema")}
                     for row in tools.connected_tools(conn, session["user_id"]).values()]
    return success(request, {"items": items, "connected": connected, "can_manage_shared": admin})


class ToolTest(Input):
    arguments: dict = Field(default_factory=dict)


@router.post("/{tool_id}/test")
def test_configured_tool(tool_id: str, body: ToolTest, request: Request):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True) as conn:
        actor = current_session(conn, request)["user_id"]
        result = tools.execute(conn, actor, tool_id, body.arguments, [])
    return success(request, {"result": result})


@router.post("")
def create_tool(body: Create, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        check_shared(session, body.scope)
        values = {**body.model_dump(), "id": "tool_" + uuid4().hex,
                  "owner": session["user_id"] if body.scope == "personal" else None,
                  "fixed_args": checked_arguments(body.source_id, body.fixed_args)}
        row = conn.execute(text(f"""
            INSERT INTO configured_agent_tool (id,owner_id,scope,source_id,name,description,fixed_args)
            VALUES (:id,:owner,:scope,:source_id,:name,:description,CAST(:fixed_args AS jsonb))
            RETURNING {tools.CONFIG_FIELDS}
        """), values).mappings().one()
    return success(request, {**row, "can_manage": True})


@router.patch("/{tool_id}")
def update_tool(tool_id: str, body: Update, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        current = require_editable(conn, session, tool_id, body.revision)
        fixed = checked_arguments(current["source_id"], body.fixed_args) if body.fixed_args is not None else None
        row = conn.execute(text(f"""
            UPDATE configured_agent_tool SET name=coalesce(:name,name), description=coalesce(:description,description),
                fixed_args=coalesce(CAST(:fixed AS jsonb),fixed_args), revision=revision+1 WHERE id=:id
            RETURNING {tools.CONFIG_FIELDS}
        """), {"id": tool_id, "name": body.name, "description": body.description, "fixed": fixed}).mappings().one()
    return success(request, {**row, "can_manage": True})


@router.delete("/{tool_id}")
def delete_tool(tool_id: str, request: Request, revision: Annotated[int, Query(ge=1, le=9223372036854775807)]):
    with engine.begin() as conn:
        session = current_session(conn, request)
        require_editable(conn, session, tool_id, revision)
        # Serialize removal with draft inserts and SELECT FOR UPDATE edits so a racing save
        # cannot put a removed ID back into a draft after the cleanup. Plain reads continue.
        conn.execute(text("LOCK TABLE agent_app IN EXCLUSIVE MODE"))
        conn.execute(text("DELETE FROM configured_agent_tool WHERE id=:id"), {"id": tool_id})
        conn.execute(text("""
            UPDATE agent_app SET tool_ids=array_remove(tool_ids,:id),revision=revision+1,updated_at=clock_timestamp()
            WHERE :id=ANY(tool_ids)
        """), {"id": tool_id})
    return success(request, {"id": tool_id})
