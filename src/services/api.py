import json
import logging
from time import monotonic
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from .accounts.routes import router as accounts
from ..data.demo_campaigns import router as demo_campaigns
from .campaigns.routes import router as campaigns
from .delivery.replies import router as replies
from .delivery.routes import router as offers
from .delivery.callbacks import router as callbacks
from .delivery.checkout import router as checkout, public as customer_links
from .billing.routes import router as billing
from .decisions.routes import router as decisions
from .events.routes import router as events
from .finance.routes import router as finance
from .identity import Db
from .integrations.mappings import ImportConflict
from .integrations.routes import router as integrations
from .knowledge.routes import router as knowledge

app = FastAPI(title="Регистр · API кабинета", version="0.1.0")
for router in (demo_campaigns, campaigns, offers, callbacks, checkout, replies):
    app.include_router(router, prefix="/api/v1")
app.include_router(customer_links)
app.include_router(accounts, prefix="/api/v1")
app.include_router(events, prefix="/api/v1")
app.include_router(integrations, prefix="/api/v1")
app.include_router(billing, prefix="/api/v1")
app.include_router(knowledge, prefix="/api/v1")
app.include_router(finance, prefix="/api/v1")
app.include_router(decisions, prefix="/api/v1")
logger = logging.getLogger("uvicorn.error")


def problem(request: Request, status: int, message: str, headers=None) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "status": status,
                "message": message,
                "request_id": request.state.request_id,
            }
        },
        status_code=status,
        headers=headers,
    )


@app.exception_handler(ImportConflict)
async def import_conflict(request: Request, exc: ImportConflict):
    return problem(request, 409, str(exc))


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return problem(request, exc.status_code, str(exc.detail), exc.headers)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    fields = ", ".join(str(error["loc"][-1]) for error in exc.errors())
    return problem(request, 422, f"Проверьте параметры запроса ({fields}).")


@app.middleware("http")
async def access_log(request: Request, call_next):
    try:
        request_id = UUID(request.headers.get("X-Request-ID", ""))
    except ValueError:
        request_id = uuid4()
    request.state.request_id = str(request_id)
    started = monotonic()
    try:
        response = await call_next(request)
    except SQLAlchemyError as exc:
        # Driver messages can contain bind values or database addresses.
        logger.error(
            json.dumps(
                {
                    "event": "database_error",
                    "request_id": str(request_id),
                    "type": type(exc).__name__,
                }
            )
        )
        response = problem(request, 503, "Хранилище временно недоступно.")
    response.headers["X-Request-ID"] = str(request_id)
    response.headers["Cache-Control"] = "no-store"
    route = request.scope.get("route")
    if route and route.path != "/health/ready":
        logger.info(
            json.dumps(
                {
                    "event": "request",
                    "request_id": str(request_id),
                    "method": request.method,
                    "route": route.path,
                    "tenant_id": getattr(request.state, "tenant_id", None),
                    "status": response.status_code,
                    "duration_ms": round((monotonic() - started) * 1000),
                }
            )
        )
    return response


@app.get("/health/ready", tags=["Состояние"])
def ready(db: Db) -> dict[str, str]:
    if db.scalar(text("SELECT version_num FROM alembic_version LIMIT 1")) is None:
        raise HTTPException(503, "Миграции базы данных ещё не применены.")
    return {"status": "ready"}
