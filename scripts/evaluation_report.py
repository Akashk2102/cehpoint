"""Turn the saved comparison into a short report that can be read without opening the JSON.

Usage: python -m scripts.evaluation_report [--input eval/day2_comparison.json]
"""

import argparse
import json
from pathlib import Path
from typing import Any

DEFAULT_INPUT = Path("eval/day2_comparison.json")
WITHOUT = "2_newer_fact_precedence"
WITH = "4_decay_and_consolidation"
STAGE_NAMES = {
    "1_day_1_rules": "Day 1 rules",
    WITHOUT: "+ newer facts replace older",
    "3_decay": "+ decay",
    WITH: "+ consolidation",
}
MEASURES = {
    "top_1_accuracy": "Right memory first",
    "top_5_accuracy": "Right memory in the top five",
    "changed_fact_win_rate": "Current fact above the old one",
}


def cell(result: dict[str, Any]) -> str:
    if result["rate"] is None:
        return "no changed facts"
    return f"{result['rate']:.1%} ({result['correct']} of {result['total']})"


def difference(without: dict[str, Any], with_jobs: dict[str, Any]) -> str:
    change = with_jobs["correct"] - without["correct"]
    if without["rate"] is None:
        return "-"
    if change == 0:
        return "same"
    return f"{change:+d} question{'s' if abs(change) != 1 else ''}"


def table(headings: list[str], rows: list[list[str]]) -> list[str]:
    return [
        f"| {' | '.join(headings)} |",
        f"|{' --- |' * len(headings)}",
        *(f"| {' | '.join(row)} |" for row in rows),
    ]


def render(report: dict[str, Any]) -> str:
    stages, setup = report["stages"], report["setup"]
    without, with_jobs = stages[WITHOUT], stages[WITH]
    lines = [
        "# Recall with and without decay and consolidation",
        "",
        f"{setup['questions']} questions with known answers about {setup['people']} invented "
        f"people and {setup['events']} events. Each person has 1, 5 or 20 past sessions. Made from "
        f"`day2_comparison.json`, measured {setup['measured_at'][:10]}.",
        "",
        "## By number of sessions",
        "",
        "Both columns use newer-fact precedence and the same score weights. The only difference is "
        "whether the decay and consolidation jobs have run.",
    ]
    sessions = list(without["quality_by_session_count"])
    for measure, name in MEASURES.items():
        rows = []
        groups = [
            *((count, without["quality_by_session_count"][count][measure],
               with_jobs["quality_by_session_count"][count][measure]) for count in sessions),
            ("All", without["quality"][measure], with_jobs["quality"][measure]),
        ]  # fmt: skip
        for label, before, after in groups:
            rows.append([label, cell(before), cell(after), difference(before, after)])
        lines += [
            "",
            f"### {name}",
            "",
            *table(["Sessions", "Without the jobs", "With the jobs", "Difference"], rows),
        ]

    memories = [stage["memories"]["distinct_memories"] for stage in (without, with_jobs)]
    lines += [
        "",
        f"Distinct memories went from {memories[0]} to {memories[1]}.",
        "",
        "## Right memory first, at every stage",
        "",
        *table(
            ["Stage", *(f"{count} sessions" if count != "1" else "1 session" for count in sessions),
             "All"],
            [
                [
                    STAGE_NAMES[name],
                    *(cell(stage["quality_by_session_count"][c]["top_1_accuracy"])
                      for c in sessions),
                    cell(stage["quality"]["top_1_accuracy"]),
                ]
                for name, stage in stages.items()
            ],
        ),
        "",
        "The groups are small, so a single question moves a figure by about two points.",
    ]  # fmt: skip
    return "\n".join(lines) + "\n"


def save(report: dict[str, Any], comparison: Path) -> Path:
    path = comparison.with_suffix(".md")
    path.write_text(render(report), encoding="utf-8", newline="\n")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    source = parser.parse_args().input
    saved = save(json.loads(source.read_text(encoding="utf-8")), source)
    print(f"{saved.read_text(encoding='utf-8')}\nSaved to {saved}")
