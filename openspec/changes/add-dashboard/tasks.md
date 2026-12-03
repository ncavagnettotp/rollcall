# Tasks: add the dashboard

Work one task at a time. For each behavior, write the test first and see it fail, then make it
pass. All test data is invented. Tick each task with an indented "Note:" saying what was done.

## 1. Gallery first (owner review)

- [x] 1.1 Add the view fields and gallery states (design 5 and 6), with invented data:
  - `DashboardPage` gains `show_all_url: str | None` and `upload_error: str | None`.
  - `pages/dashboard.html` shows "Show all <n>" after "the 12 latest of <n>" when
    `show_all_url` is set, and passes `upload_error` to `upload_card`.
  - The busy state links "Show all 27". A new "whole-week" state lists all 27 with no link. A
    new "upload-error" state shows the card with "This file isn't a PDF. Choose the invoice PDF
    exported from Protractor."
  - The gallery's Home page and its states are removed, with `mockups/start_samples.py` and the
    test comparing Home's and the dashboard's upload cards.
  - Tests in `tests/test_mockups.py`: `DASHBOARD_STATES` is `["busy", "whole-week", "empty",
    "upload-error"]`. Busy has `href=".../dashboard/whole-week#this-week"` and "Show all 27".
    Whole-week lists 27 changes and no "Show all". Upload-error shows the message inside the
    card. Every state is covered by the existing light/dark switch test.
  Note: done 2026-12-03. `DashboardPage` has `show_all_url` and `upload_error`, both defaulting
  to None. The template adds "Show all <n>" after "the 12 latest of <n>". The whole week is the
  busy state's 12 lines plus 15 invented Monday check-ins: 23 in and 4 out, matching the numbers.
  To make room for them, the busy state's two oldest lines moved later on Monday, to 4:47 pm and
  5:12 pm shop time; nothing else in the approved state changed. The gallery's Home page, its two
  states, `start_samples.py` and the Home tests are gone. The real Home page stays until 4.2.
  The 8 new and changed tests failed first, then passed. `scripts/test.sh`: ruff clean, 1557 passed.
- [ ] 1.2 The owner reviews the busy, whole-week and upload-error states in the gallery, in light
  and dark. Changes go back into 1.1 before anything else is built.

## 2. Shop-wide numbers

- [ ] 2.1 Write `tests/test_dashboard_counts.py` for `store.dashboard_counts(conn, shop_timezone)`
  (design 2), using `make_customer`, `make_set` and check-in/out through the store:
  - Sets in the shop counts open stays only. A set with two finished stays and one open counts
    once. Checked-out sets don't count.
  - Customers counts each customer with a set in once: two customers with three sets in → 2.
  - In too long, with the setting at 6 and shop today 11/18/2026: checked in 5/17 counts, 5/18
    doesn't. Changing the setting to 8 changes the count.
  - Agreement: on the same data, the counts equal what Search's In shop filter lists (sets and
    customers) and what the Too long filter lists (sets).
  - An empty database gives all zeros.
- [ ] 2.2 Implement `dashboard_counts`. Move the in-too-long expression into one named constant
  used by both `SET_COLUMNS` and the counts. `tests/test_search.py` still passes unchanged.

## 3. This week

- [ ] 3.1 Write `tests/test_dashboard_week.py` for `store.week_start(conn, shop_timezone)` and
  `store.week_changes(conn, shop_timezone, limit)` (design 3). Insert history rows with explicit
  `at` values around the boundary:
  - Monday 00:00 shop time is in the week; Sunday 23:50 is not. One case is the week after a
    daylight-saving change in the shop's zone.
  - A check-in entered this week with a stay dated last Friday counts. A new set's first
    check-in counts. Editing a stay's date (`set_changed`) doesn't.
  - In and out in the same week counts once in each.
  - A line for a set archived since is still listed.
  - Rows come newest first. `limit=12` returns 12 of 27 with total 27, Checked in 23 and Checked
    out 4. `limit=None` returns all 27.
  - A line's text is "Renata Kowalczyk: checked in at Rack B3, RO 48213, invoice 900123", by
    the staff member's name, linking to the set.
- [ ] 3.2 Implement `week_start` and `week_changes`, reusing `pages.change` and
  `history.describe` for the wording.

## 4. The page

- [ ] 4.1 Write `tests/test_dashboard_page.py` against the app, signed in:
  - `GET /` shows the five labels in order, the numbers from the data, "over 6 months", "with a
    set in the shop", "this week, since Monday <date>" twice, the search box, the upload card,
    New customer and This week. The navigation has Dashboard as the current item and no Home.
  - Each shop-wide number links to `/search?q=&filter=in_shop` or `filter=too_long`, and the
    page those links open lists the same counts. The weekly numbers link to `#this-week`.
  - In too long carries the warning style only when above 0.
  - With 27 changes: 12 lines, "the 12 latest of 27", and a "Show all 27" link to
    `/?week=all#this-week`, which lists 27 with no link. `?week=other` is ignored.
  - An empty shop shows zeros and "Nothing checked in or out this week (since Monday <date>)."
  - A waiting message (e.g. after first-admin setup) is shown once.
  - Not signed in → sent to sign in.
  - The numbers and the list come from one read (design 4): a check-in committed by a second
    connection while the page is being built never makes the list's total differ from Checked
    in plus Checked out. Test this by asserting the invariant on pages rendered while another
    thread checks sets in and out in a loop.
- [ ] 4.2 Implement `rollcall/inventory/dashboard.py` and wire it into `main.py` with
  `NavItem("Dashboard", "/")`. Delete `pages/start.py`, `views/start.py` and
  `templates/start.html`.
- [ ] 4.3 Upload errors (design 6): update `tests/test_invoice_upload.py` so each refused upload
  shows the dashboard (its five numbers) with the message on the card and the same status code.
  Then replace `home_with_error` with `dashboard_with_error`.
- [ ] 4.4 Update the tests that expected Home: `tests/test_frame.py` ("Start page in the frame"
  and the narrow-screen check now see the dashboard), `tests/test_components.py`'s nav examples,
  and any others the full suite turns up. `scripts/test.sh` passes in full.

## 5. Running stack

- [ ] 5.1 Rebuild and start a throwaway stack (`docker compose -p rollcall-walk`, port 8091).
  Walk it in a browser with invented data: sign in lands on the dashboard; add a set; check it
  in from an invoice; check another out. Each number and This week change on reload, and each
  link opens a list that agrees with its number. Check light, dark and 360 pixels wide.
- [ ] 5.2 Timing (design, Risks): on a scratch database with 5,000 customers, 8,000 sets and
  100,000 history rows (synthetic, scattered over three years), time `GET /` and `?week=all`.
  Over 100 ms → add the partial index from design.md as migration `0004`, retime, and record
  both. Otherwise record the time and add no index.

## 6. What to try (shop owner, in a browser)

- [ ] 6.1 Owner sign-off:
  1. Run `docker compose up -d --build` and sign in. You land on the Dashboard; the navigation
     says Dashboard, not Home.
  2. Compare Sets in the shop and Customers with what you expect. Press each: Search opens on In
     shop and lists that many sets and customers.
  3. Press In too long. Search opens on Too long with that many sets. In Admin settings, change
     the months, come back and reload: the number and "over <n> months" follow.
  4. Check a set in, then check another out. Reload: Checked in and Checked out each went up by
     one, and both are the newest lines under This week with your name.
  5. Check a set in with last week's date. It still counts this week.
  6. If more than 12 lines are listed, press Show all and see the whole week.
  7. On the dashboard, upload a file that isn't a PDF. The card says so, and the dashboard is
     still there. Upload a real invoice: the form opens as before.
  8. Look at the dashboard on your phone and in dark mode. It matches the gallery you approved.

## Workflow follow-up

- After owner sign-off: `openspec archive add-dashboard`, then verify that
  `openspec/specs/dashboard` exists and `platform` and `pdf-prefill` have the changed
  requirements. Then tick 5.6 in `plan-rollcall-rewrite/tasks.md`.
