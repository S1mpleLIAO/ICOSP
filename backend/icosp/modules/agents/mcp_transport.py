"""Bounded MCP Streamable HTTP client. TCP and CONNECT use the vetted IP, TLS uses the origin name."""
import base64
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
import json
import os
import re
import ssl
import subprocess
from socket import SHUT_RDWR
from threading import Timer
from time import monotonic
from urllib.parse import parse_qsl, quote, unquote, urlsplit
from uuid import uuid4

from icosp.core.errors import ApiError
from icosp.modules.assets import model_registry


VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_BODY = 1024 * 1024
MAX_CALL_RESULT = 128 * 1024
RESERVED = {"host", "connection", "keep-alive", "transfer-encoding", "content-length", "upgrade", "te",
            "trailer", "accept", "content-type", "accept-encoding", "expect", "forwarded", "origin",
            "x-original-url", "x-rewrite-url", "x-http-method-override", "x-real-ip"}


def invalid(message="MCP 服务返回的数据格式无效"):
    return ApiError(502, "MCP_PROTOCOL_INVALID", message)


def unavailable():
    return ApiError(502, "MCP_UNAVAILABLE", "无法连接 MCP 服务，请检查地址、凭据及网络配置")


def parse_url(raw):
    try:
        parsed = urlsplit(raw)
        port = parsed.port
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or port == 0 or parsed.fragment or "#" in raw or "\\" in raw
                or "%" in parsed.netloc or any(ord(c) <= 32 or ord(c) == 127 for c in raw)):
            raise ValueError
        host = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        if not re.fullmatch(r"[a-z0-9.:-]+", host):
            raise ValueError
        authority = "[" + host + "]" if ":" in host else host
        if port and port != (443 if parsed.scheme == "https" else 80):
            authority += ":" + str(port)
        path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
        query = quote(parsed.query, safe="/?%:@!$&'()*+,;=-._~")
        return parsed.scheme, host, port or (443 if parsed.scheme == "https" else 80), authority, path, query
    except (ValueError, UnicodeError):
        raise ApiError(400, "MCP_URL_INVALID", "请输入完整有效的 HTTP(S) 端点地址", "url") from None


def origin(raw):
    scheme, _, _, authority, _, _ = parse_url(raw)
    return scheme + "://" + authority


def config_headers(token, headers):
    invalid_header = ApiError(400, "MCP_HEADERS_INVALID", "请检查请求头名称、取值和身份验证配置", "headers")
    if token and (len(token) > 8192 or not all(33 <= ord(c) <= 126 for c in token)):
        raise invalid_header
    if len(headers) > 24:
        raise invalid_header
    result = {}
    for key, value in headers.items():
        name = key.lower()
        if (not re.fullmatch(r"[a-zA-Z0-9-]{1,80}", key) or name in RESERVED or name in result
                or name.startswith(("proxy-", "mcp-", "x-forwarded-", "sec-")) or not value.strip()
                or len(value) > 8192 or any(not 32 <= ord(c) <= 126 for c in value)):
            raise invalid_header
        result[name] = value
    if token:
        if "authorization" in result:
            raise invalid_header
        result["authorization"] = "Bearer " + token
    return result


def resolve(host, timeout):
    try:
        return [ip_address(host)]
    except ValueError:
        pass
    try:
        lookup = subprocess.run(["/usr/bin/getent", "--", "ahosts", host], capture_output=True,
                                text=True, timeout=max(.1, min(timeout, 5)))
        return list(dict.fromkeys(ip_address(line.split()[0]) for line in lookup.stdout.splitlines() if line.strip()))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def destination(conn, raw, timeout, *, trusted=None):
    scheme, host, port, authority, path, query = parse_url(raw)
    route = scheme + "://" + authority + path
    endpoint = route.rstrip("/")
    if trusted is None:
        trusted = {row["base_url"].rstrip("/"): row["use_proxy"] for row in model_registry.endpoints(conn)}
        for item in os.getenv("ICOSP_MCP_TRUSTED_ENDPOINTS", "").split(","):
            if item.strip():
                trusted.setdefault(item.strip().rstrip("/"), True)
    approved = endpoint in trusted
    addresses = resolve(host, timeout)
    if any(ip.is_link_local or ip.is_multicast or ip.is_unspecified for ip in addresses):
        raise ApiError(403, "MCP_ENDPOINT_DENIED", "该网络地址不可用于 MCP")
    internal = any(not ip.is_global or ip.is_reserved for ip in addresses)
    if (internal or scheme != "https") and not approved:
        raise ApiError(403, "MCP_ENDPOINT_UNTRUSTED", "内网或 HTTP 端点需要管理员批准该服务地址", "url")
    use_proxy = scheme == "https" and not internal and trusted.get(endpoint, True)
    proxy = os.getenv("ICOSP_MODEL_PROXY") if use_proxy else None
    if not addresses:
        raise unavailable()
    return scheme, host, port, authority, path + ("?" + query if query else ""), [str(ip) for ip in addresses], proxy


class ResponsePrivacy:
    """Match configured secrets and endpoint paths in decoded JSON keys and values."""

    def __init__(self, url, headers, token=""):
        parsed = urlsplit(url)
        self.values = {value for value in (token, *headers.values(), parsed.query) if value}
        if token:
            self.values.add("Bearer " + token)
        for value in headers.values():
            if " " in value:
                self.values.add(value.split(" ", 1)[1].strip())
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            secret = value or key
            if len(secret) >= 4 or re.search(r"key|token|auth|secret|password|credential|signature", key, re.I):
                self.values.add(secret)
        self.values.discard("")

        path = unquote(parsed.path).strip("/")
        self.route = None
        if path:
            parts = path.split("/")
            if len(parts) == 1:
                # Route markers distinguish a relative link from a common label such as "mcp".
                escaped = re.escape(path)
                pattern = r"/" + escaped + r"(?![\w.~-])|(?<![\w.~-])" + escaped + r"(?=[/?#])"
            else:
                # Adjacent segments identify a partial relative link when its first segment is omitted.
                pairs = [a + "/" + b for a, b in zip(parts, parts[1:]) if a and b]
                escaped = "|".join(re.escape(route) for route in pairs or [path])
                pattern = r"(?<![\w.~-])(?:" + escaped + r")(?![\w.~-])"
            self.route = re.compile(pattern)
            # Also protect a capability-sized segment when echoed separately.
            self.values.update(part for part in parts if len(part) >= 12)

    def contains(self, obj):
        if isinstance(obj, dict):
            return any(self.contains(k) or self.contains(v) for k, v in obj.items())
        if isinstance(obj, list):
            return any(self.contains(v) for v in obj)
        if type(obj) in (int, float):
            return str(obj) in self.values
        if not isinstance(obj, str):
            return False
        candidates = (obj, unquote(obj)) if "%" in obj else (obj,)
        for value in candidates:
            if self.route and self.route.search(value):
                return True
            for secret in self.values:
                if len(secret) >= 4:
                    if secret in value:
                        return True
                elif re.search(r"(?<!\w)" + re.escape(secret) + r"(?!\w)", value):
                    return True
        return False


def safe_json(data):
    try:
        value = json.loads(data.decode("utf-8"))
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return value
    except (ValueError, RecursionError):
        raise invalid() from None


def remaining(deadline):
    timeout = deadline - monotonic()
    if timeout <= 0:
        raise unavailable()
    return timeout


def open_socket(target, deadline):
    scheme, host, port, _, _, addresses, proxy = target
    for address in addresses:
        connection = None
        try:
            if proxy:
                upstream = urlsplit(proxy)
                if upstream.scheme != "http" or not upstream.hostname:
                    raise unavailable()
                connection = HTTPConnection(upstream.hostname, upstream.port or 80, timeout=remaining(deadline))
                headers = {}
                if upstream.username is not None:
                    creds = unquote(upstream.username) + ":" + unquote(upstream.password or "")
                    headers["Proxy-Authorization"] = "Basic " + base64.b64encode(creds.encode()).decode()
                connection.set_tunnel("[" + address + "]" if ":" in address else address, port, headers=headers)
            else:
                connection = HTTPConnection(address, port, timeout=remaining(deadline))
            connection.connect()
            if scheme == "https":
                connection.sock.settimeout(remaining(deadline))
                connection.sock = ssl.create_default_context().wrap_socket(connection.sock, server_hostname=host)
            return connection
        except (OSError, HTTPException, ValueError):
            if connection:
                connection.close()
    raise unavailable()


@contextmanager
def timed_connection(target, deadline):
    connection = open_socket(target, deadline)
    sock = connection.sock

    def interrupt():
        try:
            sock.shutdown(SHUT_RDWR)
        except OSError:
            pass

    timer = Timer(max(0, deadline - monotonic()), interrupt)
    timer.daemon = True
    timer.start()
    try:
        sock.settimeout(remaining(deadline))
        yield connection, sock
    finally:
        timer.cancel()
        connection.close()


def chunks(response, sock, deadline, limit):
    size = 0
    while not response.isclosed():
        sock.settimeout(remaining(deadline))
        chunk = response.read1(65536)
        if not chunk:
            return
        size += len(chunk)
        if size > limit:
            raise ApiError(502, "MCP_RESULT_TOO_LARGE", "MCP 服务响应过大")
        yield chunk


def reply(message, request_id):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise invalid()
    if message.get("id") != request_id:
        return None
    if "error" in message:
        raise ApiError(502, "MCP_REMOTE_ERROR", "MCP 服务拒绝了本次协议请求")
    if not isinstance(message.get("result"), dict):
        raise invalid()
    return message["result"]


def event_lines(chunks):
    remainder = b""
    pending_cr = b""
    for chunk in chunks:
        chunk = pending_cr + chunk
        pending_cr = b"\r" if chunk.endswith(b"\r") else b""
        if pending_cr:
            chunk = chunk[:-1]
        lines = (remainder + chunk.replace(b"\r\n", b"\n").replace(b"\r", b"\n")).split(b"\n")
        remainder = lines.pop()
        yield from lines
    if pending_cr:
        yield remainder


def read_result(response, sock, deadline, request_id, limit):
    mime = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise invalid()
    data = chunks(response, sock, deadline, limit)
    if mime == "application/json" or mime.endswith("+json"):
        result = reply(safe_json(b"".join(data)), request_id)
        if result is not None:
            return result
    if mime == "text/event-stream":
        event = []
        for line in event_lines(data):
            if line.startswith(b"data:"):
                event.append(line[5:].removeprefix(b" "))
            elif not line and event:
                payload = b"\n".join(event)
                event.clear()
                if payload.strip():
                    result = reply(safe_json(payload), request_id)
                    if result is not None:
                        return result
    raise invalid()


def check_arguments(schema, arguments):
    error = ApiError(400, "INVALID_TOOL_ARGUMENTS", "请按工具参数说明填写有效 JSON 对象")
    if not isinstance(arguments, dict):
        raise error
    try:
        size = len(json.dumps(arguments, allow_nan=False, ensure_ascii=False).encode("utf-8"))
    except (ValueError, RecursionError):
        raise error from None
    if size > MAX_CALL_RESULT:
        raise error
    required = schema.get("required", [])
    if not all(key in arguments for key in required):
        raise error
    # The remote service applies its complete schema, including compositions and locally referenced types.
    if schema.get("additionalProperties") is False and not schema.get("patternProperties"):
        if arguments.keys() - schema.get("properties", {}).keys():
            raise error


class Client:
    def __init__(self, conn, config, timeout):
        self.deadline = monotonic() + timeout
        self.target = destination(conn, config["url"], timeout)
        self.headers = config_headers(config.get("bearer_token", ""), config.get("headers", {}))
        self.privacy = ResponsePrivacy(config["url"], self.headers, config.get("bearer_token", ""))
        self.version = ""
        self.session = ""

    def send(self, method, params=None, *, notify=False, close=False):
        header = {**self.headers, "Host": self.target[3], "Accept": "application/json, text/event-stream",
                  "Accept-Encoding": "identity", "Content-Type": "application/json"}
        if self.session:
            header["Mcp-Session-Id"] = self.session
        if self.version:
            header["MCP-Protocol-Version"] = self.version
        request_id = uuid4().hex
        packet = {"jsonrpc": "2.0", "method": method}
        if not notify:
            packet["id"] = request_id
        if params is not None:
            packet["params"] = params
        try:
            with timed_connection(self.target, self.deadline) as (connection, sock):
                body = None if close else json.dumps(packet, ensure_ascii=False, allow_nan=False).encode("utf-8")
                connection.request("DELETE" if close else "POST", self.target[4], body, header)
                response = connection.getresponse()
                try:
                    if close:
                        return
                    if response.status in (401, 403):
                        raise ApiError(502, "MCP_AUTH_FAILED", "MCP 服务拒绝了提供的身份凭据")
                    if response.status == 429:
                        raise ApiError(429, "MCP_RATE_LIMITED", "MCP 服务请求过于频繁，请稍后重试")
                    if 300 <= response.status < 400:
                        raise ApiError(502, "MCP_REDIRECT_DENIED", "请直接填写最终 MCP 端点地址")
                    if not 200 <= response.status < 300:
                        raise unavailable()
                    if notify:
                        return
                    if method == "initialize":
                        session = response.getheader("Mcp-Session-Id", "")
                        if len(session) > 1024 or any(not 33 <= ord(ch) <= 126 for ch in session):
                            raise invalid()
                        self.session = session
                        if session:
                            self.privacy.values.add(session)
                    limit = MAX_CALL_RESULT if method == "tools/call" else MAX_BODY
                    return read_result(response, sock, self.deadline, request_id, limit)
                finally:
                    response.close()
        except (OSError, HTTPException, ValueError, RecursionError):
            raise unavailable() from None

    def initialize(self):
        info = self.send("initialize", {"protocolVersion": VERSIONS[0], "capabilities": {},
                                        "clientInfo": {"name": "ICOSP", "version": "1.0"}})
        if info.get("protocolVersion") not in VERSIONS or not isinstance(info.get("capabilities"), dict):
            raise invalid("MCP 协议版本不兼容")
        if not isinstance(info["capabilities"].get("tools"), dict):
            raise invalid("该 MCP 服务未提供工具能力")
        self.version = info["protocolVersion"]
        self.send("notifications/initialized", notify=True)

    def discover(self, connection_id):
        result, seen, cursors = [], set(), set()
        directory_size = 0
        cursor = None
        while True:
            page = self.send("tools/list", {"cursor": cursor} if cursor else {})
            if not isinstance(page.get("tools"), list):
                raise invalid()
            for tool in page["tools"]:
                if not isinstance(tool, dict):
                    raise invalid()
                name = tool.get("name")
                schema = tool.get("inputSchema")
                description = tool.get("description", "")
                if (not isinstance(name, str) or not 1 <= len(name) <= 128 or name in seen
                        or not isinstance(schema, dict) or schema.get("type") != "object"
                        or not isinstance(schema.get("properties", {}), dict) or not isinstance(schema.get("required", []), list)
                        or not all(isinstance(key, str) for key in schema.get("required", []))
                        or not isinstance(description, str) or len(description) > 16000):
                    raise invalid()
                digest = sha256(name.encode()).hexdigest()[:16]
                item = {"id": "mcp_" + connection_id + "_" + digest, "name": name,
                        "description": description, "input_schema": schema}
                serialized = json.dumps(item, ensure_ascii=False)
                item_size = len(serialized.encode("utf-8"))
                directory_size += item_size
                if (self.privacy.contains([name, description, schema]) or item_size > 65536 or directory_size > 2 * MAX_BODY
                        or chr(92) + "u0000" in serialized or any(ord(ch) < 32 for ch in name)):
                    raise invalid()
                result.append(item)
                seen.add(name)
            cursor = page.get("nextCursor")
            if len(result) > 512 or len(cursors) > 63:
                raise invalid("MCP 工具目录超过支持的容量")
            if cursor is None:
                return result
            if not isinstance(cursor, str) or not cursor or len(cursor) > 4096 or cursor in cursors:
                raise invalid()
            cursors.add(cursor)

    def call(self, tool, arguments):
        check_arguments(tool["input_schema"], arguments)
        result = self.send("tools/call", {"name": tool["name"], "arguments": arguments})
        if result.get("isError"):
            raise ApiError(502, "MCP_TOOL_ERROR", "MCP 工具报告执行失败")
        visible = {key: result[key] for key in ("content", "structuredContent", "isError") if key in result}
        if not isinstance(visible.get("content"), list) or self.privacy.contains(visible):
            raise invalid()
        return visible


@contextmanager
def connected(conn, config, timeout):
    client = Client(conn, config, timeout)
    try:
        client.initialize()
        yield client
    finally:
        if client.session and monotonic() < client.deadline:
            try:
                client.deadline = min(client.deadline, monotonic() + 1)
                client.send("", close=True)
            except ApiError:
                pass
