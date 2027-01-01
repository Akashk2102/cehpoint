"""Chat with the sample support agent, or watch it handle a changed fact.

Usage: python -m sample_agent [--demo] [--url http://127.0.0.1:8000] [--customer demo-client]
                              [--ollama-model NAME]

The service must be running. The API key is read from SAMPLE_AGENT_API_KEY, in the environment or in
.env, where the setup script puts it.

--demo uses a new customer id and leaves its memories stored.
"""

import argparse
import asyncio
import sys
import uuid

from agent_memory import AsyncMemoryClient, MemoryApiError
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from sample_agent.agent import AgentReply, SupportAgent
from sample_agent.ollama import OllamaWriter


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    sample_agent_api_key: SecretStr


DEMO_SESSIONS = [
    [
        "Hello, I prefer to speak in English. My phone number is +91 00000 11111.",
        "The price you quoted me is Rs 52,000.",
    ],
    [
        "From now on, please speak to me in Hindi instead of English.",
        "My phone number has changed to +91 00000 22222.",
    ],
    [
        "Which language do I prefer, and what is my phone number?",
        "What price was I quoted?",
    ],
]


def show(answer: AgentReply) -> None:
    for memory in answer.saved:
        kind = memory.fact_key or "conversation"
        replaced = len(memory.result.superseded_event_ids)
        note = f", replaces {replaced} older" if replaced else ""
        print(f"    saved     [{kind}{note}] {memory.content}")
    for memory in answer.recalled[:4]:
        s = memory.scores
        state = "outdated" if memory.superseded else "current "
        print(
            f"    recalled  [{state}] {s.combined_score:.2f} = meaning {s.meaning:.2f}, "
            f"recency {s.recency:.2f}, importance {s.importance:.2f}, strength {s.strength:.2f}"
            f"  {memory.content}"
        )
    writer = "" if answer.written_by == "rules" else f" ({answer.written_by})"
    print(f"Agent{writer}: {answer.reply}\n")


async def demo(agent: SupportAgent) -> None:
    customer = f"demo-{uuid.uuid4().hex[:8]}"
    for number, messages in enumerate(DEMO_SESSIONS, start=1):
        print(f"--- Session {number} with {customer} ---")
        for message in messages:
            print(f"Customer: {message}")
            show(await agent.reply(customer, message, f"{customer}-session-{number}"))


async def chat(agent: SupportAgent, customer: str) -> None:
    session_id = f"{customer}-{uuid.uuid4().hex[:8]}"
    print(f"Chatting as {customer}. Press Enter on an empty line to stop.\n")
    while message := (await asyncio.to_thread(input, "You: ")).strip():
        show(await agent.reply(customer, message, session_id))


async def main(args: argparse.Namespace) -> None:
    try:
        api_key = AgentSettings().sample_agent_api_key.get_secret_value()
    except ValidationError:
        sys.exit("SAMPLE_AGENT_API_KEY is not set. Run the setup script first, as in the README.")
    writer = OllamaWriter(args.ollama_url, args.ollama_model) if args.ollama_model else None
    async with AsyncMemoryClient(args.url, api_key=api_key) as memory:
        agent = SupportAgent(memory, writer)
        await (demo(agent) if args.demo else chat(agent, args.customer))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="play a scripted conversation")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--customer", default="demo-client")
    parser.add_argument("--ollama-model", help="phrase the answers with this local model")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    try:
        asyncio.run(main(parser.parse_args()))
    except MemoryApiError as error:
        sys.exit(f"The memory service refused or did not answer: {error}")
    except (KeyboardInterrupt, EOFError):
        pass
