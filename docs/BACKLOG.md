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

- **Compare endpoint** - comparing up to four colleges (fees, courses, location,
  facilities, placements, requirements) is in the product brief but not in the Phase 2
  file. Deferred until the frontend comparison screen exists.
- Admission-record and college/course importer uploads are not archived yet: each import
  records a `source_documents` row (URL, SHA-256, MIME type, size) but does not write the
  uploaded CSV/XLSX to storage, so the raw file cannot be re-read later. Archive uploads
  once the raw-document storage step lands.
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
- **`app/db` global engine settings** - `app/db/session.py` builds its engine from the
  process-wide cached `get_settings()`, not from the `Settings` an app instance was
  created with. Tests override `get_db`, so this only matters for multi-app processes;
  revisit when a second app instance or a worker with different settings lands.
- **Official admission-system-to-metric mapping** - the importer validates that
  `metric_type` is a known enum value but not that it belongs to the row's
  admission system, so a TNEA row could carry `JOSAA_CLOSING_RANK`. No official
  mapping has been supplied, so none is hard-coded. Until the owner provides one,
  reviewers must reject mismatched rows and the prediction engine reads only the
  metric it was built for. Add the mapping to versioned rule data when sourced.
- **Catalog courses are system-agnostic** - the college/course importer creates
  `Course` rows without `admission_system_id`, and the prediction's
  "courses without records" list treats NULL as matching every system. Harmless
  while TNEA is the only system; assign a system (or define the matching rule)
  before a second system's catalog exists.
- **Catalog source document outside the row savepoint** - the college/course
  importer creates the shared `source_documents` row before the per-row
  savepoint (the admission importer does the same), so a row that later fails at
  the database level can leave an unused document. Clean up when the raw-document
  storage step lands.
- **Cross-field admission-record checks** - the importer deliberately does not compare
  `opening_value` with `closing_value`: whether opening should be better or worse
  depends on the metric type (ranks are lower-is-better, marks higher-is-better), so
  the check waits for per-metric rules.
- **Admin UI to flag/confirm needs_verification rules (Phase 6)** - seeded category,
  quota and rule rows stay `needs_verification`/`pending_review` until an admin
  confirms them; the review UI does not exist yet.
- **TNEA quota codes** - the four allocation streams (GENERAL, GOVT_7_5,
  VOCATIONAL, GOVT_VOCATIONAL) are now seeded `needs_verification` from the 2026
  counselling schedule; they await owner confirmation.
- **TNEA 2024 Information Brochure** - not available on the official portal (403);
  the owner must provide it before any 2024 TNEA rules are seeded. No third-party
  mirror is used.
- **Special reservation and 7.5% government-school preference** - decide how the
  special reservation categories (Ex-servicemen, Persons with benchmark
  disabilities, Eminent sports persons) and the 7.5% government-school preference
  are represented in category/quota codes. Out of scope for the Phase 3 TNEA
  prediction API: these categories are rejected with
  `urn:admitiq:problem:not-supported-yet`; only the seven communal categories are
  accepted until the rules are sourced.
- **Non-negative opening/closing values** - `admission_records.opening_value` and
  `closing_value` have no database check constraint yet. The engine rejects a
  negative *closing* value at read time (422 `tnea-record-invalid`);
  `opening_value` is not checked today. A
  `CHECK (opening_value IS NULL OR opening_value >= 0)` (and the same for
  closing) needs a migration from the data agent.
- **Counselling round dates** - `counselling_rounds.starts_at`/`ends_at` stay NULL:
  each official round table lists several distinct ranges (choice filling,
  tentative allotment, confirmation, provisional allotment, upward movement,
  joining). Fill them once the owner confirms which range a round means, or
  model the sub-events separately.
- **JoSAA 2024/2025 business rules** - only the 2026 Business Rules are seeded
  (rules, categories, quotas). Archived 2024/2025 rules are not seeded yet;
  fetch them from the official portal when they are needed for historic
  rounds/categories.
- **CSAB** - deliberately not created yet: JoSAA's business rules defer CSAB
  special rounds, NEUT and supernumerary counselling to `csab.nic.in`. Model
  CSAB as its own admission system once its official rules are sourced.
- **PwD and gender inputs** - the JoSAA seat categories include PwD variants
  (OPEN-PwD, GEN-EWS-PwD, OBC-NCL-PwD, SC-PwD, ST-PwD) and seat allocation
  uses Gender-Neutral/Female-Only pools, but the student form collects neither
  a PwD flag nor gender, so those categories cannot be matched yet.
- **JoSAA rank comparability across years** - the 2026 Business Rules define no
  rank-list normalisation: JEE ranks are year-specific and must not be
  compared across years without an official conversion rule. Until one is
  sourced, cross-year JoSAA comparisons stay flagged not comparable.
