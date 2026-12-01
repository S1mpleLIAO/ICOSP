"""Real authenticated imported GETs, private/shared discovery and workflow execution."""
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import openapi_imports as imports, preview, router, tools
from test_agent_apps import PATH as APPS, data, drafts, headers
from test_knowledge import live
from test_workflow import edge, node, run, workspace


PATH = "/api/v1/openapi-imports"
SECRET = "test-only-collection-key"
DOC = {"openapi": "3.1.0", "info": {"title": "Tests", "version": "1"}, "servers": [{"url": "https://unused.invalid"}],
       "paths": {"/prices/{symbol}": {"get": {"operationId": "price", "summary": "价格查询",
                 "parameters": [{"name": "symbol", "in": "path", "required": True, "schema": {"type": "string"}},
                               {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 10}},
                               {"name": "detail", "in": "query", "schema": {"type": "boolean"}}]}},
                "/write": {"post": {"operationId": "save"}}}}


@pytest.fixture
def provider():
    calls = []

    class Service(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if body["messages"][-1]["role"] == "tool":
                observed = json.loads(body["messages"][-1]["content"])["price"]
                message = {"content": "报价 " + str(observed)}
            else:
                name = body["tools"][0]["function"]["name"]
                message = {"tool_calls": [{"id": "quote", "type": "function", "function": {
                    "name": name, "arguments": json.dumps({"symbol": "AGENT"}),
                }}]}
            raw = json.dumps({"choices": [{"message": message}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            calls.append((self.path, self.headers.get("X-API-Key")))
            if self.path.startswith("/v1/prices/REDIRECT"):
                self.send_response(302)
                self.send_header("Location", "/not-allowed")
                self.end_headers()
                return
            if self.headers.get("X-API-Key") != SECRET:
                self.send_response(401)
                self.end_headers()
                return
            value = {"price": 12.5, "path": "/public/prices"}
            if self.path.endswith("/SELF"):
                value["next"] = "http://" + self.headers["Host"] + self.path
            if self.path.endswith("/RELATIVE"):
                value["next"] = "v1/prices/next-page"
            if self.path.endswith("/ECHO"):
                value["debug"] = "provided " + SECRET
            raw = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Service) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def setup_import(drafts, provider, monkeypatch, tmp_path):
    client, _ = drafts
    base, calls = provider
    (tmp_path/"model-key").write_bytes(Fernet.generate_key())
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("ICOSP_OPENAPI_TRUSTED_BASE_URLS", base)
    monkeypatch.setattr(imports, "engine", router.engine)
    body = {"name": "服务查询", "scope": "personal", "base_url": base, "api_key": SECRET, "auth_header": "X-API-Key",
            "schema_json": json.dumps(DOC)}
    return client, body, calls


@live
def test_import_test_binding_and_real_workflow(setup_import, workspace):
    client, body, calls = setup_import
    _, workflow = workspace
    assert client.get(PATH).status_code == 401
    assert client.post(PATH, headers=headers(), json=body | {"scope": "shared"}).status_code == 403
    item = data(client.post(PATH, headers=headers(), json=body))
    assert item["skipped_methods"] == 1 and len(item["tools"]) == 1 and SECRET not in json.dumps(item)
    tool = item["tools"][0]
    assert tool["operation_id"] == "price" and tool["input_schema"]["required"] == ["symbol"]
    assert data(client.get(PATH, headers=headers()))["items"] == [item]
    for user in ("operator", "reader"):
        assert not data(client.get(PATH, headers=headers(user)))["items"]
        assert client.delete(PATH + "/" + item["id"], headers=headers(user)).status_code == 404
    with router.engine.connect() as conn:
        snapshot = conn.execute(text("SELECT row_to_json(c)::text FROM agent_openapi_import c")).scalar_one()
        assert SECRET not in snapshot
        assert tools.descriptors([tool["id"]], [], conn, "author")[0]["function"]["parameters"] == tool["input_schema"]
        assert tools.descriptors([tool["id"]], [], conn, "reader") == []
    agent = data(client.post(APPS, headers=headers(), json={"name": "检索助手", "kind": "agent", "tool_ids": [tool["id"]]}))
    test_url = PATH + "/" + item["id"] + "/tools/" + tool["id"] + "/test"
    assert client.post(test_url, headers=headers("reader"), json={"arguments": {"symbol": "GPU"}}).status_code == 404
    assert data(client.post(test_url, headers=headers(), json={"arguments": {"symbol": "GPU", "limit": 2, "detail": False}}))["result"]["price"] == 12.5
    assert calls == [("/v1/prices/GPU?limit=2&detail=false", SECRET)]
    for args in ({"symbol": ".."}, {"symbol": "A/B"}, {"symbol": "GPU", "limit": 11}, {"symbol": "GPU", "limit": True},
                 {"symbol": "GPU", "header": "bad"}):
        assert client.post(test_url, headers=headers(), json={"arguments": args}).status_code == 400
    graph = {"nodes": [node("input", "input", key="symbol"), node("quote", "tool", tool_id=tool["id"], arguments={"symbol": "{{input}}"}),
                      node("out", "output", value="{{quote.price}}")],
             "edges": [edge("input", "quote"), edge("quote", "out")]}
    data(client.put(workflow + "/graph", headers=headers(), json=graph | {"revision": 1}))
    actual = run(client, workflow, {"symbol": "ACCEL"})
    assert actual["status"] == "succeeded" and actual["output"] == 12.5
    assert calls[-1] == ("/v1/prices/ACCEL", SECRET)
    for symbol in ("ECHO", "REDIRECT", "SELF", "RELATIVE"):
        failed = client.post(test_url, headers=headers(), json={"arguments": {"symbol": symbol}})
        assert failed.status_code == 502 and SECRET not in failed.text
    assert all(path != "/not-allowed" for path, _ in calls)
    data(client.delete(PATH + "/" + item["id"], headers=headers()))
    assert data(client.get(APPS + "/" + agent["id"], headers=headers()))["tool_ids"] == []
    assert not data(client.post(workflow + "/validate", headers=headers(), json=graph))["valid"]


@live
def test_internal_trust_approval_and_recheck(setup_import, monkeypatch):
    client, body, _ = setup_import
    imported = data(client.post(PATH, headers=headers(), json=body))
    monkeypatch.delenv("ICOSP_OPENAPI_TRUSTED_BASE_URLS")
    key = imported["tools"][0]["id"]
    with router.engine.connect() as conn, pytest.raises(ApiError) as blocked:
        tools.execute(conn, "author", key, {"symbol": "GPU"}, [])
    assert blocked.value.status == 403
    assert client.post(PATH, headers=headers(), json=body).status_code == 403
    assert client.post(PATH, headers=headers(), json=body | {"trust_internal": True}).status_code == 403
    shared = data(client.post(PATH, headers=headers("operator"), json=body | {"scope": "shared", "trust_internal": True}))
    shared_tool = shared["tools"][0]["id"]
    listing = data(client.get(PATH, headers=headers("reader")))["items"]
    assert listing[0]["id"] == shared["id"] and not listing[0]["can_manage"]
    assert client.delete(PATH + "/" + shared["id"], headers=headers("reader")).status_code == 403
    with router.engine.connect() as conn:
        assert tools.execute(conn, "reader", shared_tool, {"symbol": "GPU"}, [])["price"] == 12.5
    trial = PATH + "/" + shared["id"] + "/tools/" + shared_tool + "/test"
    for symbol in ("SELF", "RELATIVE", "ECHO"):
        refused = client.post(trial, headers=headers("reader"), json={"arguments": {"symbol": symbol}})
        assert refused.status_code == 502 and SECRET not in refused.text and "/v1/prices" not in refused.text
    data(client.delete(PATH + "/" + shared["id"], headers=headers("operator")))
    for unsafe in ("http://name:secret@example.invalid", "https://example.invalid/api?key=x",
                   "https://example.invalid/one/../two", "https://169.254.169.254"):
        assert client.post(PATH, headers=headers("operator"), json=body | {"base_url": unsafe, "trust_internal": True}).status_code in (400, 403)
    assert client.post(PATH, headers=headers(), json=body | {"auth_header": "Host"}).status_code == 400


@pytest.mark.parametrize("change", ["only_post", "no_id", "ref", "object", "header", "address", "request_body", "traversal"])
def test_reject_unsupported_imports(change):
    doc = deepcopy(DOC)
    op = doc["paths"]["/prices/{symbol}"]["get"]
    if change == "only_post": del doc["paths"]["/prices/{symbol}"]
    elif change == "no_id": del op["operationId"]
    elif change == "ref": op["parameters"] = [{"$ref": "https://example.invalid/params"}]
    elif change == "object": op["parameters"][0]["schema"]["type"] = "object"
    elif change == "header": op["parameters"][0]["in"] = "header"
    elif change == "address": op["servers"] = [{"url": "https://different.example"}]
    elif change == "request_body": op["requestBody"] = {}
    else: doc["paths"]["/../private/{symbol}"] = doc["paths"].pop("/prices/{symbol}")
    body = imports.Create(name="服务", scope="personal", base_url="https://example.test", schema_json=json.dumps(doc))
    with pytest.raises(ApiError) as failure:
        imports.compile_document(body, "abc")
    assert failure.value.code == "OPENAPI_SCHEMA_INVALID"

@live
def test_agent_preview_with_http_model_and_imported_http_operation(setup_import, monkeypatch):
    client, body, calls = setup_import
    item = data(client.post(PATH, headers=headers(), json=body))
    tool_id = item["tools"][0]["id"]
    monkeypatch.setattr(preview, "engine", router.engine)
    with router.engine.begin() as conn:
        conn.execute(text("INSERT INTO asset_model_endpoint(base_url) VALUES (:base)"), {"base": body["base_url"]})
        conn.execute(text("""
            INSERT INTO asset_model(id,name,kind,scope,base_url,provider_model)
            VALUES ('fixture','报价模型','llm','shared',:base,'fixture')
        """), {"base": body["base_url"]})
    draft = data(client.post(APPS, headers=headers(), json={
        "name": "报价助手", "kind": "agent", "model_id": "fixture", "tool_ids": [tool_id],
    }))
    result = data(client.post(APPS + "/" + draft["id"] + "/preview", headers=headers(),
                              json={"revision": 1, "messages": [{"role": "user", "content": "查询报价"}]}))
    assert result["answer"] == "报价 12.5"
    assert result["trace"][0]["ok"] and result["trace"][0]["tool"] == tool_id
    assert calls == [("/v1/prices/AGENT", SECRET)]
