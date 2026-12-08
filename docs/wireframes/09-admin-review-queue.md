# 09 - Admin review queue

- **Screen:** review queue
- **Users:** `admin` and `reviewer`
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/admin/review` (not implemented)

## Purpose

Verify extracted admission records against the source document. Each extracted value is
shown beside its verbatim source snippet or PDF page. LLM-extracted records are always
`pending_review`.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ Admin       Sources  Jobs  [Review queue]  Conflicts  Coverage     │
├────────────────────────────────────────────────────────────────────────────┤
│ Review queue                                                               │
│ Filters: [System ▾] [Source ▾] [Method ▾] [Confidence ▾] [Status ▾]         │
│                                                                            │
│ ┌─ Queue ([n]) ──────────┐ ┌─ Record [id] ────────────────────────────────┐ │
│ │ ▸ [College] · [Branch] │ │ [College] · [Campus] · [Branch]              │ │
│ │   [year] · [category]  │ │ System [..] · Exam year [..] · Round [..]     │ │
│ │   [method] · [status]  │ │ Quota [..] · Category [..] · Type [..]        │ │
│ │ ▸ …                    │ │                                              │ │
│ │                        │ │ ┌─ Extracted values ─────────────────────┐   │ │
│ │ [ ] Select all         │ │ │ Field     │ Value      │ Snippet check  │   │ │
│ │ [ Bulk approve ]       │ │ │ Opening   │ [value]    │ ✓ verbatim     │   │ │
│ │ [ Bulk reject ]        │ │ │ Closing   │ [value]    │ ✓ verbatim     │   │ │
│ │                        │ │ │ Seats     │ [value]    │ ✗ not found    │   │ │
│ │                        │ │ └──────────────────────────────────────────┘   │ │
│ │                        │ │                                              │ │
│ │                        │ │ ┌─ Source: [document title] p.[n] ────────┐   │ │
│ │                        │ │ │ [verbatim snippet around the values]    │   │ │
│ │                        │ │ │ …                                       │   │ │
│ │                        │ │ └──────────────────────────────────────────┘   │ │
│ │                        │ │ [Open PDF page] [Open source URL]             │ │
│ │                        │ │                                              │ │
│ │                        │ │ Validation: [warnings/errors]                │ │
│ │                        │ │ Source tier [1|2|3] · Confidence [..]         │ │
│ │                        │ │                                              │ │
│ │                        │ │ [ Approve ] [ Edit & approve ] [ Reject ]    │ │
│ │                        │ │ Reason * [                                 ] │ │
│ └────────────────────────┘ └──────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────────────┘
```

## Rules

- A record whose numbers cannot be found verbatim in the source text cannot be approved.
- Approve / reject / edit-and-approve and bulk actions require a reason; bulk actions
  show how many records are affected before confirming.
- Every decision writes a `verification_logs` entry (actor, decision, reason, timestamp).
- Editing a value keeps the original extracted value in the audit trail.
- Records from tier 3 sources can only suggest leads, never publish.

## States

| State | Behaviour |
|---|---|
| Loading | Split-pane skeletons; filters stay visible. |
| Empty queue | "Nothing to review." + link to jobs/coverage. |
| Error | "We couldn't load the queue." + **Try again**; no partial action buttons. |
| PDF unavailable | Snippet-only view with a notice; approval requires the snippet check. |
| Conflict detected | Inline warning linking to the conflict; approval blocked until resolved or explicitly overridden with a reason. |
| Bulk result | Summary "Approved [n], rejected [n], skipped [n]" announced politely. |

## Accessibility notes (WCAG 2.1 AA)

- The two panes are landmarks (`<main>` and a complementary region); focus order follows
  the visual order.
- Snippet check marks (✓/✗) also have text ("verbatim match", "not found"), not icon or
  colour alone.
- Selection checkboxes have accessible names including the record identifier.
- Bulk confirmation is a modal dialog with focus trap and a count in its label.
- The source snippet is selectable text and is not truncated only by CSS; a "show more"
  control is keyboard accessible.
- Status changes are announced in a live region; the queue count updates.
