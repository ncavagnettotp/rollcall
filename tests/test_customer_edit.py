"""Editing a customer (customers spec: Editing a customer; audit-history spec: Every change is
recorded; design.md decisions 5 and 8)."""

import html
import threading

import pytest

from rollcall.web import format_shop_time
from tests.conftest import unique_phone


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def marcus(make_account):
    return make_account("Marcus Oyelaran")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


@pytest.fixture
def renata(make_customer):
    return make_customer(
        "Renata", "Kowalczyk", (unique_phone(),), email="renata.k@example.com", notes="Locks."
    )


def row(client, customer: int) -> tuple:
    with client.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT c.first_name, c.last_name, c.phones, c.email, c.notes, c.version, a.name"
            " FROM customers c JOIN staff_accounts a ON a.id = c.changed_by WHERE c.id = %s",
            (customer,),
        ).fetchone()


def form_of(client, customer: int, **changes) -> dict:
    """The edit form as it was opened now, with some values changed."""
    first, last, phones, email, notes, version, _ = row(client, customer)
    form = {"first_name": first, "last_name": last, "email": email or "", "notes": notes or ""}
    form |= {f"phones-{n}": phone for n, phone in enumerate(phones)}
    form["phones-" + str(len(phones))] = ""  # the empty extra phone field
    form["version"] = str(version)
    return form | changes


def edits(history_rows, customer: int) -> list[tuple]:
    return [
        (by, detail)
        for action, by, _, detail in history_rows(customer)
        if action == "customer_changed"
    ]


# --- the form -----------------------------------------------------------------------------------


def test_the_edit_form_shows_the_customer_and_its_version(client, browser, renata):
    response = browser.get(f"/customers/{renata}/edit")
    assert response.status_code == 200
    page = text(response)
    assert "<title>Renata Kowalczyk" in page
    assert "Edit customer" in page
    assert f'<form method="post" action="/customers/{renata}"' in page
    assert 'value="renata.k@example.com"' in page
    assert '<input type="hidden" name="version" value="1">' in page
    assert f'href="/customers/{renata}"' in page  # Cancel


# --- saving -------------------------------------------------------------------------------------


def test_saving_a_change_records_each_field_with_before_and_after(
    client, browser, renata, history_rows
):
    old_phone = row(client, renata)[2][0]
    form = form_of(client, renata, **{"phones-0": "555.014.2272", "email": ""})
    response = browser.post(f"/customers/{renata}", data=form, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/customers/{renata}"
    assert row(client, renata) == (
        "Renata",
        "Kowalczyk",
        ["(555) 014-2272"],
        None,
        "Locks.",
        2,
        "Dana Whitfield",
    )
    assert edits(history_rows, renata) == [
        ("Dana Whitfield", {"field": "phones", "from": [old_phone], "to": ["(555) 014-2272"]}),
        ("Dana Whitfield", {"field": "email", "from": "renata.k@example.com", "to": None}),
    ]
    page = text(browser.get(f"/customers/{renata}"))
    assert "Changed the phone to (555) 014-2272" in page
    assert "Removed the email" in page


def test_saving_without_changes_adds_nothing(client, browser, renata, history_rows):
    response = browser.post(f"/customers/{renata}", data=form_of(client, renata))
    assert response.status_code == 200  # followed to the view
    assert row(client, renata)[5] == 1
    assert edits(history_rows, renata) == []


def test_mistakes_are_named_and_nothing_is_saved(client, browser, renata, history_rows):
    form = form_of(client, renata, last_name=" ", **{"phones-0": "555-01"})
    response = browser.post(f"/customers/{renata}", data=form)
    assert response.status_code == 422
    page = text(response)
    assert "Two values need fixing before the customer can be saved." in page
    assert '<input type="hidden" name="version" value="1">' in page
    assert row(client, renata)[1] == "Kowalczyk"
    assert edits(history_rows, renata) == []


# --- someone else saved first -------------------------------------------------------------------


def test_a_stale_save_shows_who_changed_it_and_keeps_the_typed_values(
    client, browser, signed_in_client, marcus, renata, history_rows
):
    danas_form = form_of(client, renata, notes="Prefers a text the day before pickup.")
    signed_in_client(marcus).post(
        f"/customers/{renata}", data=form_of(client, renata, first_name="Renate")
    )

    response = browser.post(f"/customers/{renata}", data=danas_form)
    assert response.status_code == 409
    page = text(response)
    with client.app.state.pool.connection() as conn:
        [(changed_at,)] = conn.execute(
            "SELECT changed_at FROM customers WHERE id = %s", (renata,)
        ).fetchall()
    when = format_shop_time(changed_at, client.app.state.settings.shop_timezone)
    assert f"This customer was changed by Marcus Oyelaran at {when}" in page
    assert "Prefers a text the day before pickup." in page  # Dana's typing is kept
    assert f'href="/customers/{renata}/edit">load their version' in page
    assert '<input type="hidden" name="version" value="2">' in page  # Marcus's
    assert row(client, renata)[4] == "Locks."

    # Saving that form again replaces Marcus's version; both saves are in history.
    again = {**danas_form, "version": "2"}
    assert browser.post(f"/customers/{renata}", data=again).status_code == 200
    assert row(client, renata)[0] == "Renata"  # her whole form: Marcus's change is replaced
    assert row(client, renata)[4] == "Prefers a text the day before pickup."
    assert [(by, detail["field"]) for by, detail in edits(history_rows, renata)] == [
        ("Marcus Oyelaran", "first_name"),
        ("Dana Whitfield", "first_name"),
        ("Dana Whitfield", "notes"),
    ]


def test_two_staff_saving_at_the_same_moment(
    client, browser, signed_in_client, marcus, renata, history_rows
):
    browsers = {"Dana": browser, "Marcus": signed_in_client(marcus)}

    def save(who, form, start_together, answers, errors):
        try:
            start_together.wait()
            response = browsers[who].post(f"/customers/{renata}", data=form, follow_redirects=False)
            answers[who] = response.status_code
        except Exception as error:  # reported below
            errors.append(error)

    for round_number in range(20):
        start_together, answers, errors = threading.Barrier(2), {}, []
        threads = [
            threading.Thread(
                target=save,
                args=(
                    who,
                    form_of(client, renata, notes=f"{who} round {round_number}"),
                    start_together,
                    answers,
                    errors,
                ),
            )
            for who in browsers
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        assert sorted(answers.values()) == [303, 409], answers
        winner = next(who for who, status in answers.items() if status == 303)
        assert row(client, renata)[4] == f"{winner} round {round_number}"
        assert row(client, renata)[5] == round_number + 2

    assert len(edits(history_rows, renata)) == 20


# --- archived and unknown customers -------------------------------------------------------------


def test_an_archived_customer_can_not_be_edited(client, browser, renata, history_rows):
    form = form_of(client, renata, first_name="Renate")
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    archived = "Renata Kowalczyk is archived. Restore the customer first."

    opened = browser.get(f"/customers/{renata}/edit")
    assert opened.url.path == f"/customers/{renata}"
    assert archived in text(opened)

    posted = browser.post(f"/customers/{renata}", data=form)
    assert posted.url.path == f"/customers/{renata}"
    assert archived in text(posted)
    assert row(client, renata)[0] == "Renata"
    assert edits(history_rows, renata) == []


@pytest.mark.parametrize("method", ["get", "post"])
def test_an_unknown_customer(browser, method):
    if method == "get":
        response = browser.get("/customers/999999999/edit")
    else:
        response = browser.post("/customers/999999999", data={"version": "1"})
    assert response.status_code == 404


def test_a_form_without_a_version_was_not_made_by_rollcall(client, browser, renata):
    form = form_of(client, renata)
    del form["version"]
    assert browser.post(f"/customers/{renata}", data=form).status_code == 400
