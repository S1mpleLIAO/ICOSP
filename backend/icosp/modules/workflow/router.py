"""Private workflow canvas, validation and execution."""
from fastapi import APIRouter, Query, Request

from icosp.core.db import engine
from icosp.core.errors import success
from icosp.modules.identity.auth import current_session
from . import runtime, service
from .graph import Execute, Graph, Save, analyze

router = APIRouter(prefix="/workflows/{draft_id}")


def authorize(conn, request, draft_id):
    owner = current_session(conn, request)["user_id"]
    service.owned(conn, owner, draft_id)
    return owner


@router.get("/graph")
def read_graph(draft_id: str, request: Request):
    with engine.connect() as conn:
        authorize(conn, request, draft_id)
        return success(request, service.graph(conn, draft_id))


@router.put("/graph")
def save_graph(draft_id: str, body: Save, request: Request):
    with engine.begin() as conn:
        owner = current_session(conn, request)["user_id"]
        return success(request, service.save(conn, owner, draft_id, body))


@router.get("/catalog")
def catalog(draft_id: str, request: Request):
    with engine.connect() as conn:
        return success(request, service.catalog(conn, authorize(conn, request, draft_id)))


@router.post("/validate")
def validate(draft_id: str, body: Graph, request: Request):
    with engine.connect() as conn:
        resources = service.catalog(conn, authorize(conn, request, draft_id))
        issues, _, _ = analyze(body, resources)
        return success(request, {"valid": not issues, "issues": issues})


@router.post("/runs")
def run(draft_id: str, body: Execute, request: Request):
    return success(request, runtime.run(engine, request, draft_id, body))


@router.get("/runs")
def history(draft_id: str, request: Request, cursor: str | None = Query(default=None, min_length=1, max_length=32),
            limit: int = Query(default=100, ge=1, le=100)):
    with engine.begin() as conn:
        authorize(conn, request, draft_id)
        return success(request, service.history_page(conn, draft_id, cursor, limit))


@router.get("/runs/{run_id}")
def detail(draft_id: str, run_id: str, request: Request):
    with engine.begin() as conn:
        authorize(conn, request, draft_id)
        return success(request, service.history(conn, draft_id, run_id))
