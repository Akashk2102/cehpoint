import logging

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.embedding_model import MODEL_NAME
from app.schemas.health import HealthResponse

router = APIRouter(tags=["status"])
logger = logging.getLogger(__name__)


@router.get("/health", summary="Check the database and embedding model")
async def health(request: Request, response: Response) -> HealthResponse:
    try:
        async with request.app.state.engine.connect() as connection:
            schema_version = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            pgvector_version = await connection.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
    except (SQLAlchemyError, OSError):
        logger.exception("Health check could not reach the database")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="unavailable",
            database="unavailable",
            schema_version=None,
            pgvector_version=None,
            embedding_model=MODEL_NAME,
        )
    return HealthResponse(
        status="ok",
        database="ok",
        schema_version=schema_version,
        pgvector_version=pgvector_version,
        embedding_model=MODEL_NAME,
    )
