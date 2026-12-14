# ADR 0008: Official college and course imports

- Status: Accepted
- Date: 2026-12-14
- Deciders: Product owner, engineering coordinator

## Context

TNEA admission records point at a college code and a course code, so the
catalog has to exist before any cutoff row can be imported. Creating the
official list through the single-row admin endpoints would be slow and easy to
mistype, and generating codes from names would break the natural key that the
prediction engine and every imported record rely on.

The uploaded list is also the first place where a source can publish descriptive
catalog rows directly: unlike admission records, colleges and courses have no
`pending_review` state. The import therefore has to be strict about both the
codes and the source.

## Decision

- Add `POST /api/v1/admin/imports/colleges-courses`, admin-only, accepting the
  same CSV/XLSX upload limits as the admission importer (5 MB, 5000 rows).
- Required columns: `college_code`, `college_name`, `course_code`,
  `course_name`, `branch_code`, `branch_name`, `source_url`, `source_type`.
  Codes are used verbatim. A missing code rejects the row; a code is never
  generated from a name and a name never matches an existing row.
- The loader is create-only. It creates a missing college, branch and course,
  reuses an existing row when every supplied value matches, and rejects a row
  whose existing college, branch or course has a different name, belongs to a
  different branch, or is inactive. An admin resolves those cases through the
  normal college/course endpoints; the importer never overwrites descriptive
  data.
- The source URL is matched against `data_sources` with the ADR 0007
  dot-boundary policy, and the registered `source_type` must match the file.
  Only active tier 1 or tier 2 sources may populate the catalog; tier 3 sources
  only suggest leads.
- Each created college and course stores the import's `source_documents` row and
  `last_verified_at`. New rows are not synthetic.
- `dry_run=true` performs every validation and reports exactly what a real run
  would create, but writes nothing, including no source document.
- One row describes one course offering, so a file with several courses for the
  same college repeats the college and branch columns. Within one file, a
  repeated code with different values is rejected as a conflicting duplicate.
- No database migration is required.

## Verification and public visibility

Colleges, branches and courses are descriptive reference data: they do not carry
a measured admission figure and the model has no `verification_status` column
for them. The admin import is the verification action. Only an admin may run it,
only from an active tier 1/2 source, every created college and course stores the
source document, and `last_verified_at` records when the admin checked that
official file. This is the documented exception to the Phase 2 acceptance line
"public endpoints never return unverified records": that line governs sourced
*measured* rows, which carry a `VerificationStatus` and stay hidden until
`auto_verified`/`approved`. A tier 3 source can neither populate the catalog nor
be approved as an admission record.

## Consequences

- The official TNEA college and branch codes can be loaded in one reviewed file
  before any cutoff import, without inventing identifiers.
- Re-running the same official list is idempotent: every row is reported as a
  duplicate and nothing changes.
- A legitimate rename (for example a college changing its name) needs an
  explicit admin edit or a future versioned update path; this loader will not
  silently apply it.
- Catalog uploads are not archived in document storage yet, matching the
  existing admission-importer backlog item; only the source document metadata
  and SHA-256 are stored.

## Alternatives considered

- Generate codes from names: rejected because admission records, cutoffs and
  student results all depend on the official code and a generated code would
  never match the authority's list.
- Update existing rows in place when the file disagrees: rejected because it
  would silently rewrite provenance-bearing catalog data and could detach
  courses from their branch.
- Allow tier 3 sources for convenience: rejected because the catalog becomes
  visible to students without admission-record review, and tier 3 sources may
  only produce leads.
