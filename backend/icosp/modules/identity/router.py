"""ICOSP local registration, revocable sessions and personal profile endpoints."""
import hashlib
import logging
import secrets
from datetime import timezone
from uuid import uuid4

from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, BackgroundTasks, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.core.mail import send_registration_email
from icosp.modules.identity.credentials import passwords
from icosp.modules.identity.schemas import Login, ProfilePatch, Registration, RegistrationRequest


router = APIRouter()
log = logging.getLogger(__name__)
dummy_password_hash = passwords.hash(secrets.token_urlsafe(32))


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


def deliver_challenge(email: str, token: str, challenge_id: str):
    try:
        send_registration_email(email, token)
    except Exception:
        log.warning("Registration email delivery failed")
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE auth_challenge SET revoked_at = now()
                WHERE id = :id AND used_at IS NULL AND revoked_at IS NULL
            """), {"id": challenge_id})


@router.post("/auth/registration-requests", status_code=202)
def request_registration(body: RegistrationRequest, request: Request, background: BackgroundTasks):
    accepted = success(request, {"accepted": True})
    expire_old_buckets()
    with engine.begin() as conn:
        ip_key, ip_hits = bucket(conn, "mail-ip", source(request), 60)
        if ip_hits >= 30:
            return accepted
        increment(conn, ip_key)
        mail_key, mail_hits = bucket(conn, "mail-address", body.email, 60)
        if mail_hits >= 3:
            return accepted
        increment(conn, mail_key)
        conn.execute(text("""
            UPDATE auth_challenge SET revoked_at = now()
            WHERE purpose = 'register' AND email_key = :email
              AND used_at IS NULL AND revoked_at IS NULL
        """), {"email": body.email})
        # Confirmation may have finished while the preceding UPDATE waited on its row.
        if conn.execute(text("SELECT 1 FROM local_credential WHERE email_key = :email"),
                        {"email": body.email}).scalar():
            return accepted
        token = "reg_" + secrets.token_urlsafe(32)
        challenge_id = uuid4().hex
        conn.execute(text("""
            INSERT INTO auth_challenge (id, purpose, email_key, token_digest, expires_at)
            VALUES (:id, 'register', :email, :token_digest, clock_timestamp() + interval '15 minutes')
        """), {"id": challenge_id, "email": body.email, "token_digest": digest(token)})
    background.add_task(deliver_challenge, body.email, token, challenge_id)
    return accepted


def challenge_invalid():
    return ApiError(400, "CHALLENGE_INVALID", "验证链接无效或已过期")


@router.post("/auth/registrations", status_code=201)
def register(body: Registration, request: Request):
    user_id = uuid4().hex
    with engine.begin() as conn:
        email = conn.execute(text("""
            UPDATE auth_challenge SET used_at = clock_timestamp()
            WHERE purpose = 'register' AND token_digest = :token_digest AND used_at IS NULL
              AND revoked_at IS NULL AND expires_at > clock_timestamp()
            RETURNING email_key
        """), {"token_digest": digest(body.challenge_token)}).scalar_one_or_none()
        if email is None:
            raise challenge_invalid()
        inserted = conn.execute(text("""
            INSERT INTO platform_user (id, issuer, external_subject, login_name, display_name)
            VALUES (:id, 'local', :id, :username, :display_name)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"id": user_id, "username": body.username, "display_name": body.display_name}).scalar()
        if inserted is None:
            raise ApiError(409, "USERNAME_TAKEN", "用户名已被使用", "username")
        credential = conn.execute(text("""
            INSERT INTO local_credential (user_id, email_key, email_verified_at, password_hash, password_changed_at)
            VALUES (:id, :email, now(), :password_hash, now())
            ON CONFLICT (email_key) DO NOTHING RETURNING user_id
        """), {"id": user_id, "email": email, "password_hash": passwords.hash(body.password)}).scalar()
        if credential is None:
            raise challenge_invalid()
        conn.execute(text("INSERT INTO user_profile (user_id) VALUES (:id)"), {"id": user_id})
    return success(request, {"user_id": user_id, "display_name": body.display_name})


@router.post("/auth/sessions", status_code=201)
def login(body: Login, request: Request):
    identifier = body.identifier.strip().lower()
    expire_old_buckets()
    with engine.begin() as conn:
        ip_key, ip_hits = bucket(conn, "login-ip", source(request), 15)
        if ip_hits >= 30:
            raise ApiError(429, "RATE_LIMITED", "尝试次数过多，请稍后再试")
        condition = "c.email_key" if "@" in identifier else "u.login_name"
        account = conn.execute(text(f"""
            SELECT u.id, u.enabled, c.password_hash, c.credential_rev
            FROM platform_user u JOIN local_credential c ON c.user_id = u.id
            WHERE u.issuer = 'local' AND {condition} = :identifier
            FOR UPDATE OF u, c
        """), {"identifier": identifier}).mappings().one_or_none()
        account_key, account_hits = bucket(conn, "login-account", "id:" + account["id"]
                                            if account else "unknown:" + identifier, 15)
        if account_hits >= 5:
            raise ApiError(429, "RATE_LIMITED", "尝试次数过多，请稍后再试")
        try:
            valid = passwords.verify(account["password_hash"] if account else dummy_password_hash, body.password)
        except VerifyMismatchError:
            valid = False
        if valid and account and account["enabled"]:
            token = "loc_" + secrets.token_urlsafe(32)
            expires_at = conn.execute(text("""
                INSERT INTO login_session (id, user_id, token_digest, issued_rev, issued_at, expires_at)
                VALUES (:id, :user_id, :token_digest, :rev, now(), now() + interval '8 hours')
                RETURNING expires_at
            """), {"id": uuid4().hex, "user_id": account["id"], "token_digest": digest(token),
                   "rev": account["credential_rev"]}).scalar_one()
            conn.execute(text("UPDATE platform_user SET last_seen_at = now() WHERE id = :id"),
                         {"id": account["id"]})
            return success(request, {"user_id": account["id"], "access_token": token,
                                     "expires_at": expires_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")})
        increment(conn, ip_key)
        increment(conn, account_key)
    # Commit both failure counters before returning the uniform public error.
    raise ApiError(401, "INVALID_CREDENTIALS", "账号或密码无效")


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


@router.delete("/auth/sessions/current")
def logout(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request, logout=True)
        conn.execute(text("UPDATE login_session SET revoked_at = now() WHERE id = :id"), {"id": session["id"]})
    return success(request, {"signed_out": True})


@router.get("/me/profile")
def get_profile(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        user_id = session["user_id"]
        row = conn.execute(text("""
            SELECT p.user_id, u.display_name, p.full_name, p.phone, p.organization,
                   p.department, p.avatar_ref, c.email_key AS verified_email, p.profile_rev
            FROM user_profile p JOIN platform_user u ON u.id = p.user_id
            LEFT JOIN local_credential c ON c.user_id = p.user_id
            WHERE p.user_id = :id
        """), {"id": user_id}).mappings().one()
    return success(request, {**row, "is_superadmin": session["is_superadmin"]})


@router.patch("/me/profile")
def patch_profile(body: ProfilePatch, request: Request):
    changes = body.model_dump(exclude_unset=True, exclude={"profile_rev"})
    display_name = changes.pop("display_name", None)
    # Keys originate exclusively from ProfilePatch's declared editable fields.
    assignments = [f"{name} = :{name}" for name in changes]
    assignments.extend(["profile_rev = profile_rev + 1", "updated_at = now()"])
    with engine.begin() as conn:
        user_id = current_session(conn, request)["user_id"]
        revision = conn.execute(text(f"""
            UPDATE user_profile SET {", ".join(assignments)}
            WHERE user_id = :id AND profile_rev = :expected RETURNING profile_rev
        """), {"id": user_id, "expected": body.profile_rev, **changes}).scalar_one_or_none()
        if revision is None:
            raise ApiError(409, "PROFILE_CONFLICT", "资料已更新，请重新读取")
        if display_name is not None:
            conn.execute(text("UPDATE platform_user SET display_name = :name, updated_at = now() WHERE id = :id"),
                         {"id": user_id, "name": display_name})
    return success(request, {"user_id": user_id, "profile_rev": revision})


@router.get("/admin/user-center/summary")
def user_center_summary(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        if not session["is_superadmin"]:
            raise ApiError(403, "FORBIDDEN", "此操作需要平台超级管理员权限")
        counts = conn.execute(text("""
            SELECT count(*) AS total_users, count(*) FILTER (WHERE enabled) AS enabled_users
            FROM platform_user
        """)).mappings().one()
    return success(request, dict(counts))
