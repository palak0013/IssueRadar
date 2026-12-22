# IssueRadar v1

**Live deployment:** https://issueradar.fastapicloud.dev  
**API docs (Swagger):** https://issueradar.fastapicloud.dev/docs

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.x-D71F00)
![httpx](https://img.shields.io/badge/httpx-Async-0A66C2)
![pytest](https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Docker](https://img.shields.io/badge/Containers-Docker-2496ED?logo=docker&logoColor=white)

IssueRadar is an open-source GitHub issue discovery and contributor triage service built with FastAPI, PostgreSQL (Neon), SQLAlchemy 2.0, `httpx`, and Docker. It reduces noisy GitHub issue searches by filtering PRs and bot-maintained issues, caches normalized searches in PostgreSQL, handles GitHub rate limits, and provides a two-tab workspace for tracking contribution work.

## Core Features

- **Issue Discovery & Bot-Noise Filtering** — Searches open, unassigned GitHub issues and excludes pull requests plus `-author:app/renovate`, `-author:app/dependabot`, and `-author:app/github-actions`. Returned items are also filtered for title markers such as `"dependency dashboard"` and `"[supervisor:"`.
- **PostgreSQL TTL Caching** — Normalizes search parameters, creates a canonical SHA-256 query hash, stores JSON responses in `search_cache`, and honors `CACHE_TTL_MINUTES`. `refresh=true` bypasses a valid cache entry; `/api/search` responds with `X-Cache-Status: HIT` or `X-Cache-Status: MISS`.
- **Async Rate-Limit Handling** — Uses `httpx.AsyncClient` with connect and request timeouts, reads `X-RateLimit-Remaining` and `X-RateLimit-Reset`, and propagates GitHub rate-limit failures as HTTP `429` responses with reset metadata.
- **Tracked Issues CRUD** — Saves GitHub issues and supports `saved`, `in_progress`, `pr_submitted`, and `archived` statuses plus contributor notes. Duplicate tracking is prevented by a unique GitHub issue ID and returns `409 Conflict`.
- **Two-Tab Workspace UI** — Serves a clean light-slate `Discover` view for searches and a `Tracked` view for status, notes, and deletion operations from `app/static/`.

## Tech Stack

| Layer | Technology | Purpose |
|---|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn | API routing, validation, health endpoint, static UI serving |
| Database | PostgreSQL (Neon), psycopg binary | Persistent search cache and tracked issue storage |
| ORM / Validation | SQLAlchemy 2.0, Pydantic 2 | Database models, session management, request and response schemas |
| HTTP Client | `httpx` | Async GitHub API calls, timeouts, headers, and deterministic test transport |
| Frontend | HTML, CSS, JavaScript | Two-tab workspace and API integration |
| Testing | pytest, pytest-asyncio | API, cache, filtering, rate-limit, and CRUD tests |
| Containerization | Docker, Docker Compose | Reproducible API container deployment |

## Architecture & Request Flow

```mermaid
flowchart LR
    C[Browser / Client] --> F[FastAPI /api/search]
    F --> N[Canonicalize parameters and SHA-256 hash]
    N --> D{PostgreSQL search_cache}
    D -->|HIT| R[Return cached payload]
    D -->|MISS| G[GitHub Search API via httpx]
    G --> B[Filter PRs and bot results]
    B --> U[Upsert cache]
    U --> R
```

A valid cache entry avoids another GitHub request and is returned with `X-Cache-Status: HIT`. An expired or bypassed entry performs a GitHub fetch, filters the results, and upserts the response with a new TTL.

**Key engineering trade-off: PostgreSQL TTL Cache vs. Redis.** Reusing the existing Neon PostgreSQL database avoids a second infrastructure service and keeps IssueRadar v1 operationally simple. It is sufficient for query deduplication and API rate-limit mitigation in a small deployment. Redis would add lower-latency cache access and independent cache scaling, but would introduce another managed service, configuration, and failure path before v1 needs that capacity.

## Database Schema

### `search_cache`

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `Integer` | Primary key, indexed | Internal cache row identifier |
| `query_hash` | `String(64)` | Unique, not null | Canonical SHA-256 key for normalized search parameters |
| `raw_query` | `Text` | Not null | GitHub issue-search query sent upstream |
| `response_payload` | `JSON` | Not null | Cached normalized GitHub response |
| `fetched_at` | `DateTime(timezone=True)` | Not null, default UTC now | Cache population timestamp |
| `expires_at` | `DateTime(timezone=True)` | Not null | Cache expiry used for TTL lookup |

A composite index is defined on `(query_hash, expires_at)`.

### `tracked_issues`

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `Integer` | Primary key, indexed | Internal tracked-issue identifier |
| `github_issue_id` | `BigInteger` | Unique, not null | GitHub issue ID used to prevent duplicates |
| `repo_full_name` | `String(200)` | Not null | Repository in `owner/repository` format |
| `issue_number` | `Integer` | Not null | Issue number within the repository |
| `title` | `Text` | Not null | GitHub issue title |
| `html_url` | `Text` | Not null | GitHub issue URL |
| `language` | `String(50)` | Nullable | Language associated when discovered |
| `labels` | `JSON` | Not null, defaults to `[]` | GitHub label names |
| `status` | `String(30)` | Not null, indexed, default `saved` | One of `saved`, `in_progress`, `pr_submitted`, or `archived` |
| `notes` | `Text` | Nullable | Contributor notes |
| `created_at` | `DateTime(timezone=True)` | Not null, default UTC now | Creation timestamp |
| `updated_at` | `DateTime(timezone=True)` | Not null, indexed, default UTC now; updates on change | Last modification timestamp |

## API Endpoints

| Method | Endpoint | Query / Body | Status Codes | Description |
|---|---|---|---|---|
| `GET` | `/api/health` | — | `200` | Reports service health as `{"status":"ok"}` |
| `GET` | `/api/search` | `language`, `label`, `q`, `refresh=true|false` | `200`, `429`, `502`, `422` | Searches open, unassigned issues; uses TTL cache and cache/rate-limit response headers |
| `GET` | `/api/issues` | Optional `status` filter | `200`, `422` | Lists tracked issues, newest `updated_at` first; optionally filters by status |
| `POST` | `/api/issues` | Tracked issue JSON body | `201`, `409`, `422` | Creates a tracked issue; duplicate GitHub issue IDs return conflict |
| `PATCH` | `/api/issues/{id}` | `status` and/or `notes` JSON fields | `200`, `404`, `422` | Updates tracking status or contributor notes |
| `DELETE` | `/api/issues/{id}` | — | `204`, `404` | Deletes a tracked issue |
| `GET` | `/docs` | — | `200` | Interactive Swagger UI generated by FastAPI |

The UI is also served at `/` with static assets mounted from `app/static/`.

## Project Structure

```text
IssueRadar/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── services.py
│   ├── github_client.py
│   ├── routers/
│   │   ├── search.py
│   │   └── issues.py
│   └── static/
│       ├── index.html
│       ├── styles.css
│       └── app.js
├── tests/
│   └── test_issueradar.py
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── requirements.txt
└── README.md
```

## Environment Variables

| Variable | Required | Default | Description |
|---|---:|---|---|
| `DATABASE_URL` | Yes | `postgresql+psycopg://` local PostgreSQL URL in code | SQLAlchemy connection URL for PostgreSQL; set this to your Neon or local PostgreSQL database URL |
| `GITHUB_TOKEN` | **Optional** | `None` | GitHub bearer token; raising the available API rate limit is the purpose of setting it |
| `CACHE_TTL_MINUTES` | No | `15` | Minutes a normalized search result remains valid in `search_cache` |

## Running Locally

### Option A: Docker Compose (Recommended)

From the repository root:

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f api
docker compose down
```

Docker Compose maps host port `8001` to container port `8000`, allowing this service to run alongside another service using container port `8000`.

- UI: http://127.0.0.1:8001/
- Health: http://127.0.0.1:8001/api/health
- API docs: http://127.0.0.1:8001/docs

### Option B: Local Python Virtual Environment

PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

Bash:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The local Uvicorn command listens on port `8000` by default:

- UI: http://127.0.0.1:8000/
- Health: http://127.0.0.1:8000/api/health
- API docs: http://127.0.0.1:8000/docs

## Testing

`tests/test_issueradar.py` overrides the FastAPI database dependency with an in-memory SQLite database using `StaticPool`. HTTP calls are mocked with `httpx.MockTransport`, so test results do not depend on Neon or live GitHub access.

Exact test cases:

- `test_healthcheck`
- `test_search_cache_miss_hit_and_refresh`
- `test_expired_cache_triggers_refetch`
- `test_search_rate_limit_429`
- `test_tracked_issues_crud_and_conflict`
- `test_github_client_bot_filter_direct`

Run the suite:

```bash
python -m pytest -v
```

