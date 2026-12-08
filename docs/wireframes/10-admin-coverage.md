# 10 - Admin coverage

- **Screen:** coverage dashboard
- **Users:** `admin` (read-only summary may be visible to reviewers)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/admin/coverage` (not implemented)

## Purpose

Show a matrix of state, admission system, college, course and year with verified
records against the expected set, so missing or outdated data is visible at a glance and
can be turned into a bounded, de-duplicated research job.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ Admin       Sources  Jobs  Review  Conflicts  [Coverage]  Usage     │
├────────────────────────────────────────────────────────────────────────────┤
│ Coverage                                                                   │
│ Filters: [State ▾] [System ▾] [College ▾] [Course ▾] [Year range ▾]        │
│ Baseline: ( ) Previous year   ( ) Seat matrix      [ Apply ]              │
│                                                                            │
│ Legend:  ✓ verified   ◐ partial   ✗ gap   ⟳ stale   ? no baseline          │
│                                                                            │
│ ┌ State ┬ System ┬ College        ┬ Course   ┬ Yr ┬ Verified ┬ Expected ┐  │
│ │ [..]  │ [..]   │ [College name] │ [Branch] │[..]│ [n]      │ [n]      │  │
│ │ [..]  │ [..]   │ [College name] │ [Branch] │[..]│ [n]      │ [n]      │  │
│ │ [..]  │ [..]   │ [College name] │ [Branch] │[..]│ [n]      │ [n]      │  │
│ └───────┴────────┴────────────────┴──────────┴────┴──────────┴──────────┘  │
│ Totals: verified [n] / expected [n] · coverage [value] · gaps [n]          │
│                                                                            │
│ ┌─ Cell detail: [College] · [Course] · [Year] ──────────────────────────┐ │
│ │ Verified records: [n]       Pending review: [n]                       │ │
│ │ Stale (last verified [date]): [n]     Conflicts: [n]                  │ │
│ │ Missing combinations: [list]                                          │ │
│ │ [ Start research job for this gap ]  (bounded, de-duplicated)          │ │
│ │ [ Open related records ] [ Open source ]                               │ │
│ └───────────────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────────────┘
```

## Cells

Each cell shows verified count vs expected count for one combination, plus a status
glyph with a text alternative: verified, partial, gap, stale, no baseline.

The expected set comes from the previous year or the seat matrix - the chosen baseline
is always stated next to the numbers. No coverage percentage is shown without it.

## States

| State | Behaviour |
|---|---|
| Loading | Matrix skeleton with sticky header; filters visible. |
| Empty | "No combinations match these filters." + **Reset filters**. |
| No baseline | Cell shows `?` and "No baseline for this year"; never treated as 0% or 100%. |
| Error | "We couldn't load coverage." + **Try again**. |
| Job already queued | The gap action says "A job for this scope is already queued or cooling down" with the job link. |
| Job started | Polite confirmation with a link to the job; the button becomes disabled. |

## Accessibility notes (WCAG 2.1 AA)

- The matrix is a `<table>` with `<caption>`, `scope="col"` and `scope="row"`; on mobile it
  becomes a list of cards with the same labels.
- Status glyphs have text/`aria-label` equivalents; colour is not the only signal.
- Sticky headers do not obscure the focused cell.
- The cell detail panel is a region labelled by its heading; focus moves to it when a
  cell is activated.
- Filters are labelled; totals are announced politely after applying filters.
- Starting a job opens a confirmation with scope and limits before it runs.
