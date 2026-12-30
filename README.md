# Agent Memory Service

A memory for AI agents. It saves facts about a person, finds the relevant ones later, shows why each
one was chosen, and can forget a person completely. Everything runs on your own computer: no API keys and no paid services.

**Status: Day 3 of 5.** Everything described here works. There are no API keys or admin login
yet, so keep it on your own computer. See [What works today](#what-works-today).

## Run it with Docker

You need [Docker Desktop](https://docs.docker.com/get-started/get-docker/) (or Docker Engine with
Compose v2), an internet connection for the first build, and about 3 GB of free disk space.

**1. Open a terminal in this folder.**

**2. Create your settings file with a random database password and fingerprint key.**

Windows PowerShell:

```powershell
(Get-Content .env.example) -replace '^POSTGRES_PASSWORD=.*', "POSTGRES_PASSWORD=$([guid]::NewGuid().ToString('N'))" -replace '^FINGERPRINT_KEY=.*', "FINGERPRINT_KEY=$([guid]::NewGuid().ToString('N'))$([guid]::NewGuid().ToString('N'))" | Set-Content .env -Encoding ascii
```

macOS or Linux:

```bash
sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" -e "s/^FINGERPRINT_KEY=.*/FINGERPRINT_KEY=$(openssl rand -hex 32)/" .env.example > .env
```

**3. Build and start.** This also creates the database tables. The first build took two to three minutes
in our tests; a slower connection will need longer.

```
docker compose up --build --detach --wait api scheduler
```

**4. Load the sample data:** 20 invented people and 597 events.

```
docker compose run --rm api python -m scripts.seed
```

**5. Open the Admin Console** at <http://localhost:8000>. A quick tour:

1. **Sample agent chat:** click the example messages from top to bottom. The customer switches from
   English to Hindi and changes phone number. The right side shows what was saved and recalled.
2. **People and memories:** open `demo-client` to see the old facts marked as replaced.
3. **Recall debugger:** enter `client-020`, move the weight sliders and compare the scores.
4. **Erasure and certificates:** erase `demo-client`. You get a Deletion Certificate, and the page
   checks that recall finds nothing.

To watch the same agent in the terminal instead, run
`docker compose exec api python -m sample_agent --demo`.

**6. Run the tests.** They use their own temporary database and leave your data alone.

```
docker compose run --rm tests
```

**7. Compare recall with and without decay and consolidation (optional, about one minute).** This asks
160 questions with known answers at four stages, prints the results and saves them to
`eval/day2_comparison.json`, with a readable report in `eval/day2_comparison.md`. It uses its own temporary database too.

```
docker compose run --rm evaluate
```

To stop, run `docker compose down`. Adding `--volumes` also deletes the stored data.

### If something goes wrong

| What you see | What to do |
| --- | --- |
| `Set POSTGRES_PASSWORD in .env` | Do step 2. |
| `Set FINGERPRINT_KEY in .env` | Your `.env` is from Day 1 or 2. Add a line `FINGERPRINT_KEY=` followed by at least 32 random letters and digits. Do not repeat step 2: it would replace your database password. |
| `port is already allocated` or `ports are not available` | Change `API_PORT` in `.env`, for example to 8001, and repeat step 3. Use the new number in the web address too. |
| `the weights must add up to 1` | Your `.env` is from Day 1. Copy the four `WEIGHT_` lines from `.env.example`. |
| `password authentication failed` | `.env` changed after the database was created. Run `docker compose down --volumes` (this deletes the stored data), then repeat from step 3. |
| Anything else | Run `docker compose logs migrate api scheduler db`. |

## Run it without Docker

You need Python 3.11. PostgreSQL 16 and pgvector are installed as a Python package. This route has
been tested on Windows only. Do step 2 above first, then:

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-local.txt
.venv\Scripts\python -m scripts.local_db start
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m scripts.seed
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn --factory app.main:create_app --port 8000
```

On macOS or Linux, use `python3.11 -m venv .venv` and `.venv/bin/python` instead. Measure recall
quality with `python -m scripts.evaluate_comparison`, and stop the database with
`python -m scripts.local_db stop`.

## The API

Interactive documentation with ready-made examples is at `/docs` while the service is running.

| Endpoint | What it does |
| --- | --- |
| `POST /api/v1/events` | Saves one memory with its embedding. Creates the person if they are new. |
| `POST /api/v1/recall` | Finds a person's most relevant memories and explains each score. |
| `POST /api/v1/erasure` | Permanently deletes a person and returns a Deletion Certificate. |
| `GET /api/v1/erasure` | Lists past erasures. Add `/{id}` for one, or `?subject_ref=` to match a person. |
| `GET /api/v1/subjects` | Lists people. Accepts `search`, `limit` and `offset`. |
| `GET /api/v1/subjects/{id}/memories` | Shows a person's events and summaries, with their links. |
| `GET /api/v1/audit-logs` | Shows the audit trail. Filter by `trigger_type`, `action` or `subject_id`. |
| `GET /api/v1/recall/default-weights` | Shows the default score weights. |
| `POST /api/v1/agent/chat` | Sends a message to the sample agent. |
| `GET /api/v1/policies` | Lists the retention rules. Add `/{category}` for one category. |
| `PATCH /api/v1/policies/{category}` | Changes a category's rules, for example `{"ttl_days": 90}`. |
| `POST /api/v1/jobs/{job}` | Runs `expiry`, `decay` or `consolidation` now. |
| `GET /health` | Returns 200 when the database is reachable, 503 when it is not. |

To save a memory, send:

```json
{
  "subject_ref": "client-501",
  "category": "preferences",
  "content": "I prefer to speak in Hindi.",
  "importance": 0.7,
  "fact_key": "preferred_language"
}
```

Each recalled memory comes with its score parts, all between 0 and 1:

```json
{"meaning": 0.56, "recency": 0.61, "importance": 0.70, "strength": 0.76, "combined_score": 0.61}
```

It also lists its `source_event_ids`, and says whether a newer fact has replaced it.

## How memory works

**Score.** `combined = 0.55 × meaning + 0.20 × recency + 0.15 × importance + 0.10 × strength`. Change
the weights in `.env`, or for one request by sending `weights`. They must add up to 1.

- **Meaning:** how close the memory is to the question, using cosine similarity.
- **Recency:** 1 when new, halving once per half-life of its category.
- **Importance:** the value given when the memory was saved.
- **Strength:** 1 at first, lowered by the decay job.

The 50 closest memories by meaning are considered first (more if you ask for more than 10 results),
then ranked by the combined score. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has diagrams, the
exact formulas and a worked example.

**Newer facts replace older ones.** The old fact is kept, marked as replaced, and always listed below
the new one. Send `"include_superseded": false` to leave old facts out.

- **With a `fact_key`** such as `preferred_language`, the newest event with that key is the current
  one. Use this whenever you can.
- **Without one**, the service guesses from the wording. The guess can be wrong, so each replaced
  memory says whether it was `fact_key` or `similar_text`.

**Three jobs** run when the scheduler starts, then every 24 hours (`JOB_INTERVAL_HOURS`):

1. **Expiry** permanently deletes memories past their limit, with their embeddings and any summary
   made from them.
2. **Decay** weakens memories older than 7 days. Those with importance 0.8 or more keep full strength.
3. **Consolidation** merges related memories older than 14 days into summaries. The original events
   are kept and linked.

To run them now, use `docker compose run --rm api python -m scripts.run_jobs all`. Every deletion,
replacement, summary and rule change is recorded in the audit log.

**Retention.** Each category has its own limits, counted from when the event happened. A changed limit
also applies to memories already stored.

| Category | Kept for | Half-life | Newer facts replace older | Consolidated |
| --- | --- | --- | --- | --- |
| `contact_details` | 365 days | 180 days | Yes | No |
| `case_facts` | 1,095 days | 90 days | Yes | No |
| `preferences` | 730 days | 120 days | Yes | No |
| `conversation` | 180 days | 14 days | No | Yes |

**Summaries** reuse the original sentences without repeats, so they cannot invent anything. To have a
local model write them instead, set `SUMMARIZER=ollama` and `OLLAMA_MODEL` in `.env`. This needs
[Ollama](https://ollama.com) with that model already installed. If it does not answer, the original
sentences are used.

## Erasing a person

Erasure deletes all of a person's events, embeddings, summaries and source links, and the person's own
record, in one transaction. If any step fails, nothing is deleted and the failed attempt is recorded.
Other people's data is not touched.

The **Deletion Certificate** holds the exact counts, the time, and two hashes:

- **`subject_fingerprint`** is a hash of the client id made with your `FINGERPRINT_KEY`. It does not
  reveal who was erased, but if you know a client id you can check whether it matches. Keep the key: if
  it changes, older certificates can no longer be matched.
- **`content_hash`** is a SHA-256 of the certificate itself, not of the deleted text. Anyone can
  recalculate it: remove `content_hash` and `hash_matches` from the JSON, sort the keys, drop the
  spaces and hash the result. The SDK does this with `certificate.verify()`. It reveals accidental or
  careless changes. To rule out a forgery, compare the certificate with the one the service returns.

The audit log keeps an entry with the counts but nothing that names the person.

## Python SDK and sample agent

```python
from agent_memory import MemoryClient

with MemoryClient("http://127.0.0.1:8000") as memory:
    memory.remember(
        "client-501",
        "Please speak to me in Hindi.",
        category="preferences",
        fact_key="preferred_language",
    )
    for item in memory.recall("client-501", "Which language do they prefer?").results:
        print(item.content, item.scores.combined_score)
```

Install it with `pip install ./sdk`. [sdk/README.md](sdk/README.md) lists every method, including the
`asyncio` client.

The **sample agent** in `sample_agent/` uses only this SDK. It recognises nine kinds of fact with plain
rules: language, phone, email, city, quote, best time to call, case reference, case status and
service. It then answers from what is recalled, using the newest version. It needs no language model.
To have a local model word the answers, set `AGENT_REPLIES=ollama` and `OLLAMA_MODEL` in `.env`. Small
models can get details wrong, so the memories used are always shown beside the answer.

## What works today

| Part | State |
| --- | --- |
| Save, recall with score parts, health check, request logs | Working |
| Newer facts replacing older ones | Working |
| Decay, consolidation and expiry, on a schedule or on demand | Working |
| Viewing and changing retention rules | Working |
| Sample data, 160 questions and the before/after comparison | Working |
| Erasure with Deletion Certificates | Working |
| Admin Console, Python SDK and sample agent | Working |
| API keys, admin login and rate limits | Not built |

## Measured results

The same 160 questions, asked at each stage. The sample data has no fact keys, so the service had to
recognise changed facts by itself.

| Stage | Right memory first | In the top five | Current fact above old | Distinct memories |
| --- | --- | --- | --- | --- |
| Day 1 | 68.8% | 96.2% | 69.2% (45 of 65) | 597 |
| + newer facts replace older, new score weights | 77.5% | 96.9% | 100% (65 of 65) | 597 |
| + decay | 76.2% | 95.6% | 100% (65 of 65) | 597 |
| + consolidation | 76.2% | 95.6% | 100% (65 of 65) | 435 |

- The accuracy gain comes from the first step, mostly on facts that changed.
- Decay costs two questions, because some facts stated once, long ago, are still true. Give lasting
  facts an importance of 0.8 or more to protect them.
- Consolidation leaves 27% fewer distinct memories with no further loss.

By number of past sessions, right memory first:

| Sessions | Day 1 | Without decay and consolidation | With both |
| --- | --- | --- | --- |
| 1 | 89.3% | 87.5% | 87.5% |
| 5 | 58.9% | 73.2% | 73.2% |
| 20 | 56.2% | 70.8% | 66.7% |

[eval/day2_comparison.md](eval/day2_comparison.md) is the full report, and `eval/day2_comparison.json`
has every number, including results by fact and timings.

## What is not guaranteed

- **Updated facts are not always recognised without a `fact_key`.** All 104 outdated facts in the
  sample data were found, but its wording is regular. On 24 hand-written sentence pairs, 7 of 12
  updates were found, and 3 of 12 different facts were wrongly treated as updates. For example, "My son
  has a new phone number" can replace another relative's number. To turn guessing off, set
  `replace_outdated` to false for the category. That also turns off replacement by `fact_key`.
- **The right memory is not always found.** It was first for 122 of the 160 sample questions, and in
  the top five for 153.
- **Deleting expired memories is not instant.** They disappear from recall at once, and are deleted by
  the next expiry job. Backups you make yourself are not touched.
- **Erasure covers this service's database only.** It does not reach backups or exports, copies in
  other systems, or mentions of the person in someone else's memories. The audit log keeps random ids,
  categories and times. PostgreSQL reuses the freed disk space later, so do not treat erasure as
  secure wiping of the disk.
- **An erased person can come back.** If an agent saves something new under the same client id, a new,
  empty record starts.
- **The sample agent only recognises wording its rules know.** It is a demonstration of the memory
  service, not a support product.
- **Languages other than English** are matched poorly, because the embedding model is English-only.
- **Long text:** only roughly the first 200 words of a memory affect how it is matched.
- **There is no login.** Docker makes the API reachable from your own computer only. Do not expose it
  to a network.

## Code layout

```
app/
  api/                 HTTP endpoints
  console/             Admin Console: plain HTML, CSS and JavaScript, no build step
  core/                settings, errors, logging
  db/                  database connection
  models/              tables
  schemas/             request and response formats, input checks
  services/            embedding, saving, scoring, recall, retention rules, erasure
    jobs/              expiry, decay, consolidation
  embedding_model.py   which model is used and how it is loaded
sdk/                   Python SDK, installable by itself
sample_agent/          support agent built on the SDK
migrations/            database schema history (Alembic)
scripts/               sample data, evaluation, job runner, Docker-free database
data/                  sample data, and sentence pairs for testing the wording guess
docs/                  architecture
eval/                  measured recall results
tests/
```

Some rules are enforced by the database itself, so a bug in the application cannot break them:

- An event cannot be deleted while a summary made from it still exists.
- A summary or embedding cannot mix two people's data.
- Audit log rows cannot be changed or deleted through normal database commands.

To regenerate the sample data, run `python -m scripts.generate_synthetic_data`. The same seed always
gives the same file.
