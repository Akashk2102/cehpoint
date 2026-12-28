# Architecture

This describes what exists on Day 1. Tables that later days will fill are marked as such.

## How a memory is saved and recalled

```mermaid
flowchart TB
    agent["AI agent"]

    subgraph service["API service"]
        checks["Check the input"]
        embedder["Embedder<br/>all-MiniLM-L6-v2, on the CPU"]
        writer["Memory writer"]
        search["Recall: find candidates"]
        ranking["Recall: score and rank"]
    end

    db[("PostgreSQL 16<br/>+ pgvector")]

    agent -->|"POST /api/v1/events"| checks
    agent -->|"POST /api/v1/recall"| checks
    checks -->|"text"| embedder
    embedder -->|"memory + vector"| writer
    writer -->|"one transaction"| db
    embedder -->|"question vector"| search
    search <-->|"closest memories of this person"| db
    search --> ranking
    ranking -->|"memories + score parts"| agent
```

**Saving** (`app/services/memory_writer.py`)

1. The input is checked. Bad input gets a 422 response that does not repeat the submitted text.
2. The text is embedded before a database connection is taken, because it is the slow step.
3. One transaction saves the person (if new), the event, its embedding and an audit entry. Either all
   of them are saved or none.
4. The expiry date is set from the category's retention rule, counted from when the event happened.

**Recalling** (`app/services/recall.py`)

1. The question is embedded with the same model.
2. pgvector returns this person's closest unexpired memories by cosine distance: 50 of them, or five
   times the requested limit if that is more.
3. Each one is scored, and the best are returned with every score part.

## The scoring equation

```
combined   = w_meaning × meaning + w_recency × recency + w_importance × importance

meaning    = clamp(1 − cosine_distance(question, memory), 0, 1)
recency    = 0.5 ^ (age_days / half_life_days)
importance = the value from 0 to 1 given when the memory was saved
```

- The default weights are 0.60, 0.25 and 0.15. Set them in `.env`, or send `weights` with a recall
  request to change them for that request only.
- Each weight must be between 0 and 1, and the three must add up to 1. The combined score is
  therefore also between 0 and 1. Invalid weights in a request return 422. Invalid weights in `.env`
  stop the service from starting.
- `half_life_days` belongs to the memory's category.

**Worked example.** A phone number (`contact_details`, half-life 180 days) was saved 46 days ago with
importance 0.80, and its meaning score is 0.589:

```
recency  = 0.5 ^ (46 / 180)                            = 0.838
combined = 0.60 × 0.589 + 0.25 × 0.838 + 0.15 × 0.80   = 0.683
```

The formula is in `app/services/scoring.py`.

## Tables

```mermaid
erDiagram
    subjects ||--o{ events : "has"
    subjects ||--o{ memory_summaries : "has"
    subjects |o--o{ erasure_requests : "asks for"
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
        text session_id
        text content
        jsonb metadata
        text source
        float importance
        float strength
        bool is_consolidated
        timestamptz occurred_at
        timestamptz expires_at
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
        float importance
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
    audit_logs {
        bigint id PK
        text action
        text trigger_type
        text actor
        uuid subject_id "not a foreign key"
        jsonb details
    }
```

Timestamps such as `created_at` are left out of the diagram. On Day 1 the service writes to
`subjects`, `events`, `embeddings` and `audit_logs`, and reads `retention_policies`. The other tables
exist but stay empty until their features are built.

## Rules the database enforces

| Rule | How |
| --- | --- |
| Deleting a person deletes their events, summaries, links and embeddings | Cascading foreign keys |
| An event cannot be deleted while a summary made from it exists | A foreign key checked at commit |
| A summary or embedding cannot mix two people's data | Foreign keys on item and person together |
| An embedding belongs to exactly one event or one summary | Check constraint |
| Audit entries cannot be updated, deleted or truncated | Trigger |
| The audit trail survives the erasure of a person | `audit_logs.subject_id` is not a foreign key |

The audit trigger stops normal commands. It cannot stop a database administrator who removes it.

## Choices worth knowing

- **Search by meaning first, then re-rank.** A very fresh or important memory outside the closest 50
  is not considered. In return, recall stays fast for people with many memories.
- **Filtered vector search.** An HNSW index can stop before it finds enough memories of one person
  when the nearest vectors belong to others. Recall turns on pgvector's iterative scan so that the
  search continues.
- **Long text.** Up to 2,000 characters are stored and returned in full, but the model reads only
  the first 256 tokens, or roughly 200 words. Anything later does not affect matching. Save long
  documents as several events.
- **No memory content in logs.** Request logs hold the method, path, status and duration. Audit
  entries hold ids and categories.
