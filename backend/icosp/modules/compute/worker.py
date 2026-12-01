"""FIFO pool scheduler for bounded CPU templates and managed local containers."""
import logging
import multiprocessing
import os
import resource
import signal
from threading import Event
from time import monotonic

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from icosp.modules.compute import local_container, local_cpu

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 2


def append_log(conn, job_id, stream, message):
    with conn.transaction():
        conn.execute("SELECT id FROM compute_job WHERE id=%s FOR UPDATE", (job_id,))
        conn.execute("""
            INSERT INTO job_log_chunk (job_id,sequence,stream,text)
            SELECT %s,coalesce(max(sequence),0)+1,%s,%s FROM job_log_chunk WHERE job_id=%s
        """, (job_id, stream, message, job_id))


def finish(conn, job_id, *, result=None, error=None):
    with conn.transaction():
        job = conn.execute("SELECT stop_requested FROM compute_job WHERE id=%s AND state='running' FOR UPDATE",
                           (job_id,)).fetchone()
        if not job:
            return
        if job["stop_requested"]:
            state, result, error = "cancelled", None, None
            message = "作业已停止，资源已释放。"
        elif error:
            state, result, message = "failed", None, error
        else:
            state, message = "succeeded", "计算完成，结果已保存，资源已释放。"
        conn.execute("""UPDATE compute_job SET state=%s,ended_at=clock_timestamp(),result=%s,error=%s
                        WHERE id=%s""", (state, Jsonb(result) if result is not None else None, error, job_id))
        append_log(conn, job_id, "stderr" if error else "system", message)


def recover(conn):
    """Only the session-lock owner reconciles interrupted CPU attempts."""
    with conn.transaction():
        jobs = conn.execute("""SELECT id,attempt,stop_requested FROM compute_job
                               WHERE kind<>'container' AND state='running' FOR UPDATE""").fetchall()
        for job in jobs:
            if job["stop_requested"] or job["attempt"] >= MAX_ATTEMPTS:
                finish(conn, job["id"], error="本机执行连续中断，已达到重试上限。")
            else:
                conn.execute("UPDATE compute_job SET state='accepted',started_at=NULL WHERE id=%s", (job["id"],))
                append_log(conn, job["id"], "system", "上次本机执行中断，作业已重新排队。")


def reconcile_containers(conn):
    """Remove orphaned objects and release DB reservations only after removal."""
    running = {j["id"]: j for j in conn.execute("""
        SELECT id,stop_requested FROM compute_job WHERE kind='container' AND state='running'
    """).fetchall()}
    try:
        objects = local_container.request("list")
        for job_id in objects.keys() - running.keys():
            local_container.request("stop", id=job_id)
        for job_id, job in running.items():
            if job["stop_requested"] or objects.get(job_id) != "running":
                if job_id in objects:
                    local_container.request("stop", id=job_id)
                finish(conn, job_id, error="本地容器已退出或实例缺失，资源已释放。")
        return True
    except (OSError, RuntimeError, ValueError) as exc:
        log.warning("Container reconciliation deferred: %s", exc)
        return False


def claim(conn, *, containers_ready=True):
    # The pool row serializes admission with pool edits and simultaneous dispatchers.
    with conn.transaction():
        pools = conn.execute("""SELECT pool_id FROM compute_job WHERE state='accepted'
                                GROUP BY pool_id ORDER BY min(created_at),pool_id""").fetchall()
        for candidate in pools:
            pool = conn.execute("""SELECT * FROM compute_pool WHERE id=%s AND enabled
                                   FOR UPDATE SKIP LOCKED""", (candidate["pool_id"],)).fetchone()
            if not pool:
                continue
            job = conn.execute("""SELECT id,kind,template,input_limit,cpu,memory_mb,attempt FROM compute_job
                                  WHERE pool_id=%s AND state='accepted' ORDER BY created_at,id
                                  LIMIT 1 FOR UPDATE""", (pool["id"],)).fetchone()
            if not job or (job["kind"] == "container" and not containers_ready):
                continue
            used = conn.execute("""SELECT coalesce(sum(cpu),0) AS cpu, coalesce(sum(memory_mb),0) AS memory_mb
                                   FROM compute_job WHERE pool_id=%s AND state='running'""", (pool["id"],)).fetchone()
            if any(used[k] + job[k] > pool[k] for k in ("cpu", "memory_mb")):
                continue
            if job["kind"] == "container":
                try:
                    local_container.request("start", id=job["id"], cpu=job["cpu"], memory_mb=job["memory_mb"])
                except (OSError, RuntimeError, ValueError) as exc:
                    # An ambiguous launch must be removed before a terminal row frees its budget.
                    try:
                        local_container.request("stop", id=job["id"])
                    except (OSError, RuntimeError, ValueError):
                        log.exception("Container launch uncertain, retrying after reconciliation")
                        continue
                    message = "本地容器启动失败，请检查容器代理及固定镜像。"
                    log.warning("Container %s launch failed: %s", job["id"], exc)
                    conn.execute("""UPDATE compute_job SET state='failed',error=%s,attempt=attempt+1,
                                    ended_at=clock_timestamp() WHERE id=%s""", (message, job["id"]))
                    append_log(conn, job["id"], "stderr", message)
                    continue
            job["attempt"] += 1
            conn.execute("""UPDATE compute_job SET state='running',started_at=clock_timestamp(),attempt=%s
                            WHERE id=%s""", (job["attempt"], job["id"]))
            message = ("11.7 本地容器已启动。" if job["kind"] == "container" else
                       f"11.7 本机 CPU 开始第 {job['attempt']} 次执行。")
            append_log(conn, job["id"], "system", message)
            return job


def _execute(job, timeout, pipe):
    try:
        memory = job["memory_mb"] * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        result = local_cpu.execute(job["template"], job["input_limit"],
                                   lambda msg: pipe.send(("progress", msg)), timeout)
        pipe.send(("result", result))
    except (TimeoutError, ValueError) as exc:
        pipe.send(("error", str(exc)))
    except Exception:
        log.exception("CPU job failed: %s", job["id"])
        pipe.send(("error", "本机执行器异常，作业已停止。"))
    finally:
        pipe.close()


def launch(job, timeout):
    # Spawn avoids inheriting the scheduler's live PostgreSQL connection.
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_execute, args=(job, timeout, send), daemon=True)
    try:
        child.start()
    finally:
        send.close()
    return child, receive


def close_cpu(task):
    child, receive = task
    if child.is_alive():
        child.terminate()
    child.join(2)
    if child.is_alive():
        child.kill()
        child.join()
    receive.close()
    child.close()


def poll_cpu(conn, active):
    for job_id, task in list(active.items()):
        child, pipe = task
        row = conn.execute("SELECT stop_requested FROM compute_job WHERE id=%s", (job_id,)).fetchone()
        result, error = None, None
        if row and not row["stop_requested"]:
            try:
                while pipe.poll():
                    kind, value = pipe.recv()
                    if kind == "progress":
                        append_log(conn, job_id, "stdout", value)
                    elif kind == "result":
                        result = value
                        break
                    else:
                        error = value
                        break
            except EOFError:
                pass
            if result is None and error is None:
                if child.is_alive():
                    continue
                error = "本机计算进程异常退出。"
        close_cpu(active.pop(job_id))
        finish(conn, job_id, result=result, error=error)


def main():
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    poll = float(os.getenv("ICOSP_WORKER_POLL_SECONDS", "0.5"))
    timeout = float(os.getenv("ICOSP_CPU_TIMEOUT_SECONDS", "60"))
    if not (0.05 <= poll <= 10 and 1 <= timeout <= 60):
        raise ValueError("Invalid local worker polling interval or timeout")
    with psycopg.connect(autocommit=True, row_factory=dict_row, connect_timeout=5,
                         application_name="icosp-local-worker") as conn:
        target = conn.execute("SELECT current_database() AS db,current_user AS role,inet_server_port() AS port").fetchone()
        if target != {"db": "icosp", "role": "icosp", "port": 55435}:
            raise RuntimeError("Worker requires the ICOSP development database and project role")
        while not stop.is_set():
            if conn.execute("SELECT pg_try_advisory_lock(hashtext('icosp.worker.local_cpu')) AS held").fetchone()["held"]:
                break
            stop.wait(2)
        if stop.is_set():
            return
        recover(conn)
        active = {}
        next_check = 0
        try:
            while not stop.is_set():
                if monotonic() >= next_check:
                    containers_ready = reconcile_containers(conn)
                    next_check = monotonic() + 2
                poll_cpu(conn, active)
                job = claim(conn, containers_ready=containers_ready)
                if job is None:
                    stop.wait(poll)
                elif job["kind"] != "container":
                    active[job["id"]] = launch(job, timeout)
        finally:
            for task in active.values():
                close_cpu(task)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
