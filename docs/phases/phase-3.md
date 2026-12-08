# Phase 3: Admission engine for engineering
Implement deterministic modules for TNEA, JEE (JoSAA and CSAB), SRMJEEE and
VITEEE. For each: versioned yearly rules, parameter calculators (for example the TNEA
cutoff), eligibility checks, record retrieval, comparison, banding per section 7, and
structured explanations. Deliver POST /api/v1/predictions , the banding configuration,
docs/METHODOLOGY.md and golden tests.

    Fetch the official rules for each year, or ask me for the documents. Do not rely on
    memory. Unconfirmed rules stay needs_verification and are visible in the admin
    area.
    Use clearly synthetic fixtures for tests, and ask me for my reference dataset for real
    golden cases.

Acceptance: property tests pass; every result item cites year, category, quota, round,
metric type and source; missing data shows as unavailable and is never filled.
