"""Measure recall quality and speed on the 160 synthetic questions.

Usage: python -m scripts.evaluate_baseline [--output eval/day1_baseline.json]

Loads the dataset into a temporary database, so stored data is neither used nor changed. The
quality numbers are the same on every run. The timings depend on the computer.
"""

import argparse
import asyncio
import json
import platform
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import create_engine, create_session_factory
from app.schemas.memory import RecallRequest
from app.services.embedder import Embedder
from app.services.memory_writer import MemoryWriter
from app.services.recall import RecallService
from scripts.generate_synthetic_data import generate
from scripts.seed import seed
from scripts.temporary_database import temporary_database

DEFAULT_OUTPUT = Path("eval/day1_baseline.json")
# The most the API allows, so that outdated versions further down the list are seen too.
RECALL_LIMIT = 50
WARM_UP_CALLS = 10


@dataclass(frozen=True)
class Outcome:
    session_count: int
    fact: str
    # 1 is the first result. None means the memory was not returned.
    rank: int | None
    # Whether the current version ranked above every outdated one. None if the fact never changed.
    fresh_wins: bool | None
    latency_ms: float


def judge(
    question: dict[str, Any], session_count: int, returned_keys: list[str], latency_ms: float
) -> Outcome:
    ranks = {key: rank for rank, key in enumerate(returned_keys, start=1)}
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


async def ask_all(dataset: dict[str, Any], service: RecallService) -> list[Outcome]:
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
        await service.recall(request)

    outcomes = []
    for (session_count, question), request in zip(questions, requests, strict=True):
        started = time.perf_counter()
        response = await service.recall(request)
        latency_ms = (time.perf_counter() - started) * 1000
        keys = [str(memory.metadata["dataset_key"]) for memory in response.results]
        outcomes.append(judge(question, session_count, keys, latency_ms))
    return outcomes


async def evaluate() -> dict[str, Any]:
    dataset = generate()
    base = get_settings()
    embedder = Embedder(base.model_cache_dir)
    async with temporary_database(base, "memory_eval") as settings:
        engine = create_engine(settings.database_url())
        try:
            sessions = create_session_factory(engine)
            people, events = await seed(dataset, sessions, MemoryWriter(sessions, embedder))
            outcomes = await ask_all(dataset, RecallService(sessions, embedder, settings.weights))
            async with engine.connect() as connection:
                postgres_version = await connection.scalar(text("SHOW server_version"))
                pgvector_version = await connection.scalar(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                )
        finally:
            await engine.dispose()

    latencies = [o.latency_ms for o in outcomes]
    return {
        "name": "Day 1 baseline: no decay job, no consolidation",
        "quality": quality(outcomes),
        "quality_by_session_count": quality_by(outcomes, lambda o: o.session_count),
        "quality_by_fact": quality_by(outcomes, lambda o: o.fact),
        "recall_latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "covers": "embedding, search and ranking, one request at a time, without HTTP",
        },
        "setup": {
            "dataset_seed": dataset["seed"],
            "people": people,
            "events": events,
            "questions": len(outcomes),
            "recall_limit": RECALL_LIMIT,
            "weights": base.weights.model_dump(),
            "embedding_model": embedder.model_name,
            "postgres": postgres_version,
            "pgvector": pgvector_version,
            "platform": platform.platform(),
            "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
    }


def summary(report: dict[str, Any]) -> str:
    def line(label: str, result: dict[str, Any]) -> str:
        return f"  {label:<24}{result['rate']:>7.1%}  ({result['correct']} of {result['total']})"

    scores = report["quality"]
    latency = report["recall_latency_ms"]
    return "\n".join(
        [
            report["name"],
            line("Top-1 accuracy", scores["top_1_accuracy"]),
            line("Top-5 accuracy", scores["top_5_accuracy"]),
            line("Changed-fact win rate", scores["changed_fact_win_rate"]),
            f"  {'Recall latency':<24}p50 {latency['p50']} ms, p95 {latency['p95']} ms",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    output = parser.parse_args().output
    result = asyncio.run(evaluate())
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{summary(result)}\nSaved to {output}")
