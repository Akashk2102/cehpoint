import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event


async def find(client: AsyncClient, search: str) -> dict:
    return (await client.get("/api/v1/subjects", params={"search": search})).json()


async def test_people_are_listed_with_their_counts(client, remember, subject_ref) -> None:
    await remember("My plan is A.", fact_key="plan", subject_name="Asha 100% Kumar")
    await remember("My plan is B.", fact_key="plan")
    page = await find(client, subject_ref.upper())
    assert page["total"] == 1
    [person] = page["items"]
    assert person["subject_ref"] == subject_ref
    assert (person["active_events"], person["superseded_events"], person["summaries"]) == (1, 1, 0)
    assert person["last_event_at"] is not None


async def test_search_treats_wildcards_as_text(client, remember, subject_ref) -> None:
    name = f"50%_{subject_ref}"
    await remember("Hello", subject_name=name)
    assert (await find(client, name))["total"] == 1
    assert (await find(client, f"5%{subject_ref}"))["total"] == 0


async def test_people_are_paged(client, remember) -> None:
    await remember("Hello")
    first = (await client.get("/api/v1/subjects", params={"limit": 1})).json()
    assert len(first["items"]) == 1
    beyond = (await client.get("/api/v1/subjects", params={"offset": first["total"]})).json()
    assert (beyond["total"], beyond["items"]) == (first["total"], [])


async def test_memories_show_what_replaced_what(client, remember) -> None:
    old = (await remember("My plan is A.", fact_key="plan")).json()
    new = (await remember("My plan is B.", fact_key="plan")).json()
    path = f"/api/v1/subjects/{old['subject_id']}/memories"

    everything = (await client.get(path)).json()
    assert everything["total_events"] == 2
    by_id = {event["id"]: event for event in everything["events"]}
    assert by_id[old["event_id"]]["superseded_by_event_id"] == new["event_id"]
    assert by_id[old["event_id"]]["superseded_reason"] == "fact_key"
    assert not by_id[new["event_id"]]["superseded"]

    for status, expected in (("active", new), ("superseded", old)):
        page = (await client.get(path, params={"status": status})).json()
        assert [event["id"] for event in page["events"]] == [expected["event_id"]]
        assert page["total_events"] == 1


async def test_summaries_and_events_link_to_each_other(client, remember) -> None:
    old = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    saved = [
        (await remember(line, category="conversation", occurred_at=old)).json()
        for line in ("The weather is terrible today.", "The weather is terrible again today.")
    ]
    await client.post("/api/v1/jobs/consolidation")
    path = f"/api/v1/subjects/{saved[0]['subject_id']}/memories"
    memories = (await client.get(path)).json()
    [summary] = memories["summaries"]
    assert set(summary["source_event_ids"]) == {event["event_id"] for event in saved}
    assert all(event["summary_ids"] == [summary["id"]] for event in memories["events"])


async def test_expired_events_are_still_shown_to_operators(
    client, remember, session: AsyncSession
) -> None:
    saved = (await remember("Old fact")).json()
    await session.execute(
        update(Event)
        .where(Event.id == uuid.UUID(saved["event_id"]))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await session.commit()
    path = f"/api/v1/subjects/{saved['subject_id']}/memories"
    [event] = (await client.get(path)).json()["events"]
    assert event["expired"] is True


async def test_unknown_person_is_404(client: AsyncClient) -> None:
    response = await client.get(f"/api/v1/subjects/{uuid.uuid4()}/memories")
    assert response.status_code == 404


async def test_audit_entries_can_be_filtered(client, remember) -> None:
    old = (await remember("My plan is A.", fact_key="plan")).json()
    await remember("My plan is B.", fact_key="plan")
    subject = {"subject_id": old["subject_id"]}

    async def actions(**filters) -> list[str]:
        page = (await client.get("/api/v1/audit-logs", params={**subject, **filters})).json()
        return [entry["action"] for entry in page["items"]]

    assert await actions() == ["event.superseded", "event.created", "event.created"]
    assert await actions(trigger_type="manual") == ["event.created", "event.created"]
    assert await actions(trigger_type="automatic") == ["event.superseded"]
    assert await actions(trigger_type="erasure") == []
    assert await actions(action="event.superseded") == ["event.superseded"]


async def test_audit_pages_do_not_overlap_or_skip(client, remember) -> None:
    for number in range(5):
        saved = (await remember(f"Fact {number}", category="conversation")).json()
    seen, before = [], None
    while True:
        params = {"subject_id": saved["subject_id"], "limit": 2}
        if before:
            params["before_id"] = before
        page = (await client.get("/api/v1/audit-logs", params=params)).json()
        seen += [entry["id"] for entry in page["items"]]
        before = page["next_before_id"]
        if before is None:
            break
    assert len(seen) == len(set(seen)) == 5
    assert seen == sorted(seen, reverse=True)


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/subjects?limit=0",
        "/api/v1/subjects?limit=501",
        "/api/v1/subjects?offset=-1",
        "/api/v1/subjects?search=%00",
        "/api/v1/subjects/not-an-id/memories",
        "/api/v1/audit-logs?trigger_type=unknown",
        "/api/v1/audit-logs?before_id=0",
        "/api/v1/audit-logs?before_id=99999999999999999999",
        "/api/v1/erasure?limit=0",
        "/api/v1/erasure/not-an-id",
    ],
)
async def test_bad_input_is_refused(client: AsyncClient, path: str) -> None:
    assert (await client.get(path)).status_code == 422
