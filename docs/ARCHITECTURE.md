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
   Descriptive catalog rows (colleges, branches, courses) carry no verification
   status; they are loaded only by an admin from tier 1/2 sources (ADR 0008).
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

## Phase 2: core backend

### Authentication and verification flow

Supabase Auth issues access tokens; no other identity provider is used. On a
protected request the API:

1. reads `Authorization: Bearer <token>` (other schemes are rejected with 401);
2. verifies the signature with PyJWT using **pinned algorithms** - RS256/ES256
   against the project JWKS in production (cached for `AUTH_JWKS_CACHE_SECONDS`),
   HS256 with `SUPABASE_JWT_SECRET` in development/test only;
3. checks `aud`, `iss` and `exp`;
4. finds or creates the `users` row for the token `sub` and touches `last_seen_at`;
5. reads the role from that row (`student`, `admin`, `reviewer`) - token claims can
   never grant admin rights.

Guest mode needs no account: public routes never require a token. `GET /api/v1/me`
and the `/api/v1/admin` route group require one, and admin mutations additionally
require the `admin` role (reviewers can read and work the review queue). Production
settings refuse to start with an HS256 secret or a weak `SECRET_KEY`.

### Rate limiting

Fixed-window counters per request, backed by Redis with an in-memory fallback when
Redis is unreachable (`app/core/rate_limit.py`). Buckets: 60/min public, 10/min
unauthenticated attempts on protected paths, 120/min authenticated, 300/min admin -
all configurable. Keys use the verified token subject when present, otherwise the
client IP (a trusted proxy must forward the real address in deployments). Responses
carry `RateLimit-Limit`, `RateLimit-Remaining` and `RateLimit-Reset`; a blocked
request returns a 429 problem with `Retry-After`.

### Public data visibility

Public routers only return `auto_verified`/`approved` sourced rows and never call a
crawler; the descriptive catalog is the documented exception (ADR 0008). A
settings-aware helper (`app/services/visibility.py`) additionally hides
`is_synthetic` fixtures on every public read when `ENV=production`; development and
test keep them, and admin routers never apply the filter. College detail hides
inactive courses by default (`include_inactive=true` opts in), while the admin view
shows everything.

### Admission-record importer

`POST /api/v1/admin/imports/admission-records` accepts a CSV or XLSX upload (5 MB,
5000 rows) from an admin. Every row needs a source URL, source type and year, and the
file needs the documented columns. Rows are validated independently: a bad row is
reported while the rest continues. The source tier/type comes from the
`data_sources` registry (the uploaded file cannot claim it). A row's URL host matches
a registered domain when it is the domain or one of its dot-boundary subdomains, and
the longest matching registration wins (ADR 0007); lookalike hosts such as
`nottneaonline.org` are rejected. Inserted records are always `pending_review` with
`extraction_method=manual`, keep the original row in `raw_row`, and get one `import`
entry in `verification_logs`. Exact duplicates are skipped; the same natural key with
different values opens a `data_conflicts` row. `dry_run=true` validates and reports
without writing.

### Admission-record review

`/api/v1/admin/admission-records` is the review queue for imported records; admins and
reviewers can use it. `GET` lists records in every verification status with filters for
the natural-key codes, year, metric type, status, source document and import
`batch_id`; `GET /{id}` returns the raw row, source document, verification logs and
conflicts. `POST /{id}/decision` approves or rejects one record. Rejection requires a
reason and resolves the open conflicts that involve the record. Approval is refused
while another non-rejected record holds a different value for the same natural key,
because the importer never chooses between conflicting sources. It is also refused
when the source is tier 3 or inactive: only active tier 1 and tier 2 sources may
publish, so such a record can be imported as a lead but never approved. The
prediction query joins `data_sources` and excludes tier 3 and inactive sources as
well, so such a row cannot reach a student even if its status changed outside the
API.

`POST /bulk-approve` reviews one import batch and is a dry run unless `dry_run=false`.
It skips rejected, superseded, already approved, auto-verified, tier 3 and
competing-value records, applies each approval in its own savepoint, writes one
verification log per approval and one batch-level admin audit entry that lists the
approved record ids. Every decision also records who verified the row and when in
`admin_audit_logs`.

### College and course importer

`POST /api/v1/admin/imports/colleges-courses` loads the official catalog before any
admission record can point at it. One CSV/XLSX row (5 MB, 5000 rows) describes one
course offering and must carry `college_code`, `college_name`, `course_code`,
`course_name`, `branch_code`, `branch_name`, `source_url` and `source_type`. Codes
are used verbatim; they are never derived from names and names never match a row.
The source follows the same registry rules as the admission importer, and only an
active tier 1 or tier 2 source may populate the catalog.

The loader is create-only. It creates a missing college, branch or course, reuses
an identical existing row, and reports a row whose existing row has another name,
another branch or an inactive state instead of overwriting it. Every created college
and course stores the import's `source_documents` row and `last_verified_at`. A dry
run validates and reports without writing anything; re-running the same file reports
duplicates. See ADR 0008.

### Generated OpenAPI contract

`docs/api/openapi.yaml` is the hand-written, forward-looking draft. The actual
contract is generated from the running app definition:

```powershell
cd apps/api
.\.venv\Scripts\python.exe scripts\export_openapi.py   # writes docs/api/openapi.generated.yaml
```

The script needs no database, Redis or Supabase configuration. CI regenerates the
file and fails on any diff, so endpoint changes must update the committed contract.
The TypeScript client for `apps/web` is generated from the same contract.

