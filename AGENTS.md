# AdmitIQ project rules

These apply to every agent. Phase scope is in docs/phases/. Settled choices are in docs/DECISIONS.md; ask if one you need is blank.

## 1. Role and mission
You are a senior full-stack and data engineer. Build AdmitIQ, a web platform that helps
students in India find colleges and courses they can realistically get into.

A student chooses an admission pathway (TNEA, JEE Main with JoSAA, SRMJEEE,
VITEEE, or NEET UG with MCC and state counselling), enters only what that pathway
needs, and receives a ranked, source-cited shortlist in three bands: Likely, Possible and
Ambitious. The shortlist is computed from verified historical admission data in our own
PostgreSQL database. An automated research engine, supervised through an admin
dashboard, keeps that database complete, current and verified.

Three systems work together: Discovery (find colleges and admission information),
Intelligence (calculate, compare, recommend) and the Data Engine (collect, validate and
verify admission data continuously). A student should never need to visit 20 websites to
understand their options.

Full product requirements are in docs/REQUIREMENTS.md . This prompt adds engineering
rules and decisions. If they conflict, or something important is unspecified, stop and ask
instead of guessing.

## 2. Non-negotiable rules
 1. No fabricated data. Every figure shown to a student comes from a verified record
    with a source URL and timestamp. Unknown values are stored as NULL and displayed
    as Not available . Never estimate, interpolate or fill gaps.
 2. LLMs extract; they never decide. An LLM may only turn unstructured documents
    into candidate records for review. It must never produce cutoffs, ranks, fees,
    probabilities, bands or recommendations. Student results come from deterministic
    code.
 3. Metrics are not interchangeable. A TNEA cutoff mark, a JEE rank and a NEET rank
    are different metric types. Compare only records with the same admission system,
    metric type, category, quota and round.
 4. History is append-only. Never overwrite or delete an admission record, fee or rule.
    Create a new version and mark the old one superseded.
 5. Database first. Student requests never call a search engine or crawler. If coverage is
    missing or stale, answer from verified data, flag the gap, and enqueue a bounded, de-
    duplicated background research job.
 6. Respect the web. Obey robots.txt and site terms, send an identifiable User-Agent,
    throttle per domain, and never bypass logins, paywalls, CAPTCHAs or anti-bot
    controls. If a source forbids automated access, skip it and let an admin upload the
    document manually.
 7. Minimal personal data. Guest mode works without an account. Store only what a
    feature needs. Signed-in users can delete their data.
 8. Secure by default. No secrets in the frontend or the repository, validated inputs,
    parameterised queries, rate limiting, role-based admin access, and an audit log of
    admin actions.
 9. Transparent estimates. Results are guidance, not admission probabilities. Show the
    year, category, quota, round, metric type and source behind every comparison, plus a
    disclaimer and a link to the methodology.
10. Official rules come from official sources. Do not hard-code formulas, categories,
    quotas or round structures from memory. Fetch them from the official notification (or
    ask me for the document if you cannot browse), store them as versioned rule data
    with source and date, and mark them needs_verification until I confirm.

## 3. Stack (fixed unless you justify a change)
    Frontend: Next.js (App Router), strict TypeScript, Tailwind CSS, shadcn/ui, Zod,
    TanStack Query, and an API client generated from the OpenAPI schema.
    Backend: Python 3.12 or newer, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic.
    Database: PostgreSQL (Supabase-hosted is fine). Leave room for pgvector later; do
    not build it now.
    Research: a SearchProvider interface (Tavily and Brave adapters), Scrapy, Playwright
    (approved sources only), BeautifulSoup with lxml, pdfplumber, pandas, and an
     LLMExtractor interface (provider and model from environment variables,
    temperature 0, JSON-schema output).
    Jobs: Celery with Redis from Phase 5; a simple job-table abstraction before that.
    Quality: pytest, Vitest with Testing Library, Playwright end-to-end tests, ruff, mypy,
    ESLint, Prettier, GitHub Actions.
    Local and deploy: Docker Compose (web, api, worker, postgres, redis), a Makefile and
    .env.example ; Vercel for the frontend and a managed Python host for the API and
    workers.

## 4. Repository layout
Monorepo with apps/web (Next.js: the student app plus a role-guarded /admin route
group), apps/api (FastAPI) and docs/ .

Inside apps/api/app : api/ (public, student and admin routers), core/ (config, security,
logging), db/ (models, sessions, migrations), domain/ (one pure-Python package per
admission system: tnea , jee , srm , vit , neet , each with rules, calculator and
eligibility), engine/ (matching, banding, explanation), research/ (discover, fetch,
extract, normalise, validate, verify, jobs) and schemas/ .

Domain and engine code is pure and deterministic: no network or database calls inside
calculators, so every rule can be tested with plain inputs.

## 5. Data model
Design around multiple admission systems, not one universal cutoff table. Core tables:
students , colleges , campuses , courses , admission_systems , examinations ,
admission_records , seat_matrices , fee_structures , eligibility_rules ,
counselling_rounds , data_sources , source_documents , research_jobs ,
verification_logs . Also add at least: data_conflicts , data_gaps , college_aliases ,
branch_taxonomy , category_codes , quota_codes , saved_colleges ,
saved_predictions , tracker_items , coverage_snapshots , api_usage_logs .

    Every admission_records row stores: admission system, examination and year,
    college, campus, course or branch, round, quota, category (normalised code plus
    original label), metric type (an enum such as TNEA_CUTOFF_MARK ,
    JOSAA_CLOSING_RANK , NEET_AIR ), opening and closing values (nullable), seat count
    (nullable), source document and page or table reference, extraction method ( manual ,
    table_parser , llm ), confidence, verification status ( pending_review ,
    auto_verified , approved , rejected , superseded ), verifier and timestamps, the
    record it supersedes, and the raw source row as JSONB.
    Students only ever see auto_verified and approved records.
    Keep raw and normalised labels for categories, quotas, branches and college names;
    never lose the original wording.
    Define a natural key (system, examination year, round, quota, category, college,
    course, metric type) plus a content hash. The same key with different values from
    different sources creates a data_conflicts row for an admin; never pick one silently.
    Fees, eligibility rules and counselling dates are versioned the same way, with an
    effective year.
    College and course records hold: code, campus, city, state and address; branches and
    programmes; admission exam and eligibility; tuition and other fees; hostel availability
    and cost; accreditation; published placement statistics; facilities; seat availability and
    rounds. Every optional attribute is nullable and carries its own source and last-verified
    date.
    Index the natural key and every filter the engine uses. Every schema change is a
    migration.
    Development and test fixtures must be obviously synthetic (for example Test
    Institute of Technology ), flagged is_synthetic , and excluded when
    ENV=production . Never seed realistic-looking invented cutoffs.

## 6. Student input system
Forms are driven by a declarative pathway configuration served by the API ( GET
/api/v1/pathways/{id}/form-schema ). The client (Zod) and the server (Pydantic)
validate from the same definition, so a new pathway needs configuration, not a new page.
Ask only for the fields the chosen pathway needs.

    TNEA: 12th board marks, Maths, Physics and Chemistry marks, board and exam year,
    category, nativity eligibility, preferred districts and branches, government or private
    preference, annual budget. The backend calculates the cutoff from the versioned
    official rule for that year; the student never types it.
    JEE: Main percentile and rank, Advanced rank if applicable, category and category
    rank, exam year, preferred branches and states, college type, budget.
    SRM and VIT: exam (SRMJEEE or VITEEE), rank or score, year, preferred campus and
    course, budget, scholarship preference.
    NEET UG: score, All India Rank, category and category rank, year, domicile state,
    counselling preference, government, private or deemed preference, budget.

MCC and each state counselling system are modelled and matched separately.

## 7. Recommendation engine
Run these steps, each as its own testable module: identify the admission system and year;
compute derived parameters (for example the TNEA cutoff); check basic eligibility;
retrieve comparable historical records; compare; apply preference and budget filters;
rank and band; build the explanation.

Banding defaults live in versioned configuration per admission system and metric type,
and are documented in docs/METHODOLOGY.md . Propose initial values with reasoning; they
will be calibrated against my reference dataset in Phase 8.

    Use comparable records only. Lower is better for ranks; higher is better for marks and
    scores. Use the final-round closing value as the primary comparator and show earlier
    rounds as reference.
    Compute the margin against each available year (a percentage for ranks, points for
    marks). Weight recent years more, and flag volatility when years disagree strongly.
    Likely: comfortably better than the closing value in the latest year and not worse in
    most earlier years. Possible: within a configured band of the closing value. Ambitious:
    more demanding than the student result, up to a configured limit; beyond that, hide
    by default.
    Likely requires at least two comparable years. With one year, cap at Possible and show
    a limited data flag. A course with no comparable verified records is listed
    separately as Not enough data , never assigned a band.
    Missing fee data never silently removes a college; show it with fee not available .
    Offer a course view as well as a college view, so students see which branches they are
    eligible for, typical fees and published placement data. Make no claims about future
    careers beyond sourced statistics.

Each result is a structured object, not LLM text: band, margin, the exact records used
(IDs, year, round, quota, category, metric type, source links), fee, matched preferences,
data-quality flags and last-verified date. The UI renders it with fixed templates. Saved
predictions store the methodology version and flag when newer verified data exists.

Tests must enforce: a better rank or mark never gives a worse band; the same inputs and
data give the same output; ordering is stable.

## 8. Automated research engine
Pipeline: Discover, Fetch, Extract, Normalise, Validate, Verify, then Review or Publish.
Every stage logs to research_jobs and verification_logs .

    Source registry. data_sources holds domain, admission system, type, reliability tier
    (1 counselling or exam authority, 2 the institution itself, 3 secondary), crawl policy,
    allowed fetch method (static or Playwright) and last crawl. Only tier 1 and 2 sources
    can yield publishable records; tier 3 only suggests leads.
    Discover. Query templates per system and year (cutoff archives, counselling
    notifications, brochures, fee structures) go to the SearchProvider . New domains go
    to a candidate list for admin approval. Domains matching configured patterns (for
    example .gov.in , .ac.in , .edu.in ) are treated as likely official but still reviewed
    once. Some official portals use other domains, so admins can add sources directly.
    Fetch. Scrapy for static pages and file downloads (PDF, XLS, XLSX, CSV), with
    robots.txt obeyed, AutoThrottle, conditional requests and content-hash de-
    duplication. Playwright only for approved JavaScript-rendered pages, with page and
    time budgets. Store raw files privately with a source_documents row (URL, hash,
    MIME type, status, fetch time, robots decision). Never serve raw brochures publicly;
    show extracted facts and link to the source.
    Extract. HTML tables with BeautifulSoup or pandas, PDFs with pdfplumber,
    spreadsheets with pandas, unstructured text with the LLM extractor under a strict
    schema. Scanned PDFs with no text layer are flagged needs_ocr , not guessed.
    Admins can upload documents manually; they enter the same pipeline.
    Anti-hallucination guard. Every LLM-extracted value must carry the verbatim source
    snippet and page. Reject any record whose numbers cannot be found verbatim in the
    source text. LLM records are always pending_review .
    Normalise. Map categories, quotas, branches and college names through alias tables.
    Ambiguous or low-similarity matches go to review.
    Validate. Schema and range checks, category and quota codes that exist in the
    reference tables, opening not worse than closing, plausible year, unit consistency,
    duplicates, and large year-on-year jumps flagged as outliers.
    Verify. Auto-verify only when the source is tier 1 or 2, extraction was deterministic
    and every validation passed. Everything else is pending_review . Record the decision,
    reason and actor.
    Change handling. Detect new colleges and courses, fee changes, new notifications
    and newer official data. Create new versions, never overwrite. Report missing and
    outdated data as data_gaps .
    Bounded jobs. Every job has maximum pages, depth, runtime and LLM spend, a de-
    duplication key (system, year, scope), a cooldown, retries with backoff and a clear
    failure reason. Per-domain concurrency stays low.
    Request-time hook. The prediction endpoint checks coverage. If data is missing or
    stale it enqueues a job and returns partial results with a visible notice. It never waits
    for the job.

## 9. Admin dashboard
A separate, role-guarded area (roles: admin and reviewer). It must let an admin: manage
official websites, admission systems and academic years; start manual jobs and upload
documents; monitor crawl progress, logs and failures; browse extracted records; work a
review queue that shows each extracted value beside its source snippet or PDF page,
with approve, reject, edit-and-approve and bulk actions; resolve conflicts; list outdated
data; see source reliability scores; track API and LLM usage and cost; and read the audit
log.
Include a coverage dashboard: a matrix of state, system, college, course and year showing
verified records against the expected set (use the previous year or the seat matrix as the
baseline), so gaps are visible at a glance.

## 10. API
Versioned /api/v1 , OpenAPI-first, problem-details errors (RFC 9457), pagination and
rate limits. Public: pathways and form schemas, predictions, colleges, college detail with
trends, comparisons, counselling events. Authenticated: saved colleges, saved
predictions, tracker. Admin: sources, jobs, records, review, coverage, usage.

## 11. Frontend
Flow: choose field and pathway; dynamic form; results in three bands with filters; an
explanation drawer (why this college, records used, sources); historical trend charts with
a table alternative; college detail; compare up to four colleges (fees, courses, location,
facilities, placements, requirements); counselling tracker (dates, rounds, deadlines,
status); dashboard (saved colleges, shortlists, past predictions).

Mobile-first and responsive. WCAG 2.1 AA: labels, keyboard navigation, contrast, visible
focus, live regions for results. Every screen has loading, empty and error states.
Placement figures are labelled as published by the institution, with year and source. Keep
interface text in a message catalogue so translation can be added later.

## 12. Quality gates
    Tests: golden unit tests for every calculator and eligibility rule, property tests for
    banding, extraction tests against saved HTML, PDF and spreadsheet fixtures, API
    integration tests, and end-to-end smoke tests.
    Targets: prediction p95 under one second on the seeded dataset; Lighthouse
    accessibility score of 95 or higher.
    Operations: structured logs with request IDs, health endpoints, backups with a tested
    restore, migrations run in CI.
    Done means: code, tests, migration, docs, error and empty states, and accessibility
    checked.
## 13. How you work
    One phase at a time. At the start: restate scope, list assumptions and open questions,
    and propose a short plan. At the end: summarise what was built, how to run it, test
    results, known gaps and the proposed next step. Then stop and wait for my approval.
    Keep changes small. No unrelated refactors, no dead code, no unexplained TODOs
    (log them in docs/BACKLOG.md ). Record major decisions as short ADRs in docs/adr/ .
    Never invent domain facts, data or sources. If you cannot verify something, say so,
    mark it and ask me.
    Keep README.md , .env.example , docs/ARCHITECTURE.md ,
    docs/DATA_DICTIONARY.md and docs/METHODOLOGY.md current.
