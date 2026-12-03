# audit-history Specification

## Purpose

Every change to a customer or tire set is kept: who made it, when, and what changed, so staff can
see what happened to a customer's tires and nobody's work can be lost or quietly rewritten.

## Requirements

### Requirement: Every change is recorded
Every change to a customer or tire set SHALL add history in the same transaction as the change:
the signed-in staff member, the time, the customer, the set if any, and what changed, including
the value before and after each edited field. History SHALL NOT be edited or deleted, by Rollcall
or by a database user. A save that changes nothing SHALL add no history.

#### Scenario: Who and when
- **WHEN** Dana Whitfield checks a set in at 9:14 AM
- **THEN** the history line says 9:14 AM in the shop's time zone and "Dana Whitfield"

#### Scenario: The name at the time
- **GIVEN** Dana Whitfield made changes, and her account was later turned off
- **WHEN** a customer's history is shown
- **THEN** her lines still show "Dana Whitfield"

#### Scenario: Before and after are kept
- **WHEN** Marcus changes a phone from (555) 014-2271 to (555) 014-2272
- **THEN** history keeps both values, and shows "Changed the phone to (555) 014-2272" by Marcus
  Oyelaran

#### Scenario: One line per field
- **WHEN** an edit changes the vehicle and the plate together
- **THEN** history shows two lines, "Changed the vehicle to …" and "Changed the plate to …", both
  with the same time and name

#### Scenario: A failed change leaves no history
- **WHEN** a save is refused (a mistake, a save conflict, an archived record, an "already" message)
- **THEN** no history line is added

#### Scenario: History can't be changed
- **WHEN** anyone updates, deletes or empties the history in the database directly
- **THEN** the database refuses and the history is unchanged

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
