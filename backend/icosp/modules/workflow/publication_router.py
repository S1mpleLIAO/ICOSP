"""Publish, replace and remove private workflow tools."""
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import Field, StringConstraints
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from icosp.modules.identity.schemas import Input
from . import publications, service
from .graph import Graph, Revision, analyze, encoded

router = APIRouter(prefix="/workflow-tools")


class Publish(Input):
    app_id: str = Field(min_length=1, max_length=32)
    graph_revision: Revision
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    description: str = Field(default="", max_length=1000)


class Replace(Publish):
    revision: Revision


def inspect_graph(graph, resources):
    issues, order, _ = analyze(graph, resources)
    properties, required = {}, []
    for node in graph.nodes:
        c = node.config
        if node.type == "tool" and isinstance(c.get("tool_id"), str) and c["tool_id"].startswith("wf_"):
            issues.append({"node_id": node.id, "field": "tool_id", "message": publications.nested().message})
        if node.type == "input" and isinstance(c.get("key"), str):
            field = {"description": node.label}
            if "default" in c:
                field["default"] = c["default"]
            properties[c["key"]] = field
            default = c.get("default")
            if c.get("required", True) and (default is None or isinstance(default, str) and not default.strip()):
                required.append(c["key"])
    return issues, order, {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


@router.get("")
def listing(request: Request):
    with engine.connect() as conn:
        owner = current_session(conn, request)["user_id"]
        return success(request, {"items": publications.list_tools(conn, owner)})


@router.get("/sources")
def sources(request: Request):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True) as conn:
        owner = current_session(conn, request)["user_id"]
        resources = service.catalog(conn, owner)
        rows = conn.execute(text("""
            SELECT a.id,a.name,a.description,coalesce(g.revision,1) AS revision,g.nodes,g.edges,g.annotations
            FROM agent_app a LEFT JOIN workflow_graph g ON g.app_id=a.id
            WHERE a.owner_id=:owner AND a.kind='workflow' ORDER BY a.updated_at DESC,a.id
        """), {"owner": owner}).mappings()
        items = []
        for row in rows:
            graph = Graph.model_validate({k: row[k] or [] for k in ("nodes","edges","annotations")})
            issues, _, schema = inspect_graph(graph, resources)
            items.append({k: row[k] for k in ("id","name","description","revision")} |
                         {"valid": not issues, "issue": issues[0]["message"] if issues else None, "input_schema": schema})
        return success(request, {"items": items})


def version(conn, owner, body, tool_id=None):
    service.owned(conn, owner, body.app_id, lock=True)
    saved = service.graph(conn, body.app_id)
    graph_revision = saved.pop("revision")
    if graph_revision != body.graph_revision:
        raise ApiError(409, "WORKFLOW_REVISION_CONFLICT", "源工作流已更新，请重新选择要发布的版本")
    graph = Graph.model_validate(saved)
    issues, order, schema = inspect_graph(graph, service.catalog(conn, owner))
    if issues:
        raise ApiError(400, "WORKFLOW_PUBLISH_INVALID", issues[0]["message"], issues[0]["field"])
    if tool_id is None:
        tool_id = "wf_" + uuid4().hex
        revision = 1
        conn.execute(text("INSERT INTO workflow_tool(id,app_id,revision) VALUES (:id,:app,1)"),
                     {"id": tool_id, "app": body.app_id})
    else:
        current = conn.scalar(text("SELECT revision FROM workflow_tool WHERE id=:id AND app_id=:app FOR UPDATE"),
                              {"id":tool_id, "app":body.app_id})
        if current is None:
            raise publications.missing()
        if current != body.revision:
            raise ApiError(409, "WORKFLOW_TOOL_CONFLICT", "工具已更新，请刷新列表")
        revision = current + 1
        conn.execute(text("UPDATE workflow_tool SET revision=:rev,updated_at=clock_timestamp() WHERE id=:id"),
                     {"rev": revision, "id":tool_id})
    conn.execute(text("""
        INSERT INTO workflow_tool_version(tool_id,revision,graph_revision,name,description,graph,node_order,input_schema)
        VALUES (:id,:rev,:graph_rev,:name,:description,CAST(:graph AS jsonb),CAST(:node_order AS jsonb),CAST(:schema AS jsonb))
    """), {"id":tool_id, "rev":revision, "graph_rev":graph_revision, "name":body.name, "description":body.description,
           "graph":encoded(saved), "node_order":encoded(order), "schema":encoded(schema)})
    return {"id":tool_id,"revision":revision,"graph_revision":graph_revision}


@router.post("")
def publish(body: Publish, request: Request):
    with engine.begin() as conn:
        return success(request, version(conn, current_session(conn, request)["user_id"], body))


@router.put("/{tool_id}")
def replace(tool_id: str, body: Replace, request: Request):
    with engine.begin() as conn:
        return success(request, version(conn, current_session(conn, request)["user_id"], body, tool_id))


@router.delete("/{tool_id}")
def remove(tool_id: str, revision: Annotated[int, Query(ge=1)], request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        params = {"owner": owner, "id": tool_id}
        check = """SELECT t.revision FROM workflow_tool t JOIN agent_app a ON a.id=t.app_id
                   WHERE a.owner_id=:owner AND t.id=:id"""
        if conn.scalar(text(check), params) is None:
            raise publications.missing()
        # Serialize with Agent writes and graph saves, including creation of a new consumer.
        conn.execute(text("LOCK TABLE agent_app IN EXCLUSIVE MODE"))
        current = conn.scalar(text(check + " FOR UPDATE OF t"), params)
        if current is None:
            raise publications.missing()
        if current != revision:
            raise ApiError(409, "WORKFLOW_TOOL_CONFLICT", "工具已更新，请刷新列表")
        conn.execute(text("""
            UPDATE agent_app SET tool_ids=array_remove(tool_ids,:id),revision=revision+1,updated_at=clock_timestamp()
            WHERE owner_id=:owner AND :id=ANY(tool_ids)
        """), params)
        changed = conn.execute(text("""
            UPDATE workflow_graph g SET nodes=(
                SELECT jsonb_agg(CASE WHEN n.item->>'type'='tool' AND n.item->'config'->>'tool_id'=:id
                    THEN jsonb_set(n.item,'{config,tool_id}','""') ELSE n.item END ORDER BY n.ord)
                FROM jsonb_array_elements(g.nodes) WITH ORDINALITY n(item,ord)
            ), revision=g.revision+1,updated_at=clock_timestamp()
            FROM agent_app a WHERE a.id=g.app_id AND a.owner_id=:owner AND g.nodes @> CAST(:needle AS jsonb)
            RETURNING g.app_id
        """), {**params, "needle": encoded([{"type":"tool","config":{"tool_id":tool_id}}])}).scalars().all()
        if changed:
            conn.execute(text("UPDATE agent_app SET updated_at=clock_timestamp() WHERE owner_id=:owner AND id=ANY(:apps)"),
                         {"owner": owner, "apps": changed})
        conn.execute(text("DELETE FROM workflow_tool WHERE id=:id"), params)
        return success(request, {"id": tool_id})
