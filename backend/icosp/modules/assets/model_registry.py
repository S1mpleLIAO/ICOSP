"""Model visibility, credentials and OpenAI-compatible inference for platform clients."""
from contextlib import nullcontext
from ipaddress import ip_address
import json
import math
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
import httpx
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError


DEFAULT_ID = "siliconflow-bge-m3"
DEFAULT_BASE = "https://api.siliconflow.cn/v1"
DEFAULT_MODEL = "BAAI/bge-m3"
PUBLIC_FIELDS = "id,name,kind,scope,base_url,provider_model,created_at"


def normalize_base(value):
    base = value.strip().rstrip("/")
    invalid = ApiError(400, "MODEL_ENDPOINT_INVALID", "请输入有效的 HTTP(S) 服务地址，地址中不能包含凭据、查询参数或片段", "base_url")
    try:
        parsed = urlsplit(base)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or "%" in parsed.netloc or parsed.port == 0
                or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in base)
                or any(c in base for c in ("?", "#", chr(92)))):
            raise invalid
        normalized = str(httpx.URL(base)).rstrip("/")
        if len(normalized) > 512:
            raise invalid
        return normalized
    except (ValueError, httpx.InvalidURL):
        raise invalid from None


def configured_endpoints():
    endpoints = {DEFAULT_BASE: {"base_url": DEFAULT_BASE, "source": "builtin", "use_proxy": True}}
    for entry in os.getenv("ICOSP_MODEL_BASE_URLS", "").split(","):
        if entry.strip():
            try:
                base = normalize_base(entry)
            except ApiError:
                raise ApiError(503, "MODEL_CONFIG_INVALID", "管理员配置的模型服务地址无效") from None
            endpoints.setdefault(base, {"base_url": base, "source": "config", "use_proxy": True})
    return endpoints


def endpoints(conn):
    configured = configured_endpoints()
    rows = conn.execute(text("SELECT base_url,use_proxy FROM asset_model_endpoint ORDER BY base_url")).mappings()
    for row in rows:
        configured.setdefault(row["base_url"], {**row, "source": "admin"})
    return list(configured.values())


def resolve_endpoint(value, conn):
    base = normalize_base(value)
    configured = configured_endpoints().get(base)
    if configured:
        return configured
    row = conn.execute(text("SELECT base_url,use_proxy FROM asset_model_endpoint WHERE base_url=:base"),
                       {"base": base}).mappings().one_or_none()
    if row is None:
        raise ApiError(400, "MODEL_ENDPOINT_UNTRUSTED", "请选择平台已配置的服务地址", "base_url")
    return row


def model_proxy(base, use_proxy):
    proxy = os.getenv("ICOSP_MODEL_PROXY")
    if not proxy or not use_proxy:
        return None
    # The built-in provider is a fixed public destination; the proxy resolves its DNS.
    if base == DEFAULT_BASE:
        return proxy
    host = urlsplit(base).hostname.rstrip(".").lower()
    try:
        return proxy if ip_address(host).is_global else None
    except ValueError:
        pass
    if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan")):
        return None
    # A host resolver may stall when vendors are reachable only through the proxy.
    # getent honors the local NSS rules while keeping that lookup time bounded.
    try:
        lookup = subprocess.run(["/usr/bin/getent", "--", "ahosts", host], capture_output=True,
                                text=True, timeout=1, check=False)
    except subprocess.TimeoutExpired:
        return proxy
    addresses = [line.split()[0] for line in lookup.stdout.splitlines() if line.strip()]
    return proxy if all(ip_address(address).is_global for address in addresses) else None


def credential(name):
    directory = os.getenv("CREDENTIALS_DIRECTORY")
    if directory:
        try:
            return (Path(directory) / name).read_bytes().strip()
        except OSError:
            pass
    raise ApiError(503, "MODEL_CREDENTIAL_UNAVAILABLE", "模型凭据不可用，请联系管理员")


def cipher():
    try:
        return Fernet(credential("model-key"))
    except ValueError:
        raise ApiError(503, "MODEL_CREDENTIAL_UNAVAILABLE", "模型密钥配置无效，请联系管理员") from None


def encrypt_key(key):
    return cipher().encrypt(key.encode("ascii")) if key else None


def access_key(model):
    if model["id"] == DEFAULT_ID:
        # A deployment credential is exclusively bound to this model and destination.
        try:
            values = dict(line.split(":", 1) for line in credential("bgem3.env").decode().splitlines() if line.strip())
            if (model["base_url"] == DEFAULT_BASE and model["provider_model"] == DEFAULT_MODEL
                    and model["kind"] == "embedding" and model["scope"] == "shared"
                    and values.get("url", "").strip() == DEFAULT_BASE + "/embeddings"
                    and values.get("model", "").strip() == DEFAULT_MODEL):
                key = values.get("api-key", "").strip()
                if key and all(33 <= ord(c) <= 126 for c in key):
                    return key
        except (ValueError, UnicodeError):
            pass
        raise ApiError(503, "MODEL_CREDENTIAL_UNAVAILABLE", "平台嵌入模型凭据配置无效，请联系管理员")
    if model["encrypted_key"] is not None:
        try:
            return cipher().decrypt(bytes(model["encrypted_key"])).decode("ascii")
        except (InvalidToken, UnicodeError):
            raise ApiError(503, "MODEL_CREDENTIAL_UNAVAILABLE", "无法读取模型密钥，请联系管理员") from None
    return None


def get_model(owner_id, model_id, *, conn=None):
    with (engine.connect() if conn is None else nullcontext(conn)) as connection:
        row = connection.execute(text(f"""
            SELECT {PUBLIC_FIELDS},encrypted_key FROM asset_model
            WHERE id=:id AND (scope='shared' OR owner_id=:owner)
        """), {"id": model_id, "owner": owner_id}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "MODEL_NOT_FOUND", "模型不存在或无权使用")
        endpoint = resolve_endpoint(row["base_url"], connection)
    return {**row, "base_url": endpoint["base_url"], "use_proxy": endpoint["use_proxy"]}


def check_embedding_model(owner_id, model_id, *, conn=None):
    model = get_model(owner_id, model_id, conn=conn)
    if model["kind"] != "embedding":
        raise ApiError(400, "MODEL_KIND_INVALID", "请选择嵌入模型")
    return {field: model[field] for field in PUBLIC_FIELDS.split(",")}


def invalid_response():
    return ApiError(502, "MODEL_RESPONSE_INVALID", "模型服务返回的数据格式无效")


def post(model, path, body):
    base = model["base_url"]
    key = access_key(model)
    headers = {"Authorization": "Bearer " + key} if key else {}
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=False,
                          proxy=model_proxy(base, model["use_proxy"]), trust_env=False) as client:
            with client.stream("POST", base + path, headers=headers, json=body) as response:
                if response.status_code in (401, 403):
                    raise ApiError(502, "MODEL_AUTH_FAILED", "模型服务拒绝了访问凭据")
                if response.status_code == 429:
                    raise ApiError(429, "MODEL_RATE_LIMITED", "模型服务调用过于频繁，请稍后重试")
                if not response.is_success:
                    raise ApiError(502, "MODEL_REQUEST_FAILED", "模型服务拒绝了请求，请核对模型标识和配置")
                content = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    content.extend(chunk)
                    if len(content) > 4 * 1024 * 1024:
                        raise invalid_response()
                payload = json.loads(content)
                if not isinstance(payload, dict):
                    raise invalid_response()
                return payload
    except httpx.RequestError:
        raise ApiError(503, "MODEL_UNREACHABLE", "模型服务连接失败或已超时") from None
    except (ValueError, RecursionError):
        raise invalid_response() from None


def vectors(model, texts):
    result = []
    for start in range(0, len(texts), 16):
        batch = texts[start:start + 16]
        items = post(model, "/embeddings", {"model": model["provider_model"], "input": batch}).get("data")
        if not isinstance(items, list) or len(items) != len(batch):
            raise invalid_response()
        ordered = {}
        for item in items:
            if not isinstance(item, dict):
                raise invalid_response()
            index = item.get("index")
            vector = item.get("embedding")
            if (type(index) is not int or index not in range(len(batch)) or index in ordered
                    or not isinstance(vector, list) or not 1 <= len(vector) <= 8192):
                raise invalid_response()
            try:
                if not all(type(x) in (int, float) and math.isfinite(x) for x in vector):
                    raise invalid_response()
                values = [float(x) for x in vector]
            except OverflowError:
                raise invalid_response() from None
            if not any(values):
                raise invalid_response()
            ordered[index] = values
        result.extend(ordered[i] for i in range(len(batch)))
    if result and any(len(v) != len(result[0]) for v in result):
        raise invalid_response()
    return result


def embed(owner_id: str, model_id: str, texts: list[str], *, conn=None) -> list[list[float]]:
    model = get_model(owner_id, model_id, conn=conn)
    if model["kind"] != "embedding":
        raise ApiError(400, "MODEL_KIND_INVALID", "请选择嵌入模型")
    return vectors(model, texts)


def test_input(owner_id, model_id, content):
    model = get_model(owner_id, model_id)
    if model["kind"] == "embedding":
        vector = vectors(model, [content])[0]
        return {"kind": "embedding", "dimension": len(vector), "preview": vector[:8]}
    response = post(model, "/chat/completions", {"model": model["provider_model"],
                    "messages": [{"role": "user", "content": content}], "max_tokens": 256, "stream": False})
    try:
        answer = response["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            raise invalid_response()
    except (KeyError, IndexError, TypeError):
        raise invalid_response() from None
    return {"kind": "llm", "text": answer}
