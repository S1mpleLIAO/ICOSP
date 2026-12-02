"""Check custom drawing versions and private source files in an isolated schema."""
import io
import json
import os

from PIL import Image
import pytest

from icosp.modules.agents import router as apps
from icosp.modules.robotics import bodies
from test_agent_apps import drafts, headers

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires project PostgreSQL")
PATH = "/api/v1/robotics/body-drafts"


def test_save_reopen_custom_drawing(drafts, monkeypatch):
    client, _ = drafts
    monkeypatch.setattr(bodies, "engine", apps.engine)
    image = io.BytesIO()
    Image.new("RGB", (12, 12), "white").save(image, "PNG")
    content = image.getvalue()
    config = dict(name="自绘巡检臂", robot_type="other", joints=[], sources=["arm.png"])
    files = {"drawing": ("arm.png", content, "image/png")}
    response = client.post(PATH+"/with-files", headers=headers(), data={"draft": json.dumps(config)}, files=files)
    assert response.status_code == 201, response.text
    first = response.json()["data"]
    assert first["has_files"] and first["sources"] == ["arm.png"]
    source = PATH+"/"+first["id"]+"/files/"
    assert client.get(source+"drawing", headers=headers()).content == content
    assert client.get(source+"sheet", headers=headers()).status_code == 404
    assert client.get(source+"drawing", headers=headers("reader")).status_code == 404
    assert client.post(PATH, headers=headers("reader"), json=dict(config, source_version=first["id"])).status_code == 404
    updated = client.post(PATH, headers=headers(), json=dict(config, source_version=first["id"]))
    assert updated.status_code == 201, updated.text
    second = updated.json()["data"]
    assert second["version"] == 2 and second["has_files"]
    assert client.get(PATH+"/"+second["id"]+"/files/drawing", headers=headers()).content == content
    assert [r["id"] for r in client.get(PATH, headers=headers()).json()["data"]["items"]] == [second["id"], first["id"]]

    files["sheet"] = ("arm.csv", b"name,value\nmass,2", "text/csv")
    with_table = client.post(PATH+"/with-files", headers=headers(), data={"draft": json.dumps(config)}, files=files)
    assert with_table.status_code == 201, with_table.text
    row = with_table.json()["data"]
    assert row["sources"] == ["arm.png", "arm.csv"]
    assert client.get(PATH+"/"+row["id"]+"/files/sheet", headers=headers()).content == b"name,value\nmass,2"
    assert client.post(PATH+"/with-files", headers=headers(), data={"draft": json.dumps(config)},
                       files={"drawing": ("bad.png", b"bogus", "image/png")}).status_code == 400
