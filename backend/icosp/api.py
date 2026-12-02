import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException

from icosp.core.db import engine
from icosp.core.errors import ApiError, success
from icosp.modules.robotics.flash import router as robotics_flash
from icosp.modules.robotics.wheels import router as robotics_wheels
from icosp.modules.robotics.bodies import router as robotics_bodies
from icosp.modules.robotics.router import router as robotics_router
from icosp.modules.robotics.viewer import router as robotics_viewer
from icosp.modules.aigc.router import router as aigc_router
from icosp.modules.agent_gateway.router import router as gateway_router
from icosp.modules.agents.knowledge.router import router as knowledge_router
from icosp.modules.assets.model_router import router as model_router
from icosp.modules.agents.integrations import router as tool_management_router
from icosp.modules.agents.materials import router as materials_router
from icosp.modules.agents.openapi_imports import router as openapi_import_router
from icosp.modules.workflow.publication_router import router as workflow_tool_router
from icosp.modules.agents.mcp_router import router as mcp_router
from icosp.modules.workflow.router import router as workflow_router
from icosp.modules.agents.preview import router as preview_router
from icosp.modules.agents.router import router as agent_app_router
from icosp.modules.compute.router import router as compute_router
from icosp.modules.identity.group_request_routes import router as group_request_router
from icosp.modules.identity.management_routes import router as management_router
from icosp.modules.identity.password_routes import router as password_router
from icosp.modules.identity.router import router as identity_router

app = FastAPI(title="ICOSP", version="0.1.0")
app.include_router(robotics_flash, prefix="/api/v1")
app.include_router(robotics_wheels, prefix="/api/v1")
app.include_router(robotics_bodies, prefix="/api/v1")
app.include_router(robotics_router, prefix="/api/v1")
app.include_router(robotics_viewer, prefix="/api/v1")
app.include_router(aigc_router, prefix="/api/v1")
app.include_router(identity_router, prefix="/api/v1")
app.include_router(compute_router, prefix="/api/v1")
app.include_router(agent_app_router, prefix="/api/v1")
app.include_router(tool_management_router, prefix="/api/v1")
app.include_router(materials_router, prefix="/api/v1")
app.include_router(openapi_import_router, prefix="/api/v1")
app.include_router(workflow_tool_router, prefix="/api/v1")
app.include_router(mcp_router, prefix="/api/v1")
app.include_router(workflow_router, prefix="/api/v1")
app.include_router(preview_router, prefix="/api/v1")
app.include_router(model_router, prefix="/api/v1")
app.include_router(knowledge_router, prefix="/api/v1")
app.include_router(gateway_router, prefix="/api/v1")
app.include_router(management_router, prefix="/api/v1")
app.include_router(group_request_router, prefix="/api/v1")
app.include_router(password_router, prefix="/api/v1")


@app.middleware("http")
async def identify_request(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    return response


def error_response(request: Request, exc: ApiError) -> JSONResponse:
    error = {"code": exc.code, "message": exc.message, "retryable": exc.status in (429, 503)}
    if exc.field:
        error["field"] = exc.field
    return JSONResponse({"request_id": request.state.request_id, "error": error}, status_code=exc.status)


@app.exception_handler(ApiError)
async def handle_business_error(request: Request, exc: ApiError):
    return error_response(request, exc)


@app.exception_handler(RequestValidationError)
async def handle_validation(request: Request, exc: RequestValidationError):
    field = ".".join(str(key) for key in exc.errors()[0]["loc"] if key != "body")
    return error_response(request, ApiError(400, "INVALID_FIELD", "请检查提交的字段、类型和长度", field))


@app.exception_handler(HTTPException)
async def handle_http_error(request: Request, exc: HTTPException):
    return error_response(request, ApiError(exc.status_code, "HTTP_ERROR", "请求的路径或方法不可用"))


@app.get("/api/v1/health")
def health(request: Request):
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return success(request, {"status": "ok"})
