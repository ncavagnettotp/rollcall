"""Checking a returning set in from an invoice (spec pdf-prefill: Checking a returning set in from
an invoice; add-pdf-prefill design.md decision 8).

Renata's summer set is stored exactly as the sample invoice describes it, except its plate (IL OLD
456), and with what an invoice never says: a season, notes, and center caps (the invoice leaves
"Y / N" untouched). Each test has a Renata and an invoice of its own.
"""

import html
import re
import threading
from datetime import date

import psycopg
import pytest

from tests.conftest import unique_phone
from tests.test_customer_suggestions import letters
from tests.test_new_set_from_invoice import Invoice, posted, query, waiting_on_locks

ALENZA = "225/60R17 Bridgestone Alenza"
STORED = {
    "front_size": "225/60R17",
    "brand_model": "Bridgestone Alenza",
    "on_wheels": True,
    "wheel_description": "OEM alloys",
    "season": "summer",
    "lug_nuts": "yes",
    "center_caps": "yes",
    "centering_rings": "no",
    "vehicle": "2019 Subaru Outback",
    "vin": "JF2EXAMPLE0000001",
    "plate": "IL OLD 456",
    "notes": "Torque to 100 ft-lb.",
}


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


def text(response) -> str:
    return html.unescape(response.text)


def check_out(client, tire_set: int, on: date = date(2026, 4, 10)) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE stays SET checked_out_on = %s, checked_out_at = now(),"
            " checked_out_by = checked_in_by WHERE tire_set_id = %s AND checked_out_on IS NULL",
            (on, tire_set),
        )


class Renata:
    """A customer with a checked-out set stored as STORED (with changes), and her invoice."""

    def __init__(self, browser, client, make_customer, make_set, invoice_changes=None, **stored):
        self.last, self.phone = letters(), unique_phone()
        self.id = make_customer("Renata", self.last, (self.phone,))
        self.set = make_set(self.id, checked_in_on=date(2026, 4, 2), **(STORED | stored))
        check_out(client, self.set)
        self.invoice = Invoice(browser, self.last, self.phone, **(invoice_changes or {}))
        base = self.invoice.form_url.removesuffix("/new-set")
        self.url = f"{base}/sets/{self.set}/check-in"


@pytest.fixture
def renata(browser, client, make_customer, make_set):
    return Renata(browser, client, make_customer, make_set)


def open_form(browser, url: str) -> tuple[str, dict[str, str]]:
    response = browser.get(url)
    assert response.status_code == 200, response.text
    return text(response), posted(response.text)


def stays_of(client, tire_set: int) -> list[tuple]:
    """(checked_in_on, ro_number, location, checked_out_on, invoice_id), oldest first."""
    return query(
        client,
        "SELECT checked_in_on, ro_number, location, checked_out_on, invoice_id FROM stays"
        " WHERE tire_set_id = %s ORDER BY id",
        (tire_set,),
    )


def stored(client, tire_set: int, *fields: str) -> tuple:
    return query(client, f"SELECT {', '.join(fields)} FROM tire_sets WHERE id = %s", (tire_set,))[0]


def save(browser, url: str, fields: dict[str, str]):
    return browser.post(url, data=fields, follow_redirects=False)


def redirected_to_set(response, tire_set: int):
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"/sets/{tire_set}"


# --- which sets are offered ---------------------------------------------------------------------


def test_which_sets_are_offered(browser, client, make_customer, make_set):
    renata = Renata(browser, client, make_customer, make_set)
    winter = make_set(
        renata.id, checked_in_on=date(2026, 4, 2), front_size="215/65R17", brand_model="X-Ice"
    )
    check_out(client, winter, date(2026, 10, 30))  # checked out after the summer set
    in_shop = make_set(renata.id, front_size="205/55R16", brand_model="In The Shop")
    archived = make_set(renata.id, checked_in_on=date(2026, 4, 2), brand_model="Old Archived")
    check_out(client, archived)
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE tire_sets SET archived_at = now() WHERE id = %s", (archived,))

    page = text(browser.get(renata.invoice.form_url))
    summer_at, winter_at = page.index(f"<b>{ALENZA}</b>"), page.index("<b>215/65R17 X-Ice</b>")
    assert summer_at < winter_at
    assert "Matches the invoice" in page[summer_at:winter_at]
    assert f'href="{renata.url}"' in page
    assert f"/sets/{winter}/check-in" in page
    assert f"/sets/{in_shop}/check-in" not in page and "In The Shop" not in page
    assert f"/sets/{archived}/check-in" not in page and "Old Archived" not in page


# --- back for the season ------------------------------------------------------------------------


def test_back_for_the_season(browser, renata):
    page, fields = open_form(browser, renata.url)
    assert f"Check in {ALENZA} from invoice 900123" in page
    assert "The invoice changed the plate." in page
    assert "Read from invoice 900123. Check every value before saving." in page
    assert f'<iframe src="{renata.invoice.pdf_url}"' in page
    assert f"Renata {renata.last}" in page  # her chip: the set's customer
    assert fields["plate"] == "IL SMPL 123"  # from the invoice
    assert fields["notes"] == "Torque to 100 ft-lb."  # kept
    assert fields["season"] == "summer"  # kept
    assert (fields["checked_in"], fields["ro_number"], fields["location"]) == (
        "2026-11-18",
        "48213",
        "",
    )
    assert "customer" not in fields  # no Customer card
    assert fields["version"].isdigit()


def test_saving_the_check_in(browser, client, dana, renata, history_rows):
    _, fields = open_form(browser, renata.url)
    response = save(browser, renata.url, fields | {"location": "Rack B3"})
    redirected_to_set(response, renata.set)
    page = text(browser.get(f"/sets/{renata.set}"))
    assert "In shop" in page
    assert "Checked in. Rack B3, RO 48213." in page

    assert stays_of(client, renata.set) == [
        (date(2026, 4, 2), None, None, date(2026, 4, 10), None),  # unchanged
        (date(2026, 11, 18), "48213", "Rack B3", None, renata.invoice.id),
    ]
    assert stored(client, renata.set, "plate", "notes", "season", "center_caps") == (
        "IL SMPL 123",
        "Torque to 100 ft-lb.",
        "summer",
        "yes",
    )
    added = history_rows(renata.id)[-2:]
    assert added == [
        (
            "set_changed",
            "Dana Whitfield",
            renata.set,
            {"field": "plate", "from": "IL OLD 456", "to": "IL SMPL 123"},
        ),
        (
            "checked_in",
            "Dana Whitfield",
            renata.set,
            {
                "date": "2026-11-18",
                "ro_number": "48213",
                "location": "Rack B3",
                "invoice": "900123",
            },
        ),
    ]


def test_earlier_invoices_stay_on_their_stays(browser, client, make_customer, make_set):
    """Checked in from one invoice, out, then in from the next: each stay keeps its own."""
    renata = Renata(browser, client, make_customer, make_set)
    _, fields = open_form(browser, renata.url)
    redirected_to_set(save(browser, renata.url, fields), renata.set)
    check_out(client, renata.set, date(2026, 11, 25))
    later = Invoice(browser, renata.last, renata.phone, **{"11/18/2026": "11/30/2026"})
    url = later.form_url.removesuffix("/new-set") + f"/sets/{renata.set}/check-in"
    _, fields = open_form(browser, url)
    redirected_to_set(save(browser, url, fields), renata.set)
    assert [row[4] for row in stays_of(client, renata.set)] == [None, renata.invoice.id, later.id]


# --- the message --------------------------------------------------------------------------------


def test_nothing_differs(browser, client, make_customer, make_set):
    renata = Renata(browser, client, make_customer, make_set, plate="IL SMPL 123")
    page, _ = open_form(browser, renata.url)
    assert "Nothing on the set differs from the invoice." in page
    assert "The invoice changed" not in page


def test_the_message_names_every_changed_field(browser, client, make_customer, make_set):
    renata = Renata(
        browser,
        client,
        make_customer,
        make_set,
        vehicle="2017 Subaru Outback",
        lug_nuts="no",
        on_wheels=False,
        wheel_description=None,
    )
    page, fields = open_form(browser, renata.url)
    assert (
        "The invoice changed how it is stored, the wheel description, the lug nuts, the vehicle"
        " and the plate." in page
    )
    assert (fields["on_wheels"], fields["lug_nuts"]) == ("wheels", "yes")


def test_a_blank_never_wipes(browser, client, make_customer, make_set):
    """No VIN on the invoice keeps the stored VIN; the untouched "Y / N" keeps the stored Yes."""
    renata = Renata(
        browser, client, make_customer, make_set, invoice_changes={"JF2EXAMPLE0000001": None}
    )
    page, fields = open_form(browser, renata.url)
    assert fields["vin"] == "JF2EXAMPLE0000001"
    assert fields["center_caps"] == "yes"
    assert "The invoice changed the plate." in page
    redirected_to_set(save(browser, renata.url, fields), renata.set)
    assert stored(client, renata.set, "vin", "center_caps") == ("JF2EXAMPLE0000001", "yes")


# --- refused ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("UPDATE tire_sets SET archived_at = now() WHERE id = %(set)s", "This set is archived."),
        (
            "UPDATE customers SET archived_at = now() WHERE id = %(customer)s",
            "is archived. Restore the customer first.",
        ),
        (
            "INSERT INTO stays (tire_set_id, checked_in_on, checked_in_by)"
            " SELECT %(set)s, '2026-11-01', checked_in_by FROM stays WHERE tire_set_id = %(set)s"
            " LIMIT 1",
            "Already checked in by Fixture Staff",
        ),
    ],
    ids=["set-archived", "customer-archived", "in-the-shop"],
)
def test_refused_with_the_existing_message(browser, client, renata, change, message):
    _, fields = open_form(browser, renata.url)
    with client.app.state.pool.connection() as conn:
        conn.execute(change, {"set": renata.set, "customer": renata.id})
    before = stays_of(client, renata.set)
    for send in (
        lambda: save(browser, renata.url, fields),
        lambda: browser.get(renata.url, follow_redirects=False),
    ):
        redirected_to_set(send(), renata.set)
        assert message in text(browser.get(f"/sets/{renata.set}"))
    assert stays_of(client, renata.set) == before
    assert stored(client, renata.set, "plate") == ("IL OLD 456",)


def test_changed_since_the_form_was_opened(browser, client, renata):
    _, fields = open_form(browser, renata.url)
    with client.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE tire_sets SET notes = 'Changed meanwhile', version = version + 1 WHERE id = %s",
            (renata.set,),
        )
    response = save(browser, renata.url, fields | {"location": "Rack B3"})
    assert response.status_code == 409, response.text
    page = text(response)
    assert "Save conflict" in page
    assert f'<iframe src="{renata.invoice.pdf_url}"' in page
    assert 'value="Rack B3"' in page
    assert len(stays_of(client, renata.set)) == 1
    assert stored(client, renata.set, "plate", "notes") == ("IL OLD 456", "Changed meanwhile")


def test_a_mistake_saves_nothing(browser, client, renata):
    _, fields = open_form(browser, renata.url)
    response = save(browser, renata.url, fields | {"checked_in": "2026-04-05"})
    assert response.status_code == 422, response.text
    page = text(response)
    assert re.search(r'id="e-checked_in"[^>]*>[^<]+</small>', page)  # before the last check-out
    assert f'<iframe src="{renata.invoice.pdf_url}"' in page
    assert len(stays_of(client, renata.set)) == 1
    assert stored(client, renata.set, "plate") == ("IL OLD 456",)


def test_unknown_invoice_or_set_is_not_found(browser, renata):
    base = renata.invoice.form_url.removesuffix("/new-set")
    for url in (
        f"/invoices/999999999/sets/{renata.set}/check-in",
        f"{base}/sets/999999999/check-in",
    ):
        assert browser.get(url).status_code == 404
        assert browser.post(url, data={"version": "1"}).status_code == 404


def test_signed_out_nothing_changes(browser, new_browser, client, renata):
    _, fields = open_form(browser, renata.url)
    response = new_browser().post(renata.url, data=fields, follow_redirects=False)
    assert response.headers["location"].startswith("/sign-in")
    assert len(stays_of(client, renata.set)) == 1


# --- at the same moment -------------------------------------------------------------------------


def test_two_staff_check_the_set_in_at_once(
    browser, client, signed_in_client, make_account, renata, database_url, history_rows
):
    """Both saves are held at the customer's lock by the test's own, then let go together."""
    marcus = signed_in_client(make_account("Marcus Oyelaran"))
    forms = [
        (browser, open_form(browser, renata.url)[1]),
        (marcus, open_form(marcus, renata.url)[1]),
    ]
    before = len(history_rows(renata.id))

    def save(who, fields):
        who.post(renata.url, data=fields, follow_redirects=False)

    threads = [threading.Thread(target=save, args=form) for form in forms]
    with psycopg.connect(database_url) as holder:
        holder.execute("SELECT FROM customers WHERE id = %s FOR UPDATE", (renata.id,))
        for thread in threads:
            thread.start()
        for _ in range(500):
            if waiting_on_locks(database_url) >= 2:
                break
            threading.Event().wait(0.01)
        else:
            raise AssertionError("the saves never waited for the customer's lock")
        holder.rollback()
    for thread in threads:
        thread.join(timeout=20)

    assert len(stays_of(client, renata.set)) == 2  # the old one and exactly one new
    added = [action for action, *_ in history_rows(renata.id)[before:]]
    assert added == ["set_changed", "checked_in"]
    seen = [text(who.get(f"/sets/{renata.set}")) for who, _ in forms]
    assert sum("Checked in. " in page for page in seen) == 1
    assert sum("Already checked in by" in page for page in seen) == 1


# --- the stay's invoice on the set page (tire-inventory delta: "A stay's invoice") ------------


def invoice_links(page: str) -> list[tuple[str, str]]:
    """(url, label) of every link to an invoice PDF on the page."""
    return [
        (url, re.sub(r"<[^>]+>", "", label).strip())
        for url, label in re.findall(r'<a href="(/invoices/\d+\.pdf)">(.*?)</a>', page)
    ]


def test_only_the_stay_from_an_invoice_links_it(browser, renata):
    _, fields = open_form(browser, renata.url)
    redirected_to_set(save(browser, renata.url, fields), renata.set)
    page = text(browser.get(f"/sets/{renata.set}"))
    assert "2 stays" in page
    assert invoice_links(page) == [(renata.invoice.pdf_url, "Invoice 900123")]
    current = page.index("rc-current")
    assert current < page.index(renata.invoice.pdf_url) < page.index("</li>", current)


def test_an_invoice_without_a_number_is_linked_as_invoice(browser, client, make_customer, make_set):
    renata = Renata(browser, client, make_customer, make_set, invoice_changes={"900123": None})
    _, fields = open_form(browser, renata.url)
    redirected_to_set(save(browser, renata.url, fields), renata.set)
    page = text(browser.get(f"/sets/{renata.set}"))
    assert invoice_links(page) == [(renata.invoice.pdf_url, "Invoice")]
