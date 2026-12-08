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

- `docs/REQUIREMENTS.md` is still empty; `AGENTS.md` + phase files are authoritative
  for now (see `docs/adr/0001-requirements-source.md`).
- `make` is unavailable on the Windows dev machine; PowerShell equivalents are in the
  README.
