"""Owner-scoped local CPU job submission, history and logs."""
import json
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text

from icosp.core.db import engine
from icosp.modules.compute.catalog import CatalogText, router as catalog_router
from icosp.core.errors import ApiError, success
from icosp.modules.compute.lifecycle import CONTAINER_IMAGE, LEASE_LIMIT, batch_timeout_seconds, lookup_job, owned_jobs_page
from icosp.modules.identity.auth import current_session


router = APIRouter()
router.include_router(catalog_router)


class ExpectedSpec(BaseModel):
    cpu_type: CatalogText | None = None
    memory_type: CatalogText | None = None
    scenario: CatalogText | None = None
    model_config = ConfigDict(extra="forbid", strict=True)
    cpu: int = Field(ge=1, le=4096)
    memory_mb: int = Field(ge=32, le=16777216)
    name: CatalogText = Field(min_length=1, max_length=80)
    pool_id: CatalogText = Field(min_length=1, max_length=64)


class JobSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["prime_count", "slurm", "container"]
    spec_id: CatalogText = Field(default="local-1c", min_length=1, max_length=64)
    expected_spec: ExpectedSpec | None = None
    template: Literal["prime_count", "cpu_benchmark", "container"] = "prime_count"
    limit: int = Field(default=100000, ge=1000, le=5_000_000)
    requested_image: CatalogText | None = Field(default=None, min_length=1, max_length=64)
    lease_unit: Literal["day", "month", "year"] | None = None
    lease_value: int | None = None

    @model_validator(mode="after")
    def workload(self):
        if self.kind == "container":
            if "limit" in self.model_fields_set or ("template" in self.model_fields_set and self.template != "container"):
                raise ValueError("容器使用固定运行镜像")
            self.template = "container"
            if not {"lease_unit", "lease_value"}.intersection(self.model_fields_set):
                self.lease_unit, self.lease_value = "day", 1
            if self.lease_unit is None or self.lease_value is None or not 1 <= self.lease_value <= LEASE_LIMIT[self.lease_unit]:
                raise ValueError("请选择有效使用期限：1–30 天、1–12 个月或 1–3 年")
        elif self.requested_image is not None:
            raise ValueError("只有容器实例可选择系统镜像")
        elif {"lease_unit", "lease_value"}.intersection(self.model_fields_set):
            raise ValueError("只有容器实例可指定使用期限")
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


class Replacement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    spec_id: CatalogText = Field(min_length=1, max_length=64)
    expected_spec: ExpectedSpec | None = None


SubmissionKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


def lock_owner(conn, request, key):
    if not key.strip() or any(ord(c) < 32 or ord(c) == 127 for c in key):
        raise ApiError(400, "INVALID_FIELD", "请提供有效的提交键", "Idempotency-Key")
    owner = current_session(conn, request)["user_id"]
    conn.execute(text("SELECT id FROM platform_user WHERE id=:id FOR NO KEY UPDATE"), {"id": owner})
    current_session(conn, request)
    return owner


def existing_submission(conn, owner, key):
    return conn.execute(text("""
        SELECT id FROM compute_job WHERE owner_id=:owner AND submit_key=:key
    """), {"owner": owner, "key": key}).scalar_one_or_none()


def idempotency_conflict():
    return ApiError(409, "IDEMPOTENCY_CONFLICT", "该提交键已用于其他作业参数")


def available_spec(conn, spec_id, expected):
    # Match the worker and catalog lock order: pool first, then the offering/job.
    pool = conn.execute(text("""
        SELECT p.id,p.name FROM compute_pool p WHERE p.enabled AND NOT p.draining
          AND p.id=(SELECT pool_id FROM compute_spec WHERE id=:spec_id) FOR SHARE
    """), {"spec_id": spec_id}).mappings().one_or_none()
    if pool:
        spec = conn.execute(text("""
            SELECT * FROM compute_spec WHERE id=:id AND pool_id=:pool AND enabled FOR SHARE
        """), {"id": spec_id, "pool": pool["id"]}).mappings().one_or_none()
        if spec:
            if spec["gpu_count"]:
                raise ApiError(409, "GPU_EXECUTOR_UNAVAILABLE", "GPU 执行器尚未接入")
            if expected and any(spec[field] != value for field, value in expected.model_dump(exclude_unset=True).items()):
                raise ApiError(409, "SPEC_CHANGED", "资源规格已更新，请刷新后重新确认")
            return {**spec, "pool_name": pool["name"]}
    raise ApiError(409, "SPEC_UNAVAILABLE", "该规格或资源池当前不接收新作业，请重新选择")


def log_job(conn, job_id, message):
    conn.execute(text("""
        INSERT INTO job_log_chunk(job_id,sequence,stream,text)
        SELECT CAST(:id AS varchar),coalesce(max(sequence),0)+1,'system',:message
        FROM job_log_chunk WHERE job_id=:id
    """), {"id": job_id, "message": message})


def insert_job(conn, owner, key, spec, workload, replaces=None):
    active = conn.execute(text("""
        SELECT count(*) FROM compute_job WHERE owner_id=:owner AND state IN ('accepted','running')
    """), {"owner": owner}).scalar_one()
    if active >= 8:
        raise ApiError(429, "QUOTA_EXCEEDED", "已有 8 个未结束作业（含释放中），请在作业结束后重试")
    image = workload.get("requested_image")
    if image and not conn.execute(text("SELECT 1 FROM compute_image WHERE tag=:tag AND enabled FOR SHARE"),
                                  {"tag": image}).first():
        raise ApiError(409, "IMAGE_UNAVAILABLE", "该镜像已停用或不存在，请重新选择")
    details = {key: spec[key] for key in ("cpu_type", "memory_type", "scenario")}
    job_id = uuid4().hex
    conn.execute(text("""
        INSERT INTO compute_job (id,owner_id,submit_key,name,kind,input_limit,spec_id,spec_name,pool_id,pool_name,
                                 cpu,memory_mb,template,lease_unit,lease_value,replaces_job_id,timeout_seconds,container_image,requested_image,product_details)
        VALUES (:id,:owner,:key,:name,:kind,:limit,:spec_id,:spec_name,:pool_id,:pool_name,
                :cpu,:memory_mb,:template,:lease_unit,:lease_value,:replaces,:timeout,:image,:requested_image,CAST(:product_details AS jsonb))
    """), {**workload, "id": job_id, "owner": owner, "key": key, "spec_id": spec["id"],
           "spec_name": spec["name"], "cpu": spec["cpu"], "memory_mb": spec["memory_mb"],
           "pool_id": spec["pool_id"], "pool_name": spec["pool_name"], "replaces": replaces,
           "timeout": None if workload["kind"] == "container" else batch_timeout_seconds(),
           "requested_image": image, "product_details": json.dumps(details),
           "image": CONTAINER_IMAGE if workload["kind"] == "container" else None})
    log_job(conn, job_id, "已受理，等待资源池分配所选规格。")
    return lookup_job(conn, owner, job_id)


@router.post("/jobs", status_code=202)
def submit_job(body: JobSubmission, request: Request, response: Response, submit_key: SubmissionKey):
    with engine.begin() as conn:
        owner = lock_owner(conn, request, submit_key)
        existing = existing_submission(conn, owner, submit_key)
        if existing:
            job = lookup_job(conn, owner, existing)
            fields = ("name", "kind", "limit", "spec_id", "template", "requested_image", "lease_unit", "lease_value")
            # Containers submitted before leases existed can replay their original submission.
            if job["kind"] == "container" and job["lease_unit"] is None and body.lease_unit == "day" and body.lease_value == 1:
                fields = fields[:-2]
            if job["replaces_job_id"] or any(job[k] != getattr(body, k) for k in fields):
                raise idempotency_conflict()
            response.status_code = 200
        else:
            spec = available_spec(conn, body.spec_id, body.expected_spec)
            job = insert_job(conn, owner, submit_key, spec, body.model_dump())
    return success(request, job)


@router.post("/jobs/{job_id}/replace", status_code=202)
def replace_job(job_id: str, body: Replacement, request: Request, response: Response, submit_key: SubmissionKey):
    with engine.begin() as conn:
        owner = lock_owner(conn, request, submit_key)
        original = lookup_job(conn, owner, job_id)
        existing = existing_submission(conn, owner, submit_key)
        if existing:
            job = lookup_job(conn, owner, existing)
            if job["replaces_job_id"] != job_id or job["spec_id"] != body.spec_id:
                raise idempotency_conflict()
            response.status_code = 200
        else:
            if body.spec_id == original["spec_id"]:
                raise ApiError(409, "SPEC_UNCHANGED", "请选择另一种资源规格")
            spec = available_spec(conn, body.spec_id, body.expected_spec)
            changed = conn.execute(text("""
                UPDATE compute_job SET state='cancelled',stop_requested=true,end_reason='replaced',ended_at=clock_timestamp()
                WHERE id=:id AND owner_id=:owner AND state='accepted' RETURNING id
            """), {"id": job_id, "owner": owner}).first()
            if not changed:
                raise ApiError(409, "JOB_NOT_QUEUED", "作业已离开队列，请刷新后查看")
            log_job(conn, job_id, "用户已更换规格，原作业已取消排队。")
            job = insert_job(conn, owner, submit_key, spec, original, replaces=job_id)
    return success(request, job)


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
def stop_job(job_id: str, request: Request, expected_state: Literal["accepted", "running"] | None = None):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        row = conn.execute(text("""
            SELECT state FROM compute_job WHERE id=:id AND owner_id=:owner FOR UPDATE
        """), {"id": job_id, "owner": owner}).scalar_one_or_none()
        if row is None:
            raise ApiError(404, "JOB_NOT_FOUND", "作业不存在")
        if expected_state is not None and row != expected_state:
            raise ApiError(409, "JOB_STATE_CHANGED", "作业状态已变化，请刷新后确认")
        if row == "accepted":
            conn.execute(text("""
                UPDATE compute_job SET state='cancelled',stop_requested=true,end_reason='user_stop',ended_at=clock_timestamp()
                WHERE id=:id
            """), {"id": job_id})
            log_job(conn, job_id, "用户已取消排队，未占用资源。")
        elif row == "running":
            changed = conn.execute(text("""
                UPDATE compute_job SET stop_requested=true,end_reason='user_stop'
                WHERE id=:id AND NOT stop_requested RETURNING id
            """), {"id": job_id}).first()
            if changed:
                log_job(conn, job_id, "用户已申请停止，等待本机执行器清理并释放资源。")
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
    timeout = job["timeout_seconds"] or batch_timeout_seconds()
    lines = ["#!/bin/sh", f"#SBATCH --job-name=icosp-{job['id']}",
             f"#SBATCH --cpus-per-task={job['cpu']}", f"#SBATCH --mem={job['memory_mb']}M",
             "#SBATCH --ntasks=1", "#SBATCH --time=00:02:00", "#SBATCH --output=slurm-%j.out",
             "set -eu", "python3 - <<'ICOSP_WORKLOAD'", source, "import json",
             f"print(json.dumps(execute({job['template']!r}, {job['limit']}, print, {timeout!r}), ensure_ascii=False))",
             "ICOSP_WORKLOAD", ""]
    return success(request, {"filename": f"icosp-{job['id']}.sbatch", "content": "\n".join(lines)})
