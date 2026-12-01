"""Change and recover verified local credentials."""
import logging
import secrets
from uuid import uuid4

from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, BackgroundTasks, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.core.mail import send_password_reset_email
from icosp.modules.identity.credentials import passwords
from icosp.modules.identity.auth import bucket, current_session, digest, expire_old_buckets, increment, source
from icosp.modules.identity.schemas import PasswordChange, PasswordReset, RegistrationRequest


router = APIRouter()
log = logging.getLogger(__name__)


def locked_credential(conn: Connection, user_id: str):
    # Administrative disable and password mutation both lock the user before its credential.
    enabled = conn.execute(text("""
        SELECT enabled FROM platform_user WHERE id = :id AND issuer = 'local' FOR UPDATE
    """), {"id": user_id}).scalar_one_or_none()
    if not enabled:
        return None
    return conn.execute(text("""
        SELECT user_id, credential_rev, password_hash, email_key, email_verified_at FROM local_credential
        WHERE user_id = :id FOR UPDATE
    """), {"id": user_id}).mappings().one_or_none()


def matches(password_hash: str, password: str) -> bool:
    try:
        return passwords.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def same_password():
    return ApiError(400, "INVALID_FIELD", "新密码须与当前密码不同", "new_password")


def reset_invalid():
    return ApiError(400, "CHALLENGE_INVALID", "重置链接无效或已过期")


def replace_password(conn: Connection, user_id: str, new_password: str):
    conn.execute(text("""
        UPDATE local_credential SET password_hash = :password_hash, credential_rev = credential_rev + 1,
                                    password_changed_at = clock_timestamp() WHERE user_id = :id
    """), {"id": user_id, "password_hash": passwords.hash(new_password)})
    conn.execute(text("""
        UPDATE auth_challenge SET revoked_at = clock_timestamp() WHERE user_id = :id
            AND purpose = 'reset' AND used_at IS NULL AND revoked_at IS NULL
    """), {"id": user_id})
    conn.execute(text("""
        UPDATE login_session SET revoked_at = clock_timestamp() WHERE user_id = :id AND revoked_at IS NULL
    """), {"id": user_id})


@router.post("/me/password")
def change_password(body: PasswordChange, request: Request):
    expire_old_buckets()
    with engine.begin() as conn:
        user_id = current_session(conn, request)["user_id"]
        ip_key, ip_hits = bucket(conn, "login-ip", source(request), 15)
        if ip_hits >= 30:
            raise ApiError(429, "RATE_LIMITED", "尝试次数过多，请稍后再试")
        credential = locked_credential(conn, user_id)
        if credential is None:
            raise ApiError(401, "SESSION_INVALID", "会话无效或已过期")
        # A concurrent change or disable may have revoked the session while the locks were pending.
        current_session(conn, request)
        account_key, hits = bucket(conn, "login-account", "id:" + user_id, 15)
        if hits >= 5:
            raise ApiError(429, "RATE_LIMITED", "尝试次数过多，请稍后再试")
        if matches(credential["password_hash"], body.current_password):
            if body.current_password == body.new_password:
                raise same_password()
            replace_password(conn, user_id, body.new_password)
            return success(request, {"changed": True})
        increment(conn, ip_key)
        increment(conn, account_key)
    raise ApiError(403, "REAUTH_FAILED", "当前密码校验失败")


def deliver_reset(email: str, token: str, challenge_id: str):
    try:
        send_password_reset_email(email, token)
    except Exception:
        log.warning("Password reset email delivery failed")
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE auth_challenge SET revoked_at = clock_timestamp()
                WHERE id = :id AND used_at IS NULL AND revoked_at IS NULL
            """), {"id": challenge_id})


@router.post("/auth/password-reset-requests", status_code=202)
def request_password_reset(body: RegistrationRequest, request: Request, background: BackgroundTasks):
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
        user_id = conn.execute(text("SELECT user_id FROM local_credential WHERE email_key = :email"),
                               {"email": body.email}).scalar_one_or_none()
        if user_id is None:
            return accepted
        credential = locked_credential(conn, user_id)
        if credential is None or credential["email_verified_at"] is None or credential["email_key"] != body.email:
            return accepted
        conn.execute(text("""
            UPDATE auth_challenge SET revoked_at = clock_timestamp()
            WHERE user_id = :id AND purpose = 'reset' AND used_at IS NULL AND revoked_at IS NULL
        """), {"id": user_id})
        token = "rst_" + secrets.token_urlsafe(32)
        challenge_id = uuid4().hex
        conn.execute(text("""
            INSERT INTO auth_challenge (id, purpose, user_id, email_key, issued_rev, token_digest, expires_at)
            VALUES (:id, 'reset', :user_id, :email, :rev, :token_digest, clock_timestamp() + interval '15 minutes')
        """), {"id": challenge_id, "user_id": user_id, "email": body.email,
               "rev": credential["credential_rev"], "token_digest": digest(token)})
    background.add_task(deliver_reset, body.email, token, challenge_id)
    return accepted


@router.post("/auth/password-resets")
def reset_password(body: PasswordReset, request: Request):
    token_digest = digest(body.challenge_token)
    with engine.begin() as conn:
        # Discover ownership without taking a challenge lock ahead of the account lock.
        user_id = conn.execute(text("""
            SELECT user_id FROM auth_challenge WHERE token_digest = :token_digest AND purpose = 'reset'
                AND used_at IS NULL AND revoked_at IS NULL AND expires_at > clock_timestamp()
        """), {"token_digest": token_digest}).scalar_one_or_none()
        if user_id is None:
            raise reset_invalid()
        credential = locked_credential(conn, user_id)
        if credential is None or credential["email_verified_at"] is None:
            raise reset_invalid()
        used = conn.execute(text("""
            UPDATE auth_challenge SET used_at = clock_timestamp()
            WHERE token_digest = :token_digest AND purpose = 'reset' AND user_id = :id
                AND email_key = :email AND issued_rev = :rev AND used_at IS NULL
                AND revoked_at IS NULL AND expires_at > clock_timestamp()
            RETURNING id
        """), {"token_digest": token_digest, "id": user_id, "email": credential["email_key"],
               "rev": credential["credential_rev"]}).scalar_one_or_none()
        if used is None:
            raise reset_invalid()
        if matches(credential["password_hash"], body.new_password):
            raise same_password()
        replace_password(conn, user_id, body.new_password)
    return success(request, {"changed": True})
