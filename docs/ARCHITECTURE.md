# AdmitIQ architecture

AdmitIQ is a monorepo with a Next.js web app (student experience plus a role-guarded
admin area), a FastAPI backend, a PostgreSQL database, a worker for research jobs, and
private storage for raw source documents.

Three systems work together:

- **Discovery** - find colleges, courses and admission information.
- **Intelligence** - calculate, compare, rank and explain options deterministically.
- **Data Engine** - collect, validate and verify admission data, supervised by admins.

## System diagram

```mermaid
flowchart LR
    subgraph Users
        S[Student / guest]
        A[Admin / reviewer]
    end

    subgraph Vercel["Vercel"]
        W["Next.js web app<br/>apps/web (App Router)<br/>student UI + /admin dashboard"]
    end

    subgraph Host["Managed Python host"]
        API["FastAPI API<br/>apps/api · /api/v1"]
        WORKER["Worker<br/>research jobs"]
    end

    subgraph Data["Data layer"]
        PG[("PostgreSQL 16<br/>verified admission data")]
        REDIS[("Redis<br/>cache · rate limits · queue")]
        STORE[("Raw document storage<br/>local disk dev<br/>private Supabase Storage prod")]
    end

    subgraph External["External services"]
        SEARCH["SearchProvider<br/>Tavily or Brave"]
        LLM["LLMExtractor<br/>provider/model from env<br/>temperature 0"]
        SRC["Official exam / college sources<br/>tier 1-2 only for publish"]
    end

    S --> W
    A --> W
    W -->|"HTTPS JSON<br/>generated OpenAPI client"| API
    API --> PG
    API --> REDIS
    API --> STORE
    API -.->|"enqueue bounded, de-duplicated jobs"| REDIS
    REDIS -.-> WORKER
    WORKER --> PG
    WORKER --> STORE
    WORKER --> SEARCH
    WORKER --> SRC
    WORKER --> LLM
```

## Repository layout

```
apps/
  api/            FastAPI backend (Python 3.12)
    app/
      api/        public, student and admin routers (/api/v1)
      core/       config, logging, security
      db/         SQLAlchemy models, sessions, migrations
      domain/     one pure package per admission system: tnea, jee, srm, vit, neet
      engine/     matching, banding, explanation (deterministic)
      research/   discover, fetch, extract, normalise, validate, verify, jobs
      schemas/    Pydantic request/response models
    alembic/      migrations
    tests/
  web/            Next.js App Router frontend (pnpm)
docs/
  adr/            architecture decision records
  phases/         phase scope
  wireframes/     ASCII wireframes
```

## Request path

1. The browser calls the FastAPI API through a generated OpenAPI client.
2. The API authenticates (guest requests allowed), validates input with Pydantic,
   applies rate limits backed by Redis, and queries PostgreSQL.
3. Student-facing endpoints only ever read `auto_verified` or `approved` records.
4. Predictions run deterministic domain and engine code - never an LLM - and return a
   structured result object that the UI renders with fixed templates.
5. If coverage is missing or stale, the API flags the gap and enqueues a bounded
   research job; it never waits for the job and never calls a crawler itself.

## Research pipeline (Data Engine)

```mermaid
flowchart LR
    D[Discover] --> F[Fetch]
    F --> E[Extract]
    E --> N[Normalise]
    N --> V[Validate]
    V --> VF[Verify]
    VF -->|"tier 1-2 + deterministic + all checks pass"| P[Publish<br/>auto_verified]
    VF -->|otherwise| R[Review queue<br/>pending_review]
    R -->|admin approves / edits / rejects| P
    P --> DB[(PostgreSQL)]
    D & F & E & N & V & VF --> LOG[(research_jobs<br/>verification_logs)]
```

LLMs may only extract candidate values from unstructured documents, always with the
verbatim source snippet and page. They never produce cutoffs, ranks, fees,
probabilities, bands or recommendations.

## Environments

| Environment | Web | API/worker | Database | Storage |
|---|---|---|---|---|
| Local (Docker Compose) | Next.js dev server | FastAPI + worker containers | PostgreSQL 16 container | local disk |
| CI | lint/typecheck/build only | ruff, mypy, pytest, migrations | PostgreSQL 16 service | n/a |
| Production | Vercel | managed Python host | managed PostgreSQL | private Supabase Storage |

## Security and data boundaries

- No secrets in the frontend or the repository; everything through environment variables.
- Admin area is role-guarded (`admin`, `reviewer`) and every admin action is audited.
- Raw source documents are private; students see extracted facts and a link to the source.
- Minimal personal data: guest mode works without an account, and signed-in users can
  delete their data.
- Rate limits and parameterised queries are applied at the API boundary.

## What Phase 1 contains

Repository scaffold, Docker Compose, full database schema and migrations, pathway
configuration schema and form definitions, a draft OpenAPI contract, architecture and
data dictionary docs, journeys and wireframes. No admission logic, no research
pipeline and no UI beyond a design-token shell.
