"""Run an immutable workflow revision from its connected inputs to its active outputs."""
import logging
from uuid import uuid4

from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import tools
from icosp.modules.identity.auth import current_session
from . import service
from .execution import evaluate, execute_node, execution_scope
from .graph import Graph, analyze, encoded

LOG = logging.getLogger(__name__)


@execution_scope()
def run(engine, request, app_id, body):
    run_id = uuid4().hex
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        service.owned(conn, owner, app_id, lock=True)
        saved = service.graph(conn, app_id)
        revision = saved.pop("revision")
        if revision != body.revision:
            raise ApiError(409, "WORKFLOW_REVISION_CONFLICT", "画布已更新，请重新载入再测试")
        graph = Graph.model_validate(saved)
        issues, order, incoming = analyze(graph, service.catalog(conn, owner))
        if issues:
            first = issues[0]
            raise ApiError(400, "WORKFLOW_INVALID", first["message"], first["field"])
        nodes = {n.id: n for n in graph.nodes}
        if set(body.inputs) - {n.config["key"] for n in graph.nodes if n.type == "input"}:
            raise ApiError(400, "WORKFLOW_INPUT_UNKNOWN", "测试输入中含有未定义的变量")
        steps = [{"node_id": key, "type": nodes[key].type, "label": nodes[key].label, "status": "pending",
                  "started_at": None, "finished_at": None, "duration_ms": None,
                  "input": None, "output": None, "error": None} for key in order]
        conn.execute(text("""
            INSERT INTO workflow_run(id,app_id,revision,status,inputs,steps)
            VALUES (:id,:app,:revision,'running',CAST(:inputs AS jsonb),CAST(:steps AS jsonb))
        """), {"id": run_id, "app": app_id, "revision": revision, "inputs": encoded(body.inputs), "steps": encoded(steps)})
    reader = engine.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)

    def invoke(node, config):
        with reader.connect() as conn:
            actor = current_session(conn, request)["user_id"]
            service.owned(conn, actor, app_id)
            return execute_node(conn, actor, node, config, body.inputs, tools.execute)

    def progress():
        with engine.begin() as conn:
            updated = conn.execute(text("""
                UPDATE workflow_run SET steps=CAST(:steps AS jsonb),updated_at=clock_timestamp() WHERE id=:id AND status='running'
            """), {"steps": encoded(steps), "id": run_id})
            if updated.rowcount != 1:
                raise ApiError(409, "WORKFLOW_INTERRUPTED", service.INTERRUPTED)

    error = output = None
    try:
        output = evaluate(nodes, incoming, steps, body.inputs, invoke, progress)
    except ApiError as exc:
        error = exc.message
    except Exception:
        LOG.exception("Workflow run failed: %s", run_id)
        error = "节点执行失败，请重新测试并检查配置。"
    for step in steps:
        if step["status"] == "pending":
            step["status"] = "skipped"
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE workflow_run SET status=:status,steps=CAST(:steps AS jsonb),output=CAST(:output AS jsonb),
                error=:error,updated_at=clock_timestamp(),finished_at=clock_timestamp() WHERE id=:id AND status='running'
        """), {"status": "failed" if error else "succeeded", "steps": encoded(steps),
               "output": encoded(None if error else output), "error": error, "id": run_id})
    with engine.begin() as conn:
        service.owned(conn, current_session(conn, request)["user_id"], app_id)
        return service.history(conn, app_id, run_id)
