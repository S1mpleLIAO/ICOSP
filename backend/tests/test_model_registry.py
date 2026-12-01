"""Model registration, visibility and OpenAI-compatible provider requests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
import psycopg
from psycopg import sql
import pytest
from sqlalchemy import create_engine

from icosp.api import app
from icosp.core.errors import ApiError
from icosp.modules.assets import model_registry as registry, model_router
from icosp.modules.identity.auth import digest


@pytest.fixture
def api(monkeypatch, tmp_path):
    if os.getenv("ICOSP_RUN_LIVE_TESTS") != "1":
        pytest.skip("requires project PostgreSQL")
    schema = "registry_qa_" + uuid4().hex
    options = "-c search_path=" + schema
    engine = create_engine("postgresql+psycopg://", connect_args={"options": options})
    monkeypatch.setattr(model_router, "engine", engine)
    monkeypatch.setattr(registry, "engine", engine)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("ICOSP_MODEL_BASE_URLS", "https://inference.example/v1")
    monkeypatch.delenv("ICOSP_MODEL_PROXY", raising=False)
    (tmp_path / "model-key").write_bytes(Fernet.generate_key())
    (tmp_path / "bgem3.env").write_text("api-key:shared-test\nurl:" + registry.DEFAULT_BASE +
                                         "/embeddings\nmodel:" + registry.DEFAULT_MODEL)
    with psycopg.connect(autocommit=True) as admin:
        assert admin.execute("SELECT current_database(), current_user, inet_server_port()").fetchone() == (
            "icosp", "icosp", 55435)
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "0011_model_endpoints"], check=True,
                           cwd=Path(__file__).resolve().parents[1], env={**os.environ, "PGOPTIONS": options})
            with psycopg.connect(options=options) as db:
                for user in ("author", "reader", "operator"):
                    db.execute("""INSERT INTO platform_user(id,issuer,external_subject,login_name,display_name)
                                  VALUES (%s,'local',%s,%s,%s)""", (user,) * 4)
                    db.execute("INSERT INTO local_credential(user_id,password_hash) VALUES (%s,'unused')", (user,))
                    db.execute("""INSERT INTO login_session(id,user_id,token_digest,issued_rev,expires_at)
                                  VALUES (%s,%s,%s,1, now()+interval '1 hour')""",
                               (user, user, digest("loc_" + user)))
                db.execute("INSERT INTO platform_user_role(user_id,role_id) VALUES ('operator','platform-superadmin')")
            with TestClient(app) as client:
                yield client, options
        finally:
            engine.dispose()
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


PATH = "/api/v1/models"


def headers(user):
    return {"Authorization": "Bearer loc_" + user}


def test_registry_access_and_inference(api, monkeypatch):
    client, options = api
    form = {"kind": "llm", "name": "对话", "base_url": "https://inference.example/v1",
            "scope": "private", "provider_model": "chat-v1", "api_key": "personal-test"}
    auth = headers("author")
    assert client.get(PATH).status_code == 401
    assert client.post(PATH, headers=auth, json={**form, "scope": "shared"}).status_code == 403
    for bad in ("http://localhost:8060", registry.DEFAULT_BASE + "/else", "https://other.example/v1"):
        assert client.post(PATH, headers=auth, json={**form, "base_url": bad}).status_code == 400
    response = client.post(PATH, headers=auth, json=form)
    assert response.status_code == 200
    model = response.json()["data"]
    assert model["scope"] == "private"
    assert "api_key" not in model and "encrypted_key" not in model and "personal-test" not in response.text
    assert client.post(PATH, headers=auth, json=form).status_code == 409
    with psycopg.connect(options=options) as db:
        secret = db.execute("SELECT encrypted_key FROM asset_model WHERE id=%s", (model["id"],)).fetchone()[0]
        assert b"personal-test" not in secret
    assert client.post(PATH, headers=headers("operator"), json={**form, "scope": "shared"}).status_code == 200
    test_path = PATH + "/" + model["id"] + "/test"
    for other in ("reader", "operator"):
        rows = client.get(PATH, headers=headers(other)).json()["data"]["items"]
        assert {row["scope"] for row in rows} == {"shared"}
        assert model["id"] not in {row["id"] for row in rows}
        assert client.post(test_path, headers=headers(other), json={"text": "Hi"}).status_code == 404
    with pytest.raises(ApiError, match="请选择嵌入模型"):
        registry.check_embedding_model("author", model["id"])

    def provider(request):
        body = json.loads(request.content)
        if request.url.host == "inference.example":
            assert request.url.path == "/v1/chat/completions" and body["messages"][0]["content"] == "Hi"
            assert request.headers["authorization"] == "Bearer personal-test" and body["model"] == "chat-v1"
            return httpx.Response(200, json={"choices": [{"message": {"content": "你好"}}]})
        assert request.url.host == "api.siliconflow.cn" and request.url.path == "/v1/embeddings"
        assert request.headers["authorization"] == "Bearer shared-test" and body["model"] == registry.DEFAULT_MODEL
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [float(t), 1.0]}
                                                  for i, t in reversed(list(enumerate(body["input"])))]})

    real_client = httpx.Client
    monkeypatch.setattr(registry.httpx, "Client", lambda **kw: real_client(**kw, transport=httpx.MockTransport(provider)))
    assert client.post(test_path, headers=auth, json={"text": "Hi"}).json()["data"] == {"kind": "llm", "text": "你好"}
    with registry.engine.connect() as conn:
        assert registry.check_embedding_model("reader", registry.DEFAULT_ID, conn=conn)["kind"] == "embedding"
        assert registry.embed("reader", registry.DEFAULT_ID, ["1"], conn=conn) == [[1.0, 1.0]]
    values = [str(i) for i in range(18)]
    assert registry.embed("reader", registry.DEFAULT_ID, values) == [[float(t), 1.0] for t in values]
    assert client.post(PATH + "/" + registry.DEFAULT_ID + "/test", headers=auth, json={"text": "2"}).json()["data"] == {
        "kind": "embedding", "dimension": 2, "preview": [2.0, 1.0]}
    monkeypatch.setenv("ICOSP_MODEL_BASE_URLS", "")
    assert client.post(test_path, headers=auth, json={"text": "Hi"}).status_code == 400


@pytest.mark.parametrize("entries", [
    [{"index": 0, "embedding": [1]}, {"index": 0, "embedding": [1]}],
    [{"index": 0, "embedding": [False]}, {"index": 1, "embedding": [1]}],
    [{"index": 0, "embedding": [float("inf")]}, {"index": 1, "embedding": [1]}],
    [{"index": 0, "embedding": [1, 2]}, {"index": 1, "embedding": [1]}],
    [{"index": 0, "embedding": [1]}],
])
def test_malformed_embeddings(entries, monkeypatch):
    monkeypatch.setattr(registry, "post", lambda *_: {"data": entries})
    with pytest.raises(ApiError, match="格式无效"):
        registry.vectors({"provider_model": "example"}, ["a", "b"])



def test_shared_key_is_bound_to_deployed_model(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    (tmp_path / "bgem3.env").write_text("api-key:example\nurl:" + registry.DEFAULT_BASE +
                                         "/embeddings\nmodel:" + registry.DEFAULT_MODEL)
    model = {"id": registry.DEFAULT_ID, "base_url": registry.DEFAULT_BASE, "kind": "embedding",
             "scope": "shared", "provider_model": registry.DEFAULT_MODEL, "encrypted_key": None}
    assert registry.access_key(model) == "example"
    assert registry.access_key({**model, "id": "private-copy"}) is None
    for changes in ({"base_url": "https://elsewhere.example/v1"}, {"kind": "llm"}, {"scope": "private"},
                    {"provider_model": "different"}):
        with pytest.raises(ApiError) as error:
            registry.access_key({**model, **changes})
        assert error.value.code == "MODEL_CREDENTIAL_UNAVAILABLE"


def test_provider_error_redaction_and_redirect(monkeypatch):
    seen = []
    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://elsewhere.example/v1"},
                              text="sensitive provider error")
    real_client = httpx.Client
    monkeypatch.setattr(registry.httpx, "Client",
                        lambda **kw: real_client(**kw, transport=httpx.MockTransport(handler)))
    monkeypatch.delenv("ICOSP_MODEL_PROXY", raising=False)
    model = {"id": "custom", "base_url": registry.DEFAULT_BASE, "encrypted_key": None, "use_proxy": True}
    with pytest.raises(ApiError) as error:
        registry.post(model, "/embeddings", {"input": ["example"]})
    assert error.value.code == "MODEL_REQUEST_FAILED"
    assert "sensitive" not in error.value.message and seen == [registry.DEFAULT_BASE + "/embeddings"]

def test_admin_adds_local_provider_without_proxy(api, monkeypatch):
    client, options = api
    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert self.path == "/v1/chat/completions" and body["model"] == "local-chat"
            assert self.headers["Authorization"] == "Bearer personal"
            response = json.dumps({"choices": [{"message": {"content": "local " + body["messages"][0]["content"]}}]})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    body = {"base_url": url + "/", "use_proxy": True}
    monkeypatch.setenv("ICOSP_MODEL_PROXY", "http://127.0.0.1:1")
    try:
        path = PATH + "/endpoints"
        assert client.post(path, json=body).status_code == 401
        assert client.post(path, headers=headers("author"), json=body).status_code == 403
        assert client.post(path, headers=headers("operator"), json={"base_url": registry.DEFAULT_BASE}).status_code == 409
        result = client.post(path, headers=headers("operator"), json=body)
        assert result.status_code == 200 and result.json()["data"]["base_url"] == url
        assert client.post(path, headers=headers("operator"), json=body).status_code == 409
        listing = client.get(PATH, headers=headers("reader")).json()["data"]
        assert url in listing["base_urls"] and result.json()["data"] in listing["endpoints"]
        with psycopg.connect(options=options) as db:
            assert db.execute("SELECT added_by FROM asset_model_endpoint WHERE base_url=%s", (url,)).fetchone() == ("operator",)
        form = {"kind": "llm", "name": "Local", "base_url": url, "provider_model": "local-chat", "api_key": "personal"}
        model = client.post(PATH, headers=headers("reader"), json=form).json()["data"]
        invoked = client.post(PATH + "/" + model["id"] + "/test", headers=headers("reader"), json={"text": "hello"})
        assert invoked.json()["data"] == {"kind": "llm", "text": "local hello"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("url", [
    "https://user:pass@models.example/v1", "https://@models.example/v1", "https://models.example/v1?key=bad",
    "https://models.example/v1?", "https://models.example/v1#", "https://models.example/v1#fragment", "file:///tmp",
    "https://bad host/v1", "http://example.org:65536/v1", "http://[::1", "https://user%40example.org/v1",
])
def test_rejects_invalid_endpoint_urls(url):
    with pytest.raises(ApiError) as error:
        registry.normalize_base(url)
    assert error.value.code == "MODEL_ENDPOINT_INVALID"


def test_custom_endpoint_proxy_routing(monkeypatch):
    monkeypatch.setenv("ICOSP_MODEL_PROXY", "http://outbound-proxy.local:8080")
    def resolve(address):
        return subprocess.CompletedProcess([], 0, stdout=address + " STREAM host")
    monkeypatch.setattr(registry.subprocess, "run", lambda *a, **kw: resolve("10.12.1.4"))
    assert registry.model_proxy("https://internal.example.net/v1", True) is None
    for local in ("http://[::1]:8080/v1", "http://127.0.0.1/v1", "http://gpu-01/v1", "http://gpu.local/v1"):
        assert registry.model_proxy(local, True) is None
    monkeypatch.setattr(registry.subprocess, "run", lambda *a, **kw: resolve("1.1.1.1"))
    assert registry.model_proxy("https://provider.example/v1", True) == "http://outbound-proxy.local:8080"
    assert registry.model_proxy("https://provider.example/v1", False) is None
