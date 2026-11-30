"""Setting up the first admin on a fresh install (accounts spec: First admin on a fresh install;
add-accounts design.md decisions 9 and 11).

Every test starts Rollcall on its own empty database (the fresh_install fixture).
"""

import html
import threading

import pytest
from fastapi.testclient import TestClient

from rollcall.accounts import passwords, sessions
from tests.conftest import ORIGIN

PASSWORD = "a long enough password"
MARCUS = {
    "name": "Marcus Oyelaran",
    "username": "marcus.o",
    "password": PASSWORD,
    "password_again": PASSWORD,
}
SOMEONE_ELSE = "Rollcall was just set up by someone else. Sign in, or ask them for an account."


def text(response) -> str:
    return html.unescape(response.text)


def accounts(browser) -> list[tuple]:
    with browser.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT name, username, is_admin, must_change_password, active FROM staff_accounts"
        ).fetchall()


def history(browser) -> list[tuple]:
    with browser.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT h.action, h.by_account_id, h.account_id, h.detail, a.id, h.at"
            " FROM admin_history h CROSS JOIN staff_accounts a"
        ).fetchall()


def another_browser(browser) -> TestClient:
    return TestClient(browser.app, headers=ORIGIN)


# --- the form ---------------------------------------------------------------------------------


def test_a_fresh_install_shows_the_setup_form(fresh_install):
    response = fresh_install.get("/")  # every page leads here
    assert response.status_code == 200
    assert str(response.url).endswith("/setup")
    page = text(response)
    assert "<title>Set up Rollcall" in page
    assert '<form method="post" action="/setup"' in page
    for name in ("name", "username", "password", "password_again"):
        assert f'name="{name}"' in page
    assert "Rollcall has no accounts yet." in page


def test_the_setup_form_shows_no_navigation_and_nobody_signed_in(fresh_install):
    page = text(fresh_install.get("/setup"))
    assert ">Home</a>" not in page
    assert "Sign out" not in page


# --- setting up -------------------------------------------------------------------------------


def test_setting_up_makes_an_admin_signs_them_in_and_opens_the_start_page(fresh_install):
    response = fresh_install.post("/setup", data=MARCUS, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert accounts(fresh_install) == [("Marcus Oyelaran", "marcus.o", True, False, True)]
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith(sessions.COOKIE)
    )
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie

    start = fresh_install.get("/")
    assert start.status_code == 200
    assert "Marcus Oyelaran" in text(start)
    assert "Sign out" in text(start)


def test_setting_up_counts_as_the_first_sign_in(fresh_install):
    """Owner's call at sign-off: the first admin is not listed as "Never signed in"."""
    fresh_install.post("/setup", data=MARCUS, follow_redirects=False)
    with fresh_install.app.state.pool.connection() as conn:
        [(signed_in, made)] = conn.execute(
            "SELECT last_signed_in_at, created_at FROM staff_accounts"
        ).fetchall()
    assert signed_in is not None
    assert signed_in >= made

    row = text(fresh_install.get("/admin"))
    assert "Never signed in" not in row
    assert "Last signed in" in row


def test_the_password_is_stored_only_as_a_hash(fresh_install):
    fresh_install.post("/setup", data=MARCUS, follow_redirects=False)
    with fresh_install.app.state.pool.connection() as conn:
        stored = conn.execute("SELECT password_hash FROM staff_accounts").fetchone()[0]
    assert PASSWORD not in stored
    assert passwords.verify_password(stored, PASSWORD)


def test_the_name_is_trimmed_and_the_username_kept_in_lowercase(fresh_install):
    typed = MARCUS | {"name": "  Marcus Oyelaran ", "username": " Marcus.O "}
    fresh_install.post("/setup", data=typed, follow_redirects=False)
    assert accounts(fresh_install)[0][:2] == ("Marcus Oyelaran", "marcus.o")


def test_history_records_the_first_admin_made_by_themselves(fresh_install):
    fresh_install.post("/setup", data=MARCUS, follow_redirects=False)
    [(action, by_account, account, detail, new_id, at)] = history(fresh_install)
    assert action == "first_admin"
    assert by_account == account == new_id
    assert detail == {}
    assert at is not None


# --- mistakes ---------------------------------------------------------------------------------


def test_field_errors_are_shown_beside_their_fields_as_in_the_mockup(fresh_install):
    typed = {
        "name": "Marcus Oyelaran",
        "username": "marcus o",
        "password": "short pw",
        "password_again": "something else",
    }
    response = fresh_install.post("/setup", data=typed)

    assert response.status_code == 422
    page = text(response)
    assert "Three values need fixing before Rollcall can be set up." in page
    assert "Use letters, digits, dots and dashes only, no spaces: e.g. marcus.o" in page
    assert "Use at least 12 characters; this one has 8." in page
    assert "The two passwords are different." in page
    assert 'value="Marcus Oyelaran"' in page
    assert 'value="marcus o"' in page
    assert accounts(fresh_install) == []


def test_the_password_fields_come_back_empty(fresh_install):
    typed = MARCUS | {"username": "marcus o"}
    page = text(fresh_install.post("/setup", data=typed))
    assert PASSWORD not in page
    assert page.count('type="password" value=""') == 2


@pytest.mark.parametrize(
    ("field", "typed", "shown"),
    [
        ("name", "   ", "Enter your name; it is shown beside every change you make."),
        ("name", "M" * 81, "Use at most 80 characters; this one has 81."),
        ("username", "", "Enter a username."),
        ("username", "m", "Use at least 2 characters."),
        ("username", ".marcus", "Start with a letter or a digit."),
        ("password", "", "Enter a password."),
    ],
)
def test_one_mistake_is_named(fresh_install, field, typed, shown):
    values = MARCUS | {field: typed}
    if field == "password":
        values["password_again"] = typed
    response = fresh_install.post("/setup", data=values)
    assert response.status_code == 422
    assert "One value needs fixing before Rollcall can be set up." in text(response)
    assert shown in text(response)
    assert accounts(fresh_install) == []


def test_a_form_with_fields_missing_is_named_not_crashed(fresh_install):
    response = fresh_install.post("/setup", data={"name": "Marcus Oyelaran"})
    assert response.status_code == 422
    assert "Two values need fixing before Rollcall can be set up." in text(response)


# --- once an account exists -------------------------------------------------------------------


def test_once_an_account_exists_setup_leads_to_sign_in_and_makes_nothing(fresh_install):
    fresh_install.post("/setup", data=MARCUS, follow_redirects=False)
    stranger = another_browser(fresh_install)

    opened = stranger.get("/setup", follow_redirects=False)
    assert opened.status_code == 303
    assert opened.headers["location"] == "/sign-in"

    posted = stranger.post(
        "/setup", data=MARCUS | {"username": "someone.else"}, follow_redirects=False
    )
    assert posted.status_code == 303
    assert posted.headers["location"] == "/sign-in"
    assert len(accounts(fresh_install)) == 1
    assert len(history(fresh_install)) == 1


def test_setup_is_closed_even_to_an_app_that_has_not_yet_seen_an_account(fresh_install):
    """An account made by another app process: this one still checks the database."""
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute(
            "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
            " must_change_password) VALUES ('Dana Whitfield', 'dana', 'x', true, false)"
        )
    response = fresh_install.post("/setup", data=MARCUS, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/sign-in"
    assert len(accounts(fresh_install)) == 1


def test_two_people_setting_up_at_the_same_moment_make_one_account(fresh_install):
    browsers = [another_browser(fresh_install) for _ in range(2)]
    start_together = threading.Barrier(2)
    answers, errors = [], []

    def set_up(browser, username):
        try:
            start_together.wait()
            answers.append(
                browser.post("/setup", data=MARCUS | {"username": username}, follow_redirects=False)
            )
        except Exception as error:  # reported below
            errors.append(error)

    threads = [
        threading.Thread(target=set_up, args=(browser, username))
        for browser, username in zip(browsers, ("marcus.o", "dana"), strict=True)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert sorted(answer.status_code for answer in answers) == [303, 409]
    loser = next(answer for answer in answers if answer.status_code == 409)
    assert SOMEONE_ELSE in text(loser)
    assert '<form method="post" action="/sign-in"' in text(loser)
    assert not any(c.startswith(sessions.COOKIE) for c in loser.headers.get_list("set-cookie"))

    [(_, _, is_admin, _, _)] = accounts(fresh_install)
    assert is_admin
    assert len(history(fresh_install)) == 1
