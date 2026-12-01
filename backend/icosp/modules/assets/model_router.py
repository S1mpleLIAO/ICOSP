"""Authenticated shared and personal model management."""
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import Field, field_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.assets import model_registry as registry
from icosp.modules.identity.auth import current_session, require_admin
from icosp.modules.identity.schemas import Input


router = APIRouter(prefix="/models")


class Registration(Input):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["llm", "embedding"]
    scope: Literal["shared", "private"] = "private"
    provider_model: str = Field(min_length=1, max_length=160)
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = Field(default="", max_length=2048, repr=False, pattern=r"^[!-~]*$")

    @field_validator("name", "provider_model")
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("请输入模型名称和服务模型标识")
        return value


class TrustedEndpoint(Input):
    base_url: str = Field(min_length=1, max_length=512)
    use_proxy: bool = False


class ModelTest(Input):
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("请输入测试文本")
        return value


@router.get("")
def list_models(request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        rows = conn.execute(text(f"""
            SELECT {registry.PUBLIC_FIELDS} FROM asset_model WHERE scope='shared' OR owner_id=:owner
            ORDER BY scope DESC,created_at DESC,id DESC
        """), {"owner": owner}).mappings().all()
        addresses = registry.endpoints(conn)
    return success(request, {"items": [dict(row) for row in rows], "base_urls": [e["base_url"] for e in addresses],
                             "endpoints": addresses})


@router.post("/endpoints")
def add_endpoint(body: TrustedEndpoint, request: Request):
    with engine.begin() as conn:
        session = require_admin(conn, request)
        base = registry.normalize_base(body.base_url)
        if base in registry.configured_endpoints():
            raise ApiError(409, "MODEL_ENDPOINT_EXISTS", "该服务地址已可使用", "base_url")
        added = conn.execute(text("""
            INSERT INTO asset_model_endpoint(base_url,use_proxy,added_by) VALUES (:base,:proxy,:owner)
            ON CONFLICT DO NOTHING RETURNING base_url,use_proxy
        """), {"base": base, "proxy": body.use_proxy, "owner": session["user_id"]}).mappings().one_or_none()
        if added is None:
            raise ApiError(409, "MODEL_ENDPOINT_EXISTS", "该服务地址已可使用", "base_url")
    return success(request, {**added, "source": "admin"})


@router.post("")
def register_model(body: Registration, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        if body.scope == "shared" and not session["is_superadmin"]:
            raise ApiError(403, "FORBIDDEN", "只有平台管理员可以注册共享模型")
        base = registry.resolve_endpoint(body.base_url, conn)["base_url"]
        key = registry.encrypt_key(body.api_key)
        row = conn.execute(text(f"""
            INSERT INTO asset_model(id,name,kind,scope,owner_id,base_url,provider_model,encrypted_key)
            VALUES (:id,:name,:kind,:scope,:owner,:base_url,:provider_model,:encrypted_key)
            ON CONFLICT DO NOTHING RETURNING {registry.PUBLIC_FIELDS}
        """), {"id": uuid4().hex, "name": body.name, "kind": body.kind, "scope": body.scope,
               "owner": session["user_id"] if body.scope == "private" else None, "base_url": base,
               "provider_model": body.provider_model, "encrypted_key": key}).mappings().one_or_none()
        if row is None:
            raise ApiError(409, "MODEL_NAME_CONFLICT", "当前可见范围内已存在同名模型", "name")
    return success(request, dict(row))


@router.post("/{model_id}/test")
def run_test(model_id: str, body: ModelTest, request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
    return success(request, registry.test_input(owner, model_id, body.text))
