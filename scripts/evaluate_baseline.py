"""Measure recall by the Day 1 rules: no newer-fact precedence, no strength, no jobs.

Usage: python -m scripts.evaluate_baseline [--output eval/day1_baseline.json]

The quality numbers are the same on every run. The timings depend on the computer.
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.services.embedder import Embedder
from scripts.evaluation import DAY_1_WEIGHTS, describe_setup, measure, seeded_database
from scripts.generate_synthetic_data import generate

DEFAULT_OUTPUT = Path("eval/day1_baseline.json")


async def evaluate() -> dict[str, Any]:
    dataset = generate()
    settings = get_settings()
    embedder = Embedder(settings.model_cache_dir)
    async with seeded_database(settings, embedder, dataset, replace_outdated=False) as database:
        engine, sessions = database
        return {
            "name": "Day 1 baseline: no decay job, no consolidation",
            **await measure(dataset, sessions, embedder, DAY_1_WEIGHTS),
            "setup": await describe_setup(dataset, engine, embedder),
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
