# Spec Delta

## Purpose

The dashboard is the page staff land on: five numbers that show the state of the shop, each
counted by one exact rule and linking to the list it counts, this week's check-ins and
check-outs, and the shortcuts where most work starts.

## ADDED Requirements

### Requirement: The dashboard page
Signed-in staff SHALL see the dashboard at `/`, named Dashboard in the navigation. It SHALL show
five numbers in this order: Sets in the shop, In too long, Checked in, Checked out, Customers;
then the search box, the "Start from an invoice" card, New customer, and This week. The numbers
SHALL be counted when the page is loaded. The dashboard changes no data.

#### Scenario: Opening the dashboard
- **GIVEN** Dana Whitfield is signed in
- **WHEN** her browser opens `/`
- **THEN** she sees Dashboard with the five numbers, the search box, the upload card, New
  customer and This week, and Dashboard is the current item in the navigation

#### Scenario: A new shop
- **GIVEN** no customers or tire sets exist
- **WHEN** the dashboard is opened
- **THEN** every number is 0 and This week says "Nothing checked in or out this week (since
  Monday <date>)."

#### Scenario: Numbers are current when loaded
- **GIVEN** Dana has the dashboard open showing 142 sets in the shop
- **WHEN** Marcus checks a set out and Dana reloads the page
- **THEN** her dashboard shows 141

#### Scenario: Not signed in
- **WHEN** `/` is opened without a signed-in staff session
- **THEN** the browser is sent to sign in, as for every other page

### Requirement: Sets in the shop
Sets in the shop SHALL count the tire sets that have an open stay: checked in and not yet checked
out. Its link SHALL open Search with the In shop filter, which lists exactly those sets.

#### Scenario: Counting
- **GIVEN** three sets are checked in, one of them twice in the past, and two sets are checked out
- **WHEN** the dashboard is opened
- **THEN** Sets in the shop is 3

#### Scenario: The link agrees with the number
- **WHEN** Dana presses Sets in the shop showing 142
- **THEN** Search opens with the In shop filter and lists 142 sets

### Requirement: In too long
In too long SHALL count the sets in the shop whose current stay began before the same day, in
the shop's time zone, *N* months ago, *N* being the shop's "in too long" setting. The number
SHALL say "over <N> months" under it, be shown as a warning when above 0, and link to Search with
the Too long filter, which lists exactly those sets.

#### Scenario: The boundary day
- **GIVEN** the setting is 6 months and today in the shop is 11/18/2026
- **WHEN** one set in the shop was checked in on 5/17/2026 and another on 5/18/2026
- **THEN** In too long counts the first and not the second

#### Scenario: The setting changes
- **GIVEN** In too long shows 5 with "over 6 months"
- **WHEN** an admin changes the setting to 8 months and the dashboard is reloaded
- **THEN** In too long counts against 8 months and says "over 8 months"

#### Scenario: The link agrees with the number
- **WHEN** Dana presses In too long showing 5
- **THEN** Search opens with the Too long filter and lists 5 sets, longest in first

#### Scenario: Nothing in too long
- **WHEN** no set in the shop is in too long
- **THEN** In too long shows 0 and is not shown as a warning

### Requirement: This week
The week SHALL start on Monday at 00:00 in the shop's time zone. Checked in SHALL count the
check-ins entered since then, including a new set's first check-in, by when staff saved them,
whatever date the stay was given. Checked out SHALL count the check-outs entered since then. Both
SHALL say "this week, since Monday <date>" and link to This week on the dashboard.

#### Scenario: Entered this week with an earlier date
- **GIVEN** it is Monday 11/16/2026 in the shop
- **WHEN** Dana checks a set in with the invoice date, Friday 11/13/2026
- **THEN** Checked in counts it this week

#### Scenario: Entered last week
- **GIVEN** a set was checked in on Sunday 11/15/2026 at 23:50 shop time
- **WHEN** the dashboard is opened on Monday 11/16/2026
- **THEN** Checked in does not count it

#### Scenario: In and out in the same week
- **WHEN** a set is checked in on Tuesday and checked out on Thursday of the same week
- **THEN** Checked in and Checked out each count it once

#### Scenario: Changing a stay's date is not a check-in
- **WHEN** Dana edits the check-in date of a set already in the shop
- **THEN** Checked in does not change

#### Scenario: Archived later
- **WHEN** a set checked out this week is archived afterwards
- **THEN** it is still counted in Checked out

### Requirement: Customers in the shop
Customers SHALL count the customers with at least one set in the shop, each once however many of
their sets are in. It SHALL say "with a set in the shop" under it and link to Search with the In
shop filter, which lists exactly those customers.

#### Scenario: A customer with two sets in
- **GIVEN** Renata has two sets in the shop and Walter has one
- **WHEN** the dashboard is opened
- **THEN** Customers is 2 and Sets in the shop is 3

### Requirement: This week's list
This week SHALL list the week's check-ins and check-outs, newest first: the latest 12, and when
there are more, "the 12 latest of <n>" with "Show all <n>", which lists the whole week on the
dashboard. Each line SHALL show the time, the staff member, the customer's name, the history's
wording and a link to the set. Its total SHALL equal Checked in plus Checked out.

#### Scenario: A busy week
- **GIVEN** 23 check-ins and 4 check-outs were entered this week
- **WHEN** the dashboard is opened
- **THEN** This week lists the 12 latest with "the 12 latest of 27" and "Show all 27"
- **AND** pressing Show all 27 lists all 27, newest first

#### Scenario: A line
- **WHEN** Dana Whitfield checks Renata Kowalczyk's Alenza set in at Rack B3 with RO 48213 from
  invoice 900123
- **THEN** This week's newest line reads "Renata Kowalczyk: checked in at Rack B3, RO 48213,
  invoice 900123" with the time, Dana Whitfield, and the set's name linking to its page

#### Scenario: A set archived since
- **WHEN** a line's set has been archived since
- **THEN** the line is still listed and its link opens the archived set's page
