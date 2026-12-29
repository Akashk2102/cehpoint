import json

import httpx
import pytest

from app.services.summarizer import (
    MAX_SUMMARY_CHARS,
    ExtractiveSummarizer,
    OllamaSummarizer,
)

TEXTS = ["It rained.", "Sun today.", "it rained.", "Windy."]


async def test_extractive_summary_removes_repeats_and_puts_common_ones_first() -> None:
    assert await ExtractiveSummarizer().summarize(TEXTS) == (
        "it rained. Windy. Sun today.",
        "extractive",
    )


async def test_extractive_summary_has_a_length_limit() -> None:
    summary, _ = await ExtractiveSummarizer().summarize([f"{n}" * 900 for n in range(5)])
    assert len(summary) <= MAX_SUMMARY_CHARS


def ollama(handler) -> OllamaSummarizer:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://ollama")
    return OllamaSummarizer(client, "small-model")


async def test_ollama_is_used_when_it_answers() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/api/generate"
        assert body["model"] == "small-model"
        assert "It rained." in body["prompt"]
        return httpx.Response(200, json={"response": " Mixed weather. "})

    assert await ollama(answer).summarize(TEXTS) == ("Mixed weather.", "ollama:small-model")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"response": "  "}),
        httpx.ConnectError("refused"),
    ],
    ids=["error", "not-json", "no-text", "wrong-shape", "blank", "unreachable"],
)
async def test_sentences_are_used_when_ollama_fails(response) -> None:
    def answer(_: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    _, method = await ollama(answer).summarize(TEXTS)
    assert method == "extractive"
