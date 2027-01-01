import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

import httpx
from agent_memory import AsyncMemoryClient
from fastapi import FastAPI

from app import console
from app.api import (
    admin,
    agent,
    browsing,
    erasure,
    errors,
    health,
    jobs,
    memory,
    policies,
    system,
)
from app.api.proxy import ProxyHeaders
from app.api.request_log import handle_request
from app.core.admin_session import AdminSessions
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimits
from app.db.session import create_engine, create_session_factory
from app.services.agent_keys import AgentKeyService
from app.services.browsing import BrowsingService
from app.services.embedder import Embedder
from app.services.erasure import ErasureService
from app.services.jobs.runner import JobRunner
from app.services.memory_writer import MemoryWriter
from app.services.policies import PolicyService
from app.services.recall import RecallService
from app.services.summarizer import create_summarizer
from app.services.system import SystemService
from sample_agent.agent import AGENT_NAME, SupportAgent
from sample_agent.ollama import OllamaWriter

VERSION = "1.0.0"
ROUTERS = (health, memory, policies, jobs, browsing, erasure, agent, admin, system)


def create_app(
    settings: Settings | None = None,
    background: Callable[[FastAPI], Awaitable[None]] | None = None,
) -> FastAPI:
    """`background` runs beside the service from start to stop, for example to run the jobs."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.sqlalchemy_url())
        sessions = create_session_factory(engine)
        embedder = await asyncio.to_thread(Embedder, settings.model_cache_dir)
        agent_keys = AgentKeyService(sessions)
        sample_key = settings.sample_agent_api_key.get_secret_value()
        await agent_keys.register_sample_key(sample_key, AGENT_NAME)

        app.state.engine = engine
        app.state.sessions = sessions
        app.state.agent_keys = agent_keys
        app.state.writer = MemoryWriter(sessions, embedder)
        app.state.recall_service = RecallService(sessions, embedder, settings.weights)
        app.state.policy_service = PolicyService(sessions)
        app.state.browsing_service = BrowsingService(sessions)
        app.state.erasure_service = ErasureService(
            sessions, settings.fingerprint_key.get_secret_value()
        )
        app.state.system_service = SystemService(sessions, embedder, agent_keys, settings, VERSION)
        # The agent uses the public API through the SDK and its own key, like any other agent would.
        # The transport hands its requests to this app directly instead of over the network.
        sdk = AsyncMemoryClient(
            "http://memory-service", api_key=sample_key, transport=httpx.ASGITransport(app)
        )
        writer = None
        if settings.agent_replies == "ollama":
            writer = OllamaWriter(settings.ollama_url, settings.ollama_model)
        app.state.agent = SupportAgent(sdk, writer)
        async with sdk, httpx.AsyncClient(base_url=settings.ollama_url, timeout=60) as http:
            app.state.job_runner = JobRunner(engine, embedder, create_summarizer(settings, http))
            task = asyncio.create_task(background(app)) if background else None
            yield
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        await engine.dispose()

    app = FastAPI(title="Agent Memory Service", version=VERSION, lifespan=lifespan)
    app.state.admin_sessions = AdminSessions(settings)
    app.state.rate_limits = RateLimits(
        writes=settings.rate_limit_writes,
        recalls=settings.rate_limit_recalls,
        auth=settings.rate_limit_auth,
    )
    for part in ROUTERS:
        app.include_router(part.router)
    console.add_to(app)
    app.middleware("http")(handle_request)
    # Added last, so that it runs first and everything else sees the real visitor.
    app.add_middleware(ProxyHeaders, trusted=settings.trusted_proxies)
    errors.add_to(app)
    return app
