"""Checking a set in (tire-inventory spec: Checking a set in; design.md decisions 2, 5 and 8)."""

import html
import threading
from dataclasses import replace
from datetime import date, timedelta

import psycopg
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


def run(client, statement: str, params=()) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(statement, params)


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def shop_today(client) -> date:
    return query(client, "SELECT (now() AT TIME ZONE 'America/Chicago')::date")[0][0]


def out_since(client, tire_set: int, day: date) -> None:
    run(
        client,
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
        " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (day, tire_set),
    )


@pytest.fixture
def out(client, renata, make_set):
    """Renata's Alenza set: in from 11/14/2025 (Rack A1, RO 46872), out since 4/20/2026."""
    tire_set = make_set(
        renata, checked_in_on=date(2025, 11, 14), location="Rack A1", ro_number="46872"
    )
    out_since(client, tire_set, date(2026, 4, 20))
    return tire_set


def check_ins(history_rows, customer: int) -> list[tuple]:
    return [
        (by, detail) for action, by, _, detail in history_rows(customer) if action == "checked_in"
    ]


def form(client, **changes) -> dict:
    return {
        "checked_in": shop_today(client).isoformat(),
        "ro_number": "48213",
        "location": "Rack B3",
    } | changes


# --- the step -----------------------------------------------------------------------------------


def test_the_check_in_step_opens_with_today(client, browser, out):
    response = browser.get(f"/sets/{out}/check-in")
    assert response.status_code == 200
    page = text(response)
    assert "<title>225/60R17 Bridgestone Alenza" in page
    assert f'<form method="post" action="/sets/{out}/check-in">' in page
    assert f'name="checked_in" type="date" value="{shop_today(client)}"' in page
    assert f'<a href="/sets/{out}" class="rc-link-button">Cancel</a>' in page


# --- checking in --------------------------------------------------------------------------------


def test_check_in_starts_a_new_stay_and_keeps_the_earlier_one(
    client, browser, renata, out, stay_rows, history_rows
):
    response = browser.post(f"/sets/{out}/check-in", data=form(client), follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/sets/{out}"
    today = shop_today(client)
    assert stay_rows(out) == [
        (date(2025, 11, 14), "46872", "Rack A1", date(2026, 4, 20)),
        (today, "48213", "Rack B3", None),
    ]
    assert check_ins(history_rows, renata)[-1] == (
        "Dana Whitfield",
        {"date": today.isoformat(), "ro_number": "48213", "location": "Rack B3"},
    )
    assert query(client, "SELECT version FROM tire_sets WHERE id = %s", (out,)) == [(2,)]

    page = text(browser.get(f"/sets/{out}"))
    assert "Checked in. Rack B3, RO 48213." in page
    assert "2 stays" in page
    assert "Checked in at Rack B3, RO 48213" in text(browser.get(f"/customers/{renata}"))


def test_the_day_the_last_stay_ended_is_allowed(client, browser, out, stay_rows):
    browser.post(f"/sets/{out}/check-in", data=form(client, checked_in="2026-04-20"))
    assert stay_rows(out)[-1][0] == date(2026, 4, 20)


@pytest.mark.parametrize(
    ("location", "ro_number", "message"),
    [("", "48213", "Checked in. RO 48213."), ("", "", "Checked in.")],
)
def test_the_message_leaves_out_what_is_missing(client, browser, out, location, ro_number, message):
    response = browser.post(
        f"/sets/{out}/check-in", data=form(client, location=location, ro_number=ro_number)
    )
    assert message in text(response)


# --- mistakes -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "message"),
    [
        ("tomorrow", "The date can't be after today."),
        ("2026-04-19", "Use 4/20/2026 or later: the set was checked out that day."),
        ("", "Enter a date."),
    ],
)
def test_dates_out_of_range(client, browser, out, stay_rows, day, message):
    if day == "tomorrow":
        day = (shop_today(client) + timedelta(days=1)).isoformat()
    response = browser.post(f"/sets/{out}/check-in", data=form(client, checked_in=day))
    assert response.status_code == 422
    page = text(response)
    assert message in page
    assert "One value needs fixing before the set can be checked in." in page
    assert 'value="Rack B3"' in page  # what was typed is kept
    assert len(stay_rows(out)) == 1


# --- refused ------------------------------------------------------------------------------------


def test_a_set_already_in_the_shop(
    client, browser, signed_in_client, marcus, renata, out, history_rows
):
    signed_in_client(marcus).post(f"/sets/{out}/check-in", data=form(client))
    [(at,)] = query(
        client,
        "SELECT max(at) FROM inventory_history WHERE tire_set_id = %s AND action = 'checked_in'",
        (out,),
    )
    when = format_shop_time(at, client.app.state.settings.shop_timezone)
    already = f"Already checked in by Marcus Oyelaran at {when}."

    opened = browser.get(f"/sets/{out}/check-in")
    assert opened.url.path == f"/sets/{out}"
    assert already in text(opened)

    posted = browser.post(f"/sets/{out}/check-in", data=form(client, location="Rack C2"))
    assert posted.url.path == f"/sets/{out}"
    assert already in text(posted)
    assert len(check_ins(history_rows, renata)) == 2  # the first stay's, and Marcus's


def test_an_archived_set(client, browser, out, stay_rows):
    run(client, "UPDATE tire_sets SET archived_at = now() WHERE id = %s", (out,))
    for response in (
        browser.get(f"/sets/{out}/check-in"),
        browser.post(f"/sets/{out}/check-in", data=form(client)),
    ):
        assert response.url.path == f"/sets/{out}"
        assert "This set is archived. Restore it first." in text(response)
    assert len(stay_rows(out)) == 1


def test_a_set_of_an_archived_customer(client, browser, renata, out, stay_rows):
    run(client, "UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    response = browser.post(f"/sets/{out}/check-in", data=form(client))
    assert "Renata Kowalczyk is archived. Restore the customer first." in text(response)
    assert len(stay_rows(out)) == 1


@pytest.mark.parametrize("method", ["get", "post"])
def test_an_unknown_set(client, browser, method):
    if method == "get":
        response = browser.get("/sets/999999999/check-in")
    else:
        response = browser.post("/sets/999999999/check-in", data=form(client))
    assert response.status_code == 404


# --- two people at once, and the database's own guard -------------------------------------------


def test_two_staff_checking_in_at_the_same_moment(
    client, browser, signed_in_client, marcus, renata, make_set, history_rows
):
    browsers = [browser, signed_in_client(marcus)]

    def press(who, tire_set, start_together, answers, errors):
        try:
            start_together.wait()
            answers.append(who.post(f"/sets/{tire_set}/check-in", data=form(client)))
        except Exception as error:  # reported below
            errors.append(error)

    for _ in range(20):
        tire_set = make_set(renata, checked_in_on=date(2025, 11, 1))
        out_since(client, tire_set, date(2026, 4, 1))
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
        assert sum("Already checked in by" in text(answer) for answer in answers) == 1
        rows = [row for row in history_rows(renata) if row[2] == tire_set]
        assert [action for action, *_ in rows].count("checked_in") == 2  # first stay + one
        assert query(client, "SELECT count(*) FROM stays WHERE tire_set_id = %s", (tire_set,)) == [
            (2,)
        ]


def test_the_database_refuses_a_second_open_stay_whatever_the_code_does(
    client, renata, out, fixture_staff
):
    from rollcall.inventory import rules, store

    stay = rules.StayValues(date(2026, 11, 1), None, None)
    with client.app.state.pool.connection() as conn:
        with conn.transaction():
            store.start_stay(conn, renata, out, stay, by=fixture_staff.id)
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            store.start_stay(conn, renata, out, stay, by=fixture_staff.id)


def test_a_check_in_past_a_stale_lock_is_refused_as_already_checked_in(
    client, browser, signed_in_client, marcus, out, stay_rows, monkeypatch
):
    """If the code ever saw the set as out when it is in (a stale read), the unique index stops
    the second open stay, and the person sees the same "Already checked in" as after a race."""
    from rollcall.inventory import store

    signed_in_client(marcus).post(f"/sets/{out}/check-in", data=form(client))
    real_lock = store.lock_tire_set
    monkeypatch.setattr(
        store,
        "lock_tire_set",
        lambda conn, tire_set_id: replace(real_lock(conn, tire_set_id), open_stay=None),
    )
    response = browser.post(f"/sets/{out}/check-in", data=form(client, location="Rack C2"))
    assert response.url.path == f"/sets/{out}"
    assert "Already checked in by Marcus Oyelaran" in text(response)
    assert [row[2] for row in stay_rows(out)] == ["Rack A1", "Rack B3"]
