# Design: add PDF pre-fill

## Context

- **What exists today:**
  - Customers, tire sets, stays and history (`rollcall/inventory/`, `0002_inventory.sql`).
  - Version-checked edits, and check-in and check-out under row locks: customer first, then set
    (archived design, decision 5).
  - Every form is read by `web.read_form`, a small url-encoded parser built on the standard
    library. It can't read a file upload.
- **What the approved mockups already have** (`add-ui-components`):
  - The tire set form's "filled from a PDF" state: a Customer card with radio buttons for the
    existing matches and "New customer from the invoice", then the Check in, Tires, With the set,
    Vehicle and Notes cards, with the invoice in an `<iframe>` beside the form.
  - The `Stay` view's `invoice` link, which the history component already renders.
  - The dashboard's "Start from an invoice" card. The dashboard itself is `add-dashboard`, and
    `/` is still the temporary Home page.
- **Responses:** `web.py` already lets a PDF response be shown inside Rollcall's own pages
  (`frame-ancestors 'self'`), and nothing else.
- **Storage:** the app container has `DATA_DIR=/data` on the `app-data` volume.
- **The v1 parser** (`legacy/backend/app/document_parser.py`) and `v1-lessons.md` §1 describe
  the invoice layout:
  - pypdf in layout mode
  - the labels
  - the storage section, with its page-break and "Y / N" quirks
  - the footer export time, which must never be taken for the date
  
  v1 also guessed today's date, matched sample-specific phrases and classified "actions". The
  rewrite drops all three.
- **Real invoices:** five are in git-ignored `samples/private/`. The committed sample invoice is
  synthetic, written by `scripts/make_sample_invoice.py`.

## Goals / Non-Goals

**Goals**

- Reading an invoice is a pure function from PDF bytes to suggested form values: easy to test
  with synthetic PDFs and easy to replace.
- The two save paths reuse the existing store functions, locks and messages. Nothing about
  saving a set or checking one in is written twice.
- A failed upload, a refused save or an abandoned form leaves no trace in inventory or history.

**Non-Goals**

- No background jobs, queues or watchers. Reading happens in the upload request.
- No editing of what was read: the form is the only place values are corrected, and the form
  is what gets saved.
- No new page in the navigation. The from-invoice form is the tire set page's form state.

## Decisions

### 1. Layout

```
rollcall/invoices/
  reading.py      PDF bytes -> ReadInvoice (pypdf text, then pure text parsing)
  files.py        content-addressed store under DATA_DIR/invoices/
  store.py        invoices table, attaching to stays, customer suggestions, checked-out sets
  routes.py       upload, the two forms and their saves, serving the PDF
rollcall/templates/components/upload.html   the "Start from an invoice" card
```

`reading.py` splits into `extract_text(pdf: bytes) -> ExtractedText`, which checks the limits and
runs pypdf, and `read_text(text: str) -> ReadInvoice`, which is pure string work. Most tests
feed `read_text` strings directly, and a few round-trip synthetic PDFs through `extract_text` to
prove the layout-mode text looks as expected.

### 2. Table (`0003_invoices.sql`)

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;     -- similar names (decision 6)

CREATE TABLE invoices (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sha256      text NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    filename    text NOT NULL CHECK (filename <> '' AND char_length(filename) <= 200),
    size_bytes  integer NOT NULL CHECK (size_bytes > 0),
    pages       integer NOT NULL CHECK (pages BETWEEN 1 AND 50),
    read_values jsonb NOT NULL,             -- what reading.py found; never updated
    reader      integer NOT NULL,           -- version of reading.py that produced read_values
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    uploaded_by bigint NOT NULL REFERENCES staff_accounts (id)
);
ALTER TABLE stays ADD COLUMN invoice_id bigint REFERENCES invoices (id);
CREATE INDEX stays_invoice_id ON stays (invoice_id) WHERE invoice_id IS NOT NULL;
```

- **The PDF is read once, at upload.** The forms build their values from `read_values`.
- **Re-reading.** When `reader` is older than the current `READER_VERSION`, a later upload of the
  same file reads it again and replaces `read_values`. This is the one update the table allows.
  Nothing outside this row depends on those values, so replacing them is safe. Otherwise
  improving the parser would never reach invoices already uploaded.
- **One invoice can be attached to several stays.** One visit can store two sets, and "Save
  anyway" (decision 8) is allowed. So the link lives on `stays`, and there is no unique
  constraint.
- **Uploads are not inventory history.** An upload changes no customer or set. Who uploaded
  first is kept on the row, and attaching the invoice is recorded through the check-in history
  line (decision 9).
- **`pg_trgm`** is a trusted extension, so the database owner can create it without being a
  superuser. (In Compose the image makes `rollcall` a superuser anyway; the tests run as
  `postgres`.) The migration test checks it exists and `similarity()` works.

### 3. Uploading: limits before parsing

The upload is `multipart/form-data` with one file field, `invoice`. These checks run in order,
and each stops the request:

1. **Size.** `content-length` over 10 MiB + 64 KiB → 413. Then the body is streamed into memory,
   and passing the same cap → 413. A client can lie about the length, so the stream is counted.
2. **Parsing.** The body is parsed with `python-multipart`, through Starlette's
   `MultiPartParser(max_files=1, max_fields=5)` fed the counted stream, so the count of step 1
   applies while parsing. The file part itself must be at most 10 MiB (413). A missing or empty
   file, or a post that isn't `multipart/form-data` at all → "Choose a PDF first." (422). A
   malformed multipart body → 400.
3. **Not a PDF.** The bytes must start with `%PDF-`. The browser's content type and the file
   name are not trusted (422).
4. **pypdf.** It runs in a worker thread (`run_in_threadpool`) with `strict=False`:
   - needs a password to open → the password message. A PDF locked only against printing or
     changes (an owner password, with an empty user password) opens without one, so it is read.
   - no pages → the "couldn't open" message
   - pages outside 1..50 → the pages message
   - any exception → the "couldn't open" message
   - more than 1 MB of extracted text → also "couldn't open"
5. **Storing.** Only after all of that are the file and the row written (decision 4).

The error page is the Home page again with the card showing the message under the file field
(`upload_card`'s error), at the status in the spec. The routes live in `rollcall/invoices/routes.py`;
the Home page's card posts to `POST /invoices` (`UPLOAD_URL`).

`python-multipart` is added rather than writing a multipart parser. File uploads are exactly
where a hand-written parser goes wrong. `read_form` stays for every
other form, and only the upload route reads multipart.

### 4. The file store

- **Functions** (`rollcall/invoices/files.py`): `invoice_path(data_dir, sha256) -> Path`, which
  refuses anything but 64 lowercase hex; `store_pdf(data_dir, pdf) -> str`, which returns the
  sha256; and `clean_filename(name) -> str`.
- **Path.** `DATA_DIR/invoices/<first 2 hex>/<sha256>.pdf`.
- **Writing.** The file goes to a temporary file in the same folder, is `fsync`ed and is
  `os.replace`d into place, as in v1. If the path already exists, the write is skipped.
- **Order.** The file is written before the row is inserted, so a row never points at a missing
  file. A file without a row (a crash between the two) is harmless and is reused by the next
  upload of the same bytes.
- **The row.** `save_invoice(conn, *, sha256, filename, size_bytes, pages, read, reader, by) ->
  int` in `store.py` runs `INSERT … ON CONFLICT (sha256) DO UPDATE SET read_values = …, reader =
  … WHERE invoices.reader < EXCLUDED.reader RETURNING id`, falling back to a `SELECT` when
  nothing was returned. The name, size, pages and uploader stay as first saved. It cleans the
  file name itself, so no caller can skip that.
- **Two uploads of the same file at once.** Both write identical bytes and `os.replace`
  atomically, and both end up with the same row. v1's advisory lock isn't needed.
- **Why the hash for the name.** It deduplicates for free and the file name is never
  user-controlled. The original file name is only shown, after cleaning: path parts (`/` and
  `\`), control and invisible formatting characters (such as a right-to-left override) and
  anything after 200 characters are removed. A name with nothing left becomes `invoice.pdf`,
  because the table refuses an empty one.
- **Serving.** `GET /invoices/{id}.pdf` needs a signed-in staff member. It returns a
  `FileResponse` with `application/pdf`, `Content-Disposition: inline` and the cleaned name.
  Rollcall writes that header itself (`inline_disposition`): a plain ASCII name without quotes
  or backslashes as `filename="…"`, any other percent-encoded as `filename*=utf-8''…`.
  Starlette's own header escapes a quote twice, so a browser would show `%22` in the name.
  `web.py` already gives PDFs the frame-friendly security headers. An id that doesn't exist, or
  a file missing from the volume, gives 404.

### 5. Reading the text (`read_text`)

The rules follow v1-lessons §1, kept to labels and the storage section:

- **Text extraction.** `page.extract_text(extraction_mode="layout")`. Page-footer lines (`… Page
  N of M`) are removed before anything else. This handles a storage section split across pages
  and keeps the export time out of the dates.
- **Header.** Labels are read only from the header: the lines before the storage heading or
  the first service heading.
- **Labels.** A label starts a line or follows a gap of two or more spaces, because pypdf keeps
  the columns on one line (e.g. `Bill To  Kowalczyk, Renata  …  Invoice #  900123`). Its value
  runs to the next gap of two or more spaces or the end of the line:
  - `Bill To` gives the name
  - `Description` gives the vehicle
  - `VIN` must be 17 of `[A-HJ-NPR-Z0-9]`
  - `Plate`, `License` or `License Plate` gives the plate
  - `Invoice #` and `Work Order #` give the two numbers
  - `Cell`, `Mobile`, `Phone`, `Home`, `Work` (not `Work Order`) and `Tel`, in that order, give
    the phone; `Email` gives the email (decision 7)
  
  A label found with two different values gives no value (spec: "A value found twice").
- **Name.** "Last, First" when there is a comma. With no comma, the last word is the last name
  and the rest is the first name. Each part is capped by the customer rules' limits.
- **Phone and email.** The first phone that the customer phone rule accepts and the first email,
  from their labels or else the customer's block (decision 7).
- **Date.** `Invoice Date`, else `Work Order Date`, else `Authorization Date`, in `m/d/yyyy`. A
  time after the date (`11/18/2026 9:05 AM`, as the shop prints it) is ignored. Nothing else
  counts, and there is never a fallback to today.
- **Storage section.** It starts at `Seasonal Tire Storage`, `Tire & Wheel Storage` or `Wheel
  Storage`. It ends at the next known service heading, the storage charge line (`Storage
  $…`, `Sub $…`), a line of underscores or the legal text, the same lists as v1 plus what the
  real samples showed (task 2.3). The legal text can also start mid-line ("… Customer
  acknowledges …"); the section is cut there.
  - **Accessories.** `Lugs`, `Center caps` and `Center rings` followed by a single `Y` or `N`
    give yes or no. `Y / N` gives unknown. Conflicting answers also give unknown.
  - **Notes.** The text after `Notes__`, up to the end of the section.
    - **Sizes:** every size that `rules.parse_size` accepts, in order, including sizes typed with
      spaces (`225 60 17`). The first is the front size and the second the rear. With more than
      two, none are taken and the notes are left for staff.
    - **Wheels:** the words after ` on ` when they mention wheel, wheels, rims or alloys. These
      give On wheels and the wheel description, without the leading "on". A wheel word anywhere
      else (`OEM 19" Wheels w/ Michelin tires`) gives On wheels with no description. "No
      wheels" or "without wheels" gives neither.
    - **Tires only:** "tires only" in the heading (`Seasonal Tire Storage - TIRES ONLY`) or the
      notes gives Stored "Tires only".
    - **Brand and model:** what remains once the sizes, the "on …" part and the joining "and"
      are removed, trimmed and capped at 120 characters.
- **No storage section** gives empty tire fields and the "No tire storage found" message. **No
  text at all** gives every field empty and the "couldn't read any text" message.
- **What it produces.** `ReadInvoice` holds plain strings in the same shape as `TireSetInput`,
  `CheckInInput` and `CustomerInput`, plus `invoice_number` and the messages. It is stored as
  `read_values` JSON.
- **Validation happens when the form is saved, not when reading.** A value that the form rules
  would refuse, such as an odd plate, is still shown, so staff see it and fix it. The two
  exceptions are the VIN and sizes: reading only accepts what the rules accept, so the "not a
  size" message never appears for something Rollcall itself read.

Deliberately dropped from v1: `document_type`, the "action" classification, sample-specific
phrases, notes copied from the invoice, and the today fallback.

### 6. Customer suggestions

`suggest_customers(conn, read) -> list[Suggestion]` runs one query over `customers`, archived
ones too. It returns at most 5 rows with an `exact` flag:

- **Exact.** Any phone digits match (`phone_digits` array overlap, as in `find_duplicates`), or
  the email matches ignoring case, or the first and last names each match ignoring case (the
  invoice's spaces are collapsed first). A phone that isn't a full number matches no one.
- **Similar.** `similarity(lower(first_name || ' ' || last_name), lower(:name)) >= 0.45`.
  Trigram similarity compares the words in any order, so "Kowalczyk Renata" (first and last
  swapped) scores 1.0 against Renata Kowalczyk. No separate swapped clause is needed.
- **Order.** Exact matches first, then by similarity, then by last name and first name.

**The threshold stays 0.45** (`store.SIMILAR_NAME`). Measured against Renata Kowalczyk:

| Must be suggested | Score | Must not be suggested | Score |
|---|---|---|---|
| Renatta Kowalczyk | 0.84 | Renata Novak | 0.30 |
| Renata Kowalczyk-Brooks | 0.71 | Renata Nowicki | 0.28 |
| Renata Kowalcyzk | 0.62 | Adam Kowal | 0.22 |
| Kowalczyk Renata | 1.00 | | |

The task's "Kowal" case is read as a customer whose last name only starts the same (Adam Kowal).
"Renata Kowal" would score 0.67 and be suggested, which is fine: it is advice only.

**Pre-choosing.** The first exact suggestion that is not archived is chosen in advance. Only
similar matches means nothing is chosen. No suggestions at all means New customer is chosen. So
an archived exact match alone chooses nothing, and staff choose New customer themselves.

**Checked-out sets** of each suggestion that can be chosen are listed under it, by
`checked_out_sets(conn, customer_ids, read)`. A set is marked "Matches the invoice" when its size
digits contain the invoice's front size digits (front or rear), or its VIN equals the invoice's
VIN. Matching sets are listed first, then the most recently checked out. Its "Check in this set
instead" link is `/invoices/{id}/sets/{set_id}/check-in`, whose route is task 6.2.

**No index.** At about 5,000 customers a sequential `similarity()` scan is a few milliseconds
(task 6.3 of `add-customers-and-tire-inventory` measured far heavier search
work over 5,000 customers at 0.3 s at worst). A `gin_trgm_ops` index is added only if the running-stack timing in
this change says so. It didn't (task 7.3): at 5,001 customers the suggestion query took at most
15 ms, and opening the form at most 0.02 s. No index.

### 7. The shop's own phone

Every invoice prints the shop's address and phone in its header, next to "Bill To". Taking that
phone would suggest every customer who ever used that number, and fill a wrong phone.

- **v1 avoided it by position,** which is fragile.
- **Decision:** the phone and email are taken only from the customer's own labels or block, never
  from anywhere else in the header:
  - **Labels first.** The shop's invoices print `Cell` and `Email` at the left edge under the
    customer's address. The phone labels are tried in the order of decision 5.
  - **Else the block:** the `Bill To` line and the indented lines under it, up to a blank line or
    the next label at the left edge. Only the left column counts. Each line is read from where
    the `Bill To` value starts and cut at the first run of 8 or more spaces, which is where the
    shop's column or the `Invoice #` column begins.
- **Checking it:** the synthetic invoices put the shop's phone in the same place. The local
  check against the real samples (task 2.3) found no shop phone in any of the five headers, and
  none was taken.

### 8. The two forms, their URLs and saving

| Route | What |
|---|---|
| `POST /invoices` | Upload; 303 → `/invoices/{id}/new-set` |
| `GET /invoices/{id}/new-set` | Form filled from the invoice; Customer card with suggestions |
| `POST /invoices/{id}/new-set` | Save a new set (and maybe customer) with the invoice attached |
| `GET /invoices/{id}/sets/{set_id}/check-in` | Form for checking a returning set in |
| `POST /invoices/{id}/sets/{set_id}/check-in` | Save details and check in, with the invoice |
| `GET /invoices/{id}.pdf` | The stored file |

**The new set form (GET).** It is built from `read_values` alone (`store.read_invoice`):
- **Messages.** "Read from invoice <n>. Check every value before saving.", or "Read from the
  invoice. …" when no number was read, and none when no text could be read. Then the reader's
  own messages; the three that ask staff to fill something in (no text, no date, no storage)
  are shown in the error style.
- **No customer chip.** `TireSetPage.customer` is `None` on this form, because nobody is chosen
  yet, and the template leaves the chip out.
- **Before task 5.1** there are no suggestions, so New customer is chosen.

**New set.** The POST does all of this in one transaction:

1. If a customer was chosen, lock that customer's row. If it is archived now, refuse with the
   archived message.
2. Check "already used" (below).
3. Validate with the same `rules` as the New tire set form, plus the customer rules when New is
   chosen.
4. Call `store.insert_customer` if needed, then `store.insert_tire_set(..., invoice_id=…)`.

On a mistake the form is rendered again with status 422. The invoice stays beside it, the typed
customer choice and values are kept, and so are the hidden fields: `customer`, `seen_uses`,
`confirm`.

**As built (task 6.1):**
- **Checking comes first.** The values are checked before anything is locked, so a form with
  mistakes takes no lock. Then the chosen customer is locked, then the invoice row: the
  inventory lock order (customer, then set) with the invoice after the customer.
- **Statuses.** Mistakes give 422. No customer chosen, or a chosen id that isn't a customer,
  gives "Choose the customer: one of these, or New customer from the invoice." (422). The
  customer archived meanwhile, and "already used", give 409.
- **New customer.** Its fields are checked by the New customer form's rules. The form has one
  phone field, `phone`, so a phone mistake is shown there. The Customer card shows each field's
  mistake and the choice message.
- **"Already used" again.** The refused form carries the count it was refused at. Pressing
  "Save anyway" (`confirm=1`) saves whatever happened since; saving it again without the
  button is refused again if someone else saved in between.
- **History.** `start_stay(..., invoice_id=…)` writes the stay's `invoice_id` and adds
  `"invoice": "<number>"` to the `checked_in` detail when the invoice has a number. How it reads
  is task 6.3; the set page's "Invoice <n>" link is task 6.4.

**"Already used."** When the form opens, it carries `seen_uses`: how many stays had this invoice
attached at that moment. The save locks the `invoices` row (`FOR UPDATE`) and counts again. If
the count went up and the form isn't `confirm=1`, nothing is saved. The form comes back (409)
with a card naming who attached it last and when, with links to that set, and "Save anyway"
re-posts with `confirm=1`. Locking the invoice row makes two saves of the same invoice take
turns, so the second one always sees the first.

**Returning set.** The GET builds the values from the set's stored `TireSetValues`, then overlays
every non-empty value from `read_values`. Accessories count as non-empty only when yes or no. On
wheels counts only when the invoice said so. The fields that differ are named in the message,
e.g. "The invoice changed the plate and the vehicle.", or "Nothing on the set differs from the
invoice." The form carries the set's `version`, like the edit form.

The POST does everything in one transaction, under the existing lock order (customer, then set):

1. Refuse if the set is archived or the customer is archived (existing messages), if it is
   already in the shop ("Already checked in by …", the existing `already` helper), or if the
   version differs (the existing save-conflict card, with the invoice still shown).
2. Otherwise call `store.update_tire_set` for the changed fields. This writes one history line
   per field, as edits do.
3. Then call `store.start_stay(..., invoice_id=…)`.
4. The check-in date's rule ("not before the last check-out") is the existing one.

**As built (task 6.2):**
- **What counts as changed.** Sizes are compared in their standard form, other text ignoring
  case and spacing. A value equal to the stored one keeps the stored spelling and isn't named.
- **The message** names the changed fields in the form's order: "The invoice changed how it is
  stored, the wheel description, the lug nuts, the vehicle and the plate."
- **Opening the form refuses too.** Like the set page's own Check in, the GET locks the customer
  and the set. An archived set, an archived customer or a set already in the shop goes back to
  the set page with the existing message, before any form is shown.
- **Save conflict.** The card's "load their version" opens this check-in form again. Mistakes
  give 422 and a conflict 409, both beside the invoice. Cancel goes back to the new-set form.
- **Reuse.** `tire_sets.locked_for_check_in`, `refused` and `after_second_open_stay` are now
  public, and `store.check_in` takes `invoice_id`. The page shows the set's customer chip and
  no Customer card.

**Hidden fields.** The forms post the existing tire set fields and check-in fields. The new set
form adds `customer` (an id or `new`), `first_name`, `last_name`, `phone` and `email` (the
names the approved template already uses), plus `seen_uses` and `confirm`.

### 9. History wording

- **`start_stay`.** It gets an optional `invoice_id`. It writes it on the stay, and writes
  `"invoice": "<number>"` into the `checked_in` history detail when the invoice has a number.
- **`history._checked_in`.** It appends `, invoice <number>`.
- **Wording.** Starting the text with "Checked in" and joining the parts with ", " gives "Checked
  in at Rack B3, RO 48213, invoice 900123" and "Checked in, RO 48213, invoice 900123".
- **Existing rows** have no `invoice` key, so they read exactly as before. No migration of
  history is needed.

### 10. Templates and gallery

The approved pages are not redrawn. The additions are:

- **`components/upload.html`.** The card is moved out of `dashboard.html` unchanged, as the
  macro `upload_card(url, error=None)`. The error replaces the hint under the file field. The
  Home page gets its own data, `views/start.py` `StartPage(now, upload_url, upload_error)`. Its
  card is shown only when `upload_url` is set, which the real route does once the upload route
  exists (task 4.1).
- **`views/tire_set.py`:**
  - `CustomerMatch` gains `url`, `archived` and `sets: tuple[ReturningSet, ...]`.
    `ReturningSet` holds `name`, `check_in_url` and `matches_invoice`.
  - `TireSetForm` gains `customer_choice`, the radio that is chosen: a match's id, `new`, or
    `""` for none yet. Before, every match was checked, so a similar-only match was too. It also
    gains `already_used: AlreadyUsed | None`, which holds `by`, `at` and `set_link`.
- **`pages/tire_set.html`:**
  - In the Customer card, each match's radio is checked only when it is the
    `customer_choice`. The radios are `required`, so the browser asks for a choice too. An
    archived match's radio is disabled, with the Archived pill and an "Open <name> to restore
    them first" link. Under each match go its returning sets: the name, the "Matches the
    invoice" pill and a "Check in this set instead" link.
  - Above the form goes the "already used" card, styled like the conflict card. Its "Save
    anyway" button submits the form (`id="f-tire-set"`) with `confirm=1`.
  - The returning-set form has no Customer card. Its heading is "Check in <set> from invoice
    <n>".
  - An invoice with no number is titled just "Invoice".
- **New gallery states, all with invented data:**
  - `start/upload` and `start/upload-error`
  - `tire-set/from-pdf-returning`: Renata chosen, two checked-out sets, one matching
  - `tire-set/check-in-from-pdf`
  - `tire-set/from-pdf-already-used`
  - `tire-set/from-pdf-no-text`
  - `tire-set/from-pdf-similar-only`: a similar name, nothing chosen
  
  The existing `from-pdf` state keeps its look: its match is exact, so it stays chosen. The
  only change is that its season and TPMS sensors are now empty and Unknown, because the spec
  says a PDF never fills those.
- **Owner review first.** These states are shown to the owner before the routes behind them are
  built (task 1.3), as `add-customers-and-tire-inventory` did with the edit form's check-in card.

### 11. Synthetic PDFs

- **The writer.** The hand-written writer in `scripts/make_sample_invoice.py` moves to
  `rollcall/mockups/pdf_writer.py` as `write_pdf(pages: Sequence[Page]) -> bytes`, where a `Page` holds `Text`
  lines and horizontal `Rule`s. It
  supports several pages, which tests need for the page-break case. The script and the gallery
  sample keep producing the identical committed file, which the existing test checks.
- **Test invoices.** `tests/invoice_pdfs.py` builds them from the sample's lines with overrides:
  - staggered sizes
  - untouched `Y / N`
  - two different work order numbers
  - no date, with only the footer and appointment dates
  - no storage section
  - a storage section split over two pages
  - "Kowalcyzk, Renata"
  - no text (an empty page)
  - 51 pages
- **Encrypted.** pypdf's `PdfWriter.encrypt` makes the encrypted one in the test.
- **Not a PDF.** A PNG header and a `.docx` zip header.
- **Too big.** A generated body just over 10 MiB, sent to test the cap. It is not stored.

### 12. Tests

New modules:

- `test_invoice_reading.py` (pure text and PDF round-trips)
- `test_invoice_files.py`
- `test_invoice_schema.py`
- `test_invoice_upload.py`
- `test_customer_suggestions.py`
- `test_new_set_from_invoice.py`
- `test_check_in_from_invoice.py`

The existing gallery tests cover the new states automatically, and the history wording test
gains the invoice cases. `DATA_DIR` points at a pytest `tmp_path` per test, so no test writes
into a shared folder.

## Risks / Trade-offs

- **[Layout text differs between pypdf versions]** → pin pypdf in `uv.lock`. The round-trip
  tests and the local real-sample check catch changes when it is upgraded.
- **[A hostile or broken PDF makes pypdf slow]** → limits (10 MiB, 50 pages, 1 MB text) and a
  worker thread keep the event loop free. A thread can't be killed, but only signed-in staff on
  the shop network can upload. A separate process with a timeout is noted for `add-operations`
  if it is ever seen in practice.
- **[A similar-name threshold that suggests too much or too little]** → it is advice only, limited
  to 5, never chosen in advance, and tuned against named test cases (decision 6).
- **[The shop phone taken as the customer's]** → decision 7, and checked against real samples.
- **[Unused PDFs pile up]** → at most 10 MB each, and a shop uploads a few a day. Cleaning up and
  backing up are `add-operations`. The files are on the volume that is backed up with the
  database.
- **[Two sets saved from one invoice by mistake]** → the "already used" check with "Save anyway"
  is the guard. It doesn't block, because one visit can store two sets.

## Migration Plan

`0003_invoices.sql` runs on start like the others. It only adds: an extension, a table, a
nullable column and an index. Existing stays have no invoice. Rolling back means redeploying the
previous image: the old code ignores the column and table, and the migration check refuses to
start old code against a newer database. A rollback therefore also needs a database restore, as
for every migration (platform spec).

## Open Questions

None that change the specs. The similarity threshold (decision 6) and the end-of-section heading
list (decision 5) are tuned in their tasks against test cases and the real samples.
