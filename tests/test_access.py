"""Who may open what (accounts spec: Pages need a signed-in staff account, Sessions and signing
out, Temporary password replaced at first sign-in; add-accounts design.md decisions 5 and 6).

Sign-in, setup, sign-out and the new-password page come in later tasks; until then their
addresses answer 404, and these tests check only that the access rules let them through.
"""

from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from rollcall.accounts import sessions
from rollcall.config import load_settings
from rollcall.main import create_app
from tests.conftest import ORIGIN, throwaway_database

FOUR_HUNDRED_DAYS = 400 * 24 * 60 * 60


def location(response) -> tuple[str, dict[str, list[str]]]:
    """The redirect's path and its query values."""
    parts = urlsplit(response.headers["location"])
    return parts.path, parse_qs(parts.query)


def app_settings(database_url, tmp_path, **extra):
    env = {
        "DATABASE_URL": database_url,
        "SECRET_KEY": "test-secret-" + "x" * 32,
        "SHOP_TIMEZONE": "America/Chicago",
        "DATA_DIR": str(tmp_path / "data"),
    }
    return load_settings(env | extra)


def session_rows(client, account_id) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT created_at, ended_reason FROM sessions WHERE account_id = %s", (account_id,)
        ).fetchall()


def run_sql(client, statement, params=()):
    with client.app.state.pool.connection() as conn:
        conn.execute(statement, params)


def session_cookie_header(response) -> str:
    cookies = [c for c in response.headers.get_list("set-cookie") if c.startswith(sessions.COOKIE)]
    assert len(cookies) == 1, cookies
    return cookies[0]


# --- a fresh install --------------------------------------------------------------------------


@pytest.fixture
def fresh_install(tmp_path):
    """Rollcall started on its own empty database: no staff accounts yet."""
    with (
        throwaway_database() as url,
        TestClient(create_app(app_settings(url, tmp_path)), headers=ORIGIN) as browser,
    ):
        yield browser


@pytest.mark.parametrize("path", ["/", "/admin", "/anything"])
def test_a_fresh_install_leads_every_page_to_setup(fresh_install, path):
    response = fresh_install.get(path, follow_redirects=False)
    assert response.status_code == 303
    assert location(response)[0] == "/setup"


def test_a_fresh_install_still_answers_the_health_check(fresh_install):
    assert fresh_install.get("/health").text == "ok"


# --- not signed in ----------------------------------------------------------------------------


@pytest.fixture
def with_accounts(client, make_account):
    make_account("Marcus Oyelaran", admin=True)
    client.cookies.clear()
    return client


def test_not_signed_in_goes_to_sign_in_and_comes_back(with_accounts):
    response = with_accounts.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert location(response) == ("/sign-in", {"next": ["/"]})


def test_the_return_address_keeps_its_query(with_accounts):
    response = with_accounts.get("/search?q=nokian&filter=in_shop", follow_redirects=False)
    assert location(response) == ("/sign-in", {"next": ["/search?q=nokian&filter=in_shop"]})


def test_an_unknown_cookie_counts_as_not_signed_in(with_accounts):
    with_accounts.cookies.set(sessions.COOKIE, "made-up-token")
    response = with_accounts.get("/", follow_redirects=False)
    assert location(response) == ("/sign-in", {"next": ["/"]})


@pytest.mark.parametrize("path", ["/health", "/static/app.css", "/static/vendor/VENDORED.txt"])
def test_some_addresses_are_open_to_everyone(with_accounts, path):
    assert with_accounts.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/sign-in", "/setup"])
def test_the_sign_in_and_setup_addresses_are_not_sent_to_sign_in(with_accounts, path):
    response = with_accounts.get(path, follow_redirects=False)
    assert not response.headers.get("location", "").startswith("/sign-in?")


def test_the_light_dark_switch_works_without_signing_in(with_accounts):
    response = with_accounts.post(
        "/theme", data={"mode": "dark", "next": "/"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert "rollcall_theme=dark" in response.headers["set-cookie"]


def test_the_mockup_gallery_is_open_when_it_is_on(database_url, tmp_path, make_account):
    make_account()
    settings = app_settings(database_url, tmp_path, MOCKUPS="on")
    with TestClient(create_app(settings), headers=ORIGIN) as browser:
        assert browser.get("/mockups").status_code == 200
        assert browser.get("/mockups/pages/admin/many-staff").status_code == 200


def test_a_partial_page_update_moves_the_whole_window_to_sign_in(with_accounts):
    response = with_accounts.get("/", headers={"HX-Request": "true"}, follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["HX-Redirect"].startswith("/sign-in?")


# --- forms from other sites -------------------------------------------------------------------


@pytest.fixture
def dana_browser(make_account, signed_in_client):
    return signed_in_client(make_account())


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://testserver.evil.example"},
        {"Origin": ""},
        {"Referer": "http://evil.example/page"},
    ],
    ids=["foreign", "null", "lookalike", "empty", "foreign-referer"],
)
def test_a_form_from_another_site_is_refused(dana_browser, headers):
    dana_browser.headers.pop("Origin", None)
    response = dana_browser.post(
        "/theme", data={"mode": "dark", "next": "/"}, headers=headers, follow_redirects=False
    )
    assert response.status_code == 403
    assert "rollcall_theme" not in response.headers.get("set-cookie", "")


def test_a_form_with_no_origin_and_no_referer_is_refused(dana_browser):
    dana_browser.headers.pop("Origin", None)
    response = dana_browser.post("/theme", data={"mode": "dark"}, follow_redirects=False)
    assert response.status_code == 403


def test_a_form_refused_for_its_origin_even_before_sign_in(with_accounts):
    with_accounts.headers.pop("Origin", None)
    response = with_accounts.post("/sign-in", data={"username": "x"}, follow_redirects=False)
    assert response.status_code == 403


def test_a_referer_from_rollcall_is_enough_without_an_origin(dana_browser):
    dana_browser.headers.pop("Origin", None)
    response = dana_browser.post(
        "/theme",
        data={"mode": "dark", "next": "/"},
        headers={"Referer": "http://testserver/search"},
        follow_redirects=False,
    )
    assert response.status_code == 303


# --- signed in --------------------------------------------------------------------------------


def test_a_signed_in_page_shows_who_and_sign_out(make_account, signed_in_client):
    browser = signed_in_client(make_account("Dana Whitfield"))
    response = browser.get("/")
    assert response.status_code == 200
    assert "Dana Whitfield" in response.text
    assert 'action="/sign-out"' in response.text
    assert ">Sign out</button>" in response.text


def test_signed_in_pages_are_not_kept_by_the_browser(dana_browser):
    assert dana_browser.get("/").headers["cache-control"] == "no-store"


def test_the_session_cookie_is_renewed_on_every_signed_in_page(dana_browser):
    cookie = session_cookie_header(dana_browser.get("/")).lower()
    assert f"max-age={FOUR_HUNDRED_DAYS}" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert "secure" not in cookie  # plain HTTP until add-operations


def test_the_session_cookie_is_secure_over_https(make_account, signed_in_client, new_browser):
    browser = signed_in_client(make_account(), new_browser(base_url="https://testserver"))
    browser.headers["Origin"] = "https://testserver"
    assert "secure" in session_cookie_header(browser.get("/")).lower()


def test_a_session_has_no_time_limit(client, make_account, signed_in_client):
    account = make_account()
    browser = signed_in_client(account)
    run_sql(
        client,
        "UPDATE sessions SET created_at = now() - interval '400 days' WHERE account_id = %s",
        (account.id,),
    )
    assert browser.get("/").status_code == 200


def test_using_rollcall_writes_nothing_to_the_session(client, make_account, signed_in_client):
    account = make_account()
    browser = signed_in_client(account)
    before = session_rows(client, account.id)
    browser.get("/")
    browser.get("/")
    assert session_rows(client, account.id) == before


def test_signing_in_in_one_browser_leaves_the_other_alone(make_account, signed_in_client):
    account = make_account()
    counter_pc = signed_in_client(account)
    phone = signed_in_client(account)
    assert counter_pc.cookies[sessions.COOKIE] != phone.cookies[sessions.COOKIE]
    assert counter_pc.get("/").status_code == 200
    assert phone.get("/").status_code == 200


def test_only_a_hash_of_the_cookie_is_stored(client, make_account, signed_in_client):
    import hashlib

    account = make_account()
    token = signed_in_client(account).cookies[sessions.COOKIE]
    with client.app.state.pool.connection() as conn:
        [(stored,)] = conn.execute(
            "SELECT token_hash FROM sessions WHERE account_id = %s", (account.id,)
        ).fetchall()
    assert bytes(stored) == hashlib.sha256(token.encode()).digest()
    assert token.encode() not in bytes(stored)
    assert len(token) >= 43  # 32 random bytes


# --- sessions an admin ended ------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["turned-off", "password-reset"])
def test_an_ended_session_is_signed_out_with_the_reason(
    client, make_account, signed_in_client, reason
):
    account = make_account()
    browser = signed_in_client(account)
    run_sql(
        client, "UPDATE sessions SET ended_reason = %s WHERE account_id = %s", (reason, account.id)
    )
    response = browser.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert location(response) == ("/sign-in", {"next": ["/"], "reason": [reason]})
    assert "max-age=0" in session_cookie_header(response).lower()
    assert session_rows(client, account.id) == []


def test_a_form_from_an_ended_session_never_reaches_the_page(
    client, make_account, signed_in_client
):
    """Review focus: a turned-off staff member who is still signed in. The post is answered
    with the sign-in page before any page code runs (here "/", which would otherwise answer
    405), so nothing it carries can be saved."""
    account = make_account()
    browser = signed_in_client(account)
    run_sql(
        client,
        "UPDATE sessions SET ended_reason = 'turned-off' WHERE account_id = %s",
        (account.id,),
    )
    response = browser.post("/", data={"anything": "x"}, follow_redirects=False)
    assert response.status_code == 303
    assert location(response)[1]["reason"] == ["turned-off"]


def test_a_signed_in_post_does_reach_the_page(dana_browser):
    """The other side of the test above: with a live session the same post gets to the app."""
    assert dana_browser.post("/", data={"anything": "x"}, follow_redirects=False).status_code == 405


def test_a_turned_off_account_is_signed_out_even_if_its_session_was_not_ended(
    client, make_account, signed_in_client
):
    account = make_account()
    browser = signed_in_client(account)
    run_sql(client, "UPDATE staff_accounts SET active = false WHERE id = %s", (account.id,))
    response = browser.get("/", follow_redirects=False)
    assert location(response)[1]["reason"] == ["turned-off"]
    assert session_rows(client, account.id) == []


# --- still on a temporary password ------------------------------------------------------------


@pytest.fixture
def jordan_browser(make_account, signed_in_client):
    return signed_in_client(make_account("Jordan Pike", must_change_password=True))


@pytest.mark.parametrize("path", ["/", "/admin", "/search"])
def test_a_temporary_password_leads_to_choosing_a_new_one(jordan_browser, path):
    response = jordan_browser.get(path, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/password"


def test_a_temporary_password_moves_a_partial_update_to_choosing_one(jordan_browser):
    response = jordan_browser.get("/", headers={"HX-Request": "true"}, follow_redirects=False)
    assert response.headers["HX-Redirect"] == "/password"


@pytest.mark.parametrize(("method", "path"), [("get", "/password"), ("post", "/sign-out")])
def test_with_a_temporary_password_one_can_still_choose_it_or_sign_out(
    jordan_browser, method, path
):
    response = getattr(jordan_browser, method)(path, follow_redirects=False)
    assert response.headers.get("location") != "/password"
    assert not response.headers.get("location", "").startswith("/sign-in?")


def test_database_errors_in_the_access_check_get_the_error_page(
    client, make_account, signed_in_client
):
    """The access check sits inside the error handler: a failure there is the usual error page
    with a reference code, never a stack trace."""
    browser = signed_in_client(make_account())
    original = client.app.state.pool

    class Broken:
        def connection(self):
            raise psycopg.OperationalError("connection to 10.0.0.9 failed: secret detail")

    client.app.state.pool = Broken()
    try:
        broken_browser = TestClient(client.app, headers=ORIGIN, raise_server_exceptions=False)
        broken_browser.cookies.set(sessions.COOKIE, browser.cookies[sessions.COOKIE])
        response = broken_browser.get("/")
    finally:
        client.app.state.pool = original
    assert response.status_code == 500
    assert "secret detail" not in response.text
    assert "E-" in response.text
