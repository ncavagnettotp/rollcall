"""Adding a customer (customers spec: Customer details, Adding a customer; design.md decisions 5
and 8).

The test database is shared by the whole session, so every test uses a last name and phones no
other test uses (the "Already a customer?" check matches on both).
"""

import html
import threading
import uuid

import pytest

from rollcall.accounts import sessions
from rollcall.accounts import store as account_store
from tests.conftest import unique_phone

SAVED = "Customer added. Add their first tire set."
ALREADY = "Already a customer?"


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


@pytest.fixture
def last_name():
    return f"Kowalczyk-{uuid.uuid4().hex[:8]}"


def typed(last_name: str, *phones: str, **values) -> dict:
    form = {"first_name": "Renata", "last_name": last_name, "email": "", "notes": ""}
    for row, phone in enumerate(phones or (unique_phone(),)):
        form[f"phones-{row}"] = phone
    return form | values


def customers_named(client, last_name: str) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT id, first_name, last_name, phones, email, notes, version FROM customers"
            " WHERE last_name = %s ORDER BY id",
            (last_name,),
        ).fetchall()


def waiting_messages(client, browser) -> list[dict]:
    # The cookie the fixture set and the one Rollcall sent back hold the same token.
    [token] = {cookie.value for cookie in browser.cookies.jar if cookie.name == sessions.COOKIE}
    with client.app.state.pool.connection() as conn:
        row = conn.execute(
            "SELECT flash FROM sessions WHERE token_hash = %s", (account_store.token_hash(token),)
        ).fetchone()
    return row[0] or []


# --- the form -----------------------------------------------------------------------------------


def test_the_new_customer_form(browser):
    response = browser.get("/customers/new")
    assert response.status_code == 200
    page = text(response)
    assert "<title>New customer" in page
    assert '<form method="post" action="/customers"' in page
    for name in ("first_name", "last_name", "phones-0", "email", "notes"):
        assert f'name="{name}"' in page
    assert "Save customer" in page
    assert 'href="/search"' in page  # Cancel
    assert 'name="version"' not in page


# --- saving -------------------------------------------------------------------------------------


def test_saving_a_customer_cleans_the_values_and_opens_their_view(
    client, browser, last_name, history_rows
):
    form = typed(
        last_name, "555.014.2271", "", email=" renata.k@example.com ", notes=" Wheel locks. "
    )
    form["first_name"] = "  Renata "
    response = browser.post("/customers", data=form, follow_redirects=False)

    [(customer_id, *values)] = customers_named(client, last_name)
    assert response.status_code == 303
    assert response.headers["location"] == f"/customers/{customer_id}"
    assert values == [
        "Renata",
        last_name,
        ["(555) 014-2271"],
        "renata.k@example.com",
        "Wheel locks.",
        1,
    ]
    assert history_rows(customer_id) == [("customer_added", "Dana Whitfield", None, {})]
    assert waiting_messages(client, browser) == [{"text": SAVED, "kind": "success"}]


def test_more_than_one_phone_is_kept_in_order(client, browser, last_name):
    first, second = unique_phone(), unique_phone()
    browser.post("/customers", data=typed(last_name, first, "", second), follow_redirects=False)
    [(_, _, _, phones, *_)] = customers_named(client, last_name)
    assert phones == [first, second]


# --- mistakes -----------------------------------------------------------------------------------


def test_the_three_mistakes_in_the_spec_are_named_and_the_typed_values_kept(
    client, browser, last_name
):
    form = typed("", "555-01", email="marisol.tb@")
    form["first_name"] = "Marisol"
    response = browser.post("/customers", data=form)

    assert response.status_code == 422
    page = text(response)
    assert "Three values need fixing before the customer can be saved." in page
    assert "Enter a last name." in page
    assert "Enter a full phone number, e.g. (555) 014-2271." in page
    assert "Check the email address: a name, @ and a domain, e.g. name@example.com." in page
    assert 'value="Marisol"' in page
    assert 'value="555-01"' in page
    assert 'value="marisol.tb@"' in page
    assert customers_named(client, "") == []


def test_no_phone_at_all_is_named(client, browser, last_name):
    response = browser.post("/customers", data=typed(last_name, "", ""))
    assert response.status_code == 422
    assert "One value needs fixing before the customer can be saved." in text(response)
    assert "Enter a phone number." in text(response)
    assert customers_named(client, last_name) == []


def test_a_form_with_fields_missing_is_named_not_crashed(client, browser, last_name):
    response = browser.post("/customers", data={"last_name": last_name})
    assert response.status_code == 422
    assert "Two values need fixing before the customer can be saved." in text(response)


# --- already a customer? ------------------------------------------------------------------------


def test_the_same_name_shows_the_existing_customer_and_saves_nothing(
    client, browser, make_customer, last_name
):
    phone = unique_phone()
    existing = make_customer("Renata", last_name, (phone,))
    form = typed(last_name.upper(), unique_phone())
    form["first_name"] = "  renata "
    response = browser.post("/customers", data=form)

    assert response.status_code == 200
    page = text(response)
    assert ALREADY in page
    assert f"Renata {last_name}" in page
    assert phone in page
    assert f'href="/customers/{existing}"' in page
    assert f"Open Renata {last_name}" in page
    assert "Save as a new customer" in page
    assert '<input type="hidden" name="duplicates_seen" value="1">' in page
    assert f'value="{last_name.upper()}"' in page  # what was typed is kept
    assert len(customers_named(client, last_name)) == 1


def test_the_same_phone_typed_another_way_shows_the_existing_customer(
    client, browser, make_customer, last_name
):
    existing = make_customer("Bartholomew", last_name, ("(555) 019-8830", unique_phone()))
    other = f"Someone-{uuid.uuid4().hex[:8]}"
    response = browser.post("/customers", data=typed(other, unique_phone(), "555.019.8830"))
    assert ALREADY in text(response)
    assert f'href="/customers/{existing}"' in text(response)
    assert customers_named(client, other) == []


def test_archived_customers_are_shown_too(client, browser, make_customer, last_name):
    phone = unique_phone()
    existing = make_customer("Renata", last_name, (phone,))
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (existing,))
    response = browser.post("/customers", data=typed(f"Other-{last_name}", phone))
    assert ALREADY in text(response)
    assert f'href="/customers/{existing}"' in text(response)


def test_saving_anyway_makes_a_second_separate_customer(
    client, browser, make_customer, last_name, history_rows
):
    phone = unique_phone()
    existing = make_customer("Renata", last_name, (phone,))
    form = typed(last_name, phone, duplicates_seen="1")
    response = browser.post("/customers", data=form, follow_redirects=False)

    assert response.status_code == 303
    rows = customers_named(client, last_name)
    assert [row[0] for row in rows][0] == existing
    assert len(rows) == 2
    assert response.headers["location"] == f"/customers/{rows[1][0]}"
    assert history_rows(rows[1][0]) == [("customer_added", "Dana Whitfield", None, {})]


def test_mistakes_are_shown_before_duplicates(client, browser, make_customer, last_name):
    make_customer("Renata", last_name)
    response = browser.post("/customers", data=typed(last_name, "555-01"))
    assert response.status_code == 422
    assert ALREADY not in text(response)


# --- two people at once -------------------------------------------------------------------------


def test_two_staff_adding_the_same_person_at_once_both_save(
    client, browser, make_account, last_name, history_rows
):
    """Marcus's save is still in its transaction (not yet visible) when Dana saves the same
    person: neither has seen the other, so both are saved. Nothing locks or refuses the second:
    the "Already a customer?" card is advice, not a rule (design.md decision 5)."""
    from rollcall.inventory import rules, store

    marcus = make_account("Marcus Oyelaran")
    phone = unique_phone()
    values = rules.CustomerValues("Renata", last_name, (phone,), None, None)
    answers = []
    with client.app.state.pool.connection() as conn, conn.transaction():
        marcus_customer = store.insert_customer(conn, values, by=marcus.id)
        dana_saves = threading.Thread(
            target=lambda: answers.append(
                browser.post("/customers", data=typed(last_name, phone), follow_redirects=False)
            )
        )
        dana_saves.start()
        dana_saves.join(timeout=10)
        assert not dana_saves.is_alive(), "Dana's save waited for Marcus's"
    # Marcus's transaction has now committed too.

    assert [answer.status_code for answer in answers] == [303]
    rows = customers_named(client, last_name)
    assert [row[0] for row in rows][0] == marcus_customer
    assert len(rows) == 2
    for customer_id, *_ in rows:
        assert [row[0] for row in history_rows(customer_id)] == ["customer_added"]

    # The next person to add that name or phone sees both.
    page = text(browser.post("/customers", data=typed(last_name, unique_phone())))
    for customer_id, *_ in rows:
        assert f'href="/customers/{customer_id}"' in page
