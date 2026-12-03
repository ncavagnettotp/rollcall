# Tasks: add PDF pre-fill

Specs: `specs/pdf-prefill/spec.md`, `specs/tire-inventory/spec.md`, `specs/audit-history/spec.md`.
Design: `design.md`. Each behavior is test-first: write the test, see it fail, implement, see it
pass. "Passes" means `scripts/test.sh` is green (ruff check, ruff format check, pytest). Real
invoices never leave `samples/private/` and their values are never printed, committed or put in
the gallery.

## 1. Gallery first (owner review)

- [x] 1.1 Move the PDF writer out of `scripts/make_sample_invoice.py` into
  `rollcall/mockups/pdf_writer.py` as `write_pdf(pages) -> bytes`, with several pages (design 11).
  - Verify: the existing gallery test confirming that the committed `sample-invoice.pdf` is exactly
    what the script makes still passes, unchanged.
  - Note: `write_pdf` takes `Page`s (text lines and rules), and with one page it keeps the
    sample's old object order, so the regenerated file is byte for byte the committed one. New
    `tests/test_pdf_writer.py` covers two pages, the cross-reference table and escaping.
- [x] 1.2 Add the view fields and gallery states (design 10), all with invented data:
  - move the upload card into `components/upload.html` with its optional error
  - `CustomerMatch` gains `archived`, `chosen`, `url` and `sets`
  - add `ReturningSet` and `AlreadyUsed`
  - add the states `start/upload`, `start/upload-error`, `tire-set/from-pdf-returning`,
    `tire-set/check-in-from-pdf`, `tire-set/from-pdf-already-used`, `tire-set/from-pdf-no-text`
    and `tire-set/from-pdf-similar-only`
  - Verify: the gallery tests render every state (no missing value, no dead link, every field
    labelled), and `from-pdf` looks as approved. Check each new state at 360 and 1280 px, light
    and dark: no sideways scroll, 0 console errors.
  - Note: `CustomerMatch` got `url`, `archived` and `sets`, and the form got
    `customer_choice` (in place of a `chosen` flag) and `already_used`. The gallery gained a
    "Home (until the dashboard)" page, using the new `views/start.py`. The real Home page shows
    the card only from task 4.1. `from-pdf` now leaves the season empty and TPMS Unknown, as the
    spec says. On a throwaway stack, 9 states (the 7 new ones, `from-pdf` and the dashboard),
    each at 360 and 1280 px, light and dark: 36 views, 0 problems.
- [x] 1.3 Owner reviews the new states in the gallery: the upload card on Home, the suggestions
  with "Check in this set instead", the check-in-from-invoice form, "already saved from this
  invoice", the no-text form and the similar-only choice.
  - Verify: the owner signs each one off, or the requested changes are made and re-shown first.
    Record any wording the owner changes in the spec before building.
  - Note: signed off by the owner on 2026-12-01, all seven new states as shown, plus `from-pdf`
    with the season empty and TPMS sensors Unknown. No wording changed.

## 2. Reading an invoice

- [x] 2.1 Write `tests/invoice_pdfs.py`, which builds synthetic invoices from the sample's lines
  with overrides, and `tests/test_invoice_reading.py` for `read_text` and `extract_text`
  (design 5, 11):
  - **The sample invoice** gives exactly the values in the spec's "The sample invoice" scenario.
  - **Accessories.** `Y / N` → unknown; a single Y or N → yes or no; two answers that disagree
    → unknown.
  - **Staggered** gives front 275/35R21, rear 315/30R21 and "Pirelli P Zero". Three sizes give no
    sizes.
  - **Wheels.** "on OEM alloys" gives On wheels and "OEM alloys". A notes line with no wheel
    words leaves Stored empty.
  - **Page break.** A storage section split over two pages reads the same as on one page.
  - **Dates.** Only a footer export time and an "Appointment" date give an empty date with the "No
    invoice date found" message. "Work Order Date" is used when there is no Invoice Date.
  - **Found twice.** Two different `Work Order #` values give an empty RO.
  - **Names.** "Kowalczyk, Renata" → Renata / Kowalczyk; "Renata Kowalczyk" → the same; one word
    → last name only.
  - **The shop's phone.** The shop's phone in the header block is never taken (design 7).
  - **No storage section** and **no text** give their messages and empty fields.
  - Verify: the tests fail. Then implement `rollcall/invoices/reading.py` (add `pypdf`, and set
    `READER_VERSION = 1`) and verify they pass.
  - Note: 30 tests, all through real PDFs except the no-label text. pypdf 7.2.0. Labels sit in
    the middle of a line (the columns share it), and the customer's phone and email are the
    indented lines under `Bill To`. Design 5 and 7 now say so.
- [x] 2.2 In the same test module, test `extract_text`'s limits:
  - bytes not starting with `%PDF-` → not a PDF
  - an encrypted PDF (made with `PdfWriter.encrypt`) → password-protected
  - 51 pages → too long
  - truncated bytes → couldn't open
  - text over 1 MB → couldn't open
  - Verify: the tests fail, then pass once implemented.
  - Note: `extract_text` raises `UnreadablePdf` with the spec's message. A PDF that opens
    without a password (locked only against printing or changes) is read, not refused. The 1 MB
    text limit is tested by lowering it. 12 tests.
- [x] 2.3 Local check against the real samples, not committed: a scratchpad script runs
  `extract_text` and `read_text` over `samples/private/*.pdf`. For each file it prints only
  whether each field was found, and whether the phone found equals the shop's phone, never the
  values.
  - Verify: every field the owner expects is found in all five, and no shop phone is taken. Adjust
    the end-of-section headings or the label patterns where they miss, adding a synthetic test
    case for each fix.
  - Note: The first run found the name, vehicle, VIN, invoice # and RO in all five, but no phone,
    email, plate or date in any. The real layout prints `Cell`/`Email` labels under the address,
    `Plate` (not `License`) and a time after the invoice date. The storage notes also differed
    from the sample: sizes typed with spaces, wheels without "on", "TIRES ONLY" in the heading,
    and notes followed by underscores, a `Storage $…` charge line or the legal text mid-line.
    Each got a synthetic test (10 new, 52 in the file). Now every field is found in all five;
    a missing rear size is right (those notes have one size), and invoice 5's untouched
    `Y / N` accessories read as unknown. No phone appears above Bill To in any of them, and
    none was taken. The scratchpad script is not committed.

## 3. Storing invoices

- [x] 3.1 Write `tests/test_invoice_schema.py`:
  - `0003_invoices.sql` creates `invoices` and `stays.invoice_id`, and `pg_trgm` is installed
  - `sha256` is unique and must be 64 hex characters
  - pages must be within 1..50
  - a stay with an unknown `invoice_id` is refused
  - Verify: the tests fail. Then write the migration and verify they pass.
  - Note: 21 tests, all failing on the missing table and column before `0003_invoices.sql`,
    passing after. Beyond the list: the file name (empty, 200 kept, 201 refused), an empty
    file, one invoice on two stays, and stays without an invoice. The tests run as `postgres`,
    so a one-off local run also applied all three migrations as a throwaway role that owns its
    database but is not a superuser: `pg_trgm` was created and `similarity()` worked.
- [x] 3.2 Write `tests/test_invoice_files.py` for `rollcall/invoices/files.py` (design 4), with
  `DATA_DIR` set to `tmp_path`:
  - a file is stored at `invoices/<2 hex>/<sha256>.pdf` with the same bytes
  - storing it twice keeps one file
  - two threads storing the same bytes at once leave one complete file
  - no temporary files are left behind
  - file names are cleaned (path parts, control characters, 200 characters)
  - Verify: the tests fail, then pass.
  - Note: 25 tests, failing at import before `files.py`. Beyond the list: storing again leaves
    the file untouched (same inode and time), only a real hash makes a path, a failed write
    (fsync raising) leaves no temporary file, Windows paths and right-to-left overrides are
    cleaned, and an empty name becomes `invoice.pdf`. The folder is fsynced after the move. A
    one-off count showed the 8 threads really overlap: 159 writes in 20 runs.
- [x] 3.3 Write the store tests:
  - `save_invoice` returns the same id for the same bytes, including from two connections at once
  - a lower `reader` is replaced by the current one and an equal one is not
  - `uploaded_by` is the first uploader
  - Verify: the tests fail, then pass.
  - Note: `tests/test_invoice_store.py`, 10 tests, failing at import before `store.py`. "Two
    connections at once" is tested three ways: a save that waits on another's uncommitted row
    gets that row when it commits, or makes its own when it rolls back (both check the second
    save really waited on a lock), and eight connections racing behind a barrier share one row.
    Also: a newer reader is never replaced by an older one (an old copy of the app still running
    during an update), the first file name stays, and the name is cleaned on save. Passed 20
    runs in a row.

## 4. Upload and serving

- [x] 4.1 Write `tests/test_invoice_upload.py` against the app (add `python-multipart`; design 3):
  - **The sample** → 303 to `/invoices/{id}/new-set`, and the form shows "Read from invoice
    900123. Check every value before saving." with the invoice beside it.
  - **Refusals.** Each one in the spec gives its status and message on the Home page's card:
    not a PDF, a `.docx`, over 10 MiB (by header and by a lying header), 51 pages, encrypted,
    damaged, no file.
  - **A refusal stores nothing:** no row and no file.
  - **Signed out:** the upload is sent to sign in.
  - **Abandoned upload.** Uploading and then going elsewhere adds no customer, set, stay or
    history.
  - Verify: the tests fail. Then implement the upload route and the Home page card, and verify
    they pass.
  - Note: `rollcall/invoices/routes.py` has `POST /invoices` and a first `GET
    /invoices/{id}/new-set` (the form from what was read, no suggestions until 5.1; its POST is
    6.1). The size is checked by header, by counting the stream while it is parsed, and on the
    file part, each tested (a lying length and a chunked body too). A non-multipart post asks for
    a file. `store.read_invoice` was added. The form has no customer chip until one is chosen.
    21 upload tests failed first (2 passed with no route: the 404 and sign-in), then all pass;
    the suite is 1477.
- [x] 4.2 Write tests for `GET /invoices/{id}.pdf`:
  - the bytes are exactly as uploaded, with `application/pdf`, inline and the cleaned name
  - the frame-friendly security policy is sent
  - signed out → sign in
  - an unknown id → 404
  - a file missing from the volume → 404
  - Verify: the tests fail, then pass.
  - Note: `tests/test_invoice_serving.py`, 12 tests. Before the route, the 4 needing it failed
    (the 404s and sign-in passed with no route, and still do). Rollcall writes the
    Content-Disposition itself, because Starlette's double-escapes a quote (design 4). The
    form's invoice frame now opens the file. Suite: 1489.

## 5. Customer suggestions

- [x] 5.1 Write `tests/test_customer_suggestions.py` (design 6):
  - **Strong matches.** Same phone, same email (any case) and same name are exact and chosen in
    advance, exact ones first.
  - **Must be suggested, not chosen:** "Kowalcyzk, Renata", "Kowalczyk Renata", "Renata
    Kowalczyk-Brooks" and "Renatta Kowalczyk".
  - **Must not be suggested:** another "Renata" with a different last name, and "Kowal".
  - **Archived** customers are listed, archived, and never chosen.
  - **At most 5** are listed.
  - **Checked-out sets** are listed under a customer that can be chosen, matching ones first.
    Sets in the shop and archived sets are not listed.
  - Verify: the tests fail. Then implement the query and tune the threshold until they pass.
    Record the final threshold in design 6.
  - Note: 33 tests. The query tests run on their own rolled-back database; the form tests use
    names, phones and emails no other test uses. `store.suggest_customers` and
    `store.checked_out_sets` failed to import first; then the 6 form tests failed until the route
    used them, and one limit test assumed the wrong ranking (fixed with measured scores). The
    threshold stays 0.45: must-match names score 0.62 and up, must-not 0.30 and below. Trigram
    similarity ignores word order, so the swapped clause was dropped (design 6). The upload
    test no longer checks that New customer is chosen, because other tests' customers may match
    the sample. Suite: 1522.

## 6. Saving from an invoice

- [x] 6.1 Write `tests/test_new_set_from_invoice.py` for every scenario of "Saving a new set from
  an invoice", plus these:
  - **Similar only, no choice:** the "Choose the customer" message.
  - **New customer without a phone:** "Enter a phone number."
  - **The invoice stays beside the form** on every refused save.
  - **History.** The new set's history includes "Checked in at Rack B3, RO 48213, invoice 900123"
    by the staff member. The stay links the invoice.
  - **Two staff save from the same invoice.** One is refused with the "already saved" card and
    its link to the set. "Save anyway" adds a second set. Also run it with two threads at once:
    exactly one is refused.
  - Verify: the tests fail. Then implement the new-set routes (design 8), with
    `store.insert_tire_set` and `start_stay` taking `invoice_id`. Verify they pass, with the
    existing tire set tests still green.
  - Note: 15 tests, posting the fields the form page has, each on an invoice of its own. 14
    failed first with 405 (no save route); signed-out passed. The history test checks the
    stored `checked_in` detail, `"invoice": "900123"`: its wording is 6.3, and "Invoice 900123"
    on the set page is 6.4. The threads test holds the invoice row from its own connection
    until both saves wait on it. Without the route's `FOR UPDATE` it fails, and with it it
    passed 10 runs of 10. (A first version with a barrier passed even without the lock, so
    it was replaced.) The Customer card now shows the choice message and the New customer
    fields' mistakes. Checking before locking, and the statuses, are in design 8. Suite: 1537.
- [x] 6.2 Write `tests/test_check_in_from_invoice.py` for every scenario of "Checking a returning
  set in from an invoice", plus these:
  - **The message** names exactly the changed fields, or says nothing differs.
  - **A blank never wipes:** an invoice without a VIN keeps the stored VIN, and an untouched
    `Y / N` keeps a stored Yes.
  - **Archived set, archived customer, a set already in the shop:** each is refused with its
    existing message.
  - **Two staff check the same set in at the same moment (threads):** exactly one stay, and only
    one set of history lines.
  - Verify: the tests fail. Then implement the routes, reusing the edit and check-in locks and
    messages, and verify they pass.
  - Note: 15 tests, all on a Renata and an invoice of their own. The set is stored as the sample
    invoice describes it except the plate, with a season, notes and center caps the invoice
    doesn't give. 13 failed first with 404 (no route); 1 was a mistake in the test, fixed; the
    sets-offered test passed, since 5.1 built that. The at-once test holds the customer's row
    until both saves wait on it: one stay and one set of history lines, 10 runs of 10. The
    full suite then failed now and then in the 5.1 and 6.1 form tests. Two causes, both in the
    tests: the made-up last names ("Zab" + 8 letters) grew similar enough to each other to be
    suggested, and the "typo" could swap two equal letters. They are now 14 random letters, and
    `typo()` swaps two that differ. After that, 5 full runs were clean. Suite: 1552.
- [x] 6.3 Update the history wording (design 9) and `tests/test_history_wording.py`:
  - "Checked in at Rack B3, RO 48213, invoice 900123"
  - "Checked in, RO 48213, invoice 900123"
  - old rows without an invoice read as before
  - Verify: the tests fail, then pass.
  - Note: 4 wording cases (with and without location and RO) failed first, and so did a new
    check that the customer page shows "Checked in at Rack B3, RO 48213, invoice 900123" after
    a save from an invoice. The old cases, without an invoice key, passed before and after.
    `history._checked_in` appends ", invoice <n>". Suite: 1556.
- [x] 6.4 The tire set page's stays show "Invoice <n>" linking to `/invoices/{id}.pdf` (the
  tire-inventory delta).
  - Verify: a test opens a set with one stay from an invoice and one by hand and finds the link
    only on the first.
  - Note: 2 tests in `tests/test_check_in_from_invoice.py`. The first finds the link only once,
    inside the current stay. The second checks that an invoice without a number is linked as
    just "Invoice", as design 10 titles it. Both failed first (no links). `store.stays` now
    joins the invoice, and `tire_sets.stay()` builds the link; the template already drew it.
    The URL is written out in `tire_sets.py`, because `invoices.routes` imports
    `tire_sets` and importing back would be circular. Suite: 1558.

## 7. Running stack

- [x] 7.1 Rebuild and start the stack on a throwaway copy (`docker compose -p rollcall-walk`, port
  8091, random secrets set in the shell). In a browser as signed-in staff:
  - upload the sample invoice and save a new customer and set
  - upload it again, choose "Check in this set instead" (after checking the set out) and save
  - try each refusal
  - check the page at 360 and 1280 px, light and dark
  - Verify: everything behaves as in the specs, with 0 console errors, no sideways scroll and
    clean `docker compose logs app`. The PDF shows beside the form on desktop. The stored file is
    under `/data/invoices/` in the container and survives `docker compose -p rollcall-walk up -d
    --force-recreate`.
  - Note: Playwright drove Chrome as Dana and Marcus, made by a fresh setup on the throwaway
    stack. The walkthrough made 40 checks, all passing on a clean run:
    - a new customer and set from the sample, then check out
    - the same set checked in again from the invoice
    - Home's refusals: a photo, 11 MB, an empty file, no file
    - "already saved" and Save anyway
    - a wrong size, a similar name only (the browser asks to choose), New customer without a
      phone
    - the customer archived meanwhile
    - on the check-in form: changed, checked in and archived meanwhile
    The sample invoice is dated before the day it was checked out, so the existing "not before
    the last check-out" rule refused it, naming the date to use. That is as specified; the run
    then typed today's date. The size check covered 8 pages and refused forms at 360 and 1280
    px, light and dark: no sideways scroll. The PDF is beside the form at 1280; at 360 it is the
    "Open the invoice" link, as the approved CSS says. The console only had the browser's own
    note of each 409, 413 and 422 refusal (9 in the walkthrough), and no script errors. The app
    log had 247 lines, none a warning or error, read before recreating. Two files are on
    `/data/invoices/` for 2 invoice rows. After `--force-recreate` their sha256s are unchanged,
    and the PDF is still served to staff (sign-in for others). Invoice ids skip numbers (1, then
    6), because a repeated upload's `ON CONFLICT` uses up a sequence value. That is harmless.
- [x] 7.2 Concurrency on the running stack: two sessions (separate cookie jars, an `Origin`
  header) upload the same PDF and save new sets from it at the same time, 10 rounds. Then two
  sessions press save on "Check in this set instead" for the same set, 10 rounds.
  - Verify: one file and one invoice row. Per round, one save is accepted and the other gets the
    "already saved" card, or "Already checked in". Never two open stays. The history row count is
    as expected, and the logs are clean.
  - Note: run on the throwaway stack from 7.1 by a Python script: Dana and Marcus as two clients
    with their own session cookies and an `Origin` header. In each round, a psql session of its
    own held the row the saves lock (the invoice, then the customer) for 1.5 s while both saves
    were sent. Both were waiting on it every round, so every round really collided.
    - New sets: the uploads always met at the same invoice, giving one row and one file. One
      save was accepted and the other got the "already saved" card.
    - Check-ins: one was checked in, the other was sent to the set with "Already checked in
      by …". There was never more than one open stay.
    - Totals: 40 history rows, as expected (2 per round in each part), and 143 log lines with no
      warnings or errors.
    In a first run Marcus won all 20 rounds. With the sending order swapped on even rounds, each
    won 5 of 10 in both parts: whoever reaches the lock first wins.
- [x] 7.3 Timing: on the 5,000-customer scratch database from the last change, time the upload of
  the sample (reading and suggestions) and the opening of the form.
  - Verify: each takes under 1 s. If the suggestions take over 0.2 s, add a `gin_trgm_ops` index
    in a new migration and measure again.
  - Note: the last change's scratch data was its throwaway stack's, which no longer exists. So
    its seed (5,000 invented customers, 10,000 sets, about 30,000 stays) was run again on top of
    the 7.1 throwaway stack, with its stays limited to the seeded sets (the walkthrough's sets
    already had open stays). Total: 5,001 customers, 10,023 sets, 30,045 stays. Slowest of 5
    runs, from outside the stack:
    - upload of the sample (already stored): 0.023 s; 5 first uploads: 0.012 s
    - opening the new-set form, exact match: 0.020 s; similar names only: 0.019 s
    - opening the check-in form: 0.003 s
    Inside the app container, `suggest_customers` took at most 15 ms (exact, similar only, and
    nobody). `checked_out_sets` took at most 1.1 ms. No index added.

## 8. What to try (shop owner, in a browser)

- [x] 8.1 Owner sign-off:
  1. Run `docker compose up -d --build` and sign in. Home has "Start from an invoice".
  2. Choose a photo or any non-PDF file and press Read the invoice. The card says it isn't a PDF.
  3. Upload a real invoice from Protractor for a customer who isn't in Rollcall yet. Check the
     form against the invoice beside it: customer, vehicle, VIN, plate, RO, date, size, brand,
     accessories. The storage location, season and notes are empty.
  4. Type a rack and save. The set's page shows In shop, and its stay links to the invoice. Open
     it.
  5. Open the customer. Their history shows the customer, the set and "Checked in at <rack>, RO
     <n>, invoice <n>" with your name.
  6. Check the set out. Upload the same invoice again: the customer is suggested and already
     chosen, with the set listed under them. Press "Check in this set instead", change nothing,
     and save. The set has a second stay with the invoice.
  7. Upload an invoice for an existing customer whose name you misspell in Protractor, or use one
     with a different phone. Rollcall suggests them but doesn't choose them until you do.
  8. In a private window signed in as someone else, open the same invoice's form. Save in one
     window, then in the other. The second says who already saved a set from it and offers Save
     anyway.
  9. Upload an invoice and leave without saving. Nothing appears in any customer's history.
  10. Look at the new screens you approved in the gallery. The real pages match them.
  Note: done 2026-12-03 on the owner's own stack (port 8080) with real Protractor invoices,
  which stayed out of git. The owner reported everything looked good.

## Workflow follow-up

- After owner sign-off: `openspec archive add-pdf-prefill`, then verify that
  `openspec/specs/pdf-prefill` exists and `tire-inventory` and `audit-history` have the changed
  requirements. Then tick 5.5 in `plan-rollcall-rewrite/tasks.md`.
