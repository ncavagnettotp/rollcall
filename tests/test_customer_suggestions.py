"""Customer suggestions from an invoice (spec pdf-prefill: Customer suggestions from an invoice,
"Which sets are offered"; add-pdf-prefill design.md decision 6).

The query tests run on a database of their own, rolled back after each test, so only the
customers a test adds can be suggested. The form tests use the shared database, so their
invoices name a customer, phone and email no other test uses.
"""

import html
import re
import uuid
from datetime import UTC, date, datetime

import psycopg
import pytest

from rollcall.inventory import store
from rollcall.inventory.rules import CustomerValues, StayValues, TireSetValues
from rollcall.invoices.reading import ReadInvoice
from rollcall.invoices.store import checked_out_sets, suggest_customers
from rollcall.migrate import apply_migrations
from rollcall.views.tire_set import CustomerInput, TireSetInput
from tests.conftest import throwaway_database, unique_phone
from tests.invoice_pdfs import invoice_pdf
from tests.test_accounts_schema import add_account
from tests.test_invoice_upload import form_url, upload

PHONE = "(555) 014-2271"
OTHER_PHONE = "(555) 014-9902"


@pytest.fixture(scope="module")
def migrated_url():
    with throwaway_database() as url:
        with psycopg.connect(url, autocommit=True) as conn:
            apply_migrations(conn)
        yield url


@pytest.fixture
def conn(migrated_url):
    """A connection whose changes are all rolled back at the end of the test."""
    with psycopg.connect(migrated_url) as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def staff(conn) -> int:
    return add_account(conn)


def customer(conn, staff, first, last, phone=OTHER_PHONE, email=None, *, archived=False) -> int:
    customer_id = store.insert_customer(
        conn, CustomerValues(first, last, (phone,), email, None), by=staff
    )
    if archived:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (customer_id,))
    return customer_id


def invoice(first="Renata", last="Kowalczyk", phone="", email="", front_size="", vin=""):
    return ReadInvoice(
        customer=CustomerInput(first, last, phone, email),
        tire_set=TireSetInput(front_size=front_size, vin=vin),
    )


def suggested(conn, read) -> list[tuple[str, bool]]:
    return [(found.name, found.exact) for found in suggest_customers(conn, read)]


# --- strong matches -----------------------------------------------------------------------------


def test_the_same_phone_is_exact_however_it_is_written(conn, staff):
    customer(conn, staff, "Rena", "Smith", PHONE)
    assert suggested(conn, invoice(phone="555.014.2271")) == [("Rena Smith", True)]


def test_any_of_a_customers_phones_is_exact(conn, staff):
    found = store.insert_customer(
        conn, CustomerValues("Rena", "Smith", (OTHER_PHONE, PHONE), None, None), by=staff
    )
    assert [s.id for s in suggest_customers(conn, invoice(phone=PHONE))] == [found]


def test_the_same_email_in_any_case_is_exact(conn, staff):
    customer(conn, staff, "Rena", "Smith", email="Renata.K@Example.com")
    assert suggested(conn, invoice(email="renata.k@example.com")) == [("Rena Smith", True)]


def test_the_same_name_ignoring_case_and_spaces_is_exact(conn, staff):
    customer(conn, staff, "Renata", "Kowalczyk")
    read = invoice(first=" renata ", last="KOWALCZYK  ", phone="(555) 014-5555")
    assert suggested(conn, read) == [("Renata Kowalczyk", True)]


def test_exact_ones_come_first(conn, staff):
    customer(conn, staff, "Renata", "Kowalczyk-Brooks")  # similar, by name
    customer(conn, staff, "Mike", "Jones", PHONE)  # exact, by phone
    assert suggested(conn, invoice(phone=PHONE)) == [
        ("Mike Jones", True),
        ("Renata Kowalczyk-Brooks", False),
    ]


def test_a_suggestion_carries_its_phones_and_id(conn, staff):
    found = customer(conn, staff, "Renata", "Kowalczyk", PHONE)
    [suggestion] = suggest_customers(conn, invoice())
    assert (suggestion.id, suggestion.phones, suggestion.archived) == (found, (PHONE,), False)


# --- similar names ------------------------------------------------------------------------------

SIMILAR = [
    ("Renata", "Kowalcyzk"),  # two letters swapped
    ("Kowalczyk", "Renata"),  # "Kowalczyk Renata" without a comma: first and last swapped
    ("Renata", "Kowalczyk-Brooks"),  # a hyphenated last name
    ("Renatta", "Kowalczyk"),  # a letter added
]


@pytest.mark.parametrize(("first", "last"), SIMILAR)
def test_a_similar_stored_name_is_suggested_not_chosen(conn, staff, first, last):
    customer(conn, staff, first, last)
    assert suggested(conn, invoice(phone="(555) 014-5555")) == [(f"{first} {last}", False)]


@pytest.mark.parametrize(("first", "last"), SIMILAR)
def test_a_similar_invoice_name_suggests_the_customer(conn, staff, first, last):
    """The spec's way round: the invoice has the typo, the customer is stored right."""
    customer(conn, staff, "Renata", "Kowalczyk")
    read = invoice(first, last, phone="(555) 014-5555")
    assert suggested(conn, read) == [("Renata Kowalczyk", False)]


@pytest.mark.parametrize(
    ("first", "last"),
    [
        ("Renata", "Nowicki"),  # the same first name only
        ("Adam", "Kowal"),  # a last name that only starts the same
    ],
)
def test_a_name_that_only_shares_a_part_is_not_suggested(conn, staff, first, last):
    customer(conn, staff, first, last)
    assert suggested(conn, invoice()) == []


def test_closer_names_come_first(conn, staff):
    customer(conn, staff, "Renata", "Kowalczyk-Brooks")
    customer(conn, staff, "Renatta", "Kowalczyk")
    assert suggested(conn, invoice()) == [
        ("Renatta Kowalczyk", False),
        ("Renata Kowalczyk-Brooks", False),
    ]


def test_an_invoice_without_a_customer_suggests_no_one(conn, staff):
    customer(conn, staff, "Renata", "Kowalczyk", PHONE, "renata.k@example.com")
    assert suggested(conn, invoice("", "")) == []


def test_an_unreadable_phone_matches_no_one(conn, staff):
    customer(conn, staff, "Rena", "Smith", PHONE)
    assert suggested(conn, invoice("", "", phone="014-2271")) == []


# --- archived and the limit ---------------------------------------------------------------------


def test_archived_customers_are_listed_as_archived(conn, staff):
    customer(conn, staff, "Renata", "Kowalczyk", PHONE, archived=True)
    [suggestion] = suggest_customers(conn, invoice(phone=PHONE))
    assert (suggestion.name, suggestion.exact, suggestion.archived) == (
        "Renata Kowalczyk",
        True,
        True,
    )


def test_at_most_five_are_listed_best_first(conn, staff):
    customer(conn, staff, "Mike", "Jones", PHONE)
    for first, last in [
        ("Renata", "Kowalska"),  # 0.57
        ("Renata", "Kowalczyk-Brooksbank"),  # 0.61
        ("Renata", "Kowalczyk-Brooks"),  # 0.71
        ("Renatka", "Kowalczyk"),  # 0.75
        ("Renate", "Kowalczyk"),  # 0.79
        ("Renatta", "Kowalczyk"),  # 0.84
    ]:
        customer(conn, staff, first, last)
    assert suggested(conn, invoice(phone=PHONE)) == [
        ("Mike Jones", True),
        ("Renatta Kowalczyk", False),
        ("Renate Kowalczyk", False),
        ("Renatka Kowalczyk", False),
        ("Renata Kowalczyk-Brooks", False),
    ]


# --- checked-out sets ---------------------------------------------------------------------------

DEFAULT_SET = {
    "front_size": "225/60R17",
    "rear_size": None,
    "brand_model": None,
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
}


def tire_set(conn, staff, customer_id, *, out_at=None, archived=False, **values) -> int:
    """A set checked in on 2026-01-05; checked out at out_at when given; archived if asked."""
    set_id = store.insert_tire_set(
        conn,
        customer_id,
        TireSetValues(**DEFAULT_SET | values),
        StayValues(date(2026, 1, 5), None, None),
        by=staff,
    )
    if out_at is not None:
        conn.execute(
            "UPDATE stays SET checked_out_on = %s, checked_out_at = %s, checked_out_by = %s"
            " WHERE tire_set_id = %s",
            (out_at.date(), out_at, staff, set_id),
        )
    if archived:
        conn.execute("UPDATE tire_sets SET archived_at = now() WHERE id = %s", (set_id,))
    return set_id


def at(month: int, day: int) -> datetime:
    return datetime(2026, month, day, 12, tzinfo=UTC)


def offered(conn, customer_ids, read) -> dict[int, list[tuple[str, bool]]]:
    found = checked_out_sets(conn, customer_ids, read)
    return {cid: [(s.name, s.matches_invoice) for s in sets] for cid, sets in found.items()}


def test_checked_out_sets_are_offered_matching_ones_first(conn, staff):
    renata = customer(conn, staff, "Renata", "Kowalczyk", PHONE)
    tire_set(conn, staff, renata, out_at=at(4, 2), brand_model="Bridgestone Alenza")
    tire_set(conn, staff, renata, out_at=at(11, 1), front_size="215/65R17", brand_model="X-Ice")
    tire_set(conn, staff, renata, front_size="205/55R16", brand_model="In the shop")
    tire_set(conn, staff, renata, out_at=at(3, 1), archived=True, brand_model="Archived")
    read = invoice(front_size="225/60R17")
    assert offered(conn, [renata], read) == {
        renata: [("225/60R17 Bridgestone Alenza", True), ("215/65R17 X-Ice", False)]
    }


def test_the_same_vin_matches_too(conn, staff):
    renata = customer(conn, staff, "Renata", "Kowalczyk", PHONE)
    tire_set(conn, staff, renata, out_at=at(11, 1), front_size="215/65R17")
    tire_set(conn, staff, renata, out_at=at(4, 2), front_size="235/55R19", vin="JF2EXAMPLE0000001")
    read = invoice(front_size="225/60R17", vin="JF2EXAMPLE0000001")
    assert offered(conn, [renata], read) == {renata: [("235/55R19", True), ("215/65R17", False)]}


def test_a_rear_size_matches_as_well(conn, staff):
    renata = customer(conn, staff, "Renata", "Kowalczyk", PHONE)
    tire_set(conn, staff, renata, out_at=at(4, 2), front_size="245/40R19", rear_size="225/60R17")
    assert offered(conn, [renata], invoice(front_size="225/60R17")) == {
        renata: [("245/40R19 and 225/60R17", True)]
    }


def test_with_nothing_to_match_the_latest_checked_out_comes_first(conn, staff):
    renata = customer(conn, staff, "Renata", "Kowalczyk", PHONE)
    tire_set(conn, staff, renata, out_at=at(4, 2), brand_model="Earlier")
    tire_set(conn, staff, renata, out_at=at(11, 1), brand_model="Later")
    assert offered(conn, [renata], invoice()) == {
        renata: [("225/60R17 Later", False), ("225/60R17 Earlier", False)]
    }


def test_each_customers_sets_are_kept_apart(conn, staff):
    renata = customer(conn, staff, "Renata", "Kowalczyk", PHONE)
    mike = customer(conn, staff, "Mike", "Jones")
    nobody = customer(conn, staff, "Ann", "Lee")
    tire_set(conn, staff, renata, out_at=at(4, 2), brand_model="Hers")
    tire_set(conn, staff, mike, out_at=at(4, 2), brand_model="His")
    tire_set(conn, staff, nobody, out_at=at(4, 2), brand_model="Not asked for")
    assert offered(conn, [renata, mike], invoice()) == {
        renata: [("225/60R17 Hers", False)],
        mike: [("225/60R17 His", False)],
    }


def test_no_customers_no_sets(conn):
    assert checked_out_sets(conn, [], invoice()) == {}


# --- the form -----------------------------------------------------------------------------------


@pytest.fixture
def browser(signed_in_client, make_account):
    return signed_in_client(make_account("Dana Whitfield"))


def letters() -> str:
    """A made-up last name no other test uses: 14 random letters, so two of them share almost no
    trigrams and "Renata <one>" is never similar to "Renata <another>" (about 0.2, well under
    the 0.45 threshold)."""
    number = uuid.uuid4().int
    name = ""
    for _ in range(14):
        number, letter = divmod(number, 26)
        name += chr(ord("a") + letter)
    return name.capitalize()


def typo(name: str) -> str:
    """The name with two neighbouring letters swapped: the first pair (after the first four
    letters) that differ, so it is never the name itself."""
    i = next(i for i in range(4, len(name) - 1) if name[i] != name[i + 1])
    return name[:i] + name[i + 1] + name[i] + name[i + 2 :]


def their_invoice(last: str, phone: str, email: str, **changes) -> bytes:
    return invoice_pdf(
        {
            "Kowalczyk, Renata": f"{last}, Renata",
            "(555) 014-2271": phone,
            "renata.k@example.com": email,
        }
        | changes
    )


def new_email() -> str:
    return f"{uuid.uuid4().hex[:10]}@example.com"


def open_form(browser, pdf: bytes) -> tuple[str, str]:
    url = form_url(upload(browser, pdf))
    response = browser.get(url)
    assert response.status_code == 200, response.text
    return url, html.unescape(response.text)


def radio(page: str, value: str) -> str:
    """The customer radio button with this value, as written in the page."""
    found = re.search(rf'<input type="radio" name="customer" value="{value}"[^>]*>', page)
    assert found, f"no customer radio {value}"
    return found[0]


def checked(page: str) -> list[str]:
    return re.findall(r'<input type="radio" name="customer" value="([^"]+)"[^>]* checked', page)


def test_a_returning_customer_is_listed_and_chosen(browser, make_customer):
    last, phone = letters(), unique_phone()
    renata = make_customer("Renata", last, (phone,))
    _, page = open_form(browser, their_invoice(last, phone, new_email()))
    assert f"<b>Renata {last}</b> {phone}" in page
    assert "Existing customer" in page
    assert checked(page) == [str(renata)]


def test_a_similar_name_only_chooses_nothing(browser, make_customer):
    last = letters()
    renata = make_customer("Renata", last)
    _, page = open_form(browser, their_invoice(typo(last), unique_phone(), new_email()))
    assert f"<b>Renata {last}</b>" in page
    assert str(renata) in radio(page, str(renata))
    assert checked(page) == []


def test_nobody_matching_chooses_new_customer(browser):
    _, page = open_form(browser, their_invoice(letters(), unique_phone(), new_email()))
    assert "Existing customer" not in page
    assert checked(page) == ["new"]


def test_an_archived_customer_is_listed_and_cannot_be_chosen(browser, make_customer, client):
    last, phone = letters(), unique_phone()
    renata = make_customer("Renata", last, (phone,))
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    _, page = open_form(browser, their_invoice(last, phone, new_email()))
    assert "disabled" in radio(page, str(renata))
    assert "Archived" in page
    assert f'<a href="/customers/{renata}">Open Renata {last}</a> to restore them first.' in page
    assert checked(page) == []


def test_the_first_exact_customer_that_is_not_archived_is_chosen(browser, make_customer, client):
    last, phone = letters(), unique_phone()
    archived = make_customer("Renata", last, (phone,))
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (archived,))
    current = make_customer("Renata", last)  # exact by name
    _, page = open_form(browser, their_invoice(last, phone, new_email()))
    assert checked(page) == [str(current)]


def test_checked_out_sets_are_offered_under_their_customer(
    browser, make_customer, make_set, client
):
    last, phone = letters(), unique_phone()
    renata = make_customer("Renata", last, (phone,))
    summer = make_set(renata, brand_model="Bridgestone Alenza")
    winter = make_set(renata, front_size="215/65R17", brand_model="Michelin X-Ice")
    in_shop = make_set(renata, front_size="205/55R16", brand_model="Still Here")
    with client.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE stays SET checked_out_on = checked_in_on, checked_out_at = now(),"
            " checked_out_by = (SELECT checked_in_by FROM stays WHERE tire_set_id = %s)"
            " WHERE tire_set_id = ANY(%s)",
            (summer, [summer, winter]),
        )
    url, page = open_form(browser, their_invoice(last, phone, new_email()))
    invoice_url = url.removesuffix("/new-set")
    alenza = page.index("225/60R17 Bridgestone Alenza")
    x_ice = page.index("215/65R17 Michelin X-Ice")
    assert alenza < x_ice  # the matching set first
    assert "Matches the invoice" in page[alenza:x_ice]
    assert "Matches the invoice" not in page[x_ice:]
    assert f'href="{invoice_url}/sets/{summer}/check-in"' in page
    assert f'href="{invoice_url}/sets/{winter}/check-in"' in page
    assert f"/sets/{in_shop}/check-in" not in page
    assert "Still Here" not in page
