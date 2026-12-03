"""Exercise resource-pool administration through authenticated HTTP and isolated PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
import pytest

from compute_pg import compute_schema
from icosp.api import app
from icosp.modules.compute import catalog, router, worker

ADMIN = {"Authorization": "Bearer loc_alpha"}
USER = {"Authorization": "Bearer loc_bravo"}


def read(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


@pytest.fixture
def resources(compute_schema, monkeypatch):
    schema, isolated = compute_schema
    monkeypatch.setattr(catalog, "engine", isolated)
    monkeypatch.setattr(router, "engine", isolated)
    monkeypatch.setenv("ICOSP_LOCAL_BUDGET_CPU", "64")
    monkeypatch.setenv("ICOSP_LOCAL_BUDGET_MEMORY_MB", "32768")
    with (TestClient(app, base_url="http://testserver/api/v1/") as api,
          psycopg.connect(options="-c search_path=" + schema, autocommit=True, row_factory=dict_row) as db):
        db.execute("""INSERT INTO platform_user_role(user_id, role_id)
                      SELECT 'alpha', id FROM platform_role WHERE code='superadmin' ON CONFLICT DO NOTHING""")
        pool = read(api.post("compute/pools", headers=ADMIN,
                             json={"name": uuid4().hex, "cpu": 8, "memory_mb": 2048}), 201)
        spec = read(api.post("compute/specs", headers=ADMIN,
                             json={"pool_id": pool["id"], "name": "初始规格", "cpu": 1, "memory_mb": 256}), 201)
        yield api, db, pool["id"], spec["id"]
        db.execute("DELETE FROM compute_job WHERE pool_id=%s", (pool["id"],))


def submit(api, spec, *, kind="container"):
    return api.post("jobs", headers={**USER, "Idempotency-Key": uuid4().hex},
                    json={"name": "测试作业", "kind": kind, "spec_id": spec})


def test_floor_snapshot_and_allocation_privacy(resources):
    api, db, pool, spec = resources
    path, offering = f"compute/pools/{pool}", f"compute/specs/{spec}"
    allocations = path + "/allocations"
    running = [read(submit(api, spec), 202)["id"] for _ in range(2)]
    db.execute("""UPDATE compute_job SET state='running',started_at=now(),expires_at=now()+interval '1 day'
                  WHERE id=ANY(%s)""", (running,))
    read(api.post("jobs/" + running[0] + "/stop", headers=USER))
    read(api.patch(offering, headers=ADMIN, json={"cpu": 3, "memory_mb": 1024, "name": "扩大规格"}))
    queued = read(submit(api, spec), 202)["id"]
    read(api.patch(offering, headers=ADMIN, json={"cpu": 4, "memory_mb": 384, "name": "当前规格"}))
    assert api.get(allocations, headers=USER).status_code == 403
    assert api.post("jobs/" + running[0] + "/stop", headers=ADMIN).status_code == 404
    public = read(api.get("compute/pools", headers=USER))
    row = next(p for p in public["items"] if p["id"] == pool)
    assert "capacity_floor" not in row and row["queued_count"] == 1
    items = read(api.get(allocations, headers=ADMIN))["items"]
    assert [item["state"] for item in items] == ["running", "running", "accepted"]
    assert all(item["owner_name"] == "bravo" for item in items)
    assert all(item["started_at"] and item["expires_at"] for item in items[:2])
    assert items[0]["releasing"] and items[-1]["expires_at"] is None
    old = read(api.get("jobs/" + running[1], headers=USER))
    requested = read(api.get("jobs/" + queued, headers=USER))
    assert (old["cpu"], old["memory_mb"], old["spec_name"]) == (1, 256, "初始规格")
    assert (requested["cpu"], requested["memory_mb"], requested["spec_name"]) == (3, 1024, "扩大规格")

    def check_floor(cpu, mb):
        row = next(p for p in read(api.get("compute/pools", headers=ADMIN))["items"] if p["id"] == pool)
        floor = row["capacity_floor"]
        assert (floor["cpu"], floor["memory_mb"]) == (cpu, mb)
        assert floor["running"] == {"cpu": 2, "memory_mb": 512}
        for body in ({"cpu": cpu - 1}, {"memory_mb": mb - 1}):
            error = api.patch(path, headers=ADMIN, json=body)
            assert error.status_code == 409
            assert f"{cpu} 核 / {mb} MiB" in error.json()["error"]["message"]
        read(api.patch(path, headers=ADMIN, json={"cpu": cpu, "memory_mb": mb}))
        return floor

    floor = check_floor(4, 1024)
    assert floor["largest_spec"] == {"cpu": 4, "memory_mb": 384}
    assert floor["largest_request"] == {"cpu": 3, "memory_mb": 1024}
    read(api.patch(offering, headers=ADMIN, json={"enabled": False}))
    check_floor(3, 1024)
    read(api.post("jobs/" + queued + "/stop", headers=USER))
    check_floor(2, 512)


def test_intake_races_submission_and_drains_in_fifo_order(resources, monkeypatch):
    api, db, pool, spec = resources
    path = f"compute/pools/{pool}"
    first = read(submit(api, spec, kind="slurm"), 202)
    gate = Barrier(2)

    def race_submit():
        gate.wait(5)
        return submit(api, spec, kind="slurm")

    with ThreadPoolExecutor() as executor:
        future = executor.submit(race_submit)
        gate.wait(5)
        # A reduced host budget must still allow the operator to retire an existing pool.
        with monkeypatch.context() as config:
            config.setenv("ICOSP_LOCAL_BUDGET_CPU", "1")
            closed = read(api.patch(path, headers=ADMIN, json={"draining": True}))
        raced = future.result(timeout=8)
    assert closed["enabled"] and closed["draining"] and raced.status_code in (202, 409)
    assert api.patch(path, headers=USER, json={"draining": False}).status_code == 403
    assert submit(api, spec).status_code == 409
    assert api.patch(path, headers=ADMIN, json={"enabled": False}).status_code == 409
    assert not any(s["id"] == spec for s in read(api.get("compute/specs", headers=USER))["items"])
    assert any(s["id"] == spec for s in read(api.get("compute/specs", headers=ADMIN))["items"])
    resumed = read(api.patch(path, headers=ADMIN, json={"draining": False}))
    assert resumed["enabled"] and not resumed["draining"]
    last = read(submit(api, spec, kind="slurm"), 202)
    read(api.patch(path, headers=ADMIN, json={"draining": True}))
    expected = [first]
    if raced.status_code == 202:
        expected.append(read(raced, 202))
    for job in [*expected, last]:
        worker.complete_drains(db)
        assert worker.claim(db)["id"] == job["id"]
        worker.finish(db, job["id"], result={})
    worker.complete_drains(db)
    assert db.execute("SELECT enabled,draining FROM compute_pool WHERE id=%s", (pool,)).fetchone() == {
        "enabled": False, "draining": False}
    assert api.patch(path, headers=ADMIN, json={"draining": False}).status_code == 409
    read(api.patch(path, headers=ADMIN, json={"enabled": True}))
    empty = read(api.patch(path, headers=ADMIN, json={"draining": True}))
    assert not empty["enabled"] and not empty["draining"]


def test_gpu_offering_uses_pool_hardware(resources):
    api, _, cpu_pool, _ = resources
    form = {"pool_id": cpu_pool, "name": "GPU 自动带入", "cpu": 2, "memory_mb": 256}
    assert api.post("compute/specs", headers=ADMIN, json={**form, "gpu_count": 1}).status_code == 400
    pool = read(api.post("compute/pools", headers=ADMIN, json={
        "name": "GPU-" + uuid4().hex, "cpu": 16, "memory_mb": 4096, "gpu_count": 2, "gpu_model": "测试卡"
    }), 201)
    form["pool_id"] = pool["id"]
    created = read(api.post("compute/specs", headers=ADMIN, json=form), 201)
    assert created["gpu_count"] == 1
    specs = read(api.get("compute/specs", headers=USER))["items"]
    row = next(item for item in specs if item["id"] == created["id"])
    assert row["gpu_model"] == "测试卡"
    assert submit(api, created["id"]).json()["error"]["code"] == "GPU_EXECUTOR_UNAVAILABLE"
    assert api.patch("compute/specs/" + created["id"], headers=ADMIN, json={"gpu_count": 3}).status_code == 409


def test_requested_image_replay_and_retained_details(resources):
    api, _, _, spec = resources
    tag = "ubuntu:24.04"
    image_path = "compute/images/" + tag
    assert api.patch(image_path, headers=USER, json={"enabled": False}).status_code == 403
    headers = {**USER, "Idempotency-Key": uuid4().hex}
    form = {"name": "系统镜像申请", "kind": "container", "spec_id": spec, "requested_image": tag}
    job = read(api.post("jobs", headers=headers, json=form), 202)
    assert job["requested_image"] == tag and job["image"] == "icosp-local-busybox:1"
    read(api.patch(image_path, headers=ADMIN, json={"enabled": False}))
    try:
        assert tag not in {row["tag"] for row in read(api.get("compute/images", headers=USER))["items"]}
        assert read(api.post("jobs", headers=headers, json=form))["id"] == job["id"]
        assert api.post("jobs", headers=headers, json={**form, "requested_image": "centos:7"}).status_code == 409
        assert api.post("jobs", headers={**USER, "Idempotency-Key": uuid4().hex}, json=form).status_code == 409
        read(api.patch("compute/specs/"+spec, headers=ADMIN, json={"scenario": "新的应用场景"}))
        detail = read(api.get("jobs/"+job["id"], headers=USER))
        assert detail["requested_image"] == tag and detail["product_details"]["scenario"] == "通用计算"
    finally:
        read(api.patch(image_path, headers=ADMIN, json={"enabled": True}))
