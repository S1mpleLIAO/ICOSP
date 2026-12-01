"""Shared authentication, request limits and session authorization for identity routes."""
import hashlib
import secrets

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from icosp.core.db import engine
from icosp.core.errors import ApiError


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def bucket(conn: Connection, namespace: str, value: str, minutes: int):
    """Lock this source or account window until its attempt has been accounted for."""
    key = namespace + ":" + digest(value)
    hits = conn.execute(text("""
        INSERT INTO auth_rate_limit AS r (bucket_key, window_start, hits)
        VALUES (:key, clock_timestamp(), 0)
        ON CONFLICT (bucket_key) DO UPDATE SET
            hits = CASE WHEN r.window_start <= EXCLUDED.window_start - make_interval(mins => :minutes)
                        THEN 0 ELSE r.hits END,
            window_start = CASE WHEN r.window_start <= EXCLUDED.window_start - make_interval(mins => :minutes)
                                THEN EXCLUDED.window_start ELSE r.window_start END
        RETURNING hits
    """), {"key": key, "minutes": minutes}).scalar_one()
    return key, hits


def increment(conn: Connection, key: str):
    conn.execute(text("UPDATE auth_rate_limit SET hits = hits + 1 WHERE bucket_key = :key"), {"key": key})


def expire_old_buckets():
    if secrets.randbelow(32) != 0:
        return
    # Release cleanup locks before acquiring request-specific source and account locks.
    with engine.begin() as conn:
        conn.execute(text("""
            DELETE FROM auth_rate_limit WHERE bucket_key IN (
                SELECT bucket_key FROM auth_rate_limit
                WHERE window_start < now() - interval '2 hours'
                LIMIT 128 FOR UPDATE SKIP LOCKED)
        """))


def source(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def current_session(conn: Connection, request: Request, *, logout=False):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if not token and not logout:
        raise ApiError(401, "KEY_INVALID", "请先登录")
    if scheme.lower() == "bearer" and token.startswith("loc_") and len(token) <= 128:
        lock = " FOR UPDATE OF s" if logout else ""
        session = conn.execute(text("""
            SELECT s.id, s.user_id, EXISTS (
                SELECT 1 FROM platform_user_role grant_row JOIN platform_role role ON role.id = grant_row.role_id
                WHERE grant_row.user_id = s.user_id AND role.code = 'superadmin'
                  AND role.scope = 'platform' AND role.enabled
            ) AS is_superadmin FROM login_session s
            JOIN platform_user u ON u.id = s.user_id
            JOIN local_credential c ON c.user_id = u.id
            WHERE s.token_digest = :token_digest AND s.revoked_at IS NULL
              AND s.expires_at > clock_timestamp() AND u.enabled AND c.credential_rev = s.issued_rev
        """ + lock), {"token_digest": digest(token)}).mappings().one_or_none()
        if session:
            return session
    raise ApiError(401, "SESSION_INVALID", "会话无效或已过期")


def require_admin(conn: Connection, request: Request):
    session = current_session(conn, request)
    if not session["is_superadmin"]:
        raise ApiError(403, "FORBIDDEN", "此操作需要平台超级管理员权限")
    return session
