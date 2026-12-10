# ADR 0004: Phase 3 banding and comparators

- Status: Proposed
- Date: 2026-12-10
- Deciders: Product owner, engineering coordinator

## Context

Phase 3 delivers the deterministic TNEA prediction engine. Three choices were
not settled by earlier documents: which historical value to compare against,
how quotas are treated, and how the unconfirmed official rounding rule is
reported. The banding thresholds also exist as numbers without a recorded
status.

## Decision

### Final-round comparator

The primary comparator is the final counselling round of each year: the
highest round code among `counselling_rounds` rows whose
`verification_status` is `auto_verified` or `approved`, ordered by
`app.engine.rounds.round_sort_key` (a trailing number compares numerically, so
round 10 comes after round 2). Pending, rejected and superseded rounds are
never used. Admission records are matched to that round through
`counselling_round_id` when they carry one, and by `round_code` otherwise.
Earlier rounds are returned as reference only.

A year with no verified final-round record is not silently dropped: it is
excluded from the comparison, the result carries a `coverage_gap` flag and the
response a notice naming the year. If two final-round records for a year
disagree on the closing value, the year is a `data_conflict`: it is excluded
from the margins and, when no year remains, the course is listed as not enough
data instead of being banded.

### Quota grouping

Quota is an allocation stream, not a comparable metric: records are grouped by
quota and groups are never merged, because a General-quota closing value says
nothing about a Scheduled-Caste quota seat. The TNEA documents contain no
official quota code list, so no quota codes are asserted and the list awaits
owner approval (see `docs/BACKLOG.md`).

### Rounding

The official TNEA rounding rule is not confirmed - the brochure does not state
one, while the published aggregate has three decimals. The cutoff is therefore
never rounded for comparison: `format_cutoff` produces a display-only
three-decimal string, `rounding_confirmed` is exposed in the response, and
`rule_not_confirmed` stays true while the stored rule does not explicitly
confirm rounding, even when every stored rule is approved.

### Provisional thresholds

The TNEA banding thresholds in `apps/api/app/config/banding/tnea.json`
(methodology version `2026.1-provisional`) are provisional:

- Likely: latest margin at least +5 points, no earlier year worse than -2,
  at least two comparable years;
- Possible: latest margin at least -5;
- Ambitious: latest margin at least -15;
- beyond -15: hidden;
- volatility flagged above a 10-point spread.

Each value is an uncalibrated placeholder pending Phase 8:
- +5 Likely cushion: a small positive buffer above the closing value before Likely;
- -2 earlier-year tolerance: an earlier year may trail this far without counting as weak;
- 0 weak years allowed: Likely tolerates no weak earlier year;
- -5 Possible: the deficit still shown as Possible;
- -15 Ambitious limit: the deficit before a course is hidden;
- recency weights 1.0/0.6/0.3: the latest year dominates, older years decay;
- 10-point volatility: the spread that triggers the volatility flag.

They are calibrated in Phase 8 against the owner's reference dataset and may
change; the versioned configuration file and methodology version record which
values produced a saved result.

## Consequences

- A student sees only comparisons anchored to a verified final round.
- Conflicting or missing years are visible as flags and notices, never guessed.
- The rounded cutoff cannot leak into a decision.
- Threshold changes are configuration and methodology-version changes, not
  code changes.
