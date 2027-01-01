"""Shared by the evaluation commands: asking the sample questions and scoring the answers."""

import platform
import statistics
import time
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.session import SessionFactory, create_engine, create_session_factory
from app.models import Event, RetentionPolicy
from app.schemas.memory import RecallRequest, ScoreWeights
from app.services.embedder import Embedder
from app.services.memory_writer import MemoryWriter
from app.services.recall import RecallService
from scripts.seed import seed
from scripts.temporary_database import temporary_database

# The most the API allows, so that outdated versions further down the list are seen too.
RECALL_LIMIT = 50
WARM_UP_CALLS = 10
# Day 1 had no strength part.
DAY_1_WEIGHTS = ScoreWeights(meaning=0.60, recency=0.25, importance=0.15, strength=0)


@dataclass(frozen=True)
class Outcome:
    session_count: int
    fact: str
    # 1 is the first result. None means the memory was not returned.
    rank: int | None
    # Whether the current version ranked above every outdated one. None if the fact never changed.
    fresh_wins: bool | None
    latency_ms: float


@asynccontextmanager
async def seeded_database(
    base: Settings, embedder: Embedder, dataset: dict[str, Any], *, replace_outdated: bool
) -> AsyncIterator[tuple[AsyncEngine, SessionFactory]]:
    """A temporary database holding the sample data. Stored data is neither used nor changed."""
    async with temporary_database(base, "memory_eval") as settings:
        engine = create_engine(settings.sqlalchemy_url())
        try:
            sessions = create_session_factory(engine)
            if not replace_outdated:
                async with sessions.begin() as session:
                    await session.execute(update(RetentionPolicy).values(replace_outdated=False))
            await seed(dataset, sessions, MemoryWriter(sessions, embedder))
            yield engine, sessions
        finally:
            await engine.dispose()


def judge(
    question: dict[str, Any],
    session_count: int,
    returned_keys: Sequence[Sequence[str]],
    latency_ms: float,
) -> Outcome:
    """`returned_keys` holds, for each result in order, the dataset keys of its source events."""
    ranks: dict[str, int] = {}
    for rank, keys in enumerate(returned_keys, start=1):
        for key in keys:
            ranks.setdefault(key, rank)
    rank = ranks.get(question["expected_event_key"])
    fresh_wins = None
    if question["outdated_event_keys"]:
        outdated = [ranks[key] for key in question["outdated_event_keys"] if key in ranks]
        fresh_wins = rank is not None and all(rank < other for other in outdated)
    return Outcome(
        session_count=session_count,
        fact=question["id"].split("/")[1],
        rank=rank,
        fresh_wins=fresh_wins,
        latency_ms=latency_ms,
    )


def rate(hits: Sequence[bool]) -> dict[str, Any]:
    return {
        "correct": sum(hits),
        "total": len(hits),
        "rate": round(sum(hits) / len(hits), 4) if hits else None,
    }


def quality(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    return {
        "top_1_accuracy": rate([o.rank == 1 for o in outcomes]),
        "top_5_accuracy": rate([o.rank is not None and o.rank <= 5 for o in outcomes]),
        "changed_fact_win_rate": rate([o.fresh_wins for o in outcomes if o.fresh_wins is not None]),
    }


def quality_by(outcomes: Sequence[Outcome], group: Callable[[Outcome], Any]) -> dict[str, Any]:
    groups = dict.fromkeys(group(o) for o in outcomes)
    return {str(name): quality([o for o in outcomes if group(o) == name]) for name in groups}


def percentile(values: Sequence[float], percent: int) -> float:
    return round(statistics.quantiles(values, n=100, method="inclusive")[percent - 1], 1)


async def event_keys(sessions: SessionFactory) -> dict[uuid.UUID, str]:
    async with sessions() as session:
        rows = await session.execute(select(Event.id, Event.event_metadata["dataset_key"].astext))
        return {event_id: key for event_id, key in rows}


async def measure(
    dataset: dict[str, Any], sessions: SessionFactory, embedder: Embedder, weights: ScoreWeights
) -> dict[str, Any]:
    service = RecallService(sessions, embedder, weights)
    keys = await event_keys(sessions)
    questions = [
        (subject["session_count"], question)
        for subject in dataset["subjects"]
        for question in subject["questions"]
    ]
    requests = [
        RecallRequest(subject_ref=q["subject_ref"], query=q["question"], limit=RECALL_LIMIT)
        for _, q in questions
    ]
    for request in requests[:WARM_UP_CALLS]:
        await service.recall(request, actor="evaluation")

    outcomes = []
    for (session_count, question), request in zip(questions, requests, strict=True):
        started = time.perf_counter()
        response = await service.recall(request, actor="evaluation")
        latency_ms = (time.perf_counter() - started) * 1000
        returned = [[keys[i] for i in memory.source_event_ids] for memory in response.results]
        outcomes.append(judge(question, session_count, returned, latency_ms))

    latencies = [o.latency_ms for o in outcomes]
    return {
        "weights": weights.model_dump(),
        "quality": quality(outcomes),
        "quality_by_session_count": quality_by(outcomes, lambda o: o.session_count),
        "quality_by_fact": quality_by(outcomes, lambda o: o.fact),
        "recall_latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "covers": "embedding, search and ranking, one request at a time, without HTTP",
        },
    }


async def describe_setup(
    dataset: dict[str, Any], engine: AsyncEngine, embedder: Embedder
) -> dict[str, Any]:
    async with engine.connect() as connection:
        postgres_version = await connection.scalar(text("SHOW server_version"))
        pgvector_version = await connection.scalar(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )
    subjects = dataset["subjects"]
    return {
        "dataset_seed": dataset["seed"],
        "people": len(subjects),
        "events": sum(len(s["events"]) for s in subjects),
        "questions": sum(len(s["questions"]) for s in subjects),
        "recall_limit": RECALL_LIMIT,
        "embedding_model": embedder.model_name,
        "postgres": postgres_version,
        "pgvector": pgvector_version,
        "platform": platform.platform(),
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
