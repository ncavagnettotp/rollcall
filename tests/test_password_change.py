"""Choosing a new password after signing in with a temporary one (accounts spec: Temporary
password replaced at first sign-in; add-accounts design.md decisions 5 and 9).
"""

import html
import re

import pytest

from rollcall.accounts import passwords, sessions

NEW = "my own new password"
CHOSEN = {"password": NEW, "password_again": NEW}


def text(response) -> str:
    return html.unescape(response.text)


def sign_in(browser, username, password):
    return browser.post(
        "/sign-in", data={"username": username, "password": password}, follow_redirects=False
    )


def query(browser, statement, params=()):
    with browser.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def shown_version(response) -> str:
    return re.search(r'<input type="hidden" name="version" value="(\d+)">', response.text)[1]


def choose(browser, values=CHOSEN):
    """Open the form, then save it with the version it showed."""
    version = shown_version(browser.get("/password"))
    return browser.post("/password", data=values | {"version": version}, follow_redirects=False)


@pytest.fixture
def jordan(make_account):
    return make_account("Jordan Pike", must_change_password=True)


@pytest.fixture
def browser(new_browser, jordan):
    browser = new_browser()
    assert sign_in(browser, jordan.username, jordan.password).status_code == 303
    return browser


# --- the form ---------------------------------------------------------------------------------


def test_signing_in_with_a_temporary_password_opens_the_form_by_name(new_browser, jordan):
    browser = new_browser()
    response = browser.get(sign_in(browser, jordan.username, jordan.password).headers["location"])
    assert response.status_code == 200
    page = text(response)
    assert "<title>Choose a new password" in page
    assert "You signed in, Jordan Pike, with a temporary password from an admin." in page
    assert '<form method="post" action="/password"' in page
    assert 'action="/sign-out"' in page


def test_every_other_page_leads_back_to_the_form(browser):
    response = browser.get("/", follow_redirects=False)
    assert response.headers["location"] == "/password"


def test_the_form_has_no_navigation(browser):
    assert ">Home</a>" not in browser.get("/password").text


def test_without_a_temporary_password_the_form_leads_to_the_start_page(
    make_account, signed_in_client
):
    """Changing one's own password otherwise is not part of this change."""
    dana = make_account("Dana Whitfield")
    browser = signed_in_client(dana)
    assert browser.get("/password", follow_redirects=False).headers["location"] == "/"
    response = browser.post("/password", data=CHOSEN | {"version": "1"}, follow_redirects=False)
    assert response.headers["location"] == "/"
    [(stored,)] = query(
        browser, "SELECT password_hash FROM staff_accounts WHERE id = %s", (dana.id,)
    )
    assert not passwords.verify_password(stored, NEW)


# --- saving -----------------------------------------------------------------------------------


def test_saving_leads_to_the_start_page(browser):
    response = choose(browser)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert browser.get("/", follow_redirects=False).status_code == 200


def test_the_new_password_works_and_the_temporary_one_no_longer_does(browser, jordan, new_browser):
    choose(browser)
    assert sign_in(new_browser(), jordan.username, jordan.password).status_code == 422
    with_new = sign_in(new_browser(), jordan.username, NEW)
    assert with_new.status_code == 303
    assert with_new.headers["location"] == "/"  # no longer asked to choose one


def test_saving_clears_the_flag_and_counts_as_a_change(browser, jordan):
    choose(browser)
    [(must_change, version, changed_by)] = query(
        browser,
        "SELECT must_change_password, version, changed_by FROM staff_accounts WHERE id = %s",
        (jordan.id,),
    )
    assert must_change is False
    assert version == 2
    assert changed_by == jordan.id


def test_history_records_they_chose_their_own_password(browser, jordan):
    choose(browser)
    rows = query(
        browser,
        "SELECT action, by_account_id, at FROM admin_history WHERE account_id = %s",
        (jordan.id,),
    )
    assert [(action, by) for action, by, _ in rows] == [("password_chosen", jordan.id)]
    assert rows[0][2] is not None


def test_saving_ends_the_other_sessions_and_keeps_this_one(browser, jordan, new_browser):
    phone = new_browser()
    sign_in(phone, jordan.username, jordan.password)

    choose(browser)

    assert len(query(browser, "SELECT 1 FROM sessions WHERE account_id = %s", (jordan.id,))) == 1
    assert browser.get("/", follow_redirects=False).status_code == 200
    assert phone.get("/", follow_redirects=False).headers["location"].startswith("/sign-in?")


# --- mistakes ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("values", "shown"),
    [
        ({"password": "short pw", "password_again": "short pw"}, ["this one has 8."]),
        (
            {"password": NEW, "password_again": "something else"},
            ["The two passwords are different."],
        ),
        ({"password": "", "password_again": ""}, ["Enter a password."]),
        (
            {"password": "short pw", "password_again": "other"},
            ["Use at least 12 characters; this one has 8.", "The two passwords are different."],
        ),
    ],
)
def test_mistakes_are_shown_beside_their_fields(browser, jordan, values, shown):
    response = choose(browser, values)
    assert response.status_code == 422
    page = text(response)
    for message in shown:
        assert message in page
    assert page.count('type="password" value=""') == 2
    if values["password"]:
        assert f'value="{values["password"]}"' not in page
    [(must_change,)] = query(
        browser, "SELECT must_change_password FROM staff_accounts WHERE id = %s", (jordan.id,)
    )
    assert must_change is True


def test_a_version_that_is_not_a_number_is_refused(browser):
    response = browser.post("/password", data=CHOSEN | {"version": "x"}, follow_redirects=False)
    assert response.status_code == 400


# --- two browsers -----------------------------------------------------------------------------


def test_after_one_browser_saves_the_others_submit_is_refused(browser, jordan, new_browser):
    other = new_browser()
    sign_in(other, jordan.username, jordan.password)
    version = shown_version(other.get("/password"))

    choose(browser)
    response = other.post(
        "/password",
        data={
            "password": "the other new one",
            "password_again": "the other new one",
            "version": version,
        },
        follow_redirects=False,
    )

    assert response.headers["location"].startswith("/sign-in")
    assert sign_in(new_browser(), jordan.username, "the other new one").status_code == 422
    assert sign_in(new_browser(), jordan.username, NEW).status_code == 303


def test_a_form_shown_before_a_change_is_refused_and_signs_out(browser, jordan):
    """Both browsers submitting at once: the second one's version no longer matches."""
    version = int(shown_version(browser.get("/password")))
    response = browser.post(
        "/password", data=CHOSEN | {"version": str(version - 1)}, follow_redirects=False
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/sign-in"
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith(sessions.COOKIE)
    )
    assert "Max-Age=0" in cookie
    assert query(browser, "SELECT 1 FROM sessions WHERE account_id = %s", (jordan.id,)) == []
    [(stored, must_change)] = query(
        browser,
        "SELECT password_hash, must_change_password FROM staff_accounts WHERE id = %s",
        (jordan.id,),
    )
    assert must_change is True
    assert not passwords.verify_password(stored, NEW)
