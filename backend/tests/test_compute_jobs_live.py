"""Job API checks on huairouCPU; queue pressure is isolated from the active worker."""
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from test_compute_live import ordinary_accounts
from test_identity_live import rejected, submit_together, success


pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires development services")
FORM = {"name": "验收作业", "kind": "prime_count", "limit": 1000}
FIELDS = {"id","name","kind","limit","state","executor","created_at","started_at","ended_at","result","error"}


@pytest.fixture
def db():
    with psycopg.connect(autocommit=True) as connection:
        yield connection


def test_deployed_submission_history_logs_and_owner_boundary(ordinary_accounts):
    api, owner, other = ordinary_accounts
    headers = {**owner,"Idempotency-Key":uuid4().hex}
    rejected(api.get("jobs"),401)
    rejected(api.post("jobs",headers=owner,json=FORM),400)
    for invalid in ({"limit":True},{"limit":999},{"limit":5000001},{"kind":"shell"},{"script":"anything"},
                    {"name":" "},{"name":"x"*81}):
        rejected(api.post("jobs",headers=headers,json={**FORM,**invalid}),400)
    job = success(api.post("jobs",headers=headers,json=FORM),202)
    assert FIELDS <= job.keys() and job["state"]=="accepted" and job["executor"]=="local_cpu"
    path = "jobs/" + job["id"]
    assert success(api.post("jobs",headers=headers,json=FORM),200)["id"] == job["id"]
    assert rejected(api.post("jobs",headers=headers,json={**FORM,"limit":1001}),409)=="IDEMPOTENCY_CONFLICT"
    assert success(api.get(path,headers=owner),200)["id"]==job["id"]
    logs = success(api.get(path+"/logs",headers=owner),200)["items"]
    assert logs[0]["sequence"]==1 and logs[0]["stream"]=="system"
    assert [row["sequence"] for row in logs]==sorted(set(row["sequence"] for row in logs))
    for route in (path, path+"/logs", "jobs/"+uuid4().hex):
        assert rejected(api.get(route,headers=other),404)=="JOB_NOT_FOUND"
    assert success(api.get("jobs",headers=other),200)["total"]==0
    second = success(api.post("jobs",headers={**other,"Idempotency-Key":headers["Idempotency-Key"]},json=FORM),202)
    assert second["id"] != job["id"]
    beyond = success(api.get("jobs",headers=owner,params={"page":2,"page_size":1}),200)
    assert beyond=={"items":[],"total":1,"page":2,"page_size":1}


def test_last_slot_and_retry_priority_without_worker_races(ordinary_accounts, db, monkeypatch):
    _, owner, _ = ordinary_accounts
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from icosp.api import app
    from icosp.modules.compute import router

    # These two tables are invisible to the running worker. Auth, row locks and concurrent transactions use PG.
    schema = "job_qa_" + uuid4().hex
    isolated = create_engine(router.engine.url, connect_args={"options":"-c search_path=" + schema + ",public"})
    db.execute(f"CREATE SCHEMA {schema}")
    try:
        for table in ("compute_job","job_log_chunk"):
            db.execute(f"CREATE TABLE {schema}.{table} (LIKE public.{table} INCLUDING ALL)")
        monkeypatch.setattr(router, "engine", isolated)
        with TestClient(app, base_url="http://testserver/api/v1/") as client:
            def submit(key):
                return client.post("jobs",headers={**owner,"Idempotency-Key":key},json=FORM)

            first = submit_together(submit,"first","first")
            assert sorted(r.status_code for r in first)==[200,202]
            assert len({r.json()["data"]["id"] for r in first})==1
            for index in range(6):
                success(submit(str(index)),202)
            last = submit_together(submit,"last-a","last-b")
            assert sorted(r.status_code for r in last)==[202,429]
            assert rejected(next(r for r in last if r.status_code==429),429)=="QUOTA_EXCEEDED"
            assert success(submit("first"),200)["id"]==first[0].json()["data"]["id"]
            assert rejected(client.post("jobs",headers={**owner,"Idempotency-Key":"first"},
                                        json={**FORM,"limit":1001}),409)=="IDEMPOTENCY_CONFLICT"
            assert db.execute(f"SELECT count(*) FROM {schema}.compute_job").fetchone()==(8,)
            assert db.execute(f"SELECT count(*) FROM {schema}.job_log_chunk").fetchone()==(8,)
            db.execute(f"""UPDATE {schema}.compute_job SET state='succeeded',result='{{}}',ended_at=now()
                           WHERE submit_key='first'""")
            success(submit("next"),202)
            assert rejected(submit("over"),429)=="QUOTA_EXCEEDED"
    finally:
        isolated.dispose()
        for table in ("job_log_chunk","compute_job"):
            db.execute(f"DROP TABLE IF EXISTS {schema}.{table}")
        db.execute(f"DROP SCHEMA {schema}")
        assert db.execute("SELECT to_regnamespace(%s)", (schema,)).fetchone()==(None,)
