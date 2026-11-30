"""The tire set page (tire-inventory spec: The tire set page; design.md decisions 2 and 10)."""

import html
import re
from datetime import date

import pytest

from tests.conftest import unique_phone


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


@pytest.fixture
def phones():
    return (unique_phone(), unique_phone())


@pytest.fixture
def renata(make_customer, phones):
    return make_customer("Renata", "Kowalczyk", phones)


def run(client, statement: str, params=()) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(statement, params)


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def check_out(client, tire_set: int, day: date) -> None:
    run(
        client,
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
        " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (day, tire_set),
    )


def check_in(client, tire_set: int, day: date, location=None, ro_number=None) -> None:
    run(
        client,
        "INSERT INTO stays (tire_set_id, checked_in_on, location, ro_number, checked_in_by)"
        " SELECT id, %s, %s, %s, created_by FROM tire_sets WHERE id = %s",
        (day, location, ro_number, tire_set),
    )


def months_ago(client, months: int, days: int = 0) -> date:
    [(day,)] = query(
        client,
        "SELECT ((now() AT TIME ZONE 'America/Chicago')::date"
        " - make_interval(months => %s, days => %s))::date",
        (months, days),
    )
    return day


def set_months(client, months: int) -> None:
    run(client, "UPDATE shop_settings SET too_long_months = %s", (months,))


@pytest.fixture
def six_months(client):
    set_months(client, 6)
    yield
    set_months(client, 6)


def actions(page: str) -> list[str]:
    """The labels of the buttons at the top of the page."""
    top = page[page.index('<div class="rc-topbar">') : page.index("</div>\n</div>")]
    return re.findall(r"</svg>([A-Z][a-z ]+)</(?:button|a)>", top)


# --- the page -----------------------------------------------------------------------------------


def test_a_set_in_the_shop(client, browser, renata, phones, make_set):
    tire_set = make_set(
        renata,
        checked_in_on=date(2025, 11, 14),
        location="Rack A1",
        ro_number="46872",
        on_wheels=True,
        wheel_description="OEM alloys",
        season="summer",
        lug_nuts="yes",
        centering_rings="no",
        vehicle="2019 Subaru Outback",
        vin="JF2EXAMPLE0000001",
        plate="IL SMPL 123",
        notes="Wheel locks in the trunk.",
    )
    check_out(client, tire_set, date(2026, 4, 20))
    check_in(client, tire_set, date(2026, 11, 1), "Rack B3", "48213")

    response = browser.get(f"/sets/{tire_set}")
    assert response.status_code == 200
    page = text(response)
    assert "<title>225/60R17 Bridgestone Alenza" in page
    assert "In shop" in page
    assert f'href="/customers/{renata}" class="rc-chip"' in page
    assert "Renata Kowalczyk" in page
    for phone in phones:
        assert phone in page
    for shown in (
        "Summer",
        "On wheels: OEM alloys",
        "2019 Subaru Outback",
        "JF2EXAMPLE0000001",
        "IL SMPL 123",
        "Wheel locks in the trunk.",
    ):
        assert shown in page
    # Where it is now, and both stays, newest first.
    assert "Rack B3" in page
    assert "2 stays" in page
    stays = re.findall(r"<b>(\d+/\d+/\d+) – ([\d/]+|now)</b>", page)
    assert stays == [("11/1/2026", "now"), ("11/14/2025", "4/20/2026")]
    assert actions(page) == ["Check out", "Edit"]
    assert f'<input type="hidden" name="back" value="/sets/{tire_set}">' in page


def test_the_checked_in_message_is_shown_once(client, browser, renata):
    form = {
        "checked_in": "2026-11-01",
        "front_size": "225/60R17",
        "on_wheels": "wheels",
        "location": "Rack B3",
        "ro_number": "48213",
    }
    response = browser.post(f"/customers/{renata}/sets", data=form)  # follows to the set page
    assert response.status_code == 200
    assert "Checked in. Rack B3, RO 48213." in text(response)
    assert "Checked in. Rack B3" not in text(browser.get(response.url.path))


def test_a_set_that_is_out(client, browser, renata, make_set):
    tire_set = make_set(renata, checked_in_on=date(2025, 11, 14))
    check_out(client, tire_set, date(2026, 4, 20))
    page = text(browser.get(f"/sets/{tire_set}"))
    assert "With the customer" in page
    assert "Since 4/20/2026" in page
    assert "1 stay" in page
    assert actions(page) == ["Check in", "Edit", "Archive"]
    assert f'href="/sets/{tire_set}/check-in"' in page
    assert f'action="/sets/{tire_set}/archive"' in page


def test_an_archived_set(client, browser, renata, make_set):
    tire_set = make_set(renata, checked_in_on=date(2025, 11, 14))
    check_out(client, tire_set, date(2026, 4, 20))
    run(
        client,
        "UPDATE tire_sets SET archived_at = '2026-04-30 18:00-05' WHERE id = %s",
        (tire_set,),
    )
    page = text(browser.get(f"/sets/{tire_set}"))
    assert "Hidden from search." in page
    assert "4/30/2026" in page
    assert actions(page) == ["Restore"]


def test_a_set_of_an_archived_customer(client, browser, renata, make_set):
    tire_set = make_set(renata, checked_in_on=date(2025, 11, 14))
    check_out(client, tire_set, date(2026, 4, 20))
    run(client, "UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    page = text(browser.get(f"/sets/{tire_set}"))
    assert actions(page) == []
    assert "Renata Kowalczyk is archived. Restore the customer to use this set." in page


@pytest.mark.parametrize(
    ("values", "title"),
    [
        (
            {"front_size": "275/35R21", "rear_size": "315/30R21", "brand_model": "Pirelli P Zero"},
            "275/35R21 and 315/30R21 Pirelli P Zero",
        ),
        ({"front_size": "205/60R16", "brand_model": None}, "205/60R16"),
    ],
)
def test_the_set_is_named_by_its_sizes_and_brand(browser, renata, make_set, values, title):
    page = text(browser.get(f"/sets/{make_set(renata, **values)}"))
    assert f"<title>{title}" in page


def test_a_set_with_little_recorded(browser, renata, make_set):
    page = text(browser.get(f"/sets/{make_set(renata, brand_model=None, on_wheels=False)}"))
    assert "Tires only" in page
    assert "Unknown" in page
    assert "None" not in page


# --- in too long --------------------------------------------------------------------------------


def test_in_too_long_is_one_day_past_the_setting(client, browser, renata, make_set, six_months):
    too_long = make_set(renata, checked_in_on=months_ago(client, 6, days=1))
    just_in_time = make_set(renata, checked_in_on=months_ago(client, 6))
    assert "In too long" in text(browser.get(f"/sets/{too_long}"))
    assert "In too long" not in text(browser.get(f"/sets/{just_in_time}"))
    assert text(browser.get(f"/customers/{renata}")).count("In too long") == 1

    set_months(client, 8)
    assert "In too long" not in text(browser.get(f"/sets/{too_long}"))


# --- unknown sets -------------------------------------------------------------------------------


@pytest.mark.parametrize("address", ["/sets/999999999", "/sets/abc", "/sets/99999999999999999999"])
def test_an_address_that_does_not_exist(browser, address):
    assert browser.get(address).status_code == 404
