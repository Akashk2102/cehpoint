"""Reading the single DATABASE_URL that hosting platforms provide."""

from typing import Any

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

SCHEMES = {"postgres", "postgresql"}
SSL_MODES = {"disable", "allow", "prefer", "require"}


def parse_database_url(value: str) -> dict[str, Any]:
    """The same settings as the POSTGRES_ variables. No error repeats the address, because it
    contains the password."""
    try:
        url = make_url(value.strip())
    except (ArgumentError, ValueError):
        raise ValueError("DATABASE_URL is not a valid address") from None
    # A driver name, as in postgresql+asyncpg, makes no difference: the service uses its own.
    if url.drivername.partition("+")[0] not in SCHEMES:
        raise ValueError("DATABASE_URL must start with postgres:// or postgresql://")
    if not (url.host and url.username and url.password and url.database):
        raise ValueError("DATABASE_URL needs a user, password, host and database name")
    ssl = url.query.get("sslmode") or url.query.get("ssl")
    if ssl is not None and ssl not in SSL_MODES:
        raise ValueError(f"DATABASE_URL: sslmode must be one of {', '.join(sorted(SSL_MODES))}")
    return {
        "postgres_host": url.host,
        "postgres_port": url.port or 5432,
        "postgres_user": url.username,
        "postgres_password": str(url.password),
        "postgres_db": url.database,
        "postgres_ssl": ssl,
    }
