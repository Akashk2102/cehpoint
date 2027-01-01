"""Who is calling, what they may do, and how often.

An agent sends its API key. The Admin Console sends the cookie it got by signing in. Each endpoint
declares which of them it accepts through one of the types at the end of this file.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.core.admin_session import COOKIE, AdminSession, AdminSessions
from app.core.errors import NotAllowedError, NotSignedInError
from app.core.rate_limit import RateLimits
from app.services.agent_keys import AgentKeyService, state_of

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="An agent's API key")
bearer = HTTPBearer(auto_error=False, description="An agent's API key")


@dataclass(frozen=True)
class Caller:
    kind: Literal["agent", "admin"]
    name: str
    key_prefix: str | None = None

    @property
    def actor(self) -> str:
        """How the caller is named in the audit log and in log lines."""
        suffix = f" ({self.key_prefix})" if self.key_prefix else ""
        return f"{self.kind}:{self.name}{suffix}"


def get_sessions(request: Request) -> AdminSessions:
    return request.app.state.admin_sessions


def get_limits(request: Request) -> RateLimits:
    return request.app.state.rate_limits


def get_agent_keys(request: Request) -> AgentKeyService:
    return request.app.state.agent_keys


SessionsDep = Annotated[AdminSessions, Depends(get_sessions)]
LimitsDep = Annotated[RateLimits, Depends(get_limits)]
AgentKeysDep = Annotated[AgentKeyService, Depends(get_agent_keys)]


def address_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def current_session(request: Request, sessions: AdminSessions) -> AdminSession | None:
    cookie = request.cookies.get(COOKIE)
    return sessions.read(cookie) if cookie else None


def refuse_other_sites(request: Request) -> None:
    """SameSite cookies are still sent by other ports of the same computer, so check the origin."""
    origin = request.headers.get("origin")
    if request.method in SAFE_METHODS or origin is None:
        return
    if urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
        raise NotAllowedError("This request came from another website, so it was refused.")


async def identify(
    request: Request,
    sessions: SessionsDep,
    limits: LimitsDep,
    agent_keys: AgentKeysDep,
    header: Annotated[str | None, Depends(key_header)],
    token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Caller:
    secret = header or (token.credentials if token else None)
    if secret is not None:
        caller = await _agent(secret, request, limits, agent_keys)
    elif session := current_session(request, sessions):
        refuse_other_sites(request)
        caller = Caller("admin", session.username)
    else:
        raise NotSignedInError(
            "Send an agent API key in the X-API-Key header, or sign in to the Admin Console."
        )
    request.state.caller = caller
    return caller


async def _agent(
    secret: str, request: Request, limits: RateLimits, agent_keys: AgentKeyService
) -> Caller:
    key = await agent_keys.find(secret)
    if key is None:
        # Repeated failures from one address are slowed down. Working keys are not affected.
        limits.refused_keys.take(address_of(request))
        raise NotSignedInError("This API key is not valid.")
    state = state_of(key, datetime.now(UTC))
    if state != "active":
        reason = "was revoked" if state == "revoked" else "has expired"
        raise NotAllowedError(f"This API key {reason}. Ask an administrator for a new one.")
    await agent_keys.mark_used(key)
    return Caller("agent", key.agent_name, key.key_prefix)


AnyCaller = Annotated[Caller, Depends(identify)]


async def require_admin(caller: AnyCaller) -> Caller:
    if caller.kind != "admin":
        raise NotAllowedError("Only a signed-in administrator can do this.")
    return caller


AdminCaller = Annotated[Caller, Depends(require_admin)]


def _limited(
    who: Callable[..., Awaitable[Caller]], allowance: Literal["writes", "recalls"]
) -> Callable[..., Awaitable[Caller]]:
    async def check(caller: Annotated[Caller, Depends(who)], limits: LimitsDep) -> Caller:
        getattr(limits, allowance).take(caller.actor)
        return caller

    return check


# Anyone with a valid key or session, counted against their allowance.
WritingCaller = Annotated[Caller, Depends(_limited(identify, "writes"))]
RecallingCaller = Annotated[Caller, Depends(_limited(identify, "recalls"))]
# The administrator only.
WritingAdmin = Annotated[Caller, Depends(_limited(require_admin, "writes"))]
