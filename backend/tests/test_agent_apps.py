"""Exercise private drafts over HTTP with an isolated PostgreSQL migration chain."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from icosp.api import app
from icosp.modules.agents import router
from icosp.modules.identity.auth import digest


pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")
BACKEND = Path(__file__).resolve().parents[1]
PATH = "/api/v1/agent-apps"


def migrate(options, direction, revision):
    return subprocess.run([sys.executable, "-m", "alembic", direction, revision], cwd=BACKEND,
                          env={**os.environ, "PGOPTIONS": options}, capture_output=True, text=True)


@pytest.fixture
def drafts(monkeypatch):
    schema = "agent_apps_qa_" + uuid4().hex
    options = "-c search_path=" + schema
    isolated = create_engine("postgresql+psycopg://", connect_args={"options": options})
    with psycopg.connect(autocommit=True) as admin:
        assert admin.execute("SELECT current_database(),current_user,inet_server_port()").fetchone() == (
            "icosp", "icosp", 55435)
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            migrated = migrate(options, "upgrade", "head")
            assert migrated.returncode == 0, migrated.stderr
            with psycopg.connect(options=options) as db:
                for user in ("author", "reader", "operator"):
                    db.execute("""INSERT INTO platform_user(id,issuer,external_subject,login_name,display_name)
                                  VALUES (%s,'local',%s,%s,%s)""", (user,) * 4)
                    db.execute("INSERT INTO local_credential(user_id,password_hash) VALUES (%s,'unused')", (user,))
                    db.execute("""INSERT INTO login_session(id,user_id,token_digest,issued_rev,expires_at)
                                  VALUES (%s,%s,%s,1,now()+interval '1 hour')""",
                               (user, user, digest("loc_" + user)))
                db.execute("INSERT INTO platform_user_role(user_id,role_id) VALUES ('operator','platform-superadmin')")
            monkeypatch.setattr(router, "engine", isolated)
            with TestClient(app) as client:
                yield client, options
        finally:
            isolated.dispose()
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def headers(user="author", key=None):
    result = {"Authorization": "Bearer loc_" + user}
    if key:
        result["Idempotency-Key"] = key
    return result


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_lifecycle_and_privacy(drafts):
    client, _ = drafts
    assert client.get(PATH).status_code == 401
    assert data(client.get(PATH, headers=headers())) == {"items": []}
    original = data(client.post(PATH, headers=headers(), json={"kind": "agent", "name": " 草稿 "}))
    assert set(original) == {"id", "kind", "name", "description", "status", "revision", "created_at", "updated_at"}
    assert original["name"] == "草稿" and original["description"] == ""
    assert UUID(original["id"]).hex == original["id"] and original["status"] == "draft" and original["revision"] == 1
    path = PATH + "/" + original["id"]
    for user in ("reader", "operator"):
        assert data(client.get(PATH, headers=headers(user))) == {"items": []}
        responses = [
            client.get(path, headers=headers(user)),
            client.patch(path, headers=headers(user), json={"revision": 1, "name": "测试"}),
            client.post(path + "/copy", headers=headers(user), json={}),
        ]
        assert all(r.status_code == 404 and r.json()["error"]["code"] == "DRAFT_NOT_FOUND" for r in responses)

    updated = data(client.patch(path, headers=headers(), json={"revision": 1, "name": "甲" * 80, "description": "备注"}))
    assert updated["revision"] == 2 and updated["created_at"] == original["created_at"]
    assert updated["updated_at"] >= original["updated_at"]
    assert data(client.get(path, headers=headers())) == updated
    copied = data(client.post(path + "/copy", headers=headers(), json={}))
    assert copied["id"] != original["id"] and copied["revision"] == 1 and copied["kind"] == "agent"
    assert copied["name"] == "甲" * 76 + "（副本）" and copied["description"] == "备注"
    workflow = data(client.post(PATH, headers=headers(), json={"name": "流程", "kind": "workflow"}))
    assert workflow["kind"] == "workflow"
    assert [row["id"] for row in data(client.get(PATH, headers=headers()))["items"]] == [
        workflow["id"], copied["id"], original["id"]]
    changed = data(client.patch(path, headers=headers(), json={"revision": 2, "description": ""}))
    assert changed["name"] == updated["name"] and changed["description"] == ""
    assert data(client.get(PATH + "/" + copied["id"], headers=headers())) == copied


def test_concurrent_create_copy_and_edit(drafts):
    client, _ = drafts
    form = {"kind": "workflow", "name": "工作流"}
    with ThreadPoolExecutor(4) as pool:
        creates = list(pool.map(lambda _: data(client.post(PATH, headers=headers(key="once"), json=form)), range(4)))
        assert all(result == creates[0] for result in creates)
        path = PATH + "/" + creates[0]["id"]
        copies = list(pool.map(lambda _: data(client.post(path + "/copy", headers=headers(key="duplicate"), json={})),
                               range(4)))
        assert all(result == copies[0] for result in copies)
        updates = list(pool.map(lambda name: client.patch(path, headers=headers(), json={"revision": 1, "name": name}),
                                ["甲", "乙"]))
    assert sorted(r.status_code for r in updates) == [200, 409]
    conflict = next(r for r in updates if r.status_code == 409)
    assert conflict.json()["error"]["code"] == "DRAFT_REVISION_CONFLICT"
    saved = data(next(r for r in updates if r.status_code == 200))
    assert saved["revision"] == 2 and data(client.get(path, headers=headers())) == saved
    assert data(client.post(path + "/copy", headers=headers(key="duplicate"), json={})) == copies[0]
    assert client.post(PATH, headers=headers(key="once"), json={**form, "name": "不同"}).status_code == 409
    assert client.post(path + "/copy", headers=headers(key="once"), json={}).status_code == 409
    assert len(data(client.get(PATH, headers=headers()))["items"]) == 2
    assert data(client.post(PATH, headers=headers("reader", "once"), json=form))["id"] != saved["id"]


def test_validation_and_migration(drafts):
    client, options = drafts
    down = migrate(options, "downgrade", "0007_agent_gateway")
    assert down.returncode == 0, down.stderr
    with psycopg.connect(options=options) as db:
        assert db.execute("SELECT to_regclass('agent_app'),to_regclass('gateway_model')").fetchone() == (
            None, "gateway_model")
    up = migrate(options, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    form = {"kind": "agent", "name": "草稿"}
    for invalid in ({"name": " "}, {"name": "a" * 81}, {"kind": "other"}, {"description": "x" * 1001},
                    {"owner_id": "reader"}, {"description": "\x00"}):
        assert client.post(PATH, headers=headers(), json={**form, **invalid}).status_code == 400
    created = data(client.post(PATH, headers=headers(), json=form))
    path = PATH + "/" + created["id"]
    for invalid in ({"revision": 1}, {"revision": True, "name": "A"}, {"revision": 1, "name": None},
                    {"revision": 1, "description": None}, {"kind": "workflow", "revision": 1}):
        assert client.patch(path, headers=headers(), json=invalid).status_code == 400
    assert client.post(path + "/copy", headers=headers(), json={"owner_id": "reader"}).status_code == 400
    guarded = migrate(options, "downgrade", "0007_agent_gateway")
    assert guarded.returncode != 0 and "Archive application drafts" in guarded.stderr
    assert data(client.get(path, headers=headers())) == created
