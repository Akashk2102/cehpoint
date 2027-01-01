"""The reset and API key commands, and the setup scripts."""

import argparse
import io
import re
import shutil
import subprocess
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.keys import is_well_formed
from app.models import AuditLog, Event, RetentionPolicy, Subject
from scripts import api_keys
from scripts import reset as reset_command
from scripts.generate_synthetic_data import generate
from scripts.reset import CannotSeedError, reset
from scripts.temporary_database import ROOT

# --- Reset ---


@pytest.fixture(scope="module")
def small_dataset() -> dict:
    """Two sample people with few events, so that the tests stay quick."""
    smallest = sorted(generate()["subjects"], key=lambda subject: len(subject["events"]))[:2]
    return {"subjects": smallest}


async def refs(session: AsyncSession) -> set[str]:
    return set(await session.scalars(select(Subject.external_ref)))


async def test_reset_restores_samples_and_keeps_everyone_else(
    app: FastAPI, client: AsyncClient, sessions, session, small_dataset, remember, subject_ref
) -> None:
    writer = app.state.writer
    await reset(small_dataset, sessions, writer)
    first, second = (subject["subject_ref"] for subject in small_dataset["subjects"])
    total = sum(len(subject["events"]) for subject in small_dataset["subjects"])
    demo, mixed = f"demo-{uuid.uuid4()}", f"mixed-{uuid.uuid4()}"

    await remember("Something added later.", subject_ref=first)
    await remember("A real memory.")
    await remember("Only the sample agent wrote this.", subject_ref=demo, source="sample_agent")
    await remember("The sample agent wrote this.", subject_ref=mixed, source="sample_agent")
    await remember("Another agent wrote this.", subject_ref=mixed)
    await client.post("/api/v1/erasure", json={"subject_ref": second, "requested_by": "desk"})

    deleted, people, events = await reset(small_dataset, sessions, writer)
    assert deleted["people_deleted"] == 2  # the changed sample person and the demo person
    assert (people, events) == (2, total)
    assert {first, second, subject_ref, mixed} <= await refs(session)
    assert demo not in await refs(session)
    contents = select(Event.content).join(Subject).where(Subject.external_ref == first)
    assert "Something added later." not in (await session.scalars(contents)).all()

    # Doing it again ends in the same state.
    again, people, events = await reset(small_dataset, sessions, writer)
    assert (again["events_deleted"], people, events) == (total, 2, total)
    entry = await session.scalar(
        select(AuditLog).where(AuditLog.action == "data.reset").order_by(AuditLog.id.desc())
    )
    assert entry.details == again
    for table in ("embeddings", "summary_source_links", "memory_summaries", "events"):
        orphans = f"SELECT count(*) FROM {table} WHERE subject_id NOT IN (SELECT id FROM subjects)"
        assert await session.scalar(text(orphans)) == 0


async def test_reset_keeps_a_real_person_with_a_sample_id(
    app: FastAPI, sessions, session: AsyncSession, small_dataset, remember
) -> None:
    ref = f"client-real-{uuid.uuid4()}"
    await remember("A real memory.", subject_ref=ref)
    same_id = {"subjects": [{**small_dataset["subjects"][0], "subject_ref": ref}]}
    await reset(same_id, sessions, app.state.writer)
    contents = select(Event.content).join(Subject).where(Subject.external_ref == ref)
    assert (await session.scalars(contents)).all() == ["A real memory."]


async def test_reset_refuses_before_deleting_if_samples_would_not_fit(
    app: FastAPI, sessions, session: AsyncSession, small_dataset
) -> None:
    await reset(small_dataset, sessions, app.state.writer)
    before = await session.scalar(select(func.count()).select_from(Event))
    change = update(RetentionPolicy).where(RetentionPolicy.category == "preferences")
    limit = await session.scalar(
        select(RetentionPolicy.ttl_days).where(RetentionPolicy.category == "preferences")
    )
    oldest = timedelta(
        minutes=max(
            event["minutes_ago"]
            for subject in small_dataset["subjects"]
            for event in subject["events"]
        )
    )
    old = {**small_dataset["subjects"][0]["events"][0], "category": "preferences"}
    old["minutes_ago"] = max(oldest, timedelta(days=3)) // timedelta(minutes=1)
    dataset = {"subjects": [{**small_dataset["subjects"][0], "events": [old]}]}
    await session.execute(change.values(ttl_days=1))
    await session.commit()
    try:
        with pytest.raises(CannotSeedError, match="1-day limit"):
            await reset(dataset, sessions, app.state.writer)
    finally:
        await session.execute(change.values(ttl_days=limit))
        await session.commit()
    assert await session.scalar(select(func.count()).select_from(Event)) == before


async def test_reset_without_yes_changes_nothing(
    settings, session: AsyncSession, remember, monkeypatch: pytest.MonkeyPatch
) -> None:
    await remember("A memory.", source="sample_agent")
    before = await refs(session)
    monkeypatch.setattr(reset_command, "get_settings", lambda: settings)
    args = argparse.Namespace(
        yes=False, all_people=True, no_seed=True, dataset=reset_command.DEFAULT_OUTPUT
    )
    with pytest.raises(SystemExit, match="Nothing was changed. Add --yes"):
        await reset_command.run(args)
    assert await refs(session) == before

    args.yes = True
    await reset_command.run(args)
    session.expire_all()
    assert await refs(session) == set()


# --- API keys ---


async def test_keys_can_be_managed_from_the_command_line(
    settings, visitor: AsyncClient, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setattr(api_keys, "get_settings", lambda: settings)

    async def command(*arguments: str) -> str:
        await api_keys.run(api_keys.parse(list(arguments)))
        return capsys.readouterr().out

    secret = (await command("create", "night-bot", "--expires-in-days", "7")).split()[-1]
    assert is_well_formed(secret)
    prefix = secret[:14]
    headers = {"X-API-Key": secret}
    assert (await visitor.get("/api/v1/policies", headers=headers)).status_code == 200

    listed = await command("list")
    assert re.search(rf"{prefix}\s+active\s+\d{{4}}.*night-bot", listed)
    assert secret not in listed

    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{secret}\n"))
    assert "belongs to night-bot. It is active" in await command("test")
    assert "no longer works" in await command("revoke", prefix)
    assert (await visitor.get("/api/v1/policies", headers=headers)).status_code == 403
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{secret}\n"))
    with pytest.raises(SystemExit):
        await command("test")
    with pytest.raises(SystemExit, match="no API key"):
        await command("revoke", "amk_unknown")
    with pytest.raises(SystemExit, match="agent_name"):
        await command("create", "bad\nname")


# --- Setup scripts ---

SECRETS = ("POSTGRES_PASSWORD", "FINGERPRINT_KEY", "ADMIN_PASSWORD", "SESSION_SECRET")


def powershell(script: Path) -> list[str]:
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]


def read_env(folder: Path) -> dict[str, str]:
    raw = (folder / ".env").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    lines = raw.decode("utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if line and not line.startswith("#")]
    assert len({name for name, _ in pairs}) == len(pairs), "a setting appears twice"
    return dict(pairs)


@pytest.mark.parametrize(
    ("program", "script", "command"),
    [
        ("sh", "setup.sh", lambda script: ["sh", str(script)]),
        ("powershell", "setup.ps1", powershell),
    ],
)
def test_setup_creates_and_completes_the_settings(
    tmp_path: Path, program: str, script: str, command
) -> None:
    if shutil.which(program) is None:
        pytest.skip(f"{program} is not installed here")
    for name in (script, ".env.example"):
        shutil.copy(ROOT / name, tmp_path)

    def run() -> str:
        return subprocess.run(
            command(tmp_path / script), check=True, capture_output=True, text=True
        ).stdout

    printed = run()
    first = read_env(tmp_path)
    assert all(re.fullmatch(r"[0-9a-f]{20,64}", first[name]) for name in SECRETS)
    assert len({first[name] for name in SECRETS}) == len(SECRETS)
    assert is_well_formed(first["SAMPLE_AGENT_API_KEY"])
    assert first["ADMIN_USERNAME"] in printed and first["ADMIN_PASSWORD"] in printed
    assert first.keys() == read_example().keys()

    # Running it again changes nothing.
    assert "Nothing was changed" in run()
    assert read_env(tmp_path) == first

    # A file from an earlier day keeps its values and gets what is missing, even without a last
    # line break.
    (tmp_path / ".env").write_bytes(
        b"POSTGRES_PASSWORD=from-day-one\nFINGERPRINT_KEY=\nLOG_LEVEL=INFO"
    )
    run()
    completed = read_env(tmp_path)
    assert completed["POSTGRES_PASSWORD"] == "from-day-one"
    assert completed["LOG_LEVEL"] == "INFO"
    assert all(completed[name] for name in (*SECRETS, "ADMIN_USERNAME", "SAMPLE_AGENT_API_KEY"))


def read_example() -> dict[str, str]:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_the_example_settings_contain_no_secret() -> None:
    example = read_example()
    assert all(example[name] == "" for name in (*SECRETS, "SAMPLE_AGENT_API_KEY"))
