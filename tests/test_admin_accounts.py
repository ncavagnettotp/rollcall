"""Making staff accounts and resetting passwords (accounts spec: Usernames and names, Admin creates
a staff account, Admin resets a password; add-accounts design.md decisions 4, 9 and 10).

Each test starts Rollcall on its own empty database (fresh_install), with the shop from
conftest.py's `shop`: Marcus (admin, signed in), Inês (admin), Dana, Jordan, Kofi and Kelsey.
"""

import html
import re
import threading
from datetime import UTC, datetime

import pytest

from tests.conftest import TEST_PASSWORD, browser_for
from tests.test_admin_page import rows

TEMPORARY = re.compile(r"\b([a-z]+-[a-z]+-[a-z]+-\d\d)\b")


def text(response) -> str:
    return html.unescape(response.text)


def make(browser, name="Jordan Lee", username="jlee", admin=False):
    data = {"name": name, "username": username} | ({"is_admin": "yes"} if admin else {})
    return browser.post("/admin/accounts", data=data, follow_redirects=False)


def sign_in(app_browser, username, password):
    from fastapi.testclient import TestClient

    from tests.conftest import ORIGIN

    return TestClient(app_browser.app, headers=ORIGIN).post(
        "/sign-in", data={"username": username, "password": password}, follow_redirects=False
    )


def query(browser, statement, params=()):
    with browser.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def reset(browser, account_id, version="1"):
    return browser.post(
        f"/admin/accounts/{account_id}/reset-password",
        data={"version": version},
        follow_redirects=False,
    )


def history(browser, action):
    return query(
        browser,
        "SELECT by_account_id, account_id, detail FROM admin_history WHERE action = %s",
        (action,),
    )


# --- making an account ------------------------------------------------------------------------


def test_making_an_account_shows_its_temporary_password_once(marcus):
    response = make(marcus)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"

    page = text(marcus.get("/admin"))
    assert "Account made for Jordan Lee. Temporary password: " in page
    assert "Give it to them in person; they choose their own when they first sign in." in page
    password = TEMPORARY.search(page)[1]

    again = text(marcus.get("/admin"))
    assert password not in again
    assert "Account made for" not in again


def test_the_temporary_password_signs_in_and_asks_for_a_new_one(marcus):
    make(marcus)
    password = TEMPORARY.search(text(marcus.get("/admin")))[1]
    response = sign_in(marcus, "jlee", password)
    assert response.status_code == 303
    assert response.headers["location"] == "/password"


def test_the_new_account_is_listed_with_temporary_password(marcus):
    make(marcus, username="JLee")
    row = rows(text(marcus.get("/admin")))["Jordan Lee"]
    assert "Temporary password" in row
    assert "Never signed in" in row
    assert "<b>jlee</b>" in row
    assert ">Admin<" not in row


def test_an_account_can_be_made_an_admin(marcus):
    make(marcus, admin=True)
    assert ">Admin<" in rows(text(marcus.get("/admin")))["Jordan Lee"]


def test_making_an_account_is_recorded_once(marcus, shop):
    make(marcus)
    [[new_id]] = query(marcus, "SELECT id FROM staff_accounts WHERE username = 'jlee'")
    assert history(marcus, "account_created") == [(shop["Marcus"], new_id, {"as": "staff"})]


def test_the_password_reaches_only_the_admin_who_made_it(fresh_install, marcus, shop):
    response = make(marcus)
    ines = browser_for(fresh_install, shop["Ines"])
    assert "Account made for" not in text(ines.get("/admin"))
    page = text(marcus.get("/admin"))
    password = TEMPORARY.search(page)[1]
    assert password not in response.headers.get("location", "")
    assert all(password not in v for _, v in response.headers.items())


# --- mistakes on the new account form ---------------------------------------------------------


def test_mistakes_are_shown_beside_their_fields_as_in_the_mockup(marcus):
    response = make(marcus, name="", username="Dana")
    assert response.status_code == 422
    page = text(response)
    assert "Two values need fixing before the account can be made." in page
    assert "Enter the person's name; it is shown beside every change they make." in page
    assert "dana is already taken (Dana Whitfield). Try dana.w or a different name." in page
    assert '<form method="post" action="/admin/accounts"' in page
    assert 'value="Dana"' in page
    assert 'href="/admin?new"' not in page  # the form is open, so no New staff account button
    assert query(marcus, "SELECT count(*) FROM staff_accounts") == [(6,)]


def test_the_suggestion_uses_the_new_person_s_name(marcus):
    page = text(make(marcus, name="Dana Ortiz", username="dana"))
    assert "dana is already taken (Dana Whitfield). Try dana.o or a different name." in page


def test_the_suggestion_is_free_itself(fresh_install, marcus):
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute(
            "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
            " must_change_password) VALUES ('Dana Ortega', 'dana.o', 'x', false, false)"
        )
    page = text(make(marcus, name="Dana Ortiz", username="dana"))
    assert "Try dana2 or a different name." in page


@pytest.mark.parametrize(
    ("username", "shown"),
    [
        ("jordan lee", "Use letters, digits, dots and dashes only, no spaces: e.g. marcus.o"),
        ("", "Enter a username."),
    ],
)
def test_a_bad_username_is_named(marcus, username, shown):
    response = make(marcus, username=username)
    assert response.status_code == 422
    assert "One value needs fixing before the account can be made." in text(response)
    assert shown in text(response)


def test_two_admins_making_the_same_username_make_one_account(fresh_install, shop):
    admins = [browser_for(fresh_install, shop["Marcus"]), browser_for(fresh_install, shop["Ines"])]
    start_together = threading.Barrier(2)
    answers, errors = [], []

    def run(browser, name):
        try:
            start_together.wait()
            answers.append(make(browser, name=name, username="jpike2"))
        except Exception as error:  # reported below
            errors.append(error)

    threads = [
        threading.Thread(target=run, args=(browser, name))
        for browser, name in zip(admins, ("Jo Pike", "Jay Pike"), strict=True)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert sorted(answer.status_code for answer in answers) == [303, 422]
    loser = next(answer for answer in answers if answer.status_code == 422)
    assert "jpike2 is already taken (" in text(loser)
    assert query(
        fresh_install, "SELECT count(*) FROM staff_accounts WHERE username = 'jpike2'"
    ) == [(1,)]
    assert len(history(fresh_install, "account_created")) == 1


# --- resetting a password ---------------------------------------------------------------------


def test_a_reset_shows_the_new_temporary_password_once(fresh_install, marcus, shop):
    response = reset(marcus, shop["Dana"])
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
    page = text(marcus.get("/admin"))
    assert "New temporary password for Dana Whitfield: " in page
    assert "Their old password no longer works; they choose a new one when they sign in." in page
    password = TEMPORARY.search(page)[1]
    assert password not in text(marcus.get("/admin"))

    assert sign_in(fresh_install, "dana", TEST_PASSWORD).status_code == 422
    assert sign_in(fresh_install, "dana", password).headers["location"] == "/password"
    assert "Temporary password" in rows(text(marcus.get("/admin")))["Dana Whitfield"]


def test_a_reset_signs_the_person_out_everywhere(fresh_install, marcus, shop):
    counter_pc = browser_for(fresh_install, shop["Dana"])
    reset(marcus, shop["Dana"])
    assert query(
        fresh_install, "SELECT ended_reason FROM sessions WHERE account_id = %s", (shop["Dana"],)
    ) == [("password-reset",)]
    response = counter_pc.get("/")
    assert "An admin gave your account a new temporary password. Sign in with it." in text(response)


def test_a_reset_is_recorded_once(marcus, shop):
    reset(marcus, shop["Dana"])
    assert history(marcus, "password_reset") == [(shop["Marcus"], shop["Dana"], {})]


def test_a_reset_counts_as_a_change_by_that_admin(marcus, shop):
    reset(marcus, shop["Dana"])
    assert query(
        marcus, "SELECT version, changed_by FROM staff_accounts WHERE id = %s", (shop["Dana"],)
    ) == [(2, shop["Marcus"])]


def test_a_reset_from_a_stale_page_says_who_changed_it(fresh_install, marcus, shop):
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE staff_accounts SET version = 2, changed_by = %s, changed_at = %s WHERE id = %s",
            (shop["Ines"], datetime(2026, 11, 18, 20, 42, tzinfo=UTC), shop["Dana"]),
        )
    response = reset(marcus, shop["Dana"], version="1")
    assert response.headers["location"] == "/admin"
    page = text(marcus.get("/admin"))
    assert (
        "Dana Whitfield's account was changed by Inês Carvalho at 11/18/2026 2:42 PM while you "
        "were looking. Check it and try again."
    ) in page
    assert "New temporary password" not in page
    assert history(marcus, "password_reset") == []
    assert sign_in(fresh_install, "dana", TEST_PASSWORD).status_code == 303


def test_two_admins_resetting_at_once_make_one_password(fresh_install, shop):
    admins = [browser_for(fresh_install, shop["Marcus"]), browser_for(fresh_install, shop["Ines"])]
    start_together = threading.Barrier(2)
    errors = []

    def run(browser):
        try:
            start_together.wait()
            reset(browser, shop["Dana"], version="1")
        except Exception as error:  # reported below
            errors.append(error)

    threads = [threading.Thread(target=run, args=(browser,)) for browser in admins]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert len(history(fresh_install, "password_reset")) == 1
    pages = [text(browser.get("/admin")) for browser in admins]
    assert sum("New temporary password for Dana Whitfield" in page for page in pages) == 1
    assert sum("while you were looking" in page for page in pages) == 1


@pytest.mark.parametrize("who", ["Marcus", "Kelsey"], ids=["own account", "turned off"])
def test_a_reset_without_a_button_changes_nothing(marcus, shop, who):
    reset(marcus, shop[who])
    assert history(marcus, "password_reset") == []
    assert "New temporary password" not in text(marcus.get("/admin"))


def test_a_version_that_is_not_a_number_is_refused(marcus, shop):
    assert reset(marcus, shop["Dana"], version="x").status_code == 400


def test_a_username_taken_after_the_check_still_gives_the_form_error(fresh_install, shop):
    """The moment between the "is it free?" check and saving: the unique index decides."""
    from rollcall.accounts import admin, sessions, store
    from rollcall.db import transaction

    with transaction(fresh_install.app.state.pool) as conn:
        token = store.start_session(conn, shop["Marcus"])
    me = sessions.Staff(shop["Marcus"], "Marcus Oyelaran", "marcus.o", True, 1, token)

    errors = admin._make(
        fresh_install.app.state.pool, me, "Dana Ortiz", "dana", False, "hash", "pw-pw-pw-00"
    )

    assert errors == {
        "username": "dana is already taken (Dana Whitfield). Try dana.o or a different name."
    }
    assert history(fresh_install, "account_created") == []
