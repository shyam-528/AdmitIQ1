# AdmitIQ user journeys

Status: Phase 1 deliverable. These journeys describe the intended product flows and are
documented alongside low-fidelity wireframes in [`docs/wireframes/`](wireframes/).
**No product screen is implemented in Phase 1** - `apps/web` is a design-token shell with a
single placeholder page. Every journey below is marked as a future-phase implementation.

Rules that apply to every journey:

- Students only ever see `auto_verified` or `approved` admission records, each with its
  year, category, quota, round, metric type and source.
- Unknown values are shown as **Not available**. Nothing is estimated, interpolated or
  filled in.
- Results are guidance, not admission probabilities, and always link to the methodology
  and disclaimer.
- Guest mode works without an account: guests can run predictions and view shortlists.
  Saved colleges, saved predictions and tracker items require a signed-in student
  (Supabase Auth, email + password). Personal data is kept to what a feature needs and
  can be deleted by the student.
- Admin actions are role-guarded (`admin`, `reviewer`) and written to the audit log.

---

## Student journeys

### 1. Guest prediction flow

**Goal:** get a first shortlist without creating an account.
**Phase status:** future phase (wireframe: `01-landing-pathway-choice.md`,
`02-pathway-form.md`).

1. The student opens AdmitIQ and sees the pathway chooser (TNEA, JEE Main / JoSAA,
   SRMJEEE, VITEEE, NEET UG) with a one-line description of each.
2. The student picks a pathway. No account is required.
3. The form schema for that pathway is loaded from the API and rendered as a dynamic
   form; only the fields that pathway needs are shown.
4. The student enters their result details, year, category, quota/preferences and
   optional filters (districts, branches, states, budget, college type).
5. The client validates with Zod using the same declarative definition the server uses
   with Pydantic. Errors appear next to the field and are announced to assistive tech.
6. The student submits. A loading state is shown; the request is rate-limited and may
   return partial results with a visible notice if coverage is missing or stale.
7. The student lands on the results screen (journey 2). The prediction is not persisted
   unless the student chooses to save it.

**Edge cases:** invalid or out-of-range marks/ranks are rejected inline; a pathway with no
verified data for the chosen year shows an empty state instead of an invented shortlist;
a network failure shows a retryable error state.

### 2. Results and explanation

**Goal:** understand which colleges and courses are realistic, and why.
**Phase status:** future phase (wireframe: `03-results.md`).

1. Results load into three bands - **Likely**, **Possible**, **Ambitious** - plus a
   separate **Not enough data** list.
2. Each result card shows college, campus, course/branch, band, margin, the comparator
   record (year, round, quota, category, metric type), fee or **Not available**, and the
   last-verified date.
3. Data-quality flags (limited data, volatile years, stale data, missing fee) are shown
   as text labels, not colour alone.
4. The student filters by band, branch, district/state, college type, budget and fee
   availability. Filters never silently drop a college with unknown fee.
5. The student switches between college view and course view.
6. The student opens the explanation drawer for a result: why it was banded, the exact
   records used with source links, matched preferences and the methodology version.
7. The student can save a result (signed-in students; guests are prompted to sign in),
   add it to compare (maximum four) or open college detail (journey 3).
8. A live region announces the result count and any filter change to screen readers.

**Edge cases:** no comparable records -> the course appears only under **Not enough
data** with **No band assigned**; one comparable year -> band capped at **Possible** with
a limited-data flag; stale coverage -> partial results plus a notice and a background
research job (the student never waits for it).

### 3. College detail

**Goal:** decide whether a college is worth shortlisting.
**Phase status:** future phase (wireframe: `04-college-detail.md`).

1. The student opens a college from results, compare, search or a saved item.
2. The header shows college, campus, city/state, accreditation and last-verified date.
3. Tabs/sections: overview, courses and seats, cutoffs (trend chart with table
   alternative), fees, eligibility, placements, facilities, counselling rounds.
4. Every optional attribute that is missing reads **Not available** with no implied
   value; every published figure carries its source and year.
5. Placement figures are labelled as published by the institution, with year and source.
6. The student saves the college, adds it to compare or starts a prediction from it.
7. Source links open the official document or page; raw brochures are never served.

**Edge cases:** college not found -> not-found state with a link back to search;
partially verified college -> visible "some details unverified" notice; chart data
missing -> table-only view with an empty-state note.

### 4. Compare

**Goal:** compare up to four colleges side by side.
**Phase status:** future phase (wireframe: `05-compare.md`).

1. The student adds colleges from results, college detail or saved items.
2. The compare tray shows the current selection and the remaining slots (maximum four).
3. Adding a fifth replaces nothing silently: the student is asked which one to remove.
4. The compare table rows are: location, courses, fees, facilities, placements,
   admission requirements. Missing values show **Not available**.
5. On mobile the table becomes one card per college, with the same row order.
6. The student removes a college or opens one in detail.

**Edge cases:** fewer than two selected -> empty state explaining that at least two are
needed; a selected college has no verified cutoff data -> row shows **Not available**,
not zero.

### 5. Counselling tracker

**Goal:** keep track of counselling dates, rounds and deadlines.
**Phase status:** future phase (wireframe: `06-counselling-tracker.md`).

1. The student picks an admission system (and state counselling authority where
   applicable) or opens the tracker from their dashboard.
2. Events are listed chronologically: registration, choice filling, seat allotment
   rounds, reporting, deadlines.
3. Each item shows dates, round, status (upcoming / open / closed) and the official
   source link.
4. The student filters by system, state and status, and can add an event to their
   tracker with a reminder preference.
5. Deadlines are shown in the source's time zone with the time zone named.

**Edge cases:** no published schedule -> empty state saying the official notification
is awaited, not a guessed date; schedule changed -> the new version is shown and the old
one marked superseded; offline/error -> cached last-known schedule with a stale notice.

**Access:** browsing counselling events is public, but tracker items belong to a
signed-in student. Guests are shown the schedule and asked to sign in before adding an
item or a reminder.

### 6. Student dashboard

**Goal:** return to saved work.
**Phase status:** future phase (wireframe: `07-student-dashboard.md`).

1. The student signs in with Supabase Auth (email + password) and lands on the
   dashboard. Guests have no dashboard, but they can still get shortlists from the
   prediction flow.
2. Sections: saved colleges, saved shortlists/predictions, tracker items, recent
   predictions.
3. A saved prediction shows the methodology version and flags when newer verified data
   exists, with a link to re-run it.
4. The student opens, renames or deletes saved items; deleting an account deletes the
   stored personal data.
5. Empty sections explain what will appear there and link to the prediction flow.

**Edge cases:** expired session -> sign-in prompt with a return path; deleted/merged
college -> item marked unavailable with an explanation; no saved items -> empty state.

---

## Admin journeys

The admin area is a separate, role-guarded route group. Roles: `admin` and `reviewer`.
Every action is recorded in the audit log with actor, timestamp and reason.

### 7. Sources

**Goal:** manage official websites and crawl policy.
**Phase status:** future phase (wireframe: `08-admin-dashboard.md` for the shell).

1. The admin lists `data_sources` with domain, admission system, type, reliability tier,
   crawl policy, allowed fetch method and last crawl.
2. The admin adds a source, edits its policy or disables it.
3. Newly discovered domains appear as candidates and need approval before crawling.
4. The admin can upload a document manually when a source forbids automated access.
5. Changes are audited; reliability tier changes require a reason.

### 8. Research jobs

**Goal:** run and monitor bounded research jobs.
**Phase status:** future phase (no dedicated wireframe; part of the admin shell).

1. The admin starts a job (system, year, scope) or uploads a document.
2. The job list shows state, stage (discover/fetch/extract/normalise/validate/verify),
   progress, limits (pages, runtime, LLM spend), retries and failure reason.
3. The admin opens logs for a job, cancels it or retries a failed stage.
4. De-duplication keys and cooldowns prevent duplicate jobs; the admin sees when a job
   was skipped for that reason.
5. Usage and cost accumulate per job and per source.

### 9. Review queue

**Goal:** verify extracted records against the source.
**Phase status:** future phase (wireframe: `09-admin-review-queue.md`).

1. The reviewer opens the queue filtered by system, source, extraction method,
   confidence or status.
2. Each item shows the extracted values beside the verbatim source snippet or the PDF
   page, with the source document link.
3. The reviewer approves, rejects, or edits and approves. Bulk actions require an
   explicit confirmation and a reason.
4. Records extracted by an LLM are always `pending_review`; a value that cannot be found
   verbatim in the source is rejected.
5. Decisions are written to `verification_logs`; published records become `approved`.

### 10. Conflicts

**Goal:** resolve two sources that disagree for the same natural key.
**Phase status:** future phase (part of the admin shell).

1. The admin opens `data_conflicts`, each showing the key, both candidate values, their
   sources, documents and extraction details.
2. The admin inspects both source snippets, then keeps one value, marks one superseded
   or rejects both.
3. The system never picks a value silently; the resolution and reason are audited.
4. Related `data_gaps` (missing/outdated data) are listed alongside.

### 11. Coverage

**Goal:** see where verified data is missing at a glance.
**Phase status:** future phase (wireframe: `10-admin-coverage.md`).

1. The admin chooses state, admission system, college, course and year ranges.
2. A matrix shows verified records against the expected set (previous year or seat
   matrix as baseline), with counts and gap indicators.
3. The admin drills into a cell to see missing combinations, stale records and pending
   review items.
4. The admin starts a bounded research job for a gap, which is de-duplicated against
   existing jobs.

### 12. Usage and audit

**Goal:** understand cost and what changed.
**Phase status:** future phase (part of the admin shell).

1. The usage view lists API and LLM spend by day, source, job and model.
2. Budget limits and rate-limit hits are visible.
3. The audit log is filterable by actor, action, entity and date; entries are immutable.
4. The admin can export the filtered log for review.

---

## Cross-cutting accessibility requirements (WCAG 2.1 AA)

- Every input has a visible label; errors are linked with `aria-describedby` and
  announced in a live region.
- Result updates, filter counts and compare-slot changes use polite live regions.
- Focus moves to the results heading after submit; drawers and dialogs trap focus, close
  with Escape and return focus to the trigger.
- Band and status are conveyed by text as well as colour; contrast meets AA.
- Tables have captions and scoped headers; charts have a table alternative.
- All flows are keyboard operable with a visible focus indicator.

## Open questions

1. Extraction LLM provider and model (undecided until Phase 5).

Resolved since the first draft: authentication is Supabase Auth (email + password);
saved colleges, saved predictions and tracker items are for signed-in students only,
while guests can still run predictions and view shortlists; Tavily is the search
provider and Render the Python host (see [DECISIONS.md](DECISIONS.md)).
