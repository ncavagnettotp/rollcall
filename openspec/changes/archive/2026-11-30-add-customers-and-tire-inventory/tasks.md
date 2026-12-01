# Tasks: add customers and tire inventory

Specs: `specs/customers/spec.md`, `specs/tire-inventory/spec.md`, `specs/audit-history/spec.md`.
Design: `design.md`. Each behavior is test-first: write the test, see it fail, implement, see it
pass. "Passes" means `scripts/test.sh` is green (ruff check, ruff format check, pytest).

## 1. Storage and rules

- [x] 1.1 Write `tests/test_inventory_schema.py` against the migrated test database:
  - `0002_inventory.sql` makes `customers`, `tire_sets`, `stays` and `inventory_history` (design 2)
  - a second open stay for the same set is refused by the unique index; two closed stays and one
    open are allowed
  - a stay checked out before it was checked in is refused
  - `season`, the four accessories and `inventory_history.action` refuse values outside their lists;
    the accessories default to `unknown`
  - `UPDATE`, `DELETE` and `TRUNCATE` on `inventory_history` raise and leave the rows
  - the same three still raise on `admin_history` after its trigger moves to the shared function
  - Verify: the tests fail. Then write the migration and verify they pass, with
    `tests/test_accounts_schema.py` still green.
- [x] 1.2 Write `tests/test_inventory_rules.py` for `rollcall/inventory/rules.py` (design 4):
  - sizes: every typed form in the "Tire sizes" scenarios gives its standard form; `P225/60R17`,
    `LT265/70R17` and `245/40ZR18` keep their prefix or `ZR`; `22555`, `245`, `abc` and empty give
    `None`; the size digits of a staggered set are both sizes' digits
  - phones: `555.014.2271`, `(555) 014-2271` and `1-555-014-2271` give `(555) 014-2271`;
    `555-01` and 12 digits are errors
  - names, email, VIN (`jf2example00001` → the 15-character message; 17 → capitals), the text
    limits and their messages, exactly as in the specs
  - check-in dates: tomorrow → "The date can't be after today."; before the last check-out → the
    "Use 4/20/2026 or later" message; a malformed date → "Enter a date."
  - Verify: the tests fail. Then implement `rules.py` and verify they pass.

## 2. Customers

- [x] 2.1 Template and view changes (design 8):
  - `CustomerForm` and `TireSetForm` gain `version` and `hidden`, rendered as hidden inputs (the
    `hidden_fields` component)
  - `segmented` gains `error`
  - The fixtures moved to 2.2, since they insert through `store`, which 2.2 writes.
  - Verify: new tests in `tests/test_components.py` show the hidden inputs and the choice error,
    and `tests/test_mockups.py` passes unchanged.
- [x] 2.2 Add `make_customer`, `make_set`, `stay_rows` and `history_rows` to `tests/conftest.py`
  (inserting through `store`). Write `tests/test_customer_new.py`:
  - **The form:** `/customers/new` shows the empty form (Search's New customer button is checked
    in 5.2, with the Search page).
  - **Saving:**
    - a valid save leads to the customer view with "Customer added. Add their first tire set."
    - the customer has exactly the cleaned values
    - one `customer_added` history row names the staff member
  - **Mistakes:** each mistake in the "Customer details" scenarios re-renders with 422, its
    message and the typed values. Empty phone fields are ignored, and no phone at all is an
    error.
  - **Duplicates:**
    - the same name (other case, extra spaces) or the same phone digits shows the "Already a
      customer?" card, saves nothing and says "Save as a new customer"
    - archived customers are included
    - saving with `duplicates_seen` saves a second customer
  - **Two staff at once:** while one save is still in its transaction, the other saves the same
    person without waiting; both are kept, each with its history row, and the next try shows both.
  - Verify: the tests fail. Then implement `store` (customers), `customers.py` (new and create)
    and verify they pass.
- [x] 2.3 Write `tests/test_customer_view.py` and `tests/test_history_wording.py`:
  - **The groups:** the view lists in the shop (longest in first), out (most recently out first)
    and archived (most recently archived first), with the right button on each.
  - **No sets:** shows "No tire sets yet."
  - **Unknown ids:** an unknown id and `/customers/abc` give 404.
  - **History:**
    - lists the customer's and their sets' rows newest first, with names and set links
    - every action in design 6 renders its fixed wording, including "Removed the <label>", the
      "Checked in" variants without a location or RO, and "Changed the notes"
    - a turned-off staff member's lines still show their name
  - Verify: the tests fail. Then implement GET `/customers/{id}` and `history.py`, and verify
    they pass.
- [x] 2.4 Write `tests/test_customer_edit.py`:
  - **Saving:** a save changes the values and adds one `customer_changed` row per changed field,
    with from and to.
  - **An unchanged save:** adds nothing and doesn't raise the version.
  - **Stale versions:** a stale version answers 409 with the conflict card (name and time), keeps
    the typed values and carries the new version. Saving that form again succeeds.
  - **Two threads** editing with the same version: one saves, the other gets 409. Run 20 rounds.
  - **Archived customers:** the edit address and POST are refused with the archived message.
  - Verify: the tests fail. Then implement and verify they pass.
- [x] 2.5 Write `tests/test_customer_archive.py`:
  - **Archiving:**
    - archiving with every set out removes the set buttons and Add tire set, and adds
      `customer_archived` (hidden from search: checked in 5.2 with the Archived filter)
    - with a set in the shop, there is no button, and the POST is refused with the "Check out every
      tire set" message
  - **Restoring:** brings back each set as it was, including sets archived on their own.
  - **Pressing twice:** gives "Already archived by <name> at <time>." and one row; two staff
    archiving at the same moment, 20 rounds, give one archive and one "Already".
  - The race between archiving a customer and checking in one of their sets needs check-in, so it
    is in 4.3.
  - Verify: the tests fail. Then implement archive and restore, and verify they pass.

## 3. Tire sets

- [x] 3.1 Write `tests/test_set_new.py`:
  - **The form:** "Add tire set" opens the form with today's date and "Save and check in".
  - **Saving:**
    - a valid save makes a set with one open stay and leads to the set page with "Checked in.
      Rack B3, RO 48213."
    - it adds `set_added` and `checked_in` rows
  - **Mistakes:**
    - the three-mistake case gives 422 with the specs' messages
    - "Stored" not chosen gives its message beside the choice
    - untouched accessories are stored as unknown
  - **Archived customers:** a POST for an archived customer is refused.
  - Verify: the tests fail. Then implement and verify they pass.
- [x] 3.2 Write `tests/test_set_page.py`:
  - **The page:** shows the name (one size, staggered, no brand), the badge, the customer with
    phones, the details, the Where card and every stay newest first, with the "N stays" count.
  - **Buttons by status:** in shop, out, archived, and customer archived (no buttons, with the
    message).
  - **In too long:** with 6 months and today, a stay from today minus 6 months minus 1 day is in
    too long, and one from exactly 6 months ago is not. After the setting changes to 8, it isn't.
  - **Unknown ids:** give 404.
  - Verify: the tests fail. Then implement GET `/sets/{id}` and verify it passes.
- [x] 3.3 Write `tests/test_set_edit.py`:
  - **Saving:**
    - an edit saves and adds one `set_changed` row per field, with from and to
    - while in the shop, the form shows the open stay's date, RO and location, and changing them
      updates that stay with its own rows
    - the check-in date rules apply
  - **Stale versions:** a stale version gives 409 with the conflict card.
  - **Checked out while editing:** a check-out between opening and saving gives 409 (imitated in
    the database here; 4.1 checks the real check-out raises the version).
  - **Two threads** editing with the same version: one saves. Run 20 rounds.
  - **Archived sets:** are refused.
  - Update `mockups/tire_set_samples.edit` and `save_conflict` to show the current stay (design 9).
  - Verify: the tests fail. Then implement, and verify that they and `tests/test_mockups.py`
    pass.

## 4. Check in, check out, archive

- [x] 4.1 Write `tests/test_check_out.py`:
  - **Checking out:**
    - it closes the open stay with today's date, adds `checked_out` and raises the set's version,
      so an edit form opened before it is refused (the 3.3 scenario, with the real check-out)
    - it returns to `back` (the set page, the customer view, or a search with its query, filter
      and page) with "Checked out <set name>."
    - a foreign or absolute `back` leads to the set page
  - **A set that is out:** gives "Already checked out by <name> at <time>." and changes nothing.
  - **Two threads pressing Check out at once:** one check-out and one history row. Run 20 rounds.
  - Verify: the tests fail. Then implement and verify they pass.
- [x] 4.2 Write `tests/test_check_in.py`:
  - **The step:** opens with today's date.
  - **Checking in:**
    - a valid check-in starts a new stay, keeps earlier stays unchanged and adds `checked_in`
      with location and RO
    - the message drops a missing location or RO
  - **Mistakes:** date errors give 422.
  - **A set already in the shop:** gives "Already checked in by…".
  - **Archived set or customer:** each is refused with its message.
  - **Two threads checking in at once:** one stay and one history row. Run 20 rounds.
  - **The unique index:** when the lock is bypassed (a test calling the insert directly), the
    unique index still refuses a second open stay.
  - Verify: the tests fail. Then implement and verify they pass.
- [x] 4.3 Write `tests/test_set_archive.py`:
  - **Archiving:** works only while out, and its refusal message is right.
  - **Restoring:** makes the set out with its stays unchanged. Restoring under an archived
    customer is refused.
  - **History:** archive and restore each add one row.
  - **Pressing twice:** gives "Already archived by…".
  - **Two threads archiving at once:** one row. Run 20 rounds.
  - **Archiving a customer while a set is checked in, in two threads at once:** exactly one
    succeeds, and the customer is never archived with a set in the shop. Run 20 rounds.
  - Verify: the tests fail. Then implement and verify they pass.

## 5. Search

- [x] 5.1 Write `tests/test_search.py` for matching:
  - **Sizes:** `2256017` and `225/60R17` find the same customers, with "size 225/60R17".
  - **Names and phones:** `kowalczyk`, `renata k` and `014-2271` find Renata with all her sets
    that aren't archived.
  - **Words across customer and set:** `renata alenza` lists only the Alenza set, with "1 more
    set on their page".
  - **Other fields:** VIN, plate, vehicle, brand, a past RO and the current location each find
    the set and say what matched.
  - **Special characters:** `%` and `_` typed are matched literally.
  - **Limits:** a 300-character query is cut, not an error.
  - **Nothing typed under All:** asks for a search.
  - Verify: the tests fail. Then implement `search.py` and verify they pass.
- [x] 5.2 Extend `tests/test_search.py` for filters and pages:
  - **Each filter:** lists what design 7 says, and keeps the query.
  - **Order:** In shop and Too long are longest in first. Too long has its note with the
    current setting's months.
  - **Archived:** shows archived customers and archived sets with its note; an archived customer
    is found by no other filter.
  - **The archived link:** shows only when the search finds nothing but archived records.
  - **Paging:** 45 customers give pages 1–20, 21–40 and 41–45 with the right counts and links.
  - **New customer** on Search opens `/customers/new`.
  - **Navigation:** has Search, and the frame tests' "no dead links" check passes for staff and
    admin.
  - Verify: the tests fail. Then implement and verify they pass.

## 6. Running stack

- [x] 6.1 Rebuild and start the stack (`docker compose up -d --build --wait`). In a browser as a
  signed-in staff member:
  - add a customer, trigger the duplicate card and open the existing customer
  - add a set, check it out from search, check it in again, edit its location, archive and
    restore it
  - archive and restore the customer
  - Run the page check script against `/search` (empty, a query, each filter), a customer view,
    the new-customer form with errors, the new-set form with errors (the Stored choice's error), a
    set page, its edit form and its check-in step, at 360
    and 1280 px, light and dark.
  - Verify: everything behaves as in the specs, with 0 console errors, no sideways scroll and
    clean `docker compose logs app`.
  - Note: run on a throwaway copy (`docker compose -p rollcall-walk`, port 8091) so the dev data
    is untouched. It found that the search page never showed waiting messages, so "Checked out
    <set>." after Check out in results turned up on the next set or customer page instead; fixed,
    with a test in `tests/test_check_out.py`. The only console line is the browser's own note of
    the 422 status when a form comes back with its errors.
- [x] 6.2 Concurrency check on the running stack: two signed-in staff sessions (curl with
  separate cookie jars and an `Origin` header) each press Check out, then Check in, on the same
  set in parallel, 20 rounds.
  - Verify: the set never has two open stays, the answers are one success and one refusal per
    round, there are exactly 40 history rows, and the logs have no errors.
  - Note: run on the throwaway copy from 6.1. Each won some presses (check out 10 and 10, check
    in 11 and 9), so the presses really did collide.
- [x] 6.3 Search speed: seed a scratch database (not the dev data) with 5,000 invented customers
  and 10,000 sets with about 30,000 stays. Time a name search, a size search, Too long and
  Archived, each on its first and last page.
  - Verify: each answers in under 0.5 s. If not, add the `pg_trgm` indexes in a new migration
    (design 7) and measure again.
  - Note: slowest of 5 runs, first and last page: name 0.08 s, size 0.08 s, Too long 0.14 s,
    Archived 0.12 s; a one-letter search matching 4,827 customers 0.29 s. No indexes needed.

## 7. What to try (shop owner, in a browser)

- [x] 7.1 Owner sign-off:
  1. Run `docker compose up -d --build` and sign in. Open Search: it asks you to type something.
  2. Press New customer and save one with only a first name: the missing values are named. Fix
     them and save. Their page says to add their first tire set.
  3. Press New customer again with the same phone number: Rollcall shows the customer you just
     made instead of saving. Open them.
  4. Press Add tire set. Type the size as `2256017`, choose On wheels, leave the accessories
     alone, type an RO and a rack, and save. The set shows `225/60R17`, In shop, Unknown for the
     accessories, and the rack.
  5. Open Search and type `225/60`: the customer and set are found. Press Check out there: you
     stay on the search, with a message.
  6. Open the set and press Check in. Try tomorrow's date to see the message, then use today with
     a different rack. The set shows two stays.
  7. Press Edit, change the rack and the brand, and save. The customer's history lists each
     change with your name and the time.
  8. Open the same set's Edit in a private window signed in as someone else. Save in one window,
     then in the other: the second shows who changed it and keeps what you typed.
  9. Check the set out, press Archive, then search for it: it's gone, until you choose the
     Archived filter. Restore it.
  10. Archive the customer, then restore them.
  11. In Admin settings, set "In too long" to 1 month. Add a second set to the customer with a
      check-in date two months ago: it is marked In too long and appears under Search's Too long
      filter. Set the setting back to 6: the mark goes away.
  12. Look at the edit form of a set in the shop: it now has the Check in card (date, RO,
      location). This is the one change to an approved page.

## Workflow follow-up

- After owner sign-off: `openspec archive add-customers-and-tire-inventory`, then verify that
  `openspec/specs/customers`, `tire-inventory` and `audit-history` exist. Then tick 5.4 in
  `plan-rollcall-rewrite/tasks.md`.
