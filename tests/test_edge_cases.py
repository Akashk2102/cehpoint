import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Subject
from app.schemas.examples import RECALL_EXAMPLES, SAVE_EXAMPLES
from app.schemas.memory import MAX_CONTENT_CHARS

EQUAL = {"meaning": 0.4, "recency": 0.3, "importance": 0.3}
# 260 words, which is more than the 256 tokens the model reads.
LONG_START = " ".join(["the client called us"] * 65)


@pytest.mark.parametrize(
    "weights",
    [
        {**EQUAL, "meaning": 0.9},
        {"meaning": 0, "recency": 0, "importance": 0},
        {"meaning": -0.5, "recency": 0.75, "importance": 0.75},
        {"meaning": 1.5, "recency": -0.25, "importance": -0.25},
        {**EQUAL, "meaning": "heavy"},
        {**EQUAL, "meaning": None},
        {"meaning": 0.5, "recency": 0.5},
        {**EQUAL, "strength": 0.5},
        {**EQUAL, "strength": -0.1},
        {**EQUAL, "luck": 0},
        [0.4, 0.3, 0.3],
    ],
    ids=[
        "sum-above-1", "all-zero", "negative", "above-1", "text", "null", "missing",
        "strength-sum", "negative-strength", "extra", "list",
    ],
)  # fmt: skip
async def test_invalid_weights_are_rejected(
    client: AsyncClient, remember, subject_ref: str, weights: object
) -> None:
    await remember("The case is open.")
    response = await client.post(
        "/api/v1/recall", json={"subject_ref": subject_ref, "query": "case", "weights": weights}
    )
    assert response.status_code == 422, response.text
    assert any("weights" in problem["loc"] for problem in response.json()["detail"])


async def test_request_weights_change_that_request_only(
    client: AsyncClient, remember, subject_ref: str
) -> None:
    await remember("The case is open.", importance=0.1)
    await remember("The weather is nice today.", importance=1.0)
    body = {"subject_ref": subject_ref, "query": "Is the case open?"}
    by_importance = {"meaning": 0, "recency": 0, "importance": 1}

    custom = (await client.post("/api/v1/recall", json={**body, "weights": by_importance})).json()
    assert custom["weights"] == {**by_importance, "strength": 0}
    assert custom["results"][0]["content"] == "The weather is nice today."
    assert custom["results"][0]["scores"]["combined_score"] == 1.0

    default = (await client.post("/api/v1/recall", json=body)).json()
    assert default["weights"] == {
        "meaning": 0.55,
        "recency": 0.2,
        "importance": 0.15,
        "strength": 0.1,
    }
    assert default["results"][0]["content"] == "The case is open."


@pytest.mark.parametrize(
    "fields", [{"subject_ref": ""}, {"subject_ref": "   "}, {"query": ""}, {"query": "  "}]
)
async def test_blank_person_or_question_is_rejected(
    client: AsyncClient, subject_ref: str, fields: dict
) -> None:
    body = {"subject_ref": subject_ref, "query": "case", **fields}
    assert (await client.post("/api/v1/recall", json=body)).status_code == 422


async def test_person_without_memories_gets_an_empty_list(
    client: AsyncClient, subject_ref: str, session: AsyncSession
) -> None:
    session.add(Subject(external_ref=subject_ref))
    await session.commit()
    response = await client.post(
        "/api/v1/recall", json={"subject_ref": subject_ref, "query": "case"}
    )
    assert response.status_code == 200
    assert response.json()["results"] == []


async def test_long_text_is_kept_whole_but_matched_on_its_start(
    client: AsyncClient, remember, subject_ref: str
) -> None:
    with_fact = f"{LONG_START} and their phone number is +91 00000 33333"
    without_fact = f"{LONG_START} and we talked about gardening"
    assert (await remember(with_fact)).status_code == 201
    assert (await remember(without_fact)).status_code == 201

    response = await client.post(
        "/api/v1/recall", json={"subject_ref": subject_ref, "query": "phone number"}
    )
    results = response.json()["results"]
    assert {result["content"] for result in results} == {with_fact, without_fact}
    # The endings differ, but the model never reads that far, so meaning is the same.
    assert results[0]["scores"]["meaning"] == pytest.approx(
        results[1]["scores"]["meaning"], abs=1e-4
    )


async def test_the_longest_allowed_text_is_saved(remember) -> None:
    assert (await remember("x" * MAX_CONTENT_CHARS)).status_code == 201


async def test_documentation_examples_can_be_sent_as_they_are(
    app: FastAPI, client: AsyncClient
) -> None:
    paths = app.openapi()["paths"]
    for path, examples in (("events", SAVE_EXAMPLES), ("recall", RECALL_EXAMPLES)):
        content = paths[f"/api/v1/{path}"]["post"]["requestBody"]["content"]
        assert content["application/json"]["examples"] == examples

    for example in SAVE_EXAMPLES.values():
        assert (await client.post("/api/v1/events", json=example["value"])).status_code == 201
    response = await client.post("/api/v1/recall", json=RECALL_EXAMPLES["language_update"]["value"])
    assert "Hindi" in response.json()["results"][0]["content"]
