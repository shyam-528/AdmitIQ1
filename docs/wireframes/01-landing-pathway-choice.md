# 01 - Landing / pathway choice

- **Screen:** landing page with admission-pathway chooser
- **Users:** students (guest or signed in)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/` (not implemented; Phase 1 `/` is a placeholder)

## Purpose

Explain AdmitIQ in one sentence and let a student choose the admission pathway they are
applying through. Only the five supported pathways are offered.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                                          [Colleges]     [Sign in]  │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                            │
│   Find colleges you can realistically get into.                            │
│   Verified admission data, cited to its official source.                   │
│                                                                            │
│   No account needed to start.                                              │
│                                                                            │
│   ── Choose your admission pathway ──────────────────────────────────────   │
│                                                                            │
│   Engineering                                                              │
│   ┌───────────────────┐ ┌───────────────────┐ ┌───────────────────┐        │
│   │ TNEA              │ │ JEE Main          │ │ SRMJEEE           │        │
│   │ Tamil Nadu        │ │ with JoSAA        │ │ SRM campuses      │        │
│   │ counselling       │ │                   │ │                   │        │
│   └───────────────────┘ └───────────────────┘ └───────────────────┘        │
│   ┌───────────────────┐                                                    │
│   │ VITEEE            │                                                    │
│   │ VIT campuses      │                                                    │
│   └───────────────────┘                                                    │
│                                                                            │
│   Medical                                                                  │
│   ┌───────────────────┐                                                    │
│   │ NEET UG           │                                                    │
│   │ MCC + state       │                                                    │
│   │ counselling       │                                                    │
│   └───────────────────┘                                                    │
│                                                                            │
│   How Likely / Possible / Ambitious bands work →  Methodology               │
│                                                                            │
├────────────────────────────────────────────────────────────────────────────┤
│ Guidance, not admission probabilities.  ·  Privacy  ·  Delete my data      │
└────────────────────────────────────────────────────────────────────────────┘
```

## States

| State | Behaviour |
|---|---|
| Loading | Pathway-card skeletons with `aria-busy="true"`; headings remain visible. |
| Empty | "No pathways are available right now." + link to Colleges. Should not occur with a valid API, so it is a safety state. |
| Error | "We couldn't load the pathways." + **Try again** button. Error is announced in a live region. |
| Ready | Grouped list of the five pathways. |

## Data shown

- Pathway name, admission system and a short description from the pathway
  configuration served by the API.
- No counts, cutoffs or statistics on this screen unless they come from verified data.
  If a count is shown it is computed by the API and labelled with its source and date.

## Accessibility notes (WCAG 2.1 AA)

- One `<h1>`; pathway groups use `<h2>`; the page has a skip link to main content.
- Each pathway card is a real link or a radio option in a `<fieldset>` with a
  `<legend>` - not a clickable `<div>`.
- Visible focus ring on every card; cards are reachable in DOM order with Tab.
- Cards are at least 44x44 CSS px and do not rely on colour alone; the pathway name and
  exam are text.
- The "Methodology" link opens the methodology page; external/official links are
  labelled.
- Language is plain (`lang="en"`); no auto-playing media.
