"""Published snapshots are private and shared by both runtime entry points."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import preview as agent_preview, router as apps, tools
from icosp.modules.workflow import publication_router as api
from icosp.modules.workflow.execution import execution_scope
from test_agent_apps import PATH, data, drafts, headers
from test_agent_preview import call
from test_knowledge import live
from test_workflow import edge, node, run, workspace

PUBLISHED = "/api/v1/workflow-tools"


@pytest.fixture
def publication(workspace, monkeypatch):
    client, path = workspace
    monkeypatch.setattr(api, "engine", apps.engine)
    monkeypatch.setattr(agent_preview, "engine", apps.engine)
    app_id = path.rsplit("/", 1)[1]
    return client, path, {"app_id": app_id, "graph_revision": 2, "name": "文字工具", "description": "拼接消息"}


def graph(template):
    return {"nodes": [node("start","input",key="q"),node("msg","template",template=template),
                      node("out","output",value="{{msg}}")], "edges":[edge("start","msg"),edge("msg","out")]}


def save(client, path, body, revision=1):
    return data(client.put(path+"/graph", headers=headers(), json={**body,"revision":revision}))


@live
def test_workflow_tool_versions_agent_calls_and_remove(publication, monkeypatch):
    client, path, form = publication
    assert client.get(PUBLISHED).status_code == 401
    assert client.post(PUBLISHED, headers=headers(), json=form | {"graph_revision":1}).status_code == 400
    save(client, path, graph("v1 {{start}}"))
    sources = data(client.get(PUBLISHED+"/sources", headers=headers()))["items"]
    assert sources[0]["valid"] and sources[0]["input_schema"]["required"] == ["q"]
    assert client.post(PUBLISHED, headers=headers("reader"), json=form).status_code == 404
    assert client.post(PUBLISHED, headers=headers(), json=form | {"graph_revision":1}).status_code == 409
    item = data(client.post(PUBLISHED, headers=headers(), json=form))
    key = item["id"]
    save(client, path, graph("v2 {{start}}"), 2)
    with apps.engine.connect() as conn:
        assert tools.execute(conn,"author",key,{"q":"A"},[]) == {"output":"v1 A","version":1}
        assert not tools.descriptors([key], [], conn, "reader")
        with pytest.raises(ApiError) as missing:
            tools.execute(conn,"reader",key,{"q":"A"},[])
        assert missing.value.status == 404
    listing = data(client.get(PUBLISHED, headers=headers()))["items"][0]
    assert listing["revision"] == 1 and listing["graph_revision"] == 2 and listing["current_graph_revision"] == 3
    assert data(client.get(PUBLISHED, headers=headers("operator")))["items"] == []
    update = form | {"revision":1, "graph_revision":3}
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: client.put(PUBLISHED+"/"+key, headers=headers(), json=update), [1,2]))
    assert sorted(r.status_code for r in responses) == [200,409]
    with apps.engine.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM workflow_tool_version WHERE tool_id=:id"), {"id":key}) == 2
        conn.execute(text("""INSERT INTO asset_model(id,name,kind,scope,base_url,provider_model)
                             VALUES ('chat','chat','llm','shared','https://api.siliconflow.cn/v1','chat')"""))
    agent = data(client.post(PATH, headers=headers(), json={"kind":"agent","name":"助理","model_id":"chat","tool_ids":[key]}))
    def completion(_model, messages, functions):
        if messages[-1]["role"] == "user":
            assert functions[0]["function"]["parameters"]["required"] == ["q"]
            return {"tool_calls":[call(key, {"q":"Agent"})]}
        return {"content":"完成"}
    monkeypatch.setattr(agent_preview,"completion",completion)
    tested = data(client.post(PATH+"/"+agent["id"]+"/preview", headers=headers(),
                              json={"revision":1,"messages":[{"role":"user","content":"运行"}]}))
    assert tested["trace"][0]["ok"] and tested["trace"][0]["result"] == {"version":2,"output":"v2 Agent"}
    other = data(client.post(PATH,headers=headers(),json={"kind":"workflow","name":"调用方"}))
    other_path = "/api/v1/workflows/" + other["id"]
    chained = {"nodes":[node("a","input",key="q"),node("alias","tool",tool_id=key,arguments={"q":"{{a}}"}),
                        node("out","output",value="{{alias.output}}")], "edges":[edge("a","alias"),edge("alias","out")]}
    save(client, other_path, chained)
    assert run(client, other_path, {"q":"Flow"})["output"] == "v2 Flow"
    denied = client.post(PUBLISHED, headers=headers(), json=form | {"app_id":other["id"]})
    assert denied.status_code == 400 and "不能包含工作流工具" in denied.text
    with apps.engine.connect() as conn, execution_scope():
        with pytest.raises(ApiError) as overflow:
            for _ in range(43):
                tools.execute(conn, "author", key, {"q":"A"}, [])
        assert overflow.value.code == "WORKFLOW_CHAIN_LIMIT"
    assert client.delete(PUBLISHED+"/"+key, headers=headers("reader"),params={"revision":2}).status_code == 404
    assert client.delete(PUBLISHED+"/"+key, headers=headers(),params={"revision":1}).status_code == 409
    data(client.delete(PUBLISHED+"/"+key, headers=headers(),params={"revision":2}))
    detached = data(client.get(other_path+"/graph", headers=headers()))
    assert detached["revision"] == 3 and detached["nodes"][1]["config"]["tool_id"] == ""
    assert data(client.get(PATH+"/"+agent["id"],headers=headers()))["tool_ids"] == []
    assert data(client.get(path+"/graph",headers=headers()))["revision"] == 3


@live
def test_published_workflow_uses_caller_ownership_and_defaults(publication):
    client, path, form = publication
    flow = {"nodes": [node("key", "input", key="job", default="mine"),
                      node("lookup", "tool", tool_id="get_my_job", arguments={"job_id":"{{key}}"}),
                      node("output", "output", value="{{lookup.name}}")],
            "edges": [edge("key", "lookup"), edge("lookup", "output")]}
    save(client, path, flow)
    item = data(client.post(PUBLISHED, headers=headers(), json=form))
    with apps.engine.begin() as conn:
        for name, owner in (("mine","author"), ("theirs","reader")):
            conn.execute(text("""INSERT INTO compute_job(id,owner_id,submit_key,name,kind,input_limit)
                                 VALUES (:id,:owner,:id,:id,'prime_count',1000)"""), {"id": name, "owner": owner})
        schema = tools.descriptors([item["id"]], [], conn, "author")[0]["function"]["parameters"]
        assert schema["required"] == [] and schema["properties"]["job"]["default"] == "mine"
        assert tools.execute(conn, "author", item["id"], {}, [])["output"] == "mine"
        with pytest.raises(ApiError) as denied:
            tools.execute(conn, "author", item["id"], {"job":"theirs"}, [])
        assert denied.value.code == "JOB_NOT_FOUND"
        with pytest.raises(ApiError) as invalid:
            tools.execute(conn, "author", item["id"], {"owner_id":"reader"}, [])
        assert invalid.value.code == "INVALID_TOOL_ARGUMENTS"
