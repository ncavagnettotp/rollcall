"""Make admin, make staff, turn off and turn on (accounts spec: Make admin and make staff, Turn an
account off and on, At least one admin always remains; add-accounts design.md decision 9).

Each test starts Rollcall on its own empty database with conftest.py's `shop`: Marcus (admin,
signed in), Inês (admin), Dana, Jordan, Kofi and Kelsey (turned off).
"""

import html
import threading
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from tests.conftest import TEST_PASSWORD, browser_for
from tests.test_admin_page import rows

OWN_ACCOUNT = "You can't change your own account here; another admin can."
ONLY_ADMIN = (
    "The only admin, so it can't be made staff or turned off. Make another account an admin first."
)


def text(response) -> str:
    return html.unescape(response.text)


def act(browser, account_id, action, version):
    return browser.post(
        f"/admin/accounts/{account_id}/{action}",
        data={"version": str(version)},
        follow_redirects=False,
    )


def query(browser, statement, params=()):
    with browser.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def account(browser, account_id):
    [row] = query(
        browser,
        "SELECT is_admin, active, version, changed_by FROM staff_accounts WHERE id = %s",
        (account_id,),
    )
    return row


def version(browser, account_id) -> int:
    return account(browser, account_id)[2]


def history(browser, action=None):
    rows_ = query(
        browser, "SELECT action, by_account_id, account_id FROM admin_history ORDER BY id"
    )
    return [row for row in rows_ if action is None or row[0] == action]


def sign_in(app_browser, username, password=TEST_PASSWORD):
    from fastapi.testclient import TestClient

    from tests.conftest import ORIGIN

    return TestClient(app_browser.app, headers=ORIGIN).post(
        "/sign-in", data={"username": username, "password": password}, follow_redirects=False
    )


# --- each action ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("who", "action", "after", "recorded"),
    [
        ("Dana", "make-admin", (True, True), "made_admin"),
        ("Ines", "make-staff", (False, True), "made_staff"),
        ("Kofi", "turn-off", (False, False), "turned_off"),
        ("Kelsey", "turn-on", (False, True), "turned_on"),
    ],
)
def test_each_action_changes_the_row_and_is_recorded(marcus, shop, who, action, after, recorded):
    response = act(marcus, shop[who], action, 1)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
    assert account(marcus, shop[who]) == (*after, 2, shop["Marcus"])
    assert history(marcus) == [(recorded, shop["Marcus"], shop[who])]


def test_made_admin_shows_on_the_list_and_in_their_navigation(fresh_install, marcus, shop):
    dana = browser_for(fresh_install, shop["Dana"])
    assert 'href="/admin"' not in dana.get("/").text
    act(marcus, shop["Dana"], "make-admin", 1)
    assert ">Admin<" in rows(text(marcus.get("/admin")))["Dana Whitfield"]
    assert 'href="/admin"' in dana.get("/").text


def test_made_staff_gets_for_admins_only_at_once(fresh_install, marcus, shop):
    ines = browser_for(fresh_install, shop["Ines"])
    assert ines.get("/admin").status_code == 200
    act(marcus, shop["Ines"], "make-staff", 1)
    response = ines.get("/admin")
    assert response.status_code == 403
    assert "For admins only" in response.text


def test_turning_off_ends_their_sessions_and_moves_them_to_turned_off(fresh_install, marcus, shop):
    kofi = browser_for(fresh_install, shop["Kofi"])
    act(marcus, shop["Kofi"], "turn-off", 1)

    assert query(
        marcus, "SELECT ended_reason FROM sessions WHERE account_id = %s", (shop["Kofi"],)
    ) == [("turned-off",)]
    page = text(marcus.get("/admin"))
    assert page.index("Kofi Mensah") > page.index("Turned off <span")
    assert "turned off" in text(sign_in(fresh_install, "kofi")).lower()

    # Kofi's next form saves nothing and lands on sign-in with the reason.
    response = kofi.post("/admin/accounts", data={"name": "X Y", "username": "xy"})
    assert "Your account was turned off by an admin." in text(response)
    assert query(marcus, "SELECT 1 FROM staff_accounts WHERE username = 'xy'") == []


def test_turning_on_keeps_the_same_username_and_password(fresh_install, marcus, shop):
    act(marcus, shop["Kelsey"], "turn-on", 1)
    assert sign_in(fresh_install, "kpike").status_code == 303


def test_turned_off_accounts_keep_their_name_in_history(marcus, shop):
    act(marcus, shop["Dana"], "make-admin", 1)
    dana = browser_for(marcus, shop["Dana"])
    act(dana, shop["Kofi"], "make-admin", 1)  # a change made by Dana
    act(marcus, shop["Dana"], "turn-off", 2)
    assert query(
        marcus,
        "SELECT a.name FROM admin_history h JOIN staff_accounts a ON a.id = h.by_account_id"
        " WHERE h.account_id = %s",
        (shop["Kofi"],),
    ) == [("Dana Whitfield",)]


# --- refused ----------------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["make-staff", "turn-off"])
def test_your_own_account_is_refused_with_a_message(marcus, shop, action):
    act(marcus, shop["Marcus"], action, version(marcus, shop["Marcus"]))
    assert OWN_ACCOUNT in text(marcus.get("/admin"))
    assert account(marcus, shop["Marcus"])[:2] == (True, True)
    assert history(marcus) == []


@pytest.mark.parametrize("action", ["make-staff", "turn-off"])
def test_the_only_admin_is_refused_with_the_only_admin_message(marcus, shop, action):
    act(marcus, shop["Ines"], "make-staff", 1)  # Marcus is now the only active admin
    act(marcus, shop["Marcus"], action, version(marcus, shop["Marcus"]))
    assert ONLY_ADMIN in text(marcus.get("/admin"))
    assert account(marcus, shop["Marcus"])[:2] == (True, True)
    assert history(marcus, "made_staff") == [("made_staff", shop["Marcus"], shop["Ines"])]
    assert history(marcus, "turned_off") == []


@pytest.mark.parametrize(
    ("who", "action", "shown"),
    [
        ("Dana", "make-staff", "Dana Whitfield is already staff."),
        ("Ines", "make-admin", "Inês Carvalho is already an admin."),
        ("Dana", "turn-on", "Dana Whitfield's account is already on."),
        ("Kelsey", "turn-off", "Kelsey Pike's account is already turned off."),
        ("Kelsey", "make-admin", "Kelsey Pike's account is turned off. Turn it on first."),
    ],
)
def test_an_action_with_nothing_to_do_says_so(marcus, shop, who, action, shown):
    """Only possible from a hand-made request: those rows have no such button."""
    before = account(marcus, shop[who])
    act(marcus, shop[who], action, 1)
    assert shown in text(marcus.get("/admin"))
    assert account(marcus, shop[who]) == before
    assert history(marcus) == []


def test_a_stale_page_says_who_changed_the_account(fresh_install, marcus, shop):
    """Inês turns Kofi off; then Marcus presses Make admin on Kofi from his older page."""
    ines = browser_for(fresh_install, shop["Ines"])
    act(ines, shop["Kofi"], "turn-off", 1)
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE staff_accounts SET changed_at = %s WHERE id = %s",
            (datetime(2026, 11, 18, 20, 42, tzinfo=UTC), shop["Kofi"]),
        )

    act(marcus, shop["Kofi"], "make-admin", 1)

    assert (
        "Kofi Mensah's account was changed by Inês Carvalho at 11/18/2026 2:42 PM while you were "
        "looking. Check it and try again."
    ) in text(marcus.get("/admin"))
    assert account(fresh_install, shop["Kofi"])[:2] == (False, False)
    assert history(fresh_install, "made_admin") == []


def test_an_admin_who_lost_admin_a_moment_ago_is_refused(fresh_install, shop):
    """Between the access check and the action: the action reads the acting admin again."""
    from rollcall.accounts import admin, sessions, store
    from rollcall.db import transaction

    with transaction(fresh_install.app.state.pool) as conn:
        token = store.start_session(conn, shop["Ines"])
        conn.execute("UPDATE staff_accounts SET is_admin = false WHERE id = %s", (shop["Ines"],))
    ines = sessions.Staff(shop["Ines"], "Inês Carvalho", "ines", True, 1, token)

    with pytest.raises(HTTPException) as refused:
        admin._account_action(
            fresh_install.app.state.pool,
            ines,
            shop["Marcus"],
            1,
            "America/Chicago",
            admin.ACTIONS["make-staff"],
        )
    assert refused.value.status_code == 403
    assert account(fresh_install, shop["Marcus"])[:2] == (True, True)
    assert history(fresh_install) == []


# --- two admins at once -----------------------------------------------------------------------


def at_the_same_moment(calls) -> list[Exception]:
    """Run each (function, *arguments) in its own thread, all starting together; return the
    errors they raised."""
    start_together = threading.Barrier(len(calls))
    errors = []

    def run(function, *arguments):
        try:
            start_together.wait()
            function(*arguments)
        except Exception as error:  # returned to the test
            errors.append(error)

    threads = [threading.Thread(target=run, args=call) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return errors


def test_two_admins_removing_each_other_at_once_leave_one_admin(fresh_install, shop):
    """Marcus and Inês, the only admins, each remove the other at the same moment, 20 times."""
    marcus_id, ines_id = shop["Marcus"], shop["Ines"]
    for attempt in range(20):
        with fresh_install.app.state.pool.connection() as conn:
            conn.execute(
                "UPDATE staff_accounts SET is_admin = true, active = true WHERE id = ANY(%s)",
                ([marcus_id, ines_id],),
            )
        recorded_before = len(history(fresh_install))
        marcus = browser_for(fresh_install, marcus_id)
        ines = browser_for(fresh_install, ines_id)
        moves = [
            (marcus, ines_id, "turn-off"),
            (ines, marcus_id, "make-staff" if attempt % 2 else "turn-off"),
        ]
        versions = {
            marcus_id: version(fresh_install, marcus_id),
            ines_id: version(fresh_install, ines_id),
        }
        errors = at_the_same_moment(
            [(act, browser, target, action, versions[target]) for browser, target, action in moves]
        )

        assert errors == []
        assert len(history(fresh_install)) == recorded_before + 1, attempt
        [(admins,)] = query(
            fresh_install, "SELECT count(*) FROM staff_accounts WHERE is_admin AND active"
        )
        assert admins == 1, attempt
