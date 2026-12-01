"""Platform user directory and user groups. Members receive no role through a group."""
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import require_admin
from icosp.modules.identity.schemas import Input

router = APIRouter()


class DirectoryPage(BaseModel):
    q: str = Field(default="", max_length=254)
    page: int = Field(default=1, ge=1, le=2_147_483_647)
    page_size: int = Field(default=20, ge=1, le=100)

    @field_validator("q")
    @classmethod
    def clean_query(cls, value):
        if "\x00" in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
            raise ValueError("查询含无效字符")
        return value.strip()


class UserStatus(Input):
    enabled: bool


class GroupName(Input):
    name: str = Field(min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def nonempty(cls, name):
        if not name.strip():
            raise ValueError("组名不能为空")
        return name.strip()


USER_COLUMNS = "u.id, u.login_name AS username, u.display_name, c.email_key AS email, u.enabled"
USER_TABLES = "FROM platform_user u LEFT JOIN local_credential c ON c.user_id = u.id"
USER_SEARCH = """(strpos(lower(u.login_name), lower(:q)) > 0
    OR strpos(lower(u.display_name), lower(:q)) > 0 OR strpos(lower(c.email_key), lower(:q)) > 0)"""
GROUP_COLUMNS = "g.id, g.name, (SELECT count(*) FROM group_member m WHERE m.group_id=g.id) AS member_count"


def page_rows(conn, page, columns, source, ordering, **params):
    # Only module-owned SQL fragments are interpolated; client values are bound.
    values = {"q": page.q, "limit": page.page_size, "offset": (page.page - 1) * page.page_size, **params}
    total = conn.execute(text(f"SELECT count(*) {source}"), values).scalar_one()
    rows = conn.execute(text(f"SELECT {columns} {source} ORDER BY {ordering} LIMIT :limit OFFSET :offset"),
                        values).mappings()
    return {"items": [dict(row) for row in rows], "total": total, "page": page.page, "page_size": page.page_size}


def group_details(conn, group_id):
    row = conn.execute(text(f"SELECT {GROUP_COLUMNS} FROM user_group g WHERE g.id=:id"),
                       {"id": group_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "GROUP_NOT_FOUND", "用户组不存在")
    return dict(row)


@router.get("/users")
def list_users(request: Request, page: Annotated[DirectoryPage, Query()]):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        require_admin(conn, request)
        data = page_rows(conn, page, USER_COLUMNS, f"{USER_TABLES} WHERE {USER_SEARCH}", "u.login_name,u.id")
    return success(request, data)


@router.patch("/users/{user_id}")
def set_status(user_id: str, body: UserStatus, request: Request):
    with engine.begin() as conn:
        actor = require_admin(conn, request)["user_id"]
        if actor == user_id and not body.enabled:
            raise ApiError(409, "SELF_DISABLE", "无法停用当前登录的管理员账户")
        # Order row locks and recheck the actor if another administrator disabled them while waiting.
        users = dict(conn.execute(text("""
            SELECT id, enabled FROM platform_user WHERE id IN (:actor,:id) ORDER BY id FOR UPDATE
        """), {"actor": actor, "id": user_id}).all())
        require_admin(conn, request)
        if user_id not in users:
            raise ApiError(404, "USER_NOT_FOUND", "用户不存在")
        if users[user_id] != body.enabled:
            params = {"id": user_id, "enabled": body.enabled}
            conn.execute(text("UPDATE platform_user SET enabled=:enabled,updated_at=now() WHERE id=:id"), params)
            if not body.enabled:
                conn.execute(text("UPDATE local_credential SET credential_rev=credential_rev+1 WHERE user_id=:id"), params)
                conn.execute(text("""UPDATE auth_challenge SET revoked_at=now()
                    WHERE user_id=:id AND revoked_at IS NULL AND used_at IS NULL"""), params)
                conn.execute(text("UPDATE login_session SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"), params)
        row = conn.execute(text(f"SELECT {USER_COLUMNS} {USER_TABLES} WHERE u.id=:id"), {"id": user_id}).mappings().one()
    return success(request, dict(row))


@router.get("/groups")
def list_groups(request: Request, page: Annotated[DirectoryPage, Query()]):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        require_admin(conn, request)
        data = page_rows(conn, page, GROUP_COLUMNS,
                         "FROM user_group g WHERE strpos(lower(g.name), lower(:q)) > 0", "g.name,g.id")
    return success(request, data)


@router.post("/groups", status_code=201)
def create_group(body: GroupName, request: Request):
    group_id = uuid4().hex
    with engine.begin() as conn:
        require_admin(conn, request)
        created = conn.execute(text("""INSERT INTO user_group (id,name) VALUES (:id,:name)
            ON CONFLICT (lower(name)) DO NOTHING RETURNING id"""), {"id": group_id, "name": body.name}).scalar()
        if created is None:
            raise ApiError(409, "GROUP_NAME_TAKEN", "此用户组名称已被使用", "name")
    return success(request, {"id": group_id, "name": body.name, "member_count": 0})


@router.get("/groups/{group_id}")
def read_group(group_id: str, request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        row = group_details(conn, group_id)
    return success(request, row)


@router.patch("/groups/{group_id}")
def rename_group(group_id: str, body: GroupName, request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        try:
            changed = conn.execute(text("UPDATE user_group SET name=:name,updated_at=now() WHERE id=:id RETURNING id"),
                                   {"name": body.name, "id": group_id}).scalar()
        except IntegrityError as exc:
            if exc.orig.diag.constraint_name != "uq_user_group_name":
                raise
            raise ApiError(409, "GROUP_NAME_TAKEN", "此用户组名称已被使用", "name") from exc
        if changed is None:
            raise ApiError(404, "GROUP_NOT_FOUND", "用户组不存在")
        row = group_details(conn, group_id)
    return success(request, row)


@router.get("/groups/{group_id}/members")
def list_members(group_id: str, request: Request, page: Annotated[DirectoryPage, Query()]):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        require_admin(conn, request)
        group_details(conn, group_id)
        data = page_rows(conn, page, USER_COLUMNS,
                         f"{USER_TABLES} JOIN group_member m ON m.user_id=u.id WHERE m.group_id=:gid AND {USER_SEARCH}",
                         "u.login_name,u.id", gid=group_id)
    return success(request, data)


@router.put("/groups/{group_id}/members/{user_id}")
@router.delete("/groups/{group_id}/members/{user_id}")
def set_membership(group_id: str, user_id: str, request: Request):
    add = request.method == "PUT"
    with engine.begin() as conn:
        require_admin(conn, request)
        group_details(conn, group_id)
        if not conn.execute(text("SELECT id FROM platform_user WHERE id=:id"), {"id": user_id}).scalar():
            raise ApiError(404, "USER_NOT_FOUND", "用户不存在")
        sql = ("INSERT INTO group_member (group_id,user_id) VALUES (:group_id,:user_id) ON CONFLICT DO NOTHING"
               if add else "DELETE FROM group_member WHERE group_id=:group_id AND user_id=:user_id")
        conn.execute(text(sql), {"group_id": group_id, "user_id": user_id})
    return success(request, {"group_id": group_id, "user_id": user_id, "member": add})
