"""The fixed wording of each kind of history line (audit-history spec: History on the customer
view, scenario "Wording"; design.md decision 6). Plain functions: no database."""

import pytest

from rollcall.inventory.history import describe


@pytest.mark.parametrize(
    ("action", "detail", "shown"),
    [
        ("customer_added", {}, "Added the customer"),
        ("customer_archived", {}, "Archived the customer"),
        ("customer_restored", {}, "Restored the customer"),
        ("set_added", {}, "Added the tire set"),
        ("checked_out", {"date": "2026-11-18"}, "Checked out"),
        ("set_archived", {}, "Archived the set"),
        ("set_restored", {}, "Restored the set"),
    ],
)
def test_simple_actions(action, detail, shown):
    assert describe(action, detail) == shown


@pytest.mark.parametrize(
    ("location", "ro_number", "shown"),
    [
        ("Rack B3", "48213", "Checked in at Rack B3, RO 48213"),
        ("Rack B3", None, "Checked in at Rack B3"),
        (None, "48213", "Checked in, RO 48213"),
        (None, None, "Checked in"),
    ],
)
def test_checked_in_leaves_out_what_is_missing(location, ro_number, shown):
    """Rows written before add-pdf-prefill have no invoice key, and read exactly as before."""
    detail = {"date": "2026-11-18", "location": location, "ro_number": ro_number}
    assert describe("checked_in", detail) == shown


@pytest.mark.parametrize(
    ("location", "ro_number", "shown"),
    [
        ("Rack B3", "48213", "Checked in at Rack B3, RO 48213, invoice 900123"),
        (None, "48213", "Checked in, RO 48213, invoice 900123"),
        ("Rack B3", None, "Checked in at Rack B3, invoice 900123"),
        (None, None, "Checked in, invoice 900123"),
    ],
)
def test_checked_in_from_an_invoice_names_it(location, ro_number, shown):
    """add-pdf-prefill design.md decision 9."""
    detail = {"date": "2026-11-18", "location": location, "ro_number": ro_number}
    assert describe("checked_in", detail | {"invoice": "900123"}) == shown


def changed(field, before, after, action="set_changed"):
    return describe(action, {"field": field, "from": before, "to": after})


@pytest.mark.parametrize(
    ("field", "before", "after", "shown"),
    [
        ("phones", ["(555) 014-2271"], ["(555) 014-2272"], "Changed the phone to (555) 014-2272"),
        (
            "phones",
            ["(555) 014-2271"],
            ["(555) 014-2271", "(555) 019-8830"],
            "Changed the phones to (555) 014-2271, (555) 019-8830",
        ),
        ("first_name", "Renata", "Renate", "Changed the first name to Renate"),
        ("last_name", "Kowalczyk", "Nowak", "Changed the last name to Nowak"),
        ("email", None, "r@example.com", "Changed the email to r@example.com"),
        ("email", "r@example.com", None, "Removed the email"),
    ],
)
def test_customer_changes(field, before, after, shown):
    assert changed(field, before, after, "customer_changed") == shown


@pytest.mark.parametrize(
    ("field", "before", "after", "shown"),
    [
        ("front_size", "225/60R17", "225/65R17", "Changed the size to 225/65R17"),
        ("rear_size", None, "255/55R17", "Changed the rear size to 255/55R17"),
        ("rear_size", "255/55R17", None, "Removed the rear size"),
        (
            "brand_model",
            "Alenza",
            "Alenza AS Ultra",
            "Changed the brand and model to Alenza AS Ultra",
        ),
        ("season", None, "all_season", "Changed the season to All-season"),
        ("season", "winter", None, "Removed the season"),
        ("on_wheels", True, False, "Changed how it is stored to Tires only"),
        ("on_wheels", False, True, "Changed how it is stored to On wheels"),
        ("wheel_description", None, "OEM alloys", "Changed the wheel description to OEM alloys"),
        ("lug_nuts", "unknown", "yes", "Changed the lug nuts to Yes"),
        ("center_caps", "yes", "no", "Changed the center caps to No"),
        ("centering_rings", "no", "unknown", "Changed the centering rings to Unknown"),
        ("tpms_sensors", "unknown", "yes", "Changed the TPMS sensors to Yes"),
        ("vehicle", None, "2019 Subaru Outback", "Changed the vehicle to 2019 Subaru Outback"),
        ("vin", None, "JF2EXAMPLE0000001", "Changed the VIN to JF2EXAMPLE0000001"),
        ("plate", "IL SMPL 123", None, "Removed the plate"),
        ("checked_in_on", "2026-11-18", "2026-11-17", "Changed the check-in date to 11/17/2026"),
        ("ro_number", "48213", "48214", "Changed the RO number to 48214"),
        ("location", "Rack B3", "Rack C2", "Changed the storage location to Rack C2"),
        ("location", "Rack B3", None, "Removed the storage location"),
    ],
)
def test_set_changes(field, before, after, shown):
    assert changed(field, before, after) == shown


@pytest.mark.parametrize("action", ["customer_changed", "set_changed"])
def test_notes_never_show_their_text(action):
    assert changed("notes", None, "Secret gate code 1234", action) == "Changed the notes"
    assert changed("notes", "Old", "New", action) == "Changed the notes"
    assert changed("notes", "Old", None, action) == "Removed the notes"
