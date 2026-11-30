"""Archiving and restoring a customer (customers spec: Archiving and restoring a customer;
design.md decision 5). Being hidden from search is tested with search (task 5.2); the race with
checking a set in is tested with check-in (task 4.3)."""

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
def browser(signed_in_client, marcus):
    return signed_in_client(marcus)


@pytest.fixture
def renata(make_customer):
    return make_customer("Renata", "Kowalczyk")


def check_out(client, tire_set: int, day: date = date(2026, 4, 20)) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
            " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
            (day, tire_set),
        )


def archive_set(client, tire_set: int) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE tire_sets SET archived_at = now() WHERE id = %s", (tire_set,))


def customer_row(client, customer: int) -> tuple:
    with client.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT archived_at IS NOT NULL, version FROM customers WHERE id = %s", (customer,)
        ).fetchone()


def actions(history_rows, customer: int) -> list[tuple]:
    return [
        (action, by)
        for action, by, _, _ in history_rows(customer)
        if action in ("customer_archived", "customer_restored")
    ]


@pytest.fixture
def renata_all_out(client, renata, make_set):
    """Renata with two sets, both checked out."""
    for brand in ("Bridgestone Alenza", "Michelin X-Ice Snow"):
        check_out(client, make_set(renata, brand_model=brand, checked_in_on=date(2025, 11, 14)))
    return renata


# --- archiving ----------------------------------------------------------------------------------


def test_archiving_a_customer_whose_sets_are_all_out(client, browser, renata_all_out, history_rows):
    customer = renata_all_out
    response = browser.post(f"/customers/{customer}/archive", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/customers/{customer}"
    assert customer_row(client, customer) == (True, 2)
    assert actions(history_rows, customer) == [("customer_archived", "Marcus Oyelaran")]

    page = text(browser.get(f"/customers/{customer}"))
    assert "Hidden from search, with their tire sets." in page
    assert f'action="/customers/{customer}/restore"' in page
    assert "/check-in" not in page
    assert f"/customers/{customer}/sets/new" not in page
    assert "Archived the customer" in page


def test_a_customer_with_no_sets_can_be_archived(client, browser, renata):
    browser.post(f"/customers/{renata}/archive")
    assert customer_row(client, renata)[0] is True


def test_a_set_in_the_shop_stops_the_archive(
    client, browser, renata_all_out, make_set, history_rows
):
    customer = renata_all_out
    make_set(customer, checked_in_on=date(2026, 11, 1))
    assert f'action="/customers/{customer}/archive"' not in text(
        browser.get(f"/customers/{customer}")
    )

    response = browser.post(f"/customers/{customer}/archive")  # made by hand
    assert response.url.path == f"/customers/{customer}"
    assert "Check out every tire set before archiving Renata Kowalczyk." in text(response)
    assert customer_row(client, customer) == (False, 1)
    assert actions(history_rows, customer) == []


def test_pressing_archive_twice(
    client, browser, signed_in_client, dana, renata_all_out, history_rows
):
    customer = renata_all_out
    signed_in_client(dana).post(f"/customers/{customer}/archive")
    with client.app.state.pool.connection() as conn:
        [(at,)] = conn.execute(
            "SELECT at FROM inventory_history WHERE customer_id = %s"
            " AND action = 'customer_archived'",
            (customer,),
        ).fetchall()
    when = format_shop_time(at, client.app.state.settings.shop_timezone)

    response = browser.post(f"/customers/{customer}/archive")
    assert f"Already archived by Dana Whitfield at {when}." in text(response)
    assert actions(history_rows, customer) == [("customer_archived", "Dana Whitfield")]


def test_two_staff_archiving_at_the_same_moment(
    client, browser, signed_in_client, dana, make_customer, history_rows
):
    browsers = [browser, signed_in_client(dana)]
    for _ in range(20):
        customer = make_customer()
        start_together = threading.Barrier(2)
        answers, errors = [], []

        def archive(
            who, customer=customer, start_together=start_together, answers=answers, errors=errors
        ):
            try:
                start_together.wait()
                answers.append(who.post(f"/customers/{customer}/archive"))
            except Exception as error:  # reported below
                errors.append(error)

        threads = [threading.Thread(target=archive, args=(who,)) for who in browsers]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        assert sum("Already archived by" in text(answer) for answer in answers) == 1
        assert len(actions(history_rows, customer)) == 1


# --- restoring ----------------------------------------------------------------------------------


def test_restoring_brings_every_set_back_as_it_was(client, browser, renata, make_set, history_rows):
    kept_out = make_set(renata, brand_model="Bridgestone Alenza", checked_in_on=date(2025, 11, 1))
    check_out(client, kept_out)
    archived_alone = make_set(renata, brand_model="Nokian R5", checked_in_on=date(2024, 11, 1))
    check_out(client, archived_alone, date(2025, 4, 1))
    archive_set(client, archived_alone)
    browser.post(f"/customers/{renata}/archive")

    response = browser.post(f"/customers/{renata}/restore", follow_redirects=False)
    assert response.status_code == 303
    assert customer_row(client, renata) == (False, 3)
    assert actions(history_rows, renata) == [
        ("customer_archived", "Marcus Oyelaran"),
        ("customer_restored", "Marcus Oyelaran"),
    ]
    page = text(browser.get(f"/customers/{renata}"))
    assert f'href="/sets/{kept_out}/check-in"' in page  # out again, with Check in
    assert f"/sets/{archived_alone}/check-in" not in page  # still archived on its own
    assert "Hidden from search" not in page
    assert "Restored the customer" in page


def test_pressing_restore_twice(client, browser, signed_in_client, dana, renata, history_rows):
    browser.post(f"/customers/{renata}/archive")
    signed_in_client(dana).post(f"/customers/{renata}/restore")
    response = browser.post(f"/customers/{renata}/restore")
    assert "Already restored by Dana Whitfield at" in text(response)
    assert len(actions(history_rows, renata)) == 2


def test_restoring_a_customer_who_was_never_archived(client, browser, renata, history_rows):
    response = browser.post(f"/customers/{renata}/restore")
    assert "Renata Kowalczyk is not archived." in text(response)
    assert actions(history_rows, renata) == []


@pytest.mark.parametrize("action", ["archive", "restore"])
def test_an_unknown_customer(browser, action):
    assert browser.post(f"/customers/999999999/{action}").status_code == 404
