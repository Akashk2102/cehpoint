"""Compare recall with and without newer-fact precedence, decay and consolidation.

Usage: python -m scripts.evaluate_comparison [--output eval/day2_comparison.json]

Asks the same 160 questions at four stages, each adding one feature. The sample data is loaded
without fact keys, so the service has to recognise updated facts from their wording. The dataset's
own answer keys are used only to mark the results.
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.db.session import SessionFactory
from app.models import Event, MemorySummary
from app.schemas.jobs import JobName
from app.services.embedder import Embedder
from app.services.jobs.runner import JobRunner
from app.services.replacement import looks_like_update
from app.services.summarizer import ExtractiveSummarizer
from scripts.evaluation import (
    DAY_1_WEIGHTS,
    describe_setup,
    event_keys,
    measure,
    seeded_database,
)
from scripts.evaluation_report import save as save_report
from scripts.generate_synthetic_data import generate
from scripts.temporary_database import ROOT

DEFAULT_OUTPUT = Path("eval/day2_comparison.json")
BASELINE = ROOT / "eval" / "day1_baseline.json"
WORDING_PAIRS = ROOT / "data" / "replacement_pairs.json"


async def stored_memories(sessions: SessionFactory) -> dict[str, int]:
    async with sessions() as session:
        loose = await session.scalar(
            select(func.count()).select_from(Event).where(Event.is_consolidated.is_(False))
        )
        merged = await session.scalar(
            select(func.count()).select_from(Event).where(Event.is_consolidated)
        )
        summaries = await session.scalar(select(func.count()).select_from(MemorySummary))
        weakened = await session.scalar(
            select(func.count()).select_from(Event).where(Event.strength < 1)
        )
    return {
        "distinct_memories": loose + summaries,
        "summaries": summaries,
        "events_covered_by_summaries": merged,
        "weakened_events": weakened,
    }


async def check_replacements(dataset: dict[str, Any], sessions: SessionFactory) -> dict[str, int]:
    """Compare what the service marked as replaced with what really was."""
    keys = await event_keys(sessions)
    async with sessions() as session:
        marked = {
            keys[event_id]
            for event_id in await session.scalars(
                select(Event.id).where(Event.superseded_at.is_not(None))
            )
        }
    outdated = {
        key
        for subject in dataset["subjects"]
        for question in subject["questions"]
        for key in question["outdated_event_keys"]
    }
    return {
        "outdated_facts": len(outdated),
        "found": len(marked & outdated),
        "missed": len(outdated - marked),
        "wrongly_marked": len(marked - outdated),
    }


async def check_other_wording(embedder: Embedder) -> dict[str, Any]:
    """Try the guess on hand-written sentences that do not come from the sample data."""
    pairs = json.loads(WORDING_PAIRS.read_text(encoding="utf-8"))
    older = np.array(await embedder.embed([pair["older"] for pair in pairs]))
    newer = np.array(await embedder.embed([pair["newer"] for pair in pairs]))
    similarity = np.sum(older * newer, axis=1) / (
        np.linalg.norm(older, axis=1) * np.linalg.norm(newer, axis=1)
    )
    guesses = [
        looks_like_update(pair["newer"], float(value))
        for pair, value in zip(pairs, similarity, strict=True)
    ]
    updates = [guess for guess, pair in zip(guesses, pairs, strict=True) if pair["same_fact"]]
    different = [guess for guess, pair in zip(guesses, pairs, strict=True) if not pair["same_fact"]]
    return {
        "updates": len(updates),
        "updates_found": sum(updates),
        "different_facts": len(different),
        "wrongly_marked": sum(different),
        "note": "Facts saved with a fact_key do not depend on this guess.",
    }


async def evaluate(settings: Settings) -> dict[str, Any]:
    dataset = generate()
    embedder = Embedder(settings.model_cache_dir)
    stages: dict[str, Any] = {}

    async with seeded_database(settings, embedder, dataset, replace_outdated=False) as database:
        _, sessions = database
        stages["1_day_1_rules"] = {
            "adds": "nothing: Day 1 weights, no newer-fact precedence",
            **await measure(dataset, sessions, embedder, DAY_1_WEIGHTS),
            "memories": await stored_memories(sessions),
        }

    async with seeded_database(settings, embedder, dataset, replace_outdated=True) as database:
        engine, sessions = database
        runner = JobRunner(engine, embedder, ExtractiveSummarizer())

        async def stage(name: str, adds: str, job: JobName | None = None) -> None:
            counts = {}
            if job is not None:
                counts = (await runner.run(job, actor="evaluation", trigger_type="manual")).counts
            stages[name] = {
                "adds": adds,
                "job_result": counts,
                **await measure(dataset, sessions, embedder, settings.weights),
                "memories": await stored_memories(sessions),
            }

        await stage(
            "2_newer_fact_precedence",
            "newer facts outrank the ones they replace, and the Day 2 weights",
        )
        await stage("3_decay", "old, unimportant memories are weakened", JobName.DECAY)
        await stage(
            "4_decay_and_consolidation",
            "old, related small talk is merged into summaries",
            JobName.CONSOLIDATION,
        )
        replacements = await check_replacements(dataset, sessions)
        setup = await describe_setup(dataset, engine, embedder)

    saved_baseline = json.loads(BASELINE.read_text(encoding="utf-8"))["quality"]
    return {
        "name": "Day 2 comparison: with and without decay and consolidation",
        "matches_day_1_baseline": stages["1_day_1_rules"]["quality"] == saved_baseline,
        "stages": stages,
        "replaced_facts_in_sample_data": replacements,
        "replaced_facts_in_other_wording": await check_other_wording(embedder),
        "setup": setup,
    }


def summary(report: dict[str, Any]) -> str:
    def cell(result: dict[str, Any]) -> str:
        return f"{result['rate']:.1%}" if result["rate"] is not None else "-"

    lines = [
        report["name"],
        f"{'Stage':<28}{'Top-1':>8}{'Top-5':>8}{'Changed':>9}{'Memories':>10}{'p50 ms':>8}"
        f"{'p95 ms':>8}",
    ]
    for name, stage in report["stages"].items():
        scores, latency = stage["quality"], stage["recall_latency_ms"]
        lines.append(
            f"{name:<28}{cell(scores['top_1_accuracy']):>8}{cell(scores['top_5_accuracy']):>8}"
            f"{cell(scores['changed_fact_win_rate']):>9}"
            f"{stage['memories']['distinct_memories']:>10}{latency['p50']:>8}{latency['p95']:>8}"
        )
    lines.append("\nTop-1 accuracy by conversation length")
    for name, stage in report["stages"].items():
        by_length = stage["quality_by_session_count"].items()
        parts = [f"{count} sessions {cell(q['top_1_accuracy'])}" for count, q in by_length]
        lines.append(f"{name:<28}{', '.join(parts)}")
    sample = report["replaced_facts_in_sample_data"]
    other = report["replaced_facts_in_other_wording"]
    lines += [
        "",
        f"Outdated facts recognised: {sample['found']} of {sample['outdated_facts']}, "
        f"{sample['wrongly_marked']} wrongly marked",
        f"In other wording: {other['updates_found']} of {other['updates']}, "
        f"{other['wrongly_marked']} of {other['different_facts']} wrongly marked",
        f"Stage 1 matches the saved Day 1 baseline: {report['matches_day_1_baseline']}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    output = parser.parse_args().output
    result = asyncio.run(evaluate(get_settings()))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    readable = save_report(result, output)
    print(f"{summary(result)}\nSaved to {output} and {readable}")
