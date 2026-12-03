## MODIFIED Requirements

### Requirement: Uploading an invoice
Signed-in staff SHALL upload one invoice PDF with the "Start from an invoice" card on the
dashboard. Rollcall SHALL accept a file that is a PDF of at most
10 MB with 1 to 50 pages and no password, and SHALL then open the tire set form filled from it.
Anything else SHALL be refused, changing nothing, with the card showing what to do.

#### Scenario: An invoice
- **WHEN** Dana Whitfield uploads `invoice-900123.pdf`
- **THEN** the "New tire set from an invoice" form opens with "Read from invoice 900123. Check
  every value before saving." and the invoice beside it

#### Scenario: Not a PDF
- **WHEN** a staff member uploads a photo or a Word file renamed to `.pdf`
- **THEN** nothing is stored, status 422, and the dashboard is shown with the card saying "This
  file isn't a PDF. Choose the invoice PDF exported from Protractor."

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
