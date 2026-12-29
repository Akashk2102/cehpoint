from fastapi import APIRouter

from app.api.dependencies import JobRunnerDep
from app.schemas.jobs import JobName, JobReport

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.post("/{job}", summary="Run a maintenance job now and wait for its result")
async def run_job(job: JobName, runner: JobRunnerDep) -> JobReport:
    """- **expiry** permanently deletes memories past their retention limit.
    - **decay** weakens old, unimportant memories.
    - **consolidation** merges old, related memories into summaries.

    Returns 409 if another job is still running."""
    return await runner.run(job, actor="api", trigger_type="manual")
