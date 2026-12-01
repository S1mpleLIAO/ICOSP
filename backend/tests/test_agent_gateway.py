"""Exercise gateway transactions and authorization using a disposable PostgreSQL schema."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from icosp.api import app
from icosp.modules.identity.auth import digest

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")
BACKEND = Path(__file__).resolve().parents[1]
FORM = {"target_kind": "model", "target_version_id": "text-preview-v1", "input": {"text": "仅测试文本\n第二行"}}


def headers(name, key=None):
    result = {"Authorization": "Bearer loc_" + name}
    if key is not None:
        result["X-Request-Key"] = key
    return result


def test_gateway_requires_login():
    with TestClient(app) as client:
        assert client.get("/api/v1/gateway/config").status_code == 401


@pytest.fixture
def gateway(monkeypatch):
    from icosp.modules.agent_gateway import router

    schema = "gateway_qa_" + uuid4().hex
    options = "-c search_path=" + schema
    isolated = create_engine("postgresql+psycopg://", connect_args={"options": options})
    with psycopg.connect(autocommit=True) as admin:
        assert admin.execute("SELECT current_database(),current_user,inet_server_port()").fetchone() == (
            "icosp", "icosp", 55435)
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND,
                           env={**os.environ, "PGOPTIONS": options}, check=True)
            with psycopg.connect(options=options) as db:
                for user in ("operator", "member", "another"):
                    db.execute("""INSERT INTO platform_user(id,issuer,external_subject,login_name,display_name)
                                  VALUES (%s,'local',%s,%s,%s)""", (user,) * 4)
                    db.execute("INSERT INTO local_credential(user_id,password_hash) VALUES (%s,'unused')", (user,))
                    db.execute("""INSERT INTO login_session(id,user_id,token_digest,issued_rev,expires_at)
                                  VALUES (%s,%s,%s,1,now()+interval '1 hour')""",
                               (user, user, digest("loc_" + user)))
                db.execute("INSERT INTO platform_user_role(user_id,role_id) VALUES ('operator','platform-superadmin')")
            monkeypatch.setattr(router, "engine", isolated)
            with TestClient(app, base_url="http://testserver/api/v1/") as client:
                yield client, options
        finally:
            isolated.dispose()
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def grant(client, enabled=True):
    response = client.put("grants", headers=headers("operator"), json={"username": "member", "enabled": enabled})
    assert response.status_code == 200
    assert response.json()["data"] == {"username": "member", "enabled": enabled}


def invoke(client, who="member", key=None, form=FORM):
    return client.post("invocations", headers=headers(who, key), json=form)


def test_permissions_audit_history_and_replay(gateway):
    client, _ = gateway
    member = headers("member")
    operator = headers("operator")
    config = client.get("gateway/config", headers=member).json()["data"]
    assert config["target_version_id"] == FORM["target_version_id"] and config["can_invoke"] is False
    assert len(config["endpoints"]) == 2
    ep = "endpoints/" + config["endpoints"][0]["id"]
    for method, path, body in (("PUT", "grants", {"username":"member","enabled":True}),
                               ("PUT", "gateway/limit", {"limit_per_minute": 4}),
                               ("PATCH", ep, {"enabled": False}), ("GET", "gateway/grants", None)):
        assert client.request(method, path, headers=member, json=body).status_code == 403
    assert client.put("grants", headers=operator, json={"username":"missing","enabled":True}).status_code == 404
    assert invoke(client).status_code == 403
    grant(client)
    assert client.get("gateway/config", headers=member).json()["data"]["can_invoke"]
    assert client.get("gateway/grants", headers=operator).json()["data"]["items"] == [
        {"username":"member","enabled":True}]
    first = invoke(client, key="repeat").json()["data"]
    assert first == invoke(client, key="repeat").json()["data"]
    assert FORM["input"]["text"] not in first["result"]["text"]
    conflict = invoke(client, key="repeat", form={**FORM,"input":{"text":"改内容"}})
    assert conflict.status_code == 409
    path = "invocations/" + first["call_id"]
    assert client.get(path, headers=member).json()["data"]["result"] == first["result"]
    assert client.get(path, headers=operator).status_code == 404
    assert client.get("invocations", headers=headers("another")).json()["data"]["items"] == []
    grant(client, False)
    assert invoke(client, key="repeat").status_code == 403
    history = client.get("invocations", headers=member).json()["data"]["items"]
    assert [row["status"] for row in history] == ["denied", "denied", "succeeded", "denied"]
    assert [row["error_code"] for row in history] == ["FORBIDDEN","IDEMPOTENCY_CONFLICT",None,"FORBIDDEN"]
    assert all("input" not in row and "result" not in row for row in history)


def test_routing_limits_and_concurrent_retries(gateway):
    client, options = gateway
    operator = headers("operator")
    grant(client)
    def limit(value):
        return client.put("gateway/limit", headers=operator, json={"limit_per_minute": value})
    assert limit(0).status_code == 400
    assert limit(2).status_code == 200
    # Keep the concurrent last-slot checks in the same real database minute.
    with psycopg.connect(options=options) as db:
        seconds = db.execute("SELECT extract(second FROM clock_timestamp())").fetchone()[0]
        if seconds > 55:
            db.execute("SELECT pg_sleep(%s)", (float(60-seconds),))
    with ThreadPoolExecutor(4) as pool:
        repeated = list(pool.map(lambda _: invoke(client,key="same"), range(4)))
        assert all(r.status_code == 200 for r in repeated)
        assert len({r.json()["data"]["call_id"] for r in repeated}) == 1
        final = list(pool.map(lambda k: invoke(client,key=k), ["last-a","last-b"]))
    assert sorted(r.status_code for r in final) == [200,429]
    first = repeated[0].json()["data"]
    second = next(r.json()["data"] for r in final if r.status_code == 200)
    assert first["endpoint_id"] != second["endpoint_id"] and first["result"] != second["result"]
    assert invoke(client, key="same").status_code == 200
    assert invoke(client, who="operator", key="same").status_code == 200
    assert client.patch("endpoints/"+first["endpoint_id"], headers=operator,json={"enabled":False}).status_code == 200
    assert invoke(client, who="operator").json()["data"]["endpoint_id"] == second["endpoint_id"]
    with psycopg.connect(options=options) as db:
        db.execute("UPDATE gateway_invocation SET created_at=created_at-interval '1 minute' WHERE owner_id='member'")
    assert invoke(client).status_code == 200
    assert client.patch("endpoints/"+second["endpoint_id"], headers=operator,json={"enabled":False}).status_code == 200
    assert invoke(client).status_code == 503
    most_recent = client.get("invocations",headers=headers("member")).json()["data"]["items"][0]
    assert most_recent["error_code"] == "NO_ENDPOINT_AVAILABLE" and most_recent["endpoint_id"] is None
    assert client.patch("endpoints/"+first["endpoint_id"], headers=operator,json={"enabled":True}).status_code == 200
    assert invoke(client).json()["data"]["endpoint_id"] == first["endpoint_id"]


def test_validation_and_session_revocation(gateway):
    client, options = gateway
    op = headers("operator")
    for form in ({**FORM,"input":{"text":" "}}, {**FORM,"input":{"text":"x"*4001}},
                 {**FORM,"input":{"text":"bad\x00text"}}, {**FORM,"input":{"text":12}},
                 {**FORM,"input":{"text":"valid","secret":"extra"}}, {**FORM,"target_kind":"script"}):
        assert invoke(client, who="operator", form=form).status_code == 400
    assert invoke(client, who="operator", key="bad key").status_code == 400
    assert client.get("invocations", headers=op).json()["data"]["total"] == 0
    assert invoke(client, who="operator", form={**FORM,"target_version_id":"missing"}).status_code == 404
    assert client.get("invocations", headers=op).json()["data"]["items"][0]["error_code"] == "TARGET_NOT_FOUND"
    assert client.patch("endpoints/missing", headers=op, json={"enabled":True}).status_code == 404
    first = invoke(client, who="operator", key="once").json()["data"]
    assert first["endpoint_id"] == "text-local-a" and first["elapsed_ms"] >= 0
    page = client.get("invocations?page=2&page_size=1", headers=op).json()["data"]
    assert page["total"] == 2 and page["items"][0]["status"] == "denied"
    with psycopg.connect(options=options) as db:
        db.execute("UPDATE login_session SET revoked_at=now() WHERE user_id='operator'")
    assert invoke(client, who="operator", key="once").status_code == 401
    assert client.get("invocations", headers=op).status_code == 401


def test_migration_round_trip_and_history_guard(gateway):
    client, options = gateway
    env = {**os.environ, "PGOPTIONS": options}

    def migrate(*args):
        return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                              env=env, capture_output=True, text=True)

    down = migrate("downgrade", "0006_resource_catalog")
    assert down.returncode == 0, down.stderr
    with psycopg.connect(options=options) as db:
        assert db.execute("SELECT to_regclass('gateway_model'),to_regclass('compute_job')").fetchone() == (
            None, "compute_job")
    up = migrate("upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert invoke(client, who="operator").status_code == 200
    down = migrate("downgrade", "0006_resource_catalog")
    assert down.returncode != 0 and "Archive gateway history and settings" in down.stderr
    assert client.get("invocations", headers=headers("operator")).json()["data"]["total"] == 1
