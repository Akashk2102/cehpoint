"""Finding facts in what a customer writes, with plain rules and no language model.

The same rules read a fact back out of a recalled memory, so an answer always comes from what is
stored. Wording the rules do not know is not recognised as a fact.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

LANGUAGES = (
    "English|Hindi|Bengali|Marathi|Telugu|Tamil|Gujarati|Urdu|Kannada|Odia|Malayalam|Punjabi|"
    "Assamese|Nepali|French|German|Spanish|Arabic"
)
PHONE = r"\+?(?:\d[\s-]?){9,14}\d"
AMOUNT = r"(?:Rs\.?|INR|₹)\s?\d[\d,]*(?:\.\d+)?"
TIME = r"\d{1,2}(?::\d{2})?\s?(?:am|pm)"
CLOCK = rf"(?:after|before|around|at)\s+{TIME}|between\s+{TIME}\s+and\s+{TIME}"
PLACE = r"[A-Z][a-zA-Z]+(?:\s[A-Z][a-zA-Z]+)?"
# Words before a value which say that it is not, or no longer, the right one.
NOT_THIS = (
    r"\b(?:instead\s+of|rather\s+than|not(?:\s+in)?|no\s+longer(?:\s+\w+){0,2}|from|"
    r"(?:don't|do\s+not|can't|cannot|stop|never)(?:\s+\w+){1,4}?|"
    r"old\s+(?:one|number|price|quote)\s+(?:is|was))\s+"
)

QUESTION_START = re.compile(
    r"^(?:what|which|where|who|how|why|when\s+(?:is|are|do|did|does|will|can|should|was)|"
    r"(?:do|does|did|is|are|am|have|has)\s+(?:i|you|we|they|it|my|your|the|this|that|there)|"
    r"(?:can|could|will|would)\s+you\s+(?:tell|remind|check|confirm)|tell\s+me|remind\s+me)\b",
    re.IGNORECASE,
)
# The full stop in "Rs. 500" does not end a sentence.
SENTENCE_END = re.compile(r"(?<=[.!?])(?<!Rs\.)\s+", re.IGNORECASE)


@dataclass(frozen=True)
class FactKind:
    """One kind of fact, with how it is stored, recognised and asked about."""

    key: str
    label: str
    category: str
    importance: float
    asked_about: str
    find: Callable[[str], str | None]


@dataclass(frozen=True)
class Fact:
    kind: FactKind
    value: str
    # The sentence it was found in. This is what gets stored.
    sentence: str


def last_value(value: str, *, about: str = "", ignore_case: bool = True) -> Callable:
    """Find the last mention of `value` that is not ruled out, if the text is `about` it."""
    flags = re.IGNORECASE if ignore_case else 0
    ruled_out = re.compile(rf"(?i:{NOT_THIS})(?:{value})", flags)
    mention = re.compile(rf"(?:{value})(?![\w-])", flags)
    topic = re.compile(about, re.IGNORECASE)

    def find(text: str) -> str | None:
        if not topic.search(text):
            return None
        found = mention.findall(ruled_out.sub(" ", text))
        return found[-1].strip() if found else None

    return find


def after_phrase(phrase: str, value: str) -> Callable:
    """Find the `value` that follows a fixed phrase."""
    pattern = re.compile(rf"\b(?i:{phrase})\s+({value})")

    def find(text: str) -> str | None:
        found = pattern.findall(text)
        return found[-1].strip() if found else None

    return find


FACT_KINDS = (
    FactKind(
        "preferred_language", "preferred language", "preferences", 0.7,
        r"\blanguage\b|\bspeak\b",
        lambda text: (value := last_value(
            rf"\b(?:{LANGUAGES})\b",
            about=r"\b(?:speak|talk|language|prefer|switch|reply|write)\b",
        )(text)) and value.capitalize(),
    ),
    FactKind(
        "phone", "phone number", "contact_details", 0.8,
        r"\bphone\b|\bmobile\b|\bwhatsapp\b|(?<!reference )(?<!case )(?<!ticket )\bnumber\b",
        last_value(PHONE, about=r"\b(?:phone|number|mobile|call|whatsapp|reach|contact)\b"),
    ),
    FactKind(
        "email", "email address", "contact_details", 0.8,
        r"\be-?mail\b",
        last_value(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ),
    FactKind(
        "price_quote", "price quote", "case_facts", 0.8,
        r"\bquoted?\b|\bprice\b|\bcost\b|\bpay\b|\bestimate\b",
        last_value(AMOUNT, about=r"\b(?:quoted?|price|cost|estimate)\b"),
    ),
    FactKind(
        "city", "city", "contact_details", 0.6,
        r"\bcity\b|\blive\b|\bbased\b|\blocated\b",
        after_phrase(
            r"(?:live\s+in|living\s+in|(?:moved|relocated|shifted)\s+to|based\s+in)", PLACE
        ),
    ),
    FactKind(
        "contact_time", "best time to call", "preferences", 0.5,
        r"\bwhen\b.*\b(?:call|contact|reach)|\btime\b.*\b(?:call|contact|reach)",
        last_value(CLOCK, about=r"\b(?:call|contact|reach|ring)\b"),
    ),
    FactKind(
        "case_reference", "case reference", "case_facts", 0.9,
        r"\breference\b|\bcase (?:number|id)\b|\bticket\b",
        last_value(r"\b[A-Z]{2,6}-\d{3,10}", ignore_case=False),
    ),
    FactKind(
        "case_status", "case status", "case_facts", 0.7,
        r"\bstatus\b",
        after_phrase(r"status\s+(?:has\s+changed\s+from\s+.+?\s+to|is\s+now|is)\s*:?", r"[^.!?]+"),
    ),
    FactKind(
        "service", "requested service", "case_facts", 0.8,
        r"\bservice\b",
        after_phrase(r"service\s+I\s+(?:need|want)\s+is", r"[^.!?]+"),
    ),
)  # fmt: skip


def split_sentences(message: str) -> list[str]:
    return [part.strip() for part in SENTENCE_END.split(message.strip()) if part.strip()]


def is_question(sentence: str) -> bool:
    return sentence.endswith("?") or bool(QUESTION_START.match(sentence))


def find_facts(message: str) -> list[Fact]:
    """The facts a customer states. Real questions are skipped: they ask, they do not tell."""
    facts = {}
    for sentence in split_sentences(message):
        if QUESTION_START.match(sentence):
            continue
        for kind in FACT_KINDS:
            if value := kind.find(sentence):
                # If one message corrects itself, the last value counts.
                facts[kind.key] = Fact(kind, value, sentence)
    return list(facts.values())


def small_talk(message: str) -> str:
    """The statements that hold no fact. Kept briefly as conversation, never as a fact."""
    fact_sentences = {fact.sentence for fact in find_facts(message)}
    return " ".join(
        sentence
        for sentence in split_sentences(message)
        if sentence not in fact_sentences and not is_question(sentence)
    )


def asked_about(message: str) -> list[FactKind]:
    """The kinds of fact the questions in a message ask for."""
    questions = [sentence for sentence in split_sentences(message) if is_question(sentence)]
    return [
        kind
        for kind in FACT_KINDS
        if any(re.search(kind.asked_about, question, re.IGNORECASE) for question in questions)
    ]
