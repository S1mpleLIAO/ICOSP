"""Exercise validated drawing analysis without paid calls or a live database."""
import asyncio
from contextlib import nullcontext
import io
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from PIL import Image

from icosp.core.errors import ApiError
from icosp.modules.robotics import flash


def png():
    image = io.BytesIO()
    Image.new("RGB", (12, 12), "white").save(image, format="PNG")
    return image.getvalue()


def raw_draft():
    return dict(name="底盘", joints=[], parameters={
        "length": {"value": 0.6, "source": "drawing", "evidence": "图上标注 600 mm"},
        "mass": {"value": 12, "source": "table", "evidence": "表格质量行 12 kg"},
    }, notes=["轮质量需补录"])


@pytest.fixture
def endpoint(monkeypatch):
    app = FastAPI()
    app.include_router(flash.router)

    @app.middleware("http")
    async def identify(request, call_next):
        request.state.request_id = "test"
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def error(request, exc):
        return JSONResponse({"code": exc.code}, status_code=exc.status)

    monkeypatch.setattr(flash, "engine", SimpleNamespace(connect=lambda: nullcontext(None)))
    return TestClient(app)


def post(client, image=None, csv=b"name,value\nmass,12", filename="data.csv"):
    return client.post("/robotics/body-drafts/analyze", data={"robot_type": "wheeled"}, files={
        "drawing": ("drawing.png", png() if image is None else image, "image/png"),
        "sheet": (filename, csv, "text/csv"),
    })


def test_auth_and_concurrency_precede_provider(endpoint, monkeypatch):
    assert post(endpoint).status_code == 401
    monkeypatch.setattr(flash, "_authenticate", lambda request: None)
    monkeypatch.setattr(flash, "SLOTS", SimpleNamespace(acquire=lambda blocking: False))
    assert post(endpoint).status_code == 429


@pytest.mark.parametrize("kwargs,status", [
    ({"image": b"pretend png"}, 400),
    ({"image": png()[:-20]}, 400),
    ({"csv": b"%PDF\x00"}, 400),
    ({"csv": b"one column only"}, 400),
    ({"filename": "sheet.xlsx"}, 400),
    ({"csv": b"x" * (flash.CSV_LIMIT + 1)}, 413),
])
def test_invalid_materials(endpoint, monkeypatch, kwargs, status):
    monkeypatch.setattr(flash, "_authenticate", lambda request: None)
    assert post(endpoint, **kwargs).status_code == status


def test_reviewable_draft(endpoint, monkeypatch):
    async def extract(image, mime, csv, kind):
        assert mime == "image/png" and image == png()
        assert "mass,12" in csv and kind == "wheeled"
        return raw_draft()
    monkeypatch.setattr(flash, "_authenticate", lambda request: None)
    monkeypatch.setattr(flash, "_extract", extract)
    r = post(endpoint)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["model"] == "deepseek-flash"
    assert data["sources"] == ["drawing.png", "data.csv"] and data["joints"] == []
    assert data["parameters"]["length"] == raw_draft()["parameters"]["length"]
    assert data["parameters"]["wheel_mass"]["value"] is None
    assert data["parameters"]["wheel_mass"]["source"] == "unknown"


@pytest.mark.parametrize("value,source", [(True, "drawing"), (None, "estimated"), (3.0, "unknown"),
                                            (2, "manual"), (float("nan"), "table"), (-2, "table")])
def test_reject_invalid_model_parameters(value, source):
    draft = raw_draft()
    draft["parameters"]["height"] = dict(value=value, source=source, evidence="标注")
    with pytest.raises(ApiError, match="参数无效"):
        flash._result(draft, "wheeled", ["example.png", "data.csv"])


def test_credential_file(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    path = tmp_path / "deepseek.env"
    for content in ("example-token\n", 'export DEEPSEEK_API_KEY="example-token"\n'):
        path.write_text(content)
        assert flash._credential() == "example-token"
    path.write_text("ANOTHER_SERVICE_KEY=example-token")
    with pytest.raises(ApiError, match="尚未配置"):
        flash._credential()


def test_provider_request_and_error_privacy(monkeypatch):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(flash, "_credential", lambda: "test-token")

    def failing_provider(request):
        body = json.loads(request.content)
        assert str(request.url) == flash.ENDPOINT and body["model"] == flash.MODEL
        assert request.headers["authorization"] == "Bearer test-token"
        assert body["messages"][-1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
        assert "mass,12" in body["messages"][-1]["content"][0]["text"]
        return httpx.Response(400, json={"error": "sensitive provider diagnostic"})
    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(failing_provider))

    monkeypatch.setattr(flash.httpx, "AsyncClient", client)
    with pytest.raises(ApiError) as err:
        asyncio.run(flash._extract(png(), "image/png", "name,value\nmass,12", "wheeled"))
    assert err.value.code == "ROBOTICS_FLASH_UPSTREAM"
    assert "sensitive" not in str(err.value)


def test_custom_drawing_without_parameter_sheet(endpoint, monkeypatch):
    async def extract(image, mime, csv, kind):
        assert csv is None and kind == "other"
        return dict(name="巡检机械臂", joints=[], parameters={}, notes=[])

    monkeypatch.setattr(flash, "_authenticate", lambda request: None)
    monkeypatch.setattr(flash, "_extract", extract)
    response = endpoint.post("/robotics/body-drafts/analyze", data={"robot_type": "other"},
                             files={"drawing": ("arm.png", png(), "image/png")})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["sources"] == ["arm.png"]
    assert response.json()["data"]["parameters"] == {}
