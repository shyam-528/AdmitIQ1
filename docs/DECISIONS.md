# Decisions to settle before Phase 1

- Auth (Supabase Auth or self-managed JWT): Supabase Auth, email + password (env placeholders until a project is provided)
- Accounts at launch, or guest mode first: guest mode first, accounts optional (accepted assumption)
- Search API (Tavily or Brave): Tavily
- Extraction LLM provider and model: undecided until Phase 5
- Python hosting: Render
- Raw document storage: local disk in development, private Supabase Storage in production
- First coverage (systems and years): TNEA, then JoSAA; 2024-2026
- Reference dataset location (20-30 hand-checked official values): pending (Phase 3/8)

# Technical defaults settled

- Python dependencies: locked in `apps/api/requirements.lock` with uv's
  universal resolver and installed with `pip -c` (see docs/adr/0006-python-dependency-locking.md)
- Line endings: LF in every checkout, enforced by `.gitattributes`
- Frontend: pnpm, Node 26 LTS (see docs/adr/0002-node-26.md)
- Database: PostgreSQL 16
- CI: GitHub Actions
- Wireframes: ASCII markdown
- Python: 3.12+ (ruff + mypy), FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic

# Phase 2 settled choices

- Auth verification: Supabase-issued JWTs, verified with pinned algorithms only
  (RS256/ES256 through the project JWKS in production, HS256 shared secret in
  development and test only). Production refuses to start with an HS256 secret.
- Tokens: bearer tokens only (`Authorization: Bearer <token>`); the account role
  always comes from the `users` table, never from token claims.
- Rate limiting: fixed-window buckets per minute, all configurable -
  60 public, 10 auth attempts, 120 authenticated, 300 admin.
- Imports: every imported admission record stays `pending_review`, regardless of
  the source tier or extraction method.
- Admin bootstrap: `python -m app.cli set-role --email <email> --role <role>` is the
  only way to grant the first admin/reviewer role; each change is audited in
  `admin_audit_logs` with no authenticated actor.
- API contract: the OpenAPI schema is generated from the FastAPI app
  (`docs/api/openapi.generated.yaml`) and the frontend client is generated from
  it; CI fails when the committed file is stale.
- Compare endpoint: deferred (see `docs/BACKLOG.md`).
- Saved colleges, saved predictions and tracker APIs: deferred to before Phase 7
  (see `docs/BACKLOG.md`).

# Phase 3 rule-sourcing settled choices (TNEA groundwork)

- Official rules are stored as versioned `eligibility_rules` rows with
  `source_document_id`, `source_page` and `verification_status = pending_review`.
  They stay pending until the owner confirms the official notification; there is
  no separate `needs_verification` column because `pending_review` is that state.
- Calculators stay pure: rules are passed in as plain data (the JSONB
  `rule_value`), never fetched from the database or the network inside the
  calculator.
- Category and counselling-round codes seeded from official documents stay
  `needs_verification`/`pending_review` until confirmed.
- Only documents published by `tneaonline.org` are used. The 2024 Information
  Brochure is not available there, so only the 2025 and 2026 cutoff-formula
  rules are seeded - never from memory or a third-party mirror.
- The four TNEA allocation streams (GENERAL, GOVT_7_5, VOCATIONAL,
  GOVT_VOCATIONAL) are seeded from the 2026 counselling schedule with the exact
  table-heading wording, marked `needs_verification` until the owner confirms
  them.
- `category_codes` and `quota_codes` carry provenance (`source_document_id`,
  `source_page`) and a `needs_verification` flag; raw labels stay in `aliases`
  and the official reservation percentage is recorded in `description`.

# Phase 3 rule-sourcing settled choices (JoSAA groundwork)

- `JOSAA` is the admission system ("Joint Seat Allocation Authority") with one
  `JEE` examination ("JEE (Main and Advanced)"); CSAB is deferred to its own
  system once its rules are sourced.
- `josaa.nic.in` is the tier-1 official authority source (crawl allowed,
  static fetch). The 2026 Business Rules PDF is archived privately under
  `var/storage/josaa/2026/<sha256 prefix>/` and registered as one
  `source_documents` row with its SHA-256.
- JoSAA `category_codes` are the ten Program-Sections printed in Clause 9
  (`OPEN` is the open seat category) and `quota_codes` are `AI`, `HS` and
  `OS`. All stay `needs_verification` until the owner confirms them.
- JoSAA rules keep the same contract as TNEA: versioned
  `eligibility_rules` rows, `pending_review`, `manual` extraction, with the
  PDF page and printed page recorded in `source_page`.

# Phase 4 settled choices (NEET UG: MCC and Tamil Nadu)

See `docs/adr/0005-phase-4-medical-systems-ranks-and-derivation.md`.

- MCC and Tamil Nadu are separate `admission_systems`; each state authority will
  be its own system too. Comparators never cross systems.
- Fetch from `tnmedicalselection.net`; `tnmedicalselection.org` is recorded as
  the address printed in the prospectus but is not used for fetching.
- Tamil Nadu matching: prefer the state General Rank (new optional input);
  7.5% students enter their 7.5% rank separately; marks-only falls back to
  `T.MARK` as a separate metric, never "Likely", with an exam-difficulty
  warning. NEET AIR is never used for Tamil Nadu matching, and an AIR is never
  compared with a state rank or a 7.5% rank.
- Privacy: candidate names and application numbers are never stored, including
  in raw JSONB; candidates are followed by rank within the same year and rank
  list. Source PDFs stay private and are never committed.
- Closing ranks are derived from allotment lists, and only when all rounds for
  a year are present; otherwise an incomplete round snapshot is stored and
  never banded. The round of the 12.10.2026 list is confirmed from the schedule,
  never guessed. Vacated seats that are not re-allotted are flagged.
- MCC: structure only until official files are uploaded; results show
  "data not available".
- Optional PwD, gender and 7.5% Government School fields stay
  `needs_verification`; when not given, those seats are excluded with a notice.
  Minority and NRI seats are "not supported yet".
- Bond/service conditions are versioned `eligibility_rules` with source and
  page, not a new table.
- Years 2024-2026; missing years and rounds are reported as gaps.
- Golden data stays synthetic until the owner's hand-checked rows arrive.

# Phase 3 prediction choices (TNEA)

See `docs/adr/0004-phase-3-banding-and-comparators.md`.

- Banding thresholds are provisional (`2026.1-provisional`) and calibrated in
  Phase 8; they are versioned configuration, never code constants.
- Final-round selection: the highest *verified* counselling round per year,
  matched to records by `counselling_round_id` when present and by round code
  otherwise. Pending/rejected/superseded rounds never define the comparator.
- Quota grouping: quota is an allocation stream used for grouping only; groups
  are never merged. The four TNEA streams are seeded `needs_verification`
  awaiting owner approval.
- Rounding: the official rounding rule is unconfirmed, so `rounding_confirmed`
  is false and `rule_not_confirmed` stays true; the displayed cutoff uses the
  published three decimals for display only.

# Phase 6 groundwork settled choices (import review)

See `docs/adr/0007-source-registry-domain-suffix.md` and
`docs/adr/0008-official-college-course-imports.md`.

- Source registry matching: a URL host matches a `data_sources.domain` when it is
  the domain itself or ends with `.` plus the domain (dot boundary), after
  lower-casing and stripping one trailing dot. The longest matching registration
  wins and its `is_active`/`source_type` still apply, so an inactive specific
  source is not rescued by an active parent. Lookalike hosts are rejected.
- Imported admission records are reviewed through
  `/api/v1/admin/admission-records`: list/read, one approve/reject decision, and
  batch approval keyed by the import `batch_id`. Rejecting requires a reason and
  resolves every open `data_conflicts` row that involves the record. A natural
  key with a competing non-rejected value cannot be approved; an admin must
  reject the competing value first.
- Batch approval is a dry run unless `dry_run=false`. It never approves rejected,
  superseded, already approved, auto-verified, tier 3, inactive-source or
  competing-value records, and writes one batch-level audit entry.
- Official colleges, branches and courses are loaded through
  `/api/v1/admin/imports/colleges-courses` from `college_code`, `college_name`,
  `course_code`, `course_name`, `branch_code`, `branch_name`, `source_url` and
  `source_type`. Codes are used verbatim and never generated from names. The
  loader is create-only: an existing row with a different name, branch or active
  state is reported, never overwritten. Only active tier 1/2 sources populate the
  catalog; `dry_run=true` writes nothing. Catalog rows are descriptive reference
  data and the admin import is their verification; `last_verified_at` records
  when the official file was checked (ADR 0008).
- Admission-record approval also requires an active tier 1 or tier 2 source. A
  record from a tier 3 or inactive source can be imported as a lead but is never
  approved; the prediction query excludes those sources as well, while the review
  list still shows them so a reviewer can reject them.
- Open question: admission-system-to-metric compatibility. The importer checks
  only that `metric_type` is a known enum value, not that it belongs to the row's
  admission system. No official mapping has been supplied, so it is not
  hard-coded; reviewers must reject mismatched rows until the owner provides one
  (see `docs/BACKLOG.md`).

