# Backlog

Work agreed but not yet built, with the reason it is deferred.

## Required backend work before Phase 7

The student-facing persistence APIs are part of the product brief but are not in the
Phase 2 file, so they are deferred - and must be finished before Phase 7 starts.

- [ ] **Saved colleges API** - authenticated CRUD over `saved_colleges` (save, list,
      remove), with tests and permission checks.
- [ ] **Saved predictions API** - authenticated persistence of prediction results over
      `saved_predictions`, storing the methodology version and flagging when newer
      verified data exists.
- [ ] **Tracker API** - authenticated CRUD over `tracker_items` (counselling deadlines,
      rounds, status), with tests.

Each needs: request/response schemas, OpenAPI entries, the generated TypeScript client
regenerated, and permission-failure tests.

## Other known gaps

- `docs/REQUIREMENTS.md` holds only the owner's short decisions list; `AGENTS.md` +
  phase files remain authoritative for scope (see `docs/adr/0001-requirements-source.md`).
- `make` is unavailable on the Windows dev machine; PowerShell equivalents are in the
  README.
- Web unit tests (Vitest + Testing Library) and Playwright end-to-end tests are not set
  up yet; deferred until the web app has real UI logic in Phase 2+ (Prettier and ESLint
  gates are in CI now).
- `fee_structures` and `seat_matrices` have no uniqueness on their natural keys: a
  versioning design is needed first (for example a current-version flag plus a partial
  unique index), so a superseded and a current row can coexist without duplicates.
- Admin role split for the new OpenAPI admin endpoints (conflicts, gaps, audit logs,
  source-document upload) is a draft assumption in `docs/api/openapi.yaml` and needs
  owner confirmation.
- `SRMJEEE_SCORE` and `VITEEE_SCORE` metric types do not exist yet: the SRM/VIT form
  accepts a rank or a score discriminator (flagged `needs_verification`), but score
  answers cannot be compared until the official score metric is sourced and added to
  the `metric_type` enum with a migration.
