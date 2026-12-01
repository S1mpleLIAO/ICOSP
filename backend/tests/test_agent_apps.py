"""Exercise private drafts over HTTP with an isolated PostgreSQL migration chain."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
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
from icosp.modules.agents import materials, router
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
            monkeypatch.setattr(materials, "engine", isolated)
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
    assert original["knowledge_base_ids"] == []
    assert set(original) == {"knowledge_base_ids", "skill_ids", "file_ids", "model_id", "instructions", "tool_ids", "id", "kind",
                             "name", "description", "status", "revision", "created_at", "updated_at"}
    assert original["model_id"] is None and original["instructions"] == "" and original["tool_ids"] == []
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


def test_bind_knowledge_bases_to_agent(drafts):
    client, options = drafts
    with psycopg.connect(options=options) as db:
        for base, owner in (("a", "author"), ("b", "author"), ("c", "reader")):
            db.execute("""
                INSERT INTO knowledge_base(id,owner_id,name,generation,chunk_size,chunk_overlap,
                                           mode,top_k,semantic_weight)
                VALUES (%s,%s,%s,'initial',1024,50,'fulltext',3,0.7)
            """, (base, owner, base))
    form = {"kind": "agent", "name": "多库", "knowledge_base_ids": ["b", "a"]}
    draft = data(client.post(PATH, headers=headers(key="two"), json=form))
    assert draft["knowledge_base_ids"] == ["a", "b"]
    path = PATH + "/" + draft["id"]
    assert data(client.get(path, headers=headers())) == draft
    assert data(client.post(path + "/copy", json={}, headers=headers()))["knowledge_base_ids"] == ["a", "b"]
    for ids in (["a", "c"], ["missing"]):
        response = client.patch(path, headers=headers(), json={"revision": 1, "knowledge_base_ids": ids})
        assert response.status_code == 400
        assert data(client.get(path, headers=headers())) == draft
    single = data(client.patch(path, headers=headers(), json={"revision": 1, "knowledge_base_ids": ["b"]}))
    assert single["knowledge_base_ids"] == ["b"]
    assert data(client.patch(path, headers=headers(), json={"revision": 2, "knowledge_base_ids": []}))["knowledge_base_ids"] == []
    assert client.post(PATH, headers=headers(), json={**form, "kind": "workflow"}).status_code == 400


def test_agent_configuration(drafts):
    client, options = drafts
    with psycopg.connect(options=options) as db:
        for identifier, owner in (("shared", None), ("mine", "author"), ("theirs", "reader")):
            db.execute("""
                INSERT INTO asset_model(id,name,kind,scope,owner_id,base_url,provider_model)
                VALUES (%s,%s,'llm',%s,%s,'https://api.siliconflow.cn/v1','chat')
            """, (identifier, identifier, "private" if owner else "shared", owner))
    assert client.get(PATH + "/tools").status_code == 401
    tools = data(client.get(PATH + "/tools", headers=headers()))["items"]
    assert tools and all({"id", "name", "group", "description"}.issubset(tool) for tool in tools)
    tool_id = tools[0]["id"]
    config = {"model_id": "mine", "instructions": "使用中文回答", "tool_ids": [tool_id]}
    form = {"name": "配置草稿", "kind": "agent", **config}
    original = data(client.post(PATH, headers=headers(key="config"), json=form))
    path = PATH + "/" + original["id"]
    for name, value in config.items():
        assert original[name] == value
    assert data(client.get(PATH, headers=headers()))["items"] == [original]
    assert data(client.post(PATH, headers=headers(key="config"), json={**form, "tool_ids": [tool_id, tool_id]})) == original
    assert client.post(PATH, headers=headers(key="config"), json={**form, "instructions": ""}).status_code == 409
    copy = data(client.post(path + "/copy", headers=headers(), json={}))
    assert all(copy[name] == value for name, value in config.items())
    for changes, error in (({"model_id": "theirs"}, "MODEL_NOT_FOUND"),
                           ({"model_id": "siliconflow-bge-m3"}, "MODEL_KIND_INVALID"),
                           ({"tool_ids": ["unknown-tool"]}, "INVALID_TOOL")):
        for response in (client.post(PATH, headers=headers(), json={**form, **changes}),
                         client.patch(path, headers=headers(), json={"revision": 1, **changes})):
            assert response.json()["error"]["code"] == error
    assert data(client.get(path, headers=headers())) == original
    assert client.post(PATH, headers=headers(), json={**form, "kind": "workflow"}).status_code == 400
    updated = data(client.patch(path, headers=headers(), json={"revision": 1, "model_id": "shared"}))
    assert updated["tool_ids"] == [tool_id] and updated["instructions"] == config["instructions"]
    assert updated["model_id"] == "shared"
    cleared = data(client.patch(path, headers=headers(), json={"revision": 2, "model_id": None,
                                                               "instructions": "", "tool_ids": []}))
    assert cleared["model_id"] is None and cleared["instructions"] == "" and cleared["tool_ids"] == []
    assert client.patch(path, headers=headers(), json={"revision": 1, **config}).status_code == 409
    assert data(client.get(path, headers=headers())) == cleared
    guarded = migrate(options, "downgrade", "0013_agent_knowledge")
    assert guarded.returncode != 0 and "Archive Agent configurations" in guarded.stderr


def test_existing_draft_and_idempotency_survive_upgrade(drafts):
    client, options = drafts
    down = migrate(options, "downgrade", "0013_agent_knowledge")
    assert down.returncode == 0, down.stderr
    operation = ["create", "agent", "原草稿", ""]
    signature = hashlib.sha256(json.dumps(operation, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    with psycopg.connect(options=options) as db:
        db.execute("""
            INSERT INTO agent_app(id,owner_id,kind,name,request_key,request_digest)
            VALUES ('existing','author','agent','原草稿','legacy',%s)
        """, (signature,))
    up = migrate(options, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    draft = data(client.get(PATH + "/existing", headers=headers()))
    assert draft["revision"] == 1 and draft["model_id"] is None and draft["instructions"] == "" and draft["tool_ids"] == []
    assert data(client.post(PATH, headers=headers(key="legacy"), json={"kind": "agent", "name": "原草稿"})) == draft
