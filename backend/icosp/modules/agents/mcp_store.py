"""Visible MCP connections and model function metadata. Credentials never enter catalog queries."""
import json
import re

from cryptography.fernet import InvalidToken
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.assets.model_registry import cipher
from . import mcp_transport


PUBLIC = "id,name,scope,endpoint_hint,has_bearer,has_headers,timeout_seconds,revision,tools,last_refreshed_at"
VISIBLE = "(owner_id=:owner OR scope='shared')"
TOOL_ID = re.compile(r"mcp_([0-9a-f]{32})_[0-9a-f]{16}")


def encoded(config):
    return cipher().encrypt(json.dumps(config, ensure_ascii=False).encode("utf-8"))


def decoded(row):
    try:
        return json.loads(cipher().decrypt(bytes(row["encrypted_config"])))
    except (InvalidToken, ValueError):
        raise ApiError(503, "MCP_CONFIG_UNAVAILABLE", "无法读取 MCP 凭据，请联系管理员") from None


def find(conn, owner, item_id, *, secret=False, lock=False):
    fields = PUBLIC + (",encrypted_config" if secret else "")
    query = f"SELECT {fields} FROM agent_mcp_connection WHERE id=:id AND {VISIBLE}"
    row = conn.execute(text(query + (" FOR UPDATE" if lock else "")), {"owner": owner, "id": item_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "MCP_NOT_FOUND", "MCP 连接不存在或无权访问")
    return row


def visible_tools(conn, owner, ids=None):
    query = f"SELECT id,name,scope,tools FROM agent_mcp_connection WHERE {VISIBLE}"
    params = {"owner": owner}
    if ids is not None:
        connection_ids = {match[1] for key in ids if (match := TOOL_ID.fullmatch(key))}
        if not connection_ids:
            return {}
        query += " AND id=ANY(:ids)"
        params["ids"] = sorted(connection_ids)
    result = {}
    for row in conn.execute(text(query + " ORDER BY name,id"), params).mappings():
        for tool in row["tools"]:
            if ids is None or tool["id"] in ids:
                result[tool["id"]] = {**tool, "scope": row["scope"], "group": "MCP · " + row["name"]}
    return result


def invoke(conn, owner, key, arguments, connection_id=None):
    match = TOOL_ID.fullmatch(key)
    if not match or (connection_id and connection_id != match[1]):
        raise ApiError(404, "MCP_TOOL_NOT_FOUND", "MCP 工具不存在或无权访问")
    row = find(conn, owner, match[1], secret=True)
    tool = next((tool for tool in row["tools"] if tool["id"] == key), None)
    if tool is None:
        raise ApiError(404, "MCP_TOOL_NOT_FOUND", "请刷新 MCP 工具目录后重试")
    with mcp_transport.connected(conn, decoded(row), row["timeout_seconds"]) as client:
        return client.call(tool, arguments)
