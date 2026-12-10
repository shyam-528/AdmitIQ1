# AdmitIQ methodology

Status: Phase 3 implementation (TNEA). The comparison and banding method is
implemented for TNEA in `apps/api/app/engine`; the thresholds are provisional
versioned configuration (`apps/api/app/config/banding/tnea.json`, methodology
version `2026.1-provisional`) and are calibrated in Phase 8 against the owner's
reference dataset. Nothing here is an admission probability - results are
guidance, not guarantees.

The engine's invariants are checked by property tests using Hypothesis (monotonicity
of bands in the student value, determinism, stable ordering), in addition to
hand-picked golden cases.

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
  reference only. A counselling round only counts as final when its own
  `verification_status` is `auto_verified` or `approved`; a pending, rejected or
  superseded round never defines the comparator. Records are matched to the final
  round through `counselling_round_id` when they carry one, and by round code
  otherwise.
- A year whose final-round records disagree on the closing value is a conflict, not a
  choice: the year is excluded from the margins (it stays in the reference list) and
  the result carries a `data_conflict` flag. If every year conflicts, the course is
  listed as not enough data instead of being banded.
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
- **Not enough data**: no comparable verified records, or every comparable year is a
  conflict. The course is listed separately with the context that was found and never
  assigned a band.

## Versioning and staleness

The methodology is versioned. Saved predictions store the methodology version and are
flagged when newer verified data exists, so a student can see that a saved shortlist
may be out of date and re-run it.

## Disclosure

Every result shows the year, category, quota, round, metric type and source behind each
comparison, plus a disclaimer and a link to this document.

## Phase 3 implementation notes (TNEA)

- Rules are versioned `eligibility_rules` rows. Only system-wide rules
  (`college_id` and `course_id` NULL) whose status is `pending_review`,
  `approved` or `auto_verified` are loaded - a rejected or superseded version
  is never used, even when newer - and synthetic rules are excluded when
  `ENV=production`. The latest visible row for the examination year wins; a
  rule counts as confirmed only when it is `approved` or `auto_verified`.
  Until the owner confirms the seeded TNEA rules, every response carries
  `rule_not_confirmed` at the top level and as a per-result quality flag.
- TNEA 2024 rules are intentionally not seeded (the 2024 brochure is not
  available on the official portal). A 2024 request returns the
  `tnea-rule-not-available` problem. Historical 2024 cutoffs remain usable as
  published admission records, but the student calculation always uses the
  requested year's rule.
- Only Tamil Nadu State Board marks are accepted: exact cutoff calculation for
  other boards needs the official normalisation rule, which AdmitIQ does not
  apply (it never normalises or guesses). Special reservation categories
  (Ex-servicemen, Persons with benchmark disabilities, Eminent sports persons)
  are not supported yet.
- Records are compared only within the same system, metric type
  (`TNEA_CUTOFF_MARK`), category and quota. Quota is an allocation stream and
  is used for grouping only: two quotas are never merged. The four TNEA streams
  (GENERAL, GOVT_7_5, VOCATIONAL, GOVT_VOCATIONAL) are seeded
  `needs_verification` awaiting owner approval. The final counselling round
  per year is the highest *verified* round code in `counselling_rounds`
  (ordered by `app.engine.rounds.round_sort_key`); earlier rounds are returned
  as reference and never feed a band.
- When a year has no verified final-round record but the group still has other
  comparable years, the year is not silently dropped: the result carries the
  `coverage_gap` flag and the response a notice naming the years.
- The cutoff is displayed with the published aggregate's three decimals
  (`cutoff_display`) but compared at full precision. The stored rule does not
  explicitly confirm rounding, so `rounding_confirmed` is false and
  `rule_not_confirmed` stays true even when every stored rule is approved.
  `format_cutoff` is display only and never feeds a comparison or an
  eligibility decision.
- The cutoff formula's `subject_maxima` is stored for audit only: it is the raw
  subject maximum before board normalisation, while inputs are already
  normalised marks out of 100 validated against `normalised_subject_max`.
- Every response cites the rule sources (document URL, page, verified date), the
  stored normalisation rule and a `methodology_url`.
- Unbanded entries carry the context that was found: metric type, years, rounds
  and source URLs, so "not enough data" is actionable. A course with no
  verified record at all is listed with empty context.
- The provisional TNEA thresholds are the ones in
  `app/config/banding/tnea.json` (methodology version `2026.1-provisional`):
  Likely needs a +5 point latest margin and no earlier year worse than -2,
  Possible covers -5, Ambitious -15, and volatility is flagged above a
  10-point spread. They are calibrated in Phase 8.

  Each value is an uncalibrated placeholder pending Phase 8:
  - `likely_margin` +5: a small cushion above the closing value before Likely;
  - `likely_earlier_tolerance` -2: an earlier year may trail this far without counting as weak;
  - `max_earlier_weak_years` 0: Likely tolerates no weak earlier year;
  - `possible_band` -5: the deficit still shown as Possible;
  - `ambitious_limit` -15: the deficit before a course is hidden;
  - `recency_weights` 1.0/0.6/0.3: the latest year dominates, older years decay;
  - `volatility_threshold` 10: the spread that triggers the volatility flag.

## Open numeric parameters (calibrated in Phase 8)

- Likely margin threshold and the "not worse in most earlier years" tolerance.
- Possible band width around the closing value.
- Ambitious limit beyond which results are hidden.
- Recency weights and the volatility threshold.
- Per-system overrides, since rank scales differ between examinations.

The two-year minimum for Likely is fixed by the comparability rules above, not a
calibrated parameter.
