"""Exercise Agent skill and document binding with real PostgreSQL and the Docling worker."""
from io import BytesIO
from zipfile import ZipFile

import pytest

from icosp.core.errors import ApiError
from icosp.modules.agents import materials
from icosp.modules.agents.knowledge import worker
from test_agent_apps import PATH, data, drafts, headers, migrate, pytestmark
from test_knowledge_upload_live import buffered_docx

SKILLS = "/api/v1/agent-materials/skills"
FILES = "/api/v1/agent-materials/files"
MANIFEST = "---\nname: 运维答疑\ndescription: >\n  解释任务状态\n---\n\n# 操作\n请先查询作业状态。"


def archive(entries):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as package:
        for name, content in entries:
            package.writestr(name, content)
    return buffer.getvalue()


def send(client, path, filename, content, *, user="author", scope="private"):
    return client.post(path, headers=headers(user), files={"file": (filename, content)}, data={"scope": scope})


def test_skill_file_lifecycle_and_access(drafts):
    client, options = drafts
    assert client.get(SKILLS).status_code == 401
    assert send(client, SKILLS, "SKILL.md", MANIFEST, scope="shared").status_code == 403
    package = archive([("pkg/SKILL.md", MANIFEST), ("pkg/scripts/example.py", "unused")])
    shared = data(send(client, SKILLS, "support.zip", package, user="operator", scope="shared"))
    assert shared["name"] == "运维答疑" and shared["description"] == "解释任务状态" and shared["can_delete"]
    private = data(send(client, SKILLS, "SKILL.md", MANIFEST))
    document_text = "甲" * 17000 + "最终答案"
    doc = data(send(client, FILES, "说明.txt", document_text))
    assert data(client.get(SKILLS, headers=headers("reader")))["items"] == [{**shared, "can_delete": False}]
    assert client.delete(SKILLS + "/" + shared["id"], headers=headers("reader")).status_code == 403
    for user in ("reader", "operator"):
        assert client.get(SKILLS + "/" + private["id"], headers=headers(user)).status_code == 404
        assert client.delete(FILES + "/" + doc["id"], headers=headers(user)).status_code == 404
    form = {"kind": "agent", "name": "支持", "skill_ids": [shared["id"], private["id"]], "file_ids": [doc["id"]]}
    for invalid in ({**form, "kind": "workflow"}, {**form, "file_ids": [private["id"]]}):
        assert client.post(PATH, headers=headers(), json=invalid).status_code == 400
    assert client.post(PATH, headers=headers("reader"), json=form).status_code == 400
    draft = data(client.post(PATH, headers=headers(key="material"), json=form))
    assert data(client.post(PATH, headers=headers(key="material"), json=form)) == draft
    assert client.post(PATH, headers=headers(key="material"), json={**form, "file_ids": []}).status_code == 409
    assert draft["skill_ids"] == sorted(form["skill_ids"]) and draft["file_ids"] == form["file_ids"]
    path = PATH + "/" + draft["id"]
    copy = data(client.post(path + "/copy", headers=headers(), json={}))
    assert copy["skill_ids"] == draft["skill_ids"] and copy["file_ids"] == draft["file_ids"]
    with materials.engine.connect() as conn:
        result = materials.context(conn, "author", draft["id"])
        assert all(x["content"] == "# 操作\n请先查询作业状态。" for x in result["skills"])
        assert result["files"][0]["truncated"] and len(result["files"][0]["content"]) == 16000
        assert materials.read_file(conn, "author", draft["id"], doc["id"], 17000)["content"] == "最终答案"
        assert materials.context(conn, "reader", draft["id"]) == {"files": [], "skills": []}
        with pytest.raises(ApiError) as exc:
            materials.read_file(conn, "reader", draft["id"], doc["id"])
        assert exc.value.status == 404
    detail = data(client.get(FILES + "/" + doc["id"], headers=headers()))
    assert detail["content"] == document_text and not detail["can_delete"]
    assert client.delete(FILES + "/" + doc["id"], headers=headers()).status_code == 409
    guarded = migrate(options, "downgrade", "0014_agent_config")
    assert guarded.returncode and "Archive Agent materials" in guarded.stderr
    for draft_id in (draft["id"], copy["id"]):
        cleared = data(client.patch(PATH + "/" + draft_id, headers=headers(), json={"revision": 1, "skill_ids": [], "file_ids": []}))
        assert cleared["skill_ids"] == [] and cleared["file_ids"] == []
    data(client.delete(FILES + "/" + doc["id"], headers=headers()))
    assert data(client.get(FILES, headers=headers())) == {"items": []}


def test_upload_validation(drafts):
    client, _ = drafts
    for filename, content in (("unknown.md", MANIFEST), ("bad.zip", b"not zip"),
                              ("bad.zip", archive([("../SKILL.md", MANIFEST)])),
                              ("duplicate.zip", archive([("a/SKILL.md", MANIFEST), ("b/SKILL.md", MANIFEST)])),
                              ("large.zip", archive([("SKILL.md", "x" * 65537)])),
                              ("blank.zip", archive([("data.md", "none")])),
                              ("SKILL.md", b"\x00")):
        assert 400 <= send(client, SKILLS, filename, content).status_code < 500
    assert send(client, FILES, "a.md", "content", scope="shared", user="operator").status_code == 400
    assert send(client, FILES, "a.txt", b"\xff").status_code == 422
    assert send(client, FILES, "script.py", "print(1)").status_code == 400


def test_docling_attachment(drafts, monkeypatch):
    client, _ = drafts
    monkeypatch.setattr(worker, "engine", materials.engine)
    upload = data(send(client, FILES, "排班.docx", buffered_docx()))
    assert upload["status"] == "queued"
    form = {"kind": "agent", "name": "测试", "file_ids": [upload["id"]]}
    assert client.post(PATH, headers=headers(), json=form).status_code == 409
    assert worker.process_one()
    record = data(client.get(FILES + "/" + upload["id"], headers=headers()))
    assert record["status"] == "ready", record["error"]
    assert "知识库上传缓冲验收" in record["content"]
    draft = data(client.post(PATH, headers=headers(), json=form))
    with materials.engine.connect() as conn:
        assert "知识库上传缓冲验收" in materials.context(conn, "author", draft["id"])["files"][0]["content"]
