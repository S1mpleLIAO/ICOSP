"""A published version, its private world, and the live controls share one owner."""
import json
import os

import psycopg
import pytest

from icosp.modules.agents import router as apps
from icosp.modules.robotics import wheels
from test_agent_apps import drafts, headers

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")


def test_published_world_session_ownership(drafts, monkeypatch):
    client, options = drafts
    monkeypatch.setattr(wheels, "engine", apps.engine)
    values = dict(length=.55, width=.3, height=.1, wheel_radius=.075, wheelbase=.38,
                  track=.42, mass=6, wheel_mass=.3)
    cfg = dict(robot_type="wheeled", parameters={k: dict(value=v, source="manual", evidence="测试") for k,v in values.items()},
               joints=[dict(name=n, parent="base", axis="Y", lower=None, upper=None) for n in wheels.WHEELS])
    with psycopg.connect(options=options) as db:
        for version, status in enumerate(["draft", "published"], 1):
            db.execute("""INSERT INTO robotics_body_draft(id, owner, name, version, config)
                        VALUES (%s,'author','底盘',%s,%s)""", (status,version,json.dumps(dict(cfg,status=status))))
        for owner in ["author", "reader"]:
            world = dict(position=[1,4,.2], yaw=90, environment="obstacles", name="测试场")
            db.execute("INSERT INTO robotics_world(id,owner,config) VALUES (%s,%s,%s)",
                       (owner,owner,json.dumps(world)))
    path = "/api/v1/robotics/wheels/sessions"
    def start(body="published", world="author", user="author"):
        return client.post(path, json=dict(body_id=body,world_id=world), headers=headers(user))
    assert client.post(path, json=dict(body_id="published",world_id="flat")).status_code == 401
    assert start(body="draft").status_code == 404
    assert start(user="reader", world="flat").status_code == 404
    assert start(world="reader").status_code == 404
    response = start()
    assert response.status_code == 201, response.text
    item = response.json()["data"]
    assert item["version"] == 2 and item["world_id"] == "author"
    assert item["state"]["pose"][:3] == pytest.approx([1,4,.325])
    assert item["state"]["target"] == pytest.approx([1,5])
    assert len(item["geometry"]["blocks"]) == 2
    instance = path + "/" + item["id"]
    for operation in ["step", "reset"]:
        assert client.post(instance + "/" + operation, headers=headers("reader"), json={"mode":"forward"}).status_code == 404
    assert client.delete(instance, headers=headers("reader")).status_code == 404
    step = client.post(instance + "/step", json={"mode":"forward"}, headers=headers())
    assert step.status_code == 200 and step.json()["data"]["time"] > 0
    reset = client.post(instance + "/reset", headers=headers())
    assert reset.status_code == 200 and reset.json()["data"] == item["state"]
    assert client.delete(instance, headers=headers()).status_code == 204
    assert client.post(instance + "/reset", headers=headers()).status_code == 404
