# ADR 0003: Phase 2 API security and generated contract

- Status: Accepted
- Date: 2026-12-09
- Deciders: Product owner, engineering coordinator

## Context

Phase 2 adds authentication, rate limiting, admin endpoints, the admission-record
importer and a machine-readable API contract. Several choices were not covered by
earlier documents and need a durable record.

## Decision

### Token verification

Supabase Auth issues access tokens. The API verifies them with PyJWT and pinned
algorithms:

- production: RS256/ES256 against the project JWKS (`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`),
  cached for `AUTH_JWKS_CACHE_SECONDS`;
- development/test: HS256 with `SUPABASE_JWT_SECRET`.

`aud` (default `authenticated`), `iss` (derived from `SUPABASE_URL` unless set) and
`exp` are checked, and only bearer tokens are accepted. The token identifies the
account (`sub`); the role is always read from our `users` row, so a token claim can
never grant admin rights. Production settings reject an HS256 secret at startup.

### Rate limiting

Fixed-window counters with a Redis backend and an in-memory fallback when Redis is
unreachable. One bucket per request: 60/min public, 10/min unauthenticated
attempts on protected paths, 120/min authenticated, 300/min admin (all
configurable). Requests are bucketed by verified token subject when present,
otherwise by client IP; a trusted proxy must forward the real client address in
deployments. Exceeding a bucket returns an RFC 9457 problem with `RateLimit-*`
and `Retry-After` headers.

### Generated OpenAPI contract

`docs/api/openapi.yaml` stays the forward-looking hand-written draft. The actual
contract is generated from the FastAPI app with
`apps/api/scripts/export_openapi.py` into `docs/api/openapi.generated.yaml`, and
the TypeScript client is generated from it. The export needs no running service
(it uses development defaults, ignores `.env`, and disables rate limiting), so CI
can regenerate it and fail on any diff.

### Importer verification policy

CSV/XLSX admission-record imports always create `pending_review` rows with
`extraction_method=manual`, even from tier 1/2 sources, and log one `import`
verification entry per row. The source tier comes from the `data_sources`
registry, never from the uploaded file; duplicates are skipped and different
values under the same natural key open a `data_conflicts` row instead of
overwriting history.

## Consequences

- No secret is required for the API to build or export its schema.
- A stale generated contract or client fails CI instead of drifting silently.
- Imported data cannot reach students before an admin or reviewer approves it.
