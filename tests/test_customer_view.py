"""The customer view (customers spec: The customer view; audit-history spec: History on the
customer view; design.md decisions 6 and 10)."""

import html
import re
from datetime import date
from zoneinfo import ZoneInfo

import pytest

from rollcall.web import format_shop_time
from tests.conftest import unique_phone


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


def run(client, statement: str, params=()) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(statement, params)


def check_out(client, tire_set: int, day: date) -> None:
    """Close the set's open stay on `day` (checking out by the page comes in task 4.1)."""
    run(
        client,
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
        " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (day, tire_set),
    )


def archive_set(client, tire_set: int, day: date) -> None:
    run(
        client,
        "UPDATE tire_sets SET archived_at = (%s::date + time '18:00')"
        " AT TIME ZONE 'America/Chicago' WHERE id = %s",
        (day, tire_set),
    )


def archive_customer(client, customer: int) -> None:
    run(client, "UPDATE customers SET archived_at = now() WHERE id = %s", (customer,))


def set_links(page: str) -> list[str]:
    """The set addresses in the "set" rows, in page order."""
    return re.findall(r'<li class="set">\s*<div class="rc-set-main">\s*<a href="(/sets/\d+)"', page)


# --- details ------------------------------------------------------------------------------------


def test_the_customer_details(browser, make_customer):
    phones = (unique_phone(), unique_phone())
    customer = make_customer(
        "Renata", "Kowalczyk", phones, email="renata.k@example.com", notes="Wheel locks in trunk."
    )
    response = browser.get(f"/customers/{customer}")
    assert response.status_code == 200
    page = text(response)
    assert "<title>Renata Kowalczyk" in page
    for phone in phones:
        assert phone in page
    assert "renata.k@example.com" in page
    assert "Wheel locks in trunk." in page
    assert f'href="/customers/{customer}/sets/new"' in page  # Add tire set
    assert f'href="/customers/{customer}/edit"' in page  # Edit


def test_a_customer_with_no_sets(browser, make_customer):
    customer = make_customer()
    page = text(browser.get(f"/customers/{customer}"))
    assert "No tire sets yet." in page
    assert f'href="/customers/{customer}/sets/new"' in page


def test_the_added_message_is_shown_once(browser):
    form = {"first_name": "Marisol", "last_name": "Tanaka-Brooks", "phones-0": unique_phone()}
    form |= {"email": "", "notes": "", "duplicates_seen": "1"}
    response = browser.post("/customers", data=form)  # follows to the customer view
    assert response.status_code == 200
    assert "Customer added. Add their first tire set." in text(response)
    assert "Customer added." not in text(browser.get(response.url.path))


@pytest.mark.parametrize("address", ["/customers/999999999", "/customers/abc"])
def test_an_address_that_does_not_exist(browser, address):
    response = browser.get(address)
    assert response.status_code == 404
    assert "Page not found" in text(response)


# --- the sets, in three groups ------------------------------------------------------------------


def test_sets_are_grouped_and_ordered(client, browser, make_customer, make_set):
    customer = make_customer()

    def add(brand, checked_in_on, **values):
        return make_set(customer, brand_model=brand, checked_in_on=checked_in_on, **values)

    later_in = add("Later In", date(2026, 3, 1), location="Rack C1", ro_number="47390")
    longest_in = add("Longest In", date(2026, 1, 10), location="Rack B3", ro_number="46980")
    out_earlier = add("Out Earlier", date(2025, 11, 1))
    check_out(client, out_earlier, date(2026, 4, 1))
    out_recently = add("Out Recently", date(2025, 11, 2))
    check_out(client, out_recently, date(2026, 6, 1))
    archived_earlier = add("Archived Earlier", date(2024, 11, 1))
    check_out(client, archived_earlier, date(2025, 4, 1))
    archive_set(client, archived_earlier, date(2025, 5, 1))
    archived_recently = add("Archived Recently", date(2024, 11, 2))
    check_out(client, archived_recently, date(2025, 4, 2))
    archive_set(client, archived_recently, date(2026, 2, 1))

    page = text(browser.get(f"/customers/{customer}"))
    order = [longest_in, later_in, out_recently, out_earlier, archived_recently, archived_earlier]
    assert set_links(page) == [f"/sets/{tire_set}" for tire_set in order]
    assert "In the shop" in page
    assert "2 sets" in page

    # In the shop: where, since when, RO, and Check out posting back to this page.
    assert "Rack B3" in page
    assert "since 1/10/2026" in page
    assert "RO 46980" in page
    assert f'<form method="post" action="/sets/{longest_in}/check-out">' in page
    assert f'<input type="hidden" name="back" value="/customers/{customer}">' in page
    # Out: since it went out, and Check in.
    assert "since 6/1/2026" in page
    assert f'href="/sets/{out_recently}/check-in"' in page
    # Archived: on the day it was archived, no button.
    assert "on 2/1/2026" in page
    assert f"/sets/{archived_recently}/check-" not in page


def test_a_set_is_named_by_its_sizes_and_brand(browser, make_customer, make_set):
    customer = make_customer()
    make_set(customer, front_size="275/35R21", rear_size="315/30R21", brand_model="Pirelli P Zero")
    make_set(customer, front_size="205/60R16", brand_model=None)
    page = text(browser.get(f"/customers/{customer}"))
    assert "275/35R21 and 315/30R21 Pirelli P Zero" in page
    assert ">205/60R16</a>" in page


def test_archive_is_offered_only_when_no_set_is_in_the_shop(
    client, browser, make_customer, make_set
):
    customer = make_customer()
    tire_set = make_set(customer, checked_in_on=date(2026, 1, 10))
    archive = f'action="/customers/{customer}/archive"'
    assert archive not in text(browser.get(f"/customers/{customer}"))
    check_out(client, tire_set, date(2026, 2, 1))
    assert archive in text(browser.get(f"/customers/{customer}"))


def test_an_archived_customer_can_only_be_restored(client, browser, make_customer, make_set):
    customer = make_customer()
    tire_set = make_set(customer, checked_in_on=date(2026, 1, 10))
    check_out(client, tire_set, date(2026, 2, 1))
    archive_customer(client, customer)

    page = text(browser.get(f"/customers/{customer}"))
    assert "Hidden from search, with their tire sets." in page
    assert f'action="/customers/{customer}/restore"' in page
    assert f"/customers/{customer}/edit" not in page
    assert f"/customers/{customer}/sets/new" not in page
    assert f"/sets/{tire_set}/check-in" not in page
    assert f'action="/customers/{customer}/archive"' not in page


# --- history ------------------------------------------------------------------------------------


def test_history_lists_the_customer_and_their_sets_newest_first(
    client, browser, make_customer, make_set, dana
):
    customer = make_customer()
    tire_set = make_set(customer, location="Rack B3", ro_number="48213", by=dana.id)
    run(
        client,
        "UPDATE customers SET created_at = created_at - interval '1 day' WHERE id = %s",
        (customer,),
    )

    page = text(browser.get(f"/customers/{customer}"))
    history = page[page.index('<ol class="rc-changes">') :]
    lines = re.findall(r'<li class="change">(.*?)</li>', history, re.S)
    assert len(lines) == 3
    # Added and checked in at the same moment, in one transaction: checked in shows first.
    assert "Checked in at Rack B3, RO 48213" in lines[0]
    assert "Added the tire set" in lines[1]
    assert "Added the customer" in lines[2]
    assert "Dana Whitfield" in lines[0] and "Dana Whitfield" in lines[1]
    assert "Fixture Staff" in lines[2]
    for line in lines[:2]:
        assert f'<a href="/sets/{tire_set}">225/60R17 Bridgestone Alenza</a>' in line
    assert "<a " not in lines[2]


def test_history_shows_the_shop_time(client, browser, make_customer):
    customer = make_customer()
    with client.app.state.pool.connection() as conn:
        [(at,)] = conn.execute(
            "SELECT at FROM inventory_history WHERE customer_id = %s", (customer,)
        ).fetchall()
    shown = format_shop_time(at, ZoneInfo("America/Chicago"))
    assert shown in text(browser.get(f"/customers/{customer}"))


def test_a_turned_off_staff_members_lines_keep_their_name(browser, make_customer, make_account):
    kelsey = make_account("Kelsey Pike", active=False)
    customer = make_customer(by=kelsey.id)
    assert "Kelsey Pike" in text(browser.get(f"/customers/{customer}"))


def test_lines_about_an_archived_set_are_still_listed(client, browser, make_customer, make_set):
    customer = make_customer()
    tire_set = make_set(customer, checked_in_on=date(2025, 11, 1))
    check_out(client, tire_set, date(2026, 4, 1))
    archive_set(client, tire_set, date(2026, 4, 30))
    page = text(browser.get(f"/customers/{customer}"))
    history = page[page.index('<ol class="rc-changes">') :]
    assert f'<a href="/sets/{tire_set}">' in history
