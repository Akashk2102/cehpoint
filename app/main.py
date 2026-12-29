import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import health, jobs, memory, policies
from app.core.config import Settings, get_settings
from app.core.errors import (
    JobAlreadyRunningError,
    MemoryServiceError,
    PolicyNotFoundError,
    SubjectNotFoundError,
)
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory
from app.services.embedder import Embedder
from app.services.jobs.runner import JobRunner
from app.services.memory_writer import MemoryWriter
from app.services.policies import PolicyService
from app.services.recall import RecallService
from app.services.summarizer import create_summarizer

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
        app.state.recall_service = RecallService(sessions, embedder, settings.weights)
        app.state.policy_service = PolicyService(sessions)
        async with httpx.AsyncClient(base_url=settings.ollama_url, timeout=60) as http:
            app.state.job_runner = JobRunner(engine, embedder, create_summarizer(settings, http))
            yield
        await engine.dispose()

    app = FastAPI(title="Agent Memory Service", version="0.2.0", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(memory.router)
    app.include_router(policies.router)
    app.include_router(jobs.router)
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
    if isinstance(error, SubjectNotFoundError | PolicyNotFoundError):
        status_code = status.HTTP_404_NOT_FOUND
    elif isinstance(error, JobAlreadyRunningError):
        status_code = status.HTTP_409_CONFLICT
    else:
        status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    return JSONResponse({"detail": str(error)}, status_code=status_code)


async def handle_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    # The default handler repeats the submitted value, which here could be personal data.
    problems = [
        {"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in error.errors()
    ]
    return JSONResponse({"detail": problems}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)
