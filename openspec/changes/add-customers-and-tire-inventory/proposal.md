# Proposal: add customers and tire inventory

## Why

Rollcall exists to answer "whose tires are these, and where are they?". Staff can sign in now
(`add-accounts`), but there is nothing to look up yet. This change makes the core of the app
work: customers, their tire sets, checking sets in and out, and finding them again. The customer
view, the tire set page and the search page were designed and approved in `add-ui-components`;
this change fills them with real data. It is fourth in the build order in
`plan-rollcall-rewrite/design.md`.

## What Changes

- **Customers.** Staff add a customer (first and last name, one or more phones, email, notes) and
  edit them later. Adding someone whose name or phone is already in Rollcall shows the existing
  customer first, so the same person is not added twice by accident. Nothing is ever merged
  automatically.
- **Tire sets under a customer.** A set has one size or two (staggered), brand and model, season,
  on wheels or tires only with a wheel description, the four unknown/yes/no accessories, the
  vehicle as text (with VIN and plate) and notes. A new set is checked in as it is saved.
- **Check in and check out, with stays kept.** Each check-in starts a stay (date, RO number,
  storage location); check-out ends it. A set can come back any number of times. A set is never
  in the shop twice at once. While a set is in the shop, its edit form also shows the current
  stay's date, RO number and location, so a set moved to another rack or a mistyped RO can be
  put right (the approved edit mockup gains that card; the owner re-checks it).
- **Archive and restore** for sets (only while checked out) and customers (only when none of
  their sets are in the shop). Nothing is deleted.
- **Search.** One box finds customers and their sets by name, phone, tire size (by digits), brand,
  vehicle, VIN, plate, RO number and storage location, with the filters In shop, Out, Too long
  and Archived. "Too long" uses the shop setting admins already edit.
- **Many people at once.** Edits are checked against the version the person saw. Check-in,
  check-out, archive and restore are checked against the state the person saw. Nothing is
  silently overwritten, and a second click on the same button is refused with a clear message.
- **History.** Every change to a customer or set is recorded with the staff member and the time,
  and can't be edited or deleted. The customer view lists it.
- **Navigation** gains Search. The temporary Home page stays until `add-dashboard`.

**Audit history is folded in, not split** (plan task 5.4 asked for the choice to be recorded).
The three specs hold 17 requirements (customers 5, tire sets and search 10, history 2), over the
plan's "roughly ten". A separate `add-audit-history` change would mean building customers and
sets with no history first, which the project rules forbid: every data change must show in
history with the staff member's name. The history part is only two requirements, so it rides
along as its own `audit-history` capability. Splitting search out instead was considered; it
would leave staff with no way to find a customer, so it stays.

## Capabilities

### New Capabilities

- `customers`: customer records, the customer form with duplicate warnings, editing, archiving
  and restoring, and the customer view.
- `tire-inventory`: tire sets under their customer, tire sizes, check in and check out with
  stays, archiving and restoring sets, the tire set page, and search.
- `audit-history`: what is recorded for every customer and tire set change, that it can't be
  changed, and where it is shown.

### Modified Capabilities

None. The page frame requirement (platform) already covers navigation in general; adding the
Search link changes no requirement. Account history (`accounts`) stays as it is, in its own table.

## Out of scope

- **PDF upload and pre-fill**, the invoice beside the form, attaching a PDF to a stay and the
  customer suggestions by similar name: `add-pdf-prefill`. The form's "from an invoice" states
  stay mockups only.
- **The dashboard and its numbers**: `add-dashboard`. The Home page stays as it is.
- **Changing the "in too long" setting**: already done in `add-accounts`; this change only reads
  it.
- **Moving sets between customers, and merging two customers.** A set added to the wrong
  customer is archived and added again under the right one.
- **Deleting anything**, editing past stays, backdating a check-out, and undoing a check-in or
  check-out other than by the opposite action.
- **Storage billing, renewals, reminders, printing labels, exporting.**
- **A history page or a shop-wide activity log**: history is shown on the customer view only.
- **HTTPS and backups**: `add-operations`.

## Impact

- **New code:** `rollcall/inventory/` (rules, store, history wording, customer routes, tire set
  routes, search) and the migration `rollcall/migrations/0002_inventory.sql`.
- **Changed code:**
  - `rollcall/main.py`: the new routers and the Search navigation item.
  - `views/customer.py` and `views/tire_set.py`: the two forms gain the record's `version` and
    hidden fields, which the templates render as hidden inputs. The gallery is unchanged, since
    both default to empty.
  - `pages/customer.html`, `pages/tire_set.html`: the hidden inputs, and nothing else.
  - `mockups/tire_set_samples.py`: the edit and save-conflict states show the current stay's
    card, as the real edit form will.
- **No new dependencies.**
- **Tests:** new test modules per area; a fixture for making customers and sets through the
  store; the gallery tests keep passing unchanged.
