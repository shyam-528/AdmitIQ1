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

