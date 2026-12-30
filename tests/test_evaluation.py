import json

import pytest

from scripts.evaluation import judge, percentile, quality
from scripts.evaluation_report import render
from scripts.temporary_database import ROOT

QUESTION = {
    "id": "client-001/city",
    "expected_event_key": "new",
    "outdated_event_keys": ["old", "older"],
}


@pytest.mark.parametrize(
    ("returned", "rank", "fresh_wins"),
    [
        (["new", "old", "older"], 1, True),
        (["other", "new", "old"], 2, True),
        (["old", "new", "older"], 2, False),
        (["other"], None, False),
    ],
)
def test_judging_a_changed_fact(returned: list[str], rank: int | None, fresh_wins: bool) -> None:
    outcome = judge(QUESTION, 5, [[key] for key in returned], 1.0)
    assert (outcome.rank, outcome.fresh_wins) == (rank, fresh_wins)


def test_unchanged_facts_do_not_count_towards_the_win_rate() -> None:
    unchanged = {**QUESTION, "outdated_event_keys": []}
    outcomes = [
        judge(QUESTION, 5, [["new"], ["old"]], 1.0),
        judge(QUESTION, 5, [["a"], ["b"], ["c"], ["d"], ["old"], ["new"]], 1.0),
        judge(unchanged, 5, [["a", "b"], ["new"]], 1.0),
    ]
    result = quality(outcomes)
    assert result["top_1_accuracy"] == {"correct": 1, "total": 3, "rate": 0.3333}
    assert result["top_5_accuracy"] == {"correct": 2, "total": 3, "rate": 0.6667}
    assert result["changed_fact_win_rate"] == {"correct": 1, "total": 2, "rate": 0.5}


def test_percentiles() -> None:
    values = [float(n) for n in range(101)]
    assert (percentile(values, 50), percentile(values, 95)) == (50.0, 95.0)


def test_saved_report_matches_the_saved_results() -> None:
    comparison = ROOT / "eval" / "day2_comparison.json"
    report = render(json.loads(comparison.read_text(encoding="utf-8")))
    assert comparison.with_suffix(".md").read_text(encoding="utf-8") == report
    for sessions in ("1", "5", "20"):
        # One row each for the three measures, with and without the jobs.
        assert report.count(f"\n| {sessions} | ") == 3
