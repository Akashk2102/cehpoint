# Agent Memory SDK

A typed Python client for the Agent Memory Service, for normal and `asyncio` code. Needs Python 3.11.

From the project folder:

```
pip install ./sdk
```

```python
from agent_memory import MemoryClient, NotFoundError

with MemoryClient("http://127.0.0.1:8000") as memory:
    memory.remember(
        "client-501",
        "Please speak to me in Hindi from now on.",
        category="preferences",
        fact_key="preferred_language",
        importance=0.7,
    )

    for item in memory.recall("client-501", "Which language do they prefer?").results:
        print(item.content, item.scores.combined_score, item.superseded)

    erasure = memory.erase_subject("client-501", requested_by="privacy desk")
    print(erasure.certificate.events_deleted, erasure.certificate.verify())

    try:
        memory.recall("client-501", "Which language do they prefer?")
    except NotFoundError:
        print("Nothing is stored about this person any more.")
```

`AsyncMemoryClient` has the same methods, used with `async with` and `await`.

| Method | What it does |
| --- | --- |
| `health()` | State of the service. Returns `status="unavailable"` when its database is down. |
| `remember(subject_ref, content, category=...)` | Saves one memory. |
| `recall(subject_ref, query, ...)` | Finds memories with their score parts. Accepts `weights=ScoreWeights(...)`. |
| `default_weights()` | The score weights used when a recall sends none. |
| `list_policies()`, `get_policy(category)` | Reads the retention rules. |
| `update_policy(category, ttl_days=..., ...)` | Changes only the settings you pass. |
| `erase_subject(subject_ref, requested_by=...)` | Permanently deletes a person. Cannot be undone. |
| `list_erasures(subject_ref=None)`, `get_erasure(id)` | Reads past erasures and certificates. |

**Errors.** All inherit from `MemoryApiError`, which has `status_code` and `detail`:
`NotFoundError` (404), `InvalidRequestError` (422) and `ServiceUnavailableError` (no answer, or 503).
Requests are not repeated automatically, because repeating a `remember` could save it twice.
