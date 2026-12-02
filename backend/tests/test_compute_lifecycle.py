"""Exercise leases, replacement and FIFO on isolated real PostgreSQL tables."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
import pytest

from compute_pg import compute_schema
from icosp.api import app
from icosp.modules.compute import router, worker
from icosp.modules.compute.lifecycle import lease_end

LEASE_FORM = {"name": "容器", "kind": "container", "spec_id": "local-1c"}


@pytest.mark.parametrize(("start", "unit", "value", "expected"), [
    ("2028-02-29T14:30:00", "year", 1, "2029-02-28T14:30:00"),
    ("2027-01-31T00:12:00", "month", 1, "2027-02-28T00:12:00"),
    ("2027-12-31T22:59:30", "day", 1, "2028-01-01T22:59:30"),
])
def test_term_uses_shanghai_calendar(start, unit, value, expected):
    zone = ZoneInfo("Asia/Shanghai")
    utc = datetime.fromisoformat(start).replace(tzinfo=zone).astimezone(ZoneInfo("UTC"))
    assert lease_end(utc, unit, value) == datetime.fromisoformat(expected).replace(tzinfo=zone)


@pytest.fixture
def api_db(compute_schema, monkeypatch):
    name, isolated = compute_schema
    monkeypatch.setattr(router, "engine", isolated)
    with (TestClient(app, base_url="http://testserver/api/v1/") as client,
          psycopg.connect(options="-c search_path=" + name, autocommit=True, row_factory=dict_row) as db):
        db.execute("DELETE FROM compute_job")
        db.execute("UPDATE compute_pool SET enabled=true,draining=false")
        yield client, db


def headers(owner="alpha", key=None):
    auth = {"Authorization": "Bearer loc_" + owner}
    if key:
        auth["Idempotency-Key"] = key
    return auth


def create(api, *, owner="alpha", key=None, form=LEASE_FORM):
    return api.post("jobs", headers=headers(owner, key or uuid4().hex), json=form)


def test_validation_and_replacement_at_full_quota(api_db):
    api, db = api_db
    for unit, value in (("day", 31), ("month", 13), ("year", 4), ("day", True), ("month", 0)):
        assert create(api, form={**LEASE_FORM, "lease_unit": unit, "lease_value": value}).status_code == 400
    first = create(api, key="source").json()["data"]
    assert (first["lease_unit"], first["lease_value"], first["expires_at"], first["queue_ahead"]) == ("day", 1, None, 0)
    for _ in range(7):
        assert create(api).status_code == 202
    assert create(api).status_code == 429
    route = "jobs/" + first["id"] + "/replace"
    payload = {"spec_id": "local-2c"}
    assert api.post(route, headers=headers("bravo", "new"), json=payload).status_code == 404
    assert api.post(route, headers=headers(key="bad"), json={"spec_id": "missing"}).status_code == 409
    assert db.execute("SELECT state FROM compute_job WHERE id=%s", (first["id"],)).fetchone()["state"] == "accepted"
    result = api.post(route, headers=headers(key="new"), json=payload)
    assert result.status_code == 202, result.text
    new = result.json()["data"]
    assert new["replaces_job_id"] == first["id"] and new["id"] != first["id"] and new["queue_ahead"] == 7
    assert new["expires_at"] is None and new["pool_name"] == first["pool_name"]
    assert api.post(route, headers=headers(key="new"), json=payload).json()["data"]["id"] == new["id"]
    assert api.post(route, headers=headers(key="again"), json=payload).status_code == 409
    assert create(api, key="new", form={**LEASE_FORM, **payload}).status_code == 409
    assert create(api, key="source").json()["data"]["end_reason"] == "replaced"
    assert db.execute("SELECT count(*) n FROM compute_job WHERE state='accepted'").fetchone()["n"] == 8


def test_releasing_reserves_quota_until_broker_confirms(api_db, monkeypatch):
    api, db = api_db
    objects = {}
    broker_offline = refuse_removal = False

    def broker(action, **fields):
        if broker_offline:
            raise OSError("simulated broker outage")
        if action == "list":
            return dict(objects)
        key = fields["id"]
        if action == "start":
            objects[key] = "running"
        elif not refuse_removal:
            objects.pop(key, None)
        return True

    monkeypatch.setattr(worker.local_container, "request", broker)
    job = create(api, form={**LEASE_FORM, "spec_id": "local-2c", "lease_unit": "month", "lease_value": 2}).json()["data"]
    job_id = job["id"]
    assert worker.claim(db)["id"] == job_id
    race = api.post("jobs/" + job_id + "/stop?expected_state=accepted", headers=headers())
    assert race.status_code == 409 and race.json()["error"]["code"] == "JOB_STATE_CHANGED"
    assert not api.get("jobs/" + job_id, headers=headers()).json()["data"]["stop_requested"]
    row = db.execute("SELECT started_at,expires_at FROM compute_job WHERE id=%s", (job_id,)).fetchone()
    assert row["expires_at"] == lease_end(row["started_at"], "month", 2)
    for _ in range(7):
        assert create(api).status_code == 202
    other = create(api, owner="bravo").json()["data"]
    assert other["queue_ahead"] == 7 and "alpha" not in str(other)
    head = db.execute("SELECT id FROM compute_job WHERE state='accepted' ORDER BY created_at,id LIMIT 1").fetchone()["id"]
    assert "0 核" in api.get("jobs/" + head, headers=headers()).json()["data"]["queue_reason"]
    db.execute("UPDATE compute_job SET expires_at=now()-interval '1 second' WHERE id=%s", (job_id,))
    broker_offline = True
    assert not worker.reconcile_containers(db)
    pending = api.get("jobs/" + job_id, headers=headers()).json()["data"]
    assert pending["state"] == "running" and pending["releasing"] and pending["end_reason"] == "lease_expired"
    assert pending["cleanup_pending"]
    assert create(api).status_code == 429 and worker.claim(db) is None
    broker_offline, refuse_removal = False, True
    assert not worker.reconcile_containers(db)
    assert worker.claim(db) is None
    refuse_removal = False
    assert worker.reconcile_containers(db) and worker.reconcile_containers(db) and not objects
    ended = api.get("jobs/" + job_id, headers=headers()).json()["data"]
    assert ended["state"] == "cancelled" and not ended["cleanup_pending"]
    events = api.get("jobs/" + job_id + "/logs", headers=headers()).json()["data"]["items"]
    assert sum("暂未确认容器移除" in event["text"] for event in events) == 1
    assert all("simulated broker outage" not in event["text"] for event in events)
    assert db.execute("SELECT count(*) n FROM job_log_chunk WHERE job_id=%s AND text LIKE '%%已确认实例移除%%'",
                      (job_id,)).fetchone()["n"] == 1
    assert create(api).status_code == 202


def test_replace_races_worker_and_drain(api_db, compute_schema):
    api, db = api_db
    form = {"name": "批处理", "kind": "slurm", "spec_id": "local-1c", "limit": 1000}
    original = create(api, form=form).json()["data"]
    assert original["execution_mode"] == "LOCAL_BATCH" and original["timeout_seconds"] and original["image"] is None
    gate = Barrier(2)

    def claim_first():
        with psycopg.connect(options="-c search_path=" + compute_schema[0], row_factory=dict_row, autocommit=True) as other:
            gate.wait(5)
            return worker.claim(other)

    with ThreadPoolExecutor() as executor:
        future = executor.submit(claim_first)
        gate.wait(5)
        result = api.post("jobs/" + original["id"] + "/replace",
                          headers=headers(key="race"), json={"spec_id": "local-2c"})
        claimed = future.result(timeout=8)
    assert result.status_code in (202, 409)
    jobs = db.execute("SELECT id,state FROM compute_job WHERE state IN ('running','accepted')").fetchall()
    assert len(jobs) == 1
    live = jobs[0]["id"]
    if result.status_code == 409:
        assert claimed["id"] == live == original["id"]
    else:
        assert live == result.json()["data"]["id"] and live != original["id"]
    db.execute("UPDATE compute_pool SET draining=true")
    assert create(api).status_code == 409
    worker.complete_drains(db)
    assert db.execute("SELECT enabled FROM compute_pool").fetchone()["enabled"]
    if jobs[0]["state"] == "accepted":
        assert worker.claim(db)["id"] == live
    worker.finish(db, live, result={})
    worker.complete_drains(db)
    assert db.execute("SELECT enabled,draining FROM compute_pool").fetchone() == {"enabled": False, "draining": False}



def test_idempotent_submit_and_concurrent_last_slot(api_db):
    api, db = api_db

    def together(keys):
        gate = Barrier(2)

        def submit(key):
            gate.wait(5)
            return create(api, key=key)

        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(submit, keys))

    pair = together(["same", "same"])
    assert sorted(item.status_code for item in pair) == [200, 202]
    assert pair[0].json()["data"]["id"] == pair[1].json()["data"]["id"]
    for _ in range(6):
        assert create(api).status_code == 202
    last = together(["left", "right"])
    assert sorted(item.status_code for item in last) == [202, 429]
    assert db.execute("SELECT count(*) n FROM compute_job").fetchone()["n"] == 8


@pytest.mark.parametrize("ambiguous", [False, True])
def test_runtime_failure_holds_budget_until_cleaned(api_db, monkeypatch, ambiguous):
    api, db = api_db
    job = create(api).json()["data"]
    job_id = job["id"]
    objects = {}

    def broker(action, **fields):
        if action == "list":
            return objects.copy()
        if action == "start":
            objects[job_id] = "running"
            if ambiguous:
                raise TimeoutError("lost start response")
        elif action == "stop":
            objects.pop(job_id)

    monkeypatch.setattr(worker.local_container, "request", broker)
    worker.claim(db)
    if ambiguous:
        pending = api.get("jobs/" + job_id, headers=headers()).json()["data"]
        assert pending["releasing"] and not pending["cleanup_pending"]
        assert pending["end_reason"] == "start_failed" and pending["expires_at"] is None
    else:
        objects[job_id] = "exited"
    assert worker.reconcile_containers(db) and not objects
    ended = api.get("jobs/" + job_id, headers=headers()).json()["data"]
    assert ended["state"] == "failed" and ended["ended_at"] and ended["error"]
    assert ended["end_reason"] == ("start_failed" if ambiguous else "runtime_exit")


def test_expected_spec_rechecked_after_concurrent_edit_and_replay(api_db):
    api, db = api_db
    spec_id = "local-2c"
    sql = "SELECT name,pool_id,cpu,memory_mb FROM compute_spec WHERE id=%s"
    displayed = db.execute(sql, (spec_id,)).fetchone()
    form = {**LEASE_FORM, "spec_id": spec_id, "expected_spec": displayed}
    original = create(api).json()["data"]
    replayable = create(api, key="replay", form=form).json()["data"]
    replacement = "jobs/" + original["id"] + "/replace"
    owner = headers(key="changed")
    try:
        with ThreadPoolExecutor() as executor:
            with db.transaction():
                db.execute("SELECT id FROM compute_pool WHERE id=%s FOR UPDATE", (displayed["pool_id"],))
                db.execute("UPDATE compute_spec SET name='调整后规格',memory_mb=memory_mb+32 WHERE id=%s", (spec_id,))
                future = executor.submit(create, api, key="fresh", form=form)
                # Prove submission reached the pool lock before committing the operator edit.
                deadline = monotonic() + 5
                while not db.execute("""
                    SELECT EXISTS(SELECT FROM pg_stat_activity
                                  WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid))) AS blocked
                """).fetchone()["blocked"]:
                    assert monotonic() < deadline
                    sleep(0.02)
            raced = future.result(timeout=5)
        assert raced.status_code == 409 and raced.json()["error"]["code"] == "SPEC_CHANGED"
        assert create(api, key="replay", form=form).json()["data"]["id"] == replayable["id"]
        payload = {"spec_id": spec_id, "expected_spec": displayed}
        stale = api.post(replacement, headers=owner, json=payload)
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "SPEC_CHANGED"
        assert api.get("jobs/" + original["id"], headers=headers()).json()["data"]["state"] == "accepted"
        current = db.execute(sql, (spec_id,)).fetchone()
        result = api.post(replacement, headers=owner, json={**payload, "expected_spec": current})
        assert result.status_code == 202 and result.json()["data"]["spec_name"] == current["name"]
        replay = api.post(replacement, headers=owner, json=payload)
        assert replay.status_code == 200 and replay.json()["data"]["id"] == result.json()["data"]["id"]
    finally:
        db.execute("UPDATE compute_spec SET name=%s,memory_mb=%s WHERE id=%s",
                   (displayed["name"], displayed["memory_mb"], spec_id))
