"""Self-service group applications and administrative decisions."""
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import Field, field_validator, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session, require_admin
from icosp.modules.identity.management_routes import DirectoryPage, page_rows
from icosp.modules.identity.schemas import Input


router = APIRouter()
Status = Literal["pending", "approved", "rejected"]


class RequestPage(DirectoryPage):
    status: Status | None = None


class AdminPage(RequestPage):
    status: Status = "pending"


class JoinRequest(Input):
    kind: Literal["join"]
    group_id: str = Field(min_length=1, max_length=64)
    reason: str | None = Field(None, max_length=500)


class CreateRequest(Input):
    kind: Literal["create"]
    group_name: str = Field(min_length=1, max_length=128)
    reason: str | None = Field(None, max_length=500)

    @field_validator("group_name")
    @classmethod
    def clean_name(cls, name):
        if not name.strip():
            raise ValueError("组名不能为空")
        return name.strip()


class Decision(Input):
    decision: Literal["approve", "reject"]
    review_note: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def require_rejection_note(self):
        if self.decision == "reject" and not (self.review_note or "").strip():
            raise ApiError(400, "INVALID_FIELD", "请填写驳回理由", "review_note")
        return self


FIELDS = """r.id,r.kind,r.group_id,COALESCE(g.name,r.group_name) AS group_name,
    u.display_name AS applicant_name,u.login_name AS applicant_username,r.status,r.reason,r.review_note,r.created_at,r.reviewed_at"""
TABLES = """FROM group_request r JOIN platform_user u ON u.id=r.applicant_id
    LEFT JOIN user_group g ON g.id=r.group_id"""
SEARCH = """strpos(lower(COALESCE(g.name,r.group_name)),lower(:q))>0"""


def item(conn, request_id):
    row = conn.execute(text(f"SELECT {FIELDS} {TABLES} WHERE r.id=:id"),
                       {"id": request_id}).mappings().one()
    return dict(row)


@router.get("/me/group-directory")
def directory(request: Request, page: Annotated[DirectoryPage, Query()]):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        user_id = current_session(conn, request)["user_id"]
        columns = """g.id,g.name,
            EXISTS (SELECT 1 FROM group_member m WHERE m.group_id=g.id AND m.user_id=:user_id) AS is_member,
            EXISTS (SELECT 1 FROM group_request r WHERE r.group_id=g.id AND r.applicant_id=:user_id
                AND r.kind='join' AND r.status='pending') AS has_pending_request"""
        data = page_rows(conn, page, columns, "FROM user_group g WHERE strpos(lower(g.name),lower(:q))>0",
                         "g.name,g.id", user_id=user_id)
    return success(request, data)


@router.get("/me/group-requests")
def own_requests(request: Request, page: Annotated[RequestPage, Query()]):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        user_id = current_session(conn, request)["user_id"]
        filters = f"{TABLES} WHERE r.applicant_id=:applicant_id AND {SEARCH}"
        if page.status:
            filters += " AND r.status=:status"
        data = page_rows(conn, page, FIELDS, filters, "r.created_at DESC,r.id DESC",
                         applicant_id=user_id, status=page.status)
    return success(request, data)


@router.get("/admin/group-requests")
def admin_requests(request: Request, page: Annotated[AdminPage, Query()]):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        require_admin(conn, request)
        data = page_rows(conn, page, FIELDS, f"{TABLES} WHERE r.status=:status AND {SEARCH}",
                         "r.created_at DESC,r.id DESC", status=page.status)
    return success(request, data)


@router.post("/me/group-requests", status_code=201)
def submit(body: Annotated[JoinRequest | CreateRequest, Field(discriminator="kind")], request: Request):
    request_id = uuid4().hex
    with engine.begin() as conn:
        user_id = current_session(conn, request)["user_id"]
        conn.execute(text("SELECT id FROM platform_user WHERE id=:id FOR UPDATE"), {"id": user_id})
        current_session(conn, request)
        group_id = None
        if isinstance(body, JoinRequest):
            group_id = body.group_id
            group_name = conn.execute(text("SELECT name FROM user_group WHERE id=:id FOR UPDATE"),
                                      {"id": group_id}).scalar_one_or_none()
            if group_name is None:
                raise ApiError(404, "GROUP_NOT_FOUND", "用户组不存在")
            member = conn.execute(text("SELECT 1 FROM group_member WHERE group_id=:gid AND user_id=:uid"),
                                  {"gid": group_id, "uid": user_id}).scalar()
            if member:
                raise ApiError(409, "ALREADY_MEMBER", "您已加入该用户组")
        else:
            group_name = body.group_name
            exists = conn.execute(text("SELECT 1 FROM user_group WHERE lower(name)=lower(:name)"),
                                  {"name": group_name}).scalar()
            if exists:
                raise ApiError(409, "GROUP_NAME_TAKEN", "此用户组名称已被使用", "group_name")
        params = {"id": request_id, "uid": user_id, "gid": group_id, "name": group_name,
                  "kind": body.kind, "reason": (body.reason or "").strip() or None}
        inserted = conn.execute(text("""
            INSERT INTO group_request (id,applicant_id,kind,group_id,group_name,reason)
            VALUES (:id,:uid,:kind,:gid,:name,:reason) ON CONFLICT DO NOTHING RETURNING id
        """), params).scalar()
        if not inserted:
            raise ApiError(409, "REQUEST_PENDING", "相同申请正在等待审核")
        data = item(conn, request_id)
    return success(request, data)


@router.post("/admin/group-requests/{request_id}/review")
def review(request_id: str, body: Decision, request: Request):
    with engine.begin() as conn:
        actor = require_admin(conn, request)["user_id"]
        applicant = conn.execute(text("SELECT applicant_id FROM group_request WHERE id=:id"),
                                 {"id": request_id}).scalar_one_or_none()
        if applicant is None:
            raise ApiError(404, "REQUEST_NOT_FOUND", "申请不存在")
        # Match user enable/disable lock order. Recheck access after a concurrent status change.
        users = dict(conn.execute(text("""
            SELECT id,enabled FROM platform_user WHERE id IN (:actor,:applicant) ORDER BY id FOR UPDATE
        """), {"actor": actor, "applicant": applicant}).all())
        require_admin(conn, request)
        row = conn.execute(text("""
            SELECT kind,group_id,group_name,status FROM group_request WHERE id=:id FOR UPDATE
        """), {"id": request_id}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "REQUEST_NOT_FOUND", "申请不存在")
        if row["status"] != "pending":
            raise ApiError(409, "REQUEST_REVIEWED", "此申请已审核")
        group_id = row["group_id"]
        approved = body.decision == "approve"
        if approved:
            if not users.get(applicant):
                raise ApiError(409, "USER_DISABLED", "申请人已停用，无法通过申请")
            if row["kind"] == "create":
                group_id = conn.execute(text("""
                    INSERT INTO user_group (id,name) VALUES (:id,:name)
                    ON CONFLICT (lower(name)) DO NOTHING RETURNING id
                """), {"id": uuid4().hex, "name": row["group_name"]}).scalar_one_or_none()
                if group_id is None:
                    raise ApiError(409, "GROUP_NAME_TAKEN", "此用户组名称已被使用")
            elif not conn.execute(text("SELECT id FROM user_group WHERE id=:id FOR UPDATE"),
                                  {"id": group_id}).scalar():
                raise ApiError(409, "GROUP_NOT_FOUND", "申请加入的用户组已不存在")
            conn.execute(text("""
                INSERT INTO group_member (group_id,user_id) VALUES (:gid,:uid) ON CONFLICT DO NOTHING
            """), {"gid": group_id, "uid": applicant})
        conn.execute(text("""
            UPDATE group_request SET status=:status,group_id=:gid,review_note=:note,
                reviewer_id=:actor,reviewed_at=clock_timestamp() WHERE id=:id
        """), {"status": "approved" if approved else "rejected", "gid": group_id,
               "note": (body.review_note or "").strip() or None, "actor": actor, "id": request_id})
        data = item(conn, request_id)
    return success(request, data)
