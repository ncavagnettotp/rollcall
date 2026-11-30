"""Adding a tire set, checked in as it is saved (tire-inventory spec: Tire set details, Tire
sizes, Adding a tire set; design.md decisions 8 and 10)."""

import html
from datetime import date, timedelta

import pytest

from rollcall.accounts import sessions
from rollcall.accounts import store as account_store


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


@pytest.fixture
def renata(make_customer):
    return make_customer("Renata", "Kowalczyk")


def shop_today(client) -> date:
    with client.app.state.pool.connection() as conn:
        return conn.execute("SELECT (now() AT TIME ZONE 'America/Chicago')::date").fetchone()[0]


def typed(client, **changes) -> dict:
    form = {
        "checked_in": shop_today(client).isoformat(),
        "ro_number": "48213",
        "location": "Rack B3",
        "front_size": "2256017",
        "rear_size": "",
        "brand_model": "Bridgestone Alenza",
        "season": "summer",
        "on_wheels": "wheels",
        "wheel_description": "OEM alloys",
        "lug_nuts": "yes",
        "center_caps": "unknown",
        "centering_rings": "no",
        "tpms_sensors": "yes",
        "vehicle": "2019 Subaru Outback",
        "vin": "jf2example0000001",
        "plate": "IL SMPL 123",
        "notes": "Wheel locks in the trunk.",
    }
    return form | changes


def sets_of(client, customer: int) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT id, front_size, rear_size, size_digits, brand_model, season, on_wheels,"
            " wheel_description, lug_nuts, center_caps, centering_rings, tpms_sensors, vehicle,"
            " vin, plate, notes, version FROM tire_sets WHERE customer_id = %s ORDER BY id",
            (customer,),
        ).fetchall()


def waiting_messages(client, browser) -> list[dict]:
    [token] = {cookie.value for cookie in browser.cookies.jar if cookie.name == sessions.COOKIE}
    with client.app.state.pool.connection() as conn:
        row = conn.execute(
            "SELECT flash FROM sessions WHERE token_hash = %s", (account_store.token_hash(token),)
        ).fetchone()
    return row[0] or []


# --- the form -----------------------------------------------------------------------------------


def test_add_tire_set_opens_the_form_with_todays_check_in(client, browser, renata):
    response = browser.get(f"/customers/{renata}/sets/new")
    assert response.status_code == 200
    page = text(response)
    assert "<title>New tire set" in page
    assert f'<form method="post" action="/customers/{renata}/sets"' in page
    assert f'id="f-checked_in" name="checked_in" type="date" value="{shop_today(client)}"' in page
    assert "Save and check in" in page
    assert "Renata Kowalczyk" in page
    assert f'href="/customers/{renata}"' in page  # the customer, and Cancel
    for name in ("front_size", "rear_size", "brand_model", "vin", "plate", "notes", "location"):
        assert f'name="{name}"' in page
    assert 'name="lug_nuts" value="unknown" checked' in page


# --- saving -------------------------------------------------------------------------------------


def test_saving_makes_the_set_checked_in_with_its_first_stay(
    client, browser, renata, stay_rows, history_rows
):
    response = browser.post(f"/customers/{renata}/sets", data=typed(client), follow_redirects=False)

    [(tire_set, *values)] = sets_of(client, renata)
    assert response.status_code == 303
    assert response.headers["location"] == f"/sets/{tire_set}"
    assert values == [
        "225/60R17",
        None,
        "2256017",
        "Bridgestone Alenza",
        "summer",
        True,
        "OEM alloys",
        "yes",
        "unknown",
        "no",
        "yes",
        "2019 Subaru Outback",
        "JF2EXAMPLE0000001",
        "IL SMPL 123",
        "Wheel locks in the trunk.",
        1,
    ]
    assert stay_rows(tire_set) == [(shop_today(client), "48213", "Rack B3", None)]
    assert history_rows(renata)[1:] == [
        ("set_added", "Dana Whitfield", tire_set, {}),
        (
            "checked_in",
            "Dana Whitfield",
            tire_set,
            {"date": shop_today(client).isoformat(), "ro_number": "48213", "location": "Rack B3"},
        ),
    ]
    assert waiting_messages(client, browser) == [
        {"text": "Checked in. Rack B3, RO 48213.", "kind": "success"}
    ]


@pytest.mark.parametrize(
    ("location", "ro_number", "message"),
    [
        ("", "48213", "Checked in. RO 48213."),
        ("Rack B3", "", "Checked in. Rack B3."),
        ("", "", "Checked in."),
    ],
)
def test_the_message_leaves_out_what_is_missing(
    client, browser, renata, location, ro_number, message
):
    form = typed(client, location=location, ro_number=ro_number)
    browser.post(f"/customers/{renata}/sets", data=form, follow_redirects=False)
    assert waiting_messages(client, browser) == [{"text": message, "kind": "success"}]


def test_a_staggered_set_and_an_earlier_check_in_date(client, browser, renata, stay_rows):
    earlier = shop_today(client) - timedelta(days=60)
    form = typed(
        client, front_size="275/35R21", rear_size="315 30 21", checked_in=earlier.isoformat()
    )
    browser.post(f"/customers/{renata}/sets", data=form, follow_redirects=False)
    [(tire_set, front, rear, digits, *_)] = sets_of(client, renata)
    assert (front, rear, digits) == ("275/35R21", "315/30R21", "2753521 3153021")
    assert stay_rows(tire_set)[0][0] == earlier


def test_untouched_accessories_and_only_the_needed_values(client, browser, renata):
    form = {
        "checked_in": shop_today(client).isoformat(),
        "front_size": "225/60R17",
        "on_wheels": "tires",
        "lug_nuts": "unknown",
        "center_caps": "unknown",
        "centering_rings": "unknown",
        "tpms_sensors": "unknown",
    }
    response = browser.post(f"/customers/{renata}/sets", data=form, follow_redirects=False)
    assert response.status_code == 303
    [row] = sets_of(client, renata)
    assert row[5:12] == (None, False, None, "unknown", "unknown", "unknown", "unknown")


# --- mistakes -----------------------------------------------------------------------------------


def test_the_three_mistakes_in_the_spec_are_named(client, browser, renata, history_rows):
    form = typed(client, front_size="22555", rear_size="245", vin="JF2EXAMPLE00001")
    response = browser.post(f"/customers/{renata}/sets", data=form)
    assert response.status_code == 422
    page = text(response)
    assert "Three values need fixing before the set can be saved." in page
    assert "Enter a full size, e.g. 225/60R17 or 35x12.50R20." in page
    assert "Enter a full size, e.g. 255/55R17, or leave it empty." in page
    assert "A VIN has 17 letters and digits; this one has 15." in page
    assert 'value="22555"' in page
    assert 'value="JF2EXAMPLE00001"' in page
    assert 'value="Rack B3"' in page  # the check-in is kept too
    assert sets_of(client, renata) == []
    assert len(history_rows(renata)) == 1  # only "Added the customer"


def test_stored_not_chosen_is_named_beside_the_choice(client, browser, renata):
    form = typed(client)
    del form["on_wheels"]
    response = browser.post(f"/customers/{renata}/sets", data=form)
    assert response.status_code == 422
    assert (
        '<small id="e-on_wheels" class="rc-error">Choose On wheels or Tires only.</small>'
        in text(response)
    )


def test_a_check_in_date_after_today(client, browser, renata):
    tomorrow = shop_today(client) + timedelta(days=1)
    response = browser.post(
        f"/customers/{renata}/sets", data=typed(client, checked_in=tomorrow.isoformat())
    )
    assert response.status_code == 422
    assert "The date can't be after today." in text(response)
    assert sets_of(client, renata) == []


# --- archived and unknown customers -------------------------------------------------------------


def test_an_archived_customer_gets_no_new_sets(client, browser, renata, history_rows):
    with client.app.state.pool.connection() as conn:
        conn.execute("UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    archived = "Renata Kowalczyk is archived. Restore the customer first."

    opened = browser.get(f"/customers/{renata}/sets/new")
    assert opened.url.path == f"/customers/{renata}"
    assert archived in text(opened)

    posted = browser.post(f"/customers/{renata}/sets", data=typed(client))
    assert posted.url.path == f"/customers/{renata}"
    assert archived in text(posted)
    assert sets_of(client, renata) == []


@pytest.mark.parametrize("method", ["get", "post"])
def test_an_unknown_customer(client, browser, method):
    if method == "get":
        response = browser.get("/customers/999999999/sets/new")
    else:
        response = browser.post("/customers/999999999/sets", data=typed(client))
    assert response.status_code == 404
