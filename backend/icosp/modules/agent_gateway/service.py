"""Synchronous invocation of the built-in text preview replicas."""
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic_ns
from uuid import uuid4

from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.identity.auth import current_session


MODEL_ID = "text-preview-v1"
HISTORY_FIELDS = "call_id,target_version_id,status,error_code,endpoint_id,created_at,elapsed_ms"


@dataclass(frozen=True)
class TextPreview:
    name: str

    def invoke(self, content: str) -> str:
        return f"{self.name} · 共 {len(content)} 个字符，{len(content.splitlines())} 行。"


REPLICAS = {"text-local-a": TextPreview("本地端点 A"), "text-local-b": TextPreview("本地端点 B")}


def model(conn, *, lock=False):
    return conn.execute(text("SELECT * FROM gateway_model WHERE id=:id" + (" FOR UPDATE" if lock else "")),
                        {"id": MODEL_ID}).mappings().one()


def can_invoke(conn, session):
    if session["is_superadmin"]:
        return True
    return conn.execute(text("""
        SELECT EXISTS (SELECT FROM gateway_grant WHERE user_id=:owner AND target_version_id=:target AND enabled)
    """), {"owner": session["user_id"], "target": MODEL_ID}).scalar_one()


def invocation_result(row):
    return {"call_id": row["call_id"], "result": {"text": row["result_text"]},
            "endpoint_id": row["endpoint_id"], "elapsed_ms": row["elapsed_ms"]}


def invoke(conn, request, body, key):
    started = monotonic_ns()
    current_session(conn, request)
    # The model row orders grant, endpoint and policy changes with admissions and round robin.
    settings = model(conn, lock=True)
    session = current_session(conn, request)
    params = {"owner": session["user_id"], "target": body.target_version_id, "key": key,
              "created_at": conn.execute(text("SELECT clock_timestamp()")).scalar_one()}
    try:
        if body.target_version_id != MODEL_ID:
            raise ApiError(404, "TARGET_NOT_FOUND", "服务版本不存在")
        if not can_invoke(conn, session):
            raise ApiError(403, "FORBIDDEN", "当前账号未获此服务调用授权")
        fingerprint = None
        if key is not None:
            fingerprint = sha256(body.input.text.encode()).hexdigest()
            previous = conn.execute(text("""
                SELECT call_id,result_text,endpoint_id,elapsed_ms,target_version_id,input_digest
                FROM gateway_invocation WHERE owner_id=:owner AND request_key=:key
            """), params).mappings().one_or_none()
            if previous is not None:
                if (previous["target_version_id"], previous["input_digest"]) != (body.target_version_id, fingerprint):
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该请求键已用于其他调用参数")
                return invocation_result(previous), None

        used = conn.execute(text("""
            SELECT count(*) FROM gateway_invocation WHERE owner_id=:owner AND target_version_id=:target
                AND status='succeeded' AND created_at >= date_trunc('minute', CAST(:created_at AS timestamptz))
        """), params).scalar_one()
        if used >= settings["limit_per_minute"]:
            raise ApiError(429, "RATE_LIMITED", "已达到本分钟调用上限，请在下一分钟重试")
        endpoint_id = conn.execute(text("""
            SELECT id FROM gateway_endpoint WHERE target_version_id=:target AND enabled
            ORDER BY (id > :last) DESC,id LIMIT 1
        """), {**params, "last": settings["last_endpoint_id"] or ""}).scalar_one_or_none()
        if endpoint_id is None:
            raise ApiError(503, "NO_ENDPOINT_AVAILABLE", "服务当前没有启用的端点")
        result_text = REPLICAS[endpoint_id].invoke(body.input.text)
    except ApiError as error:
        conn.execute(text("""
            INSERT INTO gateway_invocation(call_id,owner_id,target_version_id,created_at,elapsed_ms,status,error_code)
            VALUES (:id,:owner,:target,:created_at,:elapsed,'denied',:code)
        """), {**params, "id": uuid4().hex, "elapsed": (monotonic_ns()-started)//1_000_000, "code": error.code})
        # The router commits this audit before returning the recorded business error.
        return None, error

    conn.execute(text("UPDATE gateway_model SET last_endpoint_id=:endpoint WHERE id=:target"),
                 {**params, "endpoint": endpoint_id})
    row = conn.execute(text("""
        INSERT INTO gateway_invocation(call_id,owner_id,target_version_id,created_at,elapsed_ms,status,
                                       endpoint_id,result_text,request_key,input_digest)
        VALUES (:id,:owner,:target,:created_at,:elapsed,'succeeded',:endpoint,:result,:key,:fingerprint)
        RETURNING call_id,endpoint_id,result_text,elapsed_ms
    """), {**params, "id": uuid4().hex, "elapsed": (monotonic_ns()-started)//1_000_000, "endpoint": endpoint_id,
           "result": result_text, "fingerprint": fingerprint}).mappings().one()
    return invocation_result(row), None
