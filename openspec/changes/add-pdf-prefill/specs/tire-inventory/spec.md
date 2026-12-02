## MODIFIED Requirements

### Requirement: The tire set page
The tire set page SHALL show the set's name, status badge, customer (linking to their view) with
phones, its details, where it is now, and all its stays newest first, each with the invoice it was
started from when there is one. Its buttons SHALL follow its status: in the shop, Check out and
Edit; out, Check in, Edit and Archive; archived, Restore; none while the customer is archived.

#### Scenario: In too long
- **GIVEN** the "in too long" setting is 6 months and today is 11/18/2026
- **WHEN** a set checked in on 5/17/2026 is shown, here, on the customer view or in search
- **THEN** it has the "In too long" badge and its Where card is red; a set checked in on
  5/18/2026 does not

#### Scenario: Stays
- **GIVEN** a set has been checked in four times
- **WHEN** its page is opened
- **THEN** the history card says "4 stays" and lists each with its dates, RO and location, the
  current one marked "now"

#### Scenario: A stay's invoice
- **GIVEN** the set's current stay was started from invoice 900123 and an earlier stay was
  checked in by hand
- **WHEN** its page is opened
- **THEN** the current stay shows "Invoice 900123", linking to the stored PDF, and the earlier
  stay shows no invoice

#### Scenario: Customer archived
- **GIVEN** Renata is archived
- **WHEN** one of her sets is opened
- **THEN** it has no buttons and says "Renata Kowalczyk is archived. Restore the customer to use
  this set."

#### Scenario: An address that doesn't exist
- **WHEN** a set number that doesn't exist is opened
- **THEN** the "Page not found" page is shown with status 404
