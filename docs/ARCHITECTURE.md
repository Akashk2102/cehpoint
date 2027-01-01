# Architecture

This describes version 1.0.0.

## How a memory is saved and recalled

```mermaid
flowchart TB
    agent["AI agent, using the Python SDK"]
    console["Admin Console in the browser"]

    subgraph service["API service"]
        access["Check the key or session<br/>and the rate limit"]
        checks["Check the input"]
        embedder["Embedder<br/>all-MiniLM-L6-v2, on the CPU"]
        writer["Memory writer<br/>links replaced facts"]
        search["Recall: find candidates"]
        ranking["Recall: score and rank"]
        jobs["Jobs: expiry, decay, consolidation"]
        erasure["Erasure<br/>issues the certificate"]
        browsing["Browsing: people, memories, audit log"]
        sample["Sample support agent"]
    end

    scheduler["Scheduler, command line<br/>or POST /api/v1/jobs"]

    db[("PostgreSQL 16<br/>+ pgvector")]

    agent -->|"X-API-Key"| access
    console -->|"session cookie"| access
    access -->|"save, recall"| checks
    checks -->|"text"| embedder
    embedder -->|"memory + vector"| writer
    writer -->|"one transaction"| db
    embedder -->|"question vector"| search
    search <-->|"closest memories of this person"| db
    search --> ranking
    ranking -->|"memories + score parts"| agent
    scheduler --> jobs
    jobs <--> db
    access --> erasure & browsing & sample
    sample -->|"SDK, its own key"| access
    erasure -->|"one transaction"| db
    browsing --> db
```

**Saving** (`app/services/memory_writer.py`)

1. The caller and the input are checked. Bad input gets a 422 response that does not repeat the submitted text.
2. The text is embedded before a database connection is taken, because it is the slow step.
3. One transaction saves the person (if new), the event, its embedding and an audit entry. Either all
   of them are saved or none.
4. If the event is a newer version of a stored fact, the old one is marked as replaced.
5. The expiry date is set from the category's retention rule, counted from when the event happened.

**Recalling** (`app/services/recall.py`)

1. The question is embedded with the same model.
2. pgvector returns this person's closest unexpired events and summaries by cosine distance: 50 of them, or five
   times the requested limit if that is more.
3. If a replaced fact matched, its current version is added, even if it was not close enough itself.
4. Each one is scored and ranked. A replaced fact is always placed below its replacement.
5. A summary and its own source events are not returned together. If the summary ranks first, its
   sources are dropped. If a source ranks first, the summary is dropped.
6. An audit entry records who asked about whom and how many memories were returned, not the question.

## Access

Each endpoint declares who may use it (`app/api/security.py`): any valid key or session, or only the
administrator.

- **Agent keys** look like `amk_<10 characters>_<48 characters>`. The first part finds the row in
  `agent_api_keys`. The whole key is then hashed with the row's own salt (HMAC-SHA256) and compared in
  constant time. The secret is 192 random bits, so a slow password hash is not needed. An unknown key
  gets 401. A known key that is revoked or expired gets 403.
- **Administrator.** The username and password from `.env` are always both compared, in constant time.
  The session is a cookie with the name and expiry, signed with HMAC-SHA256. The signing key comes from
  `SESSION_SECRET` and the password, so changing either ends all sessions. The cookie is `HttpOnly` and
  `SameSite=Lax`, and `Secure` over HTTPS. Requests that change something are refused if their `Origin` is
  another site, because browsers count other ports of the same computer as the same site.
- **Console files.** Only the sign-in page and the files it needs are served without a session.
- **Rate limits** (`app/core/rate_limit.py`) give each caller a bucket that refills evenly. Writes, recalls,
  sign-in attempts and refused keys are counted separately. Guessing keys from an address never
  blocks a working key from the same address.

## The scoring equation

```
combined   = w_meaning × meaning + w_recency × recency
           + w_importance × importance + w_strength × strength

meaning    = clamp(1 − cosine_distance(question, memory), 0, 1)
recency    = 0.5 ^ (age_days / half_life_days)
importance = the value from 0 to 1 given when the memory was saved
strength   = 1 at first, then set by the decay job
```

- The default weights are 0.55, 0.20, 0.15 and 0.10. Set them in `.env`, or send `weights` with a recall
  request to change them for that request only.
- Each weight must be between 0 and 1, and the four must add up to 1. The combined score is
  therefore also between 0 and 1. Invalid weights in a request return 422. Invalid weights in `.env`
  stop the service from starting.
- `half_life_days` belongs to the memory's category.
- A current fact uses the best meaning score among itself and the versions it replaced. "I prefer to
  speak in English" matches a question about language better than "speak to me in Hindi instead", and
  that match shows the question is about this fact. `matched_through_event_id` says when this happened.

**Worked example.** A preference (half-life 120 days) was saved 86 days ago with importance 0.70. Its
meaning score is 0.561, and the decay job has set its strength to 0.765:

```
recency  = 0.5 ^ (86 / 120)                                           = 0.608
combined = 0.55 × 0.561 + 0.20 × 0.608 + 0.15 × 0.70 + 0.10 × 0.765   = 0.612
```

The formula is in `app/services/scoring.py`.

## Recognising a newer version of a fact

This happens when an event is saved, in categories whose `replace_outdated` flag is on
(`app/services/replacement.py`).

1. **With a `fact_key`:** the newest event with the same person, category and key is current.
2. **Without one:** the most similar current fact of that person and category is compared. It counts as
   an older version if the similarity is at least 0.80, or at least 0.50 and the newer text contains a
   word such as "now", "changed" or "instead".

The second rule is a guess. It never touches facts that have a key, it replaces at most one fact, and
the result records that it was a guess. What happened last wins, so adding an old fact late does not
replace a newer one.

## The jobs

Only one job runs at a time, across all processes. Each run has a row in `job_runs` from the moment it
starts, with its result, duration and counts, and adds a line to `audit_logs`. If a run was cut off, for
example by a restart, the next one marks it as interrupted.

**Expiry** deletes events past `expires_at` where the category's `auto_delete` is on. A summary
contains text from its sources, so a summary with an expired source is deleted as a whole. Its other
sources become ordinary memories again, and the next consolidation can summarise them afresh.

**Decay** sets strength from age, so running it twice or missing a day gives the same result:

```
strength = 1                                                                 importance ≥ 0.8
strength = max(0.05, 0.5 ^ (max(age_days − 7, 0) / (half_life_days × (1 + importance))))   otherwise
```

**Consolidation** looks at events that are at least 14 days old, below importance 0.8 and not
replaced, in categories whose `auto_consolidate` flag is on. Per person and category, each event joins
the most similar cluster (similarity 0.60 or more) or starts a new one. Clusters of two or more get a
summary, an embedding and one link per source. Later events can join an existing summary, which is
then rewritten. A summary takes the highest importance and the earliest expiry of its sources.

## Erasing a person

`POST /api/v1/erasure` does all of this in one transaction (`app/services/erasure.py`):

1. Lock the person's row. Saving, expiry and consolidation use the same lock, so they wait.
2. Follow `summary_source_links` from the person's events to every summary made from them.
3. Delete the embeddings of both, then the links, the summaries, the events and the person, counting
   each.
4. Check that no row in those tables belongs to the person any more. If one does, everything is rolled
   back.
5. Save the completed request, the certificate, and an audit entry with counts and no person id.

Foreign keys would remove most of this by themselves. The steps are explicit so that the counts are
exact, and the keys remain as a second barrier. If a job locks the same rows in another order,
PostgreSQL cancels one of the two. The erasure is then tried again, up to three times. Any other error
is recorded as a failed request, and nothing is deleted.

**What the records keep.** `subject_fingerprint` is HMAC-SHA256 of the client id with `FINGERPRINT_KEY`.
A plain hash could be reversed by trying likely ids. `content_hash` covers the certificate's own
fields and never the deleted text, for the same reason. The reason comes from a fixed list, and
`requested_by` is refused if it contains the person's name or id. Older audit entries keep the
person's random internal id, which no longer leads to anything in this database.

## SDK, sample agent and console

- **SDK** (`sdk/`): each request is described once in `_calls.py` and sent by both the normal and the
  `asyncio` client. It does not import anything from the service.
- **Sample agent** (`sample_agent/`): for each message it finds facts with rules, saves them with a
  `fact_key`, recalls, and answers from the newest matching memory. It keeps no state of its own. In
  the console it calls this service's own endpoints through the SDK, without going over the network.
- **Admin Console** (`app/console/static/`): plain JavaScript modules that call the same endpoints.
  Memory text is only ever added to the page as text, and a content security policy blocks scripts
  from anywhere else.

## Tables

```mermaid
erDiagram
    subjects ||--o{ events : "has"
    subjects ||--o{ memory_summaries : "has"
    subjects |o--o{ erasure_requests : "asks for"
    events |o--o{ events : "replaces"
    retention_policies ||--o{ events : "sets limits for"
    retention_policies ||--o{ memory_summaries : "sets limits for"
    events ||--o| embeddings : "has"
    memory_summaries ||--o| embeddings : "has"
    events ||--o{ summary_source_links : "is a source in"
    memory_summaries ||--|{ summary_source_links : "was made from"
    erasure_requests ||--o| deletion_certificates : "is proven by"

    subjects {
        uuid id PK
        text external_ref UK
        text display_name
    }
    events {
        uuid id PK
        uuid subject_id FK
        text category FK
        text fact_key
        text session_id
        text content
        jsonb metadata
        text source
        float importance
        float strength
        bool is_consolidated
        timestamptz occurred_at
        timestamptz expires_at
        uuid superseded_by_id FK
        timestamptz superseded_at
        text superseded_reason
    }
    embeddings {
        uuid id PK
        uuid subject_id FK
        uuid event_id FK
        uuid summary_id FK
        text model_name
        vector vector "384 numbers, HNSW index"
    }
    memory_summaries {
        uuid id PK
        uuid subject_id FK
        text category FK
        text summary_text
        text summarizer
        float importance
        float strength
        timestamptz occurred_at
        timestamptz expires_at
    }
    summary_source_links {
        uuid summary_id PK
        uuid event_id PK
        uuid subject_id FK
    }
    retention_policies {
        text category PK
        text description
        int ttl_days
        float half_life_days
        bool auto_delete
        bool auto_consolidate
        bool replace_outdated
    }
    erasure_requests {
        uuid id PK
        uuid subject_id FK
        text subject_fingerprint
        text requested_by
        text status
    }
    deletion_certificates {
        uuid id PK
        uuid erasure_request_id FK
        text subject_fingerprint
        int events_deleted
        int embeddings_deleted
        int summaries_deleted
        text content_hash
    }
    agent_api_keys {
        uuid id PK
        text agent_name
        text key_prefix UK
        text key_salt
        text key_hash
        text status
        timestamptz last_used_at
        timestamptz expires_at
        timestamptz revoked_at
    }
    job_runs {
        uuid id PK
        text job_name
        text trigger_type
        text actor
        text status
        timestamptz started_at
        timestamptz finished_at
        float duration_ms
        jsonb counts
        text error
    }
    audit_logs {
        bigint id PK
        text action
        text trigger_type
        text actor
        uuid subject_id "not a foreign key"
        jsonb details
    }
```

Timestamps such as `created_at` are left out of the diagram.

## Rules the database enforces

| Rule | How |
| --- | --- |
| Deleting a person deletes their events, summaries, links and embeddings | Cascading foreign keys |
| An event cannot be deleted while a summary made from it exists | A foreign key checked at commit |
| A summary or embedding cannot mix two people's data | Foreign keys on item and person together |
| An event can only be replaced by an event of the same person | Foreign key on event and person together |
| An embedding belongs to exactly one event or one summary | Check constraint |
| Audit entries cannot be updated, deleted or truncated | Trigger |
| A person's erasure record survives them | `erasure_requests.subject_id` is set to empty |
| The audit trail survives the erasure of a person | `audit_logs.subject_id` is not a foreign key |

The audit trigger stops normal commands. It cannot stop a database administrator who removes it.

## Choices worth knowing

- **One container or several.** Docker Compose runs the migration, the service and the scheduler
  separately. `scripts/serve.py` can also do all three in one container, for platforms that run only one.
- **Proxy headers are off by default.** Anybody can send `X-Forwarded-For`. It is only read when
  `TRUSTED_PROXIES` says how many proxies there are, and counted from the end, where they add to it.
- **Search by meaning first, then re-rank.** A very fresh or important memory outside the closest 50
  is not considered. In return, recall stays fast for people with many memories.
- **Filtered vector search.** An HNSW index can stop before it finds enough memories of one person
  when the nearest vectors belong to others. Recall turns on pgvector's iterative scan so that the
  search continues.
- **Long text.** Up to 2,000 characters are stored and returned in full, but the model reads only
  the first 256 tokens, or roughly 200 words. Anything later does not affect matching. Save long
  documents as several events.
- **No memory content in logs.** Request logs hold the address pattern, never the address itself,
  because someone could put a name in it. Errors are logged by type and place, without their message,
  because that can repeat stored data. Libraries log warnings only, whatever `LOG_LEVEL` says. Audit
  entries hold ids, names of agents, categories and counts.
- **Reset is not erasure.** `scripts/reset.py` deletes sample and demo people through the same foreign
  keys, but issues no certificate. A person counts as a sample only if they have a sample id and sample
  events, or if the sample agent wrote everything about them.
