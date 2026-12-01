"""Read and execute a private published snapshot without importing the tool dispatcher."""
from sqlalchemy import text

from icosp.core.errors import ApiError
from .execution import evaluate, execute_node, execution_scope, limited
from .graph import Graph


SOURCE = """FROM workflow_tool t JOIN agent_app a ON a.id=t.app_id
    JOIN workflow_tool_version v ON v.tool_id=t.id AND v.revision=t.revision"""
SUMMARY = """t.id,t.app_id,a.name AS workflow_name,t.revision,t.updated_at,v.name,v.description,
    v.graph_revision,v.input_schema,coalesce(g.revision,1) AS current_graph_revision"""


def visible_tools(conn, owner, ids=None):
    selected = None if ids is None else [key for key in ids if key.startswith("wf_")]
    if selected == []:
        return {}
    rows = conn.execute(text(f"""
        SELECT t.id,v.name,v.description,v.input_schema {SOURCE}
        WHERE a.owner_id=:owner
    """ + (" AND t.id=ANY(:ids)" if selected else "")), {"owner": owner, "ids": selected}).mappings()
    return {row["id"]: {**row, "group": "工作流工具", "scope": "personal"} for row in rows}


def list_tools(conn, owner):
    return [dict(row) for row in conn.execute(text(f"""
        SELECT {SUMMARY} {SOURCE} LEFT JOIN workflow_graph g ON g.app_id=a.id
        WHERE a.owner_id=:owner ORDER BY t.updated_at DESC,t.id
    """), {"owner": owner}).mappings()]


def missing():
    return ApiError(404, "WORKFLOW_TOOL_NOT_FOUND", "工作流工具不存在或无权访问")


def nested():
    return ApiError(400, "WORKFLOW_TOOL_NESTED", "发布的工作流不能包含工作流工具节点，请直接使用其基础节点")


@execution_scope()
def invoke(conn, owner, key, arguments, dispatch):
    row = conn.execute(text(f"""
        SELECT t.revision,v.graph,v.node_order,v.input_schema {SOURCE} WHERE a.owner_id=:owner AND t.id=:id
    """), {"owner": owner, "id": key}).mappings().one_or_none()
    if row is None:
        raise missing()
    if not isinstance(arguments, dict) or arguments.keys() - row["input_schema"]["properties"].keys():
        raise ApiError(400, "INVALID_TOOL_ARGUMENTS", "请仅填写工作流定义的输入参数")
    limited(arguments)
    graph = Graph.model_validate(row["graph"])
    nodes = {n.id: n for n in graph.nodes}
    incoming = {key: [] for key in nodes}
    for edge in graph.edges:
        incoming[edge.target].append(edge)
    for field in row["input_schema"]["required"]:
        if field not in arguments:
            raise ApiError(400, "WORKFLOW_INPUT_REQUIRED", "缺少必填输入 " + field)

    def inner_tool(connection, actor, tool_id, args, bases):
        if tool_id.startswith("wf_"):
            raise nested()
        return dispatch(connection, actor, tool_id, args, bases)

    def execute(node, config):
        return execute_node(conn, owner, node, config, arguments, inner_tool)

    steps = [{"node_id": key} for key in row["node_order"]]
    output = limited(evaluate(nodes, incoming, steps, arguments, execute))
    return {"output": output, "version": row["revision"]}
