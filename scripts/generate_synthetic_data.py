"""Create the synthetic conversations used for demos and recall benchmarks.

Usage: python -m scripts.generate_synthetic_data [--seed 42] [--output data/synthetic_dataset.json]

The same seed always gives the same file. Times are stored as "minutes ago" and turned into dates
when the data is loaded, so the dataset never goes stale. Every person is invented: phone numbers
start with 00000, which cannot be dialled, and case references exist only here.
"""

import argparse
import json
import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_SEED = 42
DEFAULT_OUTPUT = Path("data/synthetic_dataset.json")

# How many people have each conversation length: 20 people in total.
SUBJECTS_PER_SESSION_COUNT = {1: 7, 5: 7, 20: 6}
DAYS_BETWEEN_SESSIONS = 5
MINUTES_PER_DAY = 24 * 60
MINUTES_BETWEEN_MESSAGES = 2

NAMES = [
    "Aarav Mehta", "Diya Nair", "Kabir Sethi", "Meera Pillai", "Rohan Das",
    "Ishita Bose", "Arjun Rao", "Sana Qureshi", "Vikram Joshi", "Leela Menon",
    "Farhan Ali", "Ananya Ghosh", "Dev Malhotra", "Priya Iyer", "Nikhil Verma",
    "Tara Kulkarni", "Imran Shaikh", "Kavya Reddy", "Sameer Kapoor", "Ritu Saxena",
]  # fmt: skip
CITIES = ["Kolkata", "Pune", "Jaipur", "Kochi", "Lucknow", "Indore", "Chennai", "Bhopal"]
SERVICES = ["website security audit", "cloud migration", "mobile app build", "data recovery"]
CONTACT_TIMES = ["before 10 am", "between 2 pm and 4 pm", "after 6 pm"]
CASE_STAGES = [
    "waiting for documents",
    "under technical review",
    "approved and scheduled",
    "closed",
]
SMALL_TALK = [
    "Thanks for the quick reply, that helps a lot.",
    "Sorry, I was travelling and missed your last message.",
    "Could you resend the meeting link? The old one did not open.",
    "The weather has been terrible here all week.",
    "I will check with my colleague and get back to you.",
    "The support chat was a bit slow to load today.",
    "Happy festive season to you and the team.",
    "I read the brochure you shared and it was easy to follow.",
    "My laptop restarted in the middle of our last chat.",
    "Can we keep today's call short? I have another meeting.",
]


@dataclass(frozen=True)
class Fact:
    """Something the person tells us, and the wording used when it changes."""

    key: str
    category: str
    importance: float
    question: str
    first: str
    update: str
    # Returns one value per version. The argument is the most versions that can fit.
    values: Callable[[random.Random, int], list[str]]


def distinct_phones(rng: random.Random, limit: int) -> list[str]:
    return [f"+91 00000 {n}" for n in rng.sample(range(10_000, 100_000), min(2, limit))]


def rising_quotes(rng: random.Random, limit: int) -> list[str]:
    amounts = [rng.randrange(40, 90) * 1000]
    while len(amounts) < min(3, limit):
        amounts.append(amounts[-1] + rng.randrange(3, 12) * 1000)
    return [f"Rs {amount:,}" for amount in amounts]


FACTS = [
    Fact(
        "case_reference", "case_facts", 0.9,
        "What is the client's case reference number?",
        "My case reference number is {value}.",
        "",
        lambda rng, _: [f"CEH-{rng.randrange(10_000, 100_000)}"],
    ),
    Fact(
        "service", "case_facts", 0.8,
        "Which service did the client ask for?",
        "The service I need is {value}.",
        "",
        lambda rng, _: [rng.choice(SERVICES)],
    ),
    Fact(
        "contact_time", "preferences", 0.5,
        "What time of day does the client want to be called?",
        "Please call me {value}, that suits me best.",
        "",
        lambda rng, _: [rng.choice(CONTACT_TIMES)],
    ),
    Fact(
        "preferred_language", "preferences", 0.7,
        "Which language does the client prefer to speak?",
        "I prefer to speak in {value}.",
        "From now on, please speak to me in {value} instead of {previous}.",
        lambda _, limit: ["English", "Hindi"][:limit],
    ),
    Fact(
        "phone", "contact_details", 0.8,
        "What is the client's phone number?",
        "My phone number is {value}.",
        "I have a new phone number, {value}. The old one no longer works.",
        distinct_phones,
    ),
    Fact(
        "city", "contact_details", 0.6,
        "Which city does the client live in?",
        "I live in {value}.",
        "I have moved from {previous} and now live in {value}.",
        lambda rng, limit: rng.sample(CITIES, min(2, limit)),
    ),
    Fact(
        "price_quote", "case_facts", 0.8,
        "What price was the client quoted?",
        "The price you quoted me is {value}.",
        "The price quote has been updated from {previous} to {value}.",
        rising_quotes,
    ),
    Fact(
        "case_status", "case_facts", 0.7,
        "What is the current status of the client's case?",
        "The case status is: {value}.",
        "The case status has changed from {previous} to {value}.",
        lambda _, limit: CASE_STAGES[:limit],
    ),
]  # fmt: skip


def build_subject(rng: random.Random, number: int, session_count: int) -> dict[str, Any]:
    ref = f"client-{number:03d}"
    messages: dict[int, list[dict[str, Any]]] = {s: [] for s in range(1, session_count + 1)}
    questions = []

    for fact in FACTS:
        values = fact.values(rng, session_count)
        # First stated in session 1. Each change lands in its own later session, in order.
        sessions = [1, *sorted(rng.sample(range(2, session_count + 1), len(values) - 1))]
        keys = [f"{ref}/{fact.key}/v{version}" for version in range(1, len(values) + 1)]
        for index, (session, value, key) in enumerate(zip(sessions, values, keys, strict=True)):
            wording = fact.update if index else fact.first
            messages[session].append(
                {
                    "key": key,
                    "category": fact.category,
                    "content": wording.format(
                        value=value, previous=values[index - 1] if index else ""
                    ),
                    "importance": fact.importance,
                }
            )
        questions.append(
            {
                "id": f"{ref}/{fact.key}",
                "subject_ref": ref,
                "question": fact.question,
                "expected_answer": values[-1],
                "expected_event_key": keys[-1],
                "outdated_answers": values[:-1],
                "outdated_event_keys": keys[:-1],
            }
        )

    events = []
    for session, facts in messages.items():
        small_talk = [
            {
                "key": f"{ref}/small_talk/s{session}-{index}",
                "category": "conversation",
                "content": content,
                "importance": 0.1,
            }
            for index, content in enumerate(rng.sample(SMALL_TALK, rng.randint(1, 3)), start=1)
        ]
        session_messages = facts + small_talk
        rng.shuffle(session_messages)
        # The latest session was one day ago.
        session_start = (1 + (session_count - session) * DAYS_BETWEEN_SESSIONS) * MINUTES_PER_DAY
        for index, message in enumerate(session_messages):
            events.append(
                {
                    **message,
                    "session_id": f"{ref}-session-{session:02d}",
                    "minutes_ago": session_start - index * MINUTES_BETWEEN_MESSAGES,
                }
            )

    return {
        "subject_ref": ref,
        "name": NAMES[number - 1],
        "session_count": session_count,
        "events": events,
        "questions": questions,
    }


def generate(seed: int = DEFAULT_SEED) -> dict[str, Any]:
    rng = random.Random(seed)
    session_counts = [
        count for count, people in SUBJECTS_PER_SESSION_COUNT.items() for _ in range(people)
    ]
    return {
        "seed": seed,
        "subjects": [
            build_subject(rng, number, count) for number, count in enumerate(session_counts, 1)
        ],
    }


def to_json(dataset: dict[str, Any]) -> str:
    return json.dumps(dataset, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    dataset = generate(args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(to_json(dataset), encoding="utf-8", newline="\n")
    subjects = dataset["subjects"]
    print(
        f"Wrote {len(subjects)} people, {sum(len(s['events']) for s in subjects)} events and "
        f"{sum(len(s['questions']) for s in subjects)} questions to {args.output}"
    )


if __name__ == "__main__":
    main()
