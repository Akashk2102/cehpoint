from typing import Annotated

from fastapi import Depends, Request

from app.services.jobs.runner import JobRunner
from app.services.memory_writer import MemoryWriter
from app.services.policies import PolicyService
from app.services.recall import RecallService


def get_writer(request: Request) -> MemoryWriter:
    return request.app.state.writer


def get_recall_service(request: Request) -> RecallService:
    return request.app.state.recall_service


def get_policy_service(request: Request) -> PolicyService:
    return request.app.state.policy_service


def get_job_runner(request: Request) -> JobRunner:
    return request.app.state.job_runner


WriterDep = Annotated[MemoryWriter, Depends(get_writer)]
RecallDep = Annotated[RecallService, Depends(get_recall_service)]
PolicyDep = Annotated[PolicyService, Depends(get_policy_service)]
JobRunnerDep = Annotated[JobRunner, Depends(get_job_runner)]
