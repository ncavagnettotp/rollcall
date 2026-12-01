# customers Specification

## Purpose

Customers are the root of Rollcall's records: the people whose tires the shop stores. Staff add
and edit them, see all of their tire sets and history on one page, and archive them when they no
longer store tires, without ever losing their history.

## Requirements

### Requirement: Customer details
A customer SHALL have a first and a last name (each 1 to 80 characters once trimmed), one or
more phone numbers, an optional email and optional notes (up to 2,000 characters). A phone SHALL
have 10 digits, or 11 starting with 1, however it is typed, and SHALL be stored and shown as
(555) 014-2271. Customers never sign in; only staff accounts do.

#### Scenario: Typed any way
- **WHEN** a staff member saves a customer with the phone `555.014.2271` and the name
  ` Renata  ` / `Kowalczyk`
- **THEN** the customer is shown as "Renata Kowalczyk" with the phone "(555) 014-2271"

#### Scenario: Mistakes are named beside their fields
- **WHEN** a staff member saves a new customer with no last name, the phone `555-01` and the email
  `marisol.tb@`
- **THEN** nothing is saved, the form is shown again with status 422 and "Three values need
  fixing before the customer can be saved.", and each field keeps what was typed with its message
  next to it: "Enter a last name.", "Enter a full phone number, e.g. (555) 014-2271." and "Check
  the email address: a name, @ and a domain, e.g. name@example.com."

#### Scenario: No phone at all
- **WHEN** a staff member saves a customer with every phone field empty
- **THEN** nothing is saved and the first phone field says "Enter a phone number."

#### Scenario: A second phone
- **WHEN** a customer is saved with one phone
- **THEN** the form shows one more empty phone field next time, so another number can be added;
  empty phone fields are ignored when saving

### Requirement: Adding a customer
Staff SHALL add a customer with the New customer form, opened from Search. When the name (ignoring
case and extra spaces) or any phone matches an existing customer, the first save SHALL save
nothing and show those customers, each with a link to open them, and the button becomes "Save as
a new customer". Rollcall SHALL never merge customers on its own.

#### Scenario: A new customer
- **WHEN** Dana Whitfield saves the new customer Marisol Tanaka-Brooks with one phone
- **THEN** Marisol's customer view opens with "Customer added. Add their first tire set." and no
  tire sets yet
- **AND** her history shows "Added the customer" by Dana Whitfield with the time

#### Scenario: Already a customer?
- **GIVEN** Renata Kowalczyk with the phone (555) 014-2271 is a customer
- **WHEN** a staff member saves a new customer named "renata kowalczyk", or any name with the
  phone 555-014-2271
- **THEN** nothing is saved, the "Already a customer?" card lists Renata with her phone and an
  "Open Renata Kowalczyk" link, the typed values are kept and the button says "Save as a new
  customer"

#### Scenario: Saving anyway
- **GIVEN** the "Already a customer?" card is shown
- **WHEN** the staff member presses "Save as a new customer"
- **THEN** a second, separate customer is saved; the two are never joined

#### Scenario: Archived customers count too
- **GIVEN** an archived customer has the same phone
- **WHEN** a new customer is saved with that phone
- **THEN** the archived customer is listed in the card as well, so they can be opened and
  restored instead

#### Scenario: Two staff adding the same person at once
- **WHEN** two staff members save the same new customer at the same moment, neither having seen
  the other
- **THEN** both customers are saved, each with its own "Added the customer" history line, and the
  next person to add that name or phone sees both in the card

### Requirement: Editing a customer
Staff SHALL edit a customer's details with the Edit button on the customer view, unless the
customer is archived. A save SHALL be checked against the version of the customer the form was
opened with; if someone else saved in between, nothing SHALL be saved and the form SHALL say who
changed it and when, keeping what was typed. Saving again then replaces their version.

#### Scenario: Saving a change
- **WHEN** Marcus Oyelaran changes Renata's phone to (555) 014-2272 and saves
- **THEN** her customer view shows the new phone
- **AND** her history shows "Changed the phone to (555) 014-2272" by Marcus Oyelaran with the time

#### Scenario: Two staff save the same customer
- **GIVEN** Dana and Marcus both opened Renata's edit form
- **WHEN** Marcus saves, then Dana saves
- **THEN** Dana's save is refused with status 409 and the "Save conflict" card: "This customer
  was changed by Marcus Oyelaran at <time> while you were editing", with her typed values kept and
  a "load their version" link
- **AND** if Dana presses Save again, her values replace Marcus's and both saves are in history

#### Scenario: Nothing changed
- **WHEN** a staff member saves the edit form without changing anything
- **THEN** the customer view opens and no history line is added

#### Scenario: Archived customer
- **GIVEN** Renata is archived
- **WHEN** a staff member opens her edit address or posts a change to it by hand
- **THEN** nothing is saved and her customer view says "Renata Kowalczyk is archived. Restore
  the customer first."

### Requirement: Archiving and restoring a customer
A customer SHALL be archived only while none of their tire sets is checked in. Archiving hides
the customer and all their sets from search (except the Archived filter) and removes check in,
check out and Add tire set from their sets; restoring brings everything back as it was. Nothing
is deleted.

#### Scenario: Archive
- **GIVEN** all of Renata's sets are checked out
- **WHEN** Marcus presses Archive on her customer view
- **THEN** her view shows the Archived card with today's date and only a Restore button, her sets
  have no check in or check out, and she no longer appears in search except under Archived
- **AND** her history shows "Archived the customer" by Marcus Oyelaran

#### Scenario: A set is still in the shop
- **GIVEN** one of Renata's sets is checked in
- **WHEN** her customer view is shown
- **THEN** it has no Archive button, and an Archive request made by hand is refused with "Check
  out every tire set before archiving Renata Kowalczyk." and changes nothing

#### Scenario: Restore
- **WHEN** a staff member presses Restore on an archived customer
- **THEN** the customer and their sets are back in search, each set as it was before (out, or
  archived if it was archived on its own), and history shows "Restored the customer" with their
  name

#### Scenario: Archive and check in at the same moment
- **GIVEN** all of Renata's sets are out and Marcus's page shows Archive
- **WHEN** Marcus archives Renata at the same moment as Dana checks one of her sets in
- **THEN** exactly one succeeds: either the set is checked in and the archive is refused with the
  "Check out every tire set" message, or Renata is archived and the check-in is refused with
  "Renata Kowalczyk is archived. Restore the customer first."

#### Scenario: Pressed twice
- **GIVEN** Dana and Marcus both have Renata's view open with Archive showing
- **WHEN** both press Archive
- **THEN** one archives her and the other sees "Already archived by <name> at <time>.", with one
  history line

### Requirement: The customer view
The customer view SHALL show the customer's name, phones, email and notes, then their tire sets
in three groups: in the shop (longest in first), out (most recently out first) and archived (most
recently archived first), each set with its status and check in or check out, followed by the
history of the customer and all their sets, newest first.

#### Scenario: A customer with sets
- **GIVEN** Renata has one set in the shop, one out and one archived
- **WHEN** a staff member opens her customer view
- **THEN** "In the shop" lists the set with its location, check-in date and RO and a Check out
  button; "Out" lists the other with the date it went out and a Check in button; "Archived"
  lists the third with the date it was archived and no button

#### Scenario: No sets yet
- **WHEN** a customer with no tire sets is opened
- **THEN** the view says "No tire sets yet." with an Add tire set button

#### Scenario: An address that doesn't exist
- **WHEN** a staff member opens the customer view of a customer number that doesn't exist
- **THEN** the "Page not found" page is shown with status 404
