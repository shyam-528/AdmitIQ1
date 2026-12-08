# Decisions to settle before Phase 1

- Auth (Supabase Auth or self-managed JWT): Supabase Auth, email + password (env placeholders until a project is provided)
- Accounts at launch, or guest mode first: guest mode first, accounts optional (accepted assumption)
- Search API (Tavily or Brave): pending (needed in Phase 5)
- Extraction LLM provider and model: undecided until Phase 5
- Python hosting: pending (deployment only)
- Raw document storage: local disk in development, private Supabase Storage in production
- First coverage (systems and years): TNEA, then JoSAA; 2024-2026
- Reference dataset location (20-30 hand-checked official values): pending (Phase 3/8)

# Technical defaults settled

- Frontend: pnpm, Node 26 LTS (see docs/adr/0002-node-26.md)
- Database: PostgreSQL 16
- CI: GitHub Actions
- Wireframes: ASCII markdown
- Python: 3.12+ (ruff + mypy), FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic
