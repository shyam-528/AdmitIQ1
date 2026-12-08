# 04 - College detail with trends

- **Screen:** college detail
- **Users:** students (guest or signed in)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/colleges/[slug]` (not implemented)

## Purpose

Give a complete, sourced view of one college: courses, fees, eligibility, facilities,
placements and historical cutoff trends - with every optional value either verified or
**Not available**.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                                          [Colleges]     [Sign in]  │
├────────────────────────────────────────────────────────────────────────────┤
│ ← Results                                                                  │
│                                                                            │
│ [College name]                                                             │
│ [Campus] · [City], [State] · [College type]                                 │
│ Accreditation: [value or Not available]                                    │
│ Last verified: [date]                                                      │
│                                                                            │
│ [ ♡ Save ]  [ ⇄ Compare ]                          [ Start a prediction ]  │
│                                                                            │
│ ┌ Overview ┬ Courses & seats ┬ Cutoffs ┬ Fees ┬ Eligibility ┬ Placements ┐ │
│ │            Facilities ┬ Counselling rounds                            │ │
│ └───────────────────────────────────────────────────────────────────────┘ │
│                                                                            │
│ ── Overview ──────────────────────────────────────────────────────────────  │
│ Address            [address or Not available]                              │
│ Branches           [list or Not available]                                  │
│ Admission exam     [exam or Not available]                                  │
│ Hostel             [available / not available / Not available]              │
│ Facilities         [list or Not available]                                  │
│                                                                            │
│ ── Cutoff trend ──────────────────────────────────────────── [ Table ] ──   │
│  Closing value                                                            │
│   ▲                                                                       │
│   │        ●──●                                                           │
│   │   ●───┘                                                              │
│   └──────────────────────────────▶ Year                                   │
│   [Chart: closing value by year for the selected category/quota/round]     │
│   Metric: [metric type] · Category [..] · Quota [..] · Round [..]          │
│   If a year has no verified record: gap in the line, never interpolated.   │
│                                                                            │
│ ── Table alternative (same data) ────────────────────────────────────────   │
│ ┌──────┬───────┬──────┬───────┬──────┬─────────┬──────────┬──────────────┐ │
│ │ Year │ Round │ Cat. │ Quota │ Type │ Opening │ Closing  │ Source       │ │
│ ├──────┼───────┼──────┼───────┼──────┼─────────┼──────────┼──────────────┤ │
│ │ [..] │ [..]  │ [..] │ [..]  │ [..] │ [..]    │ [..]     │ [link]       │ │
│ │ [..] │ [..]  │ [..] │ [..]  │ [..] │ Not     │ Not      │ [link]       │ │
│ │      │       │      │       │      │ available│ available│             │ │
│ └──────┴───────┴──────┴───────┴──────┴─────────┴──────────┴──────────────┘ │
│                                                                            │
│ ── Fees ──────────────────────────────────────────────────────────────────  │
│ Tuition       ₹[value] / year   or  Not available                           │
│ Other fees    ₹[value]          or  Not available                           │
│ Hostel        ₹[value]          or  Not available                           │
│ Effective year [year] · Source [link] · Last verified [date]                │
│                                                                            │
│ ── Placements ───────────────────────────────────────────────────────────   │
│ Published by the institution · [year] · Source [link]                      │
│ [published statistic]  or  Not available                                   │
│                                                                            │
├────────────────────────────────────────────────────────────────────────────┤
│ Guidance, not admission probabilities.  ·  Methodology  ·  Sources         │
└────────────────────────────────────────────────────────────────────────────┘
```

## Tabs / sections

Overview · Courses & seats · Cutoffs · Fees · Eligibility · Placements · Facilities ·
Counselling rounds.

Each optional attribute is nullable and carries its own source and last-verified date.
Missing values read **Not available**; no zero or dash that could be mistaken for a
value.

## States

| State | Behaviour |
|---|---|
| Loading | Header skeleton + section skeletons; `aria-busy`; breadcrumb remains. |
| Not found | "We couldn't find this college." + **Browse colleges**. |
| Partial / unverified | A visible notice lists which sections are unverified; verified sections still render. |
| No trend data | Chart area replaced by "No verified cutoff records for this selection." + table empty state. |
| Error | "We couldn't load this college." + **Try again**. |

## Accessibility notes (WCAG 2.1 AA)

- Tabs follow the WAI-ARIA tabs pattern: `role="tablist"`, arrow-key navigation, focus
  stays on the tab, panel labelled by the tab.
- The trend chart is decorative of the table: it has a text summary and the table
  alternative is always available (not only on request).
- Tables have `<caption>` and `scope="col"`/`scope="row"`; no layout tables.
- Source links are labelled ("Source: [document title], page [n]"), and open in the same
  tab unless marked external.
- Save/Compare buttons expose pressed state (`aria-pressed`); a live region confirms
  actions.
- Headings are hierarchical; long lists are not dumped into one paragraph.
