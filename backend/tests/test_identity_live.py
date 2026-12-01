"""Identity acceptance tests for the huairouCPU development services.

Activate ICOSP, source config/db-env.sh and config/mailbox-admin.env, then run
ICOSP_RUN_LIVE_TESTS=1 python -m pytest -q backend/tests/test_identity_live.py.
The tests delete their own generated accounts and mail. Rate windows expire normally.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
import re
import secrets
from threading import Barrier
import time
from uuid import uuid4

import httpx
import psycopg
import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("ICOSP_RUN_LIVE_TESTS") != "1",
    reason="requires huairouCPU development services; set ICOSP_RUN_LIVE_TESTS=1",
)


def success(response, status):
    assert response.status_code == status, f"{response.request.url.path}: HTTP {response.status_code}"
    body = response.json()
    assert body["request_id"]
    return body["data"]


def rejected(response, *statuses):
    assert response.status_code in statuses, f"{response.request.url.path}: HTTP {response.status_code}"
    body = response.json()
    assert body["request_id"]
    assert body["error"]["code"]
    assert body["error"]["message"]
    return body["error"]["code"]


@dataclass(repr=False)
class Account:
    username: str
    email: str
    password: str
    display_name: str


class DevelopmentServices:
    def __init__(self, api, mailbox, db):
        self.api = api
        self.mailbox = mailbox
        self.db = db
        self.emails = []

    def account(self):
        username = "icospqa_" + uuid4().hex[:16]
        email = username + "@example.invalid"
        self.emails.append(email)
        return Account(username, email, secrets.token_urlsafe(24), "验收 " + username)

    def messages(self, email):
        response = self.mailbox.get("search", params={"query": "to:" + email})
        response.raise_for_status()
        return [
            msg["ID"] for msg in response.json()["messages"]
            if [recipient["Address"].lower() for recipient in msg["To"]] == [email]
        ]

    def registration_form(self, account):
        response = self.api.post("auth/registration-requests", json={"email": account.email})
        success(response, 202)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            ids = self.messages(account.email)
            if ids:
                break
            time.sleep(0.15)
        else:
            pytest.fail("registration message did not arrive for the generated account")
        response = self.mailbox.get("message/" + ids[0])
        response.raise_for_status()
        message = response.json()
        match = re.search(r"/#register\?token=([A-Za-z0-9._~-]+)", message["Text"] or message["HTML"])
        if match is None:
            pytest.fail("registration link missing from the message")
        return dict(challenge_token=match[1], username=account.username,
                    password=account.password, display_name=account.display_name)

    def register(self):
        account = self.account()
        form = self.registration_form(account)
        success(self.api.post("auth/registrations", json=form), 201)
        return account

    def login(self, account, identifier):
        response = self.api.post("auth/sessions", json={"identifier": identifier, "password": account.password})
        token = success(response, 201)["access_token"]
        assert token
        return {"Authorization": "Bearer " + token}

    def cleanup(self):
        if not self.emails:
            return
        with self.db.transaction():
            self.db.execute("DELETE FROM auth_challenge WHERE email_key = ANY(%s)", (self.emails,))
            self.db.execute(
                """DELETE FROM platform_user AS u USING local_credential AS c
                   WHERE u.id = c.user_id AND u.issuer = 'local' AND c.email_key = ANY(%s)""",
                (self.emails,),
            )
        for email in self.emails:
            ids = self.messages(email)
            if ids:
                self.mailbox.request("DELETE", "messages", json={"IDs": ids}).raise_for_status()


@pytest.fixture
def live():
    expected = {"PGHOST": "127.0.0.1", "PGPORT": "55435", "PGDATABASE": "icosp", "PGUSER": "icosp"}
    assert all(os.getenv(key) == value for key, value in expected.items()), "source ICOSP config/db-env.sh"
    auth = (os.environ["ICOSP_MAILPIT_USER"], os.environ["ICOSP_MAILPIT_PASSWORD"])
    with (
        httpx.Client(base_url="http://127.0.0.1:18080/api/v1/", trust_env=False, timeout=10) as api,
        httpx.Client(base_url="http://127.0.0.1:18025/api/v1/", auth=auth, trust_env=False, timeout=5) as mail,
        psycopg.connect(connect_timeout=3, autocommit=True) as db,
    ):
        target = db.execute("SELECT current_database(), current_user, inet_server_port()").fetchone()
        assert target == ("icosp", "icosp", 55435)
        mail.get("info").raise_for_status()
        rejected(api.get("me/profile"), 401)
        services = DevelopmentServices(api, mail, db)
        try:
            yield services
        finally:
            services.cleanup()


def submit_together(operation, first, second):
    start = Barrier(2)

    def submit(value):
        start.wait(timeout=5)
        return operation(value)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(submit, (first, second)))


def test_duplicate_registration_submission_creates_one_account(live):
    account = live.account()
    form = live.registration_form(account)
    responses = submit_together(lambda data: live.api.post("auth/registrations", json=data), form, form)
    assert sum(response.status_code == 201 for response in responses) == 1
    for response in responses:
        if response.status_code == 201:
            success(response, 201)
        else:
            assert rejected(response, 400) == "CHALLENGE_INVALID"
    count, = live.db.execute(
        "SELECT count(*) FROM local_credential WHERE email_key = %s", (account.email,)
    ).fetchone()
    assert count == 1


def test_email_and_username_uniqueness(live):
    first = live.register()
    success(live.api.post("auth/registration-requests", json={"email": first.email.upper()}), 202)
    count, = live.db.execute(
        "SELECT count(*) FROM auth_challenge WHERE email_key = %s", (first.email,)
    ).fetchone()
    assert count == 1
    assert len(live.messages(first.email)) == 1
    second = live.account()
    form = live.registration_form(second)
    form["username"] = first.username.upper()
    assert rejected(live.api.post("auth/registrations", json=form), 409) == "USERNAME_TAKEN"
    count, = live.db.execute(
        "SELECT count(*) FROM local_credential WHERE email_key = ANY(%s)",
        ([first.email, second.email],),
    ).fetchone()
    assert count == 1


def test_login_with_name_or_email_and_session_logout(live):
    account = live.register()
    wrong = live.api.post("auth/sessions", json={"identifier": account.username, "password": "incorrect"})
    assert rejected(wrong, 401) == "INVALID_CREDENTIALS"
    by_name = live.login(account, account.username)
    by_email = live.login(account, account.email)
    for headers in (by_name, by_email):
        profile = success(live.api.get("me/profile", headers=headers), 200)
        assert profile["display_name"] == account.display_name
    success(live.api.delete("auth/sessions/current", headers=by_name), 200)
    rejected(live.api.get("me/profile", headers=by_name), 401)
    profile = success(live.api.get("me/profile", headers=by_email), 200)
    assert profile["display_name"] == account.display_name


def test_profile_isolation_and_field_validation(live):
    first = live.register()
    second = live.register()
    a = live.login(first, first.username)
    b = live.login(second, second.username)
    original = success(live.api.get("me/profile", headers=a), 200)
    other = success(live.api.get("me/profile", headers=b), 200)
    rev = original["profile_rev"]
    invalid = {"profile_rev": rev, "display_name": "无效请求", "email": second.email}
    rejected(live.api.patch("me/profile", headers=a, json=invalid), 400, 422)
    assert success(live.api.get("me/profile", headers=a), 200) == original
    fields = {"display_name": "测试账户甲", "organization": "验收组织", "department": "验收部门",
              "full_name": "张验收", "phone": "010-55550123"}
    success(live.api.patch("me/profile", headers=a, json={"profile_rev": rev, **fields}), 200)
    updated = success(live.api.get("me/profile", headers=a), 200)
    assert {key: updated[key] for key in fields} == fields
    assert updated["profile_rev"] == rev + 1
    assert success(live.api.get("me/profile", headers=b), 200) == other


def test_concurrent_profile_edits_commit_one_version(live):
    account = live.register()
    headers = live.login(account, account.username)
    before = success(live.api.get("me/profile", headers=headers), 200)
    names = ("并行编辑甲", "并行编辑乙")

    def edit(name):
        return live.api.patch("me/profile", headers=headers,
                              json={"profile_rev": before["profile_rev"], "display_name": name})

    responses = submit_together(edit, *names)
    assert sorted(response.status_code for response in responses) == [200, 409]
    for name, response in zip(names, responses):
        if response.status_code == 200:
            success(response, 200)
            winner = name
        else:
            assert rejected(response, 409) == "PROFILE_CONFLICT"
    after = success(live.api.get("me/profile", headers=headers), 200)
    assert after["display_name"] == winner
    assert after["profile_rev"] == before["profile_rev"] + 1


def test_platform_role_is_checked_for_each_request(live):
    account = live.register()
    headers = live.login(account, account.username)
    profile = success(live.api.get("me/profile", headers=headers), 200)
    assert profile["is_superadmin"] is False
    path = "admin/user-center/summary"
    rejected(live.api.get(path), 401)
    rejected(live.api.get(path, headers=headers), 403)
    rejected(live.api.patch("me/profile", headers=headers, json={
        "profile_rev": profile["profile_rev"], "is_superadmin": True
    }), 400)
    live.db.execute("""
        INSERT INTO platform_user_role (user_id,role_id)
        SELECT %s,id FROM platform_role WHERE code='superadmin'
    """, (profile["user_id"],))
    try:
        summary = success(live.api.get(path, headers=headers), 200)
        assert summary["total_users"] >= summary["enabled_users"] >= 1
        assert success(live.api.get("me/profile", headers=headers), 200)["is_superadmin"] is True
    finally:
        live.db.execute("DELETE FROM platform_user_role WHERE user_id=%s", (profile["user_id"],))
    rejected(live.api.get(path, headers=headers), 403)
