"""Live Slurm-style local CPU scheduling through the development Web endpoint."""
import json
import re
import subprocess
import time
from datetime import datetime
from uuid import uuid4

import httpx
import psycopg
import pytest

from test_compute_live import disposable_compute_users, pytestmark
from test_identity_live import rejected, success


def login(api, account):
    credentials = {"identifier": account["username"], "password": account["password"]}
    return {"Authorization": "Bearer " + success(api.post("auth/sessions", json=credentials), 201)["access_token"]}


@pytest.fixture
def catalog():
    suffix = uuid4().hex[:14]
    pool_name, spec_name = "qa_pool_" + suffix, "qa_spec_" + suffix
    with psycopg.connect(autocommit=True) as db:
        assert db.execute("SELECT current_database(),current_user,inet_server_port()").fetchone() == (
            "icosp", "icosp", 55435)
        try:
            with (disposable_compute_users(2) as (manager, account),
                  httpx.Client(base_url="http://127.0.0.1:18080/api/v1/", trust_env=False, timeout=10) as api):
                db.execute("""INSERT INTO platform_user_role (user_id,role_id)
                              SELECT %s,id FROM platform_role WHERE code='superadmin'""", (manager["id"],))
                yield api, login(api, account), login(api, manager), pool_name, spec_name
        finally:
            db.execute("DELETE FROM compute_spec WHERE name=%s", (spec_name,))
            db.execute("DELETE FROM compute_pool WHERE name=%s", (pool_name,))


def catalog_row(api, path, headers, item_id):
    rows = success(api.get(path, headers=headers), 200)["items"]
    return next(row for row in rows if row["id"] == item_id)


@pytest.fixture
def published_spec(catalog):
    api, user, admin, pool_name, spec_name = catalog
    pools, specs = "compute/pools", "compute/specs"
    pool_form = {"name": pool_name, "cpu": 2, "memory_mb": 512, "enabled": True}
    rejected(api.post(pools, headers=user, json=pool_form), 403)
    pool = success(api.post(pools, headers=admin, json=pool_form), 201)
    spec_form = {"name": spec_name, "pool_id": pool["id"], "cpu": 2, "memory_mb": 256, "enabled": True}
    rejected(api.post(specs, headers=user, json=spec_form), 403)
    spec = success(api.post(specs, headers=admin, json=spec_form), 201)
    for path, item in ((pools, pool), (specs, spec)):
        route = f"{path}/{item['id']}"
        rejected(api.patch(route, headers=user, json={"enabled": False}), 403)
        for enabled in (False, True):
            edited = success(api.patch(route, headers=admin, json={"enabled": enabled}), 200)
            assert edited["enabled"] is enabled
        assert catalog_row(api, path, admin, item["id"])["enabled"]

    choice = catalog_row(api, specs, user, spec["id"])
    assert (choice["pool_id"], choice["cpu"], choice["memory_mb"]) == (pool["id"], 2, 256)
    return api, user, admin, pool["id"], choice["id"]


def test_two_jobs_share_last_two_cpus_and_release_capacity(published_spec, tmp_path):
    api, user, admin, pool_id, spec_id = published_spec
    pools = "compute/pools"
    body = {"kind": "slurm", "spec_id": spec_id, "template": "cpu_benchmark", "limit": 100000}

    def submit(name):
        submitted = success(api.post("jobs", headers={**user, "Idempotency-Key": uuid4().hex},
                                     json={**body, "name": name}), 202)
        assert submitted["state"] == "accepted" and submitted["executor"] == "local_cpu"
        return submitted["id"]

    first, second = submit("验收 A"), submit("验收 B")
    assert first != second
    allocations = f"{pools}/{pool_id}/allocations"
    rejected(api.get(allocations, headers=user), 403)
    exhausted = second_running = False
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        history = success(api.get("jobs", headers=user), 200)["items"]
        states = {job["id"]: job["state"] for job in history}
        assert all(state in {"accepted", "running", "succeeded"} for state in states.values()), states
        if states[first] == "running" and states[second] == "accepted":
            usage = catalog_row(api, pools, admin, pool_id)
            if (usage["used_cpu"], usage["used_memory_mb"]) == (2, 256):
                reserved = success(api.get(allocations, headers=admin), 200)["items"]
                if {row["id"]: row["state"] for row in reserved} == {first: "running", second: "accepted"}:
                    exhausted = True
        if states[second] == "running":
            assert states[first] == "succeeded"
            second_running = True
        if states[first] == states[second] == "succeeded":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Two jobs did not finish within 120 seconds")
    assert exhausted and second_running, "Missing running/accepted or succeeded/running observation"

    details = []
    for item_id in (first, second):
        path = "jobs/" + item_id
        job = success(api.get(path, headers=user), 200)
        assert job["state"] == "succeeded" and job["error"] is None
        assert job["executor"] == "local_cpu" and job["template"] == "cpu_benchmark"
        result = job["result"]
        assert result["limit"] == 100000 and result["cpu_seconds"] > 0 and result["iterations"] > 0
        assert re.fullmatch(r"[0-9a-f]{64}", result["sha256"])
        logs = success(api.get(path + "/logs", headers=user), 200)["items"]
        assert len(logs) >= 3 and any(row["stream"] == "stdout" for row in logs)
        assert [row["sequence"] for row in logs] == list(range(1, len(logs) + 1))
        assert all(row["text"].strip() for row in logs)
        details.append(job)
    assert datetime.fromisoformat(details[0]["ended_at"]) <= datetime.fromisoformat(details[1]["started_at"])
    usage = catalog_row(api, pools, admin, pool_id)
    assert (usage["used_cpu"], usage["used_memory_mb"]) == (0, 0)

    path = f"jobs/{first}/batch-script"
    rejected(api.get(path, headers=admin), 404)
    export = success(api.get(path, headers=user), 200)
    assert export["filename"] == f"icosp-{first}.sbatch"
    script = tmp_path / export["filename"]
    script.write_text(export["content"], encoding="utf-8")
    directives = set(export["content"].splitlines())
    assert {"#SBATCH --cpus-per-task=2", "#SBATCH --mem=256M", "#SBATCH --ntasks=1"} <= directives
    run = subprocess.run(["/bin/sh", script], cwd=tmp_path, env={"PATH": "/usr/bin:/bin"},
                         capture_output=True, text=True, timeout=70, check=True)
    lines = run.stdout.splitlines()
    assert len(lines) > 1 and all(line.strip() for line in lines)
    standalone = json.loads(lines[-1])
    assert standalone["limit"] == 100000 and standalone["iterations"] > 0 and standalone["cpu_seconds"] > 0
    assert re.fullmatch(r"[0-9a-f]{64}", standalone["sha256"])


def test_container_holds_selected_resources_until_stopped(published_spec):
    api, user, admin, pool_id, spec_id = published_spec
    form = {"kind": "container", "name": "资源保留验收", "spec_id": spec_id}
    job = success(api.post("jobs", headers={**user, "Idempotency-Key": uuid4().hex}, json=form), 202)
    path = "jobs/" + job["id"]
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            instance = success(api.get(path, headers=user), 200)
            assert instance["state"] in {"accepted", "running"}
            logs = success(api.get(path + "/logs", headers=user), 200)["items"]
            if instance["state"] == "running" and any("容器" in row["text"] and "启动" in row["text"] for row in logs):
                break
            time.sleep(0.2)
        else:
            pytest.fail("Worker did not report the running local container")
        usage = catalog_row(api, "compute/pools", admin, pool_id)
        assert (usage["used_cpu"], usage["used_memory_mb"]) == (2, 256)
        rejected(api.post(path + "/stop", headers=admin), 404)
        rejected(api.get(path + "/batch-script", headers=user), 409)
    finally:
        success(api.post(path + "/stop", headers=user), 200)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        instance = success(api.get(path, headers=user), 200)
        if instance["state"] == "cancelled":
            break
        assert instance["state"] == "running"
        time.sleep(0.15)
    else:
        pytest.fail("Stopped container did not release its allocation")
    repeated = success(api.post(path + "/stop", headers=user), 200)
    assert repeated["ended_at"] == instance["ended_at"]
    usage = catalog_row(api, "compute/pools", admin, pool_id)
    assert (usage["used_cpu"], usage["used_memory_mb"]) == (0, 0)
