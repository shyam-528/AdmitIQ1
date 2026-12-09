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

