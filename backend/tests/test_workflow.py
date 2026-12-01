"""Private workflow canvas, execution and data-source integration on PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Thread

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from icosp.core.errors import ApiError
from icosp.modules.agents import router as apps
from icosp.modules.agents.knowledge import worker
from icosp.modules.workflow import router, runtime, service
from test_agent_apps import PATH, data, drafts, headers
from test_knowledge import PATH as KNOWLEDGE, knowledge, live, uploaded
from test_mcp_connections import API_KEY, QUERY, TOKEN, create as create_mcp, managed, server


@pytest.fixture
def workspace(drafts, monkeypatch):
    client, _ = drafts
    monkeypatch.setattr(router, "engine", apps.engine)
    app = data(client.post(PATH, headers=headers(), json={"kind": "workflow", "name": "值班流程"}))
    return client, "/api/v1/workflows/" + app["id"]


def node(id, kind, **config):
    return {"id": id, "type": kind, "label": id, "x": 125, "y": -20, "config": config}


def edge(source, target, branch=None):
    return {"source": source, "target": target, "branch": branch}


def run(client, path, inputs, revision=2):
    return data(client.post(path + "/runs", headers=headers(), json={"inputs": inputs, "revision": revision}))


@live
def test_graph_revision_validation_history_and_privacy(workspace):
    client, path = workspace
    app_path = PATH + "/" + path.rsplit("/", 1)[1]
    original_app = data(client.get(app_path, headers=headers()))
    data(client.post(PATH, headers=headers(), json={"name":"稍后创建", "kind":"workflow"}))
    initial = data(client.get(path + "/graph", headers=headers()))
    assert initial == {"revision": 1, "nodes": [], "edges": [], "annotations": []}
    graph = {"nodes": [node("start", "input", key="message"), node("gate", "condition", left="{{start}}", operator="truthy"),
                       node("yes", "template", template="值班：{{start}}"), node("no", "template", template="无需值班"),
                       node("answer", "output", value="{{yes}}"), node("stop", "output", value="{{no}}")],
             "edges": [edge("start", "gate"), edge("gate", "yes", "true"), edge("gate", "no", "false"),
                       edge("yes", "answer"), edge("no", "stop")],
             "annotations": [{"id": "note1", "x": 10, "y": 15, "text": "晚班由运维组处理"}]}
    assert data(client.post(path + "/validate", headers=headers(), json=graph)) == {"valid": True, "issues": []}
    with ThreadPoolExecutor(2) as pool:
        writes = list(pool.map(lambda _: client.put(path + "/graph", headers=headers(), json={**graph, "revision": 1}),
                               range(2)))
    assert sorted(r.status_code for r in writes) == [200, 409]
    saved = data(next(r for r in writes if r.status_code == 200))
    assert saved == data(client.get(path + "/graph", headers=headers()))
    assert saved["revision"] == 2 and saved["annotations"] == graph["annotations"]
    edited_app = data(client.get(app_path, headers=headers()))
    assert edited_app["updated_at"] > original_app["updated_at"] and edited_app["revision"] == original_app["revision"]
    assert data(client.get(PATH, headers=headers()))["items"][0]["id"] == edited_app["id"]
    for value, answer, skipped in (("晚班", "值班：晚班", "no"), (False, "无需值班", "yes")):
        result = run(client, path, {"message": value})
        assert result["status"] == "succeeded" and result["output"] == answer
        assert next(s for s in result["steps"] if s["node_id"] == skipped)["status"] == "skipped"
        assert result == data(client.get(path + "/runs/" + result["id"], headers=headers()))
    failed = run(client, path, {})
    assert failed["status"] == "failed" and failed["steps"][0]["status"] == "failed"
    assert failed["steps"][0]["started_at"] <= failed["steps"][0]["finished_at"]
    assert failed["steps"][0]["duration_ms"] >= 0
    assert all(s["status"] == "skipped" and s["started_at"] is None for s in failed["steps"][1:])
    assert len(data(client.get(path + "/runs", headers=headers()))["items"]) == 3
    assert client.post(path + "/runs", headers=headers(), json={"revision": 1}).status_code == 409
    for user in ("reader", "operator"):
        for endpoint in ("/graph", "/catalog", "/runs", "/runs/" + failed["id"]):
            assert client.get(path + endpoint, headers=headers(user)).status_code == 404
        assert client.put(path + "/graph", headers=headers(user), json={**graph, "revision": 2}).status_code == 404
    assert client.get(path + "/runs").status_code == 401


@live
@pytest.mark.parametrize("recover", [False, True])
def test_live_node_trace_and_finalization(workspace, monkeypatch, recover):
    client, path = workspace
    graph = {"nodes": [node("q", "input", key="q"), node("call", "tool", tool_id="current_time", arguments={}),
                       node("out", "output", value="{{call}}")], "edges": [edge("q", "call"), edge("call", "out")]}
    data(client.put(path + "/graph", headers=headers(), json={**graph, "revision": 1}))
    started, release = Event(), Event()
    execute_node = runtime.execute_node
    invoked = []

    def slow(conn, owner, current, config, inputs, invoke_tool):
        invoked.append(current.id)
        if current.id == "call":
            started.set()
            assert release.wait(10), "test did not release the in-flight node"
            if not recover:
                raise ApiError(503, "TEST_TIMEOUT", "外部服务超时")
        return execute_node(conn, owner, current, config, inputs, invoke_tool)

    monkeypatch.setattr(runtime, "execute_node", slow)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(run, client, path, {"q": "sample"})
        try:
            assert started.wait(10)
            entry, = data(client.get(path + "/runs", headers=headers()))["items"]
            detail_path = path + "/runs/" + entry["id"]
            active = data(client.get(detail_path, headers=headers()))
            a, b, c = active["steps"]
            assert active["status"] == "running" and [s["status"] for s in (a, b, c)] == ["succeeded", "running", "pending"]
            assert a["started_at"] <= a["finished_at"] and a["duration_ms"] >= 0
            assert b["started_at"] and b["finished_at"] is None and b["input"]["tool_id"] == "current_time"
            assert c["started_at"] is c["finished_at"] is c["duration_ms"] is None
            if recover:
                with apps.engine.begin() as conn:
                    conn.execute(text("UPDATE workflow_run SET updated_at=now()-interval '6 minutes' WHERE id=:id"),
                                 {"id": entry["id"]})
                recovered = data(client.get(detail_path, headers=headers()))
                assert recovered["steps"][1]["error"] == recovered["error"] == service.INTERRUPTED
                assert recovered["steps"][1]["interrupted"] and recovered["steps"][1]["duration_ms"] is None
        finally:
            release.set()
        result = future.result(timeout=10)
    assert result == data(client.get(detail_path, headers=headers()))
    assert result["status"] == "failed"
    a, b, c = result["steps"]
    assert [s["status"] for s in (a, b, c)] == ["succeeded", "failed", "skipped"]
    assert b["started_at"] <= b["finished_at"] and b["output"] is None
    assert c["started_at"] is c["finished_at"] is None
    if recover:
        assert result == recovered and invoked == ["q", "call"]
    else:
        assert b["error"] == "外部服务超时" and b["duration_ms"] >= 0


@live
def test_history_pages_are_stable_and_scoped(workspace):
    client, path = workspace
    app_id = path.rsplit("/",1)[1]
    other = data(client.post(PATH, headers=headers(), json={"kind": "workflow", "name": "同账号的另一个流程"}))
    reader = data(client.post(PATH, headers=headers("reader"), json={"kind": "workflow", "name": "读者流程"}))
    older_ids = ["d","c","b","a","earlier"]
    insert = text("""
        INSERT INTO workflow_run(id,app_id,revision,status,inputs,steps,created_at,finished_at)
        VALUES (:id,:app,1,'succeeded','{}','[]',CAST(:time AS timestamptz),CAST(:time AS timestamptz))
    """)
    with apps.engine.begin() as conn:
        conn.execute(insert, [{"id": key, "app": app_id, "time": "2025-02-01" if key!="earlier" else "2025-01-01"}
                              for key in older_ids])
        conn.execute(insert, [{"id": "other", "app": other["id"], "time":"2025-02-01"},
                              {"id": "reader", "app": reader["id"], "time":"2025-02-01"}])

    def page(cursor=None):
        params = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        return data(client.get(path+"/runs", headers=headers(), params=params))

    first = page()
    assert first["next_cursor"] == "c"
    with apps.engine.begin() as conn:
        conn.execute(insert, {"id": "new", "app": app_id, "time":"2025-03-01"})
    second = page(first["next_cursor"])
    assert second["next_cursor"] == "a"
    last = page(second["next_cursor"])
    assert last["next_cursor"] is None
    assert [item["id"] for batch in (first, second, last) for item in batch["items"]] == older_ids
    assert page()["items"][0]["id"] == "new"
    for foreign in ["other", "reader", "absent"]:
        rejected = client.get(path+"/runs", headers=headers(), params={"cursor":foreign})
        assert rejected.status_code == 400 and rejected.json()["error"]["code"] == "WORKFLOW_HISTORY_CURSOR"
    assert client.get(path+"/runs", headers=headers("reader"), params={"cursor":"reader"}).status_code == 404


@live
def test_old_history_does_not_invent_step_timing(workspace):
    client, path = workspace
    app_id = path.rsplit("/", 1)[1]
    legacy = [{"node_id": "a", "type": "input", "status": "succeeded", "output": 1},
              {"node_id": "b", "type": "output", "status": "skipped", "output": None}]
    with apps.engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO workflow_run(id,app_id,revision,status,inputs,steps)
            VALUES ('old',:app,1,'running','{}',CAST(:steps AS jsonb))
        """), {"app": app_id, "steps": json.dumps(legacy)})
    detail_path = path + "/runs/old"
    active = data(client.get(detail_path, headers=headers()))
    assert [s["status"] for s in active["steps"]] == ["succeeded", "unknown"]
    with apps.engine.begin() as conn:
        conn.execute(text("UPDATE workflow_run SET updated_at=now()-interval '6 minutes' WHERE id='old'"))
    recovered = data(client.get(detail_path, headers=headers()))
    assert active["steps"] == recovered["steps"] and recovered["error"] == service.INTERRUPTED
    assert all("started_at" not in s for s in recovered["steps"])


@live
def test_validation_reports_nodes_edges_and_arguments(workspace):
    client, path = workspace
    graph = {"nodes": [node("a", "input", key="q"), node("b", "tool", tool_id="get_my_job",
                                                          arguments={"owner_id": "other"}),
                       node("c", "llm", model_id="hidden", prompt=""), node("d", "output", value="{{absent}}")],
             "edges": [edge("a", "b"), edge("b", "c"), edge("c", "d"), edge("wrong", "b")]}
    validation = data(client.post(path + "/validate", headers=headers(), json=graph))
    problems = {(i["node_id"], i["field"]) for i in validation["issues"]}
    assert not validation["valid"] and {(None,"edges"), ("b","arguments.job_id"), ("b","arguments.owner_id"),
                                         ("c","model_id"), ("c","prompt"), ("d","value")} <= problems
    graph["edges"].append(edge("c", "b"))
    assert any("循环" in i["message"] for i in data(client.post(path + "/validate", headers=headers(), json=graph))["issues"])
    data(client.put(path + "/graph", headers=headers(), json={**graph,"revision":1}))
    response = client.post(path + "/runs", headers=headers(), json={"revision":2})
    assert response.status_code == 400 and response.json()["error"]["code"] == "WORKFLOW_INVALID"
    assert data(client.get(path + "/runs", headers=headers())) == {"items":[], "next_cursor":None}


@live
def test_tool_execution_enforces_owner_and_persists_trace(workspace):
    client, path = workspace
    with apps.engine.begin() as conn:
        for key, user in (("mine","author"), ("other","reader")):
            conn.execute(text("""INSERT INTO compute_job(id,owner_id,submit_key,name,kind,input_limit)
                                 VALUES (:id,:owner,:id,:id,'prime_count',1000)"""), {"id": key,"owner": user})
    graph = {"nodes": [node("id", "input", key="job"), node("job", "tool", tool_id="get_my_job",
                                                            arguments={"job_id":"{{id}}"}),
                       node("out", "output", value="{{job.name}}")],
             "edges": [edge("id","job"),edge("job","out")]}
    data(client.put(path + "/graph", headers=headers(), json={**graph, "revision":1}))
    ok = run(client, path, {"job":"mine"})
    assert ok["status"] == "succeeded" and ok["output"] == "mine"
    assert ok["steps"][1]["input"]["arguments"] == {"job_id":"mine"}
    denied = run(client, path, {"job":"other"})
    assert denied["status"] == "failed" and denied["steps"][1]["status"] == "failed"
    assert "作业不存在" in denied["error"] and denied["steps"][2]["status"] == "skipped"


@live
def test_knowledge_to_llm_via_real_protocol(workspace, knowledge):
    client, path = workspace
    upload = uploaded(client, "值班记录.txt", "值班交接编号 HND-725")
    kb = data(client.post(KNOWLEDGE, headers=headers(), json={
        "name":"交接", "upload_ids":[upload], "mode":"fulltext", "model_id":None,
    }))
    assert worker.process_one()
    prompts = []

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompts.append(payload["messages"][0]["content"])
            raw = json.dumps({"choices":[{"message":{"role":"assistant","content":"已核对交接编号 HND-725"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}/v1"
            with apps.engine.begin() as conn:
                conn.execute(text("INSERT INTO asset_model_endpoint(base_url) VALUES (:base)"), {"base":base})
                conn.execute(text("""
                    INSERT INTO asset_model(id,name,kind,scope,owner_id,base_url,provider_model)
                    VALUES ('local-chat','local chat','llm','private','author',:base,'chat')
                """), {"base":base})
            graph = {"nodes":[node("q","input",key="question"),
                              node("kb","knowledge",base_id=kb["id"],query="{{q}}"),
                              node("model","llm",model_id="local-chat",prompt="核对：{{kb.items.0.text}}"),
                              node("answer","output",value="{{model}}")],
                     "edges":[edge("q","kb"),edge("kb","model"),edge("model","answer")]}
            catalog = data(client.get(path + "/catalog",headers=headers()))
            assert "local-chat" in {m["id"] for m in catalog["models"]}
            assert kb["id"] in {k["id"] for k in catalog["knowledge_bases"]}
            assert any(t["id"]=="get_my_job" and "job_id" in t["parameters"]["required"] for t in catalog["tools"])
            data(client.put(path+"/graph",headers=headers(),json={**graph,"revision":1}))
            result = run(client,path,{"question":"HND-725"})
            assert result["status"] == "succeeded", result["error"]
            assert prompts == ["核对：值班交接编号 HND-725"] and result["output"] == "已核对交接编号 HND-725"
            assert result["steps"][1]["output"]["items"][0]["filename"] == "值班记录.txt"
        finally:
            server.shutdown()
            thread.join()


@live
def test_copy_graph_resets_revision_and_omits_runs(workspace, monkeypatch):
    client, path = workspace
    graph = {"nodes": [node("a","input",key="value"), node("b","output",value="{{a}}")],
             "edges": [edge("a","b")], "annotations":[{"id":"note1", "x":3,"y":5,"text":"示例"}]}
    data(client.put(path+"/graph", headers=headers(), json={**graph,"revision":1}))
    run(client,path,{"value":"hello"})
    app_id = path.rsplit("/",1)[1]
    copy_graph = apps.copy_graph

    def copy_while_editor_is_waiting(conn, source, target):
        with apps.engine.begin() as editor, pytest.raises(OperationalError) as blocked:
            editor.execute(text("SELECT id FROM agent_app WHERE id=:id FOR UPDATE NOWAIT"), {"id":source})
        assert blocked.value.orig.sqlstate == "55P03"
        copy_graph(conn, source, target)

    monkeypatch.setattr(apps, "copy_graph", copy_while_editor_is_waiting)
    copy = data(client.post(PATH+"/"+app_id+"/copy",headers=headers(key="copy"),json={}))
    copy_path = "/api/v1/workflows/"+copy["id"]
    copied = data(client.get(copy_path+"/graph",headers=headers()))
    assert copied == {**graph,"revision":1}
    assert data(client.get(copy_path+"/runs",headers=headers())) == {"items":[], "next_cursor":None}


@live
def test_real_mcp_operation_in_workflow(workspace, managed):
    client, path = workspace
    _, _, state, form = managed
    connection = create_mcp(client, form)
    tool_id = connection["tools"][0]["id"]
    catalog = data(client.get(path + "/catalog", headers=headers()))
    assert any(t["id"] == tool_id and t["parameters"]["required"] == ["query"] for t in catalog["tools"])
    graph = {"nodes": [node("a", "input", key="topic"), node("mcp", "tool", tool_id=tool_id, arguments={"query":"{{a}}"}),
                       node("out", "output", value="{{mcp.structuredContent.answer}}")],
             "edges": [edge("a","mcp"), edge("mcp","out")]}
    data(client.put(path + "/graph", headers=headers(), json={**graph,"revision":1}))
    result = run(client, path, {"topic":"GPU"})
    assert result["status"] == "succeeded" and result["output"] == "lookup:GPU"
    assert any(method == "tools/call" for method, _ in state["requests"])
    assert all(secret not in json.dumps(result) for secret in (TOKEN, API_KEY, QUERY))
    other = data(client.post(PATH, headers=headers("reader"), json={"kind":"workflow","name":"只读者"}))
    other_path = "/api/v1/workflows/" + other["id"]
    validation = data(client.post(other_path + "/validate",headers=headers("reader"),json=graph))
    assert not validation["valid"] and any(i["field"] == "tool_id" for i in validation["issues"])
