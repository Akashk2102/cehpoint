"""Remove the sample and demo people, then load the 20 sample people again.

Usage: python -m scripts.reset --yes [--all-people] [--no-seed]

Without --yes it only says what would be deleted. By default it deletes:
- the 20 sample people, with anything that was added to them since
- people whose memories were all written by the sample agent

Everyone else is kept. --all-people deletes every person, including real ones. Retention rules, API
keys, Deletion Certificates and the audit log are never changed. Running it twice is safe.

This is for test data. To forget a real person, use erasure, which issues a certificate.
"""

import argparse
import asyncio
import json
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import SessionFactory, create_engine, create_session_factory
from app.models import AuditLog, Event, MemorySummary, RetentionPolicy, Subject
from app.services.embedder import Embedder
from app.services.memory_writer import MemoryWriter
from sample_agent.agent import SOURCE as AGENT_SOURCE
from scripts.generate_synthetic_data import DEFAULT_OUTPUT
from scripts.seed import SOURCE as SEED_SOURCE
from scripts.seed import seed


class CannotSeedError(Exception):
    """The sample data would not fit, so nothing was deleted."""


async def people_to_delete(
    session: AsyncSession, dataset: dict[str, Any], *, all_people: bool
) -> list[uuid.UUID]:
    if all_people:
        return list(await session.scalars(select(Subject.id)))

    def has_event(*conditions):
        return select(Event.id).where(Event.subject_id == Subject.id, *conditions).exists()

    # A sample id alone is not enough: an agent could be using the same id for a real person.
    sample_ids = [subject["subject_ref"] for subject in dataset["subjects"]]
    sample = Subject.external_ref.in_(sample_ids) & has_event(Event.source == SEED_SOURCE)
    demo = has_event(Event.source == AGENT_SOURCE) & ~has_event(Event.source != AGENT_SOURCE)
    return list(await session.scalars(select(Subject.id).where(sample | demo)))


async def check_sample_fits(session: AsyncSession, dataset: dict[str, Any]) -> None:
    """Refuse before deleting anything if a shortened retention rule would reject the samples."""
    limits = {
        policy.category: policy.ttl_days
        for policy in await session.scalars(select(RetentionPolicy))
    }
    for subject in dataset["subjects"]:
        for event in subject["events"]:
            days = limits[event["category"]]
            if timedelta(minutes=event["minutes_ago"]) >= timedelta(days=days):
                raise CannotSeedError(
                    f"The sample data has older memories than the {days}-day limit for "
                    f"{event['category']}. Raise that limit first, or use --no-seed."
                )


async def delete_people(session: AsyncSession, ids: list[uuid.UUID], actor: str) -> dict[str, int]:
    """Delete people and, through the database's own rules, everything stored about them."""
    counts = {"people_deleted": len(ids)}
    for name, model in (("events_deleted", Event), ("summaries_deleted", MemorySummary)):
        counts[name] = await session.scalar(
            select(func.count()).select_from(model).where(model.subject_id.in_(ids))
        )
    await session.execute(
        delete(Subject).where(Subject.id.in_(ids)).execution_options(synchronize_session=False)
    )
    session.add(AuditLog(action="data.reset", trigger_type="manual", actor=actor, details=counts))
    return counts


async def reset(
    dataset: dict[str, Any],
    sessions: SessionFactory,
    writer: MemoryWriter | None,
    *,
    all_people: bool = False,
) -> tuple[dict[str, int], int, int]:
    """Return what was deleted, and how many people and events were added. Without a writer, the
    sample data is not loaded again."""
    async with sessions.begin() as session:
        if writer:
            await check_sample_fits(session, dataset)
        ids = await people_to_delete(session, dataset, all_people=all_people)
        # The same lock as saving and the jobs use, so they finish first or wait.
        await session.execute(select(Subject.id).where(Subject.id.in_(ids)).with_for_update())
        deleted = await delete_people(session, ids, actor="cli")
    people, events = await seed(dataset, sessions, writer) if writer else (0, 0)
    return deleted, people, events


async def run(args: argparse.Namespace) -> None:
    settings = get_settings()
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    engine = create_engine(settings.sqlalchemy_url())
    sessions = create_session_factory(engine)
    try:
        if not args.yes:
            async with sessions() as session:
                ids = await people_to_delete(session, dataset, all_people=args.all_people)
                total = await session.scalar(select(func.count()).select_from(Subject))
            whom = "people, including real ones" if args.all_people else "sample and demo people"
            sys.exit(
                f"This would delete {len(ids)} of {total} people ({whom}). "
                "Nothing was changed. Add --yes to do it."
            )
        # Loaded before anything is deleted, in case the model is missing.
        writer = (
            None if args.no_seed else MemoryWriter(sessions, Embedder(settings.model_cache_dir))
        )
        deleted, people, events = await reset(dataset, sessions, writer, all_people=args.all_people)
    except CannotSeedError as error:
        sys.exit(f"{error} Nothing was changed.")
    finally:
        await engine.dispose()
    print(
        f"Deleted {deleted['people_deleted']} people, {deleted['events_deleted']} events and "
        f"{deleted['summaries_deleted']} summaries. Added {people} people and {events} events."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--yes", action="store_true", help="really delete")
    parser.add_argument("--all-people", action="store_true", help="delete real people too")
    parser.add_argument("--no-seed", action="store_true", help="do not load the sample data again")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_OUTPUT)
    asyncio.run(run(parser.parse_args()))
