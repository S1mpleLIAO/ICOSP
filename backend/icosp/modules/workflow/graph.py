"""Acyclic declarative graphs with JSON inputs and upstream references."""
from graphlib import CycleError, TopologicalSorter
import json
import re
from typing import Annotated, Literal

from pydantic import Field, JsonValue, StringConstraints, model_validator

from icosp.core.errors import ApiError
from icosp.modules.identity.schemas import Input

ID = r"[A-Za-z][A-Za-z0-9_-]{0,63}"
Identifier = Annotated[str, StringConstraints(pattern="^" + ID + "$")]
Revision = Annotated[int, Field(ge=1, le=9223372036854775807)]
Coordinate = Annotated[float, Field(ge=-100000, le=100000, allow_inf_nan=False)]
REF = re.compile(r"{{\s*(" + ID + r"(?:\.[A-Za-z0-9_-]+)*)\s*}}")
CONFIG = {"input": {"key", "required", "default"}, "template": {"template"}, "tool": {"tool_id", "arguments"},
          "llm": {"model_id", "prompt"}, "knowledge": {"base_id", "query"}, "output": {"value"},
          "condition": {"left", "operator", "right"}}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def bounded(value, limit):
    try:
        used = 0
        for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(value):
            used += len(part.encode())
            if "\\u0000" in part or used > limit:
                raise ValueError
    except (ValueError, UnicodeError, RecursionError, TypeError):
        raise ValueError("内容超出大小限制或含无效字符") from None
    return value


class Position(Input):
    id: Identifier
    x: Coordinate = 0
    y: Coordinate = 0


class Annotation(Position):
    text: str = Field(max_length=4000)


class Node(Position):
    type: str = Field(min_length=1, max_length=32)
    label: str = Field(default="", max_length=100)
    config: dict[str, JsonValue] = Field(default_factory=dict)


class Edge(Input):
    source: Identifier
    target: Identifier
    branch: Literal["true", "false"] | None = None


class Graph(Input):
    nodes: list[Node] = Field(max_length=64)
    edges: list[Edge] = Field(max_length=256)
    annotations: list[Annotation] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def check_size(self):
        bounded(self.model_dump(), 256000)
        return self


class Save(Graph):
    revision: Revision


class Execute(Input):
    revision: Revision
    inputs: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_size(self):
        bounded(self.inputs, 64000)
        return self


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from strings(child)


def resolve(path, values):
    root, *parts = path.split(".")
    try:
        value = values[root]
        for part in parts:
            if isinstance(value, list) and part.isascii() and part.isdigit() and len(part) <= 8:
                value = value[int(part)]
            elif isinstance(value, dict):
                value = value[part]
            else:
                raise KeyError
        return value
    except (IndexError, KeyError):
        raise ApiError(400, "WORKFLOW_REFERENCE", f"引用 {path} 没有可用值") from None


def render(value, values, remaining=None):
    if remaining is None:
        remaining = [64000]

    def reference(path):
        item = resolve(path, values)
        remaining[0] -= len(encoded(item).encode())
        if remaining[0] < 0:
            raise ApiError(413, "WORKFLOW_SIZE", "模板展开后的内容过长")
        return item
    if isinstance(value, dict):
        return {key: render(x, values, remaining) for key, x in value.items()}
    if isinstance(value, list):
        return [render(x, values, remaining) for x in value]
    if not isinstance(value, str):
        return value
    if match := REF.fullmatch(value):
        return reference(match[1])
    size = len(value)
    def interpolate(match):
        nonlocal size
        item = reference(match[1])
        out = item if isinstance(item, str) else encoded(item)
        size += len(out) - len(match[0])
        if size > 64000:
            raise ApiError(413, "WORKFLOW_SIZE", "模板展开后的内容过长")
        return out
    return REF.sub(interpolate, value)


def check_arguments(schema, args, report):
    for name in schema.get("required", []):
        if name not in args:
            report("arguments." + name, "缺少必填工具参数 " + name)
    types = {"string": (str,), "boolean": (bool,), "integer": (int,), "number": (int, float),
             "array": (list,), "object": (dict,)}
    properties = schema.get("properties", {})
    for name, value in args.items():
        field = "arguments." + name
        if name not in properties:
            if schema.get("additionalProperties") is False and not schema.get("patternProperties"):
                report(field, "该工具没有此参数")
            continue
        spec = properties[name]
        if spec is False:
            report(field, "该工具不允许此参数")
        if not isinstance(spec, dict):
            continue
        if isinstance(value, str) and REF.fullmatch(value):
            continue
        expected = spec.get("type")
        if isinstance(expected, str) and expected in types and type(value) not in types[expected]:
            report(field, "工具参数类型须为 " + expected)
        elif isinstance(value, str) and REF.search(value):
            continue
        elif isinstance(spec.get("enum"), list) and value not in spec["enum"]:
            report(field, "参数值不在可选范围")
        elif type(value) in (int, float):
            low, high = spec.get("minimum"), spec.get("maximum")
            if (type(low) in (int, float) and value < low) or (type(high) in (int, float) and value > high):
                report(field, "参数值超出允许范围")
        elif isinstance(value, str):
            low, high = spec.get("minLength"), spec.get("maxLength")
            if (type(low) is int and len(value) < low) or (type(high) is int and len(value) > high):
                report(field, "参数文本长度超出允许范围")


def analyze(graph, catalog):
    issues = []
    def issue(node_id, field, message):
        if len(issues) < 200:
            issues.append({"node_id": node_id, "field": field, "message": message})
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes):
        issue(None, "nodes", "节点 ID 必须唯一")
    if len({a.id for a in graph.annotations}) != len(graph.annotations):
        issue(None, "annotations", "注释 ID 必须唯一")
    if not any(n.type == "input" for n in graph.nodes):
        issue(None, "nodes", "至少需要一个输入节点")
    if not any(n.type == "output" for n in graph.nodes):
        issue(None, "nodes", "至少需要一个输出节点")
    incoming = {key: [] for key in nodes}
    outgoing = {key: [] for key in nodes}
    seen = set()
    for edge in graph.edges:
        if edge.source not in nodes or edge.target not in nodes:
            issue(None, "edges", "连线引用了不存在的节点")
            continue
        path = (edge.source, edge.target, edge.branch)
        if path in seen:
            issue(edge.source, "edges", "连线重复")
        seen.add(path)
        if (nodes[edge.source].type == "condition") != (edge.branch is not None):
            issue(edge.source, "edges", "条件节点的连线须指定 true 或 false，其他连线应留空")
        incoming[edge.target].append(edge)
        outgoing[edge.source].append(edge)
    try:
        order = list(TopologicalSorter({k: [e.source for e in v] for k, v in incoming.items()}).static_order())
    except CycleError as exc:
        issue(exc.args[1][0], "edges", "工作流存在循环：" + " → ".join(exc.args[1]))
        order = []
    upstream = {key: set() for key in nodes}
    for key in order:
        for edge in incoming[key]:
            upstream[key].add(edge.source)
            upstream[key].update(upstream[edge.source])
    tools = {t["id"]: t for t in catalog["tools"]}
    model_ids = {item["id"] for item in catalog["models"]}
    base_ids = {item["id"] for item in catalog["knowledge_bases"]}
    keys = set()
    for n in graph.nodes:
        def report(field, message):
            issue(n.id, field, message)
        c = n.config
        if n.type not in CONFIG:
            report("type", "不支持该节点类型")
            continue
        if not n.label.strip():
            report("label", "请填写节点名称")
        if set(c) - CONFIG[n.type]:
            report("config", "配置中含不支持的字段")
        if n.type == "input" and incoming[n.id]:
            report("edges", "输入节点不能有入边")
        if n.type != "input" and not incoming[n.id]:
            report("edges", "请连接上游节点")
        if n.type == "output" and outgoing[n.id]:
            report("edges", "输出节点不能有出边")
        if n.type != "output" and not outgoing[n.id]:
            report("edges", "请连接下游节点")
        for key in {"input": ["key"], "template": ["template"], "tool": ["tool_id"], "llm": ["model_id", "prompt"],
                    "knowledge": ["base_id", "query"], "condition": ["operator"]}.get(n.type, []):
            if not isinstance(c.get(key), str) or not c[key].strip():
                report(key, "请填写必填配置")
        if n.type == "input":
            key = c.get("key")
            if not isinstance(key, str) or not re.fullmatch(ID, key):
                report("key", "输入变量须以字母开头，仅含字母、数字、下划线或连字符")
            elif key in keys:
                report("key", "输入变量名重复")
            else:
                keys.add(key)
            if "required" in c and type(c["required"]) is not bool:
                report("required", "必填标记必须是布尔值")
        elif n.type == "tool":
            tool = tools.get(c["tool_id"]) if isinstance(c.get("tool_id"), str) else None
            if not tool:
                report("tool_id", "请选择当前账号可用的工具")
            elif isinstance(c.get("arguments", {}), dict):
                check_arguments(tool["parameters"], c.get("arguments", {}), report)
            else:
                report("arguments", "工具参数须为 JSON 对象")
        elif n.type == "llm" and (not isinstance(c.get("model_id"), str) or c["model_id"] not in model_ids):
            report("model_id", "请选择当前账号可用的语言模型")
        elif n.type == "knowledge" and (not isinstance(c.get("base_id"), str) or c["base_id"] not in base_ids):
            report("base_id", "请选择自己的知识库")
        elif n.type == "output" and ("value" not in c or isinstance(c["value"], str) and not c["value"].strip()):
            report("value", "请填写输出值或引用")
        elif n.type == "condition":
            if c.get("operator") not in ("equals", "contains", "truthy"):
                report("operator", "请选择有效的判断方式")
            if "left" not in c or (c.get("operator") != "truthy" and "right" not in c):
                report("left" if "left" not in c else "right", "缺少比较值")
            if {e.branch for e in outgoing[n.id]} != {"true", "false"}:
                report("edges", "请连接条件成立和不成立的两个分支")
        if n.type != "input":
            for field, value in c.items():
                for string in strings(value):
                    residue = REF.sub("", string)
                    if "{{" in residue or "}}" in residue:
                        report(field, "变量引用格式无效，请使用 {{节点ID}} 或 {{节点ID.字段}}")
                    for match in REF.finditer(string):
                        if order and match[1].split(".")[0] not in upstream[n.id]:
                            report(field, "变量只能引用上游节点：" + match[1])
    return issues, order, incoming
