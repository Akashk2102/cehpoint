import asyncio

from alembic import context
from sqlalchemy import Connection

from app.core.config import get_settings
from app.db.session import create_engine
from app.models import Base


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_with_new_connection() -> None:
    # Tests pass "-x database=NAME" to migrate their own throwaway database.
    database = context.get_x_argument(as_dictionary=True).get("database")
    engine = create_engine(get_settings().sqlalchemy_url(database))
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline SQL generation is not supported. Run against a live database.")

asyncio.run(run_with_new_connection())
