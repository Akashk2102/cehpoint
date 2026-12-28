# Agent Memory Service

A memory for AI agents. It saves facts about a person, finds the relevant ones later, and shows why
each one was chosen. Everything runs on your own computer: no API keys and no paid services.

**Status: Day 1 of 5.** Saving and recalling memories works. Fading, consolidation, automatic
expiry, erasure and the admin screen are not built yet. See [What works today](#what-works-today).

## Run it with Docker

You need [Docker Desktop](https://docs.docker.com/get-started/get-docker/) (or Docker Engine with
Compose v2), an internet connection for the first build, and about 3 GB of free disk space.

**1. Open a terminal in this folder.**

**2. Create your settings file with a random database password.**

Windows PowerShell:

```powershell
(Get-Content .env.example) -replace '^POSTGRES_PASSWORD=.*', "POSTGRES_PASSWORD=$([guid]::NewGuid().ToString('N'))" | Set-Content .env -Encoding ascii
```

macOS or Linux:

```bash
sed "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env.example > .env
```

**3. Build and start.** This also creates the database tables. The first build took about two minutes
in our test; a slower connection will need longer.

```
docker compose up --build --detach --wait api
```

**4. Load the sample data:** 20 invented people and 597 events.

```
docker compose run --rm api python -m scripts.seed
```

**5. Try it.** Open <http://localhost:8000/docs>, choose **POST /api/v1/recall**, then **Try it out**
and **Execute**. A working example is already filled in, and the **Examples** list has more.

**6. Run the tests.** They use their own temporary database and leave your data alone.

```
docker compose run --rm tests
```

**7. Measure recall quality (optional).** This asks 160 questions with known answers, prints the
results and saves them to `eval/day1_baseline.json`. It uses its own temporary database too.

```
docker compose run --rm evaluate
```

To stop, run `docker compose down`. Adding `--volumes` also deletes the stored data.

### If something goes wrong

| What you see | What to do |
| --- | --- |
| `Set POSTGRES_PASSWORD in .env` | Do step 2 again. |
| `port is already allocated` or `ports are not available` | Change `API_PORT` in `.env`, for example to 8001, and repeat step 3. Use the new number in the web address too. |
| `password authentication failed` | `.env` changed after the database was created. Run `docker compose down --volumes` (this deletes the stored data), then repeat from step 3. |
| Anything else | Run `docker compose logs migrate api db`. |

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
quality with `python -m scripts.evaluate_baseline`, and stop the database with
`python -m scripts.local_db stop`.

## The API

Interactive documentation is at `/docs` while the service is running.

| Endpoint | What it does |
| --- | --- |
| `POST /api/v1/events` | Saves one memory with its embedding. Creates the person if they are new. |
| `POST /api/v1/recall` | Finds a person's most relevant memories and explains each score. |
| `GET /health` | Returns 200 when the database is reachable, 503 when it is not. |

To save a memory, send:

```json
{
  "subject_ref": "client-501",
  "category": "preferences",
  "content": "I prefer to speak in Hindi.",
  "importance": 0.7
}
```

Each recalled memory comes with its score parts, all between 0 and 1:

```json
{"meaning": 0.56, "recency": 0.57, "importance": 0.70, "combined_score": 0.59}
```

## How memory works

**Score.** `combined = 0.60 × meaning + 0.25 × recency + 0.15 × importance`. Change the weights in
`.env`, or for one request by sending `weights`. They must add up to 1.

- **Meaning:** how close the memory is to the question, using cosine similarity.
- **Recency:** 1 when new, halving once per half-life of its category.
- **Importance:** the value given when the memory was saved.

The 50 closest memories by meaning are considered first (more if you ask for more than 10 results),
then ranked by the combined score. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has diagrams and a
worked example.

**Retention.** Each category has its own limits, counted from when the event happened:

| Category | Kept for | Half-life |
| --- | --- | --- |
| `contact_details` | 365 days | 180 days |
| `case_facts` | 1,095 days | 90 days |
| `preferences` | 730 days | 120 days |
| `conversation` | 180 days | 14 days |

## What works today

| Part | State |
| --- | --- |
| Save, recall with score parts, health check, request logs | Working |
| Tables for all five days, including summaries, erasure and audit | Created |
| Sample data with changing facts and 160 questions with known answers | Working |
| Day 1 recall baseline, saved in `eval/day1_baseline.json` | Working |
| Fading strength and consolidation into summaries | Not built |
| Deleting expired memories | Not built. Expired memories are hidden from recall but still stored. |
| Erasure and Deletion Certificates | Not built |
| Admin screen, Python SDK, sample agent, evaluation with and without decay | Not built |

## What is not guaranteed

- **The newest version of a fact does not always come first.** In the sample data, 65 questions are
  about facts that changed. The current version ranked above every older one in 45 of them. When
  someone switches from English to Hindi, the older sentence often matches the question more closely.
- **The right memory is not always found.** It was first for 110 of the 160 sample questions, and in
  the top five for 154. `eval/day1_baseline.json` has the breakdown.
- **Languages other than English** are matched poorly, because the embedding model is English-only.
- **Long text:** only roughly the first 200 words of a memory affect how it is matched.
- **There is no login.** Docker makes the API reachable from your own computer only. Do not expose it
  to a network.

## Code layout

```
app/
  api/                 HTTP endpoints
  core/                settings, errors, logging
  db/                  database connection
  models/              tables
  schemas/             request and response formats, input checks
  services/            embedding, saving, scoring, recall
  embedding_model.py   which model is used and how it is loaded
migrations/            database schema history (Alembic)
scripts/               sample data, evaluation, Docker-free database
data/                  the generated sample data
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
