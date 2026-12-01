"""Live first-executor acceptance on huairouCPU; uses disposable ordinary users.

Activate ICOSP, source /research/ICOSP/config/db-env.sh and set ICOSP_RUN_LIVE_TESTS=1.
Run python -m pytest -q backend/tests/test_compute_live.py with the API and Worker up.
"""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import math
import os
import secrets
import time
from uuid import uuid4

from argon2 import PasswordHasher
import httpx
import psycopg
import pytest

from test_identity_live import rejected, submit_together, success


pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires live ICOSP API/Worker")
BODY = {"name": "素数计数验收", "kind": "prime_count", "limit": 1000}


@contextmanager
def disposable_compute_users(count):
    """Provision users without mail or privileged roles. Also used by the browser check."""
    assert (os.getenv("PGHOST"), os.getenv("PGPORT"), os.getenv("PGDATABASE"), os.getenv("PGUSER")) == (
        "127.0.0.1", "55435", "icosp", "icosp")
    accounts = []
    with psycopg.connect(autocommit=True) as db:
        assert db.execute("SELECT current_database(),current_user,inet_server_port(),host(inet_server_addr())").fetchone() == (
            "icosp", "icosp", 55435, "127.0.0.1")
        with db.transaction():
            for _ in range(count):
                uid = uuid4().hex
                name = "qa_compute_" + uid[:16]
                password = secrets.token_urlsafe(24)
                db.execute("""INSERT INTO platform_user (id,issuer,external_subject,login_name,display_name)
                              VALUES (%s,'local',%s,%s,%s)""", (uid, uid, name, name))
                db.execute("INSERT INTO local_credential(user_id,password_hash) VALUES (%s,%s)",
                           (uid, PasswordHasher().hash(password)))
                db.execute("INSERT INTO user_profile(user_id) VALUES (%s)", (uid,))
                accounts.append({"id": uid, "username": name, "password": password})
        try:
            yield accounts
        finally:
            ids = [account["id"] for account in accounts]
            names = [account["username"] for account in accounts]
            deadline = time.monotonic() + 60
            while db.execute("""SELECT count(*) FROM compute_job WHERE owner_id=ANY(%s)
                                AND state IN ('accepted','running')""", (ids,)).fetchone()[0]:
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Waiting for Worker before cleanup of temporary owners {ids}")
                time.sleep(0.25)
            with db.transaction():
                jobs = db.execute("SELECT id FROM compute_job WHERE owner_id = ANY(%s)", (ids,)).fetchall()
                job_ids = [row[0] for row in jobs]
                db.execute("DELETE FROM compute_job WHERE owner_id = ANY(%s)", (ids,))
                db.execute("DELETE FROM platform_user WHERE id=ANY(%s) AND login_name=ANY(%s)", (ids,names))
                keys = ["login-account:" + hashlib.sha256(("id:" + uid).encode()).hexdigest() for uid in ids]
                db.execute("DELETE FROM auth_rate_limit WHERE bucket_key=ANY(%s)", (keys,))
                remaining = db.execute("""SELECT
                    (SELECT count(*) FROM compute_job WHERE owner_id=ANY(%s)),
                    (SELECT count(*) FROM job_log_chunk WHERE job_id=ANY(%s)),
                    (SELECT count(*) FROM login_session WHERE user_id=ANY(%s)),
                    (SELECT count(*) FROM platform_user WHERE id=ANY(%s))""",
                    (ids,job_ids,ids,ids)).fetchone()
                assert remaining == (0,0,0,0)


@pytest.fixture
def ordinary_accounts():
    with (disposable_compute_users(2) as accounts,
          httpx.Client(base_url="http://127.0.0.1:18080/api/v1/", trust_env=False, timeout=10) as api):
        headers = []
        for account in accounts:
            credentials = {"identifier": account["username"], "password": account["password"]}
            session = success(api.post("auth/sessions", json=credentials), 201)
            headers.append({"Authorization": "Bearer " + session["access_token"]})
        yield api, *headers


def jobs(api, owner, page=1):
    result = success(api.get("jobs", headers=owner, params={"page":page, "page_size":1}), 200)
    assert (result["page"],result["page_size"]) == (page,1)
    return result


def test_worker_produces_correct_result_logs_and_private_history(ordinary_accounts):
    api, owner, other = ordinary_accounts
    headers = {**owner, "Idempotency-Key": uuid4().hex}
    submitted = success(api.post("jobs", headers=headers, json=BODY), 202)
    assert (submitted["state"],submitted["started_at"],submitted["ended_at"],submitted["result"]) == (
        "accepted",None,None,None)
    job_id = submitted["id"]
    assert job_id
    path = "jobs/" + job_id
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        job = success(api.get(path, headers=owner), 200)
        assert job["state"] in {"accepted","running","succeeded"}, "unexpected job state: " + job["state"]
        if job["state"] == "succeeded":
            break
        time.sleep(0.2)
    else:
        pytest.fail("Worker did not complete the generated prime-count job within 40 seconds")
    assert (job["name"],job["kind"],job["limit"],job["executor"],job["error"]) == (
        BODY["name"],"prime_count",1000,"local_cpu",None)
    created, started, ended = (datetime.fromisoformat(job[k]) for k in ("created_at","started_at","ended_at"))
    assert created <= started <= ended
    result = job["result"]
    assert (result["limit"],result["prime_count"],result["largest_prime"]) == (1000,168,997)
    assert math.isfinite(result["cpu_seconds"]) and result["cpu_seconds"] >= 0
    records = success(api.get(path + "/logs", headers=owner), 200)["items"]
    assert len(records) >= 3
    assert records[0]["stream"] == records[-1]["stream"] == "system"
    assert any(r["stream"] == "stdout" and "168" in r["text"] for r in records)
    assert [r["sequence"] for r in records] == sorted({r["sequence"] for r in records})
    assert all(r["stream"] and r["text"].strip() and datetime.fromisoformat(r["recorded_at"]) for r in records)
    listed = jobs(api,owner)
    assert listed["total"] == 1 and listed["items"][0]["id"] == job_id
    assert jobs(api,owner,2)["items"] == []
    assert jobs(api,other)["total"] == 0
    for resource in (path, path + "/logs"):
        rejected(api.get(resource, headers=other), 404)
        rejected(api.get(resource), 401)


def test_concurrent_idempotency_and_conflicting_payload(ordinary_accounts):
    api, owner, other = ordinary_accounts
    headers = {**owner, "Idempotency-Key": uuid4().hex}
    responses = submit_together(lambda data: api.post("jobs", headers=headers, json=data), BODY, BODY)
    assert sorted(r.status_code for r in responses) == [200,202]
    ids = {success(r,r.status_code)["id"] for r in responses}
    assert len(ids) == 1
    replay = success(api.post("jobs", headers=headers, json=BODY),200)
    assert replay["id"] in ids
    assert rejected(api.post("jobs", headers=headers, json={**BODY,"limit":1001}),409) == "IDEMPOTENCY_CONFLICT"
    independent = success(api.post("jobs", headers={**other,"Idempotency-Key":headers["Idempotency-Key"]}, json=BODY),202)
    assert independent["id"] not in ids
    assert jobs(api,other)["total"] == 1
    assert jobs(api,owner)["total"] == 1


def test_invalid_job_inputs_create_no_work(ordinary_accounts):
    api, owner, _ = ordinary_accounts
    for change in ({"limit":999}, {"limit":5000001}, {"limit":True}, {"kind":"unsupported"}, {"name":"   "}):
        headers = {**owner, "Idempotency-Key":uuid4().hex}
        rejected(api.post("jobs", headers=headers, json={**BODY,**change}),400,422)
    rejected(api.post("jobs", headers=owner, json=BODY),400,422)
    rejected(api.post("jobs", headers={"Idempotency-Key":uuid4().hex}, json=BODY),401)
    assert jobs(api,owner)["total"] == 0
