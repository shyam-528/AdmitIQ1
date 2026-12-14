# Handoff - Phase 3 (TNEA admission engine)

Last updated: 2026-12-14
Status: **Phase 3 TNEA work complete and reviewed by the owner.** The banding
thresholds are approved as provisional (`2026.1-provisional`, calibrated in Phase 8).
The owner is committing and pushing. Pre-import groundwork is now complete: source
matching, admission-record review and bulk approval, the official college/course
loader and development token tooling. No real TNEA cutoff, college or course file has
been imported; the owner must supply the official lists first. JoSAA/CSAB, SRMJEEE and
VITEEE have not been started, and Phase 4 must not be started without the owner's
go-ahead.

This document is the entry point for the next agent or developer. Project rules are in
`AGENTS.md`, phase scope in `docs/phases/`, settled choices in `docs/DECISIONS.md` and
deferred work in `docs/BACKLOG.md`.

## What exists

- `apps/api` - FastAPI backend on the Phase 1 schema:
  - **Foundations** - typed settings (`app/core/config.py`), structured JSON logging
    with request IDs, RFC 9457 problem details, fixed-window rate limiting (Redis with
    an in-memory fallback), CORS.
  - **Auth** - Supabase JWT verification with pinned algorithms (JWKS in production,
    HS256 in development/test), a `users` row provisioned per verified subject,
    database-driven roles, `GET /api/v1/me`, role-guarded `/api/v1/admin` routes.
  - **Public API** - health, pathways/form schemas, college search and detail,
    campuses, courses, verified fees, eligibility rules, counselling events and
    `POST /api/v1/predictions`, all paginated where relevant (`X-Total-Count`).
    Public reads only ever return verified records (the descriptive catalog is
    the documented ADR 0008 exception); synthetic fixtures are hidden
    when `ENV=production` (`app/services/visibility.py`).
  - **Admin API** - list/read/create/update/deactivate plus versioning and
    approve/reject decisions for colleges, campuses, courses, fees, eligibility rules
    and counselling rounds, with `admin_audit_logs` entries for every mutation.
  - **Importer** - `POST /api/v1/admin/imports/admission-records` for CSV/XLSX with
    per-row validation, dry run, de-duplication, conflict creation and one `import`
    verification log per stored row; every row stays `pending_review`.
  - **College and course importer** - `POST /api/v1/admin/imports/colleges-courses`
    creates official colleges, branches and courses from the required code columns,
    reuses exact existing rows, reports mismatches instead of overwriting them, and
    only accepts active tier 1/2 sources; a dry run writes nothing (ADR 0008).
  - **Admission-record review** - `/api/v1/admin/admission-records` lists and reads
    imported records in every status (filters include natural-key codes and the
    import `batch_id`), records one approve/reject decision with a verification log
    and admin audit entry, resolves open conflicts on rejection, and offers batch
    approval that is a dry run unless `dry_run=false`. A competing value for the
    same natural key blocks approval until it is rejected, and a tier 3 source
    can never be approved (only tier 1/2 sources publish).
  - **Source-registry matching** - imports match a URL host to a registered
    `data_sources.domain` on a dot boundary (domain or subdomain), longest match
    wins, and the exact URL is kept on the source document (ADR 0007).
  - **Phase 3 TNEA engine**:
    - `app/domain/tnea/` - pure rule dataclasses parsed from stored rule data, the
      cutoff calculator (exact Decimal arithmetic, no rounding, out-of-range marks
      rejected) and the eligibility check (PCM average against category minima,
      exact comparison, nativity exposed not hard-failed). No DB or network imports.
    - `app/engine/` - pure comparability, margin/recency/volatility comparison,
      conflict-year exclusion, banding (Likely/Possible/Ambitious/Hidden/Not enough
      data), structured explanations, shared round ordering (`app/engine/rounds.py`)
      and versioned banding config in `app/config/banding/tnea.json`.
      `methodology_version` is `2026.1-provisional`.
    - `app/services/rules.py` - loads the latest system-wide, non-rejected,
      non-superseded, non-synthetic-in-production TNEA rule per year and exposes
      whether each rule is confirmed.
    - `app/services/predictions.py` - retrieves verified comparable records
      (final verified round per year as the primary comparator, earlier rounds as
      reference), groups by college/course/campus/quota/category, applies preference
      and budget filters, attaches fees, bands, orders and caps the results, and builds
      `not_enough_data` entries.
    - Every prediction carries `rule_not_confirmed` (top level and per item) while a
      rule is unverified or rounding is not explicitly confirmed. No LLM is used on
      this path.
  - **Rule data** - `python -m app.db.seed_tnea_groundwork` seeds the TNEA system and
    examination, official source documents (2024-2026 schedules and procedure,
    2025/2026 brochures), the 2025/2026 cutoff formula/normalisation/inter-se
    merit/minimum eligibility rules (all `pending_review`), the 7 communal category
    codes and the 4 allocation-stream quota codes (all `needs_verification`) and
    ROUND_1/2/3 for 2024-2026. It is idempotent.
  - **Contract** - `scripts/export_openapi.py` writes
    `docs/api/openapi.generated.yaml`; CI fails when it is stale.
  - Migrations `0001_initial_schema`, `0002_schema_audit_fixes`,
    `0003_import_action_and_nullable_audit_actor`,
    `0004_tnea_groundwork_columns`; 593 tests.
- `apps/web` - the Next.js App Router shell (Tailwind design tokens, ESLint,
  Prettier, strict TypeScript) extended only with the generated TypeScript API client
  (`lib/api/generated.ts`, regenerated by `pnpm generate:api`) and its
  `lib/api/client.ts` wrapper. No student UI has been built yet.
- `docs/` - phase docs, decisions, ADRs (including
  `adr/0003-phase-2-api-security-and-contract.md` and
  `adr/0004-phase-3-banding-and-comparators.md`), architecture, data dictionary,
  methodology, backlog and the two OpenAPI files (`openapi.yaml` is the hand-written
  draft; `openapi.generated.yaml` is generated).
- Infrastructure - `docker-compose.yml` (postgres 16 on host port
  `POSTGRES_HOST_PORT`, redis 7, api, worker, web), `Makefile`, `.env.example`,
  `.github/workflows/ci.yml` (API with a Postgres service and OpenAPI stale check, web
  with a generated-client stale check, migrations).

## Running it

Docker:

```powershell
Copy-Item .env.example .env
docker compose up -d
docker compose run --rm api alembic upgrade head   # apply migrations
```

API: <http://localhost:8000> (`/health`, `/api/v1/health`, `/docs`). Web:
<http://localhost:3000>.

Local backend development (Windows PowerShell, from the repository root):

```powershell
docker compose up -d postgres
docker compose exec postgres createdb -U admitiq admitiq_test   # once, if missing

cd apps/api
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -c requirements.lock -e ".[dev]"

$env:TEST_DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq_test"
pytest
ruff check .
ruff format --check .
mypy

# Seed official TNEA reference/rule data into the dev database (idempotent):
$env:DATABASE_URL = "postgresql+psycopg://admitiq:admitiq-local-dev@localhost:55432/admitiq"
python -m app.db.seed_tnea_groundwork --source-dir <dir with the official PDFs>

# No services needed: development defaults, .env ignored, rate limiting off.
python scripts\export_openapi.py
```

Bash equivalents:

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

Note: `.env`'s `DATABASE_URL` uses the compose hostname `postgres`; use `localhost`
and the mapped port when the API runs on the host. The dev machine's local
PostgreSQL owns 5432, so the Compose database is on **55432**. `make test` runs
pytest inside the api container and overrides `TEST_DATABASE_URL` to
`postgres:5432`; host-based pytest runs keep using `localhost:55432`.

## Verification results (last run)

| Check | Result |
|---|---|
| `pytest` (apps/api) | 593 passed |
| `ruff check` | pass |
| `ruff format --check` | pass, 137 files formatted |
| `mypy` | pass, 130 source files |
| `alembic check` | no new upgrade operations |
| `python scripts/export_openapi.py` twice | identical output (stable) |
| Web `pnpm generate:api` / `lint` / `format:check` / `typecheck` / `build` | pass |
| Reviewer audits (Phase 3) | 2 rounds; no blockers; all round-1 and round-2 findings resolved |

## Environment notes (Windows dev machine)

- Python 3.12.10 in `apps/api/.venv`; the API requires `>=3.12,<3.13`.
- Node 26.14.0 and pnpm 12.26.0 are installed, satisfying the web app's engine
  requirement (`.nvmrc`, `docs/adr/0002-node-26.md`).
- The Compose Postgres is published on host port 55432 (`POSTGRES_HOST_PORT`), because
  a local PostgreSQL service owns 5432. Never point tests at 5432.
- `make` is not available; use the PowerShell equivalents in the README.

## Known gaps and deferred work

See `docs/BACKLOG.md` for the full list. Highlights:

- **TNEA quota streams**: the four allocation streams (`GENERAL`, `GOVT_7_5`,
  `VOCATIONAL`, `GOVT_VOCATIONAL`) are seeded `needs_verification` from the official
  schedule headings and await owner confirmation.
- **TNEA round dates** are NULL (each round has several date ranges); decide which
  dates `starts_at`/`ends_at` should hold.
- **TNEA 2024 rules** are not seeded (the 2024 brochure is unavailable on the official
  portal); historical 2024 cutoffs remain usable as records.
- **Special reservation categories** (Ex-servicemen, Persons with benchmark
  disabilities, Eminent sports persons) and the 7.5% government-school preference are
  not modelled; special reservations return "not supported yet".
- **Non-Tamil Nadu State Board** candidates: exact cutoff calculation is not supported
  (the official normalisation is not applied); the API returns a clear problem.
- **Rounding** of the aggregate is not explicitly stated by any official document; the
  published aggregate marks use 3 decimals, so every prediction keeps
  `rule_not_confirmed` until the owner confirms rounding.
- **Admission-system-to-metric mapping** is not enforced: the importer only checks
  that `metric_type` is a known value, not that it belongs to the row's system. No
  official mapping has been supplied, so reviewers must reject mismatched rows until
  one is sourced.
- **JoSAA/CSAB, SRMJEEE and VITEEE** engine modules are not started (owner deferred
  them after TNEA). CSAB will be its own admission system when built.
- **Reference dataset** (`docs/reference/cutoffs.csv`) is still pending; golden tests
  use clearly synthetic fixtures until it is published.
- **Admin UI** for confirming `needs_verification` rules is deferred to Phase 6.
- Compare endpoint, saved colleges, saved predictions and tracker APIs are deferred
  (persistence must land before Phase 7).
- Importer uploads are recorded as `source_documents` rows but the raw file is not yet
  written to storage.
- The web app has only the generated TypeScript API client; the student UI beyond the
  Phase 1 shell is still to be built.
- `fee_structures`/`seat_matrices` natural-key versioning needs a design decision.

## Open questions for the owner

1. Confirm the four TNEA quota streams (and whether `Academic` should stay an alias of
   `GENERAL` and `Govt. School 7.5% Category` of `GOVT_7_5`).
2. Which dates should TNEA round `starts_at`/`ends_at` hold?
3. Provide the TNEA 2024 Information Brochure if 2024 rules are wanted.
4. Provide `docs/reference/cutoffs.csv` when ready for real golden cases.
5. Extraction LLM provider and model remain undecided until Phase 5.
6. Provide the official admission-system-to-metric mapping (for example which metric
   types TNEA, JoSAA, SRMJEEE, VITEEE and NEET may publish) so the importer can reject
   a mismatched row instead of relying on review.

## Next step

Provide the official TNEA college/branch/course list (with official codes) and the
official cutoff documents. Run the README walkthrough: catalog dry run and import,
then cutoff dry run and import, then bulk-approve the import batch. Do not start
JoSAA/CSAB, SRMJEEE, VITEEE or Phase 4 without an explicit instruction.
