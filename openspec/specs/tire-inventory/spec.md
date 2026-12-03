# tire-inventory Specification

## Purpose

Tire sets are what the shop stores: the tires one customer leaves together, kept permanently
under that customer and checked in and out any number of times, each visit kept as a stay. Staff
find any set again by customer, size, vehicle, RO number or storage location.

## Requirements

### Requirement: Tire set details
A tire set SHALL belong to one customer and have: a front size and, if staggered, a rear size;
brand and model; season (summer, winter, all-season or not given); stored on wheels or tires
only, with an optional wheel description; lug nuts, center caps, centering rings and TPMS
sensors, each unknown, yes or no; the vehicle as text with optional VIN and plate; and notes.
Nothing is recorded per tire.

#### Scenario: Unknown is never no
- **WHEN** a set is saved without anyone touching the four accessory choices
- **THEN** each is stored and shown as Unknown, never as No

#### Scenario: Stored must be chosen
- **WHEN** a set is saved with neither On wheels nor Tires only chosen
- **THEN** nothing is saved and "Choose On wheels or Tires only." is shown next to the choice

#### Scenario: VIN
- **WHEN** a set is saved with the VIN `jf2example00001`
- **THEN** nothing is saved and the VIN field says "A VIN has 17 letters and digits; this one has
  15."; a 17-character VIN is stored in capitals, and an empty VIN is allowed

#### Scenario: Text limits
- **WHEN** a set is saved with a brand and model, wheel description, vehicle or plate over its
  limit (120 characters; plate 20), or notes over 2,000 characters
- **THEN** nothing is saved and that field says "Use at most <limit> characters; this one has
  <count>."

#### Scenario: The set's name
- **WHEN** a set is shown anywhere (customer view, search, its own page, history links)
- **THEN** it is named by its size or sizes and brand and model, e.g. "225/60R17 Bridgestone
  Alenza" or "275/35R21 and 315/30R21 Pirelli P Zero"; with no brand, by its size alone

### Requirement: Tire sizes
A size SHALL be either metric (width/aspect R rim, optionally starting with P or LT) or
flotation (diameter x width R rim). Rollcall SHALL accept a size typed with slashes, spaces,
dashes or as digits only, store it in its standard form, and compare sizes by their digits.

#### Scenario: Metric typed any way
- **WHEN** a staff member types `225/60R17`, `225 60 17`, `225-60-17`, `225/60r17` or `2256017`
- **THEN** the size is stored and shown as `225/60R17`

#### Scenario: Flotation
- **WHEN** a staff member types `35x12.50R20`, `35X12.5R20` or `35125020`
- **THEN** the size is stored and shown as `35x12.50R20`

#### Scenario: Light truck
- **WHEN** a staff member types `LT265/70R17`
- **THEN** it is stored and shown as `LT265/70R17`

#### Scenario: Not a size
- **WHEN** the front size is `22555` or empty
- **THEN** nothing is saved and the field says "Enter a full size, e.g. 225/60R17 or
  35x12.50R20."; a rear size that is not a size says "Enter a full size, e.g. 255/55R17, or leave
  it empty."

### Requirement: Adding a tire set
Staff SHALL add a tire set from the customer view's Add tire set button. The form SHALL include
the check-in (date, today by default; RO number; storage location), and saving SHALL create the
set already checked in, with its first stay. A set can't be added to an archived customer.

#### Scenario: A new set
- **WHEN** Dana Whitfield adds a 225/60R17 Bridgestone Alenza set for Renata with RO 48213 at
  Rack B3 and saves
- **THEN** the set's page opens showing In shop, "Checked in. Rack B3, RO 48213." and one stay
  starting today
- **AND** Renata's history shows "Added the tire set" and "Checked in at Rack B3, RO 48213" by
  Dana Whitfield, both linking to the set

#### Scenario: Mistakes in the form
- **WHEN** the set is saved with the front size `22555`, the rear size `245` and a 15-character
  VIN
- **THEN** nothing is saved, status 422, "Three values need fixing before the set can be saved."
  and each field keeps its value with its message

#### Scenario: Archived customer
- **GIVEN** Renata is archived
- **WHEN** a new set is posted for her by hand
- **THEN** nothing is saved and her view says "Renata Kowalczyk is archived. Restore the customer
  first."

### Requirement: Editing a tire set
Staff SHALL edit a set that isn't archived. While the set is in the shop, the edit form SHALL
also show the current stay's date, RO number and location, so they can be corrected. A save SHALL
be checked against the version the form was opened with; if someone else saved the set in
between, nothing SHALL be saved and the form SHALL say who and when, keeping what was typed.

#### Scenario: Saving a change
- **WHEN** Marcus Oyelaran changes the brand and model to "Bridgestone Alenza AS Ultra" and the
  storage location to "Rack C2" and saves
- **THEN** the set page shows both, and Renata's history shows "Changed the brand and model to
  Bridgestone Alenza AS Ultra" and "Changed the storage location to Rack C2" by Marcus Oyelaran

#### Scenario: Two staff save the same set
- **GIVEN** Dana and Marcus both opened the set's edit form
- **WHEN** Marcus saves, then Dana saves
- **THEN** Dana's save is refused with status 409 and "This set was changed by Marcus Oyelaran at
  <time> while you were editing", her values kept, with a "load their version" link; saving again
  replaces his values

#### Scenario: Checked out while being edited
- **GIVEN** Dana opened the edit form while the set was in the shop
- **WHEN** Marcus checks the set out, then Dana saves
- **THEN** Dana's save is refused with the save conflict card naming Marcus, because the set is no
  longer as she saw it

#### Scenario: Notes
- **WHEN** only the notes are changed
- **THEN** history shows "Changed the notes", without the text

#### Scenario: Archived set
- **WHEN** an archived set's edit address is opened or posted to by hand
- **THEN** nothing is saved and the set's page says "This set is archived. Restore it first."

### Requirement: Checking a set out
A set in the shop SHALL be checked out with one press of Check out, on its page, on the customer
view or in search results. Its current stay SHALL end today, in the shop's time zone, and the
person SHALL return to the page they pressed it on with "Checked out <set name>.". A set that is
not in the shop SHALL NOT be checked out.

#### Scenario: Check out
- **WHEN** Dana presses Check out on Renata's Alenza set in search results
- **THEN** the same search is shown again with "Checked out 225/60R17 Bridgestone Alenza.", the
  set's stay now ends today, and history shows "Checked out" by Dana Whitfield

#### Scenario: Two staff press Check out on the same set
- **GIVEN** Dana and Marcus both see the set in the shop
- **WHEN** both press Check out at the same moment
- **THEN** exactly one checks it out; the other sees the set as it now is, with "Already checked
  out by <name> at <time>.", and only one history line is added

### Requirement: Checking a set in
A checked-out set SHALL be checked in with the Check in step: date (today by default, not after
today and not before the day its last stay ended), RO number (optional, up to 20 characters) and
storage location (optional, up to 120 characters). Each check-in SHALL start a new stay; a set
SHALL never have two stays open at once.

#### Scenario: Check in
- **WHEN** Dana checks Renata's Alenza set in with RO 48213 at Rack B3
- **THEN** the set's page shows In shop with "Checked in. Rack B3, RO 48213.", the Where card with
  Rack B3 and the date, and the new stay at the top of its history; earlier stays are unchanged
- **AND** Renata's history shows "Checked in at Rack B3, RO 48213" by Dana Whitfield

#### Scenario: Dates out of range
- **WHEN** the check-in date is tomorrow, or before the day the last stay ended
- **THEN** nothing is saved, status 422, and the date says "The date can't be after today." or
  "Use 4/20/2026 or later: the set was checked out that day."

#### Scenario: Two staff check the same set in
- **GIVEN** Dana and Marcus both opened the Check in step for the same set
- **WHEN** both save
- **THEN** exactly one stay is started; the other is shown the set as it now is with "Already
  checked in by <name> at <time>.", and only one history line is added

#### Scenario: Archived set or customer
- **WHEN** a check-in is posted by hand for an archived set, or a set of an archived customer
- **THEN** nothing is saved and the set's page says why: "This set is archived. Restore it first."
  or "Renata Kowalczyk is archived. Restore the customer first."

### Requirement: Archiving and restoring a set
A set SHALL be archived only while it is checked out, for example once sold or added by mistake.
An archived set is hidden from search (except the Archived filter), keeps its stays and history,
can't be edited or checked in, and can be restored, which makes it a checked-out set again.

#### Scenario: Archive
- **WHEN** Marcus presses Archive on a checked-out set
- **THEN** its page shows the Archived card with today's date and only Restore, Renata's view
  lists it under Archived, and history shows "Archived the set" by Marcus Oyelaran

#### Scenario: In the shop
- **WHEN** an archive of a set in the shop is posted by hand
- **THEN** nothing changes and the page says "Check the set out before archiving it."

#### Scenario: Restore
- **WHEN** a staff member presses Restore on an archived set
- **THEN** the set is out again with its stays unchanged, and history shows "Restored the set"
  with their name

#### Scenario: Restore while the customer is archived
- **GIVEN** Renata is archived
- **WHEN** one of her archived sets is restored by hand
- **THEN** nothing changes and the page says "Renata Kowalczyk is archived. Restore the customer
  first."

#### Scenario: Pressed twice
- **WHEN** two staff press Archive on the same set at the same moment
- **THEN** one archives it, the other sees "Already archived by <name> at <time>.", and one history
  line is added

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

### Requirement: Search
The Search page SHALL find customers with one box. Every word typed SHALL appear (ignoring case)
in the customer's name or phones, or in one tire set's size, brand and model, vehicle, VIN, plate,
any RO number of its stays or its current location. A word that reads like a size or phone
SHALL also match phones and sizes by its digits. Results are customers, 20 per page, each with
the sets that matched.

#### Scenario: Size typed as digits
- **WHEN** a staff member searches for `2256017`
- **THEN** every customer with a 225/60R17 set is found, each result says "size 225/60R17", and
  searching `225/60R17` finds the same

#### Scenario: Digits only where they read like a size or phone
- **WHEN** a staff member searches for `jf2`, the start of a VIN
- **THEN** sets whose VIN contains "jf2" are found, not every customer with a 2 in a phone or
  size; `235 70 18` typed with spaces finds 235/70R18 sets

#### Scenario: Name and phone
- **WHEN** a staff member searches for `kowalczyk`, `renata k` or `014-2271`
- **THEN** Renata is found with all her sets that are not archived

#### Scenario: Words across customer and set
- **WHEN** a staff member searches for `renata alenza`
- **THEN** Renata is found with only her Alenza set listed, and "1 more set on their page"

#### Scenario: Nothing typed
- **WHEN** the Search page is opened with nothing typed and the All filter
- **THEN** it asks for a search instead of listing every customer, and offers New customer

#### Scenario: Many results
- **WHEN** a search finds 45 customers
- **THEN** the page says how many customers and sets match, shows 1 to 20 with Next, and the
  following pages show 21 to 40 and 41 to 45, sorted by last name then first name

#### Scenario: Only archived ones match
- **WHEN** a search finds nothing, but would find an archived customer or set
- **THEN** the page says no customers match and links to the same search under Archived

### Requirement: Search filters
Search SHALL offer the filters All (the default; archived customers and sets hidden), In shop,
Out, Too long and Archived. A filter SHALL narrow the sets listed and keep what was typed; with
nothing typed, a filter other than All SHALL list every matching set. In shop and Too long SHALL
list the longest-in first.

#### Scenario: Too long from the dashboard
- **GIVEN** the "in too long" setting is 6 months
- **WHEN** Search is opened with the Too long filter and nothing typed
- **THEN** every set in the shop longer than 6 months is listed under its customer, longest in
  first, with the note "In the shop longer than 6 months (set in Admin settings). Longest first."

#### Scenario: Archived
- **WHEN** the Archived filter is chosen
- **THEN** archived customers (with their sets) and archived sets of other customers are listed,
  with the note "Archived customers and archived tire sets: hidden everywhere else."

#### Scenario: A filter keeps the search
- **GIVEN** `subaru` was searched
- **WHEN** the In shop filter is chosen
- **THEN** only Subaru sets in the shop are listed, and the box still says `subaru`

#### Scenario: A setting change is used at once
- **WHEN** an admin changes "in too long" from 6 to 8 months
- **THEN** the next Too long search and every "In too long" badge use 8 months
