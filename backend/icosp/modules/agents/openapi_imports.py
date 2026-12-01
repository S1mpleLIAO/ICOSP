"""User-installed OpenAPI GET operations on a fixed service, with per-call outbound checks."""
from hashlib import sha256
from http.client import HTTPException
import json
import os
import re
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import Field, StringConstraints, ValidationError
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from icosp.modules.identity.schemas import Input
from . import mcp_store, mcp_transport as network, openapi_tools as compiler
from .mcp_router import check_manage, permitted, unbind


router = APIRouter(prefix="/openapi-imports")
PUBLIC = "id,name,scope,endpoint_hint,has_key,trust_internal,tools,skipped_methods"
ID = re.compile(r"oas_([0-9a-f]{32})_[0-9a-f]{16}")
METHODS = {"post", "put", "patch", "delete", "head", "options", "trace"}


class Create(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    scope: Literal["personal", "shared"]
    base_url: str = Field(min_length=1, max_length=2048)
    document_text: str = Field(alias="schema_json", min_length=2, max_length=512_000)
    api_key: str = Field(default="", max_length=8192)
    auth_header: str = Field(default="Authorization", min_length=1, max_length=80)
    trust_internal: bool = False


class TestCall(Input):
    arguments: dict


def bad_schema(message):
    return ApiError(400, "OPENAPI_SCHEMA_INVALID", message, "schema_json")


def compile_document(body, key):
    try:
        base = compiler.service_url(body.base_url)
        scheme, _, _, authority, base_path, _ = network.parse_url(base)
        if "?" in body.base_url or "#" in body.base_url or "//" in base_path:
            raise ValueError
        base = scheme + "://" + authority + base_path.rstrip("/")
    except (ValueError, TypeError, ApiError):
        raise ApiError(400, "OPENAPI_BASE_INVALID", "基础地址须为固定 HTTP(S) 地址，不含查询、片段或凭据", "base_url") from None
    try:
        raw = json.loads(body.document_text)
        if (not isinstance(raw, dict) or not isinstance(raw.get("paths"), dict)
                or not re.fullmatch(r"3\.[01]\.\d+", raw.get("openapi", "")) or len(raw["paths"]) > 200):
            raise ValueError
        normalized = {"openapi": raw["openapi"], "info": {"title": body.name},
                      "servers": [{"url": base}], "paths": {}}
        skipped = 0
        for path, item in raw["paths"].items():
            skipped += len(METHODS & item.keys())
            if "get" not in item:
                continue
            if "$ref" in item or "servers" in item:
                raise ValueError
            get = item["get"]
            if "servers" in get or "requestBody" in get or "$ref" in get:
                raise ValueError
            params = [*item.get("parameters", []), *get.get("parameters", [])]
            if len(params) > 40:
                raise ValueError
            for param in params:
                if not isinstance(param, dict):
                    raise ValueError
                default_style = "simple" if param.get("in") == "path" else "form"
                if ("$ref" in param or "content" in param
                        or param.get("allowReserved", False) or param.get("allowEmptyValue", False)
                        or param.get("style", default_style) != default_style):
                    raise ValueError
            op = {k: get[k] for k in ("operationId", "summary", "description") if k in get}
            op.update(parameters=params)
            op["x-icosp-public-tool"] = True
            normalized["paths"][path] = {"get": op}
        if not normalized["paths"] or len(normalized["paths"]) > 100:
            raise bad_schema("每份文档应包含 1–100 个带 operationId 的 GET 操作")
        ops = compiler.operations(normalized)
        tools = []
        for op in ops.values():
            operation_id = op.id.removeprefix("api_")
            digest = sha256(operation_id.encode()).hexdigest()[:16]
            tools.append({"id": "oas_" + key + "_" + digest, "name": op.name, "description": op.description,
                          "operation_id": operation_id, "path": op.path, "input_schema": op.arguments.model_json_schema()})
        serialized = json.dumps(tools, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode("utf-8")) > 512000 or chr(92) + "u0000" in serialized:
            raise ValueError
        return base, normalized, tools, skipped
    except ApiError:
        raise
    except (ValueError, KeyError, AttributeError, IndexError, TypeError, OverflowError, RecursionError):
        raise bad_schema("请检查 OpenAPI 3.0/3.1 JSON、唯一 operationId、路径以及内联的简单 path/query 参数") from None


def target(conn, config, approved):
    base = config["base"]
    trusted = {value.strip().rstrip("/"): True for value in os.getenv("ICOSP_OPENAPI_TRUSTED_BASE_URLS", "").split(",") if value.strip()}
    if approved:
        trusted[base.rstrip("/")] = True
    try:
        return network.destination(conn, base, 10, trusted=trusted)
    except ApiError as exc:
        if exc.status == 403:
            raise ApiError(403, "OPENAPI_ENDPOINT_UNTRUSTED", "内网或 HTTP 基础地址需要管理员批准", "base_url") from None
        raise ApiError(400, "OPENAPI_ENDPOINT_INVALID", "基础地址无效或无法解析", "base_url") from None


def request_headers(body):
    token = body.api_key
    bearer = body.auth_header.lower() == "authorization"
    if not token:
        return {}
    try:
        return network.config_headers(token if bearer else "", {} if bearer else {body.auth_header: token})
    except ApiError:
        raise ApiError(400, "OPENAPI_KEY_INVALID", "请检查密钥与请求头名称", "api_key") from None


def public(row, session):
    return {**{key: row[key] for key in PUBLIC.split(",")}, "can_manage": permitted(session, row["scope"])}


def visible_tools(conn, owner, ids=None):
    sql = f"SELECT id,name,scope,tools FROM agent_openapi_import WHERE {mcp_store.VISIBLE}"
    params = {"owner": owner}
    if ids is not None:
        group_ids = {m[1] for key in ids if (m := ID.fullmatch(key))}
        if not group_ids:
            return {}
        sql += " AND id=ANY(:ids)"
        params["ids"] = sorted(group_ids)
    result = {}
    for group in conn.execute(text(sql + " ORDER BY name,id"), params).mappings():
        for tool in group["tools"]:
            if ids is None or tool["id"] in ids:
                result[tool["id"]] = {**tool, "scope": group["scope"], "group": "OpenAPI · " + group["name"]}
    return result


def owned(conn, owner, key, lock=False):
    row = conn.execute(text(f"SELECT * FROM agent_openapi_import WHERE id=:id AND {mcp_store.VISIBLE}" +
                            (" FOR UPDATE" if lock else "")), {"id": key, "owner": owner}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "OPENAPI_IMPORT_NOT_FOUND", "工具集不存在或无权访问")
    return row


def invoke(conn, owner, key, arguments, group_id=None):
    match = ID.fullmatch(key)
    if not match or (group_id and match[1] != group_id):
        raise ApiError(404, "OPENAPI_OPERATION_NOT_FOUND", "查询操作不存在")
    row = owned(conn, owner, match[1])
    meta = next((entry for entry in row["tools"] if entry["id"] == key), None)
    if meta is None:
        raise ApiError(404, "OPENAPI_OPERATION_NOT_FOUND", "查询操作不存在")
    config = mcp_store.decoded(row)
    document = config["document"]
    document["paths"] = {meta["path"]: document["paths"][meta["path"]]}
    op = compiler.operations(document)["api_" + meta["operation_id"]]
    try:
        args = op.arguments.model_validate(arguments).model_dump(exclude_unset=True)
    except ValidationError:
        raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "参数名称、类型或取值不符合操作定义") from None
    path, query = op.target(args)
    query = {k: str(v).lower() if isinstance(v, bool) else v for k, v in query.items()}
    deadline = monotonic() + 10
    dest = target(conn, config, row["trust_internal"])
    resource = dest[4].rstrip("/") + path + ("?" + urlencode(query) if query else "")
    headers = {**config["headers"], "Host": dest[3], "Accept": "application/json", "Accept-Encoding": "identity"}
    error = ApiError(502, "OPENAPI_REQUEST_FAILED", "查询服务未能返回有效 JSON，请检查服务和凭据")
    try:
        with network.timed_connection(dest, deadline) as (connection, sock):
            connection.request("GET", resource, headers=headers)
            response = connection.getresponse()
            try:
                mime = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
                if (not 200 <= response.status < 300 or response.getheader("Content-Encoding", "identity") != "identity"
                        or not (mime == "application/json" or mime.endswith("+json"))):
                    raise error
                raw = b"".join(network.chunks(response, sock, deadline, compiler.MAX_RESPONSE))
                result = network.safe_json(raw)
                if network.ResponsePrivacy(config["base"], config["headers"], config["key"]).contains(result):
                    raise error
                return result
            finally:
                response.close()
    except (ApiError, OSError, HTTPException, ValueError, RecursionError):
        raise error from None


@router.get("")
def list_imports(request: Request):
    with engine.connect() as conn:
        session = current_session(conn, request)
        rows = conn.execute(text(f"SELECT {PUBLIC} FROM agent_openapi_import WHERE {mcp_store.VISIBLE} ORDER BY name,id"),
                            {"owner": session["user_id"]}).mappings()
        items = [public(row, session) for row in rows]
    return success(request, {"items": items, "can_manage_shared": session["is_superadmin"]})


@router.post("")
def create_import(body: Create, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        check_manage(session, body.scope)
        if body.trust_internal and not session["is_superadmin"]:
            raise ApiError(403, "FORBIDDEN", "批准内网或 HTTP 服务需要平台管理员权限")
        key = uuid4().hex
        base, document, tools, skipped = compile_document(body, key)
        config = {"base": base, "document": document, "headers": request_headers(body), "key": body.api_key}
        privacy = network.ResponsePrivacy(base, config["headers"], body.api_key)
        if privacy.contains([body.name, tools]):
            raise bad_schema("公开名称、操作描述或参数定义中包含私有服务路径或凭据，请移除后导入")
        target(conn, config, body.trust_internal)
        row = conn.execute(text(f"""
            INSERT INTO agent_openapi_import(id,name,owner_id,scope,endpoint_hint,has_key,trust_internal,encrypted_config,tools,skipped_methods)
            VALUES (:id,:name,:owner,:scope,:hint,:has_key,:approved,:config,CAST(:tools AS jsonb),:skipped)
            RETURNING {PUBLIC}
        """), {"id": key, "name": body.name, "owner": session["user_id"] if body.scope == "personal" else None,
               "scope": body.scope, "hint": network.origin(base), "has_key": bool(body.api_key), "approved": body.trust_internal,
               "config": mcp_store.encoded(config), "tools": json.dumps(tools), "skipped": skipped}).mappings().one()
    return success(request, public(row, session))


@router.post("/{key}/tools/{tool_id}/test")
def test_operation(key: str, tool_id: str, body: TestCall, request: Request):
    with engine.connect() as conn:
        session = current_session(conn, request)
        result = invoke(conn, session["user_id"], tool_id, body.arguments, group_id=key)
    return success(request, {"result": result})


@router.delete("/{key}")
def remove_import(key: str, request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        row = owned(conn, session["user_id"], key, lock=True)
        check_manage(session, row["scope"])
        unbind(conn, {tool["id"] for tool in row["tools"]})
        conn.execute(text("DELETE FROM agent_openapi_import WHERE id=:id"), {"id": key})
    return success(request, {"id": key})
