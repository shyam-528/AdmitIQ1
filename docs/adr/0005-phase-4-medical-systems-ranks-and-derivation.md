# ADR 0005: Phase 4 medical admissions - systems, ranks, privacy and derived closing ranks

- Status: Proposed (owner decisions recorded; MCC part waits for official documents)
- Date: 2026-12-11
- Deciders: Product owner, engineering coordinator

## Context

Phase 4 adds NEET UG through MCC All India Quota counselling and state
counselling, modelled as separate counselling systems. Unlike TNEA, the real
result files are candidate-level allotment lists that publish ranks and marks,
not closing values. MCC's site blocks automated access, and the Tamil Nadu
Selection Committee site disallows the path where current-year result PDFs
live, so source documents must be supplied by the owner.

## Evidence inspected

- Tamil Nadu MBBS/BDS prospectuses for the 2024-25 and 2025-26 sessions,
  fetched from the allowed `tnmedicalselection.net/archives` path.
- Tamil Nadu 2026-27 provisional allotted lists (GQ92.5, GQ7.5 and MQ) dated
  12.10.2026, hosted on the official CDN and linked from the official site.
- MCC result files: **not inspected** - `mcc.nic.in` returns HTTP 403 to
  automated requests.

The Tamil Nadu allotment lists print, per candidate:
`SNO GRANK APP. NO NAME COMMUNITY T.MARK ALLOTTED FROM ALLOTTED TO [CATEGORY] Status`.
There is no NEET All India Rank column. The 7.5% list restarts `GRANK` at 1.

## Decision

### 1. Counselling systems are separate admission systems

- MCC and Tamil Nadu are distinct `admission_systems` rows, each with its own
  NEET examination row. Every state authority is its own system as well.
- Comparators never cross systems: a record is only compared inside one
  admission system, metric type, category, quota and round.
- MCC has structure only until the owner uploads official files: no source
  documents, categories, quotas, rounds or records. Its results are reported
  as "data not available", never as an empty shortlist.

### 2. Official domain

- Fetch from `tnmedicalselection.net`.
- `www.tnmedicalselection.org` is the address printed in the prospectus and
  site footer; it is recorded as the printed address, but it only serves the
  homepage (application pages return 404), so it is not used for fetching.
- `tnmedicalselection.net/robots.txt` disallows `/news`, where the current
  MBBS/BDS prospectus, rank lists and allotment lists are published. Those
  documents come from the owner. `/archives` is allowed and was used.

### 3. Ranks (owner-approved matching rules)

- Tamil Nadu publishes a State Merit List ("Common Rank List") based on NEET
  UG marks, not NEET AIR. Allotment lists show the state General Rank
  (`GRANK`), NEET total marks (`T.MARK`) and community label.
- The 7.5% Government School list and the special-category lists (PwD,
  Ex-servicemen, Sports) are separate rank lists on separate rank scales.
- MCC's published rank is unknown until its files are uploaded.
- Student matching:
  - Prefer the Tamil Nadu state General Rank (a new optional input).
  - 7.5% students enter their 7.5% rank separately.
  - If only NEET marks are given, compare `T.MARK` as a separate metric, never
    show "Likely", and warn that marks vary with exam difficulty each year.
  - NEET AIR is never used for Tamil Nadu matching.
  - An All India Rank is never compared with a state rank or a 7.5% rank.

### 4. Privacy

- Candidate names and application numbers are never stored, including in the
  raw JSONB row of an admission record.
- To follow a candidate across rounds, use their rank within the same year and
  the same rank list.
- Source PDFs are kept in private storage (`var/` is git-ignored) and are never
  committed to Git or served publicly.

### 5. Closing ranks are derived from allotment lists

- Allotment lists publish rank and marks per allotted candidate, not closing
  ranks. Opening and closing values are derived per
  `(system, year, round, college, course, quota, seat category)` bucket:
  opening is the best rank, closing is the worst rank.
- The primary comparator is the final allotment ledger: each candidate's last
  allotment across round documents, so an upgraded candidate's earlier seat is
  not counted twice. Earlier round snapshots stay reference-only.
- A final closing rank is derived **only when all rounds for that year are
  present**. Otherwise the round snapshot is stored labelled incomplete and is
  never used for banding.
- The round of the 12.10.2026 list is **not guessed**: it is confirmed from
  the counselling schedule before import.
- If a seat is vacated and not re-allotted, the bucket is flagged; the resigned
  candidate is excluded from the closing rank and the flag explains why.
- The 7.5% rank scale is a separate dimension and is never merged with the
  general rank scale.
- The Tamil Nadu GQ allotment lists print the candidate's COMMUNITY, not the
  seat's allotted category: a reserved-community candidate can receive an open
  (OC) seat on merit. Communal seat categories therefore cannot be derived
  reliably from these lists, and no communal closing rank is derived from them.
  Only special-category markers actually printed (PwD, Sports, IRT, CMC 20%,
  Children of Ex-servicemen) are recorded as such. Category-wise closing ranks
  wait for category-wise allotment data from the owner.
- Metric types: `MCC_CLOSING_RANK` for MCC, `STATE_COUNSELLING_RANK` for Tamil
  Nadu rank-derived records, and `NEET_SCORE` for the marks-only fallback.
  `NEET_AIR` remains the student's exam input only.

### 6. Rule groundwork (all pending review)

- Tamil Nadu prospectus rules are stored as versioned `eligibility_rules`
  with source document and page, `pending_review` until the owner confirms
  them: nativity, NEET qualifying percentiles, communal reservation
  (OC 31%, BC 30% including 3.5% Muslims, MBC 20%, SC 18% - of which 16% of the
  SC quota is for Arunthathiyars under TN Act 4/2009, about 3% of all seats,
  not 16% of all seats - ST 1%), PwD 5%, 7.5% Government School, Ex-servicemen and
  Sports seat counts, Government/Management/NRI quota definitions, age limit,
  the five-year service bond (Rs 5,00,000 penalty; Rs 10,00,000 for
  discontinuation) and the 7.5% no-exit condition.
- Community codes (OC, BC, BCM, MBC&DNC, SC, SCA, ST) and seat/quota codes
  (GQ, MQ, NRI, PwD, Sports, Ex-servicemen, 7.5%) stay
  `needs_verification` until the owner confirms them.
- Counselling rounds are seeded for 2024 and 2025 (four rounds each, dates
  NULL). 2026 rounds are not seeded until the schedule is available.
- No admission records are imported until the round mapping is confirmed and
  the derivation method is implemented.

### 7. Coverage (2024-2026)

Recorded as gaps, never filled: Tamil Nadu rank and allotment lists for 2024
and 2025, the 2026-27 prospectus and schedule, and every MCC document.

## Consequences

- MCC and Tamil Nadu can never share a comparator, and NEET records can never
  be compared with JEE or TNEA records; the data-level tests that enforce this
  are `test_tn_and_mcc_share_no_rows`, `test_mcc_has_structure_only` and
  `test_metric_families_are_disjoint`. End-to-end comparator tests come with
  the NEET prediction service.
- A derived closing rank is always traceable to its source document, round and
  derivation rule, and is labelled derived - never an official cutoff.
- Missing rounds and missing years produce an incomplete label, not a band.
- Marks-only Tamil Nadu results can never be "Likely".
- Candidate identities never enter the database.

## Open items

- MCC rank publication and closing-rank availability are unverified until the
  MCC files are uploaded.
- Communal seat categories are not printed in the Tamil Nadu GQ allotment
  lists; the owner must supply category-wise allotment data before a
  community-specific closing rank can be derived.
- The owner must confirm which round the 12.10.2026 Tamil Nadu list belongs to.
- The exact Tamil Nadu rank-list columns are unverified because the rank-list
  PDFs are behind the disallowed `/news` path.
