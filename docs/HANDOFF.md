# Handoff - Phase 1 (product foundation)

Last updated: 2026-12-08
Status: **Phase 1 complete and verified.** Phase 2 has not been started.

This document is the entry point for the next agent or developer. Project rules are in
`AGENTS.md`, phase scope in `docs/phases/`, settled choices in `docs/DECISIONS.md` and
deferred work in `docs/BACKLOG.md`.

## What exists

- `apps/api` - FastAPI skeleton: settings (`app/core/config.py`), health endpoints
  (`/health`, `/api/v1/health`), the pathway list/form-schema endpoints, SQLAlchemy 2.x
  models for all 29 Phase 1 tables, Alembic migrations `0001_initial_schema` and
  `0002_schema_audit_fixes`, an idle worker entry point and 29 tests.
- `apps/web` - Next.js App Router shell with Tailwind design tokens only (no product
  screens), ESLint, Prettier and strict TypeScript.
- `docs/` - requirements and decisions, architecture with a Mermaid system diagram,
  data dictionary, Mermaid ER diagram, pathway configuration guide, user journeys,
  ASCII wireframes, a draft OpenAPI contract, methodology draft, backlog and ADRs.
- Infrastructure - `docker-compose.yml` (postgres 16, redis 7, api, worker, web),
  `Makefile`, `.env.example`, `.github/workflows/ci.yml` (API, web and migrations jobs).

## Running it

Docker (README has the full table of Make targets):

```powershell
Copy-Item .env.example .env
docker compose up -d
docker compose run --rm api alembic upgrade head   # apply migrations
```

API: <http://localhost:8000> (`/health`, `/api/v1/health`, `/docs`). Web:
<http://localhost:3000>.

Local development without Docker (Windows):

```powershell
cd apps/api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest

cd ..\web
pnpm install
pnpm dev
```

Note: `.env`'s `DATABASE_URL` uses the compose hostname `postgres`; use `localhost`
(and the mapped port) when the API runs on the host against the compose database.

## Verification results (last run)

| Check | Result |
|---|---|
| `pytest` (apps/api) | 29 passed |
| `ruff check` / `ruff format --check` | pass, 34 files formatted |
| `mypy` | pass, 31 source files |
| `pnpm format:check` / `lint` / `typecheck` / `build` | pass |
| `docker compose up` | all 5 services up, api/postgres/redis healthy |
| Health endpoints | `/health` and `/api/v1/health` return `{"status":"ok"}`, web HTTP 200 |
| `alembic upgrade head` on empty DB | passes (`0002_schema_audit_fixes` is head) |
| `alembic check` | no new upgrade operations (models match migrations) |
| `alembic downgrade base` + `upgrade head` | passes in CI and on an empty dev DB |

## Environment notes (Windows dev machine)

- Python 3.12.10 was installed with `py install 3.12`; the host also has 3.14, which the
  API does not support (`>=3.12,<3.13`, see ADR 0002).
- Node 24.19 is installed but the web app asks for Node 26 (`.nvmrc`,
  `docs/adr/0002-node-26.md`). pnpm warns about the engine mismatch; installs, lint,
  typecheck and build still pass, but upgrading Node is recommended.
- pnpm 12.26.0 was installed with npm because `corepack enable` needs admin rights on
  `C:\Program Files\nodejs`.
- A local PostgreSQL 19 Windows service owns port 5432, so the compose Postgres was
  verified with a host port override (`55432:5432`) kept outside the repository. When
  running the stack normally, stop the local service or change the mapping.
- `make` is not available on Windows; use the PowerShell equivalents in the README.

## Known gaps and deferred work

See `docs/BACKLOG.md` for the full list. Highlights:

- Saved colleges, saved predictions and tracker persistence APIs are deferred and must
  be finished before Phase 7.
- Web unit tests (Vitest + Testing Library) and Playwright end-to-end tests are not set
  up; Prettier/ESLint gates are in CI.
- `fee_structures`/`seat_matrices` natural-key versioning needs a design decision.
- `SRMJEEE_SCORE`/`VITEEE_SCORE` metric types do not exist yet, so SRM/VIT score
  answers are collected but not comparable (field flagged `needs_verification`).
- The admin role split for the new draft OpenAPI admin endpoints is an assumption.
- Migration downgrades that restore constraints are data-dependent and documented in
  `0002_schema_audit_fixes.py`.

## Open questions for the owner

1. Confirm the role split for admin conflicts/gaps/audit-log/source-document endpoints
   (draft assumes conflicts, audit and uploads are `admin`; gaps are `admin` or
   `reviewer`).
2. Upgrade the dev machine to Node 26?
3. Extraction LLM provider and model remain undecided until Phase 5.

## Next step

Read `docs/phases/phase-2.md` when Phase 2 is approved. Do not start it from this
handoff.
