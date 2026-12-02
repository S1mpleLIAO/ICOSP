"""Exercise job ownership, retries and durable media in an isolated schema."""
import json
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from icosp.modules.aigc import router, worker
from icosp.modules.agents import router as apps
from test_agent_apps import drafts, headers

pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="needs project PostgreSQL")
PATH = "/api/v1/aigc/videos"


def test_video(drafts, monkeypatch, tmp_path):
    client, _ = drafts
    monkeypatch.setattr(router, "engine", apps.engine)
    monkeypatch.setenv("ICOSP_VIDEO_DIR", str(tmp_path))
    token = headers(key=str(uuid4()))
    params = dict(model="seedance2.0", duration=4, prompt="湖面", aspect_ratio="16:9")
    assert client.post(PATH, json=params).status_code in (400, 401)
    for invalid in [dict(duration=20), dict(seed=3), dict(width=864), dict(prompt=" ")]:
        assert client.post(PATH, json=params | invalid, headers=token).status_code == 400
    def submit():
        res = client.post(PATH, json=params, headers=token)
        assert res.status_code == 202
        return res.json()["data"]["id"]
    job_id = submit()
    assert submit() == job_id
    assert client.post(PATH, json=params | {"duration": 5}, headers=token).status_code == 409
    assert client.get(PATH, headers=headers("reader")).json()["data"]["items"] == []
    media = PATH + "/" + job_id + "/media"
    assert client.get(media, headers=headers("reader")).status_code == 404
    assert client.get(media, headers=token).status_code == 409
    mp4 = b"\x00\x00\x00\x18ftypisom"
    calls = []
    def provider(req):
        calls.append(req)
        if req.method == "POST":
            assert json.loads(req.content)["prompt"] == "湖面"
            assert req.headers["Idempotency-Key"] == job_id
            if len(calls) == 1:
                return httpx.Response(429, headers={"Retry-After":"600"})
            return httpx.Response(200, json={"task_id":"upstream"})
        if req.url.host == "cdn.example":
            assert "Authorization" not in req.headers
            return httpx.Response(200, content=mp4)
        return httpx.Response(200, json={"status":"completed", "url":"https://cdn.example/video"})
    with httpx.Client(transport=httpx.MockTransport(provider)) as upstream:
        for step in range(3):
            assert worker.tick(apps.engine, upstream, "test")
            with apps.engine.begin() as conn:
                if step == 0:
                    assert conn.execute(text("SELECT due > now()+interval '590 seconds' FROM aigc_video")).scalar()
                conn.execute(text("UPDATE aigc_video SET due=now()"))
    assert client.get(media, headers=token).content == mp4
    assert client.get(media, headers=headers("reader")).status_code == 404


@pytest.mark.parametrize("model", ["video-fast", "video-cinema-a", "video-cinema-b", "seedance2.0", "seedance2.5"])
def test_text_video_parameters(model, drafts, monkeypatch):
    client, _ = drafts
    monkeypatch.setattr(router, "engine", apps.engine)
    token = headers(key=str(uuid4()))
    geometry = {"aspect_ratio": "9:16"} if model.startswith("seedance") else {"width": 768, "height": 1344}
    params = dict(model=model, prompt="林间清晨", soundscape="鸟鸣", music="轻钢琴", duration=15, **geometry)
    if model != "seedance2.0":
        params["seed"] = 2026
    for invalid in [{"duration": 16}, {"duration": 1.5}, {"prompt": "林" * 4998}]:
        assert client.post(PATH, json=params | invalid, headers=token).status_code == 400
    res = client.post(PATH, json=params, headers=token)
    assert res.status_code == 202
    assert res.json()["data"]["params"]["music"] == "轻钢琴"

    def receive(req):
        body = json.loads(req.content)
        assert body["prompt"] == "林间清晨\n声音描述：鸟鸣\n配乐描述：轻钢琴"
        assert "music" not in body and "soundscape" not in body
        assert body.get("seed") == params.get("seed")
        assert body["duration"] == 15
        return httpx.Response(200, json={"task_id": "example"})

    with httpx.Client(transport=httpx.MockTransport(receive)) as upstream:
        assert worker.tick(apps.engine, upstream, "test")
