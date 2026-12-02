"""Dispatch with stable keys and reconcile until an MP4 has been archived."""
import base64
import os
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import text

from icosp.core.db import engine
from .inputs import FAST_SIZES
from .router import generation_prompt, media_path

API = "https://api.shanju.media/v1/video/generations"
STATES = {"queued", "in_progress", "completed", "failed"}
FAILURES = {400: "影作拒绝了生成参数", 401: "影作凭据无效", 402: "影作账户余额不足",
            403: "影作账户无权生成", 404: "影作任务不存在", 409: "影作提交编号冲突", 413: "影作请求超出限制",
            422: "影作无法处理这组生成参数"}


def archive(client, job_id, url, headers=None):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("invalid artifact URL")
    final = media_path(job_id)
    partial = final.with_suffix(".part")
    try:
        # Only follow the signed URL supplied by the authenticated provider. No API authorization here.
        with client.stream("GET", url, headers=headers, follow_redirects=headers is None) as res:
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


LEGACY = "https://api.shanju.media/api/v1/video"


def submit(client, headers, params, contents, cinema):
    payload = params.copy()
    inputs = list(zip(payload.pop("inputs", []), contents, strict=True))
    payload.pop("mode", None)
    if cinema:
        roles = [item["role"] for item, _ in inputs]
        form = {k: payload[k] for k in ("duration", "seed", "prompt", "music", "soundscape") if k in payload}
        form["resolution"] = FAST_SIZES[payload["width"], payload["height"]]
        form["mode"] = "first_last" if len(roles) == 2 else roles[0].replace("_image", "_frame")
        files = [(item["role"], ("frame." + item["mime"].split("/")[-1], data, item["mime"]))
                 for item, data in inputs]
        response = client.post(LEGACY + "/cinema-fast", headers=headers, data=form, files=files)
        response.raise_for_status()
        return response.json()["data"]["task_id"]
    payload["prompt"] = generation_prompt(payload["prompt"], payload.pop("soundscape", None),
                                          payload.pop("music", None))
    for item, data in inputs:
        role = item["role"]
        value = "data:" + item["mime"] + ";base64," + base64.b64encode(data).decode("ascii")
        if role in ("reference_images", "reference_audio"):
            payload.setdefault(role, []).append(value)
        else:
            payload[role] = value
    response = client.post(API, headers=headers, json=payload)
    response.raise_for_status()
    return response.json()["task_id"]


def reconcile(client, key, job, contents=()):
    auth = {"Authorization": "Bearer " + key}
    params = job["params"]
    cinema = params.get("mode") == "frames" and params["model"] == "video-fast"
    upstream = job["upstream_id"]
    if not upstream:
        auth["Idempotency-Key"] = str(job["id"])
        upstream = submit(client, auth, params, contents, cinema)
        if not isinstance(upstream, str) or not upstream:
            raise ValueError("invalid task ID")
        return upstream, "queued"
    encoded = quote(upstream, safe="")
    endpoint = LEGACY + "/result/" if cinema else API + "/"
    res = client.get(endpoint + encoded, headers=auth)
    res.raise_for_status()
    result = res.json()["data"] if cinema else res.json()
    state = result["status"]
    if cinema and state == "running":
        state = "in_progress"
    if state not in STATES:
        raise ValueError("unknown state")
    if state == "completed":
        try:
            if cinema:
                archive(client, job["id"], LEGACY + "/tasks/" + encoded + "/download", headers=auth)
            else:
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
            contents = ()
            if not upstream and job["params"].get("inputs"):
                contents = conn.execute(text("""SELECT content FROM aigc_video_input
                    WHERE job_id=:id ORDER BY position"""), {"id":job["id"]}).scalars().all()
            upstream, state = reconcile(client, key, job, contents)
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
        if job["params"].get("inputs") and (not job["upstream_id"] and upstream or state == "failed"):
            conn.execute(text("DELETE FROM aigc_video_input WHERE job_id=:id"), {"id":job["id"]})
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
