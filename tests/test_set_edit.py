"""Editing a tire set and, while it is in the shop, its current stay (tire-inventory spec:
Editing a tire set; audit-history spec: Every change is recorded; design.md decisions 5, 8
and 9)."""

import html
import threading
from datetime import date, timedelta

import pytest

from rollcall.web import format_shop_time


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
    return make_customer("Renata", "Kowalczyk")


def run(client, statement: str, params=()) -> None:
    with client.app.state.pool.connection() as conn:
        conn.execute(statement, params)


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def shop_today(client) -> date:
    return query(client, "SELECT (now() AT TIME ZONE 'America/Chicago')::date")[0][0]


def check_out(client, tire_set: int, day: date, by: int) -> None:
    """A check-out as task 4.1's will do it: the stay ends and the set's version goes up."""
    run(
        client,
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(), checked_out_by = %s"
        " WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (day, by, tire_set),
    )
    run(
        client,
        "UPDATE tire_sets SET version = version + 1, changed_at = now(), changed_by = %s"
        " WHERE id = %s",
        (by, tire_set),
    )


def set_row(client, tire_set: int) -> tuple:
    return query(
        client,
        "SELECT brand_model, front_size, size_digits, on_wheels, vehicle, notes, version"
        " FROM tire_sets WHERE id = %s",
        (tire_set,),
    )[0]


def edits(history_rows, customer: int) -> list[tuple]:
    return [
        (by, detail) for action, by, _, detail in history_rows(customer) if action == "set_changed"
    ]


def form_of(client, tire_set: int, **changes) -> dict:
    """The edit form as it is opened now, with some values changed."""
    [row] = query(
        client,
        "SELECT front_size, coalesce(rear_size, ''), coalesce(brand_model, ''),"
        " CASE WHEN on_wheels THEN 'wheels' ELSE 'tires' END, coalesce(wheel_description, ''),"
        " coalesce(season, ''), lug_nuts, center_caps, centering_rings, tpms_sensors,"
        " coalesce(vehicle, ''), coalesce(vin, ''), coalesce(plate, ''), coalesce(notes, ''),"
        " version FROM tire_sets WHERE id = %s",
        (tire_set,),
    )
    names = [
        "front_size",
        "rear_size",
        "brand_model",
        "on_wheels",
        "wheel_description",
        "season",
        "lug_nuts",
        "center_caps",
        "centering_rings",
        "tpms_sensors",
        "vehicle",
        "vin",
        "plate",
        "notes",
        "version",
    ]
    form = dict(zip(names, (str(value) for value in row), strict=True))
    stay = query(
        client,
        "SELECT checked_in_on, coalesce(ro_number, ''), coalesce(location, '') FROM stays"
        " WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (tire_set,),
    )
    if stay:
        form |= dict(zip(("checked_in", "ro_number", "location"), map(str, stay[0]), strict=True))
    return form | changes


@pytest.fixture
def in_shop(client, renata, make_set):
    """Renata's Alenza set: in the shop since 11/1/2026 at Rack B3 (RO 48213), after one stay
    that ended on 4/20/2026."""
    tire_set = make_set(renata, checked_in_on=date(2025, 11, 14), location="Rack A1")
    run(
        client,
        "UPDATE stays SET checked_out_on = '2026-04-20', checked_out_at = now(),"
        " checked_out_by = checked_in_by WHERE tire_set_id = %s",
        (tire_set,),
    )
    run(
        client,
        "INSERT INTO stays (tire_set_id, checked_in_on, ro_number, location, checked_in_by)"
        " SELECT id, '2026-11-01', '48213', 'Rack B3', created_by FROM tire_sets WHERE id = %s",
        (tire_set,),
    )
    return tire_set


# --- the form -----------------------------------------------------------------------------------


def test_the_edit_form_of_a_set_in_the_shop_shows_its_current_stay(browser, in_shop):
    response = browser.get(f"/sets/{in_shop}/edit")
    assert response.status_code == 200
    page = text(response)
    assert "<title>225/60R17 Bridgestone Alenza" in page
    assert "Edit tire set" in page
    assert f'<form method="post" action="/sets/{in_shop}"' in page
    assert '<input type="hidden" name="version" value="1">' in page
    assert 'name="checked_in" type="date" value="2026-11-01"' in page
    assert 'value="48213"' in page
    assert 'value="Rack B3"' in page
    assert 'value="Bridgestone Alenza"' in page
    assert f'href="/sets/{in_shop}"' in page  # Cancel


def test_the_edit_form_of_a_set_that_is_out_has_no_stay(client, browser, in_shop, dana):
    check_out(client, in_shop, date(2026, 11, 10), dana.id)
    page = text(browser.get(f"/sets/{in_shop}/edit"))
    assert 'name="checked_in"' not in page
    assert '<input type="hidden" name="version" value="2">' in page


# --- saving -------------------------------------------------------------------------------------


def test_saving_records_each_changed_field_with_before_and_after(
    client, browser, renata, in_shop, history_rows
):
    form = form_of(
        client,
        in_shop,
        brand_model="Bridgestone Alenza AS Ultra",
        front_size="2256517",
        on_wheels="tires",
        location="Rack C2",
    )
    response = browser.post(f"/sets/{in_shop}", data=form, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/sets/{in_shop}"
    assert set_row(client, in_shop) == (
        "Bridgestone Alenza AS Ultra",
        "225/65R17",
        "2256517",
        False,
        None,
        None,
        2,
    )
    assert edits(history_rows, renata) == [
        ("Dana Whitfield", {"field": "front_size", "from": "225/60R17", "to": "225/65R17"}),
        (
            "Dana Whitfield",
            {
                "field": "brand_model",
                "from": "Bridgestone Alenza",
                "to": "Bridgestone Alenza AS Ultra",
            },
        ),
        ("Dana Whitfield", {"field": "on_wheels", "from": True, "to": False}),
        ("Dana Whitfield", {"field": "location", "from": "Rack B3", "to": "Rack C2"}),
    ]
    assert query(
        client,
        "SELECT checked_in_on, ro_number, location FROM stays WHERE tire_set_id = %s"
        " ORDER BY checked_in_on",
        (in_shop,),
    ) == [(date(2025, 11, 14), None, "Rack A1"), (date(2026, 11, 1), "48213", "Rack C2")]
    page = text(browser.get(f"/customers/{renata}"))
    assert "Changed the brand and model to Bridgestone Alenza AS Ultra" in page
    assert "Changed the storage location to Rack C2" in page
    assert "Changed how it is stored to Tires only" in page


def test_changing_the_stays_date_and_ro(client, browser, renata, in_shop, history_rows):
    form = form_of(client, in_shop, checked_in="2026-10-31", ro_number="")
    browser.post(f"/sets/{in_shop}", data=form)
    assert edits(history_rows, renata) == [
        ("Dana Whitfield", {"field": "checked_in_on", "from": "2026-11-01", "to": "2026-10-31"}),
        ("Dana Whitfield", {"field": "ro_number", "from": "48213", "to": None}),
    ]
    page = text(browser.get(f"/customers/{renata}"))
    assert "Changed the check-in date to 10/31/2026" in page
    assert "Removed the RO number" in page


@pytest.mark.parametrize(
    ("day", "message"),
    [
        ("2026-04-19", "Use 4/20/2026 or later: the set was checked out that day."),
        (None, "The date can't be after today."),
    ],
)
def test_the_check_in_date_rules_apply(client, browser, in_shop, day, message):
    day = day or (shop_today(client) + timedelta(days=1)).isoformat()
    response = browser.post(f"/sets/{in_shop}", data=form_of(client, in_shop, checked_in=day))
    assert response.status_code == 422
    assert message in text(response)
    assert set_row(client, in_shop)[-1] == 1


def test_saving_without_changes_adds_nothing(client, browser, renata, in_shop, history_rows):
    assert browser.post(f"/sets/{in_shop}", data=form_of(client, in_shop)).status_code == 200
    assert set_row(client, in_shop)[-1] == 1
    assert edits(history_rows, renata) == []


def test_notes_are_recorded_without_their_text(client, browser, renata, in_shop, history_rows):
    browser.post(f"/sets/{in_shop}", data=form_of(client, in_shop, notes="Gate code 1234"))
    assert "Changed the notes" in text(browser.get(f"/customers/{renata}"))
    assert "Gate code 1234" not in text(browser.get(f"/customers/{renata}"))


def test_mistakes_are_named_and_nothing_is_saved(client, browser, in_shop):
    form = form_of(client, in_shop, front_size="22555", on_wheels="")
    response = browser.post(f"/sets/{in_shop}", data=form)
    assert response.status_code == 422
    page = text(response)
    assert "Two values need fixing before the set can be saved." in page
    assert '<input type="hidden" name="version" value="1">' in page
    assert set_row(client, in_shop)[1] == "225/60R17"


# --- someone else saved first -------------------------------------------------------------------


def test_a_stale_save_shows_who_changed_it_and_keeps_the_typed_values(
    client, browser, signed_in_client, marcus, renata, in_shop, history_rows
):
    danas_form = form_of(client, in_shop, notes="Customer asked for nitrogen fill on return.")
    signed_in_client(marcus).post(
        f"/sets/{in_shop}", data=form_of(client, in_shop, vehicle="2019 Subaru Outback")
    )

    response = browser.post(f"/sets/{in_shop}", data=danas_form)
    assert response.status_code == 409
    page = text(response)
    [(changed_at,)] = query(client, "SELECT changed_at FROM tire_sets WHERE id = %s", (in_shop,))
    when = format_shop_time(changed_at, client.app.state.settings.shop_timezone)
    assert f"This set was changed by Marcus Oyelaran at {when}" in page
    assert "Customer asked for nitrogen fill on return." in page
    assert f'href="/sets/{in_shop}/edit">load their version' in page
    assert '<input type="hidden" name="version" value="2">' in page
    assert set_row(client, in_shop)[5] is None

    assert browser.post(f"/sets/{in_shop}", data={**danas_form, "version": "2"}).status_code == 200
    assert set_row(client, in_shop)[4:6] == (None, "Customer asked for nitrogen fill on return.")
    assert [(by, d["field"]) for by, d in edits(history_rows, renata)] == [
        ("Marcus Oyelaran", "vehicle"),
        ("Dana Whitfield", "vehicle"),
        ("Dana Whitfield", "notes"),
    ]


def test_checked_out_while_being_edited(client, browser, marcus, in_shop):
    danas_form = form_of(client, in_shop, location="Rack C2")
    check_out(client, in_shop, shop_today(client), marcus.id)
    response = browser.post(f"/sets/{in_shop}", data=danas_form)
    assert response.status_code == 409
    page = text(response)
    assert "This set was changed by Marcus Oyelaran" in page
    assert 'name="checked_in"' not in page  # the set is out now: no stay to edit
    assert query(
        client, "SELECT location FROM stays WHERE tire_set_id = %s ORDER BY id DESC", (in_shop,)
    )[0] == ("Rack B3",)


def test_two_staff_saving_at_the_same_moment(
    client, browser, signed_in_client, marcus, renata, in_shop, history_rows
):
    browsers = {"Dana": browser, "Marcus": signed_in_client(marcus)}

    def save(who, form, start_together, answers, errors):
        try:
            start_together.wait()
            response = browsers[who].post(f"/sets/{in_shop}", data=form, follow_redirects=False)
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
                    form_of(client, in_shop, location=f"{who} {round_number}"),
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
        assert query(
            client,
            "SELECT location FROM stays WHERE tire_set_id = %s AND checked_out_on IS NULL",
            (in_shop,),
        ) == [(f"{winner} {round_number}",)]
        assert set_row(client, in_shop)[-1] == round_number + 2

    assert len(edits(history_rows, renata)) == 20


# --- archived and unknown sets ------------------------------------------------------------------


def test_an_archived_set_can_not_be_edited(client, browser, in_shop, dana):
    form = form_of(client, in_shop, notes="New")
    check_out(client, in_shop, shop_today(client), dana.id)
    run(client, "UPDATE tire_sets SET archived_at = now() WHERE id = %s", (in_shop,))
    archived = "This set is archived. Restore it first."

    opened = browser.get(f"/sets/{in_shop}/edit")
    assert opened.url.path == f"/sets/{in_shop}"
    assert archived in text(opened)

    posted = browser.post(f"/sets/{in_shop}", data={**form, "version": "2"})
    assert posted.url.path == f"/sets/{in_shop}"
    assert archived in text(posted)
    assert set_row(client, in_shop)[5] is None


def test_a_set_of_an_archived_customer_can_not_be_edited(client, browser, renata, in_shop, dana):
    form = form_of(client, in_shop, notes="New")
    check_out(client, in_shop, shop_today(client), dana.id)
    run(client, "UPDATE customers SET archived_at = now() WHERE id = %s", (renata,))
    archived = "Renata Kowalczyk is archived. Restore the customer first."
    assert archived in text(browser.get(f"/sets/{in_shop}/edit"))
    assert archived in text(browser.post(f"/sets/{in_shop}", data={**form, "version": "2"}))
    assert set_row(client, in_shop)[5] is None


@pytest.mark.parametrize("method", ["get", "post"])
def test_an_unknown_set(browser, method):
    if method == "get":
        response = browser.get("/sets/999999999/edit")
    else:
        response = browser.post("/sets/999999999", data={"version": "1"})
    assert response.status_code == 404


# --- the gallery shows what the real form does (design.md decision 9) ----------------------------


@pytest.mark.parametrize("state", ["edit", "save-conflict"])
def test_the_gallery_edit_states_show_the_current_stay(state):
    from rollcall.mockups import tire_set_samples

    page = {"edit": tire_set_samples.edit, "save-conflict": tire_set_samples.save_conflict}[state]()
    form = page["page"].form
    assert form.check_in is not None
    assert (form.check_in.ro_number, form.check_in.location) == ("48213", "Rack B3")
