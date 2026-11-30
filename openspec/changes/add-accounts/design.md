# Design: add staff accounts

## Context

`add-platform-foundation` gave a FastAPI app with plain SQL through a psycopg 3 pool, numbered SQL
migrations (none yet), security headers and a frame that already has a `signed_in` slot with a
Sign out form. `add-ui-components` gave the approved templates and their view data:

- `pages/sign_in.html` (`views/sign_in.py`)
- `pages/admin.html` (`views/admin.py`)
- `components/account_list.html`

Their gallery states, in `mockups/sign_in_samples.py` and `admin_samples.py`, fix every message
and button. This change fills those same view objects from the database. Templates change only
where noted below.

The plan's `design.md` leaves password hashing (argon2 recommended) and session storage to the
builder; both are decided here. Requirements are in `specs/accounts/spec.md`.

## Goals / Non-Goals

**Goals:**
- **Default deny.** A route added later is protected without anyone remembering to protect it.
- **Correct with many people at once.** Every account action and the setting save run in one
  transaction, with the locks named below.
- **No template rework.** The real pages render the same templates with the same view objects as
  the gallery.

**Non-Goals:**
- A general history table for every record. Customers and tire sets come in
  `add-customers-and-tire-inventory`, which may fold this change's history table into its own.
- Roles beyond staff and admin, and per-page permissions.

## Decisions

### 1. Layout

```
rollcall/accounts/
  __init__.py
  passwords.py     hash, verify, needs-rehash, check rules, make temporary passwords
  eff-short-wordlist-2.0.txt
                   EFF short word list 2.0 (1,296 words, CC BY 3.0) exactly as published,
                   recorded in static/vendor/VENDORED.txt; not served
  store.py         all account, session, failure, setting and history SQL
  sessions.py      cookie, session lookup, the access middleware
  sign_in.py       /sign-in, /sign-out, /setup, /password routes
  admin.py         /admin routes
rollcall/migrations/0001_accounts.sql
```

The split is by feature, as the platform design says. Routes build `views.sign_in.SignInPage` and
`views.admin.AdminPage`; the gallery's sample modules stay as they are.

### 2. Tables (`0001_accounts.sql`)

- **`staff_accounts`:**
  - `id` (bigint identity)
  - `name`
  - `username` (unique, stored lowercase, with a check on the allowed characters)
  - `password_hash`
  - `is_admin`, `active`, `must_change_password`
  - `version` (int, starts at 1)
  - `created_at`, `changed_at`, `changed_by` (references `staff_accounts`)
  - `last_signed_in_at`
- **`sessions`:**
  - `token_hash` (bytea primary key)
  - `account_id`
  - `created_at`
  - `flash` (jsonb, null)
  - `ended_reason` (null, `turned-off` or `password-reset`)
- **`sign_in_failures`:**
  - `username`, `at`
  - indexed on `(username, at)`
- **`shop_settings`:**
  - one row, with a check that `id = 1`
  - `too_long_months` (int, check 1–36, default 6)
  - `version`, `changed_at`, `changed_by`
  - the migration inserts the row
- **`admin_history`:**
  - `id`, `at`
  - `by_account_id`
  - `account_id` (null for setting changes)
  - `action` (text, checked against a fixed list)
  - `detail` (jsonb, e.g. `{"from": 6, "to": 8}`)
  - a trigger raises an error on `UPDATE`, `DELETE` and `TRUNCATE`

Times are `timestamptz` and come from the database (`now()`), so tests move time by editing rows,
not by mocking clocks.

**Alternative considered:** one history table for everything now. That was rejected because its
shape depends on the customer and tire set history, which isn't specified yet.

### 3. Passwords: argon2id via `argon2-cffi`

Passwords use `argon2.PasswordHasher()` with the library's defaults (argon2id, about 50 ms and
64 MiB per hash). On a good sign-in, `check_needs_rehash` upgrades old hashes. An unknown username
is still verified against a fixed dummy hash, so it takes as long as a wrong password.

**Alternatives considered:**
- **bcrypt:** it caps the password at 72 bytes, which conflicts with the 200-character rule.
- **hashlib scrypt:** no new dependency, but salting, parameters and encoding would be ours to get
  right.

The hash runs in FastAPI's thread pool (the handlers are sync), so it never blocks the event loop.

### 4. Temporary passwords

A temporary password is three words drawn with `secrets.choice` from the vendored list (only
its letters-only words: 1,295, since `yo-yo` is left out), plus two digits, joined by dashes, like `cobalt-river-lamp-58`. That is about 37 bits; it is enough because:

- it works only until the first sign-in
- tries are slowed (decision 8)
- Rollcall is on the shop network only

The format matches the approved mockup and is easy to read out loud. It is always at least
12 characters: the shortest list word has 3 letters, so 3×3 + 2 + 3 dashes = 14.

### 5. Sessions: server-side rows, random token in a cookie

On sign-in, Rollcall makes 32 random bytes (`secrets.token_urlsafe`):

- **The cookie `rollcall_session`** holds the token. It is HttpOnly, SameSite=Lax and Path=/. It
  is Secure when the request came over HTTPS, which `add-operations` will make the case.
  It has a `Max-Age` of 400 days, the longest browsers keep a cookie, so it survives closing the
  browser. Each signed-in page response sends it again with a fresh 400 days, with no database
  write, so a browser in use never reaches the limit.
- **The database** stores only the token's SHA-256, so a database copy can't be used to sign in.

The access middleware handles every request:
- It looks the session up. Sessions have no time limit, so the request needs no write.

These actions end all of an account's sessions in the same transaction:
- **turning the account off**, which sets `ended_reason = 'turned-off'`
- **resetting its password**, which sets `ended_reason = 'password-reset'`
- **choosing a new password**, which deletes every session except the current one

An ended row is kept until its browser next asks for a page. The middleware then deletes the row,
clears the cookie and shows the matching message.

Signing in from a browser that still holds a session ends that old session first. A temporary
password leads straight to `/password`, whatever page was asked for.

Old failure rows (over a day) are deleted on each successful sign-in. Ended session rows whose browser never
comes back are deleted on sign-in once they are 400 days old, since that browser has dropped the
cookie by then.

**Alternative considered:** Starlette's signed-cookie sessions. They can't be ended from the
server, which "turned off while signed in" requires, and they need `itsdangerous`.

`SECRET_KEY` stays required but isn't used by sessions, because random tokens need no signing. It
remains reserved for later signed values.

**No time limit** (owner, 2026-11-30). A shop PC stays signed in until someone presses Sign out.
The only other ways a browser loses its sign-in: an admin turns the account off or replaces its
password, the browser's site data is cleared, or the browser goes 400 days without opening
Rollcall.

### 6. Access: one pure-ASGI middleware, default deny

`sessions.RequireStaff` is added inside `CatchErrors`, so a failure in it still gets the error
page and the security headers. For each HTTP request:

1. **Paths that are always open:**
   - `/sign-in`, `/setup`, `/health`, `/theme`
   - `/static/…`
   - `/mockups…` (registered only when on)
2. **Other POSTs** must have an `Origin` header (or, failing that, `Referer`) matching the
   request's own host. Otherwise the answer is 403. Together with SameSite=Lax, this replaces CSRF
   tokens: the forms stay plain, and it covers htmx too. The rule also applies to `/sign-in` and
   `/setup` posts.
3. **No account exists yet:** redirect to `/setup`.
4. **No valid session:** redirect to `/sign-in?next=<path>`. Ended sessions add
   `&reason=turned-off|password-reset`, which picks a fixed message. An htmx request gets
   a 200 with `HX-Redirect` instead, so the whole window moves. A POST from a session that just
   ended does nothing before the redirect. That covers "turned off while signed in".
5. **`must_change_password`:** everything except `/password` and `/sign-out` redirects to
   `/password`.
6. **The staff member goes on `request.state.staff`.** Signed-in responses get
   `Cache-Control: no-store`.

Every admin route is on one router, `accounts.admin.router`, whose `require_admin` dependency
raises 403, so a single route can't be left without it. A test walks the app's routes and checks
that everything under `/admin` refuses staff. `web.FRIENDLY` gets
403 "For admins only".

**Alternative considered:** a FastAPI dependency on each router. It was rejected because a
forgotten dependency fails open.

The database lookups in the middleware go through `run_in_threadpool`, since the pool is sync.

### 7. Frame and navigation

- `web.render` puts `signed_in` (`views.frame.SignedInStaff`, with sign-out URL `/sign-out`) into
  every context from `request.state.staff`.
- `NavItem` gains `admins_only: bool = False`. `base.html` skips such items unless
  `signed_in.is_admin`.
- `main.py` registers `NavItem("Admin settings", "/admin", admins_only=True)` (the label the
  platform spec and the approved mockup use) together with the `/admin`
  page (task 6.1), so the navigation never links to a page that isn't there yet.
- The gallery keeps passing its own `signed_in` and `nav_items`, which override these.

### 8. Slowing failed sign-ins

Each failed sign-in inserts a `sign_in_failures` row keyed by the lowercase username as typed,
whether or not the username exists. Before checking a password, Rollcall counts that username's
rows from the last 15 minutes: 10 or more means refuse. A good sign-in deletes the username's rows.
A refused try is not counted, so more tries during the wait don't make it longer: it ends as soon
as fewer than 10 of the failures are under 15 minutes old (15 minutes after the first of ten
quick tries). The right password on a turned-off account is not a failure.

**Alternatives considered:**
- **Locking the account:** a coworker could keep someone else locked out.
- **Limiting by IP address:** every PC on the shop network may share one address through the
  proxy later.

### 9. Concurrency

Every write is one `db.transaction()`. The locks:

- **First-admin setup:** `pg_advisory_xact_lock(<setup key>)`, then `SELECT count(*)`. A second
  setup finds one account and gets the "just set up by someone else" result: the sign-in page,
  shown in place with status 409, because a redirect would lose the message. The password is
  hashed before the lock, so the lock is held only for the inserts. Setup signs the first admin
  in, so the same transaction sets their `last_signed_in_at`: Admin settings shows their sign-in
  time, not "Never signed in" (owner's call at sign-off).
- **Account actions** (reset, make admin, make staff, turn off, turn on): `SELECT … FOR UPDATE`
  on the target row, and the version posted from the page must match `version`. A mismatch
  answers with the "changed by <name> at <time>" message, using `changed_by` and `changed_at`.
  On success, `version` goes up by one.
- **Last-admin check:** every account action locks the acting admin's row and the account's row
  (see "Locking order"). Under that lock the acting admin must still be an active admin, and
  nobody may act on their own account, so the account acted on is never the only admin. Two
  admins removing each other therefore run one after the other, and the second is refused for no
  longer being an admin. (Planned first as locking every active admin row before the target;
  built this way at task 6.3, because mixing that order with the two-row lock of the other
  actions could deadlock, and the two rows are enough. A test runs the mutual removal 20 times
  and fails if the lock is taken out.)
- **The acting admin's own row** is re-read inside the transaction. If they were turned off or
  made staff a moment ago, the action is refused, and the middleware signs them out on the next
  request.
- **New account:** the unique index on `username` decides. A unique violation becomes the
  "already taken" error on the form. The form also checks before saving, so a blank name and a
  taken username are shown together. The suggestion is the username plus the new person's last
  initial (with no name typed, the owner's), as in the mockup's `dana.w`, or else the username
  plus the first free number.
- **Locking order:** an account action locks the acting admin's row and the account's row in
  one `SELECT … ORDER BY id FOR UPDATE`, so two admins acting on each other's accounts wait in
  turn instead of deadlocking.
- **Refused account actions** (only possible from a hand-made request, since those rows have no
  such button) change nothing, add no history and leave a message:
  - your own account: "You can't change your own account here; another admin can.", or, for
    make staff and turn off when you are the only admin, the "The only admin…" note
  - a turned-off account (reset, make admin, make staff): "<name>'s account is turned off. Turn
    it on first."
  - nothing to do: "<name> is already an admin." / "… is already staff." / "<name>'s account is
    already on." / "… is already turned off."
  The four role and on/off actions show no message when they succeed: the row itself shows the
  change, as in the approved mockups.
- **The "in too long" setting:** `SELECT … FOR UPDATE` on row 1 and a version compare. A
  mismatch re-renders with `SettingsForm.conflict`.
  The form carries the setting's `version` as a hidden field. The conflict page answers 409,
  keeps the value typed and carries the newer version, so pressing Save again replaces theirs,
  as the card says; "load their version" is a link to `/admin`. A mistake answers 422 with "The
  setting was not saved." above the form, as in the mockup. Saving the value already stored
  changes nothing and adds no history row.
- **Choosing a new password:** the form carries the account `version`. A mismatch means it
  was changed in another browser, so this session is ended (scenario "same account in two
  browsers"). The row is locked with `FOR UPDATE`, and it is also refused if
  `must_change_password` is already off. The refused browser goes to `/sign-in` with its cookie
  cleared. `/password` sends an account without a temporary password to `/`, since changing
  one's own password otherwise is out of scope.

### 10. Forms and messages

- **Form reading:** `theme.read_form` moves to `web.read_form(request, max_bytes=4096)`.
  Sign-in, setup, password and admin forms have at most five short fields, so the
  `python-multipart` dependency is still not needed.
- **Form errors** re-render the page with status 422.
- **After an admin action,** the answer is a 303 back to `/admin`. Its message is stored in
  `sessions.flash` and shown once. That is how a temporary password reaches only the admin who
  made it, once, and never goes into an address, cookie or log.
- **The admin buttons** post the account `version` as a hidden field. `views.shared.Action`
  gains `fields: tuple[tuple[str, str], ...] = ()`, and `action_button` renders them as hidden
  inputs. The gallery needs no change, because empty is the default.

### 11. Routes

| Method and path | Who | Does |
|---|---|---|
| GET/POST `/setup` | anyone, only while no account exists | first admin |
| GET/POST `/sign-in` | anyone | sign in; `next` limited by `theme.safe_return` (moved to `web`) |
| POST `/sign-out` | signed in | end this session; go to `/sign-in?reason=signed-out` |
| GET/POST `/password` | signed in with a temporary password | choose own password |
| GET `/admin` | admin | list, setting; `?new` shows the new account form |
| POST `/admin/accounts` | admin | create |
| POST `/admin/accounts/{id}/reset-password`, `/make-admin`, `/make-staff`, `/turn-off`, `/turn-on` | admin | the account actions |
| POST `/admin/settings` | admin | the "in too long" setting |

### 12. Tests

- **Fixtures:** `tests/conftest.py` gains:
  - `make_account(name, username, *, admin=False, password=…)`, which inserts through `store`
  - `signed_in_client(account)`, which starts the session with `store.start_session`, the same
    function signing in uses, and puts its token in a new browser's cookie. The cookie is real;
    the fixture doesn't depend on the sign-in page, which comes later (task 4.1)
  - `new_browser()`, another browser on the same running app, with its own cookies
- **Origin header:** test clients send `Origin: http://testserver` by default. One test leaves it
  out to prove the 403.
- **Existing tests:** frame and page tests that opened `/` without an account now make one and
  sign in.
- **Concurrency tests:** two threads with their own connections and a `threading.Barrier`, as in
  `tests/test_migrate.py`.

## Risks / Trade-offs

- **Session cookie over plain HTTP** until `add-operations` adds HTTPS → anyone on the shop
  network with a packet sniffer could copy it. It is accepted for the build period, because staff
  start only after `add-operations` (plan decision "Go-live"). The cookie is marked Secure
  automatically under HTTPS.
- **A forgotten sign-out on a shared PC** records the next person's work under the wrong name →
  the header always shows who is signed in, and Sign out is one click. With no time limit,
  a PC signed in as one person stays that way until someone signs out; the owner chose
  convenience at the counter. An admin can end every session of an account by resetting its
  password.
- **The only admin forgets their password** → nobody can reset it in the app. Mitigation: the
  install guide in `add-operations` gives a one-line command run on the host that resets an
  admin's password. Until then, the developer can do it.
- **Argon2 memory:** about 64 MiB per sign-in, and with 2 workers and a burst of sign-ins this
  stays far below the host's memory. The parameters can be lowered if the host is small.
- **The access middleware queries the database on every request** → one indexed lookup by primary
  key, with no write.

## Migration Plan

`0001_accounts.sql` is the first migration. There is no data to move: v1 data is not migrated,
and the rewrite has no accounts yet. To roll back during development, run
`docker compose down -v`; migrations only move forward.
