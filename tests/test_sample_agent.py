import json
import re

import httpx
import pytest
from agent_memory import AsyncMemoryClient
from httpx import AsyncClient

from sample_agent.__main__ import DEMO_SESSIONS
from sample_agent.agent import SupportAgent
from sample_agent.facts import asked_about, find_facts, small_talk
from sample_agent.ollama import OllamaWriter
from scripts.generate_synthetic_data import generate


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("I prefer to speak in English.", {"preferred_language": "English"}),
        ("Switch from English to hindi please", {"preferred_language": "Hindi"}),
        ("I prefer Hindi now, not English", {"preferred_language": "Hindi"}),
        ("Can you speak to me in Tamil?", {"preferred_language": "Tamil"}),
        ("I don't speak Hindi.", {}),
        ("Which language do I speak, English?", {}),
        (
            "My number is no longer +91 00000 11111, it is +91 00000 22222.",
            {"phone": "+91 00000 22222"},
        ),
        ("Call me on 2026-12-30", {}),
        ("The quote went from Rs. 52,000 to Rs. 58,000.", {"price_quote": "Rs. 58,000"}),
        ("I have moved from Kochi and now live in Pune.", {"city": "Pune"}),
        ("My email is asha@example.com, not old@example.com", {"email": "asha@example.com"}),
        ("Please call me between 2 pm and 4 pm.", {"contact_time": "between 2 pm and 4 pm"}),
        ("Do not call me before 10 am.", {}),
        (
            "I live in Pune. My case reference number is CEH-45976.",
            {"city": "Pune", "case_reference": "CEH-45976"},
        ),
        ("The weather is terrible.", {}),
    ],
)
def test_facts_are_read_from_messages(message: str, expected: dict[str, str]) -> None:
    assert {fact.kind.key: fact.value for fact in find_facts(message)} == expected


def test_every_fact_in_the_sample_data_is_recognised() -> None:
    for subject in generate()["subjects"]:
        for event in subject["events"]:
            key = event["key"].split("/")[1]
            found = {fact.kind.key for fact in find_facts(event["content"])}
            assert found == (set() if key == "small_talk" else {key}), event["content"]


def test_only_statements_without_facts_are_small_talk() -> None:
    message = "I live in Pune. The rain is heavy. What is my quote?"
    assert small_talk(message) == "The rain is heavy."
    assert [kind.key for kind in asked_about(message)] == ["price_quote"]


@pytest.fixture
def say(client: AsyncClient, subject_ref: str):
    async def send(message: str, session: str = "one") -> dict:
        body = {"subject_ref": subject_ref, "session_id": session, "message": message}
        response = await client.post("/api/v1/agent/chat", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    return send


async def test_agent_answers_with_the_newer_fact_in_a_later_session(say) -> None:
    for number, messages in enumerate(DEMO_SESSIONS[:2], start=1):
        for message in messages:
            await say(message, f"session-{number}")

    both = await say("Which language do I prefer, and what is my phone number?", "session-3")
    assert "Your preferred language is Hindi. Before that it was English." in both["reply"]
    assert "Your phone number is +91 00000 22222." in both["reply"]
    assert both["saved"] == []
    assert both["written_by"] == "rules"

    for memory in both["recalled"]:
        assert set(memory["scores"]) == {
            "meaning", "recency", "importance", "strength", "combined_score",
        }  # fmt: skip
    outdated = {memory["content"] for memory in both["recalled"] if memory["superseded"]}
    assert "Hello, I prefer to speak in English." in outdated

    quote = await say("What price was I quoted?", "session-3")
    assert quote["reply"] == "Your price quote is Rs 52,000."


async def test_agent_says_what_a_new_fact_replaces(say) -> None:
    await say("The price you quoted me is Rs 52,000.")
    answer = await say("The price quote is now Rs 58,000.")
    assert answer["reply"] == "I have noted your price quote: Rs 58,000. It replaces Rs 52,000."
    [saved] = answer["saved"]
    assert saved["fact_key"] == "price_quote"
    assert len(saved["result"]["superseded_event_ids"]) == 1


async def test_agent_admits_what_it_does_not_know(say) -> None:
    assert (await say("What is my phone number?"))[
        "reply"
    ] == "I do not have your phone number yet."
    await say("I live in Pune.")
    assert (await say("What is my phone number?"))[
        "reply"
    ] == "I do not have your phone number yet."
    unknown = await say("Who won the football match?")
    assert unknown["reply"] == "I do not remember anything about that."


async def test_agent_keeps_people_apart(client: AsyncClient, say, subject_ref: str) -> None:
    await say("My phone number is +91 00000 33333.")
    body = {
        "subject_ref": f"{subject_ref}-other",
        "session_id": "one",
        "message": "What is my phone number?",
    }
    assert "33333" not in (await client.post("/api/v1/agent/chat", json=body)).text


async def test_agent_forgets_an_erased_customer(client: AsyncClient, say, subject_ref: str) -> None:
    await say("I live in Pune.")
    body = {"subject_ref": subject_ref, "requested_by": "privacy desk"}
    assert (await client.post("/api/v1/erasure", json=body)).status_code == 201
    answer = await say("Which city do I live in?")
    assert (answer["reply"], answer["recalled"]) == ("I do not have your city yet.", [])


async def test_agent_answers_from_the_sample_data(client: AsyncClient, remember, say) -> None:
    """Facts saved by someone else, without the agent's fact keys, are understood as well."""
    await remember("My phone number is +91 00000 89482.", category="contact_details")
    await remember(
        "I have a new phone number, +91 00000 75107. The old one no longer works.",
        category="contact_details",
    )
    answer = await say("What is my phone number?")
    assert answer["reply"].startswith("Your phone number is +91 00000 75107.")


@pytest.mark.parametrize("message", ["", "   ", "x" * 2001])
async def test_bad_messages_are_refused(client: AsyncClient, message: str) -> None:
    body = {"subject_ref": "a", "session_id": "b", "message": message}
    assert (await client.post("/api/v1/agent/chat", json=body)).status_code == 422


async def test_ollama_only_rewords_and_failure_falls_back(
    app, agent_key: str, subject_ref: str
) -> None:
    working = True

    def ollama(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["prompt"]
        number = re.search(r"DRAFT: .*?(\+91 00000 \d+)", prompt)[1]
        return httpx.Response(200 if working else 500, json={"response": f"It is {number}!"})

    writer = OllamaWriter("http://ollama", "tiny", transport=httpx.MockTransport(ollama))
    async with AsyncMemoryClient(
        "http://test", api_key=agent_key, transport=httpx.ASGITransport(app)
    ) as sdk:
        agent = SupportAgent(sdk, writer)
        reworded = await agent.reply(subject_ref, "My phone number is +91 00000 44444.", "one")
        assert (reworded.reply, reworded.written_by) == ("It is +91 00000 44444!", "ollama:tiny")
        working = False
        plain = await agent.reply(subject_ref, "What is my phone number?", "one")
        assert plain.reply == "Your phone number is +91 00000 44444."
        assert plain.written_by == "rules"
