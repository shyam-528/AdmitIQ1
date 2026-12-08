# ADR 0001: Requirements source for the first phases

- Status: Accepted
- Date: 2026-12-08
- Deciders: Product owner, engineering coordinator

## Context

`docs/REQUIREMENTS.md` exists but is empty. The owner has confirmed there are no
separate requirements for now. The project brief (`AGENTS.md`) and the per-phase
files in `docs/phases/` already describe what must be built, and guessing extra
scope would violate the "don't invent domain facts or features" rule.

## Decision

Until `docs/REQUIREMENTS.md` is populated, `AGENTS.md` and the relevant
`docs/phases/phase-*.md` file are the authoritative requirements for each phase.
No feature is added beyond what those documents ask for. If the two conflict or
something important is unspecified, work stops and the owner is asked.

## Consequences

- Phase scope is read from the phase file, engineering rules from `AGENTS.md`.
- Open questions are collected and sent to the owner instead of being guessed.
- When `docs/REQUIREMENTS.md` is written later, it takes precedence and this ADR
  is superseded.

## Update (2026-12-08)

`docs/REQUIREMENTS.md` now contains the owner's short decisions list (auth, guest
mode, search API, hosting, storage, first coverage). Where it speaks it takes
precedence over this ADR; for everything it does not cover, `AGENTS.md` and the
phase file remain authoritative.
