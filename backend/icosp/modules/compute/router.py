"""Owner-scoped local CPU job submission, history and logs."""
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.modules.compute.catalog import CatalogText, router as catalog_router
from icosp.core.errors import ApiError, success
from icosp.modules.identity.auth import current_session


router = APIRouter()
router.include_router(catalog_router)
JOB_FIELDS = """id,name,kind,input_limit AS "limit",state,executor,
                created_at,started_at,ended_at,result,error,pool_id,spec_id,spec_name,cpu,memory_mb,template,stop_requested"""


class JobSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["prime_count", "slurm", "container"]
    spec_id: CatalogText = Field(default="local-1c", min_length=1, max_length=64)
    template: Literal["prime_count", "cpu_benchmark", "container"] = "prime_count"
    limit: int = Field(default=100000, ge=1000, le=5_000_000)

    @model_validator(mode="after")
    def workload(self):
        if self.kind == "container":
            if "limit" in self.model_fields_set or ("template" in self.model_fields_set and self.template != "container"):
                raise ValueError("容器使用固定运行镜像")
            self.template = "container"
        elif self.template == "container" or (self.kind == "prime_count" and self.template != "prime_count"):
            raise ValueError("作业模板不匹配")
        if self.kind != "prime_count" and "spec_id" not in self.model_fields_set:
            raise ValueError("请选择资源规格")
        return self

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        name = value.strip()
        if not name or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name):
            raise ValueError("作业名称无效")
        return name


def lookup_job(conn, owner_id, job_id):
    job = conn.execute(text(f"""
        SELECT {JOB_FIELDS} FROM compute_job WHERE id=:id AND owner_id=:owner
    """), {"id": job_id, "owner": owner_id}).mappings().one_or_none()
    if job is None:
        raise ApiError(404, "JOB_NOT_FOUND", "作业不存在")
    return dict(job)


@router.post("/jobs", status_code=202)
def submit_job(body: JobSubmission, request: Request, response: Response,
               submit_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
    if not submit_key.strip() or any(ord(c) < 32 or ord(c) == 127 for c in submit_key):
        raise ApiError(400, "INVALID_FIELD", "请提供有效的提交键", "Idempotency-Key")
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        # Serialize submissions for this owner and recheck authentication after waiting.
        conn.execute(text("SELECT id FROM platform_user WHERE id=:id FOR NO KEY UPDATE"), {"id": owner})
        current_session(conn, request)
        params = {"owner": owner, "key": submit_key}
        existing = conn.execute(text(f"""
            SELECT {JOB_FIELDS} FROM compute_job WHERE owner_id=:owner AND submit_key=:key
        """), params).mappings().one_or_none()
        if existing is not None:
            if (existing["name"], existing["kind"], existing["limit"], existing["spec_id"], existing["template"]) != (body.name, body.kind, body.limit, body.spec_id, body.template):
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该提交键已用于其他作业参数")
            response.status_code = 200
            return success(request, dict(existing))
        active = conn.execute(text("""
            SELECT count(*) FROM compute_job WHERE owner_id=:owner AND state IN ('accepted','running')
        """), params).scalar_one()
        if active >= 8:
            raise ApiError(429, "QUOTA_EXCEEDED", "已有 8 个未结束作业，请在作业结束后重试")
        # Every catalog writer takes the pool lock before touching its offerings.
        pool = conn.execute(text("""
            SELECT p.id FROM compute_pool p WHERE p.enabled AND p.id=(
                SELECT pool_id FROM compute_spec WHERE id=:spec_id
            ) FOR SHARE
        """), {"spec_id": body.spec_id}).scalar_one_or_none()
        spec = conn.execute(text("""
            SELECT * FROM compute_spec WHERE id=:spec_id AND pool_id=:pool AND enabled FOR SHARE
        """), {"spec_id": body.spec_id, "pool": pool}).mappings().one_or_none()
        if spec is None:
            raise ApiError(409, "SPEC_UNAVAILABLE", "该规格或资源池已停用，请重新选择")
        params.update(id=uuid4().hex, name=body.name, kind=body.kind, input_limit=body.limit,
                      spec_id=spec["id"], spec_name=spec["name"], pool_id=spec["pool_id"],
                      cpu=spec["cpu"], memory_mb=spec["memory_mb"], template=body.template)
        job = conn.execute(text(f"""
            INSERT INTO compute_job (id,owner_id,submit_key,name,kind,input_limit,spec_id,spec_name,pool_id,cpu,memory_mb,template)
            VALUES (:id,:owner,:key,:name,:kind,:input_limit,:spec_id,:spec_name,:pool_id,:cpu,:memory_mb,:template) RETURNING {JOB_FIELDS}
        """), params).mappings().one()
        conn.execute(text("""
            INSERT INTO job_log_chunk (job_id,sequence,stream,text) VALUES (:id,1,'system','已受理，等待资源池分配所选规格。')
        """), params)
    return success(request, dict(job))


def owned_jobs_page(conn, owner, limit, offset=0):
    rows = conn.execute(text(f"""
        SELECT {JOB_FIELDS} FROM compute_job WHERE owner_id=:owner
        ORDER BY created_at DESC,id DESC LIMIT :take OFFSET :skip
    """), {"owner": owner, "take": limit, "skip": offset}).mappings()
    return [dict(row) for row in rows]


@router.get("/jobs")
def list_jobs(request: Request, page: Annotated[int, Query(ge=1, le=2_147_483_647)] = 1,
              page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        owner = current_session(conn, request)["user_id"]
        total = conn.execute(text("SELECT count(*) FROM compute_job WHERE owner_id=:owner"), {"owner": owner}).scalar_one()
        items = owned_jobs_page(conn, owner, page_size, (page - 1) * page_size)
    return success(request, {"items": items, "total": total, "page": page, "page_size": page_size})


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        job = lookup_job(conn, owner, job_id)
    return success(request, job)


@router.get("/jobs/{job_id}/logs")
def get_logs(job_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        lookup_job(conn, owner, job_id)
        rows = conn.execute(text("""
            SELECT sequence,stream,text,recorded_at FROM job_log_chunk WHERE job_id=:id ORDER BY sequence
        """), {"id": job_id}).mappings()
        items = [dict(row) for row in rows]
    return success(request, {"items": items})


@router.post("/jobs/{job_id}/stop")
def stop_job(job_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        row = conn.execute(text("""
            SELECT state FROM compute_job WHERE id=:id AND owner_id=:owner FOR UPDATE
        """), {"id": job_id, "owner": owner}).scalar_one_or_none()
        if row is None:
            raise ApiError(404, "JOB_NOT_FOUND", "作业不存在")
        if row == "accepted":
            conn.execute(text("""
                UPDATE compute_job SET state='cancelled',stop_requested=true,ended_at=clock_timestamp()
                WHERE id=:id
            """), {"id": job_id})
            conn.execute(text("""
                INSERT INTO job_log_chunk(job_id,sequence,stream,text)
                SELECT CAST(:id AS varchar),coalesce(max(sequence),0)+1,'system','用户已取消排队，未占用资源。'
                FROM job_log_chunk WHERE job_id=:id
            """), {"id": job_id})
        elif row == "running":
            conn.execute(text("UPDATE compute_job SET stop_requested=true WHERE id=:id"), {"id": job_id})
        job = lookup_job(conn, owner, job_id)
    return success(request, job)


@router.get("/jobs/{job_id}/batch-script")
def batch_script(job_id: str, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        job = lookup_job(conn, owner, job_id)
    if job["kind"] != "slurm":
        raise ApiError(409, "NOT_BATCH_JOB", "只有 Slurm 作业提供批处理脚本")
    # Embed the built-in workload so the exported file also runs outside ICOSP.
    source = Path(__file__).with_name("local_cpu.py").read_text(encoding="utf-8")
    lines = ["#!/bin/sh", f"#SBATCH --job-name=icosp-{job['id']}",
             f"#SBATCH --cpus-per-task={job['cpu']}", f"#SBATCH --mem={job['memory_mb']}M",
             "#SBATCH --ntasks=1", "#SBATCH --time=00:02:00", "#SBATCH --output=slurm-%j.out",
             "set -eu", "python3 - <<'ICOSP_WORKLOAD'", source, "import json",
             f"print(json.dumps(execute({job['template']!r}, {job['limit']}, print, 60), ensure_ascii=False))",
             "ICOSP_WORKLOAD", ""]
    return success(request, {"filename": f"icosp-{job['id']}.sbatch", "content": "\n".join(lines)})
