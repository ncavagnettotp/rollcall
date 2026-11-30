# accounts Specification

## Purpose
Who may use Rollcall and what they may do: staff accounts, the first admin, signing in and out,
passwords, account management by admins and the admin-only shop setting, with every account and
setting change recorded under the staff member who made it.

## Requirements

### Requirement: First admin on a fresh install
While no staff account exists, every page SHALL lead to a setup form asking for a name, a
username and a password typed twice. The account it makes SHALL be an admin, signed in at once.
Once any account exists, the setup form SHALL no longer be available, and no other way to create
an account without an admin SHALL exist.

#### Scenario: Fresh install
- **GIVEN** Rollcall has no staff accounts
- **WHEN** someone opens any page, such as `/`
- **THEN** they are taken to the "Set up Rollcall" form

#### Scenario: Setting up
- **GIVEN** the setup form is open on a fresh install
- **WHEN** Marcus enters "Marcus Oyelaran", username `marcus.o` and the same valid password twice
- **THEN** an admin account is made for him, he is signed in, and the start page opens
- **AND** setting up counts as his first sign-in: Admin settings shows his last sign-in time, not
  "Never signed in"

#### Scenario: Setup after the first account
- **GIVEN** at least one staff account exists
- **WHEN** anyone opens or posts to the setup address
- **THEN** they are taken to the sign-in page and no account is made

#### Scenario: Two people set up at the same moment
- **GIVEN** a fresh install with the setup form open in two browsers
- **WHEN** both submit valid details at the same moment
- **THEN** exactly one account is made, as admin, and the other browser is taken to the sign-in
  page with the message "Rollcall was just set up by someone else. Sign in, or ask them for an
  account."

#### Scenario: Recorded in history
- **WHEN** Marcus sets up Rollcall
- **THEN** history records that the account "Marcus Oyelaran" was made as the first admin, by
  Marcus Oyelaran, with the time

### Requirement: Usernames and names
A username SHALL be 2 to 40 characters of letters, digits, dots and dashes, starting with a letter
or digit, and unique ignoring case. It SHALL be stored in lowercase and cannot be changed later. A
name SHALL be 1 to 80 characters after trimming spaces. Each problem SHALL be shown beside its field.

#### Scenario: Username with a space
- **WHEN** a username `marcus o` is submitted
- **THEN** the form is shown again with "Use letters, digits, dots and dashes only, no spaces:
  e.g. marcus.o" beside the username, and nothing is saved

#### Scenario: Username already taken
- **GIVEN** an account with username `dana` exists for Dana Whitfield
- **WHEN** an account with username `Dana` is submitted
- **THEN** the form says "dana is already taken (Dana Whitfield). Try dana.w or a different
  name." and nothing is saved

#### Scenario: Signing in ignores case
- **GIVEN** an account with username `marcus.o`
- **WHEN** someone signs in as `Marcus.O` with the right password
- **THEN** they are signed in

### Requirement: Password rules
A password chosen by a person SHALL have at least 12 and at most 200 characters, with no other
rules, and SHALL be typed twice. Passwords SHALL be stored only as a slow, salted one-way hash.
No page, message, log line or address SHALL ever contain a password, except the temporary one
shown once to the admin who made it.

#### Scenario: Too short
- **WHEN** an 8-character password is submitted as a new password
- **THEN** the form says "Use at least 12 characters; this one has 8." and nothing is saved

#### Scenario: The two entries differ
- **WHEN** the password and the password typed again are different
- **THEN** the form says "The two passwords are different." and nothing is saved

#### Scenario: Never sent back
- **WHEN** a form with a password field is shown again because of an error
- **THEN** the password fields are empty and the page does not contain the typed password

#### Scenario: Not readable in the database
- **WHEN** the stored account rows are read directly from the database
- **THEN** no password appears in them as typed

### Requirement: Sign in
Staff SHALL sign in with username and password. A wrong username and a wrong password SHALL get
the same message and take about the same time. A turned-off account SHALL be refused, and only
after the right password is the person told it is turned off. Signing in SHALL record the time as
the account's last sign-in and lead to the page first asked for, if it is inside Rollcall.

#### Scenario: Right username and password
- **GIVEN** Dana's account is active
- **WHEN** she signs in with username `dana` and her password
- **THEN** she is signed in, the start page opens, and her last sign-in shows the current time

#### Scenario: Wrong password or unknown username
- **WHEN** someone signs in as `dana` with a wrong password, or as `nobody` with any password
- **THEN** the sign-in form is shown again with the username kept, the password empty and "That
  username and password don't match. Check both and try again."

#### Scenario: Turned-off account
- **GIVEN** Kelsey's account `kpike` is turned off
- **WHEN** she signs in with her right password
- **THEN** she is not signed in, and the form says "This account is turned off, so it can't sign
  in. An admin can turn it back on in Admin settings."

#### Scenario: Back to the page asked for
- **GIVEN** Dana is not signed in
- **WHEN** she opens `/admin`, is sent to sign in, and signs in
- **THEN** she is taken to `/admin`

#### Scenario: Return address outside Rollcall
- **WHEN** the sign-in page is opened with a return address of `//example.com` and Dana signs in
- **THEN** she is taken to the start page

### Requirement: Repeated failed sign-ins are slowed
After 10 failed sign-ins for one username within 15 minutes, further tries for that username
SHALL be refused for 15 minutes without checking the password, whether or not the username exists.
A successful sign-in SHALL clear the count for that username.

#### Scenario: Too many tries
- **GIVEN** 10 failed sign-ins for `dana` in the last 15 minutes
- **WHEN** someone signs in as `dana`, even with the right password
- **THEN** they are not signed in and the form says "Too many tries for this username. Wait 15
  minutes, or ask an admin to give you a new temporary password."

#### Scenario: Unknown usernames are treated the same
- **GIVEN** 10 failed sign-ins for `nobody` in the last 15 minutes
- **WHEN** someone signs in as `nobody`
- **THEN** they get the same "Too many tries" message

#### Scenario: The wait is over
- **GIVEN** the 10th failed try for `dana` was more than 15 minutes ago
- **WHEN** Dana signs in with her right password
- **THEN** she is signed in

### Requirement: Sessions and signing out
Signing in SHALL start a session in that browser only, with no time limit. A session SHALL end
only when its staff member signs out, or when an admin turns the account off or replaces its
password. Pages seen while signed in SHALL not be kept by the browser, so Back after signing
out shows nothing private.

#### Scenario: Sign out
- **GIVEN** Dana is signed in
- **WHEN** she presses Sign out in the header
- **THEN** her session ends, the sign-in page says "Signed out.", and opening `/` asks her to sign
  in again

#### Scenario: Back after signing out
- **GIVEN** Dana opened the start page, then signed out
- **WHEN** she presses the browser's Back button
- **THEN** the browser asks Rollcall again and she is taken to the sign-in page

#### Scenario: Stays signed in
- **GIVEN** Dana signed in 90 days ago on the counter PC and closed the browser many times since
- **WHEN** she opens any page
- **THEN** it opens without asking her to sign in

#### Scenario: Two browsers
- **GIVEN** Dana is signed in on the counter PC and on her phone
- **WHEN** she signs out on the phone
- **THEN** she is still signed in on the counter PC

#### Scenario: Turned off while signed in
- **GIVEN** Kofi is signed in
- **WHEN** an admin turns his account off and Kofi then opens a page or submits a form
- **THEN** nothing he submitted is saved, he is signed out, and the sign-in page says "Your
  account was turned off by an admin."

### Requirement: Pages need a signed-in staff account
Every page and action SHALL need a signed-in staff account, except the sign-in and setup pages,
the health check, static files, the light/dark switch and the mockup gallery (off unless
`MOCKUPS=on`; invented data only). Posted forms SHALL be refused unless they come from a
Rollcall page.

#### Scenario: Not signed in
- **GIVEN** accounts exist and the browser is not signed in
- **WHEN** it opens `/`
- **THEN** it is taken to the sign-in page, which returns to `/` after signing in

#### Scenario: Partial page update when not signed in
- **GIVEN** a browser whose session has ended
- **WHEN** htmx asks for part of a page
- **THEN** the whole browser window is taken to the sign-in page

#### Scenario: Health check stays open
- **WHEN** `/health` is requested without signing in
- **THEN** it answers as before

#### Scenario: Form posted from another site
- **GIVEN** Dana is signed in
- **WHEN** a page on another site makes her browser post a form to Rollcall
- **THEN** Rollcall refuses it with status 403 and changes nothing

### Requirement: Admin settings for admins only
Admin settings SHALL be open only to admins. The navigation SHALL show the Admin link only to
admins. Staff who are not admins SHALL get a "For admins only" page with status 403 for any admin
page or action.

#### Scenario: Staff opens admin settings
- **GIVEN** Dana is signed in and is not an admin
- **WHEN** she opens `/admin` or posts to any admin action
- **THEN** she gets status 403 and a page saying admin settings are for admins only, and nothing
  changes

#### Scenario: Admin link
- **WHEN** a page is shown to Marcus (admin) and to Dana (staff)
- **THEN** Marcus's navigation has an Admin link and Dana's does not

### Requirement: Temporary password replaced at first sign-in
A person signed in with a temporary password SHALL be shown only the "Choose a new password"
form until they save their own password. Every other page SHALL lead back to it, except Sign out.
Saving SHALL end the person's other sessions.

#### Scenario: First sign-in
- **GIVEN** Jordan's account has the temporary password an admin was given
- **WHEN** Jordan signs in with it
- **THEN** the "Choose a new password" form opens, greeting Jordan Pike by name

#### Scenario: Trying to skip it
- **GIVEN** Jordan is signed in with a temporary password
- **WHEN** Jordan opens `/`
- **THEN** the "Choose a new password" form opens instead

#### Scenario: Saving the new password
- **WHEN** Jordan saves a valid new password
- **THEN** the start page opens, the temporary password no longer works, and the new one does

#### Scenario: Same account in two browsers
- **GIVEN** Jordan is signed in with the temporary password in two browsers
- **WHEN** Jordan saves a new password in one and then submits the form in the other
- **THEN** the second browser is signed out and its password is not saved

#### Scenario: Recorded in history
- **WHEN** Jordan saves a new password
- **THEN** history records "chose their own password" for Jordan Pike, by Jordan Pike, with the time

### Requirement: Admin creates a staff account
An admin SHALL create an account with a name, a username and whether it is an admin. Rollcall SHALL
make up its temporary password: three words and two digits, such as `cobalt-river-lamp-58`. The
password SHALL be shown once, to that admin only, and never again.

#### Scenario: Making an account
- **GIVEN** Marcus (admin) is on Admin settings
- **WHEN** he makes an account for "Jordan Pike", username `jpike`, not admin
- **THEN** the page says "Account made for Jordan Pike. Temporary password: …" with the password,
  and Jordan's account is listed with "Never signed in" and "Temporary password"

#### Scenario: Shown once
- **GIVEN** Marcus has just seen Jordan's temporary password
- **WHEN** he reloads Admin settings
- **THEN** the password is not on the page

#### Scenario: Two admins use the same username at once
- **GIVEN** Marcus and Inês are both making an account with username `jpike`
- **WHEN** both press "Make the account" at the same moment
- **THEN** one account is made and the other admin's form says the username is already taken

#### Scenario: Recorded in history
- **WHEN** Marcus makes Jordan's account
- **THEN** history records that the account "Jordan Pike" was made as staff, by Marcus Oyelaran, with
  the time

### Requirement: Admin resets a password
An admin SHALL be able to replace any other active account's password with a new temporary one,
shown once to that admin. The old password SHALL stop working at once, the account's sessions SHALL
end, and the person SHALL choose their own password at their next sign-in.

#### Scenario: Reset
- **GIVEN** Dana forgot her password
- **WHEN** Marcus presses Reset password on Dana's account
- **THEN** the page shows "New temporary password for Dana Whitfield: …", her old password no
  longer works, and her account shows "Temporary password"

#### Scenario: Signed in elsewhere
- **GIVEN** Dana is signed in on the counter PC
- **WHEN** Marcus resets her password and Dana then opens a page there
- **THEN** she is signed out and the sign-in page says "An admin gave your account a new
  temporary password. Sign in with it."

#### Scenario: Two admins reset the same account at once
- **GIVEN** Marcus and Inês both have Admin settings open
- **WHEN** both press Reset password on Dana's account at the same moment
- **THEN** one reset happens and shows its password; the other admin sees "Dana Whitfield's
  account was changed by <name> at <time> while you were looking. Check it and try again." and no
  second password is made

#### Scenario: Recorded in history
- **WHEN** Marcus resets Dana's password
- **THEN** history records "password reset" for Dana Whitfield, by Marcus Oyelaran, with the time

### Requirement: Make admin and make staff
An admin SHALL be able to make another active account an admin, or make an admin plain staff
again. The change SHALL apply from that account's next request.

#### Scenario: Make admin
- **WHEN** Marcus presses Make admin on Dana's account
- **THEN** Dana's account shows "Admin", and her next page shows the Admin link

#### Scenario: Make staff
- **GIVEN** Inês and Marcus are both admins
- **WHEN** Marcus presses Make staff on Inês's account
- **THEN** Inês's account is no longer an admin, and her next request to Admin settings gets the
  "For admins only" page

#### Scenario: Page out of date
- **GIVEN** Marcus loaded Admin settings, then Inês made Dana an admin
- **WHEN** Marcus presses Make admin on Dana's account from his older page
- **THEN** nothing changes, and the page reloads saying "Dana Whitfield's account was changed by
  Inês Carvalho at <time> while you were looking. Check it and try again."

#### Scenario: Recorded in history
- **WHEN** Marcus makes Dana an admin
- **THEN** history records "made admin" for Dana Whitfield, by Marcus Oyelaran, with the time

### Requirement: Turn an account off and on
An admin SHALL be able to turn another account off, so it can't sign in and its sessions end at
once, and turn it back on. A turned-off account SHALL keep its name in history and be listed
under "Turned off". Accounts SHALL never be deleted.

#### Scenario: Turn off
- **WHEN** Marcus presses Turn off on Kelsey's account
- **THEN** Kelsey's account moves under "Turned off", she can't sign in, and changes she made
  still show her name

#### Scenario: Turn on
- **GIVEN** Kelsey's account is turned off
- **WHEN** Marcus presses Turn on
- **THEN** her account is active again with the same username and password, and she can sign in

#### Scenario: Two admins act on the same account
- **GIVEN** Marcus and Inês both have Admin settings open
- **WHEN** Marcus turns Kofi's account off, and Inês then presses Make admin on Kofi's account from
  her older page
- **THEN** Kofi stays turned off and not admin, and Inês sees that Kofi's account was changed by
  Marcus Oyelaran while she was looking

#### Scenario: Recorded in history
- **WHEN** Marcus turns Kelsey's account off, and later back on
- **THEN** history records "turned off" and "turned on" for Kelsey Pike, each by Marcus Oyelaran
  with its time

### Requirement: At least one admin always remains
Rollcall SHALL always have at least one active admin. The only active admin SHALL not be made
staff or turned off, and no admin SHALL make their own account staff or turn it off. This SHALL
hold when several admins act at the same moment.

#### Scenario: Only admin
- **GIVEN** Marcus is the only active admin
- **WHEN** Admin settings is shown to him
- **THEN** his account has no Make staff or Turn off button and says "The only admin, so it can't
  be made staff or turned off. Make another account an admin first."

#### Scenario: Own account
- **GIVEN** Marcus and Inês are both admins
- **WHEN** Admin settings is shown to Marcus
- **THEN** his own account has no buttons and says "Your own account: another admin can make it
  staff or turn it off."

#### Scenario: Forced request
- **WHEN** Marcus posts Make staff or Turn off for his own account by hand, bypassing the page
- **THEN** it is refused with a message and nothing changes

#### Scenario: Two admins remove each other at once
- **GIVEN** Marcus and Inês are the only two active admins
- **WHEN** Marcus turns Inês off and Inês makes Marcus staff at the same moment
- **THEN** exactly one of the two changes happens, and at least one active admin remains

### Requirement: Account and setting history
Every account change and setting change SHALL be recorded with what changed, the account it
changed, the staff member who did it, and the time. The record SHALL be append-only: Rollcall
SHALL refuse to edit or delete it, even through direct database statements made by the app.

#### Scenario: Recorded with the right name
- **WHEN** any change in this capability is saved
- **THEN** exactly one history record is added, naming the staff member who made it

#### Scenario: Can't be changed
- **WHEN** the app's database user tries to update or delete a history record
- **THEN** the database refuses and the record stays as it was

#### Scenario: Failed change leaves no record
- **WHEN** a change is refused, for example making the only admin staff
- **THEN** no history record is added

### Requirement: The "in too long" setting
Admins SHALL be able to set how many whole months, from 1 to 36, a set may stay before it counts
as "in too long". It SHALL start at 6. Saving SHALL be checked against the value the admin last
saw, so one admin never silently overwrites another.

#### Scenario: Change it
- **WHEN** Marcus saves 8 months
- **THEN** the setting is 8 and Admin settings shows 8

#### Scenario: Not a whole number in range
- **WHEN** Marcus saves 6.5, 0 or 37
- **THEN** the form says "Enter whole months, from 1 to 36." and the setting is unchanged

#### Scenario: Two admins save at once
- **GIVEN** Marcus and Inês both opened Admin settings while the setting was 6
- **WHEN** Inês saves 7, then Marcus saves 8 from his older page
- **THEN** Marcus's value is not saved, and his page shows the "Save conflict" card naming Inês
  Carvalho and the time, keeping his 8 to save again or a link to load hers

#### Scenario: Recorded in history
- **WHEN** Marcus changes the setting from 6 to 8
- **THEN** history records the change from 6 to 8, by Marcus Oyelaran, with the time
