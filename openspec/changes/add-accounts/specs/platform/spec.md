# Spec Delta

## MODIFIED Requirements

### Requirement: One-command start
Rollcall SHALL start as an app container plus a PostgreSQL container with a single Docker Compose
command, reachable at the host's own address and from other machines on the local network at the
configured port (default 8080). The app SHALL wait for the database before serving pages.

#### Scenario: Fresh start
- **GIVEN** a machine with Docker and a filled-in `.env` file
- **WHEN** the operator runs `docker compose up -d`
- **THEN** within 60 seconds both containers report healthy, and a browser opening the app gets
  the "Set up Rollcall" form on a fresh install, or the sign-in page once accounts exist

#### Scenario: Reachable on the shop network
- **GIVEN** the stack is running on a PC whose network address is, for example, `192.168.1.50`
- **WHEN** someone on another PC on the same network opens `http://192.168.1.50:8080`
- **THEN** the sign-in page loads, and `http://localhost:8080` works on the host PC itself

#### Scenario: Database slow to start
- **GIVEN** the database container takes 20 seconds to accept connections
- **WHEN** the stack starts
- **THEN** the app keeps retrying, then starts normally without operator action

### Requirement: Shared page frame
Every page SHALL use one frame: the name "Rollcall", navigation, a message area for success and
error messages, and the page content. While someone is signed in, the frame SHALL show their name
and a Sign out button. Navigation SHALL list only pages that exist and that the signed-in staff
member may open. The frame SHALL be usable from a 360-pixel-wide screen up to a desktop monitor.

#### Scenario: Start page in the frame
- **GIVEN** Dana is signed in
- **WHEN** her browser opens `/`
- **THEN** the page shows the Rollcall header, the navigation, "Dana Whitfield" with a Sign out
  button, and a line saying Rollcall is running

#### Scenario: No dead links
- **WHEN** any page is rendered for a signed-in staff member
- **THEN** every navigation link leads to a page that answers that staff member with status 200

#### Scenario: Admin link for admins only
- **WHEN** a page is rendered for an admin and for a staff member who is not an admin
- **THEN** only the admin's navigation includes Admin settings

#### Scenario: Narrow screen
- **WHEN** the start page is shown 360 pixels wide to a signed-in staff member
- **THEN** nothing scrolls sideways and the navigation, the name and Sign out can still be used
