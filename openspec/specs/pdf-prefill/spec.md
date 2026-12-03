# pdf-prefill Specification

## Purpose

Staff start a tire set from the customer's Protractor invoice instead of typing it: Rollcall reads
the invoice, fills in the form, suggests the customer, and shows the invoice beside the form. Staff
check every value and press Save. A PDF only ever suggests values; it never changes inventory on
its own.

## Requirements

### Requirement: Uploading an invoice
Signed-in staff SHALL upload one invoice PDF with the "Start from an invoice" card (on the Home
page until the dashboard takes it over). Rollcall SHALL accept a file that is a PDF of at most
10 MB with 1 to 50 pages and no password, and SHALL then open the tire set form filled from it.
Anything else SHALL be refused, changing nothing, with the card showing what to do.

#### Scenario: An invoice
- **WHEN** Dana Whitfield uploads `invoice-900123.pdf`
- **THEN** the "New tire set from an invoice" form opens with "Read from invoice 900123. Check
  every value before saving." and the invoice beside it

#### Scenario: Not a PDF
- **WHEN** a staff member uploads a photo or a Word file renamed to `.pdf`
- **THEN** nothing is stored, status 422, and the card says "This file isn't a PDF. Choose the
  invoice PDF exported from Protractor."

#### Scenario: Too large or too long
- **WHEN** a staff member uploads a PDF over 10 MB, or one with more than 50 pages
- **THEN** nothing is stored and the card says "This PDF is larger than 10 MB." (status 413) or
  "This PDF has more than 50 pages." (status 422), followed by "Export the invoice on its own
  and try again."

#### Scenario: Password-protected or damaged
- **WHEN** a staff member uploads a password-protected PDF, or one that can't be opened
- **THEN** nothing is stored, status 422, and the card says "This PDF is password-protected.
  Export it again from Protractor without a password." or "Rollcall couldn't open this PDF.
  Export it again from Protractor and try again."

#### Scenario: No file chosen
- **WHEN** the card is sent with no file
- **THEN** the card says "Choose a PDF first." and nothing is stored

#### Scenario: Not signed in
- **WHEN** an upload is sent without a signed-in staff session
- **THEN** nothing is stored and the browser is sent to sign in, as for every other page

### Requirement: Keeping invoices
Rollcall SHALL keep every accepted PDF exactly as uploaded, with who uploaded it first and when.
The same file uploaded again SHALL reuse the stored copy. A stored invoice SHALL be shown only
to signed-in staff, inside Rollcall's pages or on its own. An upload that is never saved SHALL
change nothing in inventory or history and SHALL be attached to no record.

#### Scenario: Abandoned upload
- **GIVEN** Dana uploaded invoice 900123
- **WHEN** she leaves the form without saving
- **THEN** no customer, set, stay or history line is added or changed, and no record links to
  the invoice

#### Scenario: Same file twice
- **WHEN** Dana and Marcus Oyelaran upload the same PDF at the same moment
- **THEN** both get the filled-in form, and Rollcall stores the file once

#### Scenario: Opening a stored invoice
- **WHEN** a signed-in staff member opens a stay's invoice link
- **THEN** the PDF opens in the browser exactly as uploaded; without a sign-in the browser is
  sent to sign in, and a stored invoice number that doesn't exist answers "Page not found"

#### Scenario: Kept across restarts
- **WHEN** the containers are recreated
- **THEN** every stored invoice still opens

### Requirement: Values read from an invoice
Rollcall SHALL fill the form only from the invoice's labeled fields and its tire storage
section, and SHALL NOT fill the storage location, season, TPMS sensors or notes. A value that
isn't found, or is found twice with different values, SHALL be left blank, and the check-in date
SHALL never be guessed.

#### Scenario: Where each value comes from
- **WHEN** an invoice is read
- **THEN** "Bill To" gives the customer's name (read as "Last, First" when it has a comma), "Cell"
  (or else another phone label, or the lines under Bill To) the phone, "Email" (or else the lines
  under Bill To) the email, "Description" the vehicle, "VIN" and "Plate" (or "License") the VIN
  and plate, "Work Order #" the RO number, "Invoice #" the invoice number, "Invoice Date" (or else
  "Work Order Date" or "Authorization Date") the check-in date, and the storage notes the sizes,
  brand and model, and On wheels with the wheel description when the tires are on wheels

#### Scenario: Tires only
- **WHEN** the storage heading or its notes say "tires only"
- **THEN** Stored is "Tires only", with no wheel description

#### Scenario: A value found twice
- **WHEN** an invoice has two different "Work Order #" values
- **THEN** the RO number is left empty for staff to type

#### Scenario: The sample invoice
- **WHEN** the gallery's sample invoice is read
- **THEN** the form has:
  - customer Renata Kowalczyk, (555) 014-2271, renata.k@example.com
  - vehicle 2019 Subaru Outback, VIN JF2EXAMPLE0000001, plate IL SMPL 123
  - RO 48213 and check-in date 11/18/2026
  - size 225/60R17, brand and model Bridgestone Alenza, On wheels with "OEM alloys"
  - lug nuts Yes, center caps Unknown, centering rings No
  - an empty storage location, season and notes, and TPMS sensors Unknown

#### Scenario: Untouched choices stay unknown
- **WHEN** the storage section says `Lugs Y / N Center caps Y / N Center rings Y / N`
- **THEN** all three accessories are Unknown, never No

#### Scenario: Staggered set
- **WHEN** the storage notes say `Pirelli P Zero 275/35R21 and 315/30R21`
- **THEN** the front size is 275/35R21, the rear 315/30R21 and the brand and model "Pirelli P
  Zero"

#### Scenario: Section split by a page break
- **WHEN** the storage section continues on the next page after the page footer
- **THEN** the notes and accessories are read as if the footer weren't there

#### Scenario: Dates that aren't the invoice date
- **WHEN** an invoice has no labeled date, only the export time in its page footer and an
  appointment date
- **THEN** the check-in date is empty and the form says "No invoice date found. Enter the
  check-in date."

#### Scenario: No storage section
- **WHEN** an invoice has no tire storage section
- **THEN** customer, vehicle, RO and date are filled, the tire fields are empty, and the form
  says "No tire storage found on this invoice. Fill in the tires from the invoice beside the
  form."

#### Scenario: No readable text
- **WHEN** a scanned PDF with no text is uploaded
- **THEN** the form opens empty with the invoice beside it and "Rollcall couldn't read any text in
  this PDF. Fill in the form from the invoice beside it."

### Requirement: Customer suggestions from an invoice
The form SHALL suggest at most five existing customers whose phone or email matches the
invoice's, or whose name is the same or similar. Staff SHALL choose one of them or "New customer
from the invoice", whose fields are filled from the invoice and can be changed. Rollcall SHALL
never merge customers or change an existing customer's details from an invoice.

#### Scenario: A returning customer
- **GIVEN** Renata Kowalczyk with (555) 014-2271 is a customer
- **WHEN** her invoice is uploaded
- **THEN** the Customer card lists Renata Kowalczyk, (555) 014-2271, "Existing customer",
  already chosen

#### Scenario: A similar name only
- **GIVEN** Renata Kowalczyk is a customer, with another phone
- **WHEN** an invoice billed to "Kowalcyzk, Renata" with a new phone is uploaded
- **THEN** Renata is suggested but not chosen, and saving without a choice says "Choose the
  customer: one of these, or New customer from the invoice."; the same holds for "Renata
  Kowalczyk" written as "Kowalczyk Renata" without a comma

#### Scenario: A strong match is chosen in advance
- **WHEN** a suggestion has the invoice's phone, email or exact name
- **THEN** it is chosen in advance, and suggestions are listed strong matches first

#### Scenario: Nobody matches
- **WHEN** the invoice's customer matches nobody
- **THEN** only "New customer from the invoice" is offered, already chosen, with the name,
  phone and email from the invoice

#### Scenario: An archived customer
- **GIVEN** the matching customer is archived
- **WHEN** the invoice is uploaded
- **THEN** they are listed as archived with a link to their page to restore them, and can't be
  chosen

#### Scenario: Wrong details in a new customer
- **WHEN** New customer is chosen and the invoice had no phone
- **THEN** nothing is saved and the phone field says "Enter a phone number.", as on the New
  customer form

### Requirement: Saving a new set from an invoice
Saving the form filled from an invoice SHALL, in one transaction:
- add the new customer, if New customer was chosen
- add the set, checked in with the form's date, RO number and storage location
- attach the invoice to that first stay

The form's rules and messages SHALL be those of adding a tire set. If a set was saved from the
same invoice since the form was opened, nothing SHALL be saved; the form SHALL say by whom and
when, link to that set, and offer "Save anyway".

#### Scenario: Saving
- **WHEN** Dana checks the form, types Rack B3 as the location and saves
- **THEN** the set's page opens, In shop, with its first stay showing "Invoice 900123"
- **AND** Renata's history shows "Added the tire set" and "Checked in at Rack B3, RO 48213,
  invoice 900123" by Dana Whitfield

#### Scenario: With a new customer
- **WHEN** New customer from the invoice is chosen and the form is saved
- **THEN** the customer and the set are both added; history shows "Added the customer", "Added
  the tire set" and the check-in, all by the same staff member at the same time

#### Scenario: A mistake in the form
- **WHEN** the form is saved with a front size that isn't a size
- **THEN** nothing is saved, status 422, the field has its message, and the invoice is still
  shown beside the form

#### Scenario: Two staff save from the same invoice
- **GIVEN** Dana and Marcus both opened the form from invoice 900123
- **WHEN** Marcus saves, then Dana saves
- **THEN** Dana's save is refused with "Marcus Oyelaran already saved a set from invoice 900123
  at <time>", a link to that set, her values kept and a "Save anyway" button; pressing it saves
  a second set

#### Scenario: The chosen customer was archived meanwhile
- **GIVEN** Dana chose Renata on the form
- **WHEN** Marcus archives Renata, then Dana saves
- **THEN** nothing is saved and the form says "Renata Kowalczyk is archived. Restore the customer
  first."

### Requirement: Checking a returning set in from an invoice
Each suggested customer that can be chosen SHALL have their checked-out sets offered with "Check
in this set instead", opening a form where the invoice's values replace the stored ones and
every field the invoice lacks keeps its stored value. Saving SHALL, in one transaction, save the
changed details and start a new stay with the invoice attached. It SHALL be refused, changing
nothing, if the set was changed, checked in or archived since the form was opened.

#### Scenario: Which sets are offered
- **GIVEN** Renata has a checked-out summer set matching the invoice's size, a checked-out winter
  set, a set in the shop and an archived set
- **WHEN** her invoice is uploaded
- **THEN** under her name the summer set is listed first, marked "Matches the invoice" (same size
  or VIN), then the winter set; the set in the shop and the archived set are not offered

#### Scenario: Back for the season
- **GIVEN** Renata's Alenza set is checked out, stored with the plate IL OLD 456
- **WHEN** her new invoice with the plate IL SMPL 123 is uploaded and Dana presses "Check in this
  set instead" under her name
- **THEN** the form "Check in 225/60R17 Bridgestone Alenza from invoice 900123" shows the plate
  IL SMPL 123, keeps the stored notes and season, says "The invoice changed the plate.", and has
  the check-in date and RO from the invoice

#### Scenario: Saving the check-in
- **WHEN** Dana saves that form with Rack B3
- **THEN** the set is In shop with a new stay showing "Invoice 900123"; earlier stays and their
  invoices are unchanged
- **AND** Renata's history shows "Changed the plate to IL SMPL 123" and "Checked in at Rack B3, RO
  48213, invoice 900123" by Dana Whitfield

#### Scenario: Nothing to replace
- **WHEN** the invoice's values all match what was stored
- **THEN** the form says nothing changed, and saving adds only the check-in line to history

#### Scenario: Two staff check the same set in
- **GIVEN** Dana and Marcus both opened "Check in this set instead" for the same set
- **WHEN** Marcus saves, then Dana saves
- **THEN** exactly one stay is started; Dana sees the set as it now is with "Already checked in by
  Marcus Oyelaran at <time>.", and only Marcus's lines are in history

#### Scenario: The set was edited meanwhile
- **GIVEN** Dana opened "Check in this set instead"
- **WHEN** Marcus edits the set, then Dana saves
- **THEN** nothing is saved and the save conflict card says "This set was changed by Marcus
  Oyelaran at <time> while you were editing", keeping her values, with the invoice still beside
  the form

#### Scenario: A check-in date before the last check-out
- **WHEN** the invoice date is before the day the set was last checked out
- **THEN** saving is refused with the check-in date's usual message, "Use <date> or later: the
  set was checked out that day."
