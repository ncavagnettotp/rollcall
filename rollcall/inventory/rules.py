"""Checking and cleaning what staff type for customers, tire sets and stays (design.md
decision 4). Plain functions: no database, no web request.

Each check_* function returns (values, {}) when everything is right, or (None, errors) with one
message per form field name, worded as the approved mockups word them.
"""

import re
from dataclasses import dataclass
from datetime import date

from rollcall.views.customer import CustomerInput
from rollcall.views.tire_set import CheckInInput, Choice, Season, TireSetInput
from rollcall.web import format_shop_date

NAME_MAX = 80
NOTES_MAX = 2000
TEXT_MAX = 120  # brand and model, wheel description, vehicle, storage location
PLATE_MAX = 20
RO_MAX = 20
EMAIL_MAX = 254
VIN_LENGTH = 17

type Checked[T] = tuple[T | None, dict[str, str]]  # (values, {}) or (None, {field: message})


def _too_long(limit: int, length: int) -> str:
    return f"Use at most {limit} characters; this one has {length}."


def _one_line(typed: str) -> str:
    """Trimmed, with every run of spaces inside made one space."""
    return " ".join(typed.split())


def _optional(typed: str, field: str, limit: int, errors: dict[str, str]) -> str | None:
    """A one-line text that may be empty (None), checked against its limit."""
    text = _one_line(typed)
    if len(text) > limit:
        errors[field] = _too_long(limit, len(text))
    return text or None


def _notes(typed: str, errors: dict[str, str]) -> str | None:
    """Notes keep their lines; only the outer spaces go."""
    text = typed.strip()
    if len(text) > NOTES_MAX:
        errors["notes"] = _too_long(NOTES_MAX, len(text))
    return text or None


# --- tire sizes ---------------------------------------------------------------------------------

# After removing spaces, slashes and dashes, and uppercasing.
METRIC = re.compile(r"(?P<prefix>P|LT)?(?P<width>\d{3})(?P<aspect>\d{2})(?P<r>ZR|R)?(?P<rim>\d{2})")
FLOTATION = re.compile(
    r"(?P<prefix>LT)?(?P<diameter>\d{2})X(?P<width>\d{1,2})(?:\.(?P<decimals>\d{1,2}))?R?(?P<rim>\d{2})"
)
FLOTATION_DIGITS = re.compile(
    r"(?P<diameter>\d{2})(?P<width>\d{2})(?P<decimals>\d{2})(?P<rim>\d{2})"
)


def parse_size(typed: str) -> str | None:
    """A tire size in its standard form (225/60R17, LT265/70R17, 35x12.50R20), or None."""
    compact = re.sub(r"[\s/-]", "", typed).upper()
    if found := METRIC.fullmatch(compact):
        size = found.groupdict()
        r = size["r"] or "R"
        return f"{size['prefix'] or ''}{size['width']}/{size['aspect']}{r}{size['rim']}"
    found = FLOTATION.fullmatch(compact) or FLOTATION_DIGITS.fullmatch(compact)
    if found:
        size = found.groupdict()
        width = size["width"]
        if size["decimals"]:
            width += "." + size["decimals"].ljust(2, "0")  # 12.5 -> 12.50
        return f"{size.get('prefix') or ''}{size['diameter']}x{width}R{size['rim']}"
    return None


def size_digits(*sizes: str | None) -> str:
    """The digits of each size, space-separated: what search compares typed digits with."""
    return " ".join(re.sub(r"\D", "", size) for size in sizes if size)


# --- phones -------------------------------------------------------------------------------------


def parse_phone(typed: str) -> str | None:
    """A phone with 10 digits (or 11 starting with 1) as (555) 014-2271, or None."""
    digits = re.sub(r"\D", "", typed)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        return None
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


def phone_digits(phones: tuple[str, ...]) -> str:
    """The digits of every phone, space-separated: what search compares typed digits with."""
    return " ".join(re.sub(r"\D", "", phone) for phone in phones)


# --- customers ----------------------------------------------------------------------------------

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
EMAIL_PROBLEM = "Check the email address: a name, @ and a domain, e.g. name@example.com."
PHONE_PROBLEM = "Enter a full phone number, e.g. (555) 014-2271."


@dataclass(frozen=True)
class CustomerValues:
    first_name: str
    last_name: str
    phones: tuple[str, ...]  # at least one, each as (555) 014-2271
    email: str | None
    notes: str | None


def _name(typed: str, field: str, missing: str, errors: dict[str, str]) -> str:
    name = _one_line(typed)
    if not name:
        errors[field] = missing
    elif len(name) > NAME_MAX:
        errors[field] = _too_long(NAME_MAX, len(name))
    return name


def check_customer(typed: CustomerInput) -> Checked[CustomerValues]:
    errors: dict[str, str] = {}
    first_name = _name(typed.first_name, "first_name", "Enter a first name.", errors)
    last_name = _name(typed.last_name, "last_name", "Enter a last name.", errors)

    phones = []
    for row, phone in enumerate(typed.phones):
        if not phone.strip():
            continue  # the form always has one empty phone field more
        shown = parse_phone(phone)
        if shown is None:
            errors[f"phones-{row}"] = PHONE_PROBLEM
        else:
            phones.append(shown)
    if not phones and not any(name.startswith("phones-") for name in errors):
        errors["phones-0"] = "Enter a phone number."

    email = typed.email.strip()
    if email and len(email) > EMAIL_MAX:
        errors["email"] = _too_long(EMAIL_MAX, len(email))
    elif email and not EMAIL.fullmatch(email):
        errors["email"] = EMAIL_PROBLEM
    notes = _notes(typed.notes, errors)

    if errors:
        return None, errors
    return CustomerValues(first_name, last_name, tuple(phones), email or None, notes), {}


# --- tire sets ----------------------------------------------------------------------------------

CHOICES = {choice.value for choice in Choice}
SEASONS = {season.value for season in Season}
STORED = {"wheels": True, "tires": False}


@dataclass(frozen=True)
class TireSetValues:
    front_size: str
    rear_size: str | None
    brand_model: str | None
    on_wheels: bool
    wheel_description: str | None
    season: str | None  # a Season value
    lug_nuts: str  # a Choice value
    center_caps: str
    centering_rings: str
    tpms_sensors: str
    vehicle: str | None
    vin: str | None  # 17 capitals and digits
    plate: str | None
    notes: str | None


def _vin(typed: str, errors: dict[str, str]) -> str | None:
    vin = re.sub(r"[\s-]", "", typed).upper()
    if vin and not (len(vin) == VIN_LENGTH and vin.isascii() and vin.isalnum()):
        count = sum(1 for character in vin if character.isascii() and character.isalnum())
        errors["vin"] = f"A VIN has {VIN_LENGTH} letters and digits; this one has {count}."
    return vin or None


def check_tire_set(typed: TireSetInput) -> Checked[TireSetValues]:
    errors: dict[str, str] = {}
    front_size = parse_size(typed.front_size)
    if front_size is None:
        errors["front_size"] = "Enter a full size, e.g. 225/60R17 or 35x12.50R20."
    rear_size = None
    if typed.rear_size.strip():
        rear_size = parse_size(typed.rear_size)
        if rear_size is None:
            errors["rear_size"] = "Enter a full size, e.g. 255/55R17, or leave it empty."

    brand_model = _optional(typed.brand_model, "brand_model", TEXT_MAX, errors)
    if typed.on_wheels not in STORED:
        errors["on_wheels"] = "Choose On wheels or Tires only."
    wheel_description = _optional(typed.wheel_description, "wheel_description", TEXT_MAX, errors)
    season = typed.season or None
    if season is not None and season not in SEASONS:
        errors["season"] = "Choose Summer, Winter or All-season, or none."
    accessories = {}
    for field in ("lug_nuts", "center_caps", "centering_rings", "tpms_sensors"):
        accessories[field] = getattr(typed, field)
        if accessories[field] not in CHOICES:
            errors[field] = "Choose Unknown, Yes or No."
    vehicle = _optional(typed.vehicle, "vehicle", TEXT_MAX, errors)
    vin = _vin(typed.vin, errors)
    plate = _optional(typed.plate, "plate", PLATE_MAX, errors)
    notes = _notes(typed.notes, errors)

    if errors:
        return None, errors
    values = TireSetValues(
        front_size=front_size,
        rear_size=rear_size,
        brand_model=brand_model,
        on_wheels=STORED[typed.on_wheels],
        wheel_description=wheel_description,
        season=season,
        vehicle=vehicle,
        vin=vin,
        plate=plate,
        notes=notes,
        **accessories,
    )
    return values, {}


# --- stays --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StayValues:
    checked_in: date
    ro_number: str | None
    location: str | None


def check_stay(
    typed: CheckInInput, today: date, earliest: date | None = None
) -> Checked[StayValues]:
    """A check-in: the date may not be after today (the shop's) nor before `earliest`, the day
    the set's last stay ended."""
    errors: dict[str, str] = {}
    try:
        checked_in = date.fromisoformat(typed.checked_in.strip())
    except ValueError:
        checked_in = None
        errors["checked_in"] = "Enter a date."
    if checked_in and checked_in > today:
        errors["checked_in"] = "The date can't be after today."
    elif checked_in and earliest and checked_in < earliest:
        errors["checked_in"] = (
            f"Use {format_shop_date(earliest)} or later: the set was checked out that day."
        )
    ro_number = _optional(typed.ro_number, "ro_number", RO_MAX, errors)
    location = _optional(typed.location, "location", TEXT_MAX, errors)

    if errors:
        return None, errors
    return StayValues(checked_in, ro_number, location), {}
