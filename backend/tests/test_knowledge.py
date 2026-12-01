"""Private-by-owner HTTP lifecycle and atomic pgvector rebuild on an isolated schema."""
import os

import pytest
from sqlalchemy import create_engine, text

from icosp.core.errors import ApiError
from icosp.modules.agents.knowledge import content, router, search, worker
from test_agent_apps import data, drafts, headers


PATH = "/api/v1/knowledge-bases"
live = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")


def test_custom_separator_and_cleaning():
    value = "A" * 60 + "|" + "B" * 75 + "  文本\t C https://example.com/x user@example.org"
    section = [{"chapter": "示例", "page": 1, "text": value}]
    plain = content.chunks(section, 100, 0, "|", False, False)
    clean = content.chunks(section, 100, 0, "|", True, True)
    assert clean[0]["text"] == "A" * 60 + "|"
    assert clean[1]["text"] == "B" * 75 + " 文本 C"
    assert "user@example.org" in "".join(item["text"] for item in plain)


def test_source_boundaries_and_identifiers():
    sections = [{"chapter": "计算", "page": 1, "text": "配额。调度。" * 45},
                {"chapter": "存储", "page": 2, "text": "故障编号 ERR-812_A"}]
    parts = content.chunks(sections, 100, 8)
    assert parts[-1] == {"chapter": "存储", "page": 2, "text": "故障编号 ERR-812_A", "position": len(parts)}
    assert all(len(item["text"]) <= 100 for item in parts)
    assert content.terms("ERR-812_A", query=True) in content.terms(sections[1]["text"]).split()
    assert content.terms("调度", query=True) in content.terms(sections[0]["text"]).split()
    assert content.terms("度", query=True) in content.terms(sections[0]["text"]).split()


@pytest.fixture
def knowledge(drafts, monkeypatch):
    client, options = drafts
    db = create_engine("postgresql+psycopg://", connect_args={"options": options})
    monkeypatch.setattr(router, "engine", db)
    monkeypatch.setattr(worker, "engine", db)

    def parse(source, save_task):
        save_task("parsed")
        return [{"chapter": "配额手册", "page": 3, "text": bytes(source["original"]).decode()}]

    def vectors(owner, model, texts, **kwargs):
        if model == "unavailable":
            raise ApiError(503, "MODEL_UNREACHABLE", "模型暂时不可用")
        result = []
        for value in texts:
            vector = [0.0, 1.0] if value in {"第二份文档", "QTA-5429"} else [1.0, 0.0]
            result.append([*vector, 0.0] if model == "alternate" else vector)
        return result

    monkeypatch.setattr(worker.docling, "parse", parse)
    monkeypatch.setattr(worker, "embed", vectors)
    monkeypatch.setattr(search, "embed", vectors)
    with db.begin() as conn:
        conn.execute(text("INSERT INTO asset_model_endpoint(base_url) VALUES ('https://example.invalid/v1')"))
        for model in ("unavailable", "alternate", "hidden"):
            conn.execute(text("""
                INSERT INTO asset_model(id,name,kind,scope,owner_id,base_url,provider_model)
                VALUES (:id,:id,'embedding','private',:owner,'https://example.invalid/v1',:id)
            """), {"id": model, "owner": "reader" if model == "hidden" else "author"})
    try:
        yield client, db
    finally:
        db.dispose()


def uploaded(client, name="配额.pdf", value="集群资源调度错误码 QTA-5429"):
    result = data(client.post(PATH + "/uploads", files={"file": (name, value.encode())}, headers=headers()))
    assert result["status"] == "queued"
    assert worker.process_one()
    return result["id"]


@live
def test_private_upload_build_search_reindex_and_retry(knowledge):
    client, db = knowledge
    h = headers()
    upload = uploaded(client, value="集群资源调度错误码 QTA-5429  联系 user@example.org")
    parameters = {"separator": "|", "normalize_whitespace": True, "remove_urls_emails": True}
    preview = PATH + "/uploads/" + upload + "/preview"
    expected = data(client.post(preview, headers=h, json=parameters))["chunks"][0]
    assert "@" not in expected["text"]
    assert expected["page"] == 3
    assert client.post(preview, headers=headers("operator"), json={}).status_code == 404
    assert client.post(PATH, headers=headers("reader"), json={"name": "越权", "upload_ids": [upload]}).status_code == 404
    assert client.post(PATH, headers=h, json={"name": "越权", "model_id": "hidden"}).status_code == 404
    kb = data(client.post(PATH, headers=h, json={"name": "测试知识库", "upload_ids": [upload], **parameters}))
    path = PATH + "/" + kb["id"]
    doc = path + "/documents/" + kb["documents"][0]["id"]
    assert kb["status"] == "queued" and worker.process_one()
    assert data(client.get(path, headers=h))["status"] == "ready"
    assert client.get(path, headers=headers("operator")).status_code == 404
    assert client.post(path + "/retrieve", headers=headers("reader"), json={"query": "调度"}).status_code == 404
    assert client.patch(doc, headers=headers("reader"), json={"enabled": False}).status_code == 404
    assert data(client.get(PATH, headers=headers("reader"))) == {"items": []}
    for query, mode in (("调度", "fulltext"), ("QTA-5429", "fulltext"), ("计算队列", "vector"), ("QTA-5429", "hybrid")):
        rows = data(client.post(path + "/retrieve", headers=h, json={"query": query, "mode": mode}))["items"]
        assert len(rows) == 1 and all(rows[0][key] == value for key, value in expected.items())
        assert rows[0]["filename"] == "配额.pdf" and 0 < rows[0]["score"] <= 1
    assert not data(client.post(path + "/retrieve", headers=h, json={"mode": "fulltext", "query": "不存在编号"}))["items"]
    data(client.patch(doc, headers=h, json={"enabled": False}))
    assert not data(client.post(path + "/retrieve", headers=h, json={"query": "调度"}))["items"]
    data(client.patch(doc, headers=h, json={"enabled": True}))
    switching = data(client.patch(path, headers=h, json={"model_id": "unavailable"}))
    assert switching["model_id"] == kb["model_id"] and switching["pending_model_id"] == "unavailable"
    assert worker.process_one()
    failed = data(client.get(path, headers=h))
    assert failed["status"] == "failed" and failed["model_id"] == kb["model_id"]
    assert data(client.post(path + "/retrieve", headers=h, json={"query": "调度"}))["items"]
    data(client.patch(path, headers=h, json={"model_id": "alternate"}))
    assert worker.process_one()
    switched = data(client.get(path, headers=h))
    assert switched["model_id"] == "alternate" and switched["pending_model_id"] is None and switched["status"] == "ready"
    with db.begin() as conn:
        assert conn.execute(text("SELECT public.vector_dims(embedding) FROM kb_chunk")).scalars().all() == [3]
    assert client.post(path + "/documents", headers=h, json={"upload_ids": [upload]}).status_code == 409
    extra = uploaded(client, "附录.md", "第二份文档")
    data(client.post(path + "/documents", headers=h, json={"upload_ids": [extra]}))
    assert worker.process_one()
    assert data(client.get(path, headers=h))["document_count"] == 2
    for weight, expected_file in ((0, "配额.pdf"), (1, "附录.md")):
        rows = data(client.post(path + "/retrieve", headers=h, json={
            "mode": "hybrid", "semantic_weight": weight, "query": "QTA-5429", "top_k": 1,
        }))["items"]
        assert len(rows) == 1 and rows[0]["filename"] == expected_file
    rows = data(client.post(path + "/retrieve", headers=h, json={
        "mode": "vector", "query": "QTA-5429", "score_threshold": 0.9,
    }))["items"]
    assert [row["filename"] for row in rows] == ["附录.md"]


@live
def test_model_free_fulltext_and_recovery(knowledge, monkeypatch):
    client, _ = knowledge
    h = headers()
    empty = data(client.post(PATH, headers=h, json={"name": "空库", "mode": "fulltext", "model_id": None}))
    path = PATH + "/" + empty["id"]
    assert data(client.post(path + "/retrieve", headers=h, json={"query": "说明"}))["items"] == []
    result = data(client.post(PATH + "/uploads", files={"file": ("test.md", b"body")}, headers=h))
    upload = PATH + "/uploads/" + result["id"]
    with monkeypatch.context() as patch:
        def invalid(*_, **kwargs):
            raise ApiError(422, "FAILED", "解析失败")
        patch.setattr(worker.docling, "parse", invalid)
        assert worker.process_one()
    assert data(client.get(upload, headers=h))["status"] == "failed"
    assert data(client.post(upload + "/retry", headers=h))["status"] == "queued"
    assert worker.process_one()
    doc = data(client.post(path + "/documents", headers=h, json={"upload_ids": [result["id"]]}))["documents"][0]
    with monkeypatch.context() as patch:
        patch.setattr(worker, "chunks", invalid)
        assert worker.process_one()
    assert data(client.get(path, headers=h))["status"] == "failed"
    data(client.post(path + "/documents/" + doc["id"] + "/retry", headers=h))
    assert worker.process_one()
    assert data(client.post(path + "/retrieve", headers=h, json={"query": "body"}))["items"]
    data(client.patch(path, headers=h, json={"mode": "hybrid", "model_id": "alternate"}))
    assert data(client.post(path + "/retrieve", headers=h, json={"query": "body"}))["mode"] == "fulltext"
    assert worker.process_one()
    assert data(client.post(path + "/retrieve", headers=h, json={"query": "body"}))["mode"] == "hybrid"


@live
def test_progress_with_unpublished_batches(knowledge, monkeypatch):
    client, _ = knowledge
    h = headers()
    upload = uploaded(client, "批次.txt", "调度" * 950)
    kb = data(client.post(PATH, headers=h, json={
        "name": "分批索引", "upload_ids": [upload], "chunk_size": 100, "chunk_overlap": 0,
    }))
    path = PATH + "/" + kb["id"]
    initial_model = kb["model_id"]
    known_embed = worker.embed
    observed = []

    def inspect(owner, model, texts):
        current = data(client.get(path, headers=h))
        doc = current["documents"][0]
        observed.append((doc["processed_chunks"], doc["total_chunks"]))
        hits = data(client.post(path + "/retrieve", headers=h, json={"query": "调度", "mode": "fulltext"}))["items"]
        if model == initial_model:
            assert current["status"] == "indexing" and doc["chunk_count"] == 0 and hits == []
        else:
            assert current["model_id"] == initial_model and doc["chunk_count"] == 19 and hits
        return known_embed(owner, model, texts)

    monkeypatch.setattr(worker, "embed", inspect)
    assert worker.process_one()
    doc = data(client.get(path, headers=h))["documents"][0]
    assert doc["status"] == "ready" and doc["processed_chunks"] == doc["total_chunks"] == doc["chunk_count"] == 19
    assert observed == [(0, 19), (16, 19)]
    queued = data(client.patch(path, headers=h, json={"model_id": "alternate"}))
    assert queued["documents"][0]["processed_chunks"] == 0 and queued["documents"][0]["total_chunks"] == 19
    assert worker.process_one()
    result = data(client.get(path, headers=h))
    assert result["model_id"] == "alternate" and result["documents"][0]["processed_chunks"] == 19
    assert observed == [(0, 19), (16, 19)] * 2


@live
def test_hit_context_visibility_and_generation(knowledge):
    client, _ = knowledge
    h = headers()
    sections = "甲" * 100 + "命中" + "乙" * 98 + "丙" * 100
    upload = uploaded(client, "章节.pdf", sections)
    kb = data(client.post(PATH, headers=h, json={
        "name": "上下文", "upload_ids": [upload], "chunk_size": 100, "chunk_overlap": 0,
    }))
    assert worker.process_one()
    path = PATH + "/" + kb["id"]
    hit = data(client.post(path + "/retrieve", headers=h, json={"query": "命中", "mode": "fulltext"}))["items"][0]
    doc = path + "/documents/" + hit["document_id"]
    params = {"generation": hit["generation"]}
    endpoint = doc + "/chunks/2/context"
    result = data(client.get(endpoint, headers=h, params=params))
    assert result["filename"] == "章节.pdf" and result["generation"] == hit["generation"] and result["position"] == 2
    assert [r["position"] for r in result["chunks"]] == [1, 2, 3]
    assert result["chunks"][1]["text"] == hit["text"] and result["chunks"][1]["page"] == 3
    assert len(data(client.get(doc + "/chunks/1/context", headers=h, params=params))["chunks"]) == 2
    assert client.get(doc + "/chunks/4/context", headers=h, params=params).status_code == 404
    assert client.get(endpoint, headers=headers("reader"), params=params).status_code == 404
    data(client.patch(doc, headers=h, json={"enabled": False}))
    assert client.get(endpoint, headers=h, params=params).status_code == 404
    data(client.patch(doc, headers=h, json={"enabled": True}))
    data(client.patch(path, headers=h, json={"model_id": "alternate"}))
    assert client.get(endpoint, headers=h, params=params).status_code == 200
    assert worker.process_one()
    assert client.get(endpoint, headers=h, params=params).status_code == 409
