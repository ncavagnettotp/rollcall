# Proposal: add staff accounts

## Why

Every change Rollcall records must say which staff member made it, so nobody may use Rollcall
without signing in. Customers and tire sets (`add-customers-and-tire-inventory`, next) need a
signed-in staff account for their history. The sign-in and admin settings pages were designed
and approved in `add-ui-components`; this change makes them work. It is third in the build order
in `plan-rollcall-rewrite/design.md`.

## What Changes

- **First admin.** On a fresh install with no accounts, every address leads to a setup form.
  The account made there is the first admin. Once one account exists, the setup form is gone for
  good.
- **Sign in and sign out** with a username and password. A wrong username and a wrong password
  get the same message. Repeated failed tries for one username are slowed down.
- **Sessions.** Signing in starts a session in that browser. It has no time limit: it ends only at
  sign-out, or as soon as an admin turns the account off or replaces its password.
- **Every page needs a signed-in staff account.** The only exceptions are the sign-in and setup
  pages, the health check, static files and the light/dark switch. Admin settings are for admins
  only. The header shows who is signed in, with a Sign out button.
- **Temporary passwords.** Rollcall makes up a temporary password when an admin creates an
  account or resets a password. It is shown to the admin once. At the first sign-in with it, the
  person must choose their own password before doing anything else.
- **Admin settings:**
  - the staff account list
  - new staff account
  - reset password
  - make admin / make staff
  - turn off / turn on
  - the shop's "in too long" setting (default 6 months), which search and the dashboard use later
- **Protection.** There is always at least one active admin. An admin can't make their own
  account staff or turn it off.
- **History.** Every account change and setting change is recorded with the staff member who made
  it and when. The records can't be edited or deleted.
- **Two admins at once.** Each admin action is checked against the account as the admin last saw
  it. A change made by someone else in the meantime is never silently overwritten.

## Capabilities

### New Capabilities

- `accounts`: staff accounts and access:
  - first-admin setup
  - sign-in, sign-out and sessions
  - passwords and temporary passwords
  - which pages need sign-in or admin
  - account management
  - the admin-only shop setting
  - the history of account and setting changes

### Modified Capabilities

- `platform`: the shared page frame shows the signed-in staff member with a Sign out button. It
  links to Admin settings only for admins. A fresh start now opens the setup or sign-in page
  instead of the start page.

## Out of scope

- **Changing your own password whenever you like.** It isn't on the approved pages. A person who
  wants a new password asks an admin to reset it.
- **Email, password-reset links and "remember me".** Rollcall sends no email.
- **Showing history on a page.** Account and setting changes are recorded now. Where history is
  shown is decided by `add-customers-and-tire-inventory` (audit history). No page is added.
- **Deleting accounts.** Accounts are turned off, never deleted, so history keeps its names.
- **HTTPS.** That's `add-operations`. Until then the session cookie travels over plain HTTP on the
  shop network. The cookie is marked secure automatically once Rollcall is served over HTTPS.
- **Customers, tire sets, search and dashboard numbers.** The "in too long" setting is stored and
  edited here, but nothing reads it until those changes.
- **The mockup gallery.** It stays as it is: off unless `MOCKUPS=on`, sample data only, no sign-in.

## Impact

- **New code:**
  - `rollcall/accounts/`: passwords, sessions, access checks, sign-in, setup and admin routes
  - the first migration, `rollcall/migrations/0001_accounts.sql`
  - a vendored word list for temporary passwords
- **Changed code:**
  - `rollcall/main.py`: the access-check middleware and the new routers
  - `rollcall/web.py`:
    - the signed-in staff member and the admin-only navigation link in every page
    - the small form reader moved here from `pages/theme.py`
  - `components/button.html` and `views/shared.py`: action buttons can carry hidden fields, such
    as the version the admin saw
- **New dependency:** `argon2-cffi`, for password hashing.
- **Tests:**
  - a signed-in client fixture for page tests
  - the existing frame and page tests updated to sign in first
