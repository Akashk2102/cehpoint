"""One JSON object per log line.

Memory text, passwords and API keys must never be passed to a logger. Two rules here help with that:
only this service's own loggers follow LOG_LEVEL, because libraries can log headers and addresses at
DEBUG, and an exception is logged without its message, because that can repeat stored data.
"""

import json
import logging
import sys
import traceback
from collections.abc import Iterator
from contextvars import ContextVar
from datetime import UTC, datetime

OWN_LOGGERS = ("app", "scripts", "sample_agent", "uvicorn")
MAX_FRAMES = 12

# Set while a request is being handled, so that every line it causes can be found together.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if current := request_id.get():
            entry["request_id"] = current
        entry |= getattr(record, "fields", {})
        if record.exc_info and record.exc_info[1]:
            entry["exception"] = [describe_error(e) for e in _with_causes(record.exc_info[1])]
        return json.dumps(entry, default=str)


def error_name(error: BaseException) -> str:
    """The kind of error, with PostgreSQL's error code if it has one."""
    code = getattr(getattr(error, "orig", error), "sqlstate", None)
    name = type(error).__name__
    return f"{name} ({code})" if code else name


def describe_error(error: BaseException) -> dict[str, object]:
    frames = traceback.extract_tb(error.__traceback__)[-MAX_FRAMES:]
    return {
        "type": error_name(error),
        "where": [f"{frame.filename}:{frame.lineno} {frame.name}" for frame in frames],
    }


def _with_causes(error: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    for name in OWN_LOGGERS:
        logging.getLogger(name).setLevel(level)
    # Uvicorn brings its own plain-text format. Its lines should look like all the others.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
