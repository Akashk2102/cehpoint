"""Load the synthetic dataset into the database.

Usage: python -m scripts.seed [--dataset data/synthetic_dataset.json]

Safe to run twice: people who already exist are left alone.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionFactory, create_engine, create_session_factory
from app.models import Subject
from app.schemas.memory import EventCreate
from app.services.embedder import Embedder
from app.services.memory_writer import MemoryWriter
from scripts.generate_synthetic_data import DEFAULT_OUTPUT

SOURCE = "synthetic"


def to_events(subject: dict[str, Any], now: datetime) -> list[EventCreate]:
    return [
        EventCreate(
            subject_ref=subject["subject_ref"],
            subject_name=subject["name"],
            category=event["category"],
            content=event["content"],
            metadata={"dataset_key": event["key"]},
            source=SOURCE,
            session_id=event["session_id"],
            importance=event["importance"],
            occurred_at=now - timedelta(minutes=event["minutes_ago"]),
        )
        for event in subject["events"]
    ]


async def seed(
    dataset: dict[str, Any], sessions: SessionFactory, writer: MemoryWriter
) -> tuple[int, int]:
    """Return how many people and events were added."""
    async with sessions() as session:
        existing = set(await session.scalars(select(Subject.external_ref)))
    now = datetime.now(UTC)
    people = events = 0
    for subject in dataset["subjects"]:
        if subject["subject_ref"] in existing:
            continue
        # One transaction per person, so an interrupted run can simply be started again.
        events += len(await writer.write(to_events(subject, now), actor="seed"))
        people += 1
    return people, events


async def run(dataset: dict[str, Any]) -> None:
    settings = get_settings()
    engine = create_engine(settings.sqlalchemy_url())
    try:
        sessions = create_session_factory(engine)
        writer = MemoryWriter(sessions, Embedder(settings.model_cache_dir))
        people, events = await seed(dataset, sessions, writer)
    finally:
        await engine.dispose()
    skipped = len(dataset["subjects"]) - people
    print(f"Added {people} people and {events} events. Skipped {skipped} already present.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_OUTPUT)
    path = parser.parse_args().dataset
    asyncio.run(run(json.loads(path.read_text(encoding="utf-8"))))
