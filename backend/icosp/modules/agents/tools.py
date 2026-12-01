"""Read-only functions exposed to an agent by its saved tool and knowledge bindings."""
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from pydantic import Field, ValidationError
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.compute.router import lookup_job, owned_jobs_page
from icosp.modules.identity.schemas import Input
from icosp.modules.workflow import publications
from . import mcp_store, openapi_imports, openapi_tools
from .knowledge import search, service
from .knowledge.schemas import Id, Retrieve


class NoArguments(Input):
    pass


class RecentJobs(Input):
    limit: int = Field(default=5, ge=1, le=20)


class JobDetail(Input):
    job_id: Id


class KnowledgeQuery(Input):
    query: str = Field(min_length=1, max_length=2000)
    base_ids: list[Id] = Field(min_length=1, max_length=4)


JOB_SUMMARY = ("id", "name", "kind", "state", "created_at", "started_at", "ended_at")


def list_my_jobs(conn, owner, args, bases):
    jobs = owned_jobs_page(conn, owner, args.limit)
    return {"items": [{key: job[key] for key in JOB_SUMMARY} for job in jobs]}


def get_my_job(conn, owner, args, bases):
    job = lookup_job(conn, owner, args.job_id)
    fields = (*JOB_SUMMARY, "spec_name", "cpu", "memory_mb", "template", "limit", "executor",
              "stop_requested", "result", "error")
    return {key: job[key] for key in fields}


def current_time(conn, owner, args, bases):
    zone = ZoneInfo("Asia/Shanghai")
    return {"datetime": datetime.now(zone).isoformat(timespec="seconds"), "timezone": zone.key}


def search_knowledge(conn, owner, args, bases):
    allowed = {base["id"] for base in bases}
    if set(args.base_ids) - allowed:
        raise ApiError(403, "AGENT_KNOWLEDGE_NOT_BOUND", "仅可检索当前应用已关联的知识库")
    if len(set(args.base_ids)) != len(args.base_ids):
        raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "请勿重复选择同一知识库")
    selected = [service.owned(conn, owner, kb_id) for kb_id in args.base_ids]
    items = []
    for kb in selected:
        request = Retrieve(query=args.query, top_k=min(kb["top_k"], 3))
        for hit in search.retrieve(conn, kb, request)["items"]:
            items.append({**hit, "base_id": kb["id"], "base_name": kb["name"]})
    return {"items": items}


@dataclass(frozen=True)
class Tool:
    name: str
    group: str
    description: str
    arguments: type[Input]
    run: Callable


TOOLS = {
    "list_my_jobs": Tool("近期作业", "算力调度", "按提交时间从新到旧查询当前用户的作业和状态。", RecentJobs, list_my_jobs),
    "get_my_job": Tool("作业详情", "算力调度", "按作业 ID 查询当前用户的状态、资源规格和执行结果。", JobDetail, get_my_job),
    "current_time": Tool("当前时间", "通用", "获取当前北京时间和时区。", NoArguments, current_time),
}
KNOWLEDGE = Tool("知识库检索", "知识库", "按问题选择一个或多个关联知识库，返回匹配的片段与出处。",
                 KnowledgeQuery, search_knowledge)


def sources():
    return TOOLS | openapi_tools.installed()


CONFIG_FIELDS = "id,name,scope,source_id,description,fixed_args,revision"


def configurations(conn, owner, ids=None):
    sql = f"SELECT {CONFIG_FIELDS} FROM configured_agent_tool WHERE (owner_id=:owner OR scope='shared')"
    if ids is not None:
        if not ids:
            return []
        sql += " AND id=ANY(:ids)"
    return conn.execute(text(sql + " ORDER BY scope,name,id"), {"owner": owner, "ids": ids}).mappings().all()


def connected_tools(conn, owner, ids=None):
    return (mcp_store.visible_tools(conn, owner, ids) | openapi_imports.visible_tools(conn, owner, ids)
            | publications.visible_tools(conn, owner, ids))


def catalog(conn=None, owner=None):
    available = sources()
    items = [{"id": key, "name": tool.name, "group": tool.group, "description": tool.description}
             for key, tool in available.items()]
    if conn is not None:
        for row in configurations(conn, owner):
            if source := available.get(row["source_id"]):
                items.append({"id": row["id"], "name": row["name"],
                              "group": "个人工具" if row["scope"] == "personal" else "共享工具",
                              "description": row["description"] or source.description})
        for tool in connected_tools(conn, owner).values():
            items.append({key: tool[key] for key in ("id", "name", "group", "description")})
    return items


def descriptors(tool_ids, bases, conn=None, owner=None):
    available = sources()
    installed = {}
    remote = {}
    if conn is not None:
        ids = set(tool_ids)
        remote = connected_tools(conn, owner, ids)
        ids = [key for key in tool_ids if key.startswith("tool_")]
        installed = {row["id"]: row for row in configurations(conn, owner, ids)}
    result = []
    keys = [key for key in dict.fromkeys(tool_ids) if key != "search_knowledge"]
    if bases:
        keys.append("search_knowledge")
    for key in keys:
        if key in remote:
            item = remote[key]
            result.append({"type": "function", "function": {
                "name": key, "description": item["name"] + " — " + item["description"],
                "parameters": item["input_schema"],
            }})
            continue
        row = installed.get(key)
        source_id = row["source_id"] if row else key
        tool = KNOWLEDGE if key == "search_knowledge" and bases else available.get(source_id)
        if tool is None:
            continue
        schema = tool.arguments.model_json_schema()
        description = tool.description
        if row:
            description = row["name"] + " — " + (row["description"] or tool.description)
            for param in row["fixed_args"]:
                schema["properties"].pop(param, None)
            if "required" in schema:
                schema["required"] = [name for name in schema["required"] if name not in row["fixed_args"]]
        if key == "search_knowledge":
            ids = schema["properties"]["base_ids"]
            ids["items"]["enum"] = [base["id"] for base in bases]
            ids["description"] = "可选知识库（ID、名称、简介）：" + json.dumps(
                [{k: base[k] for k in ("id", "name", "description")} for base in bases], ensure_ascii=False)
        result.append({"type": "function", "function": {
            "name": key, "description": description, "parameters": schema,
        }})
    return result


def execute(conn, owner, tool_name, arguments, bases):
    """The runtime verifies the draft allow-list, then this dispatcher verifies current visibility."""
    if tool_name.startswith("wf_"):
        return publications.invoke(conn, owner, tool_name, arguments, execute)
    if tool_name.startswith("oas_"):
        return openapi_imports.invoke(conn, owner, tool_name, arguments)
    if tool_name.startswith("mcp_"):
        return mcp_store.invoke(conn, owner, tool_name, arguments)
    source_id = tool_name
    if tool_name.startswith("tool_"):
        rows = configurations(conn, owner, [tool_name])
        if not rows:
            raise ApiError(404, "AGENT_TOOL_NOT_FOUND", "工具不存在或无权访问")
        row = rows[0]
        if not isinstance(arguments, dict) or arguments.keys() & row["fixed_args"].keys():
            raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "请仅填写工具允许的参数")
        source_id = row["source_id"]
        arguments = {**arguments, **row["fixed_args"]}
    tool = KNOWLEDGE if tool_name == "search_knowledge" and bases else sources().get(source_id)
    if tool is None:
        raise ApiError(400, "UNKNOWN_AGENT_TOOL", "当前工具不可用")
    try:
        args = tool.arguments.model_validate(arguments)
        return jsonable_encoder(tool.run(conn, owner, args, bases))
    except ValidationError as exc:
        raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "工具参数无效，请核对参数名称与取值") from exc
