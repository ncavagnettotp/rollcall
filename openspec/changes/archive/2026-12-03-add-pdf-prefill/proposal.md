# Proposal: add PDF pre-fill

## Why

Most tire sets arrive with a Protractor invoice that already has the customer, the vehicle, the
RO number, the date and a line describing the tires. Typing all of that again is slow and causes
typos. This change lets staff upload the invoice and get the tire set form already filled in, with
the invoice shown beside it so they can check it. Staff still review the form and press Save:
Rollcall never changes inventory from a PDF on its own. This is fifth in the build order in
`plan-rollcall-rewrite/design.md`. The "filled from a PDF" form was designed and approved in
`add-ui-components`. Customers, sets and stays exist since `add-customers-and-tire-inventory`.

## What Changes

- **Upload an invoice.** For now, the Home page gets the "Start from an invoice" card, which is
  the same component the approved dashboard mockup uses. `add-dashboard` takes it over with the
  rest of `/`. Rollcall accepts one PDF:
  - up to 10 MB and 50 pages
  - not password-protected
  
  Anything else is refused with a message that says what to do.
- **Invoices are kept.** Every uploaded PDF is stored once, on the app's data volume, named by
  its content, so uploading the same file again reuses it. Only signed-in staff can open a stored
  invoice. An upload that is never saved changes nothing in inventory or history and is attached
  to nothing. The file stays in the archive, unused.
- **Suggested values.** Rollcall reads only the invoice's labeled fields and its tire storage
  section:
  - **Customer:** name, phone and email.
  - **Vehicle:** description, VIN and plate.
  - **Numbers and date:** the RO (work order) number and invoice number, and the invoice date,
    which is used as the check-in date.
  - **Tires:** the size or sizes, the brand and model, and on wheels with the wheel description,
    from the storage notes.
  - **Accessories:** lug nuts, center caps and centering rings.
  
  It never fills in the storage location, the season, TPMS sensors or the notes. An untouched
  "Y / N" stays Unknown. A value it can't find is left blank, and the check-in date is never
  guessed. A scanned PDF with no text still opens the form, empty, with the invoice beside it.
- **Customer suggestions.** The form lists existing customers whose phone or email matches, or
  whose name is the same or similar, and never merges anyone. Staff pick one, or choose "New
  customer from the invoice". A strong match (same phone, email or name) is picked in advance.
  When only weak matches exist, staff must choose.
- **A returning set.** Under each suggested customer, their checked-out sets are listed with
  "Check in this set instead". That opens the form for checking that set in:
  - Every value the invoice provides replaces the stored one in the form.
  - Values the invoice didn't provide keep what was stored.
  - A message names what the invoice changed.
  
  Saving edits the set and checks it in, in one step. Earlier values stay in history.
- **The invoice stays with the stay.** Saving attaches the invoice to the stay it started. The
  set's history shows the invoice next to that stay, and the customer's history line for the
  check-in names the invoice number.
- **Many people at once.** If someone already saved a set from the same invoice since the form
  opened, the save is refused with who and when, and "Save anyway" is offered. Checking a set in
  from an invoice is checked against the set's version and state, like any edit and check-in.
- **Synthetic test PDFs.** One small hand-written PDF writer makes the gallery's sample invoice
  and every test invoice. Real invoices stay in git-ignored `samples/private/`. They are used
  only for a local check that prints which fields were found, never their values.

## Capabilities

### New Capabilities

- `pdf-prefill`: uploading an invoice, keeping it, what is read from it, customer suggestions,
  and the two ways to save from it (a new set, or checking in a returning set).

### Modified Capabilities

- `tire-inventory`: "The tire set page": each stay shows the invoice it was started from, as a
  link that opens the stored PDF.
- `audit-history`: "History on the customer view": the check-in line names the invoice when
  there is one, e.g. "Checked in at Rack B3, RO 48213, invoice 900123".

`ui-components` does not change: its "Sample PDF beside the form" requirement already allows
only PDFs inside Rollcall's pages. New gallery states are added (see Impact), but no requirement
changes.

## Out of scope

- **Inventory changes from a PDF without Save**, reading PDFs in bulk, watching a folder, and
  emailed invoices.
- **OCR** of scanned invoices.
- **Attaching an invoice to a stay after it was saved**, or replacing a stay's invoice.
- **Changing an existing customer's details from the invoice.** Choosing an existing customer
  never edits them. Staff use Edit on the customer if the invoice shows a new phone.
- **Checking in a set that is already in the shop**, or a set of a customer who wasn't suggested.
  Staff can still open that set and use Check in without the invoice.
- **Searching by invoice number**, listing uploads, and deleting stored PDFs. Unused uploads are
  kept; cleaning them up, and backing them up with the database, belong to `add-operations`.
- **Reading other documents** (estimates, parts orders) beyond what an Invoice, Work Order or
  Authorization shares: the same labels.
- **The dashboard.** The upload card moves there in `add-dashboard`.

## Impact

- **New code:**
  - `rollcall/invoices/`: reading a PDF, the file store, customer suggestions and the routes.
  - Migration `rollcall/migrations/0003_invoices.sql`: the `invoices` table, `stays.invoice_id`
    and the `pg_trgm` extension.
- **Changed code:**
  - `inventory/store.py`: creating a set and checking one in take an optional invoice.
  - `inventory/history.py`: the check-in wording.
  - `pages/start.py` and `start.html`: the upload card.
  - The dashboard's upload card moves into `components/upload.html`, so Home and the future
    dashboard share it.
  - `views/tire_set.py`: the customer card's suggestions gain their checked-out sets, and the
    form gains the "already used" warning.
  - `pages/tire_set.html`: renders both.
  - `scripts/make_sample_invoice.py`: uses the shared PDF writer.
- **New gallery states, for the owner's review before they are built:**
  - Home with the upload card, and its error.
  - The from-PDF form with "Check in this set instead" under a suggested customer.
  - Checking a set in from an invoice.
  - The "already saved from this invoice" warning.
  - A PDF with no readable text.
- **New dependencies:**
  - `pypdf` reads PDF text, as in v1.
  - `python-multipart` reads the uploaded file. The existing `read_form` stays for every other
    form.
- **Data:** PDFs go under `DATA_DIR/invoices/`, on the existing `app-data` volume.
- **Tests:** synthetic invoices made in the tests, a parser test per field and per quirk from
  `v1-lessons.md`, upload limits, the two save paths, the concurrency cases, and the gallery tests
  for the new states.
