"""Connection management, discovery, and scoped MCP testing."""
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from icosp.modules.identity.schemas import Input
from . import mcp_store as store, mcp_transport as transport


router = APIRouter(prefix="/mcp-connections")
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Url = Annotated[str, Field(min_length=1, max_length=8192)]
Token = Annotated[str, Field(max_length=8192)]
Timeout = Annotated[int, Field(ge=1, le=60)]
Revision = Annotated[int, Field(ge=1, le=9223372036854775807)]


class Create(Input):
    name: Name
    scope: Literal["personal", "shared"]
    url: Url
    bearer_token: Token = ""
    headers: dict[str, str] = Field(default_factory=dict, max_length=24)
    timeout_seconds: Timeout = 15


class Version(Input):
    revision: Revision


class Update(Version):
    name: Name | None = None
    url: Url | None = None
    bearer_token: Token | None = None
    headers: dict[str, str] | None = Field(default=None, max_length=24)
    timeout_seconds: Timeout | None = None

    @model_validator(mode="after")
    def supplied(self):
        keys = self.model_fields_set - {"revision"}
        if not keys or any(getattr(self, key) is None for key in keys):
            raise ValueError("请填写需要更新的设置")
        return self


class TestCall(Input):
    arguments: dict


def permitted(session, scope):
    return scope == "personal" or session["is_superadmin"]


def check_manage(session, scope):
    if not permitted(session, scope):
        raise ApiError(403, "FORBIDDEN", "管理共享 MCP 连接需要平台超级管理员权限")


def public(row, session):
    return {**{key: row[key] for key in store.PUBLIC.split(",")}, "can_manage": permitted(session, row["scope"])}


def edit_row(conn, session, key, revision):
    row = store.find(conn, session["user_id"], key, secret=True, lock=True)
    check_manage(session, row["scope"])
    if row["revision"] != revision:
        raise ApiError(409, "MCP_REVISION_CONFLICT", "MCP 连接已更新，请重新载入")
    return row


def discover(conn, config, timeout, key):
    with transport.connected(conn, config, timeout) as client:
        return client.discover(key)


def secret_fields(config, name):
    hint = transport.origin(config["url"])
    token = config.get("bearer_token", "")
    headers = transport.config_headers(token, config.get("headers", {}))
    if transport.ResponsePrivacy(config["url"], headers, token).contains(name):
        raise ApiError(400, "MCP_NAME_INVALID", "连接名称包含私有服务路径或凭据", "name")
    return {"endpoint_hint": hint, "encrypted_config": store.encoded(config),
            "has_bearer": bool(config.get("bearer_token")), "has_headers": bool(config.get("headers"))}


def unbind(conn, ids):
    if ids:
        # Draft creation and revision-checked edits lock this table before checking the catalog.
        conn.execute(text("LOCK TABLE agent_app IN EXCLUSIVE MODE"))
        conn.execute(text("""
            UPDATE agent_app SET tool_ids=ARRAY(SELECT value FROM unnest(tool_ids) value WHERE NOT value=ANY(:ids)),
                 revision=revision+1,updated_at=clock_timestamp() WHERE tool_ids && CAST(:ids AS text[])
        """), {"ids": sorted(ids)})


@router.get("")
def list_connections(request: Request):
    with engine.connect() as conn:
        session = current_session(conn, request)
        rows = conn.execute(text(f"SELECT {store.PUBLIC} FROM agent_mcp_connection WHERE {store.VISIBLE} ORDER BY name,id"),
                            {"owner": session["user_id"]}).mappings()
        items = [public(row, session) for row in rows]
    return success(request, {"items": items, "can_manage_shared": session["is_superadmin"]})


@router.post("")
def create_connection(body: Create, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        check_manage(session, body.scope)
        key = uuid4().hex
        config = body.model_dump(include={"url", "bearer_token", "headers"})
        values = {**secret_fields(config, body.name), "name": body.name, "id": key, "scope": body.scope,
                  "owner": session["user_id"] if body.scope == "personal" else None, "timeout": body.timeout_seconds,
                  "tools": json.dumps(discover(conn, config, body.timeout_seconds, key))}
        row = conn.execute(text(f"""
            INSERT INTO agent_mcp_connection(id,name,owner_id,scope,endpoint_hint,encrypted_config,has_bearer,has_headers,timeout_seconds,tools)
            VALUES (:id,:name,:owner,:scope,:endpoint_hint,:encrypted_config,:has_bearer,:has_headers,:timeout,CAST(:tools AS jsonb))
            RETURNING {store.PUBLIC}
        """), values).mappings().one()
    return success(request, public(row, session))


def persist(conn, row, config, name, timeout, tools):
    removed = {tool["id"] for tool in row["tools"]} - {tool["id"] for tool in tools}
    unbind(conn, removed)
    return conn.execute(text(f"""
        UPDATE agent_mcp_connection SET name=:name,timeout_seconds=:timeout,endpoint_hint=:endpoint_hint,
            encrypted_config=:encrypted_config,has_bearer=:has_bearer,has_headers=:has_headers,
            revision=revision+1,tools=CAST(:tools AS jsonb),last_refreshed_at=clock_timestamp()
        WHERE id=:id RETURNING {store.PUBLIC}
    """), {**secret_fields(config, name), "id": row["id"], "name": name, "timeout": timeout,
           "tools": json.dumps(tools)}).mappings().one()


@router.patch("/{key}")
def update_connection(key: str, body: Update, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        row = edit_row(conn, session, key, body.revision)
        config = store.decoded(row)
        changes = body.model_dump(exclude_unset=True)
        if "url" in changes and changes["url"] != config["url"] and not {"bearer_token","headers"} <= changes.keys():
            raise ApiError(400, "MCP_NEW_DESTINATION_CREDENTIALS", "更换服务地址时请重新填写凭据，或显式清空")
        config.update({key: changes[key] for key in ("url", "bearer_token", "headers") if key in changes})
        timeout = changes.get("timeout_seconds", row["timeout_seconds"])
        tools = discover(conn, config, timeout, key)
        row = persist(conn, row, config, changes.get("name", row["name"]), timeout, tools)
    return success(request, public(row, session))


@router.post("/{key}/refresh")
def refresh_connection(key: str, body: Version, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        row = edit_row(conn, session, key, body.revision)
        config = store.decoded(row)
        tools = discover(conn, config, row["timeout_seconds"], key)
        row = persist(conn, row, config, row["name"], row["timeout_seconds"], tools)
    return success(request, public(row, session))


@router.post("/{key}/test")
def test_connection(key: str, request: Request):
    with engine.connect() as conn:
        session = current_session(conn, request)
        row = store.find(conn, session["user_id"], key, secret=True)
        with transport.connected(conn, store.decoded(row), row["timeout_seconds"]) as client:
            tools = client.discover(key)
            return success(request, {"ok": True, "tool_count": len(tools), "protocol_version": client.version})


@router.post("/{key}/tools/{tool_id}/test")
def test_tool(key: str, tool_id: str, body: TestCall, request: Request):
    with engine.connect() as conn:
        session = current_session(conn, request)
        result = store.invoke(conn, session["user_id"], tool_id, body.arguments, connection_id=key)
    return success(request, {"result": result})


@router.delete("/{key}")
def delete_connection(key: str, request: Request, revision: Annotated[int, Query(ge=1, le=9223372036854775807)]):
    with engine.begin() as conn:
        session = current_session(conn, request)
        row = edit_row(conn, session, key, revision)
        unbind(conn, {tool["id"] for tool in row["tools"]})
        conn.execute(text("DELETE FROM agent_mcp_connection WHERE id=:id"), {"id": key})
    return success(request, {"id": key})
