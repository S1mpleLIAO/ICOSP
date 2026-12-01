"""Operator-installed, explicitly public GET operations from local OpenAPI documents."""
import json
import logging
import math
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path
from time import monotonic
from typing import Annotated
from urllib.parse import quote, urlsplit

import httpx
from pydantic import AfterValidator, Field, create_model

from icosp.core.errors import ApiError
from icosp.modules.identity.schemas import Input


LOG = logging.getLogger(__name__)
DIRECTORY = Path("/run/icosp-agent-tools")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}")
PLACEHOLDER = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")
SENSITIVE = re.compile(r"url|uri|header|token|password|secret|credential|authorization|cookie|api_?key|callback|redirect|endpoint", re.I)
TYPES = {"string": str, "integer": int, "number": float, "boolean": bool}
MAX_RESPONSE = 16_384


def need(condition):
    if not condition:
        raise ValueError("Invalid OpenAPI tool definition")


def loopback(hostname):
    if hostname == "localhost":
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


def service_url(raw):
    url = urlsplit(raw)
    need(url.scheme in {"http", "https"} and url.hostname and url.username is None
         and url.password is None and not url.query and not url.fragment and "\\" not in raw
         and not any(ch.isspace() or ord(ch) < 32 for ch in raw))
    _ = url.port  # Verify that an explicit port is valid.
    need(all(re.fullmatch(r"[A-Za-z0-9._~-]*", segment) and segment not in {".", ".."}
             for segment in url.path.split("/")))
    return raw.rstrip("/")


@dataclass(frozen=True)
class Operation:
    id: str
    name: str
    group: str
    description: str
    arguments: type[Input]
    base_url: str
    path: str
    path_params: frozenset[str]
    token_env: str | None

    def target(self, values):
        path = self.path
        query = {}
        for name, value in values.items():
            if isinstance(value, str) and ("://" in value or value.startswith("//") or
                                          any(ord(ch) < 32 for ch in value)):
                raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "参数须为普通文本")
            if name in self.path_params:
                segment = str(value).lower() if isinstance(value, bool) else str(value)
                if not re.fullmatch(r"[\w.~-]+", segment) or segment in {".", ".."}:
                    raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "路径参数须为单个标识")
                path = path.replace("{" + name + "}", quote(segment, safe=""))
            else:
                query[name] = value

        return path, query

    def run(self, conn, owner, args, bases):
        path, query = self.target(args.model_dump(exclude_unset=True))
        error = ApiError(502, "AGENT_TOOL_UNAVAILABLE", "查询服务暂时不可用")
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        token = None
        if self.token_env:
            token = os.getenv(self.token_env)
            if not token or not all(33 <= ord(c) <= 126 for c in token):
                raise error
            headers["Authorization"] = "Bearer " + token
        try:
            deadline = monotonic() + 10
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
                with client.stream("GET", self.base_url + path, params=query, headers=headers) as response:
                    content_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                    if (not response.is_success or response.headers.get("Content-Encoding", "identity") != "identity"
                            or not (content_type == "application/json" or content_type.endswith("+json"))):
                        raise error
                    body = bytearray()
                    for chunk in response.iter_raw():
                        if monotonic() > deadline:
                            raise error
                        if len(body) + len(chunk) > MAX_RESPONSE:
                            raise ApiError(502, "AGENT_TOOL_OUTPUT_TOO_LARGE", "查询结果过大，请缩小查询范围")
                        body.extend(chunk)
            result = json.loads(body.decode("utf-8"))
            serialized = json.dumps(result, ensure_ascii=False, allow_nan=False)
            serialized.encode("utf-8")  # Reject unpaired surrogates before forwarding model context.
            if token and json.dumps(token, ensure_ascii=False)[1:-1] in serialized:
                raise error
            return result
        except (httpx.HTTPError, ValueError, RecursionError):
            raise error from None


def enum_validator(choices):
    def allowed(value):
        if value not in choices:
            raise ValueError("Value is outside the parameter enum")
        return value
    return AfterValidator(allowed)


def parameter_field(parameter, required):
    schema = parameter["schema"]
    kind = schema["type"]
    need(kind in TYPES)
    annotation = TYPES[kind]
    options = {"description": parameter.get("description", schema.get("description", ""))}
    constraints = {}
    if kind == "string":
        constraints = {"minLength": "min_length", "maxLength": "max_length"}
    elif kind in {"integer", "number"}:
        constraints = {"minimum": "ge", "maximum": "le"}
    need(set(schema) <= {"type", "description", "enum", *constraints})
    for key, option in constraints.items():
        if key in schema:
            bound = schema[key]
            need(type(bound) in (int, float) and math.isfinite(bound))
            if kind == "string":
                need(type(bound) is int and bound >= 0)
            options[option] = bound
    if kind == "string":
        options["max_length"] = min(options.get("max_length", 1024), 1024)
    if kind == "number":
        options["allow_inf_nan"] = False
    if "enum" in schema:
        choices = schema["enum"]
        need(isinstance(choices, list) and 1 <= len(choices) <= 100)
        valid_types = (int, float) if kind == "number" else (annotation,)
        need(all(type(value) in valid_types for value in choices))
        if kind == "number":
            need(all(math.isfinite(value) for value in choices))
        annotation = Annotated[annotation, enum_validator(choices)]
        options["json_schema_extra"] = {"enum": choices}
    return annotation, Field(... if required else None, **options)


def model_for(operation_id, parameters, path_params):
    fields = {}
    declared_path = set()
    for parameter in parameters:
        name = parameter["name"]
        location = parameter["in"]
        need(location in {"path", "query"} and NAME.fullmatch(name) and not hasattr(Input, name)
             and not SENSITIVE.search(name) and name not in fields)
        required = parameter.get("required", False)
        need(isinstance(required, bool) and (location != "path" or required))
        if location == "path":
            declared_path.add(name)
        fields[name] = parameter_field(parameter, required)
    need(declared_path == path_params)
    return create_model(operation_id + "Input", __base__=Input, **fields)


def operations(document):
    need(re.fullmatch(r"3\.[01]\.\d+", document["openapi"]) and len(document["servers"]) == 1)
    base = service_url(document["servers"][0]["url"])
    group = document["info"]["title"]
    need(isinstance(group, str) and 0 < len(group) <= 80)
    token_env = document.get("x-icosp-bearer-env")
    need(token_env is None or re.fullmatch(r"ICOSP_TOOL_[A-Z0-9_]+", token_env))
    need(not token_env or base.startswith("https://") or loopback(urlsplit(base).hostname))
    result = {}
    for path, item in document["paths"].items():
        get = item.get("get", {})
        if get.get("x-icosp-public-tool") is not True:
            continue
        op_id = get["operationId"]
        need(NAME.fullmatch(op_id) and "api_" + op_id not in result)
        need(path.startswith("/") and not path.startswith("//") and "servers" not in item
             and "servers" not in get and "requestBody" not in get)
        path_params = set()
        for segment in (path[1:].split("/") if path != "/" else []):
            match = PLACEHOLDER.fullmatch(segment)
            if match:
                path_params.add(match.group(1))
            else:
                need(re.fullmatch(r"[A-Za-z0-9._~-]+", segment) and segment not in {".", ".."})
        params = [*item.get("parameters", []), *get.get("parameters", [])]
        name = get.get("summary", op_id)
        description = get.get("description", name)
        need(isinstance(name, str) and 0 < len(name) <= 80 and isinstance(description, str)
             and 0 < len(description) <= 1000)
        tool = Operation("api_" + op_id, name, group, description, model_for(op_id, params, path_params),
                         base, path, frozenset(path_params), token_env)
        result[tool.id] = tool
    return result


@lru_cache(maxsize=1)
def installed():
    result = {}
    try:
        definitions = sorted(DIRECTORY.glob("*.json"))
    except OSError:
        LOG.warning("Cannot read the configured OpenAPI tool directory")
        return result
    for path in definitions:
        try:
            found = operations(json.loads(path.read_text(encoding="utf-8")))
            need(not result.keys() & found.keys())
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, OSError):
            LOG.error("Ignored invalid or conflicting agent tool configuration: %s", path.name)
            continue
        result.update(found)
    return result
