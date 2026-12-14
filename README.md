# AdmitIQ

AdmitIQ helps students in India find colleges and courses they can realistically
get into. A student picks an admission pathway (TNEA, JEE Main/JoSAA, SRMJEEE,
VITEEE or NEET UG), enters only what that pathway needs, and receives a ranked,
source-cited shortlist in three bands: **Likely**, **Possible** and **Ambitious** -
computed deterministically from verified historical admission data in our own
PostgreSQL database.

Project rules live in [AGENTS.md](AGENTS.md); phase scope in [docs/phases](docs/phases);
settled choices in [docs/DECISIONS.md](docs/DECISIONS.md).

## Status

Phase 3 - TNEA prediction. The API has configuration, structured logging,
request IDs, problem-details errors, rate limiting, Supabase JWT auth with
role-guarded admin routes, CRUD/search for colleges, campuses, courses, fees,
eligibility rules and counselling rounds, a CSV/XLSX admission-record importer,
admin review and batch approval of imported records, an official college/course
loader, and the TNEA eligibility, cutoff, banding and prediction endpoints. No
real TNEA admission data has been imported yet. The OpenAPI contract is generated
into `docs/api/openapi.generated.yaml`. The web app in `apps/web` is still the
Phase 1 App Router shell (design tokens) plus the generated TypeScript API client
in `lib/api`; no student UI has been built yet.

## Prerequisites

- Docker with Compose v2 (Docker Desktop on Windows)
- Optional, for working outside Docker: Python 3.12 (`py -3.12`), Node.js 26
  (see `.nvmrc`) and pnpm

## Environment setup

Copy the template and adjust values as needed. Compose reads `.env` automatically.

```powershell
Copy-Item .env.example .env   # macOS/Linux: cp .env.example .env
```

`.env` is git-ignored. Never put real credentials in `.env.example`.

## Running the stack

With `make` (Linux/macOS/CI):

```bash
make up      # docker compose up -d
make logs    # docker compose logs -f
make down    # docker compose down
```

`make` is not installed on the Windows development machine, so run the
equivalent commands directly with Docker Compose:

```powershell
docker compose up -d
docker compose logs -f
docker compose down
```

The API is then available at <http://localhost:8000> (`/health`,
`/api/v1/health`, interactive docs at `/docs`).

### PowerShell equivalents of the Makefile targets

| Make target | PowerShell / Docker command |
|---|---|
| `make up` | `docker compose up -d` |
| `make down` | `docker compose down` |
| `make logs` | `docker compose logs -f` |
| `make build` | `docker compose build` |
| `make api-shell` | `docker compose exec api bash` |
| `make migrate` | `docker compose run --rm api alembic upgrade head` |
| `make revision m="..."` | `docker compose run --rm api alembic revision --autogenerate -m "..."` |
| `make test` | `docker compose run --rm --no-deps api sh -c 'TEST_DATABASE_URL=postgresql+psycopg://admitiq:admitiq-local-dev@postgres:5432/admitiq_test pytest'` |
| `make lint` | `docker compose run --rm --no-deps api ruff check .` and `... api ruff format --check .` |
| `make typecheck` | `docker compose run --rm --no-deps api mypy` |
| `make format` | `docker compose run --rm --no-deps api ruff format .` |

### Local API development without Docker

The API tests need PostgreSQL. On this dev machine a local PostgreSQL service
owns port 5432, so the Compose database is published on host port **55432**
(`POSTGRES_HOST_PORT=55432` in `.env`; never use 5432 here).

```powershell
# Start only the database, then create the test database once
docker compose up -d postgres
docker compose exec postgres createdb -U admitiq admitiq_test

cd apps/api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -c requirements.lock -e ".[dev]"

# The suite reads TEST_DATABASE_URL (default: the Compose DB on port 55432)
$env:TEST_DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq_test"
pytest

# Lint, format and type checks
ruff check .
ruff format --check .
mypy

# Export the OpenAPI contract (no database, Redis or Supabase needed)
python scripts\export_openapi.py
# ...or to a custom path
python scripts\export_openapi.py ..\..\docs\api\openapi.generated.yaml

# Change a user's role (the first admin is bootstrapped this way); every
# change is appended to admin_audit_logs.
python -m app.cli set-role --email admin@example.com --role admin
```

The bash equivalents (macOS/Linux):

```bash
docker compose up -d postgres
docker compose exec postgres createdb -U admitiq admitiq_test   # once
cd apps/api
python -m venv .venv && source .venv/bin/activate
pip install -c requirements.lock -e ".[dev]"
export TEST_DATABASE_URL=postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq_test
pytest
python scripts/export_openapi.py
```

Note that `.env`'s `DATABASE_URL` uses the `postgres` compose hostname; switch it
to `localhost` (and the mapped port) when running the API directly against the
Compose database.

### Local TNEA import and approval walkthrough

The walkthrough assumes a migrated database with the TNEA groundwork seeded. The
seed registers `tneaonline.org` as the tier 1 official source, which every import
needs, and reads the six official TNEA PDFs listed in
`apps/api/app/db/seed_tnea_groundwork.py`:

```powershell
# Migrations run from apps/api (alembic.ini resolves its script location there).
cd apps/api
$env:DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq"
.\.venv\Scripts\python.exe -m alembic upgrade head
cd ../..

# Seed from the repository root so it reads the same .env and LOCAL_STORAGE_DIR
# as the API. It needs the six official TNEA PDFs.
$env:DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq"
apps\api\.venv\Scripts\python.exe -m app.db.seed_tnea_groundwork --source-dir C:\path\to\tnea-pdfs
```

The seed is idempotent: re-running reuses the existing system, source, documents,
rules and codes. Without the `data_sources` row, the catalog importer rejects
every `source_url` it does not recognise.

Authentication uses a development-only HS256 token. Put a long random value in
`SUPABASE_JWT_SECRET` in the repository-root `.env` (never commit it; production
uses Supabase JWKS). Then start the API from the repository root:

```powershell
$env:DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq"
$env:REDIS_URL = "redis://localhost:6379/0"
apps\api\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

In a second PowerShell window, mint a token, create the account with `GET /me`,
and grant it the admin role:

```powershell
$token = apps\api\.venv\Scripts\python.exe apps\api\scripts\mint_dev_token.py --email admin@example.com
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/me -Headers @{ Authorization = "Bearer $token" }

$env:DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq"
apps\api\.venv\Scripts\python.exe -m app.cli set-role --email admin@example.com --role admin
```

`$token` is valid for 12 hours by default (`--hours` changes it). Only the account
subject is in the token; the role always comes from the `users` row.

Validate an official file before writing anything, then import it. The catalog
loader must run before any cutoff file. The required columns are documented in
`docs/reference/colleges_courses_template.csv` (its values are synthetic; replace
every one, including the deliberately unregistered `*.example.test` URL):

```powershell
$file = "C:\path\to\official_colleges.csv"

# Dry run: validate and report, write nothing.
curl.exe -sS -X POST "http://127.0.0.1:8000/api/v1/admin/imports/colleges-courses" `
  -H "Authorization: Bearer $token" -F "file=@$file" -F "dry_run=true"

# Real run after the dry run reports no unexpected rejections.
curl.exe -sS -X POST "http://127.0.0.1:8000/api/v1/admin/imports/colleges-courses" `
  -H "Authorization: Bearer $token" -F "file=@$file" -F "dry_run=false"
```

The catalog loader is create-only: existing rows are reused only when every
supplied value matches, and a code with a different name, branch or active state
is reported as a row error instead of being overwritten. `source_url` must be on
an active tier 1 or tier 2 domain registered in `data_sources` (for TNEA,
`tneaonline.org`), and the file's `source_type` must equal that source's type
(`official_authority` for the TNEA portal).

Cutoff files use the columns in `docs/reference/cutoffs_template.csv` (again,
synthetic values) and go to `/api/v1/admin/imports/admission-records`. Capture the
response to reuse its `batch_id`:

```powershell
$cutoffs = "C:\path\to\official_tnea_cutoffs.csv"

curl.exe -sS -X POST "http://127.0.0.1:8000/api/v1/admin/imports/admission-records" `
  -H "Authorization: Bearer $token" -F "file=@$cutoffs" -F "dry_run=true"

$report = curl.exe -sS -X POST "http://127.0.0.1:8000/api/v1/admin/imports/admission-records" `
  -H "Authorization: Bearer $token" -F "file=@$cutoffs" -F "dry_run=false" | ConvertFrom-Json
$batchId = $report.batch_id
$report
```

Imported cutoff rows stay `pending_review`. List them and bulk-approve by the
`batch_id`; bulk approval is a dry run unless `dry_run=false`:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/admin/admission-records?verification_status=pending_review&batch_id=$batchId&limit=50" `
  -Headers @{ Authorization = "Bearer $token" }

$bulkDryRun = @{ batch_id = $batchId; dry_run = $true } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/admin/admission-records/bulk-approve" `
  -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body $bulkDryRun
```

After the dry run reports no unexpected skips, approve for real:

```powershell
$bulkApprove = @{
  batch_id = $batchId
  dry_run  = $false
  reason   = "Checked against the official PDF."
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/admin/admission-records/bulk-approve" `
  -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body $bulkApprove
```

A row with a competing value is skipped until the competing record is rejected
with `POST /api/v1/admin/admission-records/{id}/decision`:

```powershell
$reject = @{ action = "reject"; reason = "Superseded by the official 2026 PDF." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/admin/admission-records/<record-id>/decision" `
  -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body $reject
```


`requirements.lock` pins every runtime and development dependency for Python
3.12 on all platforms. After changing `pyproject.toml`, regenerate it with
[uv](https://docs.astral.sh/uv/) and commit the result:

```powershell
cd apps/api
uv pip compile pyproject.toml --extra dev --python-version 3.12 --universal -o requirements.lock
```

CI and the API Dockerfile install with `-c requirements.lock`, so an unlocked
dependency cannot silently change a build. The repository enforces LF line
endings through `.gitattributes`; on an existing Windows checkout, set
`git config core.autocrlf false` if `pnpm format:check` reports every file.

CI regenerates the OpenAPI file and fails when the committed
`docs/api/openapi.generated.yaml` is stale; run the export after changing any
endpoint, schema or query parameter.

## Repository layout

```
AdmitIQ/
├── apps/
│   ├── api/            FastAPI backend: app/ (api, core, db, domain, engine,
│   │                   research, schemas), worker, tests, Dockerfile
│   └── web/            Next.js App Router shell (student app + /admin later)
├── docs/               Requirements, phase scope, decisions and ADRs
├── .github/workflows/  CI (API checks, web checks, migrations)
├── docker-compose.yml  web, api, worker, postgres 16, redis 7
├── Makefile            Developer shortcuts (Docker-based)
└── .env.example        Every environment variable, grouped and commented
```


