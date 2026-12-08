# 06 - Counselling tracker

- **Screen:** counselling events and personal tracker
- **Users:** students (guest or signed in - see open question)
- **Phase status:** future phase - wireframe only; not implemented in Phase 1
- **Proposed route:** `/counselling` (not implemented)

## Purpose

Show official counselling dates, rounds and deadlines per admission system and state
authority, and let a student keep the ones they care about.

> Access: browsing counselling events is public, but tracker items require a
> signed-in student (Supabase Auth). Guests see the schedule and are asked to sign in
> before adding an item or a reminder.

## Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ AdmitIQ                                          [Colleges]     [Sign in]  │
├────────────────────────────────────────────────────────────────────────────┤
│ Counselling tracker                                                        │
│                                                                            │
│ Filters:  [ Admission system ▾ ]  [ State ▾ ]  [ Status ▾ ]  [ Search ]    │
│                                                                            │
│ ┌─ Timeline ───────────────────────────────┐ ┌─ My tracker ─────────────┐  │
│ │ [Month Year]                             │ │ No saved items yet.      │  │
│ │ ┌──────────────────────────────────────┐ │ │ Add events from the      │  │
│ │ │ [Event title]                        │ │ │ timeline to track        │  │
│ │ │ [System] · Round [n] · [State]       │ │ │ deadlines.               │  │
│ │ │ Opens [date] · Closes [date]         │ │ │                          │  │
│ │ │ Status: Upcoming | Open | Closed     │ │ │ [Event]  Closes [date]   │  │
│ │ │ Source: [official notification]      │ │ │ [Reminder]  [Remove]     │  │
│ │ │ [ Add to my tracker ]                │ │ │                          │  │
│ │ └──────────────────────────────────────┘ │ │ (if signed out)          │  │
│ │ ┌──────────────────────────────────────┐ │ │ Sign in to sync across   │  │
│ │ │ …                                    │ │ │ devices.                 │  │
│ │ └──────────────────────────────────────┘ │ └──────────────────────────┘  │
│ └──────────────────────────────────────────┘                               │
│                                                                            │
│ Dates are shown in [source time zone] as published.  [All sources]         │
└────────────────────────────────────────────────────────────────────────────┘
```

## Event card contents

Event title, admission system, state authority (where applicable), round, opens/closes
dates, status (upcoming / open / closed), official source link, last verified date.

## States

| State | Behaviour |
|---|---|
| Loading | Timeline skeletons; filter bar remains usable. |
| Empty | "No counselling events published for this selection." + link to the official source. Never a guessed date. |
| Error | "We couldn't load counselling events." + **Try again**. |
| Stale schedule | Last-known schedule shown with "Published schedule may have changed - [source]" notice. |
| Saved item removed | Tracker item marked "Event no longer published" with the source link, not silently deleted. |
| Reminder error | Inline message; the saved item remains. |

## Rules

- Dates come only from official notifications, stored with source and timestamp; no
  inferred or typical dates.
- When a schedule changes, the new version is shown and the old one is marked
  superseded.
- No colour-only status: status is written as text.
- Deadlines are not personalised advice.

## Accessibility notes (WCAG 2.1 AA)

- Filters have labels; the result count is announced politely.
- Dates use `<time datetime="...">`; the time zone is written out.
- Status is text ("Open", "Closed"), not a coloured dot alone.
- "Add to my tracker" announces success in a live region and keeps focus.
- The timeline is an ordered list; each event is a heading + description, navigable by
  screen reader.
- Reminder controls are labelled ("Remind me 3 days before [event]").
