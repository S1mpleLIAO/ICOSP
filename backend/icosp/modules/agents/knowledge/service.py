from uuid import uuid4

from sqlalchemy import text

from icosp.core.errors import ApiError
from icosp.modules.assets.model_registry import check_embedding_model


def one(conn, statement, **params):
    row = conn.execute(text(statement), params).mappings().one_or_none()
    return dict(row) if row is not None else None


def many(conn, statement, **params):
    return [dict(row) for row in conn.execute(text(statement), params).mappings()]


def execute(conn, statement, **params):
    return conn.execute(text(statement), params)


def missing():
    return ApiError(404, "KNOWLEDGE_NOT_FOUND", "知识库或文件不存在")


def owned(conn, owner, kb_id, *, lock=False):
    row = one(conn, "SELECT * FROM knowledge_base WHERE owner_id=:owner AND id=:id" +
              (" FOR UPDATE" if lock else ""), owner=owner, id=kb_id)
    if row is None:
        raise missing()
    return row


def enqueue_upload(conn, owner, filename, original):
    key = uuid4().hex
    execute(conn, """
        INSERT INTO kb_upload(id,owner_id,filename,original,status) VALUES (:id,:owner,:name,:original,'queued')
    """, id=key, owner=owner, name=filename, original=original)
    return key


def upload(conn, owner, upload_id, *, preview=False):
    fields = "id,filename,status,error" + (",sections" if preview else "")
    row = one(conn, f"SELECT {fields} FROM kb_upload WHERE owner_id=:owner AND id=:id",
              owner=owner, id=upload_id)
    if row is None:
        raise missing()
    return row


DETAIL = """
    SELECT k.id,k.name,k.description,k.mode,k.top_k,k.score_threshold,k.semantic_weight,
        k.separator,k.normalize_whitespace,k.remove_urls_emails,k.model_id,k.pending_model_id,k.pending_mode,k.chunk_size,k.chunk_overlap,k.created_at,k.updated_at,
        stats.document_count,stats.chunk_count,
        coalesce(k.reindex_status,stats.status,'ready') AS status,coalesce(k.reindex_error,stats.error) AS error
    FROM knowledge_base k
    CROSS JOIN LATERAL (
        SELECT count(*) document_count,coalesce(sum(d.chunk_count),0) chunk_count,
        CASE WHEN bool_or(d.status='indexing') THEN 'indexing'
             WHEN bool_or(d.status='queued') THEN 'queued'
             WHEN bool_or(d.status='failed') THEN 'failed' END AS status,
        max(d.error) FILTER (WHERE d.status='failed') AS error
        FROM kb_document d WHERE d.kb_id=k.id
    ) stats WHERE k.owner_id=:owner
"""
DOCS = """
    SELECT d.id,u.filename,d.status,d.enabled,d.error,d.chunk_count,d.processed_chunks,d.total_chunks,d.separator,d.normalize_whitespace,d.remove_urls_emails,d.chunk_size,d.chunk_overlap,d.created_at
    FROM kb_document d JOIN kb_upload u ON u.id=d.upload_id WHERE d.kb_id=:id
"""


def detail(conn, owner, kb_id):
    row = one(conn, DETAIL + " AND k.id=:id", owner=owner, id=kb_id)
    if row is None:
        raise missing()
    row["documents"] = many(conn, DOCS + " ORDER BY d.created_at,d.id", id=kb_id)
    return row


def get_document(conn, kb_id, doc_id):
    row = one(conn, DOCS + " AND d.id=:doc", id=kb_id, doc=doc_id)
    if row is None:
        raise missing()
    return row


def attach(conn, owner, kb_id, body):
    # Lock uploads in one deterministic order, keeping simultaneous claims atomic.
    for upload_id in sorted(body.upload_ids):
        u = one(conn, "SELECT status FROM kb_upload WHERE id=:id AND owner_id=:owner FOR UPDATE",
                id=upload_id, owner=owner)
        if u is None:
            raise missing()
        if u["status"] != "ready":
            raise ApiError(409, "KNOWLEDGE_PARSE_PENDING", "请等待文件解析完成后再创建索引")
        inserted = one(conn, """
            INSERT INTO kb_document(id,kb_id,upload_id,chunk_size,chunk_overlap,separator,normalize_whitespace,remove_urls_emails,status)
            VALUES (:id,:kb,:upload,:size,:overlap,:separator,:normalize_whitespace,:remove_urls_emails,'queued') ON CONFLICT(upload_id) DO NOTHING RETURNING id
        """, id=uuid4().hex, kb=kb_id, upload=upload_id, size=body.chunk_size, overlap=body.chunk_overlap,
               separator=body.separator, normalize_whitespace=body.normalize_whitespace, remove_urls_emails=body.remove_urls_emails)
        if not inserted:
            raise ApiError(409, "KNOWLEDGE_FILE_ALREADY_ADDED", "该上传文件已添加，请勿重复提交")
    execute(conn, "UPDATE knowledge_base SET updated_at=clock_timestamp() WHERE id=:id", id=kb_id)


def valid_model(conn, owner, model_id, mode):
    if model_id:
        check_embedding_model(owner, model_id, conn=conn)
    elif mode != "fulltext":
        raise ApiError(422, "KNOWLEDGE_MODEL_REQUIRED", "向量和混合检索需要选择嵌入模型")


def create(conn, owner, body):
    valid_model(conn, owner, body.model_id, body.mode)
    kb_id = uuid4().hex
    execute(conn, """
        INSERT INTO knowledge_base(id,owner_id,name,description,model_id,generation,mode,top_k,
            score_threshold,semantic_weight,chunk_size,chunk_overlap,separator,normalize_whitespace,remove_urls_emails)
        VALUES (:id,:owner,:name,:description,:model_id,:generation,:mode,:top_k,
            :score_threshold,:semantic_weight,:chunk_size,:chunk_overlap,:separator,:normalize_whitespace,:remove_urls_emails)
    """, **body.model_dump(exclude={"upload_ids"}), owner=owner, id=kb_id, generation=uuid4().hex)
    attach(conn, owner, kb_id, body)
    return detail(conn, owner, kb_id)


def ensure_idle(kb):
    if kb["reindex_status"] in {"queued", "indexing"}:
        raise ApiError(409, "KNOWLEDGE_REINDEX_BUSY", "正在重建索引，请等待完成后再操作")


def edit(conn, owner, kb_id, body):
    kb = owned(conn, owner, kb_id, lock=True)
    fields = body.model_dump(exclude_unset=True)
    model = fields.get("model_id", kb["model_id"])
    mode = fields.get("mode", kb["mode"])
    if "model_id" in fields or "mode" in fields:
        ensure_idle(kb)
        valid_model(conn, owner, model, mode)
    if "model_id" in fields:
        # A full rebuild waits for any initial document builds to settle.
        if model != kb["model_id"]:
            work = one(conn, """
                SELECT count(*) AS n FROM kb_document WHERE kb_id=:id AND status IN ('queued','indexing')
            """, id=kb_id)
            if work["n"]:
                raise ApiError(409, "KNOWLEDGE_DOCUMENT_BUSY", "请等待文档索引完成后再切换模型")
            if one(conn, "SELECT 1 FROM kb_document WHERE kb_id=:id LIMIT 1", id=kb_id):
                execute(conn, "UPDATE kb_document SET processed_chunks=0 WHERE kb_id=:id", id=kb_id)
                fields.pop("model_id")
                fields.pop("mode", None)
                fields.update(pending_model_id=model, pending_mode=mode, reindex_status="queued", reindex_error=None)
        if "model_id" in fields:
            if kb["reindex_status"] == "failed":
                execute(conn, """
                    UPDATE kb_document SET processed_chunks=chunk_count,total_chunks=chunk_count
                    WHERE kb_id=:id AND status='ready'
                """, id=kb_id)
            fields.update(pending_model_id=None, pending_mode=None, reindex_status=None, reindex_error=None)
    # Field names come exclusively from Edit's closed schema and the assignments above.
    assignments = ",".join(f"{key}=:{key}" for key in fields)
    execute(conn, f"UPDATE knowledge_base SET {assignments},updated_at=clock_timestamp() WHERE id=:id",
            **fields, id=kb_id)
    return detail(conn, owner, kb_id)
