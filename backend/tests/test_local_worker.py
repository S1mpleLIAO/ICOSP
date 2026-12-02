"""Check dispatch recovery on isolated temporary PostgreSQL tables."""
import os
from time import monotonic, sleep

import psycopg
import pytest
from psycopg.rows import dict_row

from compute_pg import compute_schema
from icosp.modules.compute import worker

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires ICOSP PostgreSQL")


@pytest.fixture
def db(compute_schema):
    with psycopg.connect(autocommit=True, row_factory=dict_row, connect_timeout=5) as conn:
        target = conn.execute("SELECT current_database() AS db,current_user AS role,inet_server_port() AS port").fetchone()
        assert target == {"db": "icosp", "role": "icosp", "port": 55435}
        for table in ("compute_pool", "compute_job", "job_log_chunk"):
            conn.execute(f"CREATE TEMP TABLE {table} (LIKE {compute_schema[0]}.{table} INCLUDING ALL)")
        conn.execute("SET search_path TO pg_temp")
        conn.execute("INSERT INTO compute_pool VALUES ('local','测试池',2,512,true)")
        conn.execute("""
            INSERT INTO compute_job (id,owner_id,submit_key,name,kind,input_limit)
            VALUES ('test-job','test-owner','test-key','测试作业','prime_count',1000)
        """)
        worker.append_log(conn, "test-job", "system", "测试作业已受理。")
        yield conn


def run_cpu(db, job, timeout):
    active = {job["id"]: worker.launch(job, timeout)}
    deadline = monotonic() + 10
    try:
        while active and monotonic() < deadline:
            worker.poll_cpu(db, active)
            sleep(0.02)
        assert not active
    finally:
        for task in active.values():
            worker.close_cpu(task)


def test_resume_after_interrupted_attempt(db):
    assert worker.claim(db)["attempt"] == 1
    worker.append_log(db, "test-job", "stdout", "首轮执行的进度")
    worker.recover(db)
    job = worker.claim(db)
    assert job["attempt"] == 2
    run_cpu(db, job, timeout=60)
    worker.recover(db)
    final = db.execute("SELECT state,result,ended_at FROM compute_job").fetchone()
    assert final["state"] == "succeeded" and final["ended_at"]
    assert final["result"]["prime_count"] == 168 and final["result"]["largest_prime"] == 997
    rows = db.execute("SELECT sequence,text FROM job_log_chunk ORDER BY sequence").fetchall()
    assert [row["sequence"] for row in rows] == list(range(1, len(rows)+1))
    assert any("重新排队" in row["text"] for row in rows)
    assert worker.claim(db) is None


def test_repeated_interruptions_finish_once(db):
    worker.claim(db)
    worker.recover(db)
    worker.claim(db)
    worker.recover(db)
    worker.recover(db)
    row = db.execute("SELECT state,error,result,ended_at FROM compute_job").fetchone()
    assert row["state"] == "failed" and row["result"] is None and row["ended_at"]
    assert "中断" in row["error"]
    assert db.execute("SELECT count(*) AS n FROM job_log_chunk WHERE stream='stderr'").fetchone()["n"] == 1


def test_timeout_records_terminal_error(db):
    run_cpu(db, worker.claim(db), timeout=0)
    row = db.execute("SELECT state,error,ended_at FROM compute_job").fetchone()
    assert row["state"] == "failed" and row["ended_at"] and "时限" in row["error"]
    assert db.execute("SELECT text FROM job_log_chunk WHERE stream='stderr'").fetchone()["text"] == row["error"]


def enqueue(db, key, cpu, memory=128, pool="local"):
    db.execute("""INSERT INTO compute_job (id,owner_id,submit_key,name,kind,input_limit,cpu,memory_mb,pool_id)
                  VALUES (%s,'test-owner',%s,'测试','slurm',1000,%s,%s,%s)""", (key, key, cpu, memory, pool))


def test_fifo_and_pool_independence(db):
    assert worker.claim(db)["id"] == "test-job"
    enqueue(db, "wide", 2)
    enqueue(db, "small", 1)
    db.execute("INSERT INTO compute_pool VALUES ('other','另一池',1,128,true)")
    enqueue(db, "parallel", 1, pool="other")
    assert worker.claim(db)["id"] == "parallel"
    assert worker.claim(db) is None
    worker.finish(db, "test-job", result={})
    assert worker.claim(db)["id"] == "wide"
    assert worker.claim(db) is None
    db.execute("UPDATE compute_job SET stop_requested=true WHERE id='wide'")
    worker.finish(db, "wide", result={})
    worker.finish(db, "wide", result={})
    assert db.execute("SELECT state,result FROM compute_job WHERE id='wide'").fetchone() == {"state":"cancelled","result":None}
    assert worker.claim(db)["id"] == "small"


def test_memory_budget_and_stop_terminates_cpu(db):
    db.execute("UPDATE compute_job SET template='cpu_benchmark',memory_mb=384 WHERE id='test-job'")
    job = worker.claim(db)
    enqueue(db, "waiting", 1, memory=256)
    assert worker.claim(db) is None
    active = {job["id"]: worker.launch(job, 60)}
    db.execute("UPDATE compute_job SET stop_requested=true WHERE id='test-job'")
    worker.poll_cpu(db, active)
    assert not active
    assert db.execute("SELECT state FROM compute_job WHERE id='test-job'").fetchone()["state"] == "cancelled"
    assert worker.claim(db)["id"] == "waiting"


def test_container_commit_gap_restart_and_removal(db, monkeypatch):
    objects, calls = {}, []

    def request(action, **fields):
        calls.append(action)
        if action == "list":
            return objects.copy()
        if action == "start":
            objects[fields["id"]] = "running"
        if action == "stop":
            objects.pop(fields["id"], None)
        return True

    monkeypatch.setattr(worker.local_container, "request", request)
    db.execute("UPDATE compute_job SET kind='container',template='container' WHERE id='test-job'")
    with pytest.raises(InterruptedError), db.transaction():
        assert worker.claim(db)["id"] == "test-job"
        raise InterruptedError()
    assert objects and db.execute("SELECT state FROM compute_job").fetchone()["state"] == "accepted"
    assert worker.reconcile_containers(db) and not objects
    assert worker.claim(db)["id"] == "test-job"
    worker.recover(db)
    assert worker.reconcile_containers(db) and objects and calls.count("start") == 2
    db.execute("UPDATE compute_job SET stop_requested=true")
    assert worker.reconcile_containers(db) and not objects
    assert db.execute("SELECT state,ended_at FROM compute_job").fetchone()["state"] == "cancelled"
    assert worker.reconcile_containers(db) and calls.count("stop") == 2


def test_two_connections_compete_for_last_cpu(db, compute_schema):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from uuid import uuid4

    schema = "scheduler_qa_" + uuid4().hex
    db.execute(f"CREATE SCHEMA {schema}")
    try:
        for table in ("compute_pool", "compute_job", "job_log_chunk"):
            db.execute(f"CREATE TABLE {schema}.{table} (LIKE {compute_schema[0]}.{table} INCLUDING ALL)")
        db.execute(f"SET search_path TO {schema},pg_temp")
        db.execute("INSERT INTO compute_pool VALUES ('local','竞争池',1,128,true)")
        enqueue(db, "first", 1)
        enqueue(db, "second", 1)
        start = Barrier(2)

        def claim_one():
            with psycopg.connect(autocommit=True, row_factory=dict_row) as contender:
                contender.execute(f"SET search_path TO {schema},pg_temp")
                start.wait(5)
                return worker.claim(contender)

        with ThreadPoolExecutor(max_workers=2) as executor:
            contenders = [executor.submit(claim_one) for _ in range(2)]
            results = [future.result(timeout=10) for future in contenders]
        assert [r["id"] for r in results if r] == ["first"]
        assert db.execute("SELECT sum(cpu) AS cpu FROM compute_job WHERE state='running'").fetchone()["cpu"] == 1
        worker.finish(db, "first", result={})
        assert worker.claim(db)["id"] == "second"
    finally:
        db.execute("SET search_path TO pg_temp")
        for table in ("job_log_chunk", "compute_job", "compute_pool"):
            db.execute(f"DROP TABLE IF EXISTS {schema}.{table}")
        db.execute(f"DROP SCHEMA {schema}")
