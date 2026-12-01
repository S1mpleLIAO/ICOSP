"""Tool discovery, execution, and isolation of model-selected data sources."""
from datetime import datetime

import pytest
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import preview, tools
from icosp.modules.agents.knowledge import search, worker
from test_agent_apps import PATH as APPS, data, drafts, headers
from test_agent_preview import call
from test_knowledge import PATH, knowledge, live, uploaded


def test_tool_discovery_and_time():
    public = tools.catalog()
    assert all(set(item) == {"id", "name", "group", "description"} for item in public)
    assert {"list_my_jobs", "get_my_job", "current_time"} <= {item["id"] for item in public}
    assert tools.descriptors([], []) == []
    bases = [{"id": "guide", "name": "指南", "description": "用户手册"}]
    specs = tools.descriptors(["current_time"], bases)
    assert [spec["function"]["name"] for spec in specs] == ["current_time", "search_knowledge"]
    schema = specs[1]["function"]["parameters"]["properties"]["base_ids"]
    assert schema["items"]["enum"] == ["guide"] and "用户手册" in schema["description"]
    now = tools.execute(None, "author", "current_time", {}, [])
    assert datetime.fromisoformat(now["datetime"]).utcoffset().total_seconds() == 28800
    assert now["timezone"] == "Asia/Shanghai"


@pytest.mark.parametrize(("tool", "args"), [
    ("current_time", {"owner_id": "other"}), ("list_my_jobs", {"limit": True}),
    ("list_my_jobs", {"limit": 21}), ("get_my_job", {"job_id": "  "}),
    ("unavailable", {}), ("search_knowledge", {"base_ids": ["x"], "query": "doc"}),
])
def test_invalid_tool_calls(tool, args):
    with pytest.raises(ApiError):
        tools.execute(None, "author", tool, args, [])


@live
def test_owned_job_reads(knowledge):
    _, db = knowledge
    with db.begin() as conn:
        for job_id, owner in (("first", "author"), ("latest", "author"), ("hidden", "reader")):
            conn.execute(text("""INSERT INTO compute_job(id,owner_id,submit_key,name,kind,input_limit)
                                 VALUES (:id,:owner,:id,:id,'prime_count',1000)"""),
                         {"id": job_id, "owner": owner})
        rows = tools.execute(conn, "author", "list_my_jobs", {"limit": 1}, [])["items"]
        assert len(rows) == 1 and rows[0]["id"] == "latest"
        assert isinstance(rows[0]["created_at"], str) and "owner_id" not in rows[0]
        assert tools.execute(conn, "author", "get_my_job", {"job_id": "first"}, [])["cpu"] == 1
        with pytest.raises(ApiError) as denied:
            tools.execute(conn, "author", "get_my_job", {"job_id": "hidden"}, [])
        assert denied.value.code == "JOB_NOT_FOUND"


@live
def test_search_selected_bases_and_sources(knowledge):
    client, db = knowledge
    bases = []
    for name in ("甲库", "乙库"):
        upload = uploaded(client, name + ".txt", name + "计算配额 QTA-5429")
        kb = data(client.post(PATH, headers=headers(), json={
            "name": name, "upload_ids": [upload], "mode": "fulltext", "model_id": None,
        }))
        assert worker.process_one()
        bases.append({k: kb[k] for k in ("id", "name", "description")})
    args = {"base_ids": [base["id"] for base in bases], "query": "QTA-5429"}
    with db.begin() as conn:
        hits = tools.execute(conn, "author", "search_knowledge", args, bases)["items"]
        assert [hit["base_name"] for hit in hits] == ["甲库", "乙库"]
        for hit, kb in zip(hits, bases, strict=True):
            assert hit["base_id"] == kb["id"] and hit["filename"] == kb["name"] + ".txt"
            assert hit["page"] == 3 and hit["chapter"] == "配额手册" and hit["position"] == 1
            assert hit["generation"] and hit["document_id"] and "QTA-5429" in hit["text"]
        only_second = {**args, "base_ids": [bases[1]["id"]]}
        assert [hit["base_name"] for hit in tools.execute(
            conn, "author", "search_knowledge", only_second, bases)["items"]] == ["乙库"]
        with pytest.raises(ApiError) as unbound:
            tools.execute(conn, "author", "search_knowledge", args, bases[:1])
        assert unbound.value.code == "AGENT_KNOWLEDGE_NOT_BOUND"
        with pytest.raises(ApiError) as denied:
            tools.execute(conn, "reader", "search_knowledge", args, bases)
        assert denied.value.code == "KNOWLEDGE_NOT_FOUND"


@live
def test_preview_finishes_old_generation_then_reads_new_one(knowledge, monkeypatch):
    client, db = knowledge
    monkeypatch.setattr(preview, "engine", db)
    with db.begin() as conn:
        conn.execute(text("""
            INSERT INTO asset_model(id,name,kind,scope,base_url,provider_model)
            VALUES ('chat','chat','llm','shared','https://example.invalid/v1','chat')
        """))
    kb = data(client.post(PATH, headers=headers(), json={
        "name": "值班指南", "mode": "vector", "upload_ids": [uploaded(client, "指南.txt", "值班指南")],
    }))
    assert worker.process_one()
    kb_path = PATH + "/" + kb["id"]

    def active_generation():
        with db.connect() as reader:
            return reader.scalar(text("SELECT generation FROM knowledge_base WHERE id=:id"), {"id": kb["id"]})

    original = active_generation()
    draft = data(client.post(APPS, headers=headers(), json={
        "kind": "agent", "name": "值班助手", "model_id": "chat", "knowledge_base_ids": [kb["id"]],
    }))
    embedding = search.embed
    switched = []
    snapshots = []
    authenticate = preview.current_session

    def observe_snapshot(conn, request):
        snapshots.append(tuple(conn.execute(text("""
            SELECT current_setting('transaction_isolation'),current_setting('transaction_read_only')
        """)).one()))
        return authenticate(conn, request)

    monkeypatch.setattr(preview, "current_session", observe_snapshot)

    def embed_during_switch(owner, model, texts, *, conn):
        if not switched:
            data(client.patch(kb_path, headers=headers(), json={"model_id": "alternate"}))
            assert worker.process_one()
            new_generation = active_generation()
            assert new_generation != original
            switched.append(new_generation)
            with db.connect() as observer:
                assert not observer.scalar(text("""
                    SELECT EXISTS(SELECT FROM kb_chunk WHERE generation=:old)
                """), {"old": original})
        return embedding(owner, model, texts, conn=conn)

    monkeypatch.setattr(search, "embed", embed_during_switch)
    args = {"base_ids": [kb["id"]], "query": "值班"}
    replies = iter([{"tool_calls": [call("search_knowledge", args, "before"), call("search_knowledge", args, "after")]},
                    {"content": "已检索值班指南。"}])
    monkeypatch.setattr(preview, "completion", lambda *_: next(replies))
    response = data(client.post(APPS + "/" + draft["id"] + "/preview", headers=headers(), json={
        "revision": draft["revision"], "messages": [{"role": "user", "content": "查看值班指南"}],
    }))
    trace = response["trace"]
    assert switched and len(trace) == 2 and all(row["ok"] for row in trace)
    assert [[hit["generation"] for hit in row["result"]["items"]] for row in trace] == [[original], switched]
    assert snapshots == [("repeatable read", "on")] * 3
