"""Administrator-managed shares of the host budget and published CPU offerings."""
import os
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator
from typing import Annotated
from sqlalchemy import text

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.compute.lifecycle import CONTAINER_IMAGE, batch_timeout_seconds
from icosp.modules.identity.auth import current_session, require_admin

router = APIRouter(prefix="/compute")
POOL_LIST = """
    SELECT p.*, u.used_cpu, u.used_memory_mb, u.queued_count,
           u.request_cpu, u.request_memory_mb, s.spec_cpu, s.spec_memory_mb
    FROM compute_pool p
    CROSS JOIN LATERAL (
        SELECT coalesce(sum(cpu) FILTER (WHERE state='running'),0) AS used_cpu,
               coalesce(sum(memory_mb) FILTER (WHERE state='running'),0) AS used_memory_mb,
               count(*) FILTER (WHERE state='accepted') AS queued_count,
               coalesce(max(cpu),0) AS request_cpu, coalesce(max(memory_mb),0) AS request_memory_mb
        FROM compute_job WHERE pool_id=p.id AND state IN ('accepted','running')
    ) u
    CROSS JOIN LATERAL (
        SELECT coalesce(max(cpu),0) AS spec_cpu, coalesce(max(memory_mb),0) AS spec_memory_mb
        FROM compute_spec WHERE pool_id=p.id AND enabled
    ) s
"""
SPEC_LIST = """
    SELECT s.*, p.name pool_name, p.gpu_model FROM compute_spec s JOIN compute_pool p ON p.id=s.pool_id
"""


def clean_text(value: str) -> str:
    if any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError("名称或标识包含不可用字符")
    return value


CatalogText = Annotated[str, AfterValidator(clean_text)]


class Capacity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    name: CatalogText = Field(min_length=1, max_length=80)
    cpu: int = Field(ge=1, le=4096)
    memory_mb: int = Field(ge=32, le=16777216)
    enabled: bool = True


ProductText = Annotated[CatalogText, Field(min_length=1, max_length=80)]


class PoolCreate(Capacity):
    gpu_count: int = Field(default=0, ge=0, le=1024)
    gpu_model: CatalogText = Field(default="", max_length=80)


class Offering(Capacity):
    gpu_count: int = Field(default=0, ge=0, le=1024)
    cpu_type: ProductText = "通用 CPU"
    memory_type: ProductText = "系统内存"
    scenario: ProductText = "通用计算"
    pool_id: CatalogText = Field(min_length=1, max_length=64)


class CapacityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    name: CatalogText | None = Field(default=None, min_length=1, max_length=80)
    cpu: int | None = Field(default=None, ge=1, le=4096)
    memory_mb: int | None = Field(default=None, ge=32, le=16777216)
    enabled: bool | None = None

    @field_validator("*")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("字段不能为空")
        return value


class PoolPatch(CapacityPatch):
    gpu_count: int | None = Field(default=None, ge=0, le=1024)
    gpu_model: CatalogText | None = Field(default=None, max_length=80)
    draining: bool | None = None


class OfferingPatch(CapacityPatch):
    gpu_count: int | None = Field(default=None, ge=0, le=1024)
    cpu_type: ProductText | None = None
    memory_type: ProductText | None = None
    scenario: ProductText | None = None
    pool_id: CatalogText | None = Field(default=None, min_length=1, max_length=64)


def locked_catalog(conn, request):
    require_admin(conn, request)
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('icosp.compute.catalog'))"))


def locked_pool(conn, pool_id):
    row = conn.execute(text("SELECT * FROM compute_pool WHERE id=:id FOR UPDATE"), {"id": pool_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "POOL_NOT_FOUND", "资源池不存在")
    return dict(row)


def pool_details(row, *, admin):
    data = dict(row)
    running = {"cpu": data["used_cpu"], "memory_mb": data["used_memory_mb"]}
    request = {"cpu": data.pop("request_cpu"), "memory_mb": data.pop("request_memory_mb")}
    spec = {"cpu": data.pop("spec_cpu"), "memory_mb": data.pop("spec_memory_mb")}
    if admin:
        data["capacity_floor"] = {
            "cpu": max(1, running["cpu"], request["cpu"], spec["cpu"]),
            "memory_mb": max(32, running["memory_mb"], request["memory_mb"], spec["memory_mb"]),
            "running": running, "largest_request": request, "largest_spec": spec,
        }
    return data


def admin_pool(conn, pool_id):
    row = conn.execute(text(POOL_LIST + " WHERE p.id=:id"), {"id": pool_id}).mappings().one()
    return pool_details(row, admin=True)


@router.get("/pools")
def pools(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        rows = conn.execute(text(POOL_LIST + " WHERE p.enabled OR :admin ORDER BY p.name,p.id"),
                            {"admin": session["is_superadmin"]}).mappings().all()
    return success(request, {"items": [pool_details(row, admin=session["is_superadmin"]) for row in rows],
                             "batch_timeout_seconds": batch_timeout_seconds()})


@router.get("/specs")
def specs(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        rows = conn.execute(text(SPEC_LIST + """
            WHERE (p.enabled AND NOT p.draining AND s.enabled) OR :admin
            ORDER BY p.name,s.cpu,s.name,s.id
        """), {"admin": session["is_superadmin"]}).mappings().all()
    return success(request, {"items": [dict(row) for row in rows], "container_image": CONTAINER_IMAGE,
                             "batch_timeout_seconds": batch_timeout_seconds()})


def check_pool(conn, values, current=None):
    if conn.execute(text("SELECT 1 FROM compute_pool WHERE name=:name AND id<>:id"), values).first():
        raise ApiError(409, "DUPLICATE_NAME", "已有同名资源池")
    if values["gpu_count"] == 0 and values["gpu_model"]:
        raise ApiError(400, "GPU_UNAVAILABLE", "CPU 资源池不支持 GPU 型号")
    if current:
        if bool(values["gpu_count"]) != bool(current["gpu_count"]):
            raise ApiError(409, "POOL_TYPE_FIXED", "请为不同硬件类型新建资源池")
        biggest = conn.execute(text("SELECT max(gpu_count) FROM compute_spec WHERE pool_id=:id AND enabled"), values).scalar()
        if biggest and values["gpu_count"] < biggest:
            raise ApiError(409, "SPEC_EXCEEDS_POOL", f"已启用规格至少需要 {biggest} 张 GPU")
    if not values["gpu_count"] and values["enabled"] and (not current or not current["enabled"]
                              or any(values[key] > current[key] for key in ("cpu", "memory_mb"))):
        totals = conn.execute(text("""
            SELECT coalesce(sum(cpu),0) cpu,coalesce(sum(memory_mb),0) memory_mb
            FROM compute_pool WHERE enabled AND gpu_count=0 AND id<>:id
        """), values).mappings().one()
        max_cpu = int(os.getenv("ICOSP_LOCAL_BUDGET_CPU", "4"))
        max_mem = int(os.getenv("ICOSP_LOCAL_BUDGET_MEMORY_MB", "2048"))
        if totals["cpu"] + values["cpu"] > max_cpu or totals["memory_mb"] + values["memory_mb"] > max_mem:
            raise ApiError(409, "HOST_BUDGET_EXCEEDED", f"启用的资源池总额超过本机预算（{max_cpu} 核、{max_mem} MiB）")
    if current is None:
        return
    if not values["enabled"] and (current["queued_count"] or current["used_cpu"]):
        raise ApiError(409, "POOL_IN_USE", "此池还有排队、运行或释放中的作业。可选择停止接收，待作业全部结束后自动停用。")
    floor = current["capacity_floor"]
    if values["cpu"] < floor["cpu"] or values["memory_mb"] < floor["memory_mb"]:
        def pair(source):
            return f"{source['cpu']} 核 / {source['memory_mb']} MiB"

        job_limited = any(values[key] < max(floor["running"][key], floor["largest_request"][key])
                          for key in ("cpu", "memory_mb"))
        raise ApiError(409, "POOL_IN_USE" if job_limited else "SPEC_EXCEEDS_POOL",
                       f"最低容量为 {pair(floor)}。运行占用（含释放中）{pair(floor['running'])}，"
                       f"单个在途作业最大需求 {pair(floor['largest_request'])}，"
                       f"已启用规格最大需求 {pair(floor['largest_spec'])}。")


@router.post("/pools", status_code=201)
def create_pool(body: PoolCreate, request: Request):
    values = {"id": uuid4().hex, **body.model_dump()}
    with engine.begin() as conn:
        locked_catalog(conn, request)
        check_pool(conn, values)
        conn.execute(text("INSERT INTO compute_pool(id,name,cpu,memory_mb,enabled,gpu_count,gpu_model) VALUES(:id,:name,:cpu,:memory_mb,:enabled,:gpu_count,:gpu_model)"), values)
        pool = admin_pool(conn, values["id"])
    return success(request, pool)


@router.patch("/pools/{pool_id}")
def edit_pool(pool_id: str, body: PoolPatch, request: Request):
    with engine.begin() as conn:
        locked_catalog(conn, request)
        values = {**locked_pool(conn, pool_id), **body.model_dump(exclude_unset=True)}
        current = admin_pool(conn, pool_id)
        if body.draining is True and not values["enabled"]:
            raise ApiError(409, "POOL_DISABLED", "已停用的资源池无法停止接收。")
        if body.draining is False and body.enabled is None and not current["enabled"]:
            raise ApiError(409, "POOL_DISABLED", "资源池已停用，请重新启用以接收作业。")
        if not values["enabled"]:
            values["draining"] = False
        if values["draining"] and not current["queued_count"] and not current["used_cpu"]:
            values.update(enabled=False, draining=False)
        check_pool(conn, values, current)
        conn.execute(text("""
            UPDATE compute_pool SET name=:name,cpu=:cpu,memory_mb=:memory_mb,enabled=:enabled,
                                    draining=:draining,gpu_count=:gpu_count,gpu_model=:gpu_model WHERE id=:id
        """), values)
        pool = admin_pool(conn, pool_id)
    return success(request, pool)


def check_spec(conn, values):
    pool = locked_pool(conn, values["pool_id"])
    if pool["gpu_count"] and not values["gpu_count"]:
        values["gpu_count"] = 1
    if not pool["gpu_count"] and values["gpu_count"]:
        raise ApiError(400, "GPU_UNAVAILABLE", "所选资源池没有 GPU")
    if values["gpu_count"] > pool["gpu_count"]:
        raise ApiError(409, "SPEC_EXCEEDS_POOL", "GPU 卡数超出了资源池容量")
    if values["enabled"] and (values["cpu"] > pool["cpu"] or values["memory_mb"] > pool["memory_mb"]):
        raise ApiError(409, "SPEC_EXCEEDS_POOL", "规格超出了资源池容量")
    if conn.execute(text("SELECT 1 FROM compute_spec WHERE pool_id=:pool_id AND name=:name AND id<>:id"), values).first():
        raise ApiError(409, "DUPLICATE_NAME", "同一资源池内已有该名称的规格")


@router.post("/specs", status_code=201)
def create_spec(body: Offering, request: Request):
    values = {"id": uuid4().hex, **body.model_dump()}
    with engine.begin() as conn:
        locked_catalog(conn, request)
        check_spec(conn, values)
        conn.execute(text("""
            INSERT INTO compute_spec(id,pool_id,name,cpu,memory_mb,enabled,cpu_type,memory_type,scenario,gpu_count)
            VALUES(:id,:pool_id,:name,:cpu,:memory_mb,:enabled,:cpu_type,:memory_type,:scenario,:gpu_count)
        """), values)
    return success(request, values)


@router.patch("/specs/{spec_id}")
def edit_spec(spec_id: str, body: OfferingPatch, request: Request):
    with engine.begin() as conn:
        locked_catalog(conn, request)
        old = conn.execute(text("SELECT * FROM compute_spec WHERE id=:id"), {"id": spec_id}).mappings().one_or_none()
        if old is None:
            raise ApiError(404,"SPEC_NOT_FOUND","规格不存在")
        values = {**old, **body.model_dump(exclude_unset=True)}
        if values["pool_id"] != old["pool_id"]:
            raise ApiError(409, "SPEC_POOL_FIXED", "请在目标资源池新建规格，已有规格保留原归属")
        check_spec(conn,values)
        conn.execute(text("UPDATE compute_spec SET gpu_count=:gpu_count,cpu_type=:cpu_type,memory_type=:memory_type,scenario=:scenario,name=:name,cpu=:cpu,memory_mb=:memory_mb,enabled=:enabled WHERE id=:id"),values)
    return success(request,values)



@router.get("/pools/{pool_id}/allocations")
def allocations(pool_id: str, request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        if not conn.execute(text("SELECT 1 FROM compute_pool WHERE id=:id"), {"id": pool_id}).first():
            raise ApiError(404, "POOL_NOT_FOUND", "资源池不存在")
        rows = conn.execute(text("""
            SELECT j.id,j.name,u.login_name owner_name,j.kind,j.state,j.cpu,j.memory_mb,j.created_at,j.started_at,
                   j.expires_at,(j.state='running' AND j.stop_requested) AS releasing
            FROM compute_job j JOIN platform_user u ON u.id=j.owner_id
            WHERE j.pool_id=:id AND j.state IN ('accepted','running')
            ORDER BY (j.state='running') DESC,j.created_at,j.id
        """), {"id": pool_id}).mappings().all()
    return success(request, {"items": [dict(row) for row in rows]})


class ImageStatus(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    enabled: bool


@router.get("/images")
def images(request: Request):
    with engine.begin() as conn:
        session = current_session(conn, request)
        rows = conn.execute(text("""
            SELECT tag,family,version,enabled FROM compute_image
            WHERE enabled OR :admin ORDER BY family DESC,version
        """), {"admin": session["is_superadmin"]}).mappings().all()
    return success(request, {"items": [dict(row) for row in rows]})


@router.patch("/images/{tag}")
def set_image_status(tag: str, body: ImageStatus, request: Request):
    with engine.begin() as conn:
        require_admin(conn, request)
        row = conn.execute(text("""
            UPDATE compute_image SET enabled=:enabled WHERE tag=:tag RETURNING *
        """), {"tag": tag, "enabled": body.enabled}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "IMAGE_NOT_FOUND", "镜像版本不存在")
    return success(request, dict(row))
