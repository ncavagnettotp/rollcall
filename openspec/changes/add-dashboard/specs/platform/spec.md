## MODIFIED Requirements

### Requirement: Shared page frame
Every page SHALL use one frame: the name "Rollcall", navigation, a message area for success and
error messages, and the page content. While someone is signed in, the frame SHALL show their name
and a Sign out button. Navigation SHALL list only pages that exist and that the signed-in staff
member may open. The frame SHALL be usable from a 360-pixel-wide screen up to a desktop monitor.

#### Scenario: Start page in the frame
- **GIVEN** Dana is signed in
- **WHEN** her browser opens `/`
- **THEN** the page shows the Rollcall header, the navigation with Dashboard as the current
  item, "Dana Whitfield" with a Sign out button, and the dashboard

#### Scenario: No dead links
- **WHEN** any page is rendered for a signed-in staff member
- **THEN** every navigation link leads to a page that answers that staff member with status 200

#### Scenario: Admin link for admins only
- **WHEN** a page is rendered for an admin and for a staff member who is not an admin
- **THEN** only the admin's navigation includes Admin settings

#### Scenario: Narrow screen
- **WHEN** the dashboard is shown 360 pixels wide to a signed-in staff member
- **THEN** nothing scrolls sideways and the navigation, the name and Sign out can still be used
