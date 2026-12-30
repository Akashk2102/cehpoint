"""The Admin Console: static pages that call the public API from the browser. No build step."""

import mimetypes
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

STATIC = Path(__file__).parent / "static"
HEADERS = {
    # Only this service's own files and API, so injected text can never load or send anything.
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # Always check for a newer version, so an update is not hidden by the browser's cache.
    "Cache-Control": "no-cache",
}

# Some Windows computers register .js as plain text, and browsers refuse to run that.
mimetypes.add_type("text/javascript", ".js")


class ConsoleFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(HEADERS)
        return response


def add_to(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    async def open_console() -> RedirectResponse:
        return RedirectResponse("/console/")

    app.mount("/console", ConsoleFiles(directory=STATIC, html=True), name="console")
