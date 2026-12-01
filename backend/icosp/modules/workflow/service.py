"""Ownership, persistence and account-visible workflow node resources."""
from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.agents import mark_draft_edited, tools
from icosp.modules.assets import model_registry
from .graph import encoded


def owned(conn, owner, app_id, *, lock=False):
    row = conn.execute(text("""
        SELECT kind FROM agent_app WHERE owner_id=:owner AND id=:app
    """ + (" FOR UPDATE" if lock else "")), {"owner": owner, "app": app_id}).scalar_one_or_none()
    if row != "workflow":
        raise ApiError(404, "WORKFLOW_NOT_FOUND", "工作流不存在或无权访问")


def graph(conn, app_id):
    result = conn.execute(text("SELECT revision,nodes,edges,annotations FROM workflow_graph WHERE app_id=:app"),
                          {"app": app_id}).mappings().one_or_none()
    return dict(result) if result else {"revision": 1, "nodes": [], "edges": [], "annotations": []}


def copy_graph(conn, original_id, copy_id):
    conn.execute(text("""
        INSERT INTO workflow_graph(app_id,revision,nodes,edges,annotations)
        SELECT :copy,1,nodes,edges,annotations FROM workflow_graph WHERE app_id=:original
    """), {"copy": copy_id, "original": original_id})


def save(conn, owner, app_id, body):
    owned(conn, owner, app_id, lock=True)
    current = conn.scalar(text("SELECT revision FROM workflow_graph WHERE app_id=:app"), {"app": app_id}) or 1
    if current != body.revision:
        raise ApiError(409, "WORKFLOW_REVISION_CONFLICT", "画布已更新，请重新载入后再保存")
    params = {k: encoded(v) for k, v in body.model_dump(exclude={"revision"}).items()}
    conn.execute(text("""
        INSERT INTO workflow_graph(app_id,revision,nodes,edges,annotations)
        VALUES (:app,:revision,CAST(:nodes AS jsonb),CAST(:edges AS jsonb),CAST(:annotations AS jsonb))
        ON CONFLICT(app_id) DO UPDATE SET revision=excluded.revision,nodes=excluded.nodes,edges=excluded.edges,
            annotations=excluded.annotations,updated_at=clock_timestamp()
    """), {**params, "app": app_id, "revision": current + 1})
    mark_draft_edited(conn, owner, app_id)
    return graph(conn, app_id)


def catalog(conn, owner):
    entries = tools.catalog(conn, owner)
    schema = {f["function"]["name"]: f["function"]["parameters"]
              for f in tools.descriptors([item["id"] for item in entries], [], conn, owner)}
    models = conn.execute(text("""
        SELECT id,name,base_url FROM asset_model WHERE kind='llm' AND (scope='shared' OR owner_id=:owner) ORDER BY name,id
    """), {"owner": owner}).mappings()
    trusted = {row["base_url"] for row in model_registry.endpoints(conn)}
    bases = conn.execute(text("SELECT id,name FROM knowledge_base WHERE owner_id=:owner ORDER BY name,id"),
                         {"owner": owner}).mappings()
    return {"tools": [{**t, "parameters": schema[t["id"]]} for t in entries if t["id"] in schema],
            "models": [{"id": m["id"], "name": m["name"]} for m in models if m["base_url"] in trusted],
            "knowledge_bases": [dict(b) for b in bases]}


RUN_FIELDS = "id,revision,status,created_at,finished_at,error"


INTERRUPTED = "测试运行已中断，请重新运行。"


def recover_interrupted(conn, app_id):
    # Five minutes exceeds the execution budget. The row lock also serializes recovery and progress.
    stale = conn.execute(text("""
        SELECT id,steps,clock_timestamp() AS recovered_at FROM workflow_run
        WHERE app_id=:app AND status='running' AND updated_at < now()-interval '5 minutes'
        ORDER BY id FOR UPDATE
    """), {"app": app_id}).mappings().all()
    for row in stale:
        for step in row["steps"]:
            if step["status"] == "running":
                step.update(status="failed", error=INTERRUPTED, interrupted=True, duration_ms=None,
                            finished_at=row["recovered_at"].isoformat())
            elif step["status"] == "pending":
                step["status"] = "skipped"
            elif step["status"] == "skipped" and "started_at" not in step:
                # Old runs wrote skipped as their initial state, without recording start events.
                step["status"] = "unknown"
        conn.execute(text("""
            UPDATE workflow_run SET status='failed',steps=CAST(:steps AS jsonb),error=:error,
                finished_at=:at,updated_at=:at WHERE id=:id
        """), {"steps": encoded(row["steps"]), "error": INTERRUPTED, "at": row["recovered_at"], "id": row["id"]})


def history_page(conn, app_id, cursor, limit):
    params = {"app": app_id, "count": limit + 1}
    boundary = ""
    if cursor is not None:
        anchor = conn.scalar(text("SELECT created_at FROM workflow_run WHERE app_id=:app AND id=:id"),
                             {"app": app_id, "id": cursor})
        if anchor is None:
            raise ApiError(400, "WORKFLOW_HISTORY_CURSOR", "历史记录游标无效，请刷新列表。")
        boundary = " AND (created_at,id) < (:at,:id)"
        params.update(at=anchor, id=cursor)
    recover_interrupted(conn, app_id)
    rows = conn.execute(text(f"""
        SELECT {RUN_FIELDS} FROM workflow_run WHERE app_id=:app {boundary}
        ORDER BY created_at DESC,id DESC LIMIT :count
    """), params).mappings().all()
    items = [dict(row) for row in rows[:limit]]
    return {"items": items, "next_cursor": items[-1]["id"] if len(rows) > limit else None}


def history(conn, app_id, run_id):
    recover_interrupted(conn, app_id)
    row = conn.execute(text(f"""
        SELECT {RUN_FIELDS},inputs,output,steps FROM workflow_run WHERE app_id=:app AND id=:id
    """), {"app": app_id, "id": run_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "WORKFLOW_RUN_NOT_FOUND", "运行记录不存在")
    result = dict(row)
    if result["status"] == "running" or result["error"] == INTERRUPTED:
        for step in result["steps"]:
            if step["status"] == "skipped" and "started_at" not in step:
                step["status"] = "unknown"
    return result
