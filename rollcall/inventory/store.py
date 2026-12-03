"""All SQL for customers, tire sets, stays and their history (design.md decisions 2, 3 and 5).

Functions that change data take a connection inside a transaction (db.transaction) and add the
history rows for what they change in that same transaction, so a change and its history are
saved together or not at all.
"""

from dataclasses import dataclass
from datetime import date, datetime

import psycopg
from psycopg.types.json import Jsonb

from rollcall.inventory import rules
from rollcall.inventory.rules import CustomerValues, StayValues, TireSetValues


def record_history(
    conn: psycopg.Connection,
    *,
    by: int,
    customer_id: int,
    action: str,
    tire_set_id: int | None = None,
    detail: dict | None = None,
) -> None:
    """Add a row to inventory_history, which can only grow."""
    conn.execute(
        "INSERT INTO inventory_history (by_account_id, customer_id, tire_set_id, action, detail)"
        " VALUES (%s, %s, %s, %s, %s)",
        (by, customer_id, tire_set_id, action, Jsonb(detail or {})),
    )


# --- customers ----------------------------------------------------------------------------------


def insert_customer(conn: psycopg.Connection, values: CustomerValues, *, by: int) -> int:
    """Save a new customer and its "added" history row; returns its id."""
    customer_id = conn.execute(
        "INSERT INTO customers (first_name, last_name, phones, phone_digits, email, notes,"
        " created_by, changed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            values.first_name,
            values.last_name,
            list(values.phones),
            rules.phone_digits(values.phones),
            values.email,
            values.notes,
            by,
            by,
        ),
    ).fetchone()[0]
    record_history(conn, by=by, customer_id=customer_id, action="customer_added")
    return customer_id


@dataclass(frozen=True)
class Duplicate:
    id: int
    name: str
    phones: tuple[str, ...]
    archived: bool


def find_duplicates(conn: psycopg.Connection, values: CustomerValues) -> list[Duplicate]:
    """Customers, archived ones too, with the same name (ignoring case; spaces are already
    collapsed by the rules) or any of the same phones. Advice only: never a lock or a rule."""
    digits = rules.phone_digits(values.phones).split()
    rows = conn.execute(
        "SELECT id, first_name || ' ' || last_name, phones, archived_at IS NOT NULL"
        " FROM customers"
        " WHERE (lower(first_name) = lower(%s) AND lower(last_name) = lower(%s))"
        "    OR string_to_array(phone_digits, ' ') && %s::text[]"
        " ORDER BY last_name, first_name, id",
        (values.first_name, values.last_name, digits),
    ).fetchall()
    return [Duplicate(id, name, tuple(phones), archived) for id, name, phones, archived in rows]


# --- tire sets ----------------------------------------------------------------------------------


def insert_tire_set(
    conn: psycopg.Connection,
    customer_id: int,
    values: TireSetValues,
    stay: StayValues,
    *,
    by: int,
    invoice_id: int | None = None,
) -> int:
    """Save a new set already checked in (its first stay, with the invoice it was filled from, if
    any), with its "added" and "checked in" history rows; returns its id."""
    tire_set_id = conn.execute(
        "INSERT INTO tire_sets (customer_id, front_size, rear_size, size_digits, brand_model,"
        " on_wheels, wheel_description, season, lug_nuts, center_caps, centering_rings,"
        " tpms_sensors, vehicle, vin, plate, notes, created_by, changed_by)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " RETURNING id",
        (
            customer_id,
            values.front_size,
            values.rear_size,
            rules.size_digits(values.front_size, values.rear_size),
            values.brand_model,
            values.on_wheels,
            values.wheel_description,
            values.season,
            values.lug_nuts,
            values.center_caps,
            values.centering_rings,
            values.tpms_sensors,
            values.vehicle,
            values.vin,
            values.plate,
            values.notes,
            by,
            by,
        ),
    ).fetchone()[0]
    record_history(
        conn, by=by, customer_id=customer_id, tire_set_id=tire_set_id, action="set_added"
    )
    start_stay(conn, customer_id, tire_set_id, stay, by=by, invoice_id=invoice_id)
    return tire_set_id


def start_stay(
    conn: psycopg.Connection,
    customer_id: int,
    tire_set_id: int,
    stay: StayValues,
    *,
    by: int,
    invoice_id: int | None = None,
) -> None:
    """Check a set in: a new open stay and its history row. The caller has checked the set is
    out; the database refuses a second open stay all the same. With an invoice, the stay links
    it and the history row names its number, when it has one (add-pdf-prefill design 9)."""
    number = conn.execute(
        "INSERT INTO stays (tire_set_id, checked_in_on, ro_number, location, checked_in_by,"
        " invoice_id) VALUES (%s, %s, %s, %s, %s, %s)"
        " RETURNING (SELECT read_values ->> 'invoice_number' FROM invoices WHERE id = %s)",
        (tire_set_id, stay.checked_in, stay.ro_number, stay.location, by, invoice_id, invoice_id),
    ).fetchone()[0]
    detail = {
        "date": stay.checked_in.isoformat(),
        "ro_number": stay.ro_number,
        "location": stay.location,
    }
    if number:
        detail["invoice"] = number
    record_history(
        conn,
        by=by,
        customer_id=customer_id,
        tire_set_id=tire_set_id,
        action="checked_in",
        detail=detail,
    )


# --- reading ------------------------------------------------------------------------------------

# Every id in the tables is a bigint; anything larger can't exist (and would be a query error).
LARGEST_ID = 2**63 - 1


def shop_today(conn: psycopg.Connection, shop_timezone: str) -> date:
    return conn.execute("SELECT (now() AT TIME ZONE %s)::date", (shop_timezone,)).fetchone()[0]


@dataclass(frozen=True)
class CustomerRow:
    id: int
    first_name: str
    last_name: str
    phones: tuple[str, ...]
    email: str | None
    notes: str | None
    archived_on: date | None  # in the shop's time zone
    version: int

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}"


def read_customer(conn: psycopg.Connection, customer_id: int, shop_timezone: str):
    """The customer, or None when there is no such customer."""
    if not 0 < customer_id <= LARGEST_ID:
        return None
    row = conn.execute(
        "SELECT id, first_name, last_name, phones, email, notes,"
        " (archived_at AT TIME ZONE %s)::date, version FROM customers WHERE id = %s",
        (shop_timezone, customer_id),
    ).fetchone()
    if row is None:
        return None
    id, first_name, last_name, phones, email, notes, archived_on, version = row
    return CustomerRow(id, first_name, last_name, tuple(phones), email, notes, archived_on, version)


@dataclass(frozen=True)
class SetRow:
    """A tire set as lists show it: its name parts, where it is and since when."""

    id: int
    customer_id: int
    front_size: str
    rear_size: str | None
    brand_model: str | None
    vehicle: str | None
    archived_on: date | None  # in the shop's time zone
    checked_in_on: date | None  # the open stay's, while in the shop
    ro_number: str | None  # the open stay's
    location: str | None  # the open stay's
    last_checked_out_on: date | None
    in_too_long: bool  # in the shop longer than the shop's "in too long" setting


# The sets' list columns. "In too long": in the shop, and checked in before the same day
# too_long_months ago (shop today 11/18/2026 with 6 months: 5/17 is in too long, 5/18 not).
SET_COLUMNS = """
       s.id, s.customer_id, s.front_size, s.rear_size, s.brand_model, s.vehicle,
       (s.archived_at AT TIME ZONE %(tz)s)::date,
       o.checked_in_on, o.ro_number, o.location,
       (SELECT max(checked_out_on) FROM stays past WHERE past.tire_set_id = s.id),
       coalesce(o.checked_in_on < (now() AT TIME ZONE %(tz)s)::date
                                  - make_interval(months => settings.too_long_months), false)
"""
SET_FROM = """
FROM tire_sets s
LEFT JOIN stays o ON o.tire_set_id = s.id AND o.checked_out_on IS NULL
CROSS JOIN shop_settings settings
"""
SET_ROWS = "SELECT" + SET_COLUMNS + SET_FROM


def customer_sets(conn: psycopg.Connection, customer_id: int, shop_timezone: str) -> list[SetRow]:
    rows = conn.execute(
        SET_ROWS + " WHERE s.customer_id = %(customer)s ORDER BY s.id",
        {"tz": shop_timezone, "customer": customer_id},
    ).fetchall()
    return [SetRow(*row) for row in rows]


@dataclass(frozen=True)
class HistoryRow:
    at: datetime
    by: str  # the staff member's name
    action: str
    detail: dict
    tire_set_id: int | None
    front_size: str | None  # the set's name parts as they are now, for its link
    rear_size: str | None
    brand_model: str | None


def customer_history(conn: psycopg.Connection, customer_id: int) -> list[HistoryRow]:
    """The customer's and their sets' history, newest first (rows saved together: last first)."""
    rows = conn.execute(
        "SELECT h.at, a.name, h.action, h.detail, h.tire_set_id,"
        "       t.front_size, t.rear_size, t.brand_model"
        " FROM inventory_history h"
        " JOIN staff_accounts a ON a.id = h.by_account_id"
        " LEFT JOIN tire_sets t ON t.id = h.tire_set_id"
        " WHERE h.customer_id = %s ORDER BY h.at DESC, h.id DESC",
        (customer_id,),
    ).fetchall()
    return [HistoryRow(*row) for row in rows]


# --- changing a customer ------------------------------------------------------------------------


@dataclass(frozen=True)
class LockedCustomer:
    """A customer locked until the transaction ends, as it is now."""

    id: int
    name: str
    values: CustomerValues
    archived: bool
    version: int
    changed_by: str  # their name
    changed_at: datetime


def lock_customer(conn: psycopg.Connection, customer_id: int) -> LockedCustomer | None:
    """Lock the customer's row (always before any of their sets' rows: design.md decision 5)."""
    if not 0 < customer_id <= LARGEST_ID:
        return None
    # No join: a row locked after waiting is re-read as the other transaction left it, and a join
    # would be checked against the old changed_by, dropping the row. The name is looked up after.
    row = conn.execute(
        "SELECT c.id, c.first_name, c.last_name, c.phones, c.email, c.notes,"
        " c.archived_at IS NOT NULL, c.version,"
        " (SELECT a.name FROM staff_accounts a WHERE a.id = c.changed_by), c.changed_at"
        " FROM customers c WHERE c.id = %s FOR UPDATE",
        (customer_id,),
    ).fetchone()
    if row is None:
        return None
    id, first, last, phones, email, notes, archived, version, changed_by, changed_at = row
    values = CustomerValues(first, last, tuple(phones), email, notes)
    return LockedCustomer(id, f"{first} {last}", values, archived, version, changed_by, changed_at)


CUSTOMER_FIELDS = ("first_name", "last_name", "phones", "email", "notes")


def update_customer(
    conn: psycopg.Connection, customer: LockedCustomer, values: CustomerValues, *, by: int
) -> list[str]:
    """Save the new values of a locked customer, with one history row per changed field (before
    and after), and return the changed fields. Nothing changed: nothing saved, version kept."""
    changed = [
        field
        for field in CUSTOMER_FIELDS
        if getattr(values, field) != getattr(customer.values, field)
    ]
    if not changed:
        return []
    conn.execute(
        "UPDATE customers SET first_name = %s, last_name = %s, phones = %s, phone_digits = %s,"
        " email = %s, notes = %s, version = version + 1, changed_at = now(), changed_by = %s"
        " WHERE id = %s",
        (
            values.first_name,
            values.last_name,
            list(values.phones),
            rules.phone_digits(values.phones),
            values.email,
            values.notes,
            by,
            customer.id,
        ),
    )
    for field in changed:
        before, after = getattr(customer.values, field), getattr(values, field)
        if field == "phones":
            before, after = list(before), list(after)
        record_history(
            conn,
            by=by,
            customer_id=customer.id,
            action="customer_changed",
            detail={"field": field, "from": before, "to": after},
        )
    return changed


def lock_sets_in_shop(conn: psycopg.Connection, customer_id: int) -> int:
    """Lock all the customer's sets (after the customer: design.md decision 5) and count those
    in the shop."""
    conn.execute(
        "SELECT id FROM tire_sets WHERE customer_id = %s ORDER BY id FOR UPDATE", (customer_id,)
    )
    return conn.execute(
        "SELECT count(*) FROM stays o JOIN tire_sets s ON s.id = o.tire_set_id"
        " WHERE s.customer_id = %s AND o.checked_out_on IS NULL",
        (customer_id,),
    ).fetchone()[0]


def set_customer_archived(
    conn: psycopg.Connection, customer: LockedCustomer, archived: bool, *, by: int
) -> None:
    """Archive or restore a locked customer, with its history row."""
    conn.execute(
        "UPDATE customers SET archived_at = CASE WHEN %s THEN now() END, version = version + 1,"
        " changed_at = now(), changed_by = %s WHERE id = %s",
        (archived, by, customer.id),
    )
    action = "customer_archived" if archived else "customer_restored"
    record_history(conn, by=by, customer_id=customer.id, action=action)


@dataclass(frozen=True)
class LastChange:
    by: str  # the staff member's name
    at: datetime


def last_change(
    conn: psycopg.Connection, customer_id: int, action: str, tire_set_id: int | None = None
) -> LastChange | None:
    """Who last did this to the customer (or one of their sets) and when: for the "Already …
    by <name> at <time>." messages."""
    row = conn.execute(
        "SELECT a.name, h.at FROM inventory_history h"
        " JOIN staff_accounts a ON a.id = h.by_account_id"
        " WHERE h.customer_id = %s AND h.action = %s"
        " AND h.tire_set_id IS NOT DISTINCT FROM %s"
        " ORDER BY h.at DESC, h.id DESC LIMIT 1",
        (customer_id, action, tire_set_id),
    ).fetchone()
    return LastChange(*row) if row else None


# --- reading one tire set -----------------------------------------------------------------------


@dataclass(frozen=True)
class TireSetRow:
    """Everything the tire set page shows about the set."""

    summary: SetRow  # name parts, status, where it is, in too long
    values: TireSetValues
    version: int


def read_tire_set(conn: psycopg.Connection, tire_set_id: int, shop_timezone: str):
    """The set, or None when there is no such set."""
    if not 0 < tire_set_id <= LARGEST_ID:
        return None
    row = conn.execute(
        "SELECT s.front_size, s.rear_size, s.brand_model, s.on_wheels, s.wheel_description,"
        " s.season, s.lug_nuts, s.center_caps, s.centering_rings, s.tpms_sensors, s.vehicle,"
        " s.vin, s.plate, s.notes, s.version," + SET_COLUMNS + SET_FROM + " WHERE s.id = %(set)s",
        {"tz": shop_timezone, "set": tire_set_id},
    ).fetchone()
    if row is None:
        return None
    return TireSetRow(SetRow(*row[15:]), TireSetValues(*row[:14]), row[14])


@dataclass(frozen=True)
class StayRow:
    checked_in_on: date
    ro_number: str | None
    location: str | None
    checked_out_on: date | None  # None for the stay in the shop now
    invoice_id: int | None = None  # the invoice it was checked in from
    invoice_number: str = ""  # that invoice's number, "" when none was read


def stays(conn: psycopg.Connection, tire_set_id: int) -> list[StayRow]:
    """The set's stays, newest first, each with the invoice it was checked in from, if any."""
    rows = conn.execute(
        "SELECT s.checked_in_on, s.ro_number, s.location, s.checked_out_on, s.invoice_id,"
        " coalesce(i.read_values ->> 'invoice_number', '')"
        " FROM stays s LEFT JOIN invoices i ON i.id = s.invoice_id"
        " WHERE s.tire_set_id = %s ORDER BY s.checked_in_on DESC, s.id DESC",
        (tire_set_id,),
    ).fetchall()
    return [StayRow(*row) for row in rows]


# --- changing a tire set ------------------------------------------------------------------------


def customer_of_set(conn: psycopg.Connection, tire_set_id: int) -> int | None:
    """The set's customer (a set never moves), so the customer can be locked first."""
    if not 0 < tire_set_id <= LARGEST_ID:
        return None
    row = conn.execute("SELECT customer_id FROM tire_sets WHERE id = %s", (tire_set_id,)).fetchone()
    return row[0] if row else None


@dataclass(frozen=True)
class OpenStay:
    id: int
    values: StayValues


@dataclass(frozen=True)
class LockedTireSet:
    """A set locked until the transaction ends, as it is now."""

    id: int
    customer_id: int
    name_parts: tuple[str, str | None, str | None]  # front size, rear size, brand and model
    values: TireSetValues
    archived: bool
    version: int
    changed_by: str  # their name
    changed_at: datetime
    open_stay: OpenStay | None  # the stay in the shop now
    last_checked_out_on: date | None  # when its last finished stay ended


SET_VALUE_COLUMNS = (
    "front_size, rear_size, brand_model, on_wheels, wheel_description, season, lug_nuts,"
    " center_caps, centering_rings, tpms_sensors, vehicle, vin, plate, notes"
)
SET_FIELDS = SET_VALUE_COLUMNS.replace(" ", "").split(",")
STAY_FIELDS = {"checked_in": "checked_in_on", "ro_number": "ro_number", "location": "location"}


def lock_tire_set(conn: psycopg.Connection, tire_set_id: int) -> LockedTireSet:
    """Lock the set's row, after its customer's (design.md decision 5). Reads only tire_sets in
    the locking query; the rest is read after the lock is held."""
    row = conn.execute(
        f"SELECT {SET_VALUE_COLUMNS}, customer_id, archived_at IS NOT NULL, version,"
        # Qualified: staff_accounts has a changed_by column of its own.
        " (SELECT a.name FROM staff_accounts a WHERE a.id = t.changed_by), changed_at"
        " FROM tire_sets t WHERE id = %s FOR UPDATE",
        (tire_set_id,),
    ).fetchone()
    values = TireSetValues(*row[:14])
    customer_id, archived, version, changed_by, changed_at = row[14:]
    open_row = conn.execute(
        "SELECT id, checked_in_on, ro_number, location FROM stays"
        " WHERE tire_set_id = %s AND checked_out_on IS NULL",
        (tire_set_id,),
    ).fetchone()
    open_stay = OpenStay(open_row[0], StayValues(*open_row[1:])) if open_row else None
    last_out = conn.execute(
        "SELECT max(checked_out_on) FROM stays WHERE tire_set_id = %s", (tire_set_id,)
    ).fetchone()[0]
    return LockedTireSet(
        tire_set_id,
        customer_id,
        (values.front_size, values.rear_size, values.brand_model),
        values,
        archived,
        version,
        changed_by,
        changed_at,
        open_stay,
        last_out,
    )


def _json(value):
    """A value as history keeps it: dates as yyyy-mm-dd."""
    return value.isoformat() if isinstance(value, date) else value


def update_tire_set(
    conn: psycopg.Connection,
    tire_set: LockedTireSet,
    values: TireSetValues,
    stay: StayValues | None,
    *,
    by: int,
) -> list[str]:
    """Save a locked set's new values and, while it is in the shop, its current stay's; one
    history row per changed field (before and after). Returns the changed fields. Nothing
    changed: nothing saved, version kept."""
    changes = [
        (field, getattr(tire_set.values, field), getattr(values, field))
        for field in SET_FIELDS
        if getattr(values, field) != getattr(tire_set.values, field)
    ]
    if stay is not None and tire_set.open_stay is not None:
        changes += [
            (column, getattr(tire_set.open_stay.values, field), getattr(stay, field))
            for field, column in STAY_FIELDS.items()
            if getattr(stay, field) != getattr(tire_set.open_stay.values, field)
        ]
    if not changes:
        return []
    conn.execute(
        "UPDATE tire_sets SET"
        + "".join(f" {field} = %s," for field in SET_FIELDS)
        + " size_digits = %s, version = version + 1, changed_at = now(), changed_by = %s"
        " WHERE id = %s",
        (
            *(getattr(values, field) for field in SET_FIELDS),
            rules.size_digits(values.front_size, values.rear_size),
            by,
            tire_set.id,
        ),
    )
    if stay is not None and tire_set.open_stay is not None:
        conn.execute(
            "UPDATE stays SET checked_in_on = %s, ro_number = %s, location = %s WHERE id = %s",
            (stay.checked_in, stay.ro_number, stay.location, tire_set.open_stay.id),
        )
    for field, before, after in changes:
        record_history(
            conn,
            by=by,
            customer_id=tire_set.customer_id,
            tire_set_id=tire_set.id,
            action="set_changed",
            detail={"field": field, "from": _json(before), "to": _json(after)},
        )
    return [field for field, _, _ in changes]


def _set_changed(conn: psycopg.Connection, tire_set_id: int, *, by: int) -> None:
    """Every change to a set, its stays included, raises its version: an edit form opened before
    it is then refused (design.md decision 5)."""
    conn.execute(
        "UPDATE tire_sets SET version = version + 1, changed_at = now(), changed_by = %s"
        " WHERE id = %s",
        (by, tire_set_id),
    )


def check_out(conn: psycopg.Connection, tire_set: LockedTireSet, today: date, *, by: int) -> None:
    """End a locked set's stay in the shop today, with its history row. The caller has checked
    it is in the shop."""
    conn.execute(
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(), checked_out_by = %s"
        " WHERE id = %s",
        (today, by, tire_set.open_stay.id),
    )
    _set_changed(conn, tire_set.id, by=by)
    record_history(
        conn,
        by=by,
        customer_id=tire_set.customer_id,
        tire_set_id=tire_set.id,
        action="checked_out",
        detail={"date": today.isoformat()},
    )


def check_in(
    conn: psycopg.Connection,
    tire_set: LockedTireSet,
    stay: StayValues,
    *,
    by: int,
    invoice_id: int | None = None,
) -> None:
    """Start a locked set's new stay (with the invoice it was checked in from, if any), with its
    history row. The caller has checked it is out; the database refuses a second open stay all
    the same (UniqueViolation)."""
    start_stay(conn, tire_set.customer_id, tire_set.id, stay, by=by, invoice_id=invoice_id)
    _set_changed(conn, tire_set.id, by=by)


def set_tire_set_archived(
    conn: psycopg.Connection, tire_set: LockedTireSet, archived: bool, *, by: int
) -> None:
    """Archive or restore a locked set, with its history row."""
    conn.execute(
        "UPDATE tire_sets SET archived_at = CASE WHEN %s THEN now() END WHERE id = %s",
        (archived, tire_set.id),
    )
    _set_changed(conn, tire_set.id, by=by)
    record_history(
        conn,
        by=by,
        customer_id=tire_set.customer_id,
        tire_set_id=tire_set.id,
        action="set_archived" if archived else "set_restored",
    )


# --- search -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SearchWord:
    """One typed word: as text (ILIKE pattern, % and _ escaped) and, when it reads like a size
    or phone, as digits."""

    text: str
    pattern: str
    digits: str | None


def _name_matches(word: SearchWord, n: int) -> str:
    """SQL: the word is in the customer's name, or (as digits) one of their phones."""
    condition = f"(c.first_name || ' ' || c.last_name) ILIKE %(p{n})s"
    if word.digits:
        condition += f" OR c.phone_digits LIKE %(d{n})s"
    return f"({condition})"


def _set_matches(word: SearchWord, n: int) -> str:
    """SQL: the word is in the customer's name or phones, or in the set: brand and model,
    vehicle, VIN, plate, any stay's RO, the current stay's location, or (as digits) a size."""
    fields = [
        _name_matches(word, n),
        f"s.brand_model ILIKE %(p{n})s",
        f"s.vehicle ILIKE %(p{n})s",
        f"s.vin ILIKE %(p{n})s",
        f"s.plate ILIKE %(p{n})s",
        "EXISTS (SELECT 1 FROM stays x WHERE x.tire_set_id = s.id"
        f" AND (x.ro_number ILIKE %(p{n})s"
        f"      OR (x.checked_out_on IS NULL AND x.location ILIKE %(p{n})s)))",
    ]
    if word.digits:
        fields.append(f"s.size_digits LIKE %(d{n})s")
    return "(" + " OR ".join(fields) + ")"


def _word_params(words: list[SearchWord]) -> dict:
    params = {}
    for n, word in enumerate(words):
        params[f"p{n}"] = word.pattern
        if word.digits:
            params[f"d{n}"] = f"%{word.digits}%"
    return params


def customers_matching_by_name(conn: psycopg.Connection, words: list[SearchWord]) -> set[int]:
    """Customers, archived ones too, with every word in their name or phones."""
    where = " AND ".join(_name_matches(word, n) for n, word in enumerate(words))
    rows = conn.execute(
        f"SELECT c.id FROM customers c WHERE {where}",
        _word_params(words),
    ).fetchall()
    return {customer_id for (customer_id,) in rows}


def sets_matching(conn: psycopg.Connection, words: list[SearchWord]) -> list[tuple[int, int]]:
    """(set, customer) for every set, archived ones too, with every word in it or its
    customer's name or phones. The filter decides which are shown."""
    where = " AND ".join(_set_matches(word, n) for n, word in enumerate(words))
    return conn.execute(
        "SELECT s.id, s.customer_id FROM tire_sets s JOIN customers c ON c.id = s.customer_id"
        f" WHERE {where}",
        _word_params(words),
    ).fetchall()


def all_customer_ids(conn: psycopg.Connection) -> set[int]:
    """Every customer: a filter chosen with nothing typed lists all it allows."""
    return {customer_id for (customer_id,) in conn.execute("SELECT id FROM customers")}


def too_long_months(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT too_long_months FROM shop_settings").fetchone()[0]


def customers_by_id(conn: psycopg.Connection, ids: list[int], shop_timezone: str):
    """The customers, by last name, first name and id."""
    rows = conn.execute(
        "SELECT id, first_name, last_name, phones, email, notes,"
        " (archived_at AT TIME ZONE %s)::date, version FROM customers"
        " WHERE id = ANY(%s) ORDER BY last_name, first_name, id",
        (shop_timezone, ids),
    ).fetchall()
    return [CustomerRow(*row[:3], tuple(row[3]), *row[4:]) for row in rows]


def sets_of_customers(conn: psycopg.Connection, ids: list[int], shop_timezone: str) -> list[SetRow]:
    rows = conn.execute(
        SET_ROWS + " WHERE s.customer_id = ANY(%(ids)s) ORDER BY s.id",
        {"tz": shop_timezone, "ids": ids},
    ).fetchall()
    return [SetRow(*row) for row in rows]


@dataclass(frozen=True)
class SearchedFields:
    """A set's searched values, to say what matched."""

    sizes: tuple[str, ...]
    brand_model: str | None
    vehicle: str | None
    vin: str | None
    plate: str | None
    ro_numbers: tuple[str, ...]  # of all its stays, newest first
    location: str | None  # of its current stay


def searched_fields(conn: psycopg.Connection, set_ids: list[int]) -> dict[int, SearchedFields]:
    rows = conn.execute(
        "SELECT s.id, s.front_size, s.rear_size, s.brand_model, s.vehicle, s.vin, s.plate,"
        " coalesce((SELECT array_agg(x.ro_number ORDER BY x.checked_in_on DESC) FROM stays x"
        "           WHERE x.tire_set_id = s.id AND x.ro_number IS NOT NULL), '{}'),"
        " (SELECT x.location FROM stays x WHERE x.tire_set_id = s.id"
        "   AND x.checked_out_on IS NULL)"
        " FROM tire_sets s WHERE s.id = ANY(%s)",
        (set_ids,),
    ).fetchall()
    return {
        id: SearchedFields(
            tuple(size for size in (front, rear) if size),
            brand,
            vehicle,
            vin,
            plate,
            tuple(ros),
            location,
        )
        for id, front, rear, brand, vehicle, vin, plate, ros, location in rows
    }
