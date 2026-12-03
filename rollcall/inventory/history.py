"""History rows in words (audit-history spec; design.md decision 6).

Each row's action and detail become one fixed sentence. A changed field reads "Changed the
<label> to <value>"; an emptied one "Removed the <label>"; notes never show their text.
"""

from datetime import date

from rollcall.views.tire_set import Choice, Season
from rollcall.web import format_shop_date

SIMPLE = {
    "customer_added": "Added the customer",
    "customer_archived": "Archived the customer",
    "customer_restored": "Restored the customer",
    "set_added": "Added the tire set",
    "checked_out": "Checked out",
    "set_archived": "Archived the set",
    "set_restored": "Restored the set",
}

LABELS = {
    "first_name": "first name",
    "last_name": "last name",
    "email": "email",
    "notes": "notes",
    "front_size": "size",
    "rear_size": "rear size",
    "brand_model": "brand and model",
    "season": "season",
    "wheel_description": "wheel description",
    "lug_nuts": "lug nuts",
    "center_caps": "center caps",
    "centering_rings": "centering rings",
    "tpms_sensors": "TPMS sensors",
    "vehicle": "vehicle",
    "vin": "VIN",
    "plate": "plate",
    "checked_in_on": "check-in date",
    "ro_number": "RO number",
    "location": "storage location",
}
ACCESSORIES = {"lug_nuts", "center_caps", "centering_rings", "tpms_sensors"}


def describe(action: str, detail: dict) -> str:
    if action in SIMPLE:
        return SIMPLE[action]
    if action == "checked_in":
        return _checked_in(detail)
    if action in ("customer_changed", "set_changed"):
        return _changed(detail["field"], detail["to"])
    raise ValueError(f"No wording for history action {action!r}")


def _checked_in(detail: dict) -> str:
    text = "Checked in"
    if detail.get("location"):
        text += f" at {detail['location']}"
    if detail.get("ro_number"):
        text += f", RO {detail['ro_number']}"
    if detail.get("invoice"):  # checked in from an invoice (add-pdf-prefill design 9)
        text += f", invoice {detail['invoice']}"
    return text


def _changed(field: str, to) -> str:
    if field == "on_wheels":
        return f"Changed how it is stored to {'On wheels' if to else 'Tires only'}"
    if field == "phones":
        label = "phone" if len(to) == 1 else "phones"
        return f"Changed the {label} to {', '.join(to)}"
    label = LABELS[field]
    if to is None:
        return f"Removed the {label}"
    if field == "notes":
        return "Changed the notes"
    return f"Changed the {label} to {_shown(field, to)}"


def _shown(field: str, value: str) -> str:
    if field == "season":
        return Season(value).label
    if field in ACCESSORIES:
        return Choice(value).label
    if field == "checked_in_on":
        return format_shop_date(date.fromisoformat(value))
    return value
