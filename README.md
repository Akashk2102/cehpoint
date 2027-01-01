# Agent Memory Service

A memory for AI agents. It saves facts about a person, finds the relevant ones later, shows why each
one was chosen, and can forget a person completely. Everything runs on your own computer, with no paid
services and no accounts anywhere.

**Status: Day 4 of 5.** Everything described here works. See [What works today](#what-works-today)
and [What is not guaranteed](#what-is-not-guaranteed).

## Run it with Docker

You need [Docker Desktop](https://docs.docker.com/get-started/get-docker/) (or Docker Engine with
Compose v2), an internet connection for the first build, and about 3 GB of free disk space.

**1. Open a terminal in this folder.**

**2. Create your settings file.** This makes `.env` with random secrets and **shows the username and
password for the Admin Console**. Running it again changes nothing and shows them again.

Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

macOS or Linux:

```bash
sh setup.sh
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

**5. Open the Admin Console** at <http://localhost:8000> and sign in with the username and password from
step 2. A quick tour:

1. **Sample agent chat:** click the example messages from top to bottom. The customer switches from
   English to Hindi and changes phone number. The right side shows what was saved and recalled.
2. **People and memories:** open `demo-client` to see the old facts marked as replaced.
3. **Recall debugger:** enter `client-020`, move the weight sliders and compare the scores.
4. **Erasure and certificates:** erase `demo-client`. You get a Deletion Certificate, and the page
   checks that recall finds nothing.
5. **Agent API keys:** create a key for an agent of your own, test it and revoke it.
6. **System health:** the state of every part, and what the jobs did.
7. **How memory works and guarantees:** the rules in plain English, and what is not promised.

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

**8. Start again with fresh sample data (optional).** This deletes the sample people and the sample
agent's demo customers, then loads the 20 sample people again. Everyone else is kept. Without `--yes` it
only says what it would delete.

```
docker compose run --rm api python -m scripts.reset --yes
```

To stop, run `docker compose down`. Adding `--volumes` also deletes the stored data.

### If something goes wrong

| What you see | What to do |
| --- | --- |
| `Run the setup script first` | Do step 2. If your `.env` is from an earlier day, step 2 adds what is missing and keeps the rest. |
| You cannot sign in | Run step 2 again to see the username and password. If you changed them in `.env`, repeat step 3. |
| `Too many requests` when signing in | Wait for the time shown. Ten attempts a minute are allowed. |
| `port is already allocated` or `ports are not available` | Change `API_PORT` in `.env`, for example to 8001, and repeat step 3. Use the new number in the web address too. |
| `the weights must add up to 1` | Your `.env` is from Day 1. Copy the four `WEIGHT_` lines from `.env.example`. |
| The sample agent says its key was revoked | Put a new key in `.env` as described under [Access](#access), then repeat step 3. |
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

Interactive documentation with ready-made examples is at `/docs` while the service is running. To try
requests there, sign in to the console first, or click **Authorize** and paste an API key.

Agents send their key as `X-API-Key: amk_...` or `Authorization: Bearer amk_...`.

**With an agent key, or signed in:**

| Endpoint | What it does |
| --- | --- |
| `POST /api/v1/events` | Saves one memory with its embedding. Creates the person if they are new. |
| `POST /api/v1/recall` | Finds a person's most relevant memories and explains each score. |
| `POST /api/v1/erasure` | Permanently deletes a person and returns a Deletion Certificate. |
| `GET /api/v1/erasure` | Lists past erasures. Add `/{id}` for one, or `?subject_ref=` to match a person. |
| `GET /api/v1/recall/default-weights` | Shows the default score weights. |
| `POST /api/v1/agent/chat` | Sends a message to the sample agent. |
| `GET /api/v1/policies` | Lists the retention rules. Add `/{category}` for one category. |
| `PATCH /api/v1/policies/{category}` | Changes a category's rules, for example `{"ttl_days": 90}`. |

**Only when signed in as the administrator:**

| Endpoint | What it does |
| --- | --- |
| `GET /api/v1/subjects` | Lists people. Accepts `search`, `limit` and `offset`. |
| `GET /api/v1/subjects/{id}/memories` | Shows a person's events and summaries, with their links. |
| `GET /api/v1/audit-logs` | Shows the audit trail. Filter by `trigger_type`, `action` or `subject_id`. |
| `POST /api/v1/jobs/{job}` | Runs `expiry`, `decay` or `consolidation` now. |
| `GET /api/v1/jobs/runs` | Lists past job runs with their counts, duration and result. |
| `GET /api/v1/system` | Shows the state of every part. |
| `GET`, `POST /api/v1/admin/api-keys` | Lists or creates agent keys. Add `/{id}/revoke` or `/test`. |

**Open to everyone:** `GET /health` returns 200 when the database is reachable and 503 when it is not.
`POST /api/v1/admin/session` signs in, and `DELETE` signs out.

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

## Access

**Agent keys.** Create one for each agent, in the console or here:

```
docker compose run --rm api python -m scripts.api_keys create billing-bot --expires-in-days 90
docker compose run --rm api python -m scripts.api_keys list
docker compose run --rm api python -m scripts.api_keys test
docker compose run --rm api python -m scripts.api_keys revoke amk_0f3a91bc22
```

- The full key is shown once. The database keeps only a salted SHA-256 hash of it.
- Every save, recall, erasure and rule change is recorded in the audit log with the agent's name and the
  start of its key. Recalls are recorded without the question.
- The sample agent's key is in `.env` as `SAMPLE_AGENT_API_KEY` and is registered when the service
  starts. To replace it, revoke it, create a new key, and put that in `.env`.

**Administrator.** The username and password are in `.env`. A sign-in lasts 8 hours (`SESSION_HOURS`).
Changing `ADMIN_PASSWORD` or `SESSION_SECRET` ends every session.

| Answer | Meaning |
| --- | --- |
| 401 | No key or session was sent, or it is not valid. |
| 403 | The key was revoked or has expired, or only the administrator may do this. |
| 429 | Too many requests. `Retry-After` says how many seconds to wait. Nothing was saved. |

**Rate limits.** Each agent key and the administrator may make 120 writes and 240 recalls a minute, also
in one burst. Each network address gets 10 sign-in attempts a minute. Change them with the `RATE_LIMIT_`
lines in `.env`.

**Logs.** `docker compose logs api` shows one JSON line per request: request id, method, address pattern,
status, duration, and who called. Memories, questions, passwords and full keys are never logged, and
error answers do not repeat what was sent.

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

# Create the key in the console. Or leave it out and set the environment variable MEMORY_API_KEY.
with MemoryClient("http://127.0.0.1:8000", api_key="amk_...") as memory:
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
| Agent API keys, admin login and rate limits | Working |
| Reset command, job history, health page and guarantees page | Working |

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
- **Keys do not separate agents from each other.** Any working key can read, change and erase every
  person's memories, and change retention rules.
- **Signing out removes the session from that browser only.** A copy of the cookie made earlier would
  work until it expires.
- **Rate limits are counted in memory.** They start again when the service restarts. All programs on
  your computer share one allowance for sign-in attempts.
- **The service does not encrypt connections.** Docker makes it reachable from your own computer only. Put
  it behind HTTPS before using it over a network.
- **It does not make you compliant with the DPDP Act by itself.** It is a tool for handling erasure
  requests.

## Code layout

```
app/
  api/                 HTTP endpoints
  console/             Admin Console: plain HTML, CSS and JavaScript, no build step
  core/                settings, sign-in, API key format, rate limits, errors, logging
  db/                  database connection
  models/              tables
  schemas/             request and response formats, input checks
  services/            embedding, saving, scoring, recall, retention rules, erasure, keys
    jobs/              expiry, decay, consolidation
  embedding_model.py   which model is used and how it is loaded
sdk/                   Python SDK, installable by itself
sample_agent/          support agent built on the SDK
migrations/            database schema history (Alembic)
scripts/               sample data, reset, API keys, evaluation, job runner, Docker-free database
setup.ps1, setup.sh    create .env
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
