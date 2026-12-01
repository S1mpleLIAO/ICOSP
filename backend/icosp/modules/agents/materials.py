"""Reusable declarative skills and private reference documents for Agent drafts."""
from io import BytesIO
from pathlib import PurePosixPath
import re
import stat
from typing import Annotated, Literal
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
import zlib

from fastapi import APIRouter, Form, Request, UploadFile
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session
from .knowledge import service as knowledge

router = APIRouter(prefix="/agent-materials")
Kind = Literal["skills", "files"]
Scope = Annotated[Literal["private", "shared"], Form()]
MIB = 1024 * 1024
MAX_SKILL_BYTES = 65536
MAX_BINDINGS = 16
VISIBLE = "(m.scope='shared' OR m.owner_id=:owner)"
SOURCE = "agent_material m LEFT JOIN kb_upload u ON u.id=m.upload_id"
FIELDS = """m.id,m.name,m.description,m.filename,m.scope,m.created_at,
    coalesce(u.status,'ready') AS status,u.error,
    ((coalesce(m.owner_id=:owner,false) OR (m.scope='shared' AND :admin))
      AND NOT EXISTS (SELECT FROM agent_app_material b WHERE b.material_id=m.id)) AS can_delete"""
CONTENT = """coalesce(m.content, (SELECT string_agg(s.value->>'text',E'\\n\\n' ORDER BY s.ordinality)
    FROM jsonb_array_elements(u.sections) WITH ORDINALITY s))"""


def missing():
    return ApiError(404, "AGENT_MATERIAL_NOT_FOUND", "素材不存在或无权访问")


def read_utf8(raw):
    try:
        value = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ApiError(422, "MATERIAL_ENCODING", "文本文件请使用 UTF-8 编码") from None
    if "\x00" in value or not value.strip():
        raise ApiError(422, "MATERIAL_TEXT_INVALID", "文件须包含有效的文本内容")
    return value


def metadata(front, field):
    match = re.search(r"^" + field + r":[ \t]*(.*)$", front, re.M)
    if not match:
        return ""
    value = match.group(1).strip()
    if value in {">", "|", ">-", "|-", ">+", "|+"}:
        lines = []
        for line in front[match.end():].splitlines()[1:]:
            if line and not line[0].isspace():
                break
            lines.append(line.strip())
        return " ".join(lines).strip()
    return value.strip("'\"")


def skill_manifest(filename, original):
    if filename.casefold() == "skill.md":
        raw = original
    elif filename.lower().endswith(".zip"):
        try:
            with ZipFile(BytesIO(original)) as archive:
                entries = archive.infolist()
                if len(entries) > 256 or sum(item.file_size for item in entries) > 20 * MIB:
                    raise ApiError(413, "SKILL_ARCHIVE_SIZE", "Skill 压缩包最多 256 项，解压后不超过 20 MiB")
                manifests = []
                for item in entries:
                    path = PurePosixPath(item.filename)
                    if (path.is_absolute() or ".." in path.parts or "\\" in item.filename
                            or re.match(r"^[a-zA-Z]:", item.filename) or item.flag_bits & 1
                            or stat.S_ISLNK(item.external_attr >> 16)):
                        raise ApiError(400, "SKILL_ARCHIVE_INVALID", "压缩包不能含绝对路径、上级路径、符号链接或加密条目")
                    if not item.is_dir() and path.name.casefold() == "skill.md":
                        manifests.append(item)
                if len(manifests) != 1:
                    raise ApiError(400, "SKILL_MANIFEST_REQUIRED", "压缩包中须包含一个 SKILL.md")
                if manifests[0].file_size > MAX_SKILL_BYTES:
                    raise ApiError(413, "SKILL_SIZE", "SKILL.md 不能超过 64 KiB")
                with archive.open(manifests[0]) as stream:
                    raw = stream.read(MAX_SKILL_BYTES + 1)
        except (BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, ValueError, zlib.error):
            raise ApiError(400, "SKILL_ARCHIVE_INVALID", "无法读取 Skill 压缩包") from None
    else:
        raise ApiError(400, "SKILL_FORMAT", "请上传 SKILL.md 或包含该文件的 ZIP")
    if len(raw) > MAX_SKILL_BYTES:
        raise ApiError(413, "SKILL_SIZE", "SKILL.md 不能超过 64 KiB")
    document = read_utf8(raw)
    header = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", document, re.S)
    front = header.group(1) if header else ""
    content = document[header.end():].strip() if header else document.strip()
    if not content:
        raise ApiError(422, "SKILL_EMPTY", "SKILL.md 缺少指令正文")
    heading = re.search(r"^#\s+(.+)$", content, re.M)
    fallback = next((line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")), "")
    name = metadata(front, "name") or (heading.group(1) if heading else PurePosixPath(filename).stem)
    return name[:255], (metadata(front, "description") or fallback)[:1000], content


def arguments(session, kind):
    return {"owner": session["user_id"], "admin": session["is_superadmin"], "kind": kind}


def item(conn, params, *, detail=False):
    extra = f",{CONTENT} AS content" if detail else ""
    row = conn.execute(text(f"SELECT {FIELDS}{extra} FROM {SOURCE} WHERE m.id=:id AND m.kind=:kind AND {VISIBLE}"),
                       params).mappings().one_or_none()
    if row is None:
        raise missing()
    return dict(row)


@router.get("/{kind}")
def list_materials(kind: Kind, request: Request):
    with engine.connect() as conn:
        params = arguments(current_session(conn, request), kind)
        rows = conn.execute(text(f"""
            SELECT {FIELDS} FROM {SOURCE} WHERE m.kind=:kind AND {VISIBLE} ORDER BY m.created_at DESC,m.id
        """), params).mappings()
        return success(request, {"items": [dict(row) for row in rows]})


@router.post("/{kind}")
def upload_material(kind: Kind, request: Request, file: UploadFile, scope: Scope = "private"):
    with engine.begin() as conn:
        params = arguments(current_session(conn, request), kind)
        if scope == "shared":
            if kind == "files":
                raise ApiError(400, "AGENT_FILE_PRIVATE", "附件仅支持个人可见")
            if not params["admin"]:
                raise ApiError(403, "FORBIDDEN", "仅平台管理员可以上传共享 Skill")
        filename = PurePosixPath((file.filename or "").replace("\\", "/")).name.strip()
        if not 1 <= len(filename) <= 255 or any(ord(ch) < 32 for ch in filename):
            raise ApiError(400, "MATERIAL_FILENAME", "文件名无效")
        limit = (2 if kind == "skills" else 20) * MIB
        raw = file.file.read(limit + 1)
        if not raw or len(raw) > limit:
            raise ApiError(413, "MATERIAL_SIZE", f"请选择非空文件，大小不能超过 {limit // MIB} MiB")
        suffix = PurePosixPath(filename).suffix.lower()
        upload_id = None
        if kind == "skills":
            name, description, content = skill_manifest(filename, raw)
        elif suffix in {".txt", ".md"}:
            name, description, content = filename, "", read_utf8(raw)
            if len(content) > 4_000_000:
                raise ApiError(413, "MATERIAL_SIZE", "附件正文不能超过四百万字")
        elif suffix in {".pdf", ".docx"}:
            name, description, content = filename, "", None
            upload_id = knowledge.enqueue_upload(conn, params["owner"], filename, raw)
        else:
            raise ApiError(400, "MATERIAL_FORMAT", "附件支持 PDF、DOCX、Markdown 和 TXT")
        params["id"] = uuid4().hex
        conn.execute(text("""
            INSERT INTO agent_material(id,kind,name,filename,description,content,upload_id,scope,owner_id)
            VALUES (:id,:kind,:name,:filename,:description,:content,:upload,:scope,:owned_by)
        """), {**params, "name": name, "filename": filename, "description": description, "content": content,
               "upload": upload_id, "scope": scope, "owned_by": params["owner"] if scope == "private" else None})
        return success(request, item(conn, params))


@router.get("/{kind}/{material_id}")
def material_detail(kind: Kind, material_id: str, request: Request):
    with engine.connect() as conn:
        params = arguments(current_session(conn, request), kind)
        return success(request, item(conn, {**params, "id": material_id}, detail=True))


@router.delete("/{kind}/{material_id}")
def delete_material(kind: Kind, material_id: str, request: Request):
    with engine.begin() as conn:
        params = {**arguments(current_session(conn, request), kind), "id": material_id}
        row = conn.execute(text(f"""
            SELECT m.scope FROM agent_material m WHERE m.kind=:kind AND m.id=:id AND {VISIBLE} FOR UPDATE
        """), params).mappings().one_or_none()
        if row is None:
            raise missing()
        if row["scope"] == "shared" and not params["admin"]:
            raise ApiError(403, "FORBIDDEN", "仅平台管理员可以删除共享 Skill")
        if conn.scalar(text("SELECT EXISTS(SELECT FROM agent_app_material WHERE material_id=:id)"), params):
            raise ApiError(409, "MATERIAL_IN_USE", "素材已绑定 Agent，请先解除绑定")
        conn.execute(text("DELETE FROM agent_material WHERE id=:id"), params)
        # The converter cleans up unused uploads after it finishes parsing them.
        return success(request, {"id": material_id})


@router.post("/files/{material_id}/retry")
def retry_file(material_id: str, request: Request):
    with engine.begin() as conn:
        params = {**arguments(current_session(conn, request), "files"), "id": material_id}
        item(conn, params)
        updated = conn.execute(text("""
            UPDATE kb_upload u SET status='queued',error=NULL,task_id=NULL FROM agent_material m
            WHERE m.id=:id AND m.upload_id=u.id AND m.owner_id=:owner AND u.status='failed'
        """), params)
        if not updated.rowcount:
            raise ApiError(409, "MATERIAL_RETRY_INVALID", "仅解析失败的附件可以重试")
        return success(request, item(conn, params))


def bind(conn, owner, draft_id, draft_kind, kind, ids):
    if ids and draft_kind != "agent":
        raise ApiError(400, "AGENT_REQUIRED", "只有 Agent 草稿可以关联 Skill 和文件")
    params = {"owner": owner, "draft": draft_id, "kind": kind, "ids": sorted(set(ids))}
    if len(params["ids"]) > MAX_BINDINGS:
        raise ApiError(400, "MATERIAL_LIMIT", f"每个 Agent 最多关联 {MAX_BINDINGS} 个 Skill 和 {MAX_BINDINGS} 个文件")
    rows = conn.execute(text(f"""
        SELECT m.id,coalesce(u.status,'ready') status FROM {SOURCE}
        WHERE m.kind=:kind AND m.id=ANY(:ids) AND {VISIBLE} ORDER BY m.id FOR KEY SHARE OF m
    """), params).mappings().all()
    if len(rows) != len(params["ids"]):
        raise ApiError(400, "INVALID_AGENT_MATERIAL", "所选素材不存在或无权访问")
    if any(row["status"] != "ready" for row in rows):
        raise ApiError(409, "AGENT_MATERIAL_PENDING", "请等待文件解析完成后再绑定")
    conn.execute(text("""
        DELETE FROM agent_app_material b USING agent_material m
        WHERE b.app_id=:draft AND b.material_id=m.id AND m.kind=:kind
    """), params)
    if rows:
        conn.execute(text("INSERT INTO agent_app_material(app_id,material_id) VALUES (:draft,:id)"),
                     [{"draft": draft_id, "id": row["id"]} for row in rows])


BOUND = f"""JOIN agent_app_material b ON b.material_id=m.id JOIN agent_app a ON a.id=b.app_id
    WHERE b.app_id=:draft AND a.owner_id=:owner AND a.kind='agent' AND {VISIBLE}"""


def bindings(conn, owner, draft_id):
    rows = conn.execute(text(f"""
        SELECT m.kind,m.id,m.name,left(m.description,320) AS description FROM agent_material m {BOUND}
        ORDER BY m.name,m.id
    """), {"owner": owner, "draft": draft_id}).mappings()
    result = {"skills": [], "files": []}
    for row in rows:
        result[row["kind"]].append({field: row[field] for field in ("id", "name", "description")})
    return result


def context(conn, owner, draft_id):
    rows = conn.execute(text(f"""
        SELECT id,name,kind,CASE WHEN kind='skills' THEN body ELSE left(body,16000) END AS content,
               char_length(body) AS total_chars FROM (
            SELECT m.id,m.name,m.kind,{CONTENT} AS body FROM {SOURCE} {BOUND}
        ) src ORDER BY id
    """), {"owner": owner, "draft": draft_id}).mappings()
    result = {"skills": [], "files": []}
    for row in rows:
        entry = dict(row)
        kind = entry.pop("kind")
        entry["truncated"] = len(entry["content"]) < entry["total_chars"]
        result[kind].append(entry)
    return result


def read_material(conn, owner, draft_id, kind, material_id, offset, limit):
    if type(offset) is not int or not 0 <= offset <= 20 * MIB or type(limit) is not int or not 1 <= limit <= 16000:
        raise ApiError(400, "MATERIAL_RANGE", "素材读取范围无效")
    row = conn.execute(text(f"""
        WITH selected AS MATERIALIZED (
            SELECT m.id,m.name,{CONTENT} AS body FROM {SOURCE} {BOUND} AND m.id=:id AND m.kind=:kind
        )
        SELECT id,name,substr(body,:start,:length) AS content,char_length(body) AS total_chars FROM selected
    """), {"owner": owner, "draft": draft_id, "kind": kind, "id": material_id, "start": offset+1,
           "length": limit}).mappings().one_or_none()
    if row is None:
        raise missing()
    return {**row, "offset": offset, "truncated": offset + len(row["content"]) < row["total_chars"]}


def read_file(conn, owner, draft_id, file_id, offset=0, limit=8000):
    return read_material(conn, owner, draft_id, "files", file_id, offset, limit)


def read_skill(conn, owner, draft_id, skill_id, offset=0, limit=8000):
    return read_material(conn, owner, draft_id, "skills", skill_id, offset, limit)
