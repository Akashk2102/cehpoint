from collections import Counter

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionFactory
from app.models import Event, Subject
from app.schemas.examples import RECALL_EXAMPLES, RECALLED_EXAMPLE
from scripts.generate_synthetic_data import DEFAULT_OUTPUT, generate, to_json
from scripts.seed import seed
from scripts.temporary_database import ROOT


def test_committed_dataset_is_reproducible() -> None:
    committed = (ROOT / DEFAULT_OUTPUT).read_text(encoding="utf-8")
    assert to_json(generate()) == committed


def test_dataset_has_the_planned_shape() -> None:
    subjects = generate()["subjects"]
    assert Counter(s["session_count"] for s in subjects) == {1: 7, 5: 7, 20: 6}
    for subject in subjects:
        sessions = {event["session_id"] for event in subject["events"]}
        assert len(sessions) == subject["session_count"]


def test_every_answer_is_the_latest_version_of_its_fact() -> None:
    for subject in generate()["subjects"]:
        events = {event["key"]: event for event in subject["events"]}
        assert len(events) == len(subject["events"])
        for question in subject["questions"]:
            current = events[question["expected_event_key"]]
            assert question["expected_answer"] in current["content"]
            for key in question["outdated_event_keys"]:
                assert events[key]["minutes_ago"] > current["minutes_ago"]


def test_long_conversations_contain_changed_facts() -> None:
    for subject in generate()["subjects"]:
        changed = {q["id"].split("/")[1] for q in subject["questions"] if q["outdated_answers"]}
        if subject["session_count"] == 1:
            assert not changed
        else:
            assert changed == {
                "preferred_language", "phone", "city", "price_quote", "case_status"
            }  # fmt: skip


async def test_seeding_twice_adds_nothing_and_seeded_facts_can_be_recalled(
    app, client: AsyncClient, sessions: SessionFactory, session: AsyncSession
) -> None:
    dataset = generate()
    expected = sum(len(subject["events"]) for subject in dataset["subjects"])
    assert await seed(dataset, sessions, app.state.writer) == (20, expected)
    assert await seed(dataset, sessions, app.state.writer) == (0, 0)

    stored = await session.scalar(
        select(func.count())
        .select_from(Event)
        .join(Subject)
        .where(Subject.external_ref.in_([person["subject_ref"] for person in dataset["subjects"]]))
    )
    assert stored == expected

    # The case reference is mentioned once, in the first of 20 sessions.
    question = next(
        q for q in dataset["subjects"][-1]["questions"] if q["id"].endswith("/case_reference")
    )
    response = await client.post(
        "/api/v1/recall",
        json={"subject_ref": question["subject_ref"], "query": question["question"], "limit": 5},
    )
    keys = [result["metadata"]["dataset_key"] for result in response.json()["results"]]
    assert question["expected_event_key"] in keys

    # The response shown in the API documentation is what a reader really gets.
    example = RECALL_EXAMPLES["sample_data_phone"]["value"]
    results = (await client.post("/api/v1/recall", json=example)).json()["results"]
    documented = RECALLED_EXAMPLE["results"]
    assert [r["content"] for r in results] == [r["content"] for r in documented]
    for result, shown in zip(results, documented, strict=True):
        assert result["scores"] == pytest.approx(shown["scores"], abs=0.01)
