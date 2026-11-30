"""The Admin settings page: who may open it, the account list and each row's buttons (accounts
spec: Admin settings for admins only, At least one admin always remains; add-accounts design.md
decisions 6, 10 and 11).

Each test starts Rollcall on its own empty database (fresh_install), so the list holds exactly
the accounts the test makes.
"""

import html
import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from rollcall.accounts import sessions, store
from rollcall.db import transaction
from tests.conftest import ORIGIN, TEST_PASSWORD, _hash_of

ONLY_ADMIN = (
    "The only admin, so it can't be made staff or turned off. Make another account an admin first."
)
YOURSELF = "Your own account: another admin can make it staff or turn it off."


def add(browser, name, username, *, admin=False, active=True, temporary=False, last=None) -> int:
    """Add an account straight to the database and return its id."""
    with transaction(browser.app.state.pool) as conn:
        account_id = store.insert_account(
            conn,
            name=name,
            username=username,
            password_hash=_hash_of(TEST_PASSWORD),
            is_admin=admin,
            must_change_password=temporary,
            changed_by=None,
        )
        conn.execute(
            "UPDATE staff_accounts SET active = %s, last_signed_in_at = %s WHERE id = %s",
            (active, last, account_id),
        )
    return account_id


def browser_for(app_browser, account_id) -> TestClient:
    """A new browser on the same app, signed in as the account."""
    browser = TestClient(app_browser.app, headers=ORIGIN)
    with transaction(app_browser.app.state.pool) as conn:
        browser.cookies.set(sessions.COOKIE, store.start_session(conn, account_id))
    return browser


def rows(page_html: str) -> dict[str, str]:
    """Each account row's HTML, by the name it shows."""
    found = {}
    for row in page_html.split('<li class="account">')[1:]:
        name = re.search(r'<p class="rc-set-title">([^<]+?)\s*(<|$)', row)[1].strip()
        found[html.unescape(name)] = row.split("</li>")[0]
    return found


def names_in_order(page_html: str) -> list[str]:
    return list(rows(page_html))


def posts(row_html: str) -> list[tuple[str, str]]:
    """The (address, version) each button in a row posts."""
    return re.findall(
        r'<form method="post" action="([^"]+)">\s*<input type="hidden" name="version" '
        r'value="(\d+)">',
        row_html,
    )


@pytest.fixture
def shop(fresh_install):
    """Marcus (admin, looking at the page), Inês (admin), Dana, Jordan (temporary password),
    Kofi, and Kelsey (turned off)."""
    ids = {
        "Marcus": add(
            fresh_install,
            "Marcus Oyelaran",
            "marcus.o",
            admin=True,
            last=datetime(2026, 11, 18, 20, 2, tzinfo=UTC),
        ),
        "Kofi": add(fresh_install, "Kofi Mensah", "kofi"),
        "Dana": add(
            fresh_install, "Dana Whitfield", "dana", last=datetime(2026, 11, 18, 19, 55, tzinfo=UTC)
        ),
        "Ines": add(fresh_install, "Inês Carvalho", "ines", admin=True),
        "Jordan": add(fresh_install, "Jordan Pike", "jpike", temporary=True),
        "Kelsey": add(fresh_install, "Kelsey Pike", "kpike", active=False),
    }
    return ids


@pytest.fixture
def marcus(fresh_install, shop):
    return browser_for(fresh_install, shop["Marcus"])


# --- who may open it --------------------------------------------------------------------------


def test_an_admin_opens_admin_settings(marcus):
    response = marcus.get("/admin")
    assert response.status_code == 200
    assert "<title>Admin settings" in response.text


def test_staff_get_for_admins_only(fresh_install, shop):
    dana = browser_for(fresh_install, shop["Dana"])
    response = dana.get("/admin")
    assert response.status_code == 403
    assert "For admins only" in response.text


def every_route(routes):
    """The app's routes, looking inside included routers (FastAPI wraps each one)."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from every_route(inner.routes)
        else:
            yield route


def test_every_admin_address_is_for_admins_only(fresh_install, shop):
    """Every route under /admin, on any router and including the actions added later, refuses
    staff."""
    dana = browser_for(fresh_install, shop["Dana"])
    admin_routes = [
        (method, route.path.replace("{account_id}", str(shop["Kofi"])))
        for route in every_route(fresh_install.app.routes)
        if getattr(route, "path", "").startswith("/admin")
        for method in route.methods
    ]
    assert ("GET", "/admin") in admin_routes
    for method, path in admin_routes:
        response = dana.request(method, path, data={"version": "1"}, follow_redirects=False)
        assert response.status_code == 403, (method, path)


def test_an_admin_made_staff_since_signing_in_is_refused_at_once(fresh_install, shop, marcus):
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute("UPDATE staff_accounts SET is_admin = false WHERE id = %s", (shop["Marcus"],))
    assert marcus.get("/admin").status_code == 403


# --- the list ---------------------------------------------------------------------------------


def test_active_accounts_are_listed_admins_first_then_by_name(marcus):
    page = marcus.get("/admin").text
    active, _, turned_off = page.partition("Turned off <span")
    assert names_in_order(active) == [
        "Inês Carvalho",
        "Marcus Oyelaran",
        "Dana Whitfield",
        "Jordan Pike",
        "Kofi Mensah",
    ]
    assert names_in_order(turned_off) == ["Kelsey Pike"]
    assert "5 accounts" in page


def test_without_turned_off_accounts_there_is_no_turned_off_list(fresh_install):
    only = add(fresh_install, "Marcus Oyelaran", "marcus.o", admin=True)
    page = browser_for(fresh_install, only).get("/admin").text
    assert "Turned off <span" not in page


def test_each_row_shows_its_pills(marcus):
    shown = rows(marcus.get("/admin").text)
    assert ">You<" in shown["Marcus Oyelaran"] and ">Admin<" in shown["Marcus Oyelaran"]
    assert ">Admin<" in shown["Inês Carvalho"] and ">You<" not in shown["Inês Carvalho"]
    assert ">Admin<" not in shown["Dana Whitfield"]
    assert ">Temporary password<" in shown["Jordan Pike"]
    assert ">Temporary password<" not in shown["Dana Whitfield"]
    assert ">Turned off<" in shown["Kelsey Pike"]


def test_each_row_shows_its_last_sign_in_in_shop_time(marcus):
    shown = rows(marcus.get("/admin").text)
    assert "Last signed in 11/18/2026 1:55 PM" in shown["Dana Whitfield"]  # 19:55 UTC
    assert "Never signed in" in shown["Jordan Pike"]


# --- the buttons on each row ------------------------------------------------------------------


def test_your_own_row_has_no_buttons_and_says_why(marcus):
    mine = rows(marcus.get("/admin").text)["Marcus Oyelaran"]
    assert "<form" not in mine
    assert YOURSELF in html.unescape(mine)


def test_the_only_admin_is_told_why_instead(fresh_install):
    only = add(fresh_install, "Marcus Oyelaran", "marcus.o", admin=True)
    add(fresh_install, "Dana Whitfield", "dana")
    mine = rows(browser_for(fresh_install, only).get("/admin").text)["Marcus Oyelaran"]
    assert "<form" not in mine
    assert ONLY_ADMIN in html.unescape(mine)
    assert YOURSELF not in html.unescape(mine)


def test_a_staff_row_can_be_reset_made_admin_or_turned_off(marcus, shop):
    dana = rows(marcus.get("/admin").text)["Dana Whitfield"]
    base = f"/admin/accounts/{shop['Dana']}"
    assert posts(dana) == [
        (f"{base}/reset-password", "1"),
        (f"{base}/make-admin", "1"),
        (f"{base}/turn-off", "1"),
    ]
    assert ">Reset password<" in dana and ">Make admin<" in dana and ">Turn off<" in dana


def test_another_admins_row_can_be_made_staff(marcus, shop):
    ines = rows(marcus.get("/admin").text)["Inês Carvalho"]
    base = f"/admin/accounts/{shop['Ines']}"
    assert [address for address, _ in posts(ines)] == [
        f"{base}/reset-password",
        f"{base}/make-staff",
        f"{base}/turn-off",
    ]


def test_the_buttons_post_the_version_the_row_was_shown_with(fresh_install, marcus, shop):
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute("UPDATE staff_accounts SET version = 7 WHERE id = %s", (shop["Kofi"],))
    kofi = rows(marcus.get("/admin").text)["Kofi Mensah"]
    assert {version for _, version in posts(kofi)} == {"7"}


def test_a_turned_off_row_can_only_be_turned_on(marcus, shop):
    kelsey = rows(marcus.get("/admin").text)["Kelsey Pike"]
    assert posts(kelsey) == [(f"/admin/accounts/{shop['Kelsey']}/turn-on", "1")]


# --- the new account form and the setting -----------------------------------------------------


def test_new_shows_the_new_account_form(marcus):
    plain = marcus.get("/admin").text
    assert 'action="/admin/accounts"' not in plain
    assert 'href="/admin?new"' in plain  # the New staff account button

    page = marcus.get("/admin?new").text
    assert '<form method="post" action="/admin/accounts"' in page
    assert 'href="/admin" class="rc-link-button">Cancel' in page
    assert 'href="/admin?new"' not in page


def test_the_setting_shows_its_stored_value(fresh_install, marcus):
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute("UPDATE shop_settings SET too_long_months = 9")
    page = marcus.get("/admin").text
    assert '<form method="post" action="/admin/settings"' in page
    assert 'name="too_long_months" type="number" value="9"' in page
