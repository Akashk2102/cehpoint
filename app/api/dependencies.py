from typing import Annotated

from fastapi import Depends, Request

from app.services.browsing import BrowsingService
from app.services.erasure import ErasureService
from app.services.jobs.runner import JobRunner
from app.services.memory_writer import MemoryWriter
from app.services.policies import PolicyService
from app.services.recall import RecallService
from app.services.system import SystemService
from sample_agent.agent import SupportAgent


def get_writer(request: Request) -> MemoryWriter:
    return request.app.state.writer


def get_recall_service(request: Request) -> RecallService:
    return request.app.state.recall_service


def get_policy_service(request: Request) -> PolicyService:
    return request.app.state.policy_service


def get_job_runner(request: Request) -> JobRunner:
    return request.app.state.job_runner


def get_erasure_service(request: Request) -> ErasureService:
    return request.app.state.erasure_service


def get_browsing_service(request: Request) -> BrowsingService:
    return request.app.state.browsing_service


def get_system_service(request: Request) -> SystemService:
    return request.app.state.system_service


def get_agent(request: Request) -> SupportAgent:
    return request.app.state.agent


WriterDep = Annotated[MemoryWriter, Depends(get_writer)]
RecallDep = Annotated[RecallService, Depends(get_recall_service)]
PolicyDep = Annotated[PolicyService, Depends(get_policy_service)]
JobRunnerDep = Annotated[JobRunner, Depends(get_job_runner)]
ErasureDep = Annotated[ErasureService, Depends(get_erasure_service)]
BrowsingDep = Annotated[BrowsingService, Depends(get_browsing_service)]
SystemDep = Annotated[SystemService, Depends(get_system_service)]
AgentDep = Annotated[SupportAgent, Depends(get_agent)]
