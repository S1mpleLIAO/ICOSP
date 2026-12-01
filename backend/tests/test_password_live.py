"""Password acceptance against the development API, Mailpit and real PostgreSQL."""
import os
import re
import secrets
import time
from uuid import uuid4

import pytest
from argon2 import PasswordHasher

from test_identity_live import live, rejected, submit_together, success


pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1",
                               reason="requires the huairouCPU development services")


def request_reset(live, email):
    response = live.api.post("auth/password-reset-requests", json={"email": email})
    assert success(response, 202) == {"accepted": True}


def reset_link(live, email):
    before = set(live.messages(email))
    request_reset(live, email.upper())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        for message_id in set(live.messages(email)) - before:
            message = live.mailbox.get("message/" + message_id)
            message.raise_for_status()
            match = re.search(r"/reset-password#reset\?token=([A-Za-z0-9._~-]+)", message.json()["Text"])
            if match:
                return match[1]
        time.sleep(0.15)
    pytest.fail("reset message did not arrive for the generated account")


def reset(live, token, password):
    return live.api.post("auth/password-resets", json={"challenge_token": token, "new_password": password})


def test_change_reauthenticates_and_revokes_devices_and_pending_reset(live):
    account = live.account()
    registration = live.registration_form(account)
    new_password = secrets.token_urlsafe(24)
    assert rejected(reset(live, registration["challenge_token"], new_password), 400) == "CHALLENGE_INVALID"
    success(live.api.post("auth/registrations", json=registration), 201)
    first = live.login(account, account.username)
    second = live.login(account, account.email)
    token = reset_link(live, account.email)

    def change(password, replacement, field="current_password"):
        return live.api.post("me/password", json={field: password, "new_password": replacement}, headers=first)

    assert rejected(change("wrong", new_password), 403) == "REAUTH_FAILED"
    assert rejected(change(account.password, account.password), 400) == "INVALID_FIELD"
    assert rejected(change(account.password, "1234567890123456"), 400) == "INVALID_FIELD"
    assert success(change(account.password, new_password, "old_password"), 200) == {"changed": True}
    for headers in (first, second):
        assert rejected(live.api.get("me/profile", headers=headers), 401) == "SESSION_INVALID"
    assert rejected(reset(live, token, secrets.token_urlsafe(24)), 400) == "CHALLENGE_INVALID"
    assert rejected(live.api.post("auth/sessions", json={"identifier": account.email,
                    "password": account.password}), 401) == "INVALID_CREDENTIALS"
    account.password = new_password
    live.login(account, account.email)
    revision, = live.db.execute("SELECT credential_rev FROM local_credential WHERE email_key=%s",
                                (account.email,)).fetchone()
    assert revision == 2



def test_username_only_account_can_change_password(live):
    account = live.account()
    user_id = uuid4().hex
    try:
        with live.db.transaction():
            live.db.execute("""
                INSERT INTO platform_user (id, issuer, external_subject, login_name, display_name)
                VALUES (%s, 'local', %s, %s, %s)
            """, (user_id, user_id, account.username, account.display_name))
            live.db.execute("INSERT INTO local_credential (user_id, password_hash) VALUES (%s,%s)",
                            (user_id, PasswordHasher().hash(account.password)))
            live.db.execute("INSERT INTO user_profile (user_id) VALUES (%s)", (user_id,))
        headers = live.login(account, account.username)
        final_password = secrets.token_urlsafe(24)
        changed = live.api.post("me/password", json={"current_password": account.password,
                                "new_password": final_password}, headers=headers)
        assert success(changed, 200) == {"changed": True}
        assert rejected(live.api.get("me/profile", headers=headers), 401) == "SESSION_INVALID"
        account.password = final_password
        fresh = live.login(account, account.username)
        assert success(live.api.get("me/profile", headers=fresh), 200)["verified_email"] is None
    finally:
        live.db.execute("DELETE FROM platform_user WHERE id=%s AND issuer='local' AND login_name=%s",
                        (user_id, account.username))
    assert live.db.execute("SELECT count(*) FROM local_credential WHERE user_id=%s", (user_id,)).fetchone() == (0,)


def test_reset_is_single_use_and_checks_account_status_and_purpose(live):
    account = live.register()
    session = live.login(account, account.email)
    unknown = live.account()
    request_reset(live, unknown.email)
    unknown_count, = live.db.execute("SELECT count(*) FROM auth_challenge WHERE email_key=%s",
                                     (unknown.email,)).fetchone()
    assert unknown_count == 0 and not live.messages(unknown.email)

    first_token = reset_link(live, account.email)
    token = reset_link(live, account.email)
    replacements = (secrets.token_urlsafe(24), secrets.token_urlsafe(24))
    assert rejected(reset(live, first_token, replacements[0]), 400) == "CHALLENGE_INVALID"
    assert rejected(live.api.post("auth/registrations", json={"challenge_token": token,
                    "username": unknown.username, "display_name": "测试", "password": replacements[0]}),
                    400) == "CHALLENGE_INVALID"

    # Toggle only this disposable fixture's row to isolate the reset endpoint's status check.
    user_id = success(live.api.get("me/profile", headers=session), 200)["user_id"]
    live.db.execute("UPDATE platform_user SET enabled=false WHERE id=%s", (user_id,))
    assert rejected(reset(live, token, replacements[0]), 400) == "CHALLENGE_INVALID"
    live.db.execute("UPDATE platform_user SET enabled=true WHERE id=%s", (user_id,))
    assert rejected(reset(live, token, account.password), 400) == "INVALID_FIELD"

    responses = submit_together(lambda password: reset(live, token, password), *replacements)
    assert sorted(response.status_code for response in responses) == [200, 400]
    for password, response in zip(replacements, responses):
        if response.status_code == 200:
            assert success(response, 200) == {"changed": True}
            winner = password
        else:
            assert rejected(response, 400) == "CHALLENGE_INVALID"
    assert rejected(reset(live, token, replacements[0]), 400) == "CHALLENGE_INVALID"
    assert rejected(live.api.get("me/profile", headers=session), 401) == "SESSION_INVALID"
    assert rejected(live.api.post("auth/sessions", json={"identifier": account.username,
                    "password": account.password}), 401) == "INVALID_CREDENTIALS"
    account.password = winner
    live.login(account, account.username)
    revision, = live.db.execute("SELECT credential_rev FROM local_credential WHERE user_id=%s",
                                (user_id,)).fetchone()
    assert revision == 2
