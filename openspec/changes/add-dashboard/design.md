# Design: add the dashboard

## Context

- **What exists today:**
  - `/` is the temporary Home page: `pages/start.py`, `views/start.py` and `templates/start.html`.
    It holds the "Start from an invoice" card. `invoices/routes.home_with_error` re-renders it
    when an upload is refused.
  - The approved dashboard mockup (`add-ui-components`) is already the real template:
    `pages/dashboard.html`, the `DashboardPage` and `Stat` views in `views/dashboard.py`, and the
    gallery's busy and empty states in `mockups/dashboard_samples.py`. Nothing serves it at `/`
    yet.
  - A set is in the shop while it has an open stay. The unique index `stays_one_open_per_set`
    guarantees at most one per set. A set's status is never stored.
  - "In too long" is computed in SQL in `store.SET_COLUMNS`: the open stay's `checked_in_on` is
    before `(now() AT TIME ZONE tz)::date - make_interval(months => too_long_months)`. The Too
    long search filter uses it.
  - Every check-in, including the one that comes with a new set (`store.start_stay`), and every
    check-out writes one `inventory_history` row: `checked_in` or `checked_out`, with `at`, the
    staff member and the as-recorded RO, location and invoice. Editing a stay's date writes
    `set_changed`, not `checked_in`.
  - `pages.change(HistoryRow)` turns a history row into the `Change` view the history component
    renders. `history.describe` gives the fixed wording.
- **Indexes on history:** `(customer_id, at DESC)` and `(tire_set_id, at DESC)`. Neither serves
  "every check-in since Monday".

## Goals / Non-Goals

**Goals**

- Each number has exactly one SQL definition, shared with the list it links to, so a number and
  its list can't disagree.
- All five numbers and the weekly list come from one consistent read, so they agree with each
  other even while staff are checking sets in and out.
- The real page uses the approved template and views with as few changes as possible.

**Non-Goals**

- No caching, background counting or stored counters. The numbers are counted per request.
- No new table. History and stays already hold everything.

## Decisions

### 1. Layout

```
rollcall/inventory/dashboard.py   GET / : reads the counts and the week, builds DashboardPage
rollcall/inventory/store.py       dashboard_counts(), week_changes(): the SQL
```

The route goes in `inventory/` beside search, because the numbers are inventory counts. The view
types stay in `views/dashboard.py`. The navigation item becomes `NavItem("Dashboard", "/")`.
`pages/start.py`, `views/start.py`, `templates/start.html` and `mockups/start_samples.py` are
deleted, along with the gallery's Home entry. The test that the Home and dashboard upload cards
are the same is no longer needed and is removed with them.

### 2. Shop-wide numbers reuse the set lists' SQL

`SET_FROM` and the "in too long" expression in `SET_COLUMNS` are the definitions search uses.
`dashboard_counts` selects from the same `SET_FROM`. To share one expression instead of copying
it, the in-too-long expression is moved into a named constant that both use:

- **Sets in the shop:** `count(*)` of rows whose open stay `o.id IS NOT NULL`.
- **In too long:** `count(*) FILTER (WHERE <in too long>)`.
- **Customers:** `count(DISTINCT s.customer_id)` over rows with an open stay.

Archived sets and customers can't have an open stay, because the existing archive rules refuse
it, so the counts need no archived filter. Search's In shop filter does exclude archived rows,
and the two still agree. A test pins this agreement: the counts equal what Search's In shop and
Too long filters list, on the same data.

*Alternative considered:* counting through search's Python code (`_search` with a filter). It
would load every set in the shop into Python on each dashboard load. That is wasteful, and the
SQL definition is already the source of truth.

### 3. Weekly numbers and the list come from history

The week starts at `date_trunc('week', now() AT TIME ZONE tz) AT TIME ZONE tz`. PostgreSQL's
`week` is ISO, so it starts on Monday. Converting back keeps Monday 00:00 correct across a
daylight-saving change.

- **Checked in / Checked out:** `count(*) FILTER (WHERE action = ...)` over
  `inventory_history WHERE action IN ('checked_in', 'checked_out') AND at >= week_start`.
- **The list:** the same rows joined to the staff member, the customer's name and the set's name
  parts, ordered `at DESC, id DESC`, with `LIMIT 12`, or no limit for "Show all". Each row
  becomes a `Change` through `pages.change`, with the text prefixed by the customer's name:
  "Renata Kowalczyk: checked in at Rack B3, RO 48213, invoice 900123". The wording's first
  letter is lowered after the colon, as in the approved mockup.

Counting history rows, not stays' `checked_in_at`, makes the total equal to the list by
construction. It also records the owner's rule: "entered this week, whatever the stay's date".
The two timestamps are written in the same transaction, so they never differ.

### 4. One snapshot per page load

The counts, the week's total and its rows are read in one transaction at `REPEATABLE READ`.
That way a check-in saved between two queries can't make Checked in disagree with the list. It
is read-only, so the isolation level can't cause serialization failures.

### 5. "Show all"

`GET /?week=all` lists the whole week. "Show all <n>" links to `/?week=all#this-week`, and the
weekly numbers link to `#this-week`. Any other value of `week` is ignored. "Show all" is a plain
link, with no htmx swap, so it works with a full page load and the browser's Back button. The
view gains `show_all_url: str | None`, set only when the list is cut short. The template shows
it after "the 12 latest of <n>".

*Alternative considered:* paging like search. That is more controls for a list that is read
once and rarely runs past one screen.

### 6. Upload errors render the dashboard

`home_with_error` becomes `dashboard_with_error`. It builds the same `DashboardPage` as `GET /`,
with `upload_error` set, and keeps its status code (413 or 422). `DashboardPage` gains
`upload_error: str | None`, which is passed to `upload_card`. The gallery gains an
"upload-error" state for it.

### 7. Waiting messages

Pages reached by redirect, such as sign-in and the first-admin setup, land on `/`. The dashboard
takes and shows the browser's waiting messages, as search does (`account_store.take_flash`).

## Risks / Trade-offs

- **[A slow weekly count on a large history]** → `at >= week_start` with an action filter has no
  index today. Task 5.2 times it on a large synthetic database. If the page takes over 100 ms, a
  migration adds `CREATE INDEX inventory_history_moves_at ON inventory_history (at) WHERE action
  IN ('checked_in', 'checked_out')`. This is the same check-then-decide approach used in
  add-pdf-prefill 7.3.
- **[The dashboard and search drift apart]** → They share one SQL definition (decision 2). The
  agreement test fails if either changes alone.
- **[The week boundary in the shop's time zone]** → Tests freeze the database clock with
  `SET LOCAL` and a fixed `now()`, or insert history rows with explicit `at` values on both
  sides of Monday 00:00 shop time. One case falls on the week a daylight-saving change happens.
- **[Removing Home breaks links and tests]** → `safe_return` and the sign-in redirects already
  target `/`, which now serves the dashboard. Tests that assert "Rollcall is running" are updated
  to the dashboard.

## Migration Plan

No data migration. An index migration is added only if the timing check calls for one
(Risks). Rollback means redeploying the previous image; nothing in the database changes.
