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

Phase 1 - product foundation. This repository currently contains the backend
skeleton (health endpoints only), the Compose stack and developer tooling. The
Next.js app in `apps/web` is built by the frontend workstream.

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
| `make test` | `docker compose run --rm --no-deps api pytest` |
| `make lint` | `docker compose run --rm --no-deps api ruff check .` and `... api ruff format --check .` |
| `make typecheck` | `docker compose run --rm --no-deps api mypy` |
| `make format` | `docker compose run --rm --no-deps api ruff format .` |

### Local API development without Docker

```powershell
cd apps/api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

Note that `.env`'s `DATABASE_URL` uses the `postgres` compose hostname; switch it
to `localhost` when running the API directly against the Compose database.

## Repository layout

```
AdmitIQ/
├── apps/
│   └── api/            FastAPI backend: app/ (api, core, db, domain, engine,
│                       research, schemas), worker, tests, Dockerfile
├── docs/               Requirements, phase scope, decisions and ADRs
├── .github/workflows/  CI (API checks, web checks, migrations)
├── docker-compose.yml  web, api, worker, postgres 16, redis 7
├── Makefile            Developer shortcuts (Docker-based)
└── .env.example        Every environment variable, grouped and commented
```

`apps/web` (Next.js frontend) will be added by the frontend workstream and will
appear under `apps/` alongside `api`.
