# 07 - Student dashboard

- **Screen:** signed-in (or guest) student home for saved work
- **Users:** students
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/dashboard` (not implemented)

## Purpose

Return to saved colleges, shortlists/predictions and tracker items, and manage personal
data.

> Open question: which of these features work in guest mode (local storage) versus
> requiring sign-in. The API lists saved colleges, saved predictions and the tracker as
> authenticated; guest mode must still work without an account.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                          [Dashboard] [Colleges]   [Account ▾]      │
├────────────────────────────────────────────────────────────────────────────┤
│ Dashboard                                                                  │
│ Welcome back[ optional name].                                               │
│                                                                            │
│ ┌─ Saved colleges ────────────────────────────────┐ ┌─ Saved shortlists ─┐ │
│ │ [College] · [City]            [Open] [Remove]  │ │ [TNEA · year · cat] │ │
│ │ [College] · [City]            [Open] [Remove]  │ │ [n] results         │ │
│ │ or: Nothing saved yet. [Find colleges]         │ │ Methodology v[v]    │ │
│ │                                                │ │ ⚠ Newer verified    │ │
│ └────────────────────────────────────────────────┘ │   data available    │ │
│                                                    │   [Re-run]          │ │
│ ┌─ Tracker ───────────────────────────────────────┐ │ [Open] [Delete]     │ │
│ │ [Event] · closes [date]          [Open]         │ └─────────────────────┘ │
│ │ or: No tracker items. [Browse counselling]     │                         │
│ └────────────────────────────────────────────────┘                         │
│                                                                            │
│ ┌─ Recent predictions ────────────────────────────────────────────────────┐ │
│ │ [Pathway · year · category] · [date] · [n] results      [Open] [Re-run] │ │
│ │ or: No predictions yet. [Start a prediction]                           │ │
│ └─────────────────────────────────────────────────────────────────────────┘ │
│                                                                            │
│ Account: [Profile] [Export my data] [Delete my data]                       │
└────────────────────────────────────────────────────────────────────────────┘
```

## Sections

1. Saved colleges
2. Saved shortlists / predictions (with methodology version and newer-data flag)
3. Tracker items
4. Recent predictions
5. Account actions (export, delete)

## States

| State | Behaviour |
|---|---|
| Loading | Section skeletons; navigation remains usable. |
| Empty section | One-sentence explanation + primary action. |
| Error per section | Section-level error with **Try again**; other sections still load. |
| Session expired | Sign-in prompt with a return path; nothing is silently lost. |
| Saved prediction with newer data | Visible flag and a **Re-run** action; old saved result is kept until replaced. |
| College merged/removed | Item marked "No longer available" with an explanation and a link to the new record if one exists. |

## Accessibility notes (WCAG 2.1 AA)

- Each section has a heading; the page has one `<h1>` and a skip link.
- "Remove"/"Delete" are labelled with the item name and open a confirmation dialog with
  a reason when destructive.
- Newer-data flags are text plus icon, not colour alone.
- Dialogs trap focus, close with Escape and return focus to the trigger.
- The delete-account flow explains exactly what will be deleted before confirming.
