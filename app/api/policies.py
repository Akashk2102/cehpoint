from fastapi import APIRouter

from app.api.dependencies import PolicyDep
from app.api.security import AnyCaller, WritingCaller
from app.schemas.policies import PolicyResponse, PolicyUpdate

router = APIRouter(prefix="/api/v1/policies", tags=["retention policies"])


@router.get("", summary="List the retention rules of every category")
async def list_policies(service: PolicyDep, _: AnyCaller) -> list[PolicyResponse]:
    return [PolicyResponse.model_validate(policy) for policy in await service.list()]


@router.get("/{category}", summary="Show one category's retention rules")
async def get_policy(category: str, service: PolicyDep, _: AnyCaller) -> PolicyResponse:
    return PolicyResponse.model_validate(await service.get(category))


@router.patch("/{category}", summary="Change one category's retention rules")
async def update_policy(
    category: str, body: PolicyUpdate, service: PolicyDep, caller: WritingCaller
) -> PolicyResponse:
    """A new `ttl_days` also applies to stored memories. If it is shorter, some may expire at once
    and be deleted by the next expiry job."""
    return PolicyResponse.model_validate(await service.update(category, body, actor=caller.actor))
