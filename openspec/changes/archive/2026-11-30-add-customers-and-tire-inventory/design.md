# Design: add customers and tire inventory

## Context

What earlier changes give this one:

- **`add-platform-foundation`:** plain SQL through a psycopg 3 pool, with `db.transaction()` for
  multi-row writes; numbered SQL migrations; the frame; the error pages (404 "Page not found").
- **`add-accounts`:**
  - every route except a few open ones needs a signed-in staff member, found on
    `request.state.staff` (`account_id`, `name`, `session_token`)
  - POSTs are checked for a same-host `Origin`
  - `web.read_form` reads small forms
  - `accounts.store.set_flash` / `take_flash` carry a one-time message across a redirect
  - `shop_settings.too_long_months` holds the "in too long" setting
  - `admin_history` is append-only, enforced by a trigger
- **`add-ui-components`:** the approved templates and their view objects. This change fills the
  same objects from the database; the gallery's sample modules stay as they are, apart from the
  edit states noted in decision 9.
  - `pages/customer.html` (`views/customer.py` `CustomerPage`)
  - `pages/tire_set.html` (`views/tire_set.py` `TireSetPage`)
  - `pages/search.html` (`views/search.py` `SearchPage`)
  - the components `set_list.html`, `history.html`, `badge.html`, `choice.html`

Their gallery states fix every message, button and layout. Requirements are in
`specs/customers`, `specs/tire-inventory` and `specs/audit-history`. Product decisions come from
the plan's `design.md` Decisions table (Q1–Q10), so they are not repeated here.

## Goals / Non-Goals

**Goals:**
- **Correct with many people at once.** Each write is one transaction with the locks named in
  decision 5. The database itself refuses a second open stay for a set.
- **Pages from the approved templates,** with the same view objects as the gallery.
- **Fast enough without tuning.** One shop has a few thousand customers at most. Search
  answers within half a second at 5,000 customers and 10,000 sets on the dev machine (task 6.3).

**Non-Goals:**
- Full-text search, fuzzy matching or spelling tolerance. The PDF's "similar name" suggestions
  belong to `add-pdf-prefill`, which may add trigram matching then.
- A history table shared with `admin_history` (decision 3).
- Moving a set to another customer, and merging customers.

## Decisions

### 1. Layout

```
rollcall/inventory/
  __init__.py
  rules.py        parse and check typed values: names, phones, email, sizes, VIN, dates,
                  lengths; returns cleaned values or {field: message}
  store.py        all SQL for customers, sets, stays and history
  history.py      history rows -> the fixed wording (audit-history spec)
  customers.py    /customers routes
  tire_sets.py    /customers/{id}/sets and /sets routes
  search.py       /search route and its query
rollcall/migrations/0002_inventory.sql
```

The code is split by feature, as in `accounts`. `rules.py` has no database or web code, so the
size and phone rules are tested on their own. Routes build `views.*` objects; templates stay as
approved, except for the hidden inputs in decision 8.

### 2. Tables (`0002_inventory.sql`)

- **`customers`:**
  - `id` (bigint identity)
  - `first_name`, `last_name`
  - `phones` (text[], at least one, each in the shown form), `phone_digits` (text, the digits of
    every phone, space-separated, written by `store` on each save for search)
  - `email`, `notes` (null when empty)
  - `archived_at` (timestamptz, null)
  - `version` (int, starts at 1)
  - `created_at`, `created_by`, `changed_at`, `changed_by` (references `staff_accounts`)
- **`tire_sets`:**
  - `id`, `customer_id`
  - `front_size`, `rear_size` (null), `size_digits` (written by `store`, as for phones)
  - `brand_model`, `on_wheels` (boolean, not null), `wheel_description`
  - `season` (null or one of `summer`, `winter`, `all_season`)
  - `lug_nuts`, `center_caps`, `centering_rings`, `tpms_sensors` (each `unknown`, `yes` or
    `no`, default `unknown`)
  - `vehicle`, `vin`, `plate`, `notes`
  - `archived_at`, `version`, `created_*`, `changed_*`
  - indexed on `customer_id`
- **`stays`:**
  - `id`, `tire_set_id`
  - `checked_in_on` (date), `ro_number`, `location`
  - `checked_out_on` (date, null while in the shop), with a check that it is not before
    `checked_in_on`
  - `checked_in_at`, `checked_in_by`, `checked_out_at`, `checked_out_by`
  - **a unique partial index on `tire_set_id` where `checked_out_on is null`**, so two open stays
    for one set are impossible, whatever the code does
  - a later migration in `add-pdf-prefill` adds the stay's PDF
- **`inventory_history`:**
  - `id`, `at` (`now()`), `by_account_id`
  - `customer_id` (not null), `tire_set_id` (null for customer-only changes)
  - `action` (text, checked against the fixed list in decision 6)
  - `detail` (jsonb, e.g. `{"field": "phones", "from": [...], "to": [...]}` or
    `{"location": "Rack B3", "ro_number": "48213"}`)
  - indexed on `(customer_id, at desc)`
  - the same append-only trigger as `admin_history`: `UPDATE`, `DELETE` and `TRUNCATE` raise

A set's **status** is not stored: it is archived when `archived_at` is set, in the shop when it
has an open stay, otherwise out. This leaves nothing that can disagree with the stays.

"**In too long**": in the shop, and the open stay's `checked_in_on` is before
`shop_today - too_long_months months`. This is computed in SQL with the setting read in the same
query, so a setting change applies at once. **Shop today** is `(now() at time zone
<SHOP_TIMEZONE>)::date`, from the database, as for every other time.

**Alternatives considered:**
- **A `customer_phones` table:** a few phones per customer don't need one. The array keeps a
  customer one row, so one version and one lock cover it.
- **Generated columns for the digits:** `array_to_string` isn't immutable, so PostgreSQL won't
  index or generate from it. A column written in `store` is simpler.

### 3. History table separate from `admin_history`

The two record different things (accounts and settings, versus customers and sets) with
different keys, and nothing shows them together. Merging them would mean nullable keys on both
sides and a migration of `admin_history` for no visible gain. Both share the append-only trigger
function, which moves into `0002` as a named function used by both tables.

**History stores the account id, not a copy of the name.** Account names never change (the
accounts spec has no rename), and accounts are never deleted, so a join always gives the name
the change was made under. A rename feature later would have to copy names into history first.

### 4. Tire sizes and phones

`rules.parse_size(text) -> str | None`:

- Remove spaces, `/`, `-`; uppercase.
- Metric: an optional `P` or `LT`, then 3 digits, 2 digits, an optional `Z`, an optional `R`,
  then 2 digits. Shown as `[P|LT]225/60R17` (`ZR` kept as `ZR`).
- Flotation: 2 digits, `X`, 1–2 digits with an optional `.` and 1–2 decimals, `R`, 2 digits.
  Digits only: 8 digits read as 2 + 4 (`1250` → `12.50`) + 2. Shown as `35x12.50R20`.
- Anything else → `None`, which gives the field error.

`size_digits` is the digits of both sizes joined by a space (`2256017`, `35125020`). Phones keep
only their digits; 11 digits starting with 1 drop the 1; anything other than 10 digits is an
error. Phones are shown as `(555) 014-2271`.

### 5. Concurrency

Every write is one `db.transaction()`. Locks are always taken **customer row first, then set
row**, with `SELECT … FOR UPDATE`, so two writes on the same customer never deadlock.

| Action | Locks | Checked against | Refusal |
|---|---|---|---|
| Edit customer | customer | posted `version` = `version` | 409, the Save conflict card (who: `changed_by`, when: `changed_at`) |
| Archive customer | customer, then all their sets | not archived; no open stay | "Already archived by…" / "Check out every tire set…" |
| Restore customer | customer | archived | "Already restored by…" |
| Add set | customer | not archived | "<name> is archived. Restore the customer first." |
| Edit set | customer, set | posted `version`; set not archived | 409, Save conflict card |
| Check in | customer, set | no open stay; neither archived | "Already checked in by…" |
| Check out | customer, set | an open stay | "Already checked out by…" |
| Archive / restore set | customer, set | out / archived; customer not archived for restore | "Already archived by…", "Check the set out before archiving it." |

- **Who and when** in "Already … by <name> at <time>" come from the last matching
  `inventory_history` row for that set.
- **Every successful action raises the record's `version`** by one, and sets `changed_at` and
  `changed_by`. Check-in, check-out, archive and restore raise the set's version, so an edit form
  opened before them is refused with the conflict card (spec: "Checked out while being edited").
  That is needed because the edit form carries the current stay's fields.
- **Lock queries read only the locked table** (found at task 2.4). A row locked after waiting
  is re-read as the other transaction left it, but a join is re-checked against the joined row
  found before the wait. Joining `staff_accounts` on `changed_by` then dropped the customer when
  someone else had just saved it, and the save answered 404. Names are looked up with a
  subquery in the select list instead, with every column qualified: `staff_accounts` has a
  `changed_by` of its own, which an unqualified name inside the subquery silently reads (found
  at task 3.3, where it showed "changed by None").
- **The stay index** is the last line of defence: a unique violation on it is turned into the
  "Already checked in" refusal too.
- **No lock for duplicates.** Two people adding the same customer at the same moment both
  succeed (spec). The warning is advice, not a rule, so a lock would only slow adding.

**Alternative considered:** checking check-in and check-out against the version too. A Check out
button on a search page opened an hour ago would then be refused after any edit to the set, even
one that changed only the notes. Checking the state is what the person cares about: "is it still
in the shop?".

### 6. History wording (`history.py`)

| `action` | Detail | Shown as |
|---|---|---|
| `customer_added` | – | Added the customer |
| `customer_changed` | field, from, to | Changed the <label> to <to> (notes: "Changed the notes") |
| `customer_archived` / `customer_restored` | – | Archived the customer / Restored the customer |
| `set_added` | – | Added the tire set |
| `set_changed` | field, from, to | Changed the <label> to <to> (notes as above) |
| `checked_in` | date, RO, location | Checked in at <location>, RO <ro> |
| `checked_out` | date | Checked out |
| `set_archived` / `set_restored` | – | Archived the set / Restored the set |

- **Labels:** phone (or phones when there is more than one), first name, last name, email, size,
  rear size, brand and model, season, how it is stored, wheel description, lug nuts, center caps,
  centering rings, TPMS sensors, vehicle, VIN, plate, check-in date, RO number, storage location.
- **An emptied field** reads "Removed the <label>".
- **The set's link** uses its name as it is now, not as it was. The link is for finding the set.
- **One history row per changed field,** all with the same `at`.

The customer view shows every line, with no paging. A customer gains about four lines a year
per set, so even 20 years stays one readable page.

### 7. Search

- **Reading the query:** `q` is trimmed and split on spaces; at most 10 words and 100 characters
  (the rest is ignored). `filter` is a `Filter` value, defaulting to All. `page` is 1 or more.
- **Matching (SQL, one query):** a set matches when, for every word, the word is found (`ILIKE
  '%word%'`, with `%` and `_` escaped) in the customer's name, `brand_model`, `vehicle`, `vin`,
  `plate`, the location of its open stay or the RO of any of its stays, or, when the word
  reads like a size or phone, its digits are found in `phone_digits` or `size_digits`.
  **Reads like a size or phone** (refined at task 5.1): at least 3 digits, and nothing else
  but their punctuation (`/ - . ( ) +`) and a size's letters (P or LT first, R, ZR or X
  inside). So `225/60`, `LT265/70R17` and `014-2271` are compared by digits, but `jf2` is
  not: "every phone or size with a 2 in it" would find nearly everyone. A query made only of
  such parts (`235 70 18`, `(555) 014 2271`) is read as one number. A customer matches
  when every word is found in their name or phones alone. Then every set allowed by the filter
  is listed. Otherwise the customer is listed with only their matching sets, and `more_sets`
  counts the rest allowed by the filter.
- **Filters** apply to sets and customers:

  | Filter | Customers | Sets listed |
  |---|---|---|
  | All | not archived | not archived |
  | In shop | not archived | open stay |
  | Out | not archived | no open stay, not archived |
  | Too long | not archived | open stay and in too long |
  | Archived | archived (all their sets) or with an archived set | archived, or any set of an archived customer |

  Under every filter except All, a customer with no listed set is not a result. Under All, a
  customer found by name with no sets is still a result, and so is an archived customer with
  no sets under Archived (task 5.2: otherwise such a customer could never be found again).
  Matching itself ignores archiving; the filter alone decides what is shown, so Archived uses
  the same matching as the others.
- **Pages out of range:** a page number below 1 or not a number shows page 1; one past the end
  shows the last page.
- **Order:** In shop and Too long sort customers by their earliest open-stay date, then sets the
  same way. The other filters sort by last name, first name, id, and sets by name.
- **Paging:** 20 customers per page. Every match is read and ordered, then one page is cut
  from it in Python, which also gives the "N customers, M sets" line; the filters' rules and
  orders stay in one place. Measured in 6.3 at 5,000 customers and 10,000 sets: about 0.3 s for
  a one-letter search matching almost everyone, under 0.15 s for the searches people make. If
  the shop grows far past that, move the page cut into SQL (`LIMIT`/`OFFSET`).
- **What matched:** "what matched" is worked out in Python for the sets shown: the first field,
  in the order size, brand and model, vehicle, VIN, plate, RO, location, that contains a word
  not found in the name or phones. It is shown as e.g. "size 225/60R17" or "VIN JF2…".
- **A customer with only archived sets:** found under All by name or phone, they show "No tire
  sets yet." like a customer with none; their archived sets are on their page and under
  Archived. The owner chose this wording over naming the archived sets (6.1).
- **Archived match:** when a non-Archived search finds nothing, one extra count under Archived
  decides whether to show the "Archived customers or sets do" link.
- **Indexes:** none beyond the keys; `ILIKE '%…%'` scans. Task 6.3 measures this at
  5,000 customers and 10,000 sets. If it is over half a second, add `pg_trgm` GIN indexes on the
  searched columns; no other code changes.

### 8. Forms and template changes

- **Form reading:** the tire set form has about 20 fields, and notes are up to 2,000 characters,
  so it uses `web.read_form(request, max_bytes=16384)`. The customer form uses 8192.
- **Version and hidden fields:** `CustomerForm` and `TireSetForm` gain `version: int | None =
  None` and `hidden: tuple[tuple[str, str], ...] = ()`. Both templates render them as hidden
  inputs, as `admin.html` does. The customer form's duplicate step posts `hidden=(("duplicates_seen",
  "1"),)`. If the duplicate card appeared and the person saves with that field, the customer is
  saved even if duplicates still match.
- **The Stored choice error:** `segmented` gains an optional `error`, shown under the choices
  with the same markup as field errors. This is needed for "Choose On wheels or Tires only."
- **Conflict:** a conflict re-renders the form with status 409 and `Conflict(changed_by,
  changed_at, reload_url=<edit address>)`. The form carries the **new** version, so saving again
  replaces the other person's values, as the card says.
- **Errors** re-render with status 422 and `web.values_need_fixing`.
- **After a successful action:** the answer is a 303 to the page it leads to, with its message
  in the session flash (`accounts.store.set_flash`), shown once by that page. Check out, archive
  and restore post a hidden `back` field (the page they were pressed on), checked by
  `web.safe_return`. Search results therefore come back to the same search and page.
- **Refusals** ("Already…", "archived", "check the set out first") are 303s to the record's page
  with an error flash, so the person sees the record as it now is.

### 9. Editing a set's current stay

While the set is in the shop, the edit form's `check_in` holds the open stay's date, RO and
location, using the "Check in" card the new-set form already has. The save updates the open
stay in the same transaction, with history lines per changed field. A check-in date edit follows
the same rules as checking in. `tire_set_samples.edit` and `save_conflict` pass the current stay
the same way, so the gallery shows what the real form does. The owner re-checks that state at
sign-off.

### 10. Routes

| Method and path | Does |
|---|---|
| GET `/search` | `q`, `filter`, `page` |
| GET `/customers/new`, POST `/customers` | new customer (with the duplicate step) |
| GET `/customers/{id}` | customer view |
| GET `/customers/{id}/edit`, POST `/customers/{id}` | edit customer |
| POST `/customers/{id}/archive`, `/restore` | archive, restore |
| GET `/customers/{id}/sets/new`, POST `/customers/{id}/sets` | new set, checked in |
| GET `/sets/{id}` | tire set page |
| GET `/sets/{id}/edit`, POST `/sets/{id}` | edit set (and current stay) |
| GET `/sets/{id}/check-in`, POST `/sets/{id}/check-in` | check in |
| POST `/sets/{id}/check-out`, `/archive`, `/restore` | check out, archive, restore |

- **Ids** are plain integers. A non-number or a missing id gives 404.
- **New sets:** "Add tire set" links to `/customers/{id}/sets/new`.
- **Navigation:** `NavItem("Search", "/search")` is added after Home. `add-dashboard` replaces
  Home with Dashboard later.

### 11. Tests

- **Fixtures in `tests/conftest.py`:** `make_customer(**values)` and `make_set(customer,
  **values, checked_in_on=…)` insert through `store`, using a fixture staff account. `stay_rows`
  and `history_rows` read the tables back.
- **Moving time:** tests move time by inserting stays with old dates or editing rows, never by
  mocking the clock (as in `add-accounts`).
- **Concurrency tests:** two threads, a `threading.Barrier` and separate browsers, as in
  `tests/test_admin_roles.py`. Each runs 20 rounds where a lock is what makes it pass.
- **The gallery tests** (`tests/test_mockups.py`) keep passing, and a test renders every real page
  type and checks it against the same rules (labels, no dead links).

## Risks / Trade-offs

- **`ILIKE` scans get slow as data grows** → measured in task 6.3 at about 3× the shop's
  expected size. The fix is indexes only (decision 7).
- **A Check out pressed on an old page still works** if the set is still in the shop, even if
  its details were edited meanwhile. This is intended: the person sees the result and the
  message names the set.
- **Duplicate customers are possible** (two at the same moment, or "Save as a new customer") →
  the duplicate card catches most. Merging is out of scope; an extra customer can be archived.
- **Phones outside North America** don't fit the 10-digit rule → the shop's customers are
  local. A foreign number goes in the notes. If this comes up, relax `rules.parse_phone`.
- **Check-out is always today.** A check-out forgotten yesterday is recorded today. Backdating
  is out of scope; the notes can say what happened.
- **History links use the set's current name** → after an edit, older lines show the new name.
  The history line itself still says what changed.

## Migration Plan

`0002_inventory.sql` adds the four tables and moves the append-only trigger into a shared
function. `admin_history`'s trigger is redefined to use it in the same migration, and a test
proves it still refuses changes. There is no data to move. To roll back during development, run
`docker compose down -v`; migrations only move forward.
