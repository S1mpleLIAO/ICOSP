from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Path as PathParam, Query, Request, UploadFile

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from . import service
from .content import chunks
from .schemas import AddDocuments, Chunking, Create, Edit, Retrieve, Toggle
from .search import context, retrieve


router = APIRouter(prefix="/knowledge-bases")
MAX_BYTES = 20 * 1024 * 1024


def owner(conn, request):
    return current_session(conn, request)["user_id"]


@router.post("/uploads")
def new_upload(request: Request, file: UploadFile):
    with engine.begin() as conn:
        user = owner(conn, request)
        name = Path((file.filename or "").replace("\\", "/")).name.strip()
        if (not 1 <= len(name) <= 255 or any(ord(ch) < 32 for ch in name)
                or Path(name).suffix.lower() not in {".pdf", ".docx", ".md", ".txt"}):
            raise ApiError(400, "KNOWLEDGE_FILE_FORMAT", "请上传 PDF、DOCX、Markdown 或 TXT 文件")
        original = file.file.read(MAX_BYTES + 1)
        if len(original) > MAX_BYTES:
            raise ApiError(413, "KNOWLEDGE_FILE_SIZE", "单个文件不能超过 20 MiB")
        if not original:
            raise ApiError(400, "KNOWLEDGE_EMPTY_FILE", "文件为空")
        key = uuid4().hex
        service.execute(conn, """
            INSERT INTO kb_upload(id,owner_id,filename,original,status) VALUES (:id,:owner,:name,:original,'queued')
        """, id=key, owner=user, name=name, original=original)
        return success(request, service.upload(conn, user, key))


@router.get("/uploads/{upload_id}")
def get_upload(upload_id: str, request: Request):
    with engine.connect() as conn:
        return success(request, service.upload(conn, owner(conn, request), upload_id))


@router.post("/uploads/{upload_id}/retry")
def retry_upload(upload_id: str, request: Request):
    with engine.begin() as conn:
        user = owner(conn, request)
        service.upload(conn, user, upload_id)
        row = service.one(conn, """
            UPDATE kb_upload SET status='queued',error=NULL,task_id=NULL WHERE id=:id AND status='failed'
            RETURNING id,filename,status,error
        """, id=upload_id)
        if row is None:
            raise ApiError(409, "KNOWLEDGE_RETRY_INVALID", "仅解析失败的文件可以重试")
        return success(request, row)


@router.post("/uploads/{upload_id}/preview")
def preview(upload_id: str, body: Chunking, request: Request):
    with engine.connect() as conn:
        item = service.upload(conn, owner(conn, request), upload_id, preview=True)
    if item["status"] != "ready":
        raise ApiError(409, "KNOWLEDGE_PARSE_PENDING", item["error"] or "请等待文档解析完成")
    result = chunks(item["sections"], **body.model_dump())
    return success(request, {"chunk_count": len(result), "chunks": result[:20]})


@router.get("")
def list_bases(request: Request):
    with engine.connect() as conn:
        return success(request, {"items": service.many(conn, service.DETAIL + " ORDER BY k.updated_at DESC,k.id",
                                                       owner=owner(conn, request))})


@router.post("")
def create_base(body: Create, request: Request):
    with engine.begin() as conn:
        return success(request, service.create(conn, owner(conn, request), body))


@router.get("/{kb_id}")
def get_base(kb_id: str, request: Request):
    with engine.connect() as conn:
        return success(request, service.detail(conn, owner(conn, request), kb_id))


@router.patch("/{kb_id}")
def edit_base(kb_id: str, body: Edit, request: Request):
    with engine.begin() as conn:
        return success(request, service.edit(conn, owner(conn, request), kb_id, body))


@router.post("/{kb_id}/documents")
def add(kb_id: str, body: AddDocuments, request: Request):
    with engine.begin() as conn:
        user = owner(conn, request)
        service.ensure_idle(service.owned(conn, user, kb_id, lock=True))
        service.attach(conn, user, kb_id, body)
        return success(request, service.detail(conn, user, kb_id))


@router.patch("/{kb_id}/documents/{doc_id}")
def toggle(kb_id: str, doc_id: str, body: Toggle, request: Request):
    with engine.begin() as conn:
        service.owned(conn, owner(conn, request), kb_id, lock=True)
        service.execute(conn, "UPDATE kb_document SET enabled=:enabled WHERE kb_id=:kb AND id=:id",
                        enabled=body.enabled, kb=kb_id, id=doc_id)
        return success(request, service.get_document(conn, kb_id, doc_id))


@router.post("/{kb_id}/documents/{doc_id}/retry")
def retry(kb_id: str, doc_id: str, request: Request):
    with engine.begin() as conn:
        service.ensure_idle(service.owned(conn, owner(conn, request), kb_id, lock=True))
        service.get_document(conn, kb_id, doc_id)
        row = service.one(conn, """
            UPDATE kb_document SET status='queued',error=NULL,processed_chunks=0 WHERE kb_id=:kb AND id=:id AND status='failed'
            RETURNING id
        """, kb=kb_id, id=doc_id)
        if row is None:
            raise ApiError(409, "KNOWLEDGE_RETRY_INVALID", "仅索引失败的文档可以重试")
        return success(request, service.get_document(conn, kb_id, doc_id))


@router.post("/{kb_id}/retrieve")
def search(kb_id: str, body: Retrieve, request: Request):
    # Retain the active generation across query embedding and the final ranking.
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        kb = service.owned(conn, owner(conn, request), kb_id)
        return success(request, retrieve(conn, kb, body))


@router.get("/{kb_id}/documents/{doc_id}/chunks/{position}/context")
def chunk_context(kb_id: str, doc_id: str, position: Annotated[int, PathParam(ge=1, le=10000)],
                  generation: Annotated[str, Query(min_length=1, max_length=64)], request: Request):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        kb = service.owned(conn, owner(conn, request), kb_id)
        return success(request, context(conn, kb, doc_id, position, generation))
