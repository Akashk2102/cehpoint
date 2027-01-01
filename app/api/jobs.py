from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import JobRunnerDep
from app.api.security import AdminCaller, WritingAdmin
from app.schemas.jobs import JobName, JobReport, JobRunInfo

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("/runs", summary="List past job runs, newest first")
async def list_runs(
    runner: JobRunnerDep, _: AdminCaller, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[JobRunInfo]:
    return [JobRunInfo.model_validate(run) for run in await runner.history(limit)]


@router.post("/{job}", summary="Run a maintenance job now and wait for its result")
async def run_job(job: JobName, runner: JobRunnerDep, caller: WritingAdmin) -> JobReport:
    """- **expiry** permanently deletes memories past their retention limit.
    - **decay** weakens old, unimportant memories.
    - **consolidation** merges old, related memories into summaries.

    Returns 409 if another job is still running."""
    return await runner.run(job, actor=caller.actor, trigger_type="manual")
