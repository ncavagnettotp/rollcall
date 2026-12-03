"""Saving a new set from an invoice (spec pdf-prefill: Saving a new set from an invoice, Customer
suggestions from an invoice; add-pdf-prefill design.md decision 8).

Each test uploads an invoice of its own (a customer, phone and email no other test uses), so the
"already used" count and the suggestions only see what the test itself does. The forms are posted
as a browser would: the fields the form page has, with the test's changes.
"""

import html
import re
import threading
import uuid
from html.parser import HTMLParser

import psycopg
import pytest

from tests.conftest import unique_phone
from tests.test_customer_suggestions import letters, their_invoice, typo
from tests.test_invoice_upload import form_url, upload

CHOOSE = "Choose the customer: one of these, or New customer from the invoice."


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def marcus(make_account):
    return make_account("Marcus Oyelaran")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


class FormFields(HTMLParser):
    """What the browser would post from the form with id f-tire-set: its named inputs (radios
    only when checked, never disabled ones) and textareas. Buttons are left out."""

    def __init__(self):
        super().__init__()
        self.fields: dict[str, str] = {}
        self._in_form = False
        self._textarea: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._in_form = a.get("id") == "f-tire-set"
        if not self._in_form or "name" not in a or "disabled" in a:
            return
        if tag == "input":
            if a.get("type") in ("radio", "checkbox") and "checked" not in a:
                return
            self.fields[a["name"]] = a.get("value") or ""
        elif tag == "textarea":
            self._textarea = a["name"]
            self.fields[a["name"]] = ""

    def handle_data(self, data):
        if self._textarea:
            self.fields[self._textarea] += data

    def handle_endtag(self, tag):
        if tag == "textarea":
            self._textarea = None
        elif tag == "form":
            self._in_form = False


def posted(page: str) -> dict[str, str]:
    parser = FormFields()
    parser.feed(page)
    return parser.fields


class Invoice:
    """An invoice of the test's own, uploaded, with its form opened by `browser`."""

    def __init__(self, browser, last=None, phone=None, email=None, **changes):
        self.last = last or letters()
        self.phone = phone or unique_phone()
        self.email = email or f"{uuid.uuid4().hex[:10]}@example.com"
        pdf = their_invoice(self.last, self.phone, self.email, **changes)
        self.form_url = form_url(upload(browser, pdf))
        self.id = int(self.form_url.split("/")[2])
        self.pdf_url = f"/invoices/{self.id}.pdf"

    def open(self, browser) -> dict[str, str]:
        page = browser.get(self.form_url)
        assert page.status_code == 200, page.text
        return posted(page.text)

    def save(self, browser, fields: dict[str, str], **changes):
        return browser.post(self.form_url, data=fields | changes, follow_redirects=False)


def text(response) -> str:
    return html.unescape(response.text)


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def sets_from(client, invoice: Invoice) -> list[tuple]:
    """(tire_set_id, customer name, location) of every stay with this invoice, oldest first."""
    return query(
        client,
        "SELECT s.tire_set_id, c.first_name || ' ' || c.last_name, s.location FROM stays s"
        " JOIN tire_sets t ON t.id = s.tire_set_id JOIN customers c ON c.id = t.customer_id"
        " WHERE s.invoice_id = %s ORDER BY s.id",
        (invoice.id,),
    )


def set_id(response) -> int:
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert re.fullmatch(r"/sets/\d+", location), location
    return int(location.removeprefix("/sets/"))


def assert_refused_beside_invoice(response, invoice: Invoice, status: int):
    assert response.status_code == status, response.text
    assert f'<iframe src="{invoice.pdf_url}"' in response.text
    assert 'action="' + invoice.form_url + '"' in response.text


# --- saving -------------------------------------------------------------------------------------


def test_saving_for_a_returning_customer(browser, client, dana, make_customer, history_rows):
    last, phone = letters(), unique_phone()
    renata = make_customer("Renata", last, (phone,))
    invoice_ = Invoice(browser, last, phone)
    fields = invoice_.open(browser)
    assert fields["customer"] == str(renata)  # chosen in advance: the same phone
    response = invoice_.save(browser, fields, location="Rack B3")
    tire_set = set_id(response)

    page = text(browser.get(f"/sets/{tire_set}"))
    assert "In shop" in page
    assert "Checked in. Rack B3, RO 48213." in page
    assert sets_from(client, invoice_) == [(tire_set, f"Renata {last}", "Rack B3")]
    assert query(
        client,
        "SELECT front_size, brand_model, vin, plate FROM tire_sets WHERE id = %s",
        (tire_set,),
    ) == [("225/60R17", "Bridgestone Alenza", "JF2EXAMPLE0000001", "IL SMPL 123")]

    history = history_rows(renata)
    assert [(action, by) for action, by, *_ in history] == [
        ("customer_added", "Fixture Staff"),
        ("set_added", "Dana Whitfield"),
        ("checked_in", "Dana Whitfield"),
    ]
    assert "Checked in at Rack B3, RO 48213, invoice 900123" in text(
        browser.get(f"/customers/{renata}")
    )
    assert history[-1][2:] == (
        tire_set,
        {
            "date": "2026-11-18",
            "ro_number": "48213",
            "location": "Rack B3",
            "invoice": "900123",
        },
    )


def test_saving_with_a_new_customer(browser, client, dana):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    assert fields["customer"] == "new"
    tire_set = set_id(invoice_.save(browser, fields, location="Rack B3"))

    [(customer, first, last, phones, email)] = query(
        client,
        "SELECT c.id, c.first_name, c.last_name, c.phones, c.email FROM customers c"
        " JOIN tire_sets t ON t.customer_id = c.id WHERE t.id = %s",
        (tire_set,),
    )
    assert (first, last, phones, email) == (
        "Renata",
        invoice_.last,
        [invoice_.phone],
        invoice_.email,
    )
    history = query(
        client,
        "SELECT action, by_account_id, at FROM inventory_history WHERE customer_id = %s"
        " ORDER BY id",
        (customer,),
    )
    assert [action for action, *_ in history] == ["customer_added", "set_added", "checked_in"]
    assert {(by, at) for _, by, at in history} == {(dana.id, history[0][2])}  # one moment


def test_a_new_customers_typed_values_are_saved(browser, client):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    tire_set = set_id(
        invoice_.save(browser, fields, first_name="Renée", phone="555 014 7788", email="")
    )
    assert query(
        client,
        "SELECT c.first_name, c.phones, c.email FROM customers c"
        " JOIN tire_sets t ON t.customer_id = c.id WHERE t.id = %s",
        (tire_set,),
    ) == [("Renée", ["(555) 014-7788"], None)]


def test_an_invoice_without_a_number_saves_without_one(browser, client, history_rows):
    invoice_ = Invoice(browser, **{"900123": None})
    fields = invoice_.open(browser)
    tire_set = set_id(invoice_.save(browser, fields, location="Rack B3"))
    [(customer,)] = query(client, "SELECT customer_id FROM tire_sets WHERE id = %s", (tire_set,))
    assert "invoice" not in history_rows(customer)[-1][3]
    assert sets_from(client, invoice_)[0][0] == tire_set


# --- refused ------------------------------------------------------------------------------------


def test_a_mistake_in_the_form_saves_nothing(browser, client):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    response = invoice_.save(browser, fields, front_size="not a size")
    assert_refused_beside_invoice(response, invoice_, 422)
    page = text(response)
    assert "One value needs fixing before the set can be saved." in page
    assert re.search(r'id="e-front_size"[^>]*>[^<]+</small>', page)
    assert 'value="not a size"' in page  # what was typed is kept
    assert sets_from(client, invoice_) == []
    assert query(
        client, "SELECT count(*) FROM customers WHERE last_name = %s", (invoice_.last,)
    ) == [(0,)]


def test_a_similar_name_only_must_be_chosen(browser, client, make_customer):
    last = letters()
    renata = make_customer("Renata", last)
    invoice_ = Invoice(browser, typo(last))
    fields = invoice_.open(browser)
    assert "customer" not in fields  # nothing chosen
    response = invoice_.save(browser, fields, location="Rack B3")
    assert_refused_beside_invoice(response, invoice_, 422)
    page = text(response)
    assert CHOOSE in page
    assert f"<b>Renata {last}</b>" in page  # still offered
    assert 'value="Rack B3"' in page
    assert sets_from(client, invoice_) == []
    # Choosing her then saves.
    tire_set = set_id(invoice_.save(browser, fields, location="Rack B3", customer=str(renata)))
    assert sets_from(client, invoice_) == [(tire_set, f"Renata {last}", "Rack B3")]


def test_a_new_customer_without_a_phone(browser, client):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    response = invoice_.save(browser, fields, phone="")
    assert_refused_beside_invoice(response, invoice_, 422)
    assert re.search(r'id="e-phone"[^>]*>Enter a phone number\.</small>', response.text)
    assert sets_from(client, invoice_) == []


def test_a_new_customers_wrong_email_is_shown_on_its_field(browser):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    response = invoice_.save(browser, fields, email="renata at example")
    assert_refused_beside_invoice(response, invoice_, 422)
    assert 'id="e-email"' in response.text
    assert re.search(r'value="new" required checked', response.text)  # the choice is kept


def test_a_customer_that_isnt_there_must_be_chosen_again(browser, client):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    response = invoice_.save(browser, fields, customer="999999999")
    assert_refused_beside_invoice(response, invoice_, 422)
    assert CHOOSE in text(response)
    assert sets_from(client, invoice_) == []


def test_the_chosen_customer_archived_meanwhile(browser, client, make_customer):
    last, phone = letters(), unique_phone()
    renata = make_customer("Renata", last, (phone,))
    invoice_ = Invoice(browser, last, phone)
    fields = invoice_.open(browser)
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    response = invoice_.save(browser, fields, location="Rack B3")
    assert_refused_beside_invoice(response, invoice_, 409)
    assert f"Renata {last} is archived. Restore the customer first." in text(response)
    assert sets_from(client, invoice_) == []


def test_an_unknown_invoice_is_not_found(browser):
    response = browser.post("/invoices/999999999/new-set", data={"customer": "new"})
    assert response.status_code == 404


def test_signed_out_nothing_is_saved(browser, new_browser, client):
    invoice_ = Invoice(browser)
    fields = invoice_.open(browser)
    response = invoice_.save(new_browser(), fields)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/sign-in")
    assert sets_from(client, invoice_) == []


# --- already used -------------------------------------------------------------------------------


def test_two_staff_save_from_the_same_invoice(browser, client, signed_in_client, marcus):
    marcus_browser = signed_in_client(marcus)
    invoice_ = Invoice(browser)
    danas, marcuss = invoice_.open(browser), invoice_.open(marcus_browser)
    assert danas["seen_uses"] == marcuss["seen_uses"] == "0"

    first = set_id(invoice_.save(marcus_browser, marcuss, location="Rack A1"))
    response = invoice_.save(browser, danas, location="Rack B3", brand_model="Dana's Alenza")
    assert_refused_beside_invoice(response, invoice_, 409)
    page = text(response)
    assert re.search(
        r"Marcus Oyelaran already saved a set from invoice 900123 at [^<]+</strong>", page
    )
    assert f'<a href="/sets/{first}">225/60R17 Bridgestone Alenza</a>' in page
    assert 'value="Dana\'s Alenza"' in page and 'value="Rack B3"' in page  # her values kept
    assert 'name="confirm" value="1"' in page
    assert len(sets_from(client, invoice_)) == 1

    # Save anyway: the form as it came back, with the button's confirm=1.
    again = posted(response.text)
    second = set_id(invoice_.save(browser, again, confirm="1"))
    assert sets_from(client, invoice_) == [
        (first, f"Renata {invoice_.last}", "Rack A1"),
        (second, f"Renata {invoice_.last}", "Rack B3"),
    ]


def test_save_anyway_is_asked_again_after_another_save(browser, client, signed_in_client, marcus):
    """The refused form counts the saves it has seen: a third save meanwhile is shown too."""
    marcus_browser = signed_in_client(marcus)
    invoice_ = Invoice(browser)
    danas = invoice_.open(browser)
    set_id(invoice_.save(marcus_browser, invoice_.open(marcus_browser), location="Rack A1"))
    refused = posted(invoice_.save(browser, danas).text)
    assert refused["seen_uses"] == "1"
    set_id(invoice_.save(marcus_browser, invoice_.open(marcus_browser), location="Rack A2"))
    assert invoice_.save(browser, refused).status_code == 409
    assert set_id(invoice_.save(browser, refused, confirm="1"))
    assert len(sets_from(client, invoice_)) == 3


def waiting_on_locks(url: str) -> int:
    with psycopg.connect(url, autocommit=True) as watcher:
        return watcher.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND wait_event_type = 'Lock'"
        ).fetchone()[0]


def test_two_saves_at_the_same_moment_one_is_refused(
    browser, client, signed_in_client, marcus, database_url
):
    """Both saves are held at the invoice's lock by the test's own, then let go together: the
    one that gets the lock second must see the first one's set."""
    marcus_browser = signed_in_client(marcus)
    invoice_ = Invoice(browser)
    forms = [(browser, invoice_.open(browser)), (marcus_browser, invoice_.open(marcus_browser))]
    statuses = []

    def save(who, fields):
        statuses.append(invoice_.save(who, fields, customer="new").status_code)

    threads = [threading.Thread(target=save, args=form) for form in forms]
    with psycopg.connect(database_url) as holder:
        holder.execute("SELECT FROM invoices WHERE id = %s FOR UPDATE", (invoice_.id,))
        for thread in threads:
            thread.start()
        for _ in range(500):
            if waiting_on_locks(database_url) >= 2:
                break
            threading.Event().wait(0.01)
        else:
            raise AssertionError("the saves never waited for the invoice's lock")
        holder.rollback()
    for thread in threads:
        thread.join(timeout=20)
    assert sorted(statuses) == [303, 409]
    assert len(sets_from(client, invoice_)) == 1
