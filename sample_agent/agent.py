"""The support agent: note the facts, look up what is remembered, answer from it.

It keeps nothing itself. Everything it knows about a customer comes back through the SDK, so it
works the same after a restart or in a new session.
"""

from typing import Protocol

from agent_memory import AsyncMemoryClient, Memory, NotFoundError, SavedEvent, ScoreWeights
from pydantic import BaseModel

from sample_agent.facts import FactKind, asked_about, find_facts, is_question, small_talk

# How the agent is named in the list of API keys and in the audit log.
AGENT_NAME = "sample-agent"
SOURCE = "sample_agent"
RECALL_LIMIT = 8
SMALL_TALK_IMPORTANCE = 0.2
# Below this, a memory is not close enough to an open question to be worth repeating.
MIN_MEANING = 0.35


class Writer(Protocol):
    name: str

    async def rewrite(self, message: str, answer: str) -> str | None: ...


class SavedMemory(BaseModel):
    content: str
    # Empty for small talk.
    fact_key: str | None
    result: SavedEvent


class AgentReply(BaseModel):
    reply: str
    # "rules", or "ollama:" and the model name.
    written_by: str
    saved: list[SavedMemory]
    recalled: list[Memory]
    weights: ScoreWeights | None


class SupportAgent:
    def __init__(self, memory: AsyncMemoryClient, writer: Writer | None = None) -> None:
        self._memory = memory
        self._writer = writer

    async def reply(self, customer: str, message: str, session_id: str) -> AgentReply:
        saved = await self._save(customer, message, session_id)
        asked = asked_about(message)
        recalled: list[Memory] = []
        weights = None
        try:
            result = await self._memory.recall(customer, message, limit=RECALL_LIMIT)
            recalled, weights = result.results, result.weights
            # A question about two things can crowd one of them out, so look each one up as well.
            for kind in asked:
                extra = await self._memory.recall(
                    customer,
                    f"What is the customer's {kind.label}?",
                    categories=[kind.category],
                    limit=RECALL_LIMIT,
                )
                known = {memory.event_id or memory.summary_id for memory in recalled}
                recalled += [
                    memory
                    for memory in extra.results
                    if (memory.event_id or memory.summary_id) not in known
                    and kind.find(memory.content)
                ]
        except NotFoundError:
            # A new customer who has only asked questions so far.
            pass

        answer = self._answer(message, saved, asked, recalled)
        written_by = "rules"
        if self._writer and (rewritten := await self._writer.rewrite(message, answer)):
            answer, written_by = rewritten, self._writer.name
        return AgentReply(
            reply=answer, written_by=written_by, saved=saved, recalled=recalled, weights=weights
        )

    async def _save(self, customer: str, message: str, session_id: str) -> list[SavedMemory]:
        saved = []
        for fact in find_facts(message):
            result = await self._memory.remember(
                customer,
                fact.sentence,
                category=fact.kind.category,
                # The key makes a newer value replace the older one for certain.
                fact_key=fact.kind.key,
                importance=fact.kind.importance,
                session_id=session_id,
                source=SOURCE,
            )
            saved.append(SavedMemory(content=fact.sentence, fact_key=fact.kind.key, result=result))
        # Questions are not saved: they would match later questions better than the answers do.
        if talk := small_talk(message):
            result = await self._memory.remember(
                customer,
                talk,
                category="conversation",
                importance=SMALL_TALK_IMPORTANCE,
                session_id=session_id,
                source=SOURCE,
            )
            saved.append(SavedMemory(content=talk, fact_key=None, result=result))
        return saved

    @staticmethod
    def _answer(
        message: str, saved: list[SavedMemory], asked: list[FactKind], recalled: list[Memory]
    ) -> str:
        parts = []
        noted = {fact.kind.key: fact for fact in find_facts(message)}
        for memory in saved:
            if fact := noted.get(memory.fact_key):
                _, before = _current_and_previous(fact.kind, recalled)
                changed = memory.result.superseded_event_ids
                was = f" It replaces {before}." if changed and before else ""
                parts.append(f"I have noted your {fact.kind.label}: {fact.value}.{was}")

        for kind in asked:
            if kind.key in noted:
                continue
            value, before = _current_and_previous(kind, recalled)
            if value is None:
                parts.append(f"I do not have your {kind.label} yet.")
            else:
                was = f" Before that it was {before}." if before else ""
                parts.append(f"Your {kind.label} is {value}.{was}")

        if not parts and is_question(message.strip()):
            best = next((m for m in recalled if not m.superseded), None)
            if best and best.scores.meaning >= MIN_MEANING:
                parts.append(f'The closest thing I remember is: "{best.content}"')
            else:
                parts.append("I do not remember anything about that.")
        return " ".join(parts) or "Thank you, I have made a note of that."


def _current_and_previous(kind: FactKind, recalled: list[Memory]) -> tuple[str | None, str | None]:
    """The newest stored value of a fact, and the different one before it."""
    values = [
        value
        for memory in sorted(
            recalled, key=lambda m: (not m.superseded, m.occurred_at), reverse=True
        )
        if memory.category == kind.category and (value := kind.find(memory.content))
    ]
    if not values:
        return None, None
    return values[0], next((value for value in values if value != values[0]), None)
