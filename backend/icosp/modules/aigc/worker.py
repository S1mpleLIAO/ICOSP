"""Dispatch with stable keys and reconcile until an MP4 has been archived."""
import os
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import text

from icosp.core.db import engine
from .router import generation_prompt, media_path

API = "https://api.shanju.media/v1/video/generations"
STATES = {"queued", "in_progress", "completed", "failed"}
FAILURES = {400: "影作拒绝了生成参数", 401: "影作凭据无效", 402: "影作账户余额不足",
            403: "影作账户无权生成", 404: "影作任务不存在", 409: "影作提交编号冲突", 413: "影作请求超出限制",
            422: "影作无法处理这组生成参数"}


def archive(client, job_id, url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("invalid artifact URL")
    final = media_path(job_id)
    partial = final.with_suffix(".part")
    try:
        # Only follow the signed URL supplied by the authenticated provider. No API authorization here.
        with client.stream("GET", url, follow_redirects=True) as res:
            res.raise_for_status()
            with partial.open("wb") as target:
                for chunk in res.iter_bytes():
                    target.write(chunk)
                    if target.tell() > 512 * 1024 * 1024:
                        raise ValueError("artifact too large")
        with partial.open("rb") as file:
            if file.read(8)[4:] != b"ftyp":
                raise ValueError("invalid MP4")
        partial.chmod(0o640)
        partial.replace(final)
    finally:
        partial.unlink(missing_ok=True)


def reconcile(client, key, job):
    auth = {"Authorization": "Bearer " + key}
    upstream = job["upstream_id"]
    if not upstream:
        auth["Idempotency-Key"] = str(job["id"])
        payload = job["params"].copy()
        payload["prompt"] = generation_prompt(payload["prompt"], payload.pop("soundscape", None),
                                              payload.pop("music", None))
        res = client.post(API, headers=auth, json=payload)
        res.raise_for_status()
        upstream = res.json()["task_id"]
        if not isinstance(upstream, str) or not upstream:
            raise ValueError("invalid task ID")
        return upstream, "queued"
    res = client.get(API + "/" + quote(upstream, safe=""), headers=auth)
    res.raise_for_status()
    result = res.json()
    state = result["status"]
    if state not in STATES:
        raise ValueError("unknown state")
    if state == "completed":
        try:
            archive(client, job["id"], result["url"])
        except httpx.HTTPStatusError as exc:
            # A fresh status query can renew a timed-out artifact signature.
            raise ValueError("media unavailable") from exc
    return upstream, state


def tick(db, client, key):
    with db.begin() as conn:
        job = conn.execute(text("""SELECT * FROM aigc_video WHERE status NOT IN ('failed','completed')
            AND due<=now() ORDER BY due LIMIT 1 FOR UPDATE SKIP LOCKED""")).mappings().first()
        if not job:
            return False
        upstream, state = job["upstream_id"], job["status"]
        attempts, delay, message = job["attempts"] + 1, 5, ""
        try:
            upstream, state = reconcile(client, key, job)
            attempts = 0
            if state == "failed":
                message = "影作报告生成失败，请调整参数后重新提交"
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code == 429:
                header = exc.response.headers.get("Retry-After", "")
                delay = min(int(header), 86400) if header.isdecimal() and len(header) <= 6 else 600
                message = f"影作限流，{max(1, delay)} 秒后重试"
                attempts = 0
            elif code in FAILURES:
                state, message = "failed", FAILURES[code]
            else:
                message = "影作服务暂不可用"
        except (httpx.RequestError, OSError, KeyError, ValueError, TypeError):
            message = "暂未取得影作响应或有效成片"
        if attempts and state != "failed":
            delay = min(300, 5 * 2 ** min(attempts, 6))
            if attempts >= 12:
                state, message = "failed", message + "，多次重试未成功"
        conn.execute(text("""UPDATE aigc_video SET upstream_id=:upstream,status=:state,message=:msg,
            attempts=:attempts,due=clock_timestamp()+make_interval(secs=>:delay) WHERE id=:id"""),
            dict(upstream=upstream, state=state, msg=message, attempts=attempts, delay=max(1, delay), id=job["id"]))
        return True


def main():
    key = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "shanju-key").read_text().strip()
    if not key:
        raise RuntimeError("missing provider credential")
    with httpx.Client(timeout=httpx.Timeout(45, connect=12)) as client:
        while True:
            if not tick(engine, client, key):
                time.sleep(1)


if __name__ == "__main__":
    main()
