"""Signing in and out (accounts spec: Sign in, Repeated failed sign-ins are slowed, Sessions and
signing out; add-accounts design.md decisions 3, 5 and 8).
"""

import hashlib
import html
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from rollcall.accounts import passwords, sessions

WRONG = "That username and password don't match. Check both and try again."
TURNED_OFF = (
    "This account is turned off, so it can't sign in. An admin can turn it back on in Admin "
    "settings."
)
TOO_MANY = (
    "Too many tries for this username. Wait 15 minutes, or ask an admin to give you a new "
    "temporary password."
)


def text(response) -> str:
    return html.unescape(response.text)


def sign_in(browser, username, password, address="/sign-in"):
    return browser.post(
        address, data={"username": username, "password": password}, follow_redirects=False
    )


def query(client, statement, params=()):
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def session_cookie(response) -> str | None:
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(sessions.COOKIE + "="):
            return header
    return None


def fail(browser, username, times):
    for _ in range(times):
        assert sign_in(browser, username, "not the password").status_code == 422


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(client, make_account, new_browser):
    make_account()  # an account exists, so the sign-in page is open, not setup
    return new_browser()


# --- the page ---------------------------------------------------------------------------------


def test_the_sign_in_page_shows_the_form(browser):
    response = browser.get("/sign-in")
    assert response.status_code == 200
    page = text(response)
    assert "<title>Sign in" in page
    assert '<form method="post" action="/sign-in"' in page
    assert 'name="username"' in page and 'name="password"' in page
    assert ">Home</a>" not in page  # no navigation before signing in


def test_the_form_keeps_the_page_asked_for(browser):
    page = browser.get("/sign-in?next=/admin").text
    assert 'action="/sign-in?next=%2Fadmin"' in page


def test_a_fresh_install_sends_sign_in_to_setup(fresh_install):
    response = fresh_install.get("/sign-in", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/setup"


@pytest.mark.parametrize(
    ("reason", "shown"),
    [
        ("signed-out", "Signed out."),
        ("turned-off", "Your account was turned off by an admin."),
        (
            "password-reset",
            "An admin gave your account a new temporary password. Sign in with it.",
        ),
    ],
)
def test_the_reason_picks_a_fixed_message(browser, reason, shown):
    assert shown in text(browser.get(f"/sign-in?reason={reason}"))


def test_an_unknown_reason_shows_nothing_typed_into_the_address(browser):
    page = browser.get("/sign-in?reason=<b>hello</b>").text
    assert '<div id="messages" aria-live="polite"></div>' in page
    assert "<b>hello" not in page


# --- a right sign-in --------------------------------------------------------------------------


def test_a_right_sign_in_starts_a_session_and_opens_the_start_page(browser, dana):
    before = datetime.now(UTC)
    response = sign_in(browser, dana.username, dana.password)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = session_cookie(response)
    assert cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    [(last_signed_in,)] = query(
        browser, "SELECT last_signed_in_at FROM staff_accounts WHERE id = %s", (dana.id,)
    )
    assert last_signed_in >= before - timedelta(seconds=1)

    start = browser.get("/")
    assert start.status_code == 200
    assert "Dana Whitfield" in text(start)


def test_usernames_ignore_case_and_spaces(browser, make_account):
    marcus = make_account("Marcus Oyelaran", f"marcus.{uuid.uuid4().hex[:6]}")
    response = sign_in(browser, "  " + marcus.username.upper() + " ", marcus.password)
    assert response.status_code == 303
    assert browser.get("/").status_code == 200


def test_signing_in_returns_to_the_page_asked_for(browser, dana):
    asked = browser.get("/admin", follow_redirects=False)
    sign_in_address = asked.headers["location"]
    assert sign_in_address == "/sign-in?next=%2Fadmin"
    response = sign_in(browser, dana.username, dana.password, sign_in_address)
    assert response.headers["location"] == "/admin"


@pytest.mark.parametrize("outside", ["//example.com", "https://example.com", "/\\example.com"])
def test_a_return_address_outside_rollcall_leads_to_the_start_page(browser, dana, outside):
    response = sign_in(browser, dana.username, dana.password, f"/sign-in?next={outside}")
    assert response.headers["location"] == "/"


def test_a_temporary_password_leads_straight_to_choosing_a_new_one(browser, make_account):
    jordan = make_account("Jordan Pike", must_change_password=True)
    response = sign_in(browser, jordan.username, jordan.password, "/sign-in?next=/admin")
    assert response.status_code == 303
    assert response.headers["location"] == "/password"


def test_the_session_table_holds_the_hash_of_the_cookie(browser, dana):
    sign_in(browser, dana.username, dana.password)
    token = browser.cookies.get(sessions.COOKIE)
    [(stored,)] = query(
        browser, "SELECT token_hash FROM sessions WHERE account_id = %s", (dana.id,)
    )
    assert bytes(stored) == hashlib.sha256(token.encode()).digest()
    assert token.encode() not in bytes(stored)


def test_signing_in_again_in_the_same_browser_ends_its_old_session(browser, dana, make_account):
    sign_in(browser, dana.username, dana.password)
    old_token = browser.cookies.get(sessions.COOKIE)
    kofi = make_account("Kofi Mensah")
    sign_in(browser, kofi.username, kofi.password)
    assert query(browser, "SELECT 1 FROM sessions WHERE account_id = %s", (dana.id,)) == []
    assert browser.cookies.get(sessions.COOKIE) != old_token


def test_an_old_weak_hash_is_upgraded_at_sign_in(browser, dana):
    from argon2 import PasswordHasher

    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(dana.password)
    with browser.app.state.pool.connection() as conn:
        conn.execute("UPDATE staff_accounts SET password_hash = %s WHERE id = %s", (weak, dana.id))
    assert sign_in(browser, dana.username, dana.password).status_code == 303
    [(stored,)] = query(
        browser, "SELECT password_hash FROM staff_accounts WHERE id = %s", (dana.id,)
    )
    assert stored != weak
    assert not passwords.needs_rehash(stored)
    assert passwords.verify_password(stored, dana.password)


# --- wrong details ----------------------------------------------------------------------------


def test_a_wrong_password_keeps_the_username_and_empties_the_password(browser, dana):
    response = sign_in(browser, dana.username, "not her password")
    assert response.status_code == 422
    page = text(response)
    assert WRONG in page
    assert f'value="{dana.username}"' in page
    assert 'type="password" value=""' in page
    assert "not her password" not in page
    assert session_cookie(response) is None


def test_an_unknown_username_gets_the_same_answer(browser, dana):
    wrong_password = sign_in(browser, dana.username, "not her password")
    unknown = sign_in(browser, "nobody-" + uuid.uuid4().hex[:8], "any password at all")
    assert unknown.status_code == wrong_password.status_code == 422
    assert WRONG in text(unknown)


def test_an_unknown_username_still_checks_a_password(browser, monkeypatch):
    """So it takes as long as a wrong password and the answer's timing gives nothing away."""
    checked = []
    real = passwords.verify_unknown_account
    monkeypatch.setattr(
        passwords, "verify_unknown_account", lambda pw: checked.append(pw) or real(pw)
    )
    sign_in(browser, "nobody-" + uuid.uuid4().hex[:8], "any password at all")
    assert checked == ["any password at all"]


def test_a_turned_off_account_with_a_wrong_password_gets_the_general_message(browser, make_account):
    kelsey = make_account("Kelsey Pike", active=False)
    response = sign_in(browser, kelsey.username, "not her password")
    assert WRONG in text(response)
    assert "turned off" not in text(response)


def test_a_turned_off_account_with_the_right_password_is_told_so(browser, make_account):
    kelsey = make_account("Kelsey Pike", active=False)
    response = sign_in(browser, kelsey.username, kelsey.password)
    assert response.status_code == 422
    assert TURNED_OFF in text(response)
    assert session_cookie(response) is None


# --- too many tries ---------------------------------------------------------------------------


def test_ten_failures_refuse_even_the_right_password(browser, dana):
    fail(browser, dana.username, 10)
    response = sign_in(browser, dana.username, dana.password)
    assert response.status_code == 422
    assert TOO_MANY in text(response)
    assert session_cookie(response) is None


def test_nine_failures_still_let_the_right_password_in(browser, dana):
    fail(browser, dana.username, 9)
    assert sign_in(browser, dana.username, dana.password).status_code == 303


def test_unknown_usernames_are_slowed_the_same_way(browser):
    nobody = "nobody-" + uuid.uuid4().hex[:8]
    fail(browser, nobody, 10)
    assert TOO_MANY in text(sign_in(browser, nobody, "any password at all"))


def test_failures_are_counted_ignoring_case(browser, dana):
    fail(browser, dana.username.upper(), 10)
    assert TOO_MANY in text(sign_in(browser, dana.username, dana.password))


def test_failures_older_than_15_minutes_do_not_count(browser, dana):
    fail(browser, dana.username, 10)
    with browser.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE sign_in_failures SET at = now() - interval '16 minutes' WHERE username = %s",
            (dana.username,),
        )
    assert sign_in(browser, dana.username, dana.password).status_code == 303


def test_a_good_sign_in_clears_the_count(browser, dana):
    fail(browser, dana.username, 9)
    assert sign_in(browser, dana.username, dana.password).status_code == 303
    assert (
        query(browser, "SELECT 1 FROM sign_in_failures WHERE username = %s", (dana.username,)) == []
    )
    fail(browser, dana.username, 9)
    assert sign_in(browser, dana.username, dana.password).status_code == 303


def test_a_refused_try_is_not_counted_again(browser, dana):
    """More tries during the wait don't make it longer."""
    fail(browser, dana.username, 10)
    sign_in(browser, dana.username, "still wrong")
    [(count,)] = query(
        browser, "SELECT count(*) FROM sign_in_failures WHERE username = %s", (dana.username,)
    )
    assert count == 10


# --- signing out ------------------------------------------------------------------------------


def test_sign_out_ends_the_session_and_says_so(browser, dana):
    sign_in(browser, dana.username, dana.password)

    response = browser.post("/sign-out", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/sign-in?reason=signed-out"
    assert "Max-Age=0" in session_cookie(response)  # the browser forgets the cookie
    assert "Signed out." in text(browser.get(response.headers["location"]))

    assert query(browser, "SELECT 1 FROM sessions WHERE account_id = %s", (dana.id,)) == []
    again = browser.get("/", follow_redirects=False)
    assert again.headers["location"].startswith("/sign-in?")


def test_the_old_cookie_no_longer_works(browser, dana, new_browser):
    sign_in(browser, dana.username, dana.password)
    old_token = browser.cookies.get(sessions.COOKIE)
    browser.post("/sign-out")
    thief = new_browser()
    thief.cookies.set(sessions.COOKIE, old_token)
    assert thief.get("/", follow_redirects=False).headers["location"].startswith("/sign-in?")


def test_signing_out_in_one_browser_leaves_the_other_signed_in(browser, dana, new_browser):
    counter_pc, phone = browser, new_browser()
    sign_in(counter_pc, dana.username, dana.password)
    sign_in(phone, dana.username, dana.password)

    phone.post("/sign-out")

    assert phone.get("/", follow_redirects=False).status_code == 303
    assert counter_pc.get("/", follow_redirects=False).status_code == 200


# --- passwords never leak ---------------------------------------------------------------------


def test_no_page_or_log_line_contains_a_password(browser, make_account, caplog):
    caplog.set_level(logging.DEBUG)
    secret = "never-show-this-" + uuid.uuid4().hex
    wrong = "also-never-show-" + uuid.uuid4().hex
    lee = make_account("Lee Tran", password=secret)
    turned_off = make_account("Sam Ortiz", password=secret, active=False)

    responses = [
        sign_in(browser, lee.username, wrong),
        sign_in(browser, "nobody-" + uuid.uuid4().hex[:8], wrong),
        sign_in(browser, turned_off.username, secret),
        sign_in(browser, lee.username, secret),
        browser.get("/"),
        browser.post("/sign-out"),
    ]
    for response in responses:
        assert secret not in response.text and wrong not in response.text
        assert all(secret not in v and wrong not in v for _, v in response.headers.items())
    for record in caplog.records:
        assert secret not in record.getMessage() and wrong not in record.getMessage()
