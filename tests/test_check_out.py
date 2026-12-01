"""Checking a set out (tire-inventory spec: Checking a set out; design.md decisions 5 and 8)."""

import html
import threading
from datetime import date

import pytest

from rollcall.web import format_shop_time


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def marcus(make_account):
    return make_account("Marcus Oyelaran")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


@pytest.fixture
def renata(make_customer):
    return make_customer("Renata", "Kowalczyk")


@pytest.fixture
def in_shop(renata, make_set):
    return make_set(renata, checked_in_on=date(2026, 11, 1), location="Rack B3", ro_number="48213")


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def shop_today(client) -> date:
    return query(client, "SELECT (now() AT TIME ZONE 'America/Chicago')::date")[0][0]


def check_outs(history_rows, customer: int) -> list[tuple]:
    return [
        (by, detail) for action, by, _, detail in history_rows(customer) if action == "checked_out"
    ]


def version(client, tire_set: int) -> int:
    return query(client, "SELECT version FROM tire_sets WHERE id = %s", (tire_set,))[0][0]


# --- checking out -------------------------------------------------------------------------------


def test_check_out_ends_the_stay_today_and_returns_to_the_set(
    client, browser, renata, in_shop, stay_rows, history_rows
):
    response = browser.post(
        f"/sets/{in_shop}/check-out", data={"back": f"/sets/{in_shop}"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/sets/{in_shop}"
    today = shop_today(client)
    assert stay_rows(in_shop) == [(date(2026, 11, 1), "48213", "Rack B3", today)]
    assert check_outs(history_rows, renata) == [("Dana Whitfield", {"date": today.isoformat()})]
    assert version(client, in_shop) == 2

    page = text(browser.get(f"/sets/{in_shop}"))
    assert "Checked out 225/60R17 Bridgestone Alenza." in page
    assert "With the customer" in page
    assert "Checked out" in text(browser.get(f"/customers/{renata}"))


@pytest.mark.parametrize(
    "back",
    ["/customers/{customer}", "/search?q=2256017&filter=in_shop&page=2"],
)
def test_check_out_returns_to_the_page_it_was_pressed_on(browser, renata, in_shop, back):
    back = back.format(customer=renata)
    response = browser.post(
        f"/sets/{in_shop}/check-out", data={"back": back}, follow_redirects=False
    )
    assert response.headers["location"] == back


def test_check_out_in_search_results_shows_the_message_on_the_same_search(
    client, browser, signed_in_client, marcus, in_shop
):
    """Found on the running stack (task 6.1): the search page never showed the message, which
    then turned up on the next set or customer page instead."""
    back = "/search?q=2256017&filter=in_shop"
    page = text(browser.post(f"/sets/{in_shop}/check-out", data={"back": back}))
    assert "Checked out 225/60R17 Bridgestone Alenza." in page
    assert "Checked out 225/60R17" not in text(browser.get(f"/sets/{in_shop}"))  # shown once

    refused = text(signed_in_client(marcus).post(f"/sets/{in_shop}/check-out", data={"back": back}))
    assert "Already checked out by Dana Whitfield at" in refused


@pytest.mark.parametrize("back", ["https://example.com/", "//example.com", "", "sets"])
def test_a_foreign_or_missing_back_leads_to_the_set(browser, in_shop, back):
    response = browser.post(
        f"/sets/{in_shop}/check-out", data={"back": back}, follow_redirects=False
    )
    assert response.headers["location"] == f"/sets/{in_shop}"


def test_an_edit_form_opened_before_the_check_out_is_refused(
    client, browser, signed_in_client, marcus, in_shop
):
    form = text(browser.get(f"/sets/{in_shop}/edit"))
    assert '<input type="hidden" name="version" value="1">' in form
    signed_in_client(marcus).post(f"/sets/{in_shop}/check-out", data={"back": "/"})
    edit = {
        "version": "1",
        "front_size": "225/60R17",
        "on_wheels": "wheels",
        "checked_in": "2026-11-01",
        "location": "Rack C2",
    }
    response = browser.post(f"/sets/{in_shop}", data=edit)
    assert response.status_code == 409
    assert "This set was changed by Marcus Oyelaran" in text(response)


# --- a set that is not in the shop --------------------------------------------------------------


def test_a_set_already_checked_out(
    client, browser, signed_in_client, marcus, renata, in_shop, stay_rows, history_rows
):
    signed_in_client(marcus).post(f"/sets/{in_shop}/check-out", data={"back": "/"})
    [(at,)] = query(
        client,
        "SELECT at FROM inventory_history WHERE tire_set_id = %s AND action = 'checked_out'",
        (in_shop,),
    )
    when = format_shop_time(at, client.app.state.settings.shop_timezone)

    response = browser.post(f"/sets/{in_shop}/check-out", data={"back": f"/customers/{renata}"})
    assert response.url.path == f"/sets/{in_shop}"  # the set as it now is
    assert f"Already checked out by Marcus Oyelaran at {when}." in text(response)
    assert len(stay_rows(in_shop)) == 1
    assert len(check_outs(history_rows, renata)) == 1
    assert version(client, in_shop) == 2


def test_an_unknown_set(browser):
    assert browser.post("/sets/999999999/check-out", data={"back": "/"}).status_code == 404


# --- two people at once -------------------------------------------------------------------------


def test_two_staff_pressing_check_out_at_the_same_moment(
    client, browser, signed_in_client, marcus, renata, make_set, history_rows
):
    browsers = [browser, signed_in_client(marcus)]

    def press(who, tire_set, start_together, answers, errors):
        try:
            start_together.wait()
            answers.append(who.post(f"/sets/{tire_set}/check-out", data={"back": "/"}))
        except Exception as error:  # reported below
            errors.append(error)

    for _ in range(20):
        tire_set = make_set(renata, checked_in_on=date(2026, 11, 1))
        start_together, answers, errors = threading.Barrier(2), [], []
        threads = [
            threading.Thread(target=press, args=(who, tire_set, start_together, answers, errors))
            for who in browsers
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        assert sum("Already checked out by" in text(answer) for answer in answers) == 1
        rows = [row for row in history_rows(renata) if row[2] == tire_set]
        assert [action for action, *_ in rows].count("checked_out") == 1
        assert query(
            client,
            "SELECT count(*) FROM stays WHERE tire_set_id = %s AND checked_out_on IS NOT NULL",
            (tire_set,),
        ) == [(1,)]
