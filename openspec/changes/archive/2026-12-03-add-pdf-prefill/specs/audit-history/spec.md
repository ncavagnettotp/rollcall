## MODIFIED Requirements

### Requirement: History on the customer view
The customer view SHALL list the history of the customer and all their tire sets, newest first,
each line with the time, the staff member's name and what happened, and a link to the set when it
was about one. A check-in started from an invoice SHALL name the invoice number. There is no
separate history page.

#### Scenario: A customer's story
- **GIVEN** Renata was added, her phone changed, one set checked in and another checked out
- **WHEN** her customer view is opened
- **THEN** her history lists those changes newest first, e.g. "Checked in at Rack B3, RO 48213:
  225/60R17 Bridgestone Alenza" with the set's name linking to its page

#### Scenario: Wording
- **WHEN** history is shown
- **THEN** each kind of change uses its fixed wording: "Added the customer", "Changed the <field>
  to <value>", "Changed the notes", "Archived the customer", "Restored the customer", "Added the
  tire set", "Checked in at <location>, RO <number>, invoice <number>" (leaving out a missing
  part, or "Checked in" with none of them), "Checked out", "Archived the set", "Restored the set"

#### Scenario: A check-in from an invoice
- **WHEN** Dana Whitfield checks a set in from invoice 900123 with RO 48213 and no location
- **THEN** the line reads "Checked in, RO 48213, invoice 900123" by Dana Whitfield; a check-in by
  hand reads as before

#### Scenario: Archived sets keep their history
- **GIVEN** one of Renata's sets is archived
- **WHEN** her customer view is opened
- **THEN** the lines about that set are still listed, linking to its archived page
