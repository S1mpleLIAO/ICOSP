"""Verify private world, asset and experiment ownership against the full migration chain."""
import os

import pytest

from icosp.modules.agents import router as apps
from icosp.modules.robotics import router
from test_agent_apps import drafts, headers

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")
PATH = "/api/v1/robotics"


def test_import_and_reopen_private_experiment(drafts, monkeypatch):
    client, _ = drafts
    monkeypatch.setattr(router, "engine", apps.engine)
    assert client.get(PATH + "/workspace").status_code == 401
    world = dict(name="测试世界", position=[1, 0, 0], yaw=90, environment="obstacles")
    response = client.post(PATH + "/worlds", headers=headers(), json=world)
    assert response.status_code == 201
    world_id = response.json()["data"]["id"]
    line = ",".join(map(str, [0, 0, 1, 0, 0, 0, 1] + [0] * 24))
    files = {"file": ("测试动作.csv", line.encode(), "text/csv")}
    def upload():
        res = client.post(PATH + "/assets", headers=headers(), files=files)
        assert res.status_code == 201
        return res.json()["data"]["id"]
    asset = upload()
    assert upload() == asset
    download = PATH + "/assets/" + asset + "/file"
    assert client.get(download, headers=headers()).content == line.encode()
    assert client.get(download, headers=headers("reader")).status_code == 404
    run = dict(asset_id=asset, world_id=world_id, mode="reference")
    assert client.post(PATH + "/runs", headers=headers("reader"), json=run).status_code == 404
    assert client.post(PATH + "/runs", headers=headers(), json=run).status_code == 201
    workspace = client.get(PATH + "/workspace", headers=headers()).json()["data"]
    assert workspace["runs"][0]["world"] == dict(**world, body="e1", id=world_id)
    assert workspace["runs"][0]["asset_name"] == "测试动作.csv"
    assert client.get(PATH + "/workspace", headers=headers("reader")).json()["data"]["runs"] == []
    assert client.post(PATH + "/assets", headers=headers(), files={"file": ("bad.csv", b"abc")}).status_code == 400


def test_recorded_physics_survives_session_close(drafts, monkeypatch):
    from icosp.modules.robotics import viewer
    client, _ = drafts
    monkeypatch.setattr(router, "engine", apps.engine)
    monkeypatch.setattr(viewer, "engine", apps.engine)
    prefix = PATH + "/viewer/sessions"
    start = client.post(prefix, json={"motion_id":"dance1","mode":"tracking"}, headers=headers())
    assert start.status_code == 200, start.text
    key = start.json()["data"]["id"]
    def frames(session):
        res = client.get(f"{prefix}/{session}/frames?start=0&count=4", headers=headers())
        assert res.status_code == 200, res.text
        return res.json()["data"]["frames"]
    actual = frames(key)
    config = dict(world_id="flat", asset_id="dance1", mode="physics", session_id=key, frame=3)
    saved = client.post(PATH + "/runs", json=config, headers=headers())
    assert saved.status_code == 201, saved.text
    item = saved.json()["data"]
    assert item["recorded_frames"] == 4
    client.delete(prefix+"/"+key, headers=headers())
    assert client.post(prefix, json={"run_id":item["id"]}, headers=headers("reader")).status_code == 404
    reopened = client.post(prefix, json={"run_id":item["id"]}, headers=headers())
    assert reopened.status_code == 200, reopened.text
    session = reopened.json()["data"]
    assert session["count"] == 4
    assert frames(session["id"]) == actual
    assert client.delete(prefix+"/"+session["id"], headers=headers()).status_code == 204


def test_model_draft_history(drafts, monkeypatch):
    from icosp.modules.robotics import bodies
    client, _ = drafts
    monkeypatch.setattr(bodies, "engine", apps.engine)
    path = PATH + "/body-drafts"
    joint = dict(name="knee", parent="base", axis="Y", lower=0, upper=1.2)
    body = dict(name="腿部草稿", robot_type="biped", sources=["设计图.png"], joints=[joint])
    for version in (1, 2):
        res = client.post(path, headers=headers(), json=body)
        assert res.status_code == 201, res.text
        assert res.json()["data"]["version"] == version
    assert client.post(path, headers=headers(), json=dict(body,joints=[dict(joint,parent="knee")])).status_code == 400
    assert client.get(path, headers=headers("reader")).json()["data"]["items"] == []
    assert len(client.get(path, headers=headers()).json()["data"]["items"]) == 2


def test_world_catalog_only_offers_my_reviewed_versions(drafts, monkeypatch):
    from icosp.modules.robotics import bodies
    from icosp.modules.robotics.wheel_spec import WHEELS

    client, _ = drafts
    for module in (router, bodies):
        monkeypatch.setattr(module, "engine", apps.engine)
    path = PATH + "/body-drafts"
    draft = dict(name="测试底盘", robot_type="wheeled", joints=[], sources=[])
    assert client.post(path, headers=headers(), json=draft).status_code == 201
    draft["status"] = "published"
    assert client.post(path, headers=headers(), json=draft).status_code == 400
    draft["joints"] = [dict(name=n, parent="base", axis="Y", lower=None, upper=None) for n in WHEELS]
    values = dict(length=.6, width=.3, height=.12, wheelbase=.4, wheel_radius=.08, track=.44, mass=5, wheel_mass=.2)
    draft["parameters"] = {k: dict(value=v, source="table", evidence="测试参数表") for k, v in values.items()}
    draft["parameters"]["mass"] = dict(value=5, source="estimated", evidence="资料估算")
    denied = client.post(path, headers=headers(), json=draft)
    assert denied.status_code == 400 and denied.json()["error"]["code"] == "ROBOTICS_BODY_ESTIMATES"
    draft["accept_estimates"] = True
    result = client.post(path, headers=headers(), json=draft)
    assert result.status_code == 201, result.text
    published = result.json()["data"]
    assert published["version"] == 2 and published["parameters"] == draft["parameters"]
    assert client.get(PATH + "/workspace", headers=headers()).json()["data"]["bodies"] == [
        dict(id=published["id"], name=draft["name"], version=2)]
    assert client.get(PATH + "/workspace", headers=headers("reader")).json()["data"]["bodies"] == []
