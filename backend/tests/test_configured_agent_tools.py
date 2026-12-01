"""Management, private visibility and call-time enforcement of configured tools."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import integrations, router, tools
from test_agent_apps import PATH as APPS, data, drafts, headers, migrate
from test_knowledge import live
from test_openapi_tools import installed


PATH = "/api/v1/agent-tools"


@pytest.fixture
def manage(drafts, monkeypatch):
    client, _ = drafts
    monkeypatch.setattr(integrations, "engine", router.engine)
    return client


def make(client, user="author", **kwargs):
    form = {"name": "一项工具", "scope": "personal", "source_id": "list_my_jobs", "fixed_args": {"limit": 1}}
    return client.post(PATH, headers=headers(user), json=form | kwargs)


@live
def test_management_permissions_and_revisions(manage):
    client = manage
    assert client.get(PATH).status_code == 401 and client.get(PATH + "/sources").status_code == 401
    sources = data(client.get(PATH + "/sources", headers=headers()))["items"]
    assert next(row for row in sources if row["id"] == "get_my_job")["parameters"]["required"] == ["job_id"]
    assert make(client, scope="shared").status_code == 403
    for bad in ({"source_id": "https://example.invalid"}, {"fixed_args": {"url": "secret"}},
                {"fixed_args": {"limit": 30}}, {"owner_id": "reader"}):
        assert make(client, **bad).status_code == 400
    private = data(make(client))
    shared = data(make(client, "operator", scope="shared"))
    assert private["revision"] == shared["revision"] == 1
    for user, expected, admin in (("author", {private["id"], shared["id"]}, False),
                                  ("reader", {shared["id"]}, False), ("operator", {shared["id"]}, True)):
        result = data(client.get(PATH, headers=headers(user)))
        assert result["can_manage_shared"] is admin
        assert {row["id"] for row in result["items"]} == expected
        for row in result["items"]:
            assert row["can_manage"] == (row["scope"] == "personal" or admin)
        catalog = data(client.get(APPS + "/tools", headers=headers(user)))["items"]
        assert {row["id"] for row in catalog if row["id"].startswith("tool_")} == expected
    path = PATH + "/" + private["id"]
    for user in ("reader", "operator"):
        assert client.patch(path, headers=headers(user), json={"revision": 1, "name": "改"}).status_code == 404
        assert client.delete(path, headers=headers(user), params={"revision": 1}).status_code == 404
    shared_path = PATH + "/" + shared["id"]
    assert client.patch(shared_path, headers=headers(), json={"revision": 1, "fixed_args": {}}).status_code == 403
    assert client.delete(shared_path, headers=headers(), params={"revision": 1}).status_code == 403
    published = data(client.patch(shared_path, headers=headers("operator"), json={
        "revision": 1, "name": "共享运行摘要", "fixed_args": {"limit": 2},
    }))
    assert published["id"] == shared["id"]
    reader = data(client.get(PATH, headers=headers("reader")))["items"][0]
    assert reader["name"] == "共享运行摘要" and reader["fixed_args"] == {"limit": 2}
    assert data(client.delete(shared_path, headers=headers("operator"), params={"revision": 2})) == {"id": shared["id"]}
    assert data(client.get(PATH, headers=headers("reader")))["items"] == []
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda name: client.patch(path, headers=headers(), json={
            "revision": 1, "name": name, "description": "单条作业", "fixed_args": {},
        }), ("甲", "乙")))
    assert sorted(result.status_code for result in results) == [200, 409]
    edited = data(next(result for result in results if result.status_code == 200))
    assert edited["id"] == private["id"] and edited["revision"] == 2 and edited["fixed_args"] == {}
    assert client.delete(path, headers=headers(), params={"revision": 1}).status_code == 409
    assert data(client.delete(path, headers=headers(), params={"revision": 2})) == {"id": private["id"]}


@live
def test_bound_drafts_and_execution_scope(manage):
    client = manage
    mine = data(make(client))
    public = data(make(client, "operator", scope="shared", source_id="get_my_job", fixed_args={}))
    form = {"kind": "agent", "name": "调度助手", "tool_ids": [mine["id"], public["id"]]}
    assert client.post(APPS, headers=headers("reader"), json=form).status_code == 400
    draft = data(client.post(APPS, headers=headers(), json=form))
    copy = data(client.post(APPS + "/" + draft["id"] + "/copy", headers=headers(), json={}))
    assert copy["tool_ids"] == form["tool_ids"]
    with router.engine.begin() as conn:
        conn.execute(text("""INSERT INTO compute_job(id,owner_id,submit_key,name,kind,input_limit)
                             VALUES ('job','author','test','job','prime_count',1000)"""))
        model_tools = tools.descriptors(form["tool_ids"], [], conn, "author")
        assert model_tools[0]["function"]["parameters"]["properties"] == {}
        assert [s["function"]["name"] for s in tools.descriptors(form["tool_ids"], [], conn, "reader")] == [public["id"]]
        assert tools.execute(conn, "author", mine["id"], {}, [])["items"][0]["id"] == "job"
        with pytest.raises(ApiError) as fixed:
            tools.execute(conn, "author", mine["id"], {"limit": 2}, [])
        assert fixed.value.code == "INVALID_TOOL_ARGUMENTS"
        with pytest.raises(ApiError) as invisible:
            tools.execute(conn, "reader", mine["id"], {}, [])
        assert invisible.value.status == 404
        with pytest.raises(ApiError) as foreign_job:
            tools.execute(conn, "reader", public["id"], {"job_id": "job"}, [])
        assert foreign_job.value.code == "JOB_NOT_FOUND"
    data(client.delete(PATH + "/" + mine["id"], headers=headers(), params={"revision": 1}))
    for item in (draft, copy):
        persisted = data(client.get(APPS + "/" + item["id"], headers=headers()))
        assert persisted["tool_ids"] == [public["id"]] and persisted["revision"] == item["revision"] + 1
    with router.engine.begin() as conn:
        with pytest.raises(ApiError):
            tools.execute(conn, "author", mine["id"], {}, [])


@live
def test_configured_openapi_source_call(manage, installed):
    client = manage
    form = {"source_id": "api_public_notices", "fixed_args": {"category": "events"}, "name": "公开活动"}
    action = data(make(client, **form))
    assert make(client, **(form | {"fixed_args": {"category": "secret"}})).status_code == 400
    assert make(client, **(form | {"fixed_args": {"phrase": "https://example.invalid"}})).status_code == 400
    assert make(client, source_id=action["id"]).status_code == 400
    with router.engine.begin() as conn:
        spec = tools.descriptors([action["id"]], [], conn, "author")[0]["function"]
        assert "category" not in spec["parameters"]["properties"] and "category" not in spec["parameters"]["required"]
        assert tools.execute(conn, "author", action["id"], {"limit": 2}, [])["items"] == [{"title": "维护公告"}]
        assert installed[0][0] == "/v1/notices/events?limit=2"


@live
def test_concurrent_bind_and_remove_keeps_draft_consistent(manage):
    client = manage
    alias = data(make(client))
    draft = data(client.post(APPS, headers=headers(), json={"kind": "agent", "name": "并发配置"}))
    path = APPS + "/" + draft["id"]
    with ThreadPoolExecutor(2) as pool:
        bind = pool.submit(client.patch, path, headers=headers(), json={"revision": 1, "tool_ids": [alias["id"]]})
        remove = pool.submit(client.delete, PATH + "/" + alias["id"], headers=headers(), params={"revision": 1})
    assert remove.result().status_code == 200
    assert bind.result().status_code in (200, 400)
    assert data(client.get(path, headers=headers()))["tool_ids"] == []


@live
def test_guarded_migration_until_configurations_are_removed(manage, drafts):
    client, options = drafts
    tool = data(make(client))
    guarded = migrate(options, "downgrade", "0015_agent_materials")
    assert guarded.returncode != 0 and "Archive configured Agent tools" in guarded.stderr
    data(client.delete(PATH + "/" + tool["id"], headers=headers(), params={"revision": 1}))
    down = migrate(options, "downgrade", "0015_agent_materials")
    assert down.returncode == 0, down.stderr
    up = migrate(options, "upgrade", "head")
    assert up.returncode == 0, up.stderr
