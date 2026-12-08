# AdmitIQ methodology

Status: Phase 1 draft. It describes the comparison and banding method at a conceptual
level. Numeric thresholds are deliberately not set yet: they are versioned
configuration per admission system and metric type, will be proposed with reasoning,
and are calibrated in Phase 8 against the owner's reference dataset. Nothing here is an
admission probability - results are guidance, not guarantees.

## Inputs

- The admission system and exam year, chosen by the student.
- The student's result in that system's metric: TNEA cutoff marks (calculated by the
  backend from the versioned official rule - the student never types a cutoff), JEE
  percentile/rank, SRMJEEE or VITEEE rank or score, NEET score and All India Rank.
- Category, category rank where the system uses it, quota, round and counselling
  authority where applicable.
- Preferences and filters: branches, districts/states, college type, budget,
  government/private/deemed preference, domicile.
- The pathway form definition (`GET /api/v1/pathways/{id}/form-schema`) decides which
  of these are asked; no other input is collected.

## Comparability (hard rules)

- Only records with the same admission system, metric type, category, quota and round
  are compared. A TNEA cutoff mark, a JEE rank and a NEET rank are never mixed.
- Only `auto_verified` and `approved` records are used.
- Lower is better for ranks; higher is better for marks, percentiles and scores.
- The final-round closing value is the primary comparator; earlier rounds are shown as
  reference only.
- Unknown values are never estimated, interpolated or filled in.

## Steps

Each step is its own testable module in the engine:

1. Identify the admission system and year.
2. Compute derived parameters (for example the TNEA cutoff from the official rule).
3. Check basic eligibility.
4. Retrieve comparable historical records.
5. Compare: compute the margin against each available year (a percentage for ranks,
   points for marks), weighting recent years more. Flag volatility when years disagree
   strongly.
6. Apply preference and budget filters. Missing fee data never removes a college; it is
   shown with "fee not available".
7. Rank and band.
8. Build the explanation: band, margin, the exact records used (IDs, year, round, quota,
   category, metric type, source links), fee, matched preferences, data-quality flags
   and last-verified date.

## Band definitions (conceptual)

- **Likely**: comfortably better than the closing value in the latest year and not
  worse in most earlier years. Requires at least two comparable years.
- **Possible**: within the configured band of the closing value. With only one
  comparable year the result is capped at Possible and shown with a limited-data flag.
- **Ambitious**: more demanding than the student result, up to a configured limit;
  beyond that limit it is hidden by default.
- **Not enough data**: no comparable verified records. The course is listed separately
  and never assigned a band.

## Versioning and staleness

The methodology is versioned. Saved predictions store the methodology version and are
flagged when newer verified data exists, so a student can see that a saved shortlist
may be out of date and re-run it.

## Disclosure

Every result shows the year, category, quota, round, metric type and source behind each
comparison, plus a disclaimer and a link to this document.

## Open numeric parameters (calibrated in Phase 8)

- Likely margin threshold and the "not worse in most earlier years" tolerance.
- Possible band width around the closing value.
- Ambitious limit beyond which results are hidden.
- Recency weights and the volatility threshold.
- Per-system overrides, since rank scales differ between examinations.

The two-year minimum for Likely is fixed by the comparability rules above, not a
calibrated parameter.
