# 02 - Dynamic pathway form

- **Screen:** pathway form, generated from the API's declarative form schema
- **Users:** students (guest or signed in)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/predict/[pathway]` (not implemented)
- **Example shown:** TNEA. JEE, SRM, VIT and NEET render different fields from the same
  schema-driven layout.

## Purpose

Ask only for what the chosen pathway needs. The client (Zod) and server (Pydantic)
validate from the same schema definition, so a new pathway is configuration, not a new
page.

## Layout (desktop)

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                                          [Colleges]     [Sign in]  │
├────────────────────────────────────────────────────────────────────────────┤
│  ← All pathways                                                            │
│                                                                            │
│  TNEA prediction                                          Step 1 of 1      │
│  Tamil Nadu Engineering Admissions                                         │
│                                                                            │
│  ┌─ Error summary (only after a failed submit) ────────────────────────┐   │
│  │ Please fix 2 fields.                                                │   │
│  │ • Maths mark must be between [min] and [max].  (go to field)        │   │
│  └──────────────────────────────────────────────────────────────────────┘   │
│                                                                            │
│  ── Your marks ───────────────────────────────────────────────────────────  │
│  Maths mark *                     Physics mark *                           │
│  [                    ]           [                    ]                   │
│  [hint from schema]               [hint from schema]                        │
│                                                                            │
│  Chemistry mark *                 12th board marks *                       │
│  [                    ]           [                    ]                   │
│                                                                            │
│  ── Exam details ─────────────────────────────────────────────────────────  │
│  Board *  [ Select board            ▾ ]     Exam year * [ Select year  ▾ ] │
│                                                                            │
│  ── Category and eligibility ─────────────────────────────────────────────  │
│  Category * [ Select category        ▾ ]                                   │
│  Nativity eligibility *  ( ) Eligible in Tamil Nadu  ( ) Not eligible     │
│                                                                            │
│  ── Preferences (optional) ───────────────────────────────────────────────  │
│  Preferred districts  [ multi-select ]     Preferred branches [ multi ]    │
│  Government / private [ Any ▾ ]            Annual budget     [ ₹ amount  ]  │
│                                                                            │
│  i  Your TNEA cutoff is calculated by AdmitIQ from your marks using the    │
│     official rule for your exam year. You never type the cutoff.          │
│  i  You can use AdmitIQ without an account. We store only what we need.    │
│                                                                            │
│                                        [ Reset ]   [ See my shortlist → ]  │
└────────────────────────────────────────────────────────────────────────────┘
```

## Field rules

- Fields come from `GET /api/v1/pathways/{id}/form-schema`; the wireframe is illustrative
  and the schema is authoritative.
- Required fields are marked `*` in text, not only by colour.
- Marks/ranks are range-checked; a derived value such as the TNEA cutoff is computed by
  the backend from versioned rule data and is never an input.
- Optional preference fields never block submission; leaving them blank simply matches
  fewer preferences.
- The student can reset the form; reset does not submit anything.

## States

| State | Behaviour |
|---|---|
| Loading schema | Field skeletons with `aria-busy`; heading and back link remain. |
| Schema error | "This pathway form couldn't load." + **Try again** / back to pathways. |
| Invalid field | Inline message under the field, `aria-invalid="true"`, linked by `aria-describedby`. |
| Submitting | Submit button shows a spinner and is disabled; a status message says "Checking verified admission data…". |
| Server error | Error summary at top with a retryable message; entered values are kept. |
| Rate limited | Plain message with when to retry; values are kept. |

## Accessibility notes (WCAG 2.1 AA)

- Every control has a persistent visible `<label>`; placeholders are never the label.
- Groups use `<fieldset>` + `<legend>`; required fields use `required`/`aria-required`.
- On failed submit, focus moves to the error summary; each error links to its field.
- Error text is not colour-only and is announced in a polite live region.
- Keyboard: native selects and inputs; no custom widget without full ARIA support.
- Hints and privacy notes are programmatically associated with the relevant field or
  region.
- Touch targets at least 44x44 px; one column on mobile.
