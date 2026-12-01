"""Model-facing Agent material reads with an isolated PostgreSQL backend."""
import json

import psycopg
import pytest
from sqlalchemy import event

from icosp.core.errors import ApiError
from icosp.modules.agents import materials, preview
from test_agent_apps import PATH, data, drafts, headers, pytestmark
from test_agent_materials import FILES, SKILLS, send
from test_agent_preview import call


def test_model_reads_only_requested_bound_materials(drafts, monkeypatch):
    client, options = drafts
    monkeypatch.setattr(preview, "engine", materials.engine)
    with psycopg.connect(options=options) as db:
        db.execute("""
            INSERT INTO asset_model(id,name,kind,scope,base_url,provider_model)
            VALUES ('chat','chat','llm','shared','https://api.siliconflow.cn/v1','chat')
        """)
    manifest = "---\nname: 排班\ndescription: 解释轮班规则\n---\n人员每七天换班。"
    skill = data(send(client, SKILLS, "SKILL.md", manifest, user="operator", scope="shared"))
    doc = data(send(client, FILES, "排班.txt", "甲" * 8000 + "周一值班"))
    other_skill = data(send(client, SKILLS, "SKILL.md", "# 仅读者\n不能公开", user="reader"))
    other_file = data(send(client, FILES, "私有资料.md", "不能公开", user="reader"))
    form = {"kind": "agent", "name": "助手", "model_id": "chat", "skill_ids": [skill["id"]], "file_ids": [doc["id"]]}
    draft = data(client.post(PATH, headers=headers(), json=form))
    path = PATH + "/" + draft["id"] + "/preview"
    body = {"revision": 1, "messages": [{"role": "user", "content": "请查看技能和排班表"}]}
    assert client.post(path, headers=headers("reader"), json=body).status_code == 404
    with materials.engine.connect() as conn:
        assert materials.bindings(conn, "reader", draft["id"]) == {"files": [], "skills": []}
        for fn, identifier in ((materials.read_skill, skill["id"]), (materials.read_file, doc["id"])):
            with pytest.raises(ApiError) as exc:
                fn(conn, "reader", draft["id"], identifier)
            assert exc.value.status == 404
    statements = []

    def capture(_conn, _cursor, sql, _params, _context, _many):
        statements.append(sql)

    def post(_model, _path, payload):
        messages = payload["messages"]
        if messages[-1]["role"] == "user":
            # Reading the index must not expand Docling sections or fetch text columns.
            assert not any("jsonb_array_elements" in sql or "m.content" in sql for sql in statements)
            index = messages[0]["content"]
            assert "人员每七天换班" not in index and "周一值班" not in index
            assert "解释轮班规则" in index and other_file["id"] not in index
            assert {fn["function"]["name"] for fn in payload["tools"]} == {"read_skill", "read_file"}
            requests = [("read_skill", {"id": skill["id"]}), ("read_file", {"id": doc["id"], "offset": 8000}),
                        ("read_skill", {"id": other_skill["id"]}), ("read_file", {"id": other_file["id"]}),
                        ("read_skill", {"id": doc["id"]}), ("read_file", {"id": doc["id"], "offset": True})]
            reply = {"tool_calls": [call(name, args, "call_" + str(i)) for i, (name, args) in enumerate(requests)]}
        else:
            values = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            assert values[0]["content"] == "人员每七天换班。" and values[0]["offset"] == 0
            assert values[1]["content"] == "周一值班" and not values[1]["truncated"]
            assert [value["code"] for value in values[2:]] == ["AGENT_MATERIAL_NOT_FOUND"] * 3 + ["INVALID_TOOL_ARGUMENTS"]
            assert "不能公开" not in json.dumps(values, ensure_ascii=False)
            reply = {"content": "人员每七天换班，排班表列出了周一值班。"}
        return {"choices": [{"message": reply}]}

    monkeypatch.setattr(preview.model_registry, "post", post)
    event.listen(materials.engine, "before_cursor_execute", capture)
    try:
        result = data(client.post(path, headers=headers(), json=body))
    finally:
        event.remove(materials.engine, "before_cursor_execute", capture)
    assert result["answer"] and [row["ok"] for row in result["trace"]] == [True, True, False, False, False, False]
