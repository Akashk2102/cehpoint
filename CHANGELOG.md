# Changelog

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
