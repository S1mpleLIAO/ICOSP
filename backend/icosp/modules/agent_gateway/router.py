"""Gateway configuration, model access and owner-scoped call history."""
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request
from pydantic import Field, field_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.agent_gateway.service import HISTORY_FIELDS, MODEL_ID, can_invoke, invoke, model
from icosp.modules.identity.auth import current_session, require_admin
from icosp.modules.identity.schemas import Input


router = APIRouter()


class EndpointUpdate(Input):
    enabled: bool


class GrantUpdate(EndpointUpdate):
    username: str = Field(pattern=r"^[A-Za-z0-9_]{3,32}$")


class LimitUpdate(Input):
    limit_per_minute: int = Field(ge=1, le=600)


class TextInput(Input):
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("请输入待统计的文本")
        return value


class Invocation(Input):
    target_kind: Literal["model"]
    target_version_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    input: TextInput


@router.get("/gateway/config")
def get_config(request: Request):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        session = current_session(conn, request)
        settings = model(conn)
        endpoints = conn.execute(text("""
            SELECT id,name,enabled FROM gateway_endpoint WHERE target_version_id=:target ORDER BY id
        """), {"target": MODEL_ID}).mappings().all()
        return success(request, {"target_version_id": MODEL_ID, "name": settings["name"],
                                 "limit_per_minute": settings["limit_per_minute"],
                                 "can_invoke": can_invoke(conn, session), "endpoints": [dict(e) for e in endpoints]})


@router.patch("/endpoints/{endpoint_id}")
def update_endpoint(endpoint_id: str, body: EndpointUpdate, request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        model(conn, lock=True)
        row = conn.execute(text("""
            UPDATE gateway_endpoint SET enabled=:enabled WHERE id=:id AND target_version_id=:target
            RETURNING id,name,enabled
        """), {"id": endpoint_id, "enabled": body.enabled, "target": MODEL_ID}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "ENDPOINT_NOT_FOUND", "服务端点不存在")
        return success(request, dict(row))


@router.put("/gateway/limit")
def update_limit(body: LimitUpdate, request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        conn.execute(text("UPDATE gateway_model SET limit_per_minute=:limit WHERE id=:target"),
                     {"target": MODEL_ID, "limit": body.limit_per_minute})
        return success(request, body.model_dump())


@router.put("/grants")
def update_grant(body: GrantUpdate, request: Request):
    username = body.username.lower()
    with engine.begin() as conn:
        require_admin(conn, request)
        model(conn, lock=True)
        owner = conn.execute(text("""
            SELECT id FROM platform_user WHERE issuer='local' AND login_name=:username FOR KEY SHARE
        """), {"username": username}).scalar_one_or_none()
        if owner is None:
            raise ApiError(404, "USER_NOT_FOUND", "本地用户不存在")
        conn.execute(text("""
            INSERT INTO gateway_grant(target_version_id,user_id,enabled) VALUES (:target,:owner,:enabled)
            ON CONFLICT(target_version_id,user_id) DO UPDATE SET enabled=EXCLUDED.enabled
        """), {"target": MODEL_ID, "owner": owner, "enabled": body.enabled})
        return success(request, {"username": username, "enabled": body.enabled})


@router.get("/gateway/grants")
def get_grants(request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        rows = conn.execute(text("""
            SELECT u.login_name AS username,g.enabled FROM gateway_grant g JOIN platform_user u ON u.id=g.user_id
            WHERE g.target_version_id=:target ORDER BY u.login_name
        """), {"target": MODEL_ID}).mappings()
        return success(request, {"items": [dict(row) for row in rows]})


@router.post("/invocations")
def submit_call(body: Invocation, request: Request,
                key: Annotated[str | None, Header(alias="X-Request-Key", min_length=1, max_length=128,
                                                  pattern=r"^[!-~]+$")] = None):
    with engine.begin() as conn:
        result, error = invoke(conn, request, body, key)
    if error is not None:
        raise error
    return success(request, result)


@router.get("/invocations")
def list_calls(request: Request, page: Annotated[int, Query(ge=1, le=2147483647)] = 1,
               page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        owner = current_session(conn, request)["user_id"]
        total = conn.execute(text("SELECT count(*) FROM gateway_invocation WHERE owner_id=:owner"),
                             {"owner": owner}).scalar_one()
        rows = conn.execute(text(f"""
            SELECT {HISTORY_FIELDS} FROM gateway_invocation WHERE owner_id=:owner
            ORDER BY created_at DESC,call_id DESC LIMIT :size OFFSET :offset
        """), {"owner": owner, "size": page_size, "offset": (page-1)*page_size}).mappings()
        return success(request, {"items": [dict(row) for row in rows], "total": total,
                                 "page": page, "page_size": page_size})


@router.get("/invocations/{call_id}")
def get_call(call_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        row = conn.execute(text(f"""
            SELECT {HISTORY_FIELDS},result_text FROM gateway_invocation WHERE owner_id=:owner AND call_id=:id
        """), {"owner": owner, "id": call_id}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "INVOCATION_NOT_FOUND", "调用记录不存在")
        detail = dict(row)
        result = detail.pop("result_text")
        detail["result"] = {"text": result} if result is not None else None
        return success(request, detail)
