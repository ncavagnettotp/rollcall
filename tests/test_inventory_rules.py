"""Checking and cleaning what staff type for customers, tire sets and stays
(add-customers-and-tire-inventory design.md decision 4; customers and tire-inventory specs).

The rules are plain functions: no database, no web request.
"""

from dataclasses import replace
from datetime import date

import pytest

from rollcall.inventory import rules
from rollcall.views.customer import CustomerInput
from rollcall.views.tire_set import CheckInInput, TireSetInput

TODAY = date(2026, 11, 18)

# --- tire sizes ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "standard"),
    [
        ("225/60R17", "225/60R17"),
        ("225 60 17", "225/60R17"),
        ("225-60-17", "225/60R17"),
        ("225/60r17", "225/60R17"),
        ("2256017", "225/60R17"),
        ("  225/60 R17 ", "225/60R17"),
        ("P225/60R17", "P225/60R17"),
        ("LT265/70R17", "LT265/70R17"),
        ("lt265/70r17", "LT265/70R17"),
        ("245/40ZR18", "245/40ZR18"),
        ("35x12.50R20", "35x12.50R20"),
        ("35X12.5R20", "35x12.50R20"),
        ("35125020", "35x12.50R20"),
        ("35 x 12.50 R 20", "35x12.50R20"),
        ("LT35x12.50R20", "LT35x12.50R20"),
        ("33x10.5R15", "33x10.50R15"),
    ],
)
def test_a_size_typed_any_way_gets_its_standard_form(typed, standard):
    assert rules.parse_size(typed) == standard


@pytest.mark.parametrize(
    "typed", ["", "   ", "22555", "245", "abc", "225/60R1", "225/60R177", "225/6R17", "XL225/60R17"]
)
def test_something_that_is_not_a_size_gives_none(typed):
    assert rules.parse_size(typed) is None


def test_size_digits_hold_both_sizes_digits():
    assert rules.size_digits("225/60R17") == "2256017"
    assert rules.size_digits("275/35R21", "315/30R21") == "2753521 3153021"
    assert rules.size_digits("35x12.50R20", None) == "35125020"
    assert rules.size_digits("LT265/70R17") == "2657017"


# --- phones -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed", ["555.014.2271", "(555) 014-2271", "5550142271", "1-555-014-2271", "+1 555 014 2271"]
)
def test_a_phone_typed_any_way_is_shown_one_way(typed):
    assert rules.parse_phone(typed) == "(555) 014-2271"


@pytest.mark.parametrize("typed", ["555-01", "555 014 22711", "2-555-014-2271", "phone", ""])
def test_a_phone_without_10_digits_gives_none(typed):
    assert rules.parse_phone(typed) is None


def test_phone_digits_hold_every_phone():
    assert rules.phone_digits(("(555) 014-2271", "(555) 019-8830")) == "5550142271 5550198830"


# --- customers ----------------------------------------------------------------------------------

RENATA = CustomerInput("Renata", "Kowalczyk", ("(555) 014-2271",), "renata.k@example.com", "")


def test_a_good_customer_is_cleaned():
    typed = CustomerInput(
        " Renata  ", "Kowalczyk", ("555.014.2271", "", " 555 019 8830 "), " r@example.com ", "  "
    )
    values, errors = rules.check_customer(typed)
    assert errors == {}
    assert values == rules.CustomerValues(
        "Renata", "Kowalczyk", ("(555) 014-2271", "(555) 019-8830"), "r@example.com", None
    )


def test_spaces_inside_a_name_are_collapsed():
    values, _ = rules.check_customer(replace(RENATA, first_name="Mary   Ann"))
    assert values.first_name == "Mary Ann"


def test_the_three_mistakes_in_the_spec_are_named():
    typed = CustomerInput("Marisol", "", ("555-01",), "marisol.tb@", "")
    values, errors = rules.check_customer(typed)
    assert values is None
    assert errors == {
        "last_name": "Enter a last name.",
        "phones-0": "Enter a full phone number, e.g. (555) 014-2271.",
        "email": "Check the email address: a name, @ and a domain, e.g. name@example.com.",
    }


def test_no_phone_at_all_is_named_on_the_first_phone_field():
    _, errors = rules.check_customer(replace(RENATA, phones=("", "  ")))
    assert errors == {"phones-0": "Enter a phone number."}


def test_a_wrong_second_phone_is_named_on_its_own_field():
    _, errors = rules.check_customer(replace(RENATA, phones=("(555) 014-2271", "", "12")))
    assert errors == {"phones-2": "Enter a full phone number, e.g. (555) 014-2271."}


@pytest.mark.parametrize(
    ("field", "typed", "message"),
    [
        ("first_name", "", "Enter a first name."),
        ("first_name", "R" * 81, "Use at most 80 characters; this one has 81."),
        ("last_name", "  ", "Enter a last name."),
        (
            "email",
            "renata@example",
            "Check the email address: a name, @ and a domain, e.g. name@example.com.",
        ),
        (
            "email",
            "a b@example.com",
            "Check the email address: a name, @ and a domain, e.g. name@example.com.",
        ),
        ("notes", "x" * 2001, "Use at most 2000 characters; this one has 2001."),
    ],
)
def test_customer_mistakes(field, typed, message):
    _, errors = rules.check_customer(replace(RENATA, **{field: typed}))
    assert errors == {field: message}


def test_a_customer_needs_no_email_or_notes():
    values, errors = rules.check_customer(replace(RENATA, email="", notes=""))
    assert errors == {}
    assert (values.email, values.notes) == (None, None)


def test_notes_keep_their_lines_but_lose_outer_spaces():
    values, _ = rules.check_customer(replace(RENATA, notes="  Line one\nLine two  "))
    assert values.notes == "Line one\nLine two"


# --- tire sets ----------------------------------------------------------------------------------

ALENZA = TireSetInput(
    front_size="225/60R17",
    brand_model="Bridgestone Alenza",
    on_wheels="wheels",
    wheel_description="OEM alloys",
    season="summer",
    lug_nuts="yes",
    center_caps="unknown",
    centering_rings="no",
    tpms_sensors="yes",
    vehicle="2019 Subaru Outback",
    vin="JF2EXAMPLE0000001",
    plate="IL SMPL 123",
    notes="Wheel locks in the trunk.",
)


def test_a_good_set_is_cleaned():
    values, errors = rules.check_tire_set(
        replace(ALENZA, front_size="2256017", vin="jf2example0000001")
    )
    assert errors == {}
    assert values == rules.TireSetValues(
        front_size="225/60R17",
        rear_size=None,
        brand_model="Bridgestone Alenza",
        on_wheels=True,
        wheel_description="OEM alloys",
        season="summer",
        lug_nuts="yes",
        center_caps="unknown",
        centering_rings="no",
        tpms_sensors="yes",
        vehicle="2019 Subaru Outback",
        vin="JF2EXAMPLE0000001",
        plate="IL SMPL 123",
        notes="Wheel locks in the trunk.",
    )


def test_a_staggered_set_keeps_both_sizes():
    values, _ = rules.check_tire_set(replace(ALENZA, front_size="275/35R21", rear_size="3153021"))
    assert (values.front_size, values.rear_size) == ("275/35R21", "315/30R21")


def test_only_a_size_and_stored_are_needed_and_the_rest_is_unknown_or_empty():
    values, errors = rules.check_tire_set(TireSetInput(front_size="225/60R17", on_wheels="tires"))
    assert errors == {}
    assert values.on_wheels is False
    assert values.season is None
    assert (values.lug_nuts, values.center_caps, values.centering_rings, values.tpms_sensors) == (
        "unknown",
        "unknown",
        "unknown",
        "unknown",
    )
    assert values.brand_model is values.vehicle is values.vin is values.notes is None


def test_the_three_mistakes_in_the_form_errors_state_are_named():
    typed = replace(ALENZA, front_size="22555", rear_size="245", vin="JF2EXAMPLE00001")
    values, errors = rules.check_tire_set(typed)
    assert values is None
    assert errors == {
        "front_size": "Enter a full size, e.g. 225/60R17 or 35x12.50R20.",
        "rear_size": "Enter a full size, e.g. 255/55R17, or leave it empty.",
        "vin": "A VIN has 17 letters and digits; this one has 15.",
    }


@pytest.mark.parametrize(
    ("field", "typed", "message"),
    [
        ("front_size", "", "Enter a full size, e.g. 225/60R17 or 35x12.50R20."),
        ("on_wheels", "", "Choose On wheels or Tires only."),
        ("on_wheels", "both", "Choose On wheels or Tires only."),
        ("vin", "jf2example00001", "A VIN has 17 letters and digits; this one has 15."),
        ("vin", "JF2-EXAMPLE-00000", "A VIN has 17 letters and digits; this one has 15."),
        ("vin", "JF2EXAMPLE000000*", "A VIN has 17 letters and digits; this one has 16."),
        ("brand_model", "B" * 121, "Use at most 120 characters; this one has 121."),
        ("wheel_description", "W" * 121, "Use at most 120 characters; this one has 121."),
        ("vehicle", "V" * 121, "Use at most 120 characters; this one has 121."),
        ("plate", "P" * 21, "Use at most 20 characters; this one has 21."),
        ("notes", "n" * 2001, "Use at most 2000 characters; this one has 2001."),
        ("season", "spring", "Choose Summer, Winter or All-season, or none."),
        ("lug_nuts", "maybe", "Choose Unknown, Yes or No."),
    ],
)
def test_tire_set_mistakes(field, typed, message):
    _, errors = rules.check_tire_set(replace(ALENZA, **{field: typed}))
    assert errors == {field: message}


def test_a_vin_with_spaces_is_counted_without_them_and_stored_in_capitals():
    values, errors = rules.check_tire_set(replace(ALENZA, vin=" jf2 example 0000001 "))
    assert errors == {}
    assert values.vin == "JF2EXAMPLE0000001"


def test_an_empty_vin_is_allowed():
    values, errors = rules.check_tire_set(replace(ALENZA, vin="  "))
    assert errors == {}
    assert values.vin is None


# --- stays --------------------------------------------------------------------------------------


def test_a_good_check_in_is_cleaned():
    values, errors = rules.check_stay(CheckInInput("2026-11-18", " 48213 ", " Rack B3 "), TODAY)
    assert errors == {}
    assert values == rules.StayValues(date(2026, 11, 18), "48213", "Rack B3")


def test_a_check_in_needs_only_a_date():
    values, _ = rules.check_stay(CheckInInput("2026-11-01"), TODAY)
    assert values == rules.StayValues(date(2026, 11, 1), None, None)


@pytest.mark.parametrize("typed", ["", "11/18/2026", "2026-02-30", "tomorrow"])
def test_a_missing_or_malformed_date(typed):
    _, errors = rules.check_stay(CheckInInput(typed), TODAY)
    assert errors == {"checked_in": "Enter a date."}


def test_a_date_after_today():
    _, errors = rules.check_stay(CheckInInput("2026-11-19"), TODAY)
    assert errors == {"checked_in": "The date can't be after today."}


def test_a_date_before_the_last_check_out():
    earliest = date(2026, 4, 20)
    _, errors = rules.check_stay(CheckInInput("2026-04-19"), TODAY, earliest=earliest)
    assert errors == {"checked_in": "Use 4/20/2026 or later: the set was checked out that day."}
    values, errors = rules.check_stay(CheckInInput("2026-04-20"), TODAY, earliest=earliest)
    assert errors == {}


@pytest.mark.parametrize(
    ("field", "typed", "message"),
    [
        ("ro_number", "4" * 21, "Use at most 20 characters; this one has 21."),
        ("location", "L" * 121, "Use at most 120 characters; this one has 121."),
    ],
)
def test_stay_limits(field, typed, message):
    _, errors = rules.check_stay(replace(CheckInInput("2026-11-18"), **{field: typed}), TODAY)
    assert errors == {field: message}
