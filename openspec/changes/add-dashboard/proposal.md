# Proposal: add the dashboard

## Why

Staff need to see the state of the shop the moment they sign in: how many sets are here, which
have been here too long, and what came in and went out this week. Today `/` is a temporary Home
page that only says Rollcall is running and holds the invoice upload. This is sixth in the build
order in `plan-rollcall-rewrite/design.md`. The stats were chosen by the owner (Q6), the weekly
links were approved with the dashboard mockup on 2026-11-27, and every number can now be counted
from real data: stays and the "in too long" setting exist since `add-accounts` and
`add-customers-and-tire-inventory`, and the upload card since `add-pdf-prefill`.

## What Changes

- **The dashboard replaces the temporary Home page at `/`.** Navigation's "Home" becomes
  "Dashboard". The page is the approved mockup: five numbers, the search box, the "Start from an
  invoice" card, New customer, and this week's check-ins and check-outs.
- **Five numbers, each with one exact counting rule:**
  - **Sets in the shop:** sets with an open stay (checked in, not yet checked out).
  - **In too long:** sets in the shop whose current stay began before the same day *N* months
    ago, *N* being the shop's "in too long" setting. This is the same rule the Too long search
    filter already uses, so the two always agree.
  - **Checked in (this week):** check-ins **entered** since Monday 00:00 in the shop's time
    zone, counted by when staff pressed Check in, not by the stay's date (owner's choice,
    2026-12-03). A check-in entered on Monday for an invoice dated last Friday counts this week.
  - **Checked out (this week):** check-outs entered since Monday 00:00, shop time.
  - **Customers:** customers with at least one set in the shop.

  Each counts an event or a set once. A set checked in and out in the same week counts once in
  each weekly number. Archived customers and sets never have a set in the shop, so they are never
  counted as in the shop; a weekly check-in or check-out still counts if its set was archived
  later.
- **Each number links to its list.** Sets in the shop and Customers open Search with the In shop
  filter; In too long opens the Too long filter. The two weekly numbers jump to "This week" on the
  dashboard, because search has no date filter. The number shown and the list it opens always
  agree.
- **This week's list.** The latest 12 check-ins and check-outs since Monday, newest first, each
  with the time, the staff member, the customer, the history wording and a link to the set. When
  there are more, "Show all <n>" lists the whole week on the same page.
- **The upload card moves to the dashboard.** A refused upload shows the dashboard again with
  the message on the card, as Home did.
- **The temporary Home page goes:** its route, template, view and gallery states.

## Capabilities

### New Capabilities

- `dashboard`: the dashboard page, its five numbers and their counting rules, where each number
  links, and this week's list.

### Modified Capabilities

- `platform`: "Shared page frame": the scenarios that open `/` see the dashboard instead of the
  "Rollcall is running" page.
- `pdf-prefill`: "Uploading an invoice": the card is on the dashboard, no longer on Home.

`tire-inventory` does not change: its "Search filters" requirement already has "Too long from the
dashboard". `audit-history` does not change: the weekly list uses its wording.

## Out of scope

- **New stats** beyond the five (e.g. counts per rack or per season), charts, trends and
  comparisons with earlier weeks.
- **Choosing another week** or a date range, and a date filter on Search.
- **Live updating.** The numbers are counted each time the page is loaded; they don't change
  while it stays open.
- **Per-staff numbers** ("my check-ins").
- **Changing the "in too long" setting from the dashboard.** It stays in Admin settings.
- **Storage billing, reminders** or messages to customers about sets in too long.
- **Hosting, HTTPS and backups:** `add-operations`.

## Impact

- **New code:**
  - `rollcall/inventory/dashboard.py`: the route for `/` and the dashboard's counts and weekly
    list.
- **Changed code:**
  - `inventory/store.py`: the counts and the week's check-ins and check-outs, using the same
    "in shop" and "in too long" SQL as the set lists.
  - `views/dashboard.py`: "Show all" for the weekly list, and the upload card's error.
  - `pages/dashboard.html`: renders both.
  - `invoices/routes.py`: a refused upload re-renders the dashboard.
  - `main.py`: the dashboard's route and navigation item replace Home's.
  - The mockup gallery: the dashboard gains "Show all" and upload-error states; the Home page's
    states go.
- **Removed code:** `pages/start.py`, `views/start.py`, `templates/start.html`,
  `mockups/start_samples.py`.
- **Data:** no new tables. A timing check on a large synthetic database decides whether history
  needs an index on its time for the weekly counts.
- **No new dependencies.**
