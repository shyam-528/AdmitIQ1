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

Phase 2 - core backend. The API now has configuration, structured logging,
request IDs, problem-details errors, rate limiting, Supabase JWT auth with
role-guarded admin routes, CRUD/search for colleges, campuses, courses, fees,
eligibility rules and counselling rounds, admin audit logging, and a CSV/XLSX
admission-record importer. The OpenAPI contract is generated into
`docs/api/openapi.generated.yaml`. The web app in `apps/web` is still the Phase 1
App Router shell (design tokens) plus the generated TypeScript API client in
`lib/api`; no student UI has been built yet.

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


