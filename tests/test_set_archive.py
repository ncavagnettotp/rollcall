"""Archiving and restoring a set, and archiving a customer while one of their sets is being
checked in (tire-inventory spec: Archiving and restoring a set; customers spec: Archiving and
restoring a customer, scenario "Archive and check in at the same moment"; design.md decision 5).
"""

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


def run(client, statement: str, params=()) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(statement, params)


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def out_since(client, tire_set: int, day: date = date(2026, 4, 20)) -> None:
    run(
        client,
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
        " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (day, tire_set),
    )


@pytest.fixture
def out(client, renata, make_set):
    tire_set = make_set(renata, checked_in_on=date(2025, 11, 14), location="Rack A1")
    out_since(client, tire_set)
    return tire_set


def set_state(client, tire_set: int) -> tuple:
    return query(
        client,
        "SELECT archived_at IS NOT NULL, version FROM tire_sets WHERE id = %s",
        (tire_set,),
    )[0]


def archive_rows(history_rows, customer: int) -> list[tuple]:
    return [
        (action, by)
        for action, by, _, _ in history_rows(customer)
        if action in ("set_archived", "set_restored")
    ]


# --- archiving ----------------------------------------------------------------------------------


def test_archiving_a_set_that_is_out(client, browser, renata, out, stay_rows, history_rows):
    response = browser.post(f"/sets/{out}/archive", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/sets/{out}"
    assert set_state(client, out) == (True, 2)
    assert archive_rows(history_rows, renata) == [("set_archived", "Marcus Oyelaran")]
    assert len(stay_rows(out)) == 1

    page = text(browser.get(f"/sets/{out}"))
    assert "Hidden from search." in page
    assert f'action="/sets/{out}/restore"' in page
    customer = text(browser.get(f"/customers/{renata}"))
    assert "Archived the set" in customer
    assert f"/sets/{out}/check-in" not in customer  # listed under Archived, no button


def test_a_set_in_the_shop_can_not_be_archived(client, browser, renata, make_set, history_rows):
    in_shop = make_set(renata, checked_in_on=date(2026, 11, 1))
    response = browser.post(f"/sets/{in_shop}/archive")
    assert response.url.path == f"/sets/{in_shop}"
    assert "Check the set out before archiving it." in text(response)
    assert set_state(client, in_shop) == (False, 1)
    assert archive_rows(history_rows, renata) == []


def test_pressing_archive_twice(client, browser, signed_in_client, dana, renata, out, history_rows):
    signed_in_client(dana).post(f"/sets/{out}/archive")
    [(at,)] = query(
        client,
        "SELECT at FROM inventory_history WHERE tire_set_id = %s AND action = 'set_archived'",
        (out,),
    )
    when = format_shop_time(at, client.app.state.settings.shop_timezone)
    response = browser.post(f"/sets/{out}/archive")
    assert f"Already archived by Dana Whitfield at {when}." in text(response)
    assert archive_rows(history_rows, renata) == [("set_archived", "Dana Whitfield")]


def test_two_staff_archiving_at_the_same_moment(
    client, browser, signed_in_client, dana, renata, make_set, history_rows
):
    browsers = [browser, signed_in_client(dana)]

    def press(who, tire_set, start_together, answers, errors):
        try:
            start_together.wait()
            answers.append(who.post(f"/sets/{tire_set}/archive"))
        except Exception as error:  # reported below
            errors.append(error)

    for _ in range(20):
        tire_set = make_set(renata, checked_in_on=date(2025, 11, 1))
        out_since(client, tire_set)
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
        assert sum("Already archived by" in text(answer) for answer in answers) == 1
        rows = [row for row in history_rows(renata) if row[2] == tire_set]
        assert [action for action, *_ in rows].count("set_archived") == 1


# --- restoring ----------------------------------------------------------------------------------


def test_restoring_makes_the_set_out_again_with_its_stays(
    client, browser, renata, out, stay_rows, history_rows
):
    stays = stay_rows(out)
    browser.post(f"/sets/{out}/archive")
    response = browser.post(f"/sets/{out}/restore", follow_redirects=False)
    assert response.status_code == 303
    assert set_state(client, out) == (False, 3)
    assert stay_rows(out) == stays
    assert archive_rows(history_rows, renata) == [
        ("set_archived", "Marcus Oyelaran"),
        ("set_restored", "Marcus Oyelaran"),
    ]
    page = text(browser.get(f"/sets/{out}"))
    assert "With the customer" in page
    assert f'href="/sets/{out}/check-in"' in page
    assert "Restored the set" in text(browser.get(f"/customers/{renata}"))


def test_restoring_under_an_archived_customer_is_refused(
    client, browser, renata, out, history_rows
):
    browser.post(f"/sets/{out}/archive")
    browser.post(f"/customers/{renata}/archive")
    response = browser.post(f"/sets/{out}/restore")
    assert "Renata Kowalczyk is archived. Restore the customer first." in text(response)
    assert set_state(client, out)[0] is True
    assert archive_rows(history_rows, renata) == [("set_archived", "Marcus Oyelaran")]


def test_pressing_restore_twice_or_on_a_set_never_archived(
    client, browser, signed_in_client, dana, out
):
    assert "This set is not archived." in text(browser.post(f"/sets/{out}/restore"))
    browser.post(f"/sets/{out}/archive")
    signed_in_client(dana).post(f"/sets/{out}/restore")
    assert "Already restored by Dana Whitfield at" in text(browser.post(f"/sets/{out}/restore"))


@pytest.mark.parametrize("action", ["archive", "restore"])
def test_an_unknown_set(browser, action):
    assert browser.post(f"/sets/999999999/{action}").status_code == 404


# --- a customer archived while one of their sets is checked in ----------------------------------


def test_archiving_a_customer_and_checking_a_set_in_at_the_same_moment(
    client, browser, signed_in_client, dana, make_customer, make_set
):
    """Marcus archives the customer while Dana checks their only set in: exactly one of them
    succeeds, and a customer is never archived with a set in the shop."""
    danas_browser = signed_in_client(dana)
    today = query(client, "SELECT (now() AT TIME ZONE 'America/Chicago')::date")[0][0]
    outcomes = set()

    def go(do, start_together, answers, errors):
        try:
            start_together.wait()
            answers.append(do())
        except Exception as error:  # reported below
            errors.append(error)

    for _ in range(20):
        customer = make_customer()
        tire_set = make_set(customer, checked_in_on=date(2025, 11, 1))
        out_since(client, tire_set)
        start_together, answers, errors = threading.Barrier(2), [], []
        jobs = [
            lambda customer=customer: browser.post(f"/customers/{customer}/archive"),
            lambda tire_set=tire_set: danas_browser.post(
                f"/sets/{tire_set}/check-in", data={"checked_in": today.isoformat()}
            ),
        ]
        threads = [
            threading.Thread(target=go, args=(job, start_together, answers, errors)) for job in jobs
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        [(archived, open_stays)] = query(
            client,
            "SELECT c.archived_at IS NOT NULL, (SELECT count(*) FROM stays"
            "  WHERE tire_set_id = %s AND checked_out_on IS NULL)"
            " FROM customers c WHERE c.id = %s",
            (tire_set, customer),
        )
        assert (archived, open_stays) in {(True, 0), (False, 1)}
        pages = " ".join(text(answer) for answer in answers)
        if archived:
            assert "is archived. Restore the customer first." in pages
        else:
            assert "Check out every tire set before archiving" in pages
        outcomes.add(archived)
    # Both orders happen over 20 rounds only by chance, so this is not asserted; reported instead.
    print("outcomes seen (archived first?):", sorted(outcomes))
