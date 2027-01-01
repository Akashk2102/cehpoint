import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response, status

from app.api.security import (
    AdminCaller,
    AgentKeysDep,
    LimitsDep,
    SessionsDep,
    WritingAdmin,
    address_of,
    current_session,
    refuse_other_sites,
)
from app.core.admin_session import COOKIE
from app.core.errors import NotSignedInError
from app.models import AgentApiKey
from app.schemas.access import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyInfo,
    ApiKeyTest,
    ApiKeyTestResult,
    SessionInfo,
    SignIn,
)
from app.services.agent_keys import state_of

router = APIRouter(prefix="/api/v1/admin", tags=["administration"])


def describe(key: AgentApiKey) -> ApiKeyInfo:
    return ApiKeyInfo(
        id=key.id,
        agent_name=key.agent_name,
        key_prefix=key.key_prefix,
        state=state_of(key, datetime.now(UTC)),
        created_at=key.created_at,
        last_used_at=key.last_used_at,
        expires_at=key.expires_at,
        revoked_at=key.revoked_at,
    )


@router.post("/session", summary="Sign in to the Admin Console")
async def sign_in(
    body: SignIn, request: Request, response: Response, sessions: SessionsDep, limits: LimitsDep
) -> SessionInfo:
    """Sets a signed session cookie that scripts cannot read."""
    refuse_other_sites(request)
    # Counted before the check, so that guessing stays slow.
    limits.sign_ins.take(address_of(request))
    if not sessions.credentials_match(body.username, body.password.get_secret_value()):
        raise NotSignedInError("The username or password is not right.")
    cookie = sessions.issue()
    response.set_cookie(
        COOKIE,
        cookie,
        max_age=sessions.max_age,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    session = sessions.read(cookie)
    return SessionInfo(username=session.username, expires_at=session.expires_at)


@router.get("/session", summary="Show who is signed in")
async def show_session(_: AdminCaller, request: Request, sessions: SessionsDep) -> SessionInfo:
    session = current_session(request, sessions)
    return SessionInfo(username=session.username, expires_at=session.expires_at)


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out")
async def sign_out(request: Request, response: Response) -> None:
    refuse_other_sites(request)
    response.delete_cookie(COOKIE, httponly=True, samesite="lax")


@router.get("/api-keys", summary="List agent API keys, newest first")
async def list_keys(_: AdminCaller, service: AgentKeysDep) -> list[ApiKeyInfo]:
    return [describe(key) for key in await service.list()]


@router.post(
    "/api-keys", status_code=status.HTTP_201_CREATED, summary="Create an API key for an agent"
)
async def create_key(
    body: ApiKeyCreate, caller: WritingAdmin, service: AgentKeysDep
) -> ApiKeyCreated:
    """The full key is in this answer only. The service keeps a salted hash of it."""
    created = await service.create(body.agent_name, body.expires_in_days, caller.actor)
    return ApiKeyCreated(**describe(created.record).model_dump(), api_key=created.secret)


@router.post("/api-keys/test", summary="Check whether an API key works")
async def test_key(body: ApiKeyTest, _: WritingAdmin, service: AgentKeysDep) -> ApiKeyTestResult:
    key = await service.find(body.api_key.get_secret_value())
    if key is None:
        return ApiKeyTestResult(works=False, message="No stored key matches this one.", key=None)
    info = describe(key)
    messages = {
        "active": f"This key works. It belongs to {info.agent_name}.",
        "expired": f"This key belongs to {info.agent_name}, but it has expired.",
        "revoked": f"This key belongs to {info.agent_name}, but it was revoked.",
    }
    return ApiKeyTestResult(works=info.state == "active", message=messages[info.state], key=info)


@router.post("/api-keys/{key_id}/revoke", summary="Switch an API key off for good")
async def revoke_key(key_id: uuid.UUID, caller: WritingAdmin, service: AgentKeysDep) -> ApiKeyInfo:
    return describe(await service.revoke(key_id, caller.actor))
