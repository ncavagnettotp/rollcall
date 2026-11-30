"""All SQL for customers, tire sets, stays and their history (design.md decisions 2, 3 and 5).

Functions that change data take a connection inside a transaction (db.transaction) and add the
history rows for what they change in that same transaction, so a change and its history are
saved together or not at all.
"""

from dataclasses import dataclass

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
) -> int:
    """Save a new set already checked in (its first stay), with its "added" and "checked in"
    history rows; returns its id."""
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
    start_stay(conn, customer_id, tire_set_id, stay, by=by)
    return tire_set_id


def start_stay(
    conn: psycopg.Connection, customer_id: int, tire_set_id: int, stay: StayValues, *, by: int
) -> None:
    """Check a set in: a new open stay and its history row. The caller has checked the set is
    out; the database refuses a second open stay all the same."""
    conn.execute(
        "INSERT INTO stays (tire_set_id, checked_in_on, ro_number, location, checked_in_by)"
        " VALUES (%s, %s, %s, %s, %s)",
        (tire_set_id, stay.checked_in, stay.ro_number, stay.location, by),
    )
    detail = {
        "date": stay.checked_in.isoformat(),
        "ro_number": stay.ro_number,
        "location": stay.location,
    }
    record_history(
        conn,
        by=by,
        customer_id=customer_id,
        tire_set_id=tire_set_id,
        action="checked_in",
        detail=detail,
    )
