"""Exercise the OpenAPI provider against a real loopback HTTP server."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from icosp.core.errors import ApiError
from icosp.modules.agents import openapi_tools as provider, tools
from test_agent_apps import PATH, data, drafts, headers
from test_knowledge import live


EXAMPLE = Path(__file__).resolve().parents[2] / "deploy" / "agent-tools.example.json"


@pytest.fixture
def installed(tmp_path, monkeypatch):
    requests = []

    class Notices(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            status = 200
            body = {"items": [{"title": "维护公告"}]}
            if self.path.endswith("/redirect"):
                status = 302
            elif self.path.endswith("/error"):
                status, body = 500, {"error": "private-upstream-message"}
            elif self.path.endswith("/large"):
                body = {"items": ["A" * 20_000]}
            elif self.path.endswith("/echo"):
                body = {"auth": self.headers.get("Authorization")}
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if status == 302:
                self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(json.dumps(body, ensure_ascii=False).encode())

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Notices) as server:
        document = json.loads(EXAMPLE.read_text())
        document["servers"][0]["url"] = f"http://127.0.0.1:{server.server_port}/v1"
        document["x-icosp-bearer-env"] = "ICOSP_TOOL_NOTICE_TOKEN"
        route = document["paths"]["/notices/{category}"]["get"]
        route["parameters"].append({"name": "phrase", "in": "query", "schema": {"type": "string", "maxLength": 40}})
        document["paths"]["/hidden"] = {"get": {"operationId": "hidden"}}
        for slug in ("redirect", "error", "large", "echo"):
            document["paths"]["/" + slug] = {"get": {"operationId": slug, "x-icosp-public-tool": True}}
        (tmp_path / "notices.json").write_text(json.dumps(document), encoding="utf-8")
        monkeypatch.setattr(provider, "DIRECTORY", tmp_path)
        monkeypatch.setenv("ICOSP_TOOL_NOTICE_TOKEN", "test-only-credential")
        provider.installed.cache_clear()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield requests
        finally:
            server.shutdown()
            thread.join()
            provider.installed.cache_clear()


def test_openapi_catalog_and_call(installed):
    catalog = {entry["id"]: entry for entry in tools.catalog()}
    assert catalog["api_public_notices"]["group"] == "平台公告"
    assert "api_hidden" not in catalog
    specs = tools.descriptors(["api_public_notices"], [])
    assert len(specs) == 1 and "credential" not in json.dumps(specs)
    params = specs[0]["function"]["parameters"]
    assert params["additionalProperties"] is False and params["required"] == ["category"]
    assert params["properties"]["category"]["enum"] == ["maintenance", "events"]
    args = {"category": "events", "limit": 2, "phrase": "a&b"}
    assert tools.execute(None, "owner", "api_public_notices", args, []) == {"items": [{"title": "维护公告"}]}
    assert installed == [("/v1/notices/events?limit=2&phrase=a%26b", "Bearer test-only-credential")]
    for patch in ({"limit": True}, {"limit": 11}, {"phrase": "https://example.invalid"},
                  {"url": "http://bad"}, {"category": ".."}, {"category": "other"}, {"headers": {}}):
        with pytest.raises(ApiError) as invalid:
            tools.execute(None, "owner", "api_public_notices", args | patch, [])
        assert invalid.value.code == "INVALID_TOOL_ARGUMENTS"
    assert len(installed) == 1


def test_upstream_redirect_size_secrets_and_errors(installed):
    for name in ("redirect", "error", "large", "echo"):
        with pytest.raises(ApiError) as denied:
            tools.execute(None, "owner", "api_" + name, {}, [])
        assert denied.value.status == 502
        assert "private-upstream-message" not in str(denied.value)
        assert "test-only-credential" not in str(denied.value)
    assert [url for url, _ in installed] == ["/v1/redirect", "/v1/error", "/v1/large", "/v1/echo"]


@live
def test_catalog_binding_through_http(installed, drafts):
    client, _ = drafts
    ids = {entry["id"] for entry in data(client.get(PATH + "/tools", headers=headers()))["items"]}
    assert "api_public_notices" in ids
    draft = data(client.post(PATH, json={"name": "公告助手", "kind": "agent", "tool_ids": ["api_public_notices"]},
                             headers=headers()))
    assert data(client.get(PATH + "/" + draft["id"], headers=headers()))["tool_ids"] == ["api_public_notices"]


@pytest.mark.parametrize("change", ["servers", "username", "traversal", "header", "sensitive", "token", "request"])
def test_invalid_operator_configuration(change):
    doc = json.loads(EXAMPLE.read_text())
    item = doc["paths"]["/notices/{category}"]["get"]
    if change == "servers":
        item["servers"] = [{"url": "https://different.invalid"}]
    elif change == "username":
        doc["servers"][0]["url"] = "https://name:credential@example.invalid"
    elif change == "traversal":
        doc["paths"]["/../x"] = doc["paths"].pop("/notices/{category}")
    elif change == "header":
        item["parameters"][1]["in"] = "header"
    elif change == "sensitive":
        item["parameters"][1]["name"] = "callback_url"
    elif change == "token":
        doc["x-icosp-bearer-env"] = "ICOSP_DB_PASSWORD"
    else:
        item["requestBody"] = {}
    with pytest.raises(ValueError):
        provider.operations(doc)


def test_parameter_types_remain_strict_for_enums():
    arguments = provider.model_for("filters", [
        {"name": "count", "in": "query", "schema": {"type": "integer", "enum": [1, 2]}},
        {"name": "active", "in": "query", "schema": {"type": "boolean", "enum": [True]}},
    ], set())
    assert arguments.model_validate({"count": 1, "active": True}).active is True
    for bad in ({"count": True}, {"count": 1.0}, {"active": 1}, {"count": 3}):
        with pytest.raises(ValueError):
            arguments.model_validate(bad)
