"""Search (tire-inventory spec: Search, Search filters; design.md decision 7).

Search reads every customer, so these tests run on their own database (one for the module),
holding only what they add. Each test uses names and values no other test here uses.
"""

import html
import random
import re
import string
from datetime import date

import pytest
from fastapi.testclient import TestClient

from rollcall.db import transaction
from rollcall.inventory import rules, store
from tests.conftest import ORIGIN, add_account, browser_for, throwaway_database, unique_phone


def text(response) -> str:
    return html.unescape(response.text)


def word() -> str:
    """A made-up word of letters only, no other test uses: no digits, so it can't match a phone
    or a size by chance."""
    return "".join(random.choices(string.ascii_lowercase, k=10))


class Shop:
    """Rollcall on its own database, with Dana signed in."""

    def __init__(self, client: TestClient):
        self.client = client
        self.pool = client.app.state.pool
        self.dana = add_account(client, "Dana Whitfield", "dana", admin=True)
        self.browser = browser_for(client, self.dana)

    def customer(self, first="Renata", last=None, phones=None) -> int:
        last = last or f"Test{word()}"
        values = rules.CustomerValues(first, last, phones or (unique_phone(),), None, None)
        with transaction(self.pool) as conn:
            return store.insert_customer(conn, values, by=self.dana)

    def tire_set(self, customer, checked_in_on=date(2026, 11, 1), ro=None, location=None, **v):
        values = {
            "front_size": "225/60R17",
            "rear_size": None,
            "brand_model": "Bridgestone Alenza",
            "on_wheels": True,
            "wheel_description": None,
            "season": None,
            "lug_nuts": "unknown",
            "center_caps": "unknown",
            "centering_rings": "unknown",
            "tpms_sensors": "unknown",
            "vehicle": None,
            "vin": None,
            "plate": None,
            "notes": None,
        } | v
        stay = rules.StayValues(checked_in_on, ro, location)
        with transaction(self.pool) as conn:
            return store.insert_tire_set(
                conn, customer, rules.TireSetValues(**values), stay, by=self.dana
            )

    def run(self, statement: str, params=()) -> None:
        with self.pool.connection() as conn:
            conn.execute(statement, params)

    def check_out(self, tire_set: int, day: date = date(2026, 11, 10)) -> None:
        self.run(
            "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
            " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
            (day, tire_set),
        )

    def check_in(self, tire_set: int, day: date, ro=None, location=None) -> None:
        self.run(
            "INSERT INTO stays (tire_set_id, checked_in_on, ro_number, location, checked_in_by)"
            " SELECT id, %s, %s, %s, created_by FROM tire_sets WHERE id = %s",
            (day, ro, location, tire_set),
        )

    def archive_set(self, tire_set: int) -> None:
        self.run("UPDATE tire_sets SET archived_at = now() WHERE id = %s", (tire_set,))

    def archive_customer(self, customer: int) -> None:
        self.run("UPDATE customers SET archived_at = now() WHERE id = %s", (customer,))

    def search(self, query: str = "", **params) -> str:
        response = self.browser.get("/search", params={"q": query, **params})
        assert response.status_code == 200
        return text(response)


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    from rollcall.config import load_settings
    from rollcall.main import create_app

    with throwaway_database() as url:
        env = {
            "DATABASE_URL": url,
            "SECRET_KEY": "test-secret-" + "x" * 32,
            "SHOP_TIMEZONE": "America/Chicago",
            "DATA_DIR": str(tmp_path_factory.mktemp("data")),
        }
        with TestClient(create_app(load_settings(env)), headers=ORIGIN) as client:
            yield Shop(client)


def found(page: str) -> list[int]:
    """The customers in the results, in order."""
    return [int(n) for n in re.findall(r'<a href="/customers/(\d+)" class="rc-result-name">', page)]


def result(page: str, customer: int) -> str:
    """One customer's result, from its name to the next result."""
    start = page.index(f'<a href="/customers/{customer}" class="rc-result-name">')
    end = page.find('<li class="rc-card result">', start)
    return page[start : end if end != -1 else len(page)]


def listed_sets(page: str, customer: int) -> list[int]:
    return [
        int(n)
        for n in re.findall(r'class="rc-set-main">\s*<a href="/sets/(\d+)"', result(page, customer))
    ]


# --- the page -----------------------------------------------------------------------------------


def test_nothing_typed_asks_for_a_search(shop):
    shop.customer()
    page = shop.search()
    assert "<title>Search" in page
    assert "Type anything you know about the customer or their tires." in page
    assert found(page) == []
    assert 'href="/customers/new"' in page  # New customer
    assert '<form method="get" action="/search"' in page


def test_the_search_box_keeps_what_was_typed(shop):
    page = shop.search("nobody-typed-this")
    assert 'name="q" type="search" value="nobody-typed-this"' in page
    assert "No customers match “nobody-typed-this”." in page


# --- sizes --------------------------------------------------------------------------------------


def test_a_size_typed_any_way_finds_the_same_sets(shop):
    customer = shop.customer()
    shop.tire_set(customer, front_size="235/70R18")
    shop.tire_set(customer, front_size="205/55R16", brand_model="Other Brand")
    for typed in ("2357018", "235/70R18", "235 70 18", "235/70"):
        page = shop.search(typed)
        assert found(page) == [customer], typed
        assert "Matched size 235/70R18" in result(page, customer)
        assert len(listed_sets(page, customer)) == 1
        assert "1 more set on their page" in result(page, customer)


def test_a_staggered_sets_rear_size_is_found(shop):
    customer = shop.customer()
    shop.tire_set(customer, front_size="275/35R21", rear_size="315/30R21")
    page = shop.search("3153021")
    assert found(page) == [customer]
    assert "Matched size 315/30R21" in page


def test_light_truck_and_flotation_sizes(shop):
    customer = shop.customer()
    shop.tire_set(customer, front_size="LT285/75R16")
    shop.tire_set(customer, front_size="37x13.50R22", brand_model="Toyo")
    assert found(shop.search("lt285/75r16")) == [customer]
    assert found(shop.search("37x13.50R22")) == [customer]
    assert found(shop.search("37135022")) == [customer]


# --- names and phones ---------------------------------------------------------------------------


def test_a_name_or_phone_finds_the_customer_with_all_their_sets(shop):
    last = f"Kowalczyk{word()}"
    phone = unique_phone()
    customer = shop.customer("Renata", last, (phone,))
    in_shop = shop.tire_set(customer)
    out = shop.tire_set(customer, brand_model="Michelin X-Ice")
    shop.check_out(out)
    archived = shop.tire_set(customer, brand_model="Nokian R5")
    shop.check_out(archived)
    shop.archive_set(archived)

    for typed in (last, last.upper(), f"renata {last[:12]}", f"{last} renata", phone[-8:]):
        page = shop.search(typed)
        assert found(page) == [customer], typed
        assert sorted(listed_sets(page, customer)) == sorted([in_shop, out])
        assert "Matched" not in result(page, customer)
        assert "more set" not in result(page, customer)


def test_a_customer_with_no_sets_is_found_by_name(shop):
    customer = shop.customer("Marisol", f"Tanaka{word()}")
    page = shop.search("marisol tanaka")
    assert customer in found(page)
    assert "No tire sets yet." in result(page, customer)


def test_phone_digits_typed_any_way(shop):
    customer = shop.customer(phones=("(555) 013-9912",))
    for typed in ("013-9912", "0139912", "555.013.9912", "(555) 013-9912"):
        assert found(shop.search(typed)) == [customer], typed


def test_a_word_with_other_letters_is_not_compared_by_digits(shop):
    """ "jf2" is the start of a VIN, not "every phone or size with a 2 in it" (design.md
    decision 7)."""
    twos = shop.customer(phones=(unique_phone()[:6] + "222-2222",))
    shop.tire_set(twos, front_size="225/22R22")
    with_vin = shop.customer()
    shop.tire_set(with_vin, vin=f"JF2{word().upper()}0000")  # 3 + 10 + 4: 17
    page = shop.search("jf2")
    assert with_vin in found(page)
    assert twos not in found(page)


# --- words across customer and set --------------------------------------------------------------


def test_words_across_customer_and_set(shop):
    last = f"Alvarez{word()}"
    customer = shop.customer("Renata", last)
    alenza = shop.tire_set(customer, brand_model="Bridgestone Alenza")
    shop.tire_set(customer, brand_model="Michelin X-Ice")
    page = shop.search(f"{last} alenza")
    assert found(page) == [customer]
    assert listed_sets(page, customer) == [alenza]
    assert "1 more set on their page" in result(page, customer)
    assert "Matched brand and model Bridgestone Alenza" in result(page, customer)


def test_every_word_must_be_found(shop):
    last = f"Brennan{word()}"
    shop.tire_set(shop.customer("Renata", last), brand_model="Bridgestone Alenza")
    assert found(shop.search(f"{last} pirelli")) == []


# --- other fields -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "typed", "matched"),
    [
        ("vin", "JF2{N}00000", "{n}", "VIN JF2{N}00000"),
        ("plate", "IL {N}", "{n}", "plate IL {N}"),
        ("vehicle", "2019 Subaru {N}", "subaru {n}", "vehicle 2019 Subaru {N}"),
        ("brand_model", "Pirelli {N}", "pirelli {n}", "brand and model Pirelli {N}"),
    ],
)
def test_set_fields_find_the_set_and_say_what_matched(shop, field, value, typed, matched):
    n = word()
    if field == "plate":
        n = n[:8]
    elif field == "vin":
        n = n[:9]  # JF2, 9 letters and 00000: the 17 characters of a VIN
    names = {"n": n, "N": n.upper()}
    customer = shop.customer()
    tire_set = shop.tire_set(customer, **{field: value.format(**names)})
    page = shop.search(typed.format(**names))
    assert found(page) == [customer]
    assert listed_sets(page, customer) == [tire_set]
    assert f"Matched {matched.format(**names)}" in page


def test_a_past_ro_and_the_current_location(shop):
    n = word()
    customer = shop.customer()
    tire_set = shop.tire_set(
        customer, checked_in_on=date(2025, 11, 1), ro=f"RO-{n}", location="Rack A1"
    )
    shop.check_out(tire_set, date(2026, 4, 1))
    where = word()
    shop.check_in(tire_set, date(2026, 11, 1), location=f"Mezzanine {where}")

    page = shop.search(f"ro-{n}")
    assert found(page) == [customer]
    assert f"Matched RO RO-{n}" in page
    page = shop.search(f"mezzanine {where}")
    assert found(page) == [customer]
    assert f"Matched location Mezzanine {where}" in page


def test_a_past_location_is_not_searched(shop):
    n = word()
    tire_set = shop.tire_set(shop.customer(), location=f"Loft {n}")
    shop.check_out(tire_set)
    assert found(shop.search(f"loft {n}")) == []


# --- what is typed ------------------------------------------------------------------------------


def test_percent_and_underscore_are_matched_literally(shop):
    n = word()
    customer = shop.customer()
    shop.tire_set(customer, vehicle=f"Model %_{n}")
    shop.tire_set(shop.customer(), vehicle=f"Model ab{n}")
    assert found(shop.search(f"%_{n}")) == [customer]
    assert found(shop.search(f"_%{n}")) == []


def test_a_very_long_search_is_cut_not_refused(shop):
    page = shop.search("x" * 300)
    assert 'value="' + "x" * 100 + '"' in page
    assert found(page) == []


def test_archived_customers_and_sets_are_not_found_under_all(shop):
    n = word()
    archived_customer = shop.customer("Archie", f"Gone{n}")
    shop.archive_customer(archived_customer)
    customer = shop.customer("Renata", f"Kept{n}")
    shop.check_out(shop.tire_set(customer, vehicle=f"Sold {n}"))
    archived = shop.tire_set(customer, vehicle=f"Sold {n}")
    shop.check_out(archived)
    shop.archive_set(archived)
    assert found(shop.search(f"gone{n}")) == []
    page = shop.search(f"sold {n}")
    assert found(page) == [customer]
    assert len(listed_sets(page, customer)) == 1
    assert "more set" not in result(page, customer)
