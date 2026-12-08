# 08 - Admin dashboard

- **Screen:** admin area shell and overview
- **Users:** `admin` and `reviewer` (role-guarded)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/admin` (not implemented)

## Purpose

One place to supervise the research engine: sources, jobs, review queue, conflicts,
coverage, usage/cost and the audit log. Reviewers see the review-related sections only.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ Admin                                  [role: admin]   [Account ▾] │
├───────────────────┬────────────────────────────────────────────────────────┤
│ ADMIN             │ Overview                                                │
│                   │                                                        │
│ ▸ Overview        │ ┌─ Review queue ──┐ ┌─ Open conflicts ┐ ┌─ Jobs ──────┐ │
│ ▸ Sources         │ │ [n] pending     │ │ [n]             │ │ [n] running │ │
│ ▸ Research jobs   │ │ [Open queue]    │ │ [Resolve]       │ │ [View jobs]  │ │
│ ▸ Review queue    │ └─────────────────┘ └─────────────────┘ └─────────────┘ │
│ ▸ Conflicts       │                                                        │
│ ▸ Coverage        │ ┌─ Coverage snapshot ────────────────────────────────┐ │
│ ▸ Usage & cost    │ │ [State/system/course matrix - short version]       │ │
│ ▸ Audit log       │ │ Verified [n] / expected [n]  ·  Gaps [n]           │ │
│                   │ │ [Open coverage dashboard]                          │ │
│                   │ └───────────────────────────────────────────────────┘ │
│                   │                                                        │
│                   │ ┌─ Recent research jobs ────────────────────────────┐ │
│                   │ │ Stage      │ System │ Year │ State   │ Started   │ │
│                   │ │ [stage]    │ [..]   │ [..] │ [state] │ [date]    │ │
│                   │ │ [stage]    │ [..]   │ [..] │ [state] │ [date]    │ │
│                   │ │ Failure reason: [reason] (when failed)            │ │
│                   │ └───────────────────────────────────────────────────┘ │
│                   │                                                        │
│                   │ ┌─ Usage this month ────────────────────────────────┐ │
│                   │ │ API [n] calls · LLM [n] calls · Cost ₹[value]      │ │
│                   │ │ Budget [value]  ·  [n]% used                       │ │
│                   │ └───────────────────────────────────────────────────┘ │
└───────────────────┴────────────────────────────────────────────────────────┘
```

## Navigation

Overview · Sources · Research jobs · Review queue · Conflicts · Coverage · Usage & cost ·
Audit log.

The reviewer role sees Overview (reduced), Review queue and Conflicts; admin-only
sections are hidden **and** enforced by the API (never only hidden in the UI).

## States

| State | Behaviour |
|---|---|
| Loading | Card and table skeletons; navigation renders immediately. |
| Empty | Each card has its own empty text ("No pending reviews", "No running jobs"). |
| Error | Card-level error with **Try again**; one failing card does not blank the page. |
| Forbidden (403) | "You don't have access to this area." + link back to the student app; not a fake empty page. |
| Session expired | Re-authenticate prompt with return path. |

## Data rules

- Counts and costs come from the API/database; the wireframe shows `[n]` placeholders,
  never invented numbers.
- Coverage percentages always state the baseline (previous year or seat matrix).
- No raw source brochure is downloadable from the admin UI unless the admin uploaded it;
  extracted facts link to the source.

## Accessibility notes (WCAG 2.1 AA)

- Sidebar is a `<nav>` with an `aria-label`; the current page has `aria-current="page"`.
- Skip link to main content; one `<h1>`; cards use headings.
- Summary cards are a list, not a table of clickable divs; each action is a real link.
- Tables have captions and scoped headers; numeric columns are right-aligned with text.
- Status/failure reasons are text, never colour alone.
- Keyboard focus is visible and dialogs (upload, resolve) are accessible.
