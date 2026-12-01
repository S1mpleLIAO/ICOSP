"""Private/public MCP lifecycle and actual JSON/SSE exchanges with a local test server."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
import ssl
from threading import Thread

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import mcp_router, mcp_transport, router, tools
from test_agent_apps import PATH as APPS, data, drafts, headers, migrate
from test_knowledge import live


PATH = "/api/v1/mcp-connections"
TOKEN = "test-only-bearer"
API_KEY = "test-only-custom-key"
QUERY = "test-only-query-secret"


@pytest.fixture
def server():
    state = {"requests": [], "names": ["lookup", "summarize"], "mode": "normal"}

    class MCP(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, code=200, body=b"", content_type="application/json", **extra):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_DELETE(self):
            state["requests"].append(("DELETE", self.path))
            self.respond(204)

        def do_POST(self):
            packet = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = packet["method"]
            state["requests"].append((method, self.path))
            if state["mode"] == "redirect":
                return self.respond(307, **{"Location": "/other"})
            if (self.headers.get("Authorization") != "Bearer " + TOKEN or self.headers.get("X-API-Key") != API_KEY
                    or self.path != "/mcp?key=" + QUERY):
                return self.respond(401, b"private error details")
            if method == "initialize":
                result = {"capabilities": {"tools": {}}, "protocolVersion": "2025-06-18", "serverInfo": {"name":"qa","version":"1"}}
                return self.respond(body=json.dumps({"jsonrpc":"2.0","id":packet["id"],"result":result}).encode(),
                                    **{"Mcp-Session-Id":"qa-session-secret"})
            if self.headers.get("Mcp-Session-Id") != "qa-session-secret" or self.headers.get("MCP-Protocol-Version") != "2025-06-18":
                return self.respond(400)
            if method == "notifications/initialized":
                return self.respond(202)
            if method == "tools/list":
                index = 1 if packet.get("params", {}).get("cursor") else 0
                tool = {"name": state["names"][index], "description": "Fixture operation", "inputSchema": {
                    "type":"object","properties":{"query":{"type":"string"}},"required":["query"],
                }}
                result = {"tools":[tool]}
                if index == 0 and len(state["names"]) > 1:
                    result["nextCursor"] = "page-2"
            else:
                assert method == "tools/call"
                if state["mode"] == "echo":
                    value = state.get("echo", "your key was " + QUERY)
                else:
                    value = packet["params"]["name"] + ":" + packet["params"]["arguments"]["query"]
                result = {"content":[{"type":"text","text":value}], "structuredContent":{"answer":value}}
            message = {"jsonrpc":"2.0","id":packet["id"],"result":result}
            sse = (': keepalive\r\n\r\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\r\n\r\n'
                   + "event: message\r\ndata: " + json.dumps(message) + "\r\n\r\n").encode()
            self.respond(body=sse, content_type="text/event-stream; charset=utf-8")

    with ThreadingHTTPServer(("127.0.0.1", 0), MCP) as web:
        thread = Thread(target=web.serve_forever, daemon=True)
        thread.start()
        try:
            yield web, state
        finally:
            web.shutdown()
            thread.join()


@pytest.fixture
def managed(drafts, server, monkeypatch, tmp_path):
    client, options = drafts
    web, state = server
    monkeypatch.setattr(mcp_router, "engine", router.engine)
    address = f"http://127.0.0.1:{web.server_port}/mcp"
    (tmp_path / "model-key").write_bytes(Fernet.generate_key())
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    # Exercise the same trusted endpoint registry administrators configure via the model management API.
    with router.engine.begin() as conn:
        conn.execute(text("INSERT INTO asset_model_endpoint(base_url) VALUES(:url)"), {"url": address})
    form = {"scope":"personal","name":"手册检索","url":address + "?key=" + QUERY,"bearer_token":TOKEN,
            "headers":{"X-API-Key":API_KEY},"timeout_seconds":8}
    return client, options, state, form


def create(client, form, user="author"):
    return data(client.post(PATH, headers=headers(user), json=form))


@live
def test_mcp_exchanges_bindings_privacy_and_refresh(managed):
    client, options, state, form = managed
    assert client.get(PATH).status_code == 401
    assert client.post(PATH, headers=headers(), json=form | {"scope":"shared"}).status_code == 403
    private = create(client, form)
    key = private["id"]
    path = PATH + "/" + key
    assert private["endpoint_hint"] == form["url"].split("/mcp")[0]
    assert private["has_bearer"] and private["has_headers"] and private["can_manage"]
    assert [op["name"] for op in private["tools"]] == ["lookup","summarize"]
    assert [method for method, _ in state["requests"][:5]] == [
        "initialize","notifications/initialized","tools/list","tools/list","DELETE"]
    public_view = json.dumps(private)
    assert not any(secret in public_view for secret in (TOKEN, API_KEY, QUERY, "X-API-Key", "/mcp?"))
    with router.engine.connect() as conn:
        row = conn.execute(text("SELECT row_to_json(c)::text FROM agent_mcp_connection c WHERE id=:id"),
                           {"id": key}).scalar_one()
        assert not any(secret in row for secret in (TOKEN, API_KEY, QUERY))
    for user in ("reader","operator"):
        assert not data(client.get(PATH, headers=headers(user)))["items"]
        assert client.post(path + "/test", headers=headers(user), json={}).status_code == 404
    test = data(client.post(path + "/test", headers=headers(), json={}))
    assert test == {"ok":True,"tool_count":2,"protocol_version":"2025-06-18"}
    tool_id = private["tools"][0]["id"]
    draft = data(client.post(APPS,headers=headers(),json={"kind":"agent","name":"MCP 测试","tool_ids":[tool_id]}))
    assert client.post(APPS,headers=headers("reader"),json={"kind":"agent","name":"跨账号","tool_ids":[tool_id]}).status_code == 400
    with router.engine.connect() as conn:
        fn = tools.descriptors([tool_id], [], conn, "author")[0]["function"]
        assert fn["name"] == tool_id and fn["parameters"]["required"] == ["query"]
        assert tools.descriptors([tool_id], [], conn, "reader") == []
        assert tools.execute(conn, "author", tool_id, {"query":"GPU"}, [])["structuredContent"] == {"answer":"lookup:GPU"}
    test_path = path + "/tools/" + tool_id + "/test"
    assert data(client.post(test_path,headers=headers(),json={"arguments":{"query":"X"}}))["result"]["content"][0]["text"] == "lookup:X"
    state["mode"] = "echo"
    echoed = client.post(test_path,headers=headers(),json={"arguments":{"query":"X"}})
    assert echoed.status_code == 502 and QUERY not in echoed.text
    for echo in ("/mcp/reference", "mcp/resources/next", form["url"].split("?")[0] + "/info"):
        state["echo"] = echo
        echoed = client.post(test_path, headers=headers(), json={"arguments": {"query": "X"}})
        assert echoed.status_code == 502 and echo not in echoed.text
    state["mode"] = "normal"
    stable = data(client.post(path + "/refresh",headers=headers(),json={"revision":1}))
    assert [t["id"] for t in stable["tools"]] == [t["id"] for t in private["tools"]]
    assert client.post(path+"/refresh",headers=headers(),json={"revision":1}).status_code == 409
    assert client.patch(path,headers=headers(),json={"revision":2,"url":form["url"]+"&changed=yes"}).status_code == 400
    state["names"] = ["summarize"]
    updated = data(client.patch(path,headers=headers(),json={"revision":2,"name":"新名称"}))
    assert updated["name"] == "新名称" and updated["tools"][0]["id"] == stable["tools"][1]["id"]
    assert data(client.get(APPS + "/" + draft["id"],headers=headers()))["tool_ids"] == []
    guarded = migrate(options, "downgrade", "0016_configured_agent_tools")
    assert guarded.returncode != 0 and "Archive MCP connections" in guarded.stderr
    data(client.delete(path,headers=headers(),params={"revision":3}))
    assert not data(client.get(PATH,headers=headers()))["items"]


@live
def test_shared_connection_and_no_redirect(managed):
    client, _, state, form = managed
    shared = create(client, form | {"scope":"shared"}, "operator")
    key, op = shared["id"], shared["tools"][0]["id"]
    path = PATH + "/" + key
    assert data(client.get(PATH,headers=headers()))["items"][0]["can_manage"] is False
    assert client.post(path+"/refresh",headers=headers(),json={"revision":1}).status_code == 403
    assert data(client.post(path+"/tools/"+op+"/test",headers=headers(),json={"arguments":{"query":"A"}}))["result"]["content"]
    state.update(mode="echo", echo="/mcp/resources/next")
    refused = client.post(path + "/tools/" + op + "/test", headers=headers(), json={"arguments": {"query": "A"}})
    assert refused.status_code == 502 and state["echo"] not in refused.text
    assert client.post(PATH, headers=headers("operator"), json=form | {"scope": "shared", "name": TOKEN}).status_code == 400
    state["mode"] = "redirect"
    resp = client.post(path+"/refresh",headers=headers("operator"),json={"revision":1})
    assert resp.status_code == 502
    assert all(not url.startswith("/other") for _, url in state["requests"])
    stored = data(client.get(PATH,headers=headers()))["items"][0]
    assert stored["revision"] == 1 and len(stored["tools"]) == 2
    assert client.delete(path,headers=headers(),params={"revision":1}).status_code == 403
    data(client.delete(path,headers=headers("operator"),params={"revision":1}))


@pytest.mark.parametrize("header", ["Host","Content-Length","Mcp-Session-Id","Proxy-Authorization","X-Forwarded-For"])
def test_reserved_headers(header):
    with pytest.raises(ApiError):
        mcp_transport.config_headers("", {header:"test"})


@live
def test_dns_pin_and_unapproved_destinations(managed, monkeypatch):
    _, _, _, form = managed
    monkeypatch.delenv("ICOSP_MCP_TRUSTED_ENDPOINTS", raising=False)
    with router.engine.connect() as conn:
        for url in (form["url"].replace("/mcp?","/other?"),"http://example.invalid/mcp","https://169.254.169.254/mcp"):
            with pytest.raises(ApiError):
                mcp_transport.destination(conn, url, 3)
        monkeypatch.setattr(mcp_transport, "resolve", lambda *_: [ip_address("1.1.1.1"),ip_address("127.0.0.1")])
        with pytest.raises(ApiError) as reserved:
            mcp_transport.destination(conn, "https://remote.example/mcp", 3)
        assert reserved.value.code == "MCP_ENDPOINT_UNTRUSTED"
        monkeypatch.setattr(mcp_transport, "resolve", lambda *_: [ip_address("1.1.1.1")])
        target = mcp_transport.destination(conn, "https://remote.example/mcp?key=redacted", 3)
        assert target[1] == "remote.example" and target[5] == ["1.1.1.1"]


@live
def test_public_https_through_proxy_pins_ip_and_verifies_tls_name(managed, server, monkeypatch, tmp_path):
    """The proxy receives a numeric CONNECT while the HTTPS peer authenticates with its DNS name."""
    import select
    import socket

    client, _, _, form = managed
    web, _ = server
    hostname = "mcp-provider.example"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=1)).add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(key, hashes.SHA256()))
    pem, private = tmp_path / "qa-ca.pem", tmp_path / "qa-key.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(pem, private)
    https = ThreadingHTTPServer(("127.0.0.1", 0), web.RequestHandlerClass)
    https.socket = tls.wrap_socket(https.socket, server_side=True)
    addresses = []

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_CONNECT(self):
            addresses.append(self.path)
            with socket.create_connection(https.server_address) as upstream:
                self.send_response(200)
                self.end_headers()
                peers = {self.connection:upstream, upstream:self.connection}
                while readable := select.select(list(peers), [], [], 4)[0]:
                    for channel in readable:
                        buf = channel.recv(8192)
                        if not buf:
                            return
                        peers[channel].sendall(buf)

    monkeypatch.setattr(mcp_transport, "resolve", lambda *_: [ip_address("1.1.1.1")])
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    with https, ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as proxy:
        workers = [Thread(target=s.serve_forever, daemon=True) for s in (https, proxy)]
        for worker in workers:
            worker.start()
        try:
            monkeypatch.setenv("ICOSP_MODEL_PROXY", "http://127.0.0.1:" + str(proxy.server_port))
            url = "https://" + hostname + "/mcp?key=" + QUERY
            created = create(client, form | {"url":url})
            assert len(created["tools"]) == 2 and set(addresses) == {"1.1.1.1:443"}
            wrong_cert = client.post(PATH, headers=headers(), json=form | {"url":url.replace(hostname,"wrong.example")})
            assert wrong_cert.status_code == 502
        finally:
            for s in (https, proxy):
                s.shutdown()
            for worker in workers:
                worker.join()


def test_event_line_boundaries_and_common_short_header_values():
    parts = [b"data: a\r", b"\n\r", b"\ndata: b\r\rdata: c\n", b"\n"]
    assert list(mcp_transport.event_lines(parts)) == [b"data: a", b"", b"data: b", b"", b"data: c", b""]
    protected = mcp_transport.ResponsePrivacy("https://example.test/mcp", {"X-API-Version": "1"}, "x")
    assert not protected.contains({"tool":"example-v1"})
    assert protected.contains({"text":"error with Bearer x"})


def test_approved_https_requires_a_locally_vetted_proxy_target(monkeypatch):
    url = "https://fixture.invalid/private-fixture"
    monkeypatch.setenv("ICOSP_MODEL_PROXY", "http://proxy.invalid:8080")
    monkeypatch.setattr(mcp_transport, "resolve", lambda *_: [])
    with pytest.raises(ApiError) as error:
        mcp_transport.destination(None, url, 3, trusted={url: True})
    assert error.value.code == "MCP_UNAVAILABLE"


def test_protected_endpoint_paths_and_encoded_credentials():
    config = {"url": "https://services.example.test/tenant/fixture-session-identifier/mcp?token=a%2Fb",
              "headers": {"Authorization": "Bearer fixture-auth-token"}}
    protected = mcp_transport.ResponsePrivacy(config["url"], config["headers"])
    for value in ("/tenant/fixture-session-identifier/mcp", "tenant/fixture-session-identifier/mcp/ref",
                  "fixture-session-identifier", "result for a%2fb", "Bearer fixture-auth-token"):
        assert protected.contains({"nested": [{value: "item"}]})
    for value in ("https://services.example.test", "/public/items", "/tenant/help", "mcp", "normal"):
        assert not protected.contains({"result": value})


def test_relative_link_with_partial_service_path():
    privacy = mcp_transport.ResponsePrivacy("https://origin.test/group/channel/service", {})
    assert privacy.contains({"next": "./channel/service/next"})
    assert not privacy.contains({"next": "./channel/help", "service": "display label"})
    assert mcp_transport.ResponsePrivacy("https://origin.test", {}, "123456").contains({"echo": 123456})
