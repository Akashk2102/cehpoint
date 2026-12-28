# Changelog

## 0.1.0 - Day 1

### Added
- `POST /api/v1/events` saves a memory, its embedding and an audit entry in one transaction.
- `POST /api/v1/recall` returns memories with meaning, recency, importance and combined scores.
- `GET /health` reports the state of the database, schema version and pgvector version.
- PostgreSQL 16 and pgvector schema for all five days, with default retention rules.
- Local embeddings with all-MiniLM-L6-v2 (384 dimensions, about 90 MB, runs on the CPU).
- Reproducible sample data: 20 people, 597 events and 160 questions with known answers.
- Docker Compose setup, and a way to run without Docker.

### Known limits
- An outdated fact can rank above its newer version: this happened in 20 of 65 sample questions.
- Expired memories are hidden from recall but not yet deleted.
