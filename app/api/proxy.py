"""Seeing the visitor's real address when a hosting platform's proxy is in front.

The proxy ends the HTTPS connection and passes the request on over HTTP. It adds headers that say
how the visitor connected. Anybody can send such headers, so they are only read when TRUSTED_PROXIES
says how many proxies there are. Each proxy adds one entry at the end, so the entry to use is
counted from the end. Anything before it was sent by the visitor and could be made up.
"""

from ipaddress import ip_address

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Receive, Scope, Send


class ProxyHeaders:
    def __init__(self, app: ASGIApp, trusted: int) -> None:
        self._app = app
        self._trusted = trusted

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._trusted:
            headers = Headers(scope=scope)
            if (scheme := self._entry(headers, "x-forwarded-proto")) in ("http", "https"):
                scope["scheme"] = scheme
            if address := _address(self._entry(headers, "x-forwarded-for")):
                scope["client"] = (address, 0)
            if host := self._entry(headers, "x-forwarded-host"):
                MutableHeaders(scope=scope)["host"] = host
        await self._app(scope, receive, send)

    def _entry(self, headers: Headers, name: str) -> str | None:
        entries = [part.strip() for line in headers.getlist(name) for part in line.split(",")]
        # Some headers are set once, by the first proxy, and not added to by the others.
        return entries[-min(self._trusted, len(entries))] if entries else None


def _address(value: str | None) -> str | None:
    try:
        return str(ip_address(value)) if value else None
    except ValueError:
        return None
