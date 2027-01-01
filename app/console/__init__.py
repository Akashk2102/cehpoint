"""The Admin Console: static pages that call the API from the browser. No build step.

Only the files the sign-in page needs are served to somebody who has not signed in.
"""

import mimetypes
from pathlib import Path

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from app.api.security import current_session

STATIC = Path(__file__).parent / "static"
PUBLIC = {"login.html", "console.css", "icon.svg", "js/login.js", "js/api.js", "js/dom.js"}
HEADERS = {
    # Only this service's own files and API, so injected text can never load or send anything.
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # Always check for a newer version, so an update is not hidden by the browser's cache.
    "Cache-Control": "no-cache",
}
# A page must be asked for again after signing out, even with the back button.
PAGE_HEADERS = {**HEADERS, "Cache-Control": "no-store"}

# Some Windows computers register .js as plain text, and browsers refuse to run that.
mimetypes.add_type("text/javascript", ".js")


class ConsoleFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        # Windows gives the path with backslashes.
        name = Path(path).as_posix()
        request = Request(scope)
        if name not in PUBLIC and not current_session(request, request.app.state.admin_sessions):
            return _sign_in_first(name)
        response = await super().get_response(path, scope)
        response.headers.update(PAGE_HEADERS if name in (".", "index.html") else HEADERS)
        return response


def _sign_in_first(name: str) -> Response:
    if name in (".", "index.html"):
        # The sign-in form appears at the address that was asked for, and leads back to it.
        return FileResponse(
            STATIC / "login.html", status_code=status.HTTP_401_UNAUTHORIZED, headers=PAGE_HEADERS
        )
    return JSONResponse(
        {"detail": "Sign in to the Admin Console first."},
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers=PAGE_HEADERS,
    )


def add_to(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    async def open_console() -> RedirectResponse:
        return RedirectResponse("/console/")

    app.mount("/console", ConsoleFiles(directory=STATIC, html=True), name="console")
