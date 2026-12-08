# 03 - Results: three bands, filters and explanation drawer

- **Screen:** prediction results
- **Users:** students (guest or signed in)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/predict/[pathway]/results` (not implemented)

## Purpose

Show a ranked, source-cited shortlist in three bands - **Likely**, **Possible**,
**Ambitious** - plus a separate **Not enough data** list, with filters and a full
explanation for every result.

## Layout (desktop)

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                                          [Colleges]     [Sign in]  │
├────────────────────────────────────────────────────────────────────────────┤
│ TNEA · [exam year] · [category] · [quota]        [ Edit details ]          │
│                                                                            │
│ ┌─ Notice (only when coverage is missing or stale) ────────────────────┐   │
│ │ Some colleges have older verified data. Results are partial.         │   │
│ │ We started a background update; you do not need to wait. [details]   │   │
│ └──────────────────────────────────────────────────────────────────────┘   │
│                                                                            │
│ Shortlist for your TNEA cutoff                        [ College | Course ]  │
│ [n] colleges · last verified [date]                                          │
│                                                                            │
│ ┌─ Filters ─────────────┐  ┌─ Results ────────────────────────────────┐   │
│ │ Band                  │  │ Likely  ([n])                            │   │
│ │  ☑ Likely             │  │ ┌──────────────────────────────────────┐ │   │
│ │  ☑ Possible           │  │ │ [College name] · [Campus]            │ │   │
│ │  ☑ Ambitious          │  │ │ [Branch]                     Likely  │ │   │
│ │ Branch  [multi ▾]     │  │ │ Closing [value] · [year] · R[round]  │ │   │
│ │ District [multi ▾]    │  │ │ [category] · [quota] · [metric type] │ │   │
│ │ College type [▾]      │  │ │ Fee ₹[value] / yr   or  Not available│ │   │
│ │ Budget    [slider]    │  │ │ Last verified [date]                 │ │   │
│ │  ☐ Fee available only │  │ │ [Why?]  [Save]  [Compare]  [Details]  │ │   │
│ │                       │  │ └──────────────────────────────────────┘ │   │
│ │ [Clear filters]       │  │                                          │   │
│ └───────────────────────┘  │ Possible ([n])   …                        │   │
│                            │                                          │   │
│                            │ Ambitious ([n])  …                       │   │
│                            │ [Show more ambitious] (hidden by limit)  │   │
│                            │                                          │   │
│                            │ Not enough data ([n])                    │   │
│                            │ ┌──────────────────────────────────────┐ │   │
│                            │ │ [College] · [Branch]                 │ │   │
│                            │ │ No comparable verified records.      │ │   │
│                            │ │ No band assigned.                    │ │   │
│                            │ └──────────────────────────────────────┘ │   │
│                            └──────────────────────────────────────────┘   │
│                                                                            │
│ Guidance, not admission probabilities. [Methodology] [Disclaimer]         │
└────────────────────────────────────────────────────────────────────────────┘
```

## Explanation drawer (opened from "Why?")

```
                                   ┌─ Why this result? ────────────── [X] ┐
                                   │ [College] · [Branch]               │
                                   │ Band: Likely                       │
                                   │ Margin: [value] vs [year] closing   │
                                   │                                    │
                                   │ Records used                       │
                                   │ ┌────┬─────┬────┬────┬────┬──────┐ │
                                   │ │Year│Round│Cat.│Quota│Type│Close │ │
                                   │ ├────┼─────┼────┼────┼────┼──────┤ │
                                   │ │[..]│ [..]│[..]│[..]│[..]│[..]  │ │
                                   │ │[..]│ [..]│[..]│[..]│[..]│[..]  │ │
                                   │ └────┴─────┴────┴────┴────┴──────┘ │
                                   │ Each row links to its source.      │
                                   │                                    │
                                   │ Data-quality flags                 │
                                   │ • [Limited data: one year]         │
                                   │ • [Volatile: years disagree]       │
                                   │ • [Fee not available]              │
                                   │                                    │
                                   │ Matched preferences: [..]          │
                                   │ Methodology version [v]            │
                                   │ [Open college detail]              │
                                   └────────────────────────────────────┘
```

## Result card contents

College, campus, course/branch, band (text), margin, the comparator record's year,
round, quota, category and metric type, fee or **Not available**, data-quality flags,
last-verified date, and actions (explain, save, compare, detail).

## States

| State | Behaviour |
|---|---|
| Loading | Band headings with card skeletons; `aria-busy`; a status message "Finding colleges in verified data…". |
| Empty (no results) | "No colleges match these filters." + **Clear filters** + **Edit details**. Never shows a fabricated shortlist. |
| Empty (no data at all) | "We don't have enough verified data for this combination yet." + explanation and the pathway form link. |
| Partial | Results plus a visible coverage notice; background job reference is not shown to the student as an internal ID. |
| Error | "We couldn't load your results." + **Try again**; form details are kept. |
| Filter with no matches | Filter panel stays open with an inline count of 0, announced politely. |

## Data rules

- Likely requires at least two comparable years; with one year the result is capped at
  **Possible** and flagged.
- A course with no comparable verified records is listed only under **Not enough data**,
  never assigned a band.
- Missing fee data never removes a college; it shows **Not available**.
- Ambitious results beyond the configured limit are hidden by default with a "Show more"
  control.
- Ordering is stable and deterministic for the same inputs and data.

## Accessibility notes (WCAG 2.1 AA)

- Filters are a `<fieldset>` with `<legend>`; each checkbox has a label; count changes
  are announced in a polite live region.
- Band names are text, not colour-only; each card has a heading and a readable order.
- The results count and any partial-data notice are announced after submit.
- The drawer is a modal or complementary panel with focus trap, Escape to close and
  focus returned to the **Why?** button; background content is inert while open.
- The records table has a caption and scoped headers; source links say where they go.
- "Show more" is a button with `aria-expanded`.
