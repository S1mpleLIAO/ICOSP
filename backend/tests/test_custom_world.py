"""Exercise custom world storage, ownership and immutable E1 terrain replay."""
import os

import pytest

from icosp.modules.agents import router as apps
from icosp.modules.robotics import router, viewer
from test_agent_apps import drafts, headers

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")
PATH = "/api/v1/robotics"


@pytest.mark.parametrize("with_objects", [False, True])
def test_private_world_round_trip_and_recorded_terrain(drafts, monkeypatch, with_objects):
    client, _ = drafts
    for module in (router, viewer):
        monkeypatch.setattr(module, "engine", apps.engine)
    box = dict(x=3, y=-2, length=1.2, width=.8, height=.4)
    form = dict(name="私有地形", position=[1, 0, 0], yaw=15, environment="custom", boxes=[box])
    if with_objects:
        form["objects"] = [dict(kind="ball", x=1.1, y=.05, radius=.12), dict(kind="goal", x=1)]
    saved = client.post(PATH + "/worlds", headers=headers(), json=form)
    assert saved.status_code == 201, saved.text
    world = saved.json()["data"]
    if with_objects:
        assert [obj["kind"] for obj in world["objects"]] == ["ball", "goal"]
        assert world["objects"][0]["mass"] == 1
    else:
        assert world == dict(form, id=world["id"], body="e1")
    for user, present in (("author", True), ("reader", False)):
        items = client.get(PATH + "/workspace", headers=headers(user)).json()["data"]["worlds"]
        assert (world in items) == present

    sessions = PATH + "/viewer/sessions"
    def open_session(user="author", **spec):
        return client.post(sessions, headers=headers(user), json=spec)
    def frames(key):
        response = client.get(f"{sessions}/{key}/frames?start=0&count=3", headers=headers())
        assert response.status_code == 200, response.text
        return response.json()["data"]["frames"]
    def close(key):
        assert client.delete(f"{sessions}/{key}", headers=headers()).status_code == 204

    live_spec = dict(mode="tracking", position=form["position"], yaw=form["yaw"], environment="custom",
                     objects=form.get("objects", []))
    session = open_session(**live_spec, boxes=[box]).json()["data"]
    assert session["blocks"] == [dict(position=[3, -2, .2], half_size=[.6, .4, .2])]
    poses = frames(session["id"])
    if with_objects:
        assert poses[0]["goals"] == [dict(index=1, robot=True, objects=[0])]
        assert poses[0]["object_poses"] != poses[-1]["object_poses"]
        assert session["objects"] == world["objects"]
    config = dict(asset_id="dance1", world_id=world["id"], mode="physics", frame=2)
    run = client.post(PATH + "/runs", headers=headers(), json=dict(config, session_id=session["id"]))
    assert run.status_code == 201, run.text
    assert run.json()["data"]["world"] == world
    close(session["id"])

    wrong = open_session(**live_spec, boxes=[]).json()["data"]
    assert wrong["blocks"] == []
    frames(wrong["id"])
    mismatch = client.post(PATH + "/runs", headers=headers(), json=dict(config, session_id=wrong["id"]))
    assert mismatch.status_code == 409 and mismatch.json()["error"]["code"] == "VIEWER_CONFIG"
    close(wrong["id"])

    run_id = run.json()["data"]["id"]
    assert open_session(user="reader", run_id=run_id).status_code == 404
    replay = open_session(run_id=run_id).json()["data"]
    assert replay["blocks"] == session["blocks"] and replay["count"] == len(poses)
    assert replay["objects"] == session["objects"]
    assert frames(replay["id"]) == poses
    close(replay["id"])
