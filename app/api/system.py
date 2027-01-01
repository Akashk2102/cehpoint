from fastapi import APIRouter, Response, status

from app.api.dependencies import SystemDep
from app.api.security import AdminCaller
from app.schemas.system import SystemStatus

router = APIRouter(prefix="/api/v1/system", tags=["administration"])


@router.get("", summary="Show the health of every part, recent jobs and key counts")
async def system_status(_: AdminCaller, service: SystemDep, response: Response) -> SystemStatus:
    """Returns 503 with the same fields when the database cannot be reached."""
    result = await service.status()
    if result.database.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result
