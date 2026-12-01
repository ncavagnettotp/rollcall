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


# --- filters (task 5.2) -------------------------------------------------------------------------


@pytest.fixture
def mixed(shop):
    """One customer (last name: a new word) with a set of each kind, and an archived customer
    with the same word in their name."""
    n = word()
    customer = shop.customer("Renata", f"Mix{n}")
    sets = {
        "long_in": shop.tire_set(customer, checked_in_on=date(2026, 1, 10), brand_model="A Long"),
        "short_in": shop.tire_set(customer, checked_in_on=date(2026, 11, 2), brand_model="B Short"),
        "out": shop.tire_set(customer, checked_in_on=date(2025, 11, 1), brand_model="C Out"),
        "archived": shop.tire_set(customer, checked_in_on=date(2024, 11, 1), brand_model="D Old"),
    }
    shop.check_out(sets["out"])
    shop.check_out(sets["archived"])
    shop.archive_set(sets["archived"])
    gone = shop.customer("Archie", f"Mix{n}")
    gone_set = shop.tire_set(gone, checked_in_on=date(2024, 11, 1), brand_model="E Gone")
    shop.check_out(gone_set)
    shop.archive_customer(gone)
    return n, customer, sets, gone, gone_set


@pytest.mark.parametrize(
    ("choice", "listed", "note"),
    [
        ("all", ["long_in", "short_in", "out"], None),
        ("in_shop", ["long_in", "short_in"], "Sets in the shop now. Longest first."),
        ("out", ["out"], None),
        (
            "too_long",
            ["long_in"],
            "In the shop longer than 6 months (set in Admin settings). Longest first.",
        ),
    ],
)
def test_each_filter_lists_its_sets_and_keeps_the_query(shop, mixed, choice, listed, note):
    n, customer, sets, gone, _ = mixed
    page = shop.search(f"mix{n}", filter=choice)
    assert found(page) == [customer]  # the archived customer only under Archived
    assert listed_sets(page, customer) == [sets[name] for name in listed]
    assert f'name="q" type="search" value="mix{n}"' in page
    assert f'<input type="hidden" name="filter" value="{choice}">' in page
    assert f'href="/search?q=mix{n}&amp;filter={choice}" aria-current="page"' in response_html(
        shop, f"mix{n}", choice
    )
    if note:
        assert note in page


def response_html(shop, query, choice) -> str:
    """The page as sent (not unescaped), for checking link addresses."""
    return shop.browser.get("/search", params={"q": query, "filter": choice}).text


def test_the_archived_filter(shop, mixed):
    n, customer, sets, gone, gone_set = mixed
    page = shop.search(f"mix{n}", filter="archived")
    assert sorted(found(page)) == sorted([customer, gone])
    assert listed_sets(page, customer) == [sets["archived"]]
    assert listed_sets(page, gone) == [gone_set]
    assert "Archived customers and archived tire sets: hidden everywhere else." in page
    assert "Archived" in result(page, gone)
    assert "/check-in" not in result(page, gone)  # an archived customer's sets have no buttons


def test_an_archived_customer_with_no_sets_is_found_under_archived(shop):
    n = word()
    gone = shop.customer("Archie", f"Nosets{n}")
    shop.archive_customer(gone)
    assert found(shop.search(f"nosets{n}", filter="archived")) == [gone]
    for choice in ("all", "in_shop", "out", "too_long"):
        assert found(shop.search(f"nosets{n}", filter=choice)) == [], choice


def test_an_unknown_filter_is_all(shop, mixed):
    n, customer, *_ = mixed
    assert found(shop.search(f"mix{n}", filter="everything")) == [customer]


# --- order --------------------------------------------------------------------------------------


def test_in_shop_and_too_long_are_longest_in_first(shop):
    n = word()
    later = shop.customer("Aaron", f"Order{n}")  # first by name, but in the shop the shortest
    shop.tire_set(later, checked_in_on=date(2026, 3, 1))
    longest = shop.customer("Zed", f"Order{n}")
    in_2019 = shop.tire_set(longest, checked_in_on=date(2019, 5, 1), brand_model="Z Brand")
    in_2018 = shop.tire_set(longest, checked_in_on=date(2018, 5, 1), brand_model="Y Brand")
    for choice in ("in_shop", "too_long"):
        page = shop.search(f"order{n}", filter=choice)
        assert found(page) == [longest, later], choice
        assert listed_sets(page, longest) == [in_2018, in_2019]
    assert found(shop.search(f"order{n}")) == [later, longest]  # All: by name


def test_too_long_with_nothing_typed_lists_every_set_in_too_long(shop):
    """The dashboard's "in too long" number opens this."""
    oldest = shop.customer()
    old_set = shop.tire_set(oldest, checked_in_on=date(2010, 1, 1))
    page = shop.search(filter="too_long")
    assert found(page)[0] == oldest
    assert listed_sets(page, oldest) == [old_set]
    assert "In the shop longer than 6 months" in page
    assert "Type anything you know" not in page


def test_the_too_long_note_uses_the_current_setting(shop):
    shop.run("UPDATE shop_settings SET too_long_months = 1")
    try:
        page = shop.search(filter="too_long")
        assert "In the shop longer than 1 month (set in Admin settings). Longest first." in page
    finally:
        shop.run("UPDATE shop_settings SET too_long_months = 6")


# --- nothing found, but archived ones match -----------------------------------------------------


def test_only_archived_ones_match(shop):
    n = word()
    for _ in range(2):
        gone = shop.customer("Archie", f"Impreza{n}")
        shop.archive_customer(gone)
    page = shop.search(f"impreza{n}")
    assert found(page) == []
    assert f"No customers match “impreza{n}”." in page
    assert "Show 2 archived matches" in page
    assert f'href="/search?q=impreza{n}&amp;filter=archived"' in response_html(
        shop, f"impreza{n}", "all"
    )


def test_no_archived_link_when_nothing_matches_at_all(shop):
    page = shop.search(f"nothing{word()}")
    assert "archived match" not in page


def test_no_archived_link_under_a_filter_with_results_elsewhere(shop, mixed):
    n, *_ = mixed
    page = shop.search(f"mix{n}", filter="in_shop")
    assert "archived match" not in page


# --- pages --------------------------------------------------------------------------------------


def test_many_results_come_twenty_to_a_page(shop):
    n = word()
    customers = [shop.customer("Pat", f"Page{n}{i:02d}") for i in range(45)]
    for customer in customers[:3]:
        shop.tire_set(customer)

    first = shop.search(f"page{n}")
    assert found(first) == customers[:20]
    assert "1–20 of 45 customers, 3 sets" in first
    raw = response_html(shop, f"page{n}", "all")
    assert f'href="/search?q=page{n}&amp;filter=all&amp;page=2"' in raw
    assert "Previous" not in first

    second = shop.search(f"page{n}", page="2")
    assert found(second) == customers[20:40]
    assert "21–40 of 45" in second
    assert "Previous" in second and "Next" in second

    third = shop.search(f"page{n}", page="3")
    assert found(third) == customers[40:]
    assert "41–45 of 45" in third
    assert "Next" not in third


@pytest.mark.parametrize("asked", ["0", "-3", "abc", "99"])
def test_a_page_out_of_range_shows_the_nearest_page(shop, asked):
    n = word()
    customers = [shop.customer("Pat", f"Range{n}{i:02d}") for i in range(25)]
    page = shop.search(f"range{n}", page=asked)
    expected = customers[20:] if asked == "99" else customers[:20]
    assert found(page) == expected


def test_one_page_of_results_has_no_paging(shop, mixed):
    n, *_ = mixed
    page = shop.search(f"mix{n}")
    assert "1 customer, 3 sets" in page
    assert 'aria-label="Pages"' not in page


def test_check_out_from_the_results_comes_back_to_the_same_search(shop, mixed):
    n, customer, sets, *_ = mixed
    raw = response_html(shop, f"mix{n}", "in_shop")
    back = f'<input type="hidden" name="back" value="/search?q=mix{n}&amp;filter=in_shop">'
    assert back in raw


# --- the page's links ---------------------------------------------------------------------------


def test_new_customer_opens_the_form(shop):
    page = shop.search()
    assert 'href="/customers/new"' in page
    assert shop.browser.get("/customers/new").status_code == 200


def test_search_is_in_the_navigation(shop):
    page = shop.browser.get("/").text
    assert '<a href="/search"' in page
