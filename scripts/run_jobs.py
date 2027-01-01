"""Run the maintenance jobs once, or keep running them on a schedule.

Usage: python -m scripts.run_jobs all|expiry|decay|consolidation [--every-hours 24 | --scheduled]

--scheduled repeats them every JOB_INTERVAL_HOURS from the settings.
"""

import argparse
import asyncio
import logging

import httpx

from app.core.config import get_settings
from app.core.errors import JobAlreadyRunningError
from app.core.logging import configure_logging
from app.db.session import create_engine
from app.schemas.jobs import JobName
from app.services.embedder import Embedder
from app.services.jobs.runner import JobRunner
from app.services.summarizer import create_summarizer

logger = logging.getLogger("scripts.run_jobs")


async def run(jobs: list[JobName], every_hours: float | None) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings.sqlalchemy_url())
    try:
        async with httpx.AsyncClient(base_url=settings.ollama_url, timeout=60) as http:
            runner = JobRunner(
                engine, Embedder(settings.model_cache_dir), create_summarizer(settings, http)
            )
            if every_hours is None:
                for job in jobs:
                    await runner.run(job, actor="cli", trigger_type="manual")
                return
            await repeat(runner, jobs, every_hours)
    finally:
        await engine.dispose()


async def repeat(runner: JobRunner, jobs: list[JobName], every_hours: float) -> None:
    while True:
        for job in jobs:
            await run_scheduled(runner, job)
        await asyncio.sleep(every_hours * 3600)


async def run_scheduled(runner: JobRunner, job: JobName) -> None:
    try:
        await runner.run(job, actor="scheduler", trigger_type="automatic")
    except JobAlreadyRunningError:
        logger.warning("Skipped %s: another job is running", job.value)
    except Exception:
        # A schedule must survive a failed run, such as a database restart.
        logger.exception("Job %s failed and will be tried again at the next run", job.value)


def positive_hours(value: str) -> float:
    hours = float(value)
    if not 0 < hours < float("inf"):
        raise argparse.ArgumentTypeError("must be more than 0")
    return hours


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=["all", *JobName])
    timing = parser.add_mutually_exclusive_group()
    timing.add_argument("--every-hours", type=positive_hours)
    timing.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    selected = list(JobName) if args.job == "all" else [JobName(args.job)]
    interval = get_settings().job_interval_hours if args.scheduled else args.every_hours
    try:
        asyncio.run(run(selected, interval))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
