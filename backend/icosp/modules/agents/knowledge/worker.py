"""Durable Docling and embedding worker. Run with python -m icosp.modules.agents.knowledge.worker."""
import json
import logging
import time
from uuid import uuid4

import httpx
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError
from icosp.modules.assets.model_registry import embed
from . import docling
from .content import chunks, terms
from .service import execute, many, one


LOG = logging.getLogger(__name__)
WORKER_LOCK = 429186010


def parse_file(upload_id):
    with engine.begin() as conn:
        source = one(conn, """
            UPDATE kb_upload SET status='parsing',error=NULL WHERE id=:id RETURNING filename,original,task_id
        """, id=upload_id)

    def save_task(task):
        with engine.begin() as conn:
            execute(conn, "UPDATE kb_upload SET task_id=:task WHERE id=:id", task=task, id=upload_id)

    parsed = docling.parse(source, save_task)
    with engine.begin() as conn:
        execute(conn, """
            UPDATE kb_upload SET sections=cast(:data AS jsonb),status='ready',error=NULL WHERE id=:id
        """, data=json.dumps(parsed, ensure_ascii=False), id=upload_id)


def build_document(kb, doc_id, generation, model):
    with engine.begin() as conn:
        source = one(conn, """
            SELECT d.chunk_size,d.chunk_overlap,d.separator,d.normalize_whitespace,d.remove_urls_emails,u.sections FROM kb_document d JOIN kb_upload u ON u.id=d.upload_id
            WHERE d.id=:doc AND d.kb_id=:id
        """, doc=doc_id, id=kb["id"])
        execute(conn, "DELETE FROM kb_chunk WHERE document_id=:doc AND generation=:generation",
                doc=doc_id, generation=generation)
        previous = one(conn, """
            SELECT public.vector_dims(c.embedding) AS dim FROM kb_chunk c JOIN kb_document d ON d.id=c.document_id
            WHERE d.kb_id=:id AND c.generation=:generation AND c.embedding IS NOT NULL LIMIT 1
        """, id=kb["id"], generation=generation)
    dimension = previous["dim"] if previous else None
    pieces = chunks(**source)
    with engine.begin() as conn:
        execute(conn, "UPDATE kb_document SET processed_chunks=0,total_chunks=:n WHERE id=:id",
                n=len(pieces), id=doc_id)
    for offset in range(0, len(pieces), 16):
        batch = pieces[offset:offset + 16]
        vectors = embed(kb["owner_id"], model, [p["text"] for p in batch]) if model else [None] * len(batch)
        rows = []
        for piece, vector in zip(batch, vectors, strict=True):
            if vector is not None:
                dimension = dimension or len(vector)
                if len(vector) != dimension:
                    raise ApiError(409, "KNOWLEDGE_DIMENSION_CHANGED", "模型向量维度发生变化，请检查嵌入模型")
            rows.append(dict(piece, doc=doc_id, generation=generation, terms=terms(piece["text"]),
                             vec=json.dumps(vector) if vector is not None else None))
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO kb_chunk(document_id,generation,position,chapter,page,content,terms,embedding)
                VALUES (:doc,:generation,:position,:chapter,:page,:text,to_tsvector('simple',:terms),
                        cast(:vec AS public.vector))
            """), rows)
            execute(conn, "UPDATE kb_document SET processed_chunks=:n WHERE id=:id", n=offset+len(rows), id=doc_id)
    return len(pieces)


def index_file(kb_id, doc_id):
    with engine.begin() as conn:
        kb = one(conn, "SELECT * FROM knowledge_base WHERE id=:id FOR UPDATE", id=kb_id)
        execute(conn, "UPDATE kb_document SET status='indexing',error=NULL,processed_chunks=0 WHERE id=:id", id=doc_id)
    count = build_document(kb, doc_id, kb["generation"], kb["model_id"])
    with engine.begin() as conn:
        execute(conn, "UPDATE kb_document SET status='ready',chunk_count=:count,error=NULL WHERE id=:id",
                count=count, id=doc_id)
        execute(conn, "UPDATE knowledge_base SET updated_at=clock_timestamp() WHERE id=:id", id=kb_id)


def clean_generations(conn, kb_id):
    execute(conn, """
        DELETE FROM kb_chunk c USING kb_document d,knowledge_base k
        WHERE c.document_id=d.id AND d.kb_id=k.id AND k.id=:id AND c.generation<>k.generation
    """, id=kb_id)


def rebuild(kb_id):
    with engine.begin() as conn:
        kb = one(conn, """
            UPDATE knowledge_base SET reindex_status='indexing',reindex_error=NULL WHERE id=:id RETURNING *
        """, id=kb_id)
        clean_generations(conn, kb_id)
        execute(conn, "UPDATE kb_document SET processed_chunks=0 WHERE kb_id=:id", id=kb_id)
        documents = many(conn, "SELECT id FROM kb_document WHERE kb_id=:id ORDER BY id", id=kb_id)
    generation = uuid4().hex
    counts = [(d["id"], build_document(kb, d["id"], generation, kb["pending_model_id"])) for d in documents]
    with engine.begin() as conn:
        execute(conn, """
            UPDATE knowledge_base SET generation=:generation,model_id=pending_model_id,mode=pending_mode,
                pending_mode=NULL,pending_model_id=NULL,reindex_status=NULL,reindex_error=NULL,
                updated_at=clock_timestamp() WHERE id=:id
        """, generation=generation, id=kb_id)
        for doc_id, count in counts:
            execute(conn, "UPDATE kb_document SET status='ready',error=NULL,chunk_count=:count WHERE id=:id",
                    count=count, id=doc_id)
        clean_generations(conn, kb_id)


def pick(conn):
    return one(conn, """
        SELECT kind,id,kb FROM (
            SELECT 'parse' AS kind,id,cast(NULL AS text) AS kb,created_at FROM kb_upload
                WHERE status IN ('queued','parsing')
            UNION ALL
            SELECT 'document',id,kb_id,created_at FROM kb_document WHERE status IN ('queued','indexing')
            UNION ALL
            SELECT 'reindex',id,id,updated_at FROM knowledge_base WHERE reindex_status IN ('queued','indexing')
        ) work ORDER BY created_at,id LIMIT 1
    """)


def record_failure(job, error):
    with engine.begin() as conn:
        if job["kind"] == "parse":
            execute(conn, "UPDATE kb_upload SET status='failed',error=:error,task_id=NULL WHERE id=:id",
                    id=job["id"], error=error)
        elif job["kind"] == "document":
            execute(conn, "UPDATE kb_document SET status='failed',error=:error WHERE id=:id",
                    id=job["id"], error=error)
            execute(conn, "DELETE FROM kb_chunk WHERE document_id=:id", id=job["id"])
        else:
            execute(conn, """
                UPDATE knowledge_base SET reindex_status='failed',reindex_error=:error,updated_at=clock_timestamp()
                WHERE id=:id
            """, id=job["kb"], error=error)
            clean_generations(conn, job["kb"])


def process_one():
    # A session advisory lock survives commits and releases on disconnect/crash.
    # An interrupted row remains queued or running and is picked up on restart.
    with engine.connect() as gate:
        if not gate.scalar(text("SELECT pg_try_advisory_lock(hashtext(current_schema()),:key)"), {"key": WORKER_LOCK}):
            return False
        gate.commit()
        try:
            with engine.begin() as conn:
                job = pick(conn)
            if not job:
                return False
            try:
                if job["kind"] == "parse":
                    parse_file(job["id"])
                elif job["kind"] == "document":
                    index_file(job["kb"], job["id"])
                else:
                    rebuild(job["kb"])
            except Exception as exc:
                LOG.warning("knowledge %s %s failed (%s)", job["kind"], job["id"], type(exc).__name__)
                if isinstance(exc, ApiError):
                    error = exc.message
                elif isinstance(exc, httpx.HTTPError):
                    error = "Docling 服务暂时不可用或解析失败，请稍后重试"
                else:
                    error = "处理失败，请重试并检查服务日志"
                record_failure(job, error)
            return True
        finally:
            gate.execute(text("SELECT pg_advisory_unlock(hashtext(current_schema()),:key)"), {"key": WORKER_LOCK})
            gate.commit()


def main():
    logging.basicConfig(level=logging.INFO)
    next_cleanup = 0
    while True:
        try:
            if time.monotonic() >= next_cleanup:
                with engine.begin() as conn:
                    execute(conn, """
                        DELETE FROM kb_upload u WHERE created_at < now()-interval '1 day'
                        AND status IN ('ready','failed') AND NOT EXISTS
                        (SELECT 1 FROM kb_document d WHERE d.upload_id=u.id) AND NOT EXISTS
                        (SELECT 1 FROM agent_material m WHERE m.upload_id=u.id)
                    """)
                next_cleanup = time.monotonic() + 3600
            if not process_one():
                time.sleep(1)
        except Exception as exc:
            LOG.error("knowledge worker restarting poll (%s)", type(exc).__name__)
            time.sleep(3)


if __name__ == "__main__":
    main()
