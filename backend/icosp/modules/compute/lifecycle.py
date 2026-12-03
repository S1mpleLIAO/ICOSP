"""Job read model and calendar terms for the local execution adapters."""
import calendar
import os
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

from icosp.core.errors import ApiError

SHANGHAI = ZoneInfo("Asia/Shanghai")
CONTAINER_IMAGE = "icosp-local-busybox:1"
LEASE_LIMIT = {"day": 30, "month": 12, "year": 3}


def batch_timeout_seconds():
    return float(os.getenv("ICOSP_CPU_TIMEOUT_SECONDS", "60"))


def lease_end(started_at, unit, value):
    local = started_at.astimezone(SHANGHAI)
    if unit == "day":
        return local + timedelta(days=value)
    months = local.year * 12 + local.month - 1 + value * (12 if unit == "year" else 1)
    year, month_index = divmod(months, 12)
    month = month_index + 1
    return local.replace(year=year, month=month, day=min(local.day, calendar.monthrange(year, month)[1]))


JOB_SELECT = """
    SELECT j.id,j.name,j.kind,j.input_limit AS "limit",j.state,j.executor,j.created_at,j.started_at,
           j.ended_at,j.result,j.error,j.pool_id,j.pool_name,j.spec_id,j.spec_name,j.cpu,j.memory_mb,
           j.template,j.stop_requested,j.cleanup_pending,j.lease_unit,j.lease_value,j.expires_at,j.end_reason,j.replaces_job_id,
           (j.state='running' AND j.stop_requested) AS releasing,
           CASE WHEN j.kind='container' THEN 'LOCAL_CONTAINER' ELSE 'LOCAL_BATCH' END AS execution_mode,
           j.container_image AS image,j.requested_image,j.product_details,
           j.timeout_seconds,q.ahead AS queue_ahead,
           CASE WHEN j.state='accepted' THEN
               CASE WHEN q.ahead > 0 THEN '等待前方 ' || q.ahead || ' 个作业按提交顺序调度'
                    WHEN j.cpu > p.cpu - q.used_cpu OR j.memory_mb > p.memory_mb - q.used_mb THEN
                         format('等待资源释放：需要 %s 核 / %s MiB，当前可用 %s 核 / %s MiB',
                             j.cpu,j.memory_mb,p.cpu-q.used_cpu,p.memory_mb-q.used_mb)
                    ELSE '已到队首，等待本机执行器领取' END
           END AS queue_reason
    FROM compute_job j JOIN compute_pool p ON p.id=j.pool_id
    LEFT JOIN LATERAL (
        SELECT count(*) FILTER (WHERE a.state='accepted' AND (a.created_at,a.id)<(j.created_at,j.id)) AS ahead,
               coalesce(sum(a.cpu) FILTER (WHERE a.state='running'),0) AS used_cpu,
               coalesce(sum(a.memory_mb) FILTER (WHERE a.state='running'),0) AS used_mb
        FROM compute_job a WHERE a.pool_id=j.pool_id AND a.state IN ('accepted','running')
    ) q ON j.state='accepted'
"""


def lookup_job(conn, owner_id, job_id):
    job = conn.execute(text(JOB_SELECT + " WHERE j.id=:id AND j.owner_id=:owner"),
                       {"id": job_id, "owner": owner_id}).mappings().one_or_none()
    if job is None:
        raise ApiError(404, "JOB_NOT_FOUND", "作业不存在")
    return dict(job)


def owned_jobs_page(conn, owner, limit, offset=0):
    rows = conn.execute(text(JOB_SELECT + """
        WHERE j.owner_id=:owner ORDER BY j.created_at DESC,j.id DESC LIMIT :take OFFSET :skip
    """), {"owner": owner, "take": limit, "skip": offset}).mappings()
    return [dict(row) for row in rows]
