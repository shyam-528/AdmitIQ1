# 05 - Compare (up to four colleges)

- **Screen:** college comparison
- **Users:** students (guest or signed in)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/compare` (not implemented)

## Purpose

Compare two to four colleges on location, courses, fees, facilities, placements and
admission requirements. Missing values are shown as **Not available**, never omitted or
zero.

## Layout (desktop)

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                                          [Colleges]     [Sign in]  │
├────────────────────────────────────────────────────────────────────────────┤
│ Compare colleges                                     [ Clear all ]        │
│                                                                            │
│ ┌ [College A]  [X] ┐ ┌ [College B]  [X] ┐ ┌ [College C]  [X] ┐ ┌ + Add ┐  │
│ └──────────────────┘ └──────────────────┘ └──────────────────┘ └───────┘  │
│                                                                            │
│ ┌────────────────┬──────────────┬──────────────┬──────────────┐            │
│ │                │ [College A]  │ [College B]  │ [College C]  │            │
│ ├────────────────┼──────────────┼──────────────┼──────────────┤            │
│ │ Location       │ [City, State]│ [City, State]│ [City, State]│            │
│ │ Courses        │ [list]       │ [list]       │ Not available │            │
│ │ Tuition fee    │ ₹[value]/yr  │ Not available│ ₹[value]/yr  │            │
│ │ Other fees     │ [value]      │ [value]      │ Not available │            │
│ │ Hostel         │ [value]      │ Not available│ [value]      │            │
│ │ Facilities     │ [list]       │ [list]       │ [list]       │            │
│ │ Placements     │ [stat, year] │ Not available│ [stat, year] │            │
│ │ (published)    │ [source]     │              │ [source]     │            │
│ │ Requirements   │ [list]       │ [list]       │ [list]       │            │
│ │ Admission exam │ [exam]       │ [exam]       │ [exam]       │            │
│ │ Last verified  │ [date]       │ [date]       │ [date]       │            │
│ └────────────────┴──────────────┴──────────────┴──────────────┘            │
│                                                                            │
│ [ Add another college ]  (maximum four)                                    │
└────────────────────────────────────────────────────────────────────────────┘
```

## Mobile

The table becomes one card per college, in the same row order, with a sticky segmented
control to switch between colleges. No feature is desktop-only.

## States

| State | Behaviour |
|---|---|
| Empty (0-1 selected) | "Add at least two colleges to compare." + **Add college** + link back to results. |
| Loading | Table/card skeletons with column headers retained; `aria-busy`. |
| Max reached | Add button disabled with the text "Maximum of four colleges"; a live region announces it. |
| Partial | Row shows **Not available** with a tooltip/text note "No verified data". |
| Error | "We couldn't load the comparison." + **Try again**; selection is kept. |

## Rules

- Adding a fifth college never silently replaces one; the student chooses which to
  remove.
- Comparison only uses records with the same admission system, metric type, category,
  quota and round when a value is compared; otherwise the row states the difference.
- Placement figures are labelled as published by the institution, with year and source.

## Accessibility notes (WCAG 2.1 AA)

- The comparison is a real `<table>` with `<caption>` and scoped headers; the first
  column is a row header.
- Horizontal scrolling (small screens) works with keyboard and has a visible scroll hint.
- Remove buttons are labelled with the college name ("Remove [College A]"), not just X.
- Add-to-compare changes are announced in a polite live region.
- "Not available" is text, not an empty cell; screen readers hear it.
- Focus moves to the newly added column/card heading.
