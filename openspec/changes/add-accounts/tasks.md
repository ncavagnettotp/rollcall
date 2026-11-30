# Tasks: add staff accounts

Spec: `specs/accounts/spec.md` and `specs/platform/spec.md`. Design: `design.md`. Each behavior is
test-first: write the test, see it fail, implement, see it pass. "Passes" means `scripts/test.sh`
is green (ruff check, ruff format check, pytest).

## 1. Storage and passwords

- [x] 1.1 Add `argon2-cffi` to `pyproject.toml` and run `uv lock`. Vendor the EFF short word
  list 2.0 as `rollcall/accounts/eff-short-wordlist-2.0.txt`, recording its source URL, licence (CC BY 3.0) and
  SHA-256 in `rollcall/static/vendor/VENDORED.txt` (design 1, 4).
  - Verify: `uv sync` succeeds, and a test checks the list's checksum and its 1,296 words.
- [x] 1.2 Write `tests/test_accounts_schema.py` against the migrated test database:
  - `0001_accounts.sql` makes the five tables in design 2
  - `shop_settings` has one row with 6 months, and a second row is refused
  - `too_long_months` 0 and 37 are refused
  - a username with a space or capitals is refused by the check
  - two usernames differing only in case are refused
  - `UPDATE`, `DELETE` and `TRUNCATE` on `admin_history` raise errors and leave the row
  - Verify: the tests fail. Then write the migration and verify they pass.
- [x] 1.3 Write `tests/test_passwords.py`:
  - hash then verify succeeds, and a wrong password fails
  - the hash is not the password and differs for two hashes of the same password
  - the dummy-hash verify for unknown usernames exists
  - the rule checks:
    - 11 characters gives "Use at least 12 characters; this one has 11."
    - 12 characters passes
    - 201 characters is refused
    - entries that don't match give "The two passwords are different."
  - temporary passwords match `^[a-z]+-[a-z]+-[a-z]+-\d\d$`, are at least 12 characters, and 1,000
    of them are all different
  - username and name rules from the spec, with their messages
  - Verify: the tests fail. Then implement `rollcall/accounts/passwords.py` and verify they pass.

## 2. Sessions, access and the frame

- [x] 2.1 Move `read_form` and `safe_return` from `pages/theme.py` to `web.py` (`max_bytes`
  parameter). Add `Action.fields`, rendered by `action_button` as hidden inputs. Add
  `NavItem.admins_only`, which `base.html` hides unless `signed_in.is_admin`. Add 403
  "For admins only" to `web.FRIENDLY`.
  - Verify: the existing `tests/test_theme.py` and `tests/test_mockups.py` pass unchanged.
  - Verify: new tests in `tests/test_components.py` show that an Action with fields renders hidden
    inputs and an `admins_only` item is hidden for staff.
- [x] 2.2 Add the fixtures `make_account` and `signed_in_client` (design 12) to
  `tests/conftest.py`. Write `tests/test_access.py`:
  - **No accounts:** `/` and `/admin` redirect to `/setup`.
  - **With an account and no cookie:**
    - `/` redirects to `/sign-in?next=/`
    - `/health`, `/static/app.css`, `/sign-in`, POST `/theme` and the gallery (MOCKUPS on) answer
      without sign-in
  - **htmx without a session:** 200 with `HX-Redirect`.
  - **POST without an `Origin` or with a foreign `Origin`:** 403, and nothing changes.
  - **A signed-in page:** has `Cache-Control: no-store`, and the header shows the name and Sign out.
  - **No time limit:** a session whose `created_at` is 400 days old still works. The cookie has
    `Max-Age` 400 days and is sent again on signed-in pages.
  - **Ended sessions:** a session with `ended_reason='turned-off'` that POSTs a form is redirected
    with that reason, the row is deleted and the cookie cleared.
  - **Temporary password:** a `must_change_password` account is sent to `/password` from `/` but
    can still sign out.
  - Verify: the tests fail. Then implement `rollcall/accounts/sessions.py` and `store.py` (the
    session parts), wire the middleware and `signed_in` into `main.py` and `web.render`, and
    verify they pass.
- [x] 2.3 Update the existing frame and page tests to sign in first:
  - `tests/test_frame.py`
  - `tests/test_errors.py`
  - `tests/test_smoke.py`
  - any other test that opens `/`

  Add the platform delta's scenarios to `tests/test_frame.py`:
  - the start page with the name and Sign out
  - no dead links for staff and for an admin
  - the Admin link for admins only: moved to 6.1, which adds the link with the page it opens
  - Verify: `scripts/test.sh` passes.

## 3. First admin

- [x] 3.1 Write `tests/test_setup.py`:
  - a fresh install shows the "Set up Rollcall" form
  - valid details make an admin, sign them in and lead to `/`
  - field errors re-render with status 422 and the mockup's messages, with the password fields empty
  - once an account exists, GET and POST `/setup` lead to `/sign-in` and make nothing
  - two threads posting setup at the same moment (barrier) make exactly one account; the loser
    gets the "just set up by someone else" sign-in page
  - `admin_history` has one "first admin" row by the new account
  - Verify: the tests fail. Then implement setup in `rollcall/accounts/sign_in.py` and `store.py`,
    and verify they pass.

## 4. Sign in and sign out

- [x] 4.1 Write `tests/test_sign_in.py`:
  - **A right sign-in:** sets the cookie, records `last_signed_in_at` and leads to `next` or `/`.
  - **Usernames:** `Marcus.O` signs in as `marcus.o`.
  - **`next` addresses:** `//example.com` and `https://example.com` lead to `/`.
  - **Wrong password and unknown username:** give the same message with status 422, keep the
    username and leave the password empty.
  - **A turned-off account:**
    - with the wrong password, gets the general message
    - with the right one, gets the turned-off message
  - **Throttling:**
    - 10 failures, then the right password, gives the "Too many tries" message
    - the same happens for an unknown username
    - failures older than 15 minutes don't count
    - a good sign-in clears the count
  - **The stored session:** the session table holds the SHA-256 of the cookie, not the cookie.
  - **Sign out:**
    - it ends only that browser's session (a second client stays signed in)
    - it shows "Signed out."
    - the old cookie no longer works
  - **Passwords never leak:** no response body or captured log line contains a password used in
    the tests.
  - Verify: the tests fail. Then implement sign-in, sign-out and the throttle, and verify they pass.

## 5. Choosing a new password

- [x] 5.1 Write `tests/test_password_change.py`:
  - **Signing in with a temporary password:** opens the form greeting the person by name.
  - **Saving a valid password:**
    - leads to `/`
    - the temporary password stops working and the new one works
    - `must_change_password` is cleared
    - one "chose their own password" history row is added
  - **The person's other sessions:** they end, and the current one stays.
  - **Errors:** re-render with status 422 and the mockup's messages.
  - **Two browsers:** after one browser saves, the other browser's submit is refused, signs it
    out and saves nothing.
  - Verify: the tests fail. Then implement `/password` and verify they pass.

## 6. Admin settings

- [x] 6.1 Register the admin-only `NavItem("Admin settings", "/admin", admins_only=True)` in `main.py`
  with the page, and add the platform scenario "Admin link for admins only" to
  `tests/test_frame.py` (an admin's navigation has `/admin`, a staff member's doesn't). Write
  `tests/test_admin_page.py`:
  - **Access:**
    - staff get 403 "For admins only" on GET `/admin` and on every admin POST
    - an admin gets 200
  - **The list:**
    - active accounts are listed admins first, then by name
    - turned-off accounts are listed under "Turned off"
    - each row shows the right pills and its last sign-in or "Never signed in"
  - **Buttons on each row:**
    - the admin's own row has no buttons and the "Your own account" note
    - with one admin, that row has the "only admin" note instead
    - other active rows have Reset password, Make admin or Make staff, and Turn off, each posting
      the row's version
    - turned-off rows have only Turn on
  - **The new account form:** `?new` shows it.
  - Verify: the tests fail. Then implement GET `/admin` in `rollcall/accounts/admin.py`, building
    `AdminPage` from the database, and verify they pass.
- [x] 6.2 Write `tests/test_admin_accounts.py` for creating and resetting:
  - **Creating an account:**
    - it shows "Account made for … Temporary password: …" once (gone on reload)
    - the shown password signs in and leads to `/password`
    - the account is listed with "Temporary password"
    - one history row is added
  - **The new account form:**
    - field errors re-render the form with status 422
    - a username taken in any case gives the mockup's message
    - two threads creating the same username make one account and one "already taken"
  - **Resetting a password:**
    - it shows the new temporary password once
    - the old password fails
    - the account's sessions get `ended_reason='password-reset'`
    - one history row is added
  - **A stale version:** it gives the "changed by <name> at <time>" message, with no new password
    and no history row.
  - **Two threads resetting the same account with the same version:** one password is made, and
    the other gets the stale message.
  - Verify: the tests fail. Then implement the routes and `store.py` parts, and verify they pass.
- [x] 6.3 Write `tests/test_admin_roles.py` for make admin, make staff, turn off and turn on:
  - **Each action:**
    - it changes the row and adds one history row
    - turn off sets `ended_reason='turned-off'` on that account's sessions
    - a turned-off account's next POST saves nothing and lands on sign-in with "Your account was
      turned off by an admin."
    - turn on keeps the same password
  - **A staff account made admin:** its next page has the Admin link.
  - **An admin made staff:** its next `/admin` is 403.
  - **Refused requests:**
    - making the only admin staff, or turning it off
    - an admin making their own account staff, or turning it off
    - each is refused with a message, with no history row
  - **Stale versions:** a stale version gives the "changed by" message (Inês turns Kofi off, then
    Marcus's old Make admin on Kofi).
  - **Two admins removing each other at once:** Marcus and Inês, the only admins, each make the
    other staff (or turn them off) in two threads at the same moment. Exactly one succeeds and one
    active admin remains. Run it 20 times in the test.
  - **Acting after losing admin:** an admin turned off or made staff a moment before their own
    action is refused.
  - Verify: the tests fail. Then implement and verify they pass.
- [x] 6.4 Write `tests/test_admin_settings.py` for the "in too long" setting:
  - saving 8 stores 8 and shows it
  - 6.5, 0, 37 and a blank re-render with "Enter whole months, from 1 to 36." and status 422,
    changing nothing
  - a stale version re-renders with the "Save conflict" card naming who saved and when, keeping
    the typed value; the reload link shows theirs
  - one history row records the change from 6 to 8
  - Verify: the tests fail. Then implement POST `/admin/settings` and verify they pass.

## 7. Running stack

- [x] 7.1 Rebuild and start the stack (`docker compose down -v && docker compose up -d --build
  --wait`). In a browser:
  - set up the first admin
  - make a staff account and an admin account
  - sign in as each in a separate browser profile
  - turn the staff account off while it is signed in, and confirm its next click lands on sign-in
    with the message
  - reset a password and confirm the old one fails
  - Run `tmp/check_console.py` against `/sign-in`, `/setup` (before setup), `/password`, `/` and
    `/admin` at 360 and 1280 px, light and dark.
  - Verify: everything behaves as in the spec, with 0 console errors and no sideways scroll.
- [x] 7.2 Concurrency check on the running stack: two signed-in admin sessions (curl with
  separate cookie jars and an `Origin` header) post Make staff on each other 20 times in parallel.
  - Verify: `SELECT count(*) FROM staff_accounts WHERE is_admin AND active` is never 0, and
    `docker compose logs app` has no errors.

## 8. What to try (shop owner, in a browser)

- [x] 8.1 Owner sign-off:
  1. Run `docker compose down -v` (this wipes the test data), then `docker compose up -d --build`.
  2. Open http://localhost:8080. You should see "Set up Rollcall". Make yourself the first admin.
     You land on the start page with your name and Sign out at the top, and an Admin settings link.
  3. Open Admin settings and press New staff account. Make one for a made-up person. Write down
     the temporary password shown, then reload: it is gone.
  4. In a private window, sign in as that person with the temporary password. You are asked to
     choose a new password. Try a short one first to see the message, then save a good one.
  5. Back in your window, press Make admin on them, then Make staff again. In their window, the
     Admin settings link appears and disappears on the next click.
  6. Press Turn off on them. In their window, click anything: they are signed out and told why.
     Try signing in as them: refused.
  7. Turn them back on, then press Reset password. Their old password no longer works; the new
     temporary one does.
  8. On your own account there are no buttons, and it says why.
  9. In the "In too long" card, try 0 to see the message, then save 8. Reload: it says 8.
  10. Press Sign out. Then press the browser's Back button: you are asked to sign in, not shown
      the page.
  11. Sign in with a wrong password: the message doesn't say whether the username exists.

## Workflow follow-up

- After owner sign-off: `openspec archive add-accounts`, then verify that
  `openspec/specs/accounts/spec.md` exists and that the platform spec has the updated frame and
  start requirements. Then tick 5.3 in `plan-rollcall-rewrite/tasks.md`.
