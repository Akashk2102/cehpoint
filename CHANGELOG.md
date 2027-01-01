# Changelog

## 1.0.0 - Day 5

### Added
- Hosting: the service accepts one `DATABASE_URL` and a `PORT`, and can create its tables and run its jobs in
  a single container. `render.yaml` describes a deployment on Render, and `docs/HOSTING.md` explains it.
- `TRUSTED_PROXIES`, so that sign-in, secure cookies and sign-in limits work behind an HTTPS proxy.
- README sections on configuring, troubleshooting and uninstalling.

### Changed
- `python -m scripts.serve` starts the service, and replaces the `uvicorn` command.
- When the database is down, every address answers 503 with an explanation instead of 500.
- `SAMPLE_AGENT_API_KEY` may be empty. The key is then derived from `SESSION_SECRET`.

### Known limits
- A key gives access to every person's memories. Keys do not separate agents from each other.
- A changed fact without a `fact_key` is recognised by its wording, which can be wrong in both directions.
- On the sample data, decay lowers the share of questions answered by the right memory first from 77.5% to
  76.2%. Facts that were stated once and are still true lose strength.
- Languages other than English are matched poorly.
- Erasure does not reach backups, other systems, or mentions in other people's memories.
- Signing out does not cancel a copy of the cookie made earlier.
- Rate limits are counted in memory, so only one copy of the service should run.
- The service does not encrypt connections itself. It needs an HTTPS proxy before it is used over a network.
- The Render setup was tested on a local computer with the same settings and limits, not on Render.

## 0.4.0 - Day 4

### Added
- API keys for agents, created, listed, tested and revoked in the console or on the command line. Only a
  salted hash is stored, and a key is shown once.
- Sign-in for the Admin Console, with a signed `HttpOnly` cookie.
- Rate limits on saving, recalling and signing in, with a `Retry-After` header.
- Job history, and a System health page that shows every part, recent jobs and key counts.
- A page in the console that explains how memory works and what is and is not guaranteed.
- `python -m scripts.reset --yes` removes sample and demo data and loads the samples again.
- Setup scripts for Windows, macOS and Linux that create `.env`, or complete an older one.
- The audit log records recalls, and names the agent or administrator behind every entry.
- SDK: `api_key`, and errors for a missing key, a refused key and too many requests.

### Changed
- Every endpoint except `/health` and signing in now needs an agent key or an administrator session.
- `.env` needs `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SESSION_SECRET` and `SAMPLE_AGENT_API_KEY`. The setup
  script adds them. The service does not start without them.
- The service now needs the database to be reachable when it starts.
- Log lines name the address pattern instead of the exact address, and leave out the text of errors.
- Error answers no longer repeat an unknown category or field name.
- Requests over 100,000 bytes are refused.

### Known limits
- A key gives access to every person's memories. Keys do not separate agents from each other.
- Signing out does not cancel a copy of the cookie made earlier.
- Rate limits start again when the service restarts.
- Connections are not encrypted, so the service is reachable from your own computer only.

## 0.3.0 - Day 3

### Added
- Right to erasure: one request deletes a person's events, embeddings, summaries and source links in a
  single transaction and issues a Deletion Certificate with exact counts and a SHA-256 hash.
- Endpoints to list erasures, people, stored memories and the audit log.
- Python SDK with a normal and an `asyncio` client.
- Sample support agent built on the SDK, in the Admin Console and the terminal. It needs no language
  model, and can use a local Ollama model to word its answers.
- Admin Console at `/`: people and memories, recall debugger, erasure and certificates, retention and
  jobs, audit log, and agent chat.
- Readable evaluation report by number of sessions, in `eval/day2_comparison.md`.

### Changed
- `.env` needs a new line, `FINGERPRINT_KEY`, with at least 32 random characters. The service does not
  start without it.
- `/` now opens the Admin Console.

### Fixed
- Saving a memory at the exact moment its person is deleted no longer fails.

### Known limits
- There is no login yet, so the service must stay on your own computer.
- Erasure does not reach backups, other systems, or mentions in other people's memories.

## 0.2.0 - Day 2

### Added
- Newer facts replace older ones, by `fact_key` or by a guess from the wording. Old facts are kept,
  marked and always ranked below the current one.
- Decay job that weakens old, unimportant memories, and a `strength` part in every score.
- Consolidation job that merges related memories into summaries linked to every source event.
- Expiry job that deletes memories past their limit and records each deletion.
- Scheduler, command line and API endpoints for the three jobs.
- Endpoints to list, inspect and change retention rules.
- Optional summaries by a local Ollama model.
- Four-stage comparison of recall quality, saved in `eval/day2_comparison.json`.

### Changed
- There are now four score weights: 0.55, 0.20, 0.15 and 0.10. A `.env` from Day 1 needs the four
  `WEIGHT_` lines from `.env.example`.
- Recall results can be events or summaries. `event_id` is empty for a summary, and
  `source_event_ids` is always filled in.
- Facts saved before this version are not checked against each other. Only newly saved events can
  replace them.

### Known limits
- Without a `fact_key`, some updates are missed and some different facts are wrongly linked.
- Decay slightly lowers accuracy for facts that were stated once, long ago.

## 0.1.0 - Day 1

### Added
- `POST /api/v1/events` saves a memory, its embedding and an audit entry in one transaction.
- `POST /api/v1/recall` returns memories with meaning, recency, importance and combined scores.
- `GET /health` reports the state of the database, schema version and pgvector version.
- PostgreSQL 16 and pgvector schema for all five days, with default retention rules.
- Local embeddings with all-MiniLM-L6-v2 (384 dimensions, about 90 MB, runs on the CPU).
- Reproducible sample data: 20 people, 597 events and 160 questions with known answers.
- Baseline evaluation command that records accuracy, changed-fact win rate and recall latency.
- Optional `weights` on a recall request, checked to be valid and add up to 1.
- Ready-to-run examples in the interactive API documentation.
- Architecture document with diagrams and the scoring equation.
- Docker Compose setup, and a way to run without Docker.

### Known limits
- An outdated fact can rank above its newer version: this happened in 20 of 65 sample questions.
- Expired memories are hidden from recall but not yet deleted.
