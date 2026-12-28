import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import health, memory
from app.core.config import Settings, get_settings
from app.core.errors import MemoryServiceError, SubjectNotFoundError
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory
from app.schemas.memory import ScoreWeights
from app.services.embedder import Embedder
from app.services.memory_writer import MemoryWriter
from app.services.recall import RecallService

logger = logging.getLogger("app.requests")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        engine = create_engine(settings.database_url())
        sessions = create_session_factory(engine)
        embedder = await asyncio.to_thread(Embedder, settings.model_cache_dir)
        app.state.engine = engine
        app.state.writer = MemoryWriter(sessions, embedder)
        app.state.recall_service = RecallService(
            sessions,
            embedder,
            ScoreWeights(
                meaning=settings.weight_meaning,
                recency=settings.weight_recency,
                importance=settings.weight_importance,
            ),
        )
        yield
        await engine.dispose()

    app = FastAPI(title="Agent Memory Service", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(memory.router)
    app.middleware("http")(log_request)
    app.exception_handler(MemoryServiceError)(handle_service_error)
    app.exception_handler(RequestValidationError)(handle_invalid_request)
    return app


async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request_id = str(uuid.uuid4())
    started = time.perf_counter()
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        logger.info(
            "request",
            extra={
                "fields": {
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            },
        )


async def handle_service_error(_: Request, error: MemoryServiceError) -> JSONResponse:
    missing = isinstance(error, SubjectNotFoundError)
    return JSONResponse(
        {"detail": str(error)},
        status_code=status.HTTP_404_NOT_FOUND if missing else status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


async def handle_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    # The default handler repeats the submitted value, which here could be personal data.
    problems = [
        {"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in error.errors()
    ]
    return JSONResponse({"detail": problems}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)
