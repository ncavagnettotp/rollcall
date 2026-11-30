"""The inventory tables (add-customers-and-tire-inventory design.md decision 2), checked in a
freshly migrated database.

The database itself refuses bad rows, so a mistake in the app can't store them either; above all,
a tire set can never have two stays open at once, and history can't be changed.
"""

import psycopg
import pytest

from rollcall.migrate import apply_migrations
from tests.conftest import throwaway_database
from tests.test_accounts_schema import add_account, refused

TABLES = {"customers", "tire_sets", "stays", "inventory_history"}
ACTIONS = [
    "customer_added",
    "customer_changed",
    "customer_archived",
    "customer_restored",
    "set_added",
    "set_changed",
    "checked_in",
    "checked_out",
    "set_archived",
    "set_restored",
]
CUSTOMER_ACTIONS = {"customer_added", "customer_changed", "customer_archived", "customer_restored"}


@pytest.fixture(scope="module")
def migrated_url():
    with throwaway_database() as url:
        with psycopg.connect(url, autocommit=True) as conn:
            apply_migrations(conn)
        yield url


@pytest.fixture
def conn(migrated_url):
    """A connection whose changes are all rolled back at the end of the test."""
    with psycopg.connect(migrated_url) as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def dana(conn) -> int:
    return add_account(conn)


def add_customer(conn, by: int, **values) -> int:
    row = {"first_name": "Renata", "last_name": "Kowalczyk", "phones": ["(555) 014-2271"]}
    row |= values
    return conn.execute(
        "INSERT INTO customers (first_name, last_name, phones, phone_digits, created_by,"
        " changed_by) VALUES (%s, %s, %s, '5550142271', %s, %s) RETURNING id",
        (row["first_name"], row["last_name"], row["phones"], by, by),
    ).fetchone()[0]


def add_set(conn, customer: int, by: int) -> int:
    return conn.execute(
        "INSERT INTO tire_sets (customer_id, front_size, size_digits, on_wheels, created_by,"
        " changed_by) VALUES (%s, '225/60R17', '2256017', true, %s, %s) RETURNING id",
        (customer, by, by),
    ).fetchone()[0]


def open_stay(conn, tire_set: int, by: int, day: str = "2026-11-18") -> int:
    return conn.execute(
        "INSERT INTO stays (tire_set_id, checked_in_on, checked_in_by) VALUES (%s, %s, %s)"
        " RETURNING id",
        (tire_set, day, by),
    ).fetchone()[0]


def close_stay(conn, stay: int, by: int, day: str = "2026-11-20") -> None:
    conn.execute(
        "UPDATE stays SET checked_out_on = %s, checked_out_at = now(), checked_out_by = %s"
        " WHERE id = %s",
        (day, by, stay),
    )


def add_history(conn, by: int, customer: int, tire_set: int | None, action: str) -> int:
    return conn.execute(
        "INSERT INTO inventory_history (by_account_id, customer_id, tire_set_id, action)"
        " VALUES (%s, %s, %s, %s) RETURNING id",
        (by, customer, tire_set, action),
    ).fetchone()[0]


# --- the tables ---------------------------------------------------------------------------------


def test_the_migration_makes_the_four_tables(conn):
    found = {
        name
        for (name,) in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    }
    assert found >= TABLES


def test_a_new_customer_and_set_start_at_version_1_and_not_archived(conn, dana):
    customer = add_customer(conn, dana)
    tire_set = add_set(conn, customer, dana)
    assert conn.execute(
        "SELECT version, archived_at, created_at IS NOT NULL FROM customers WHERE id = %s",
        (customer,),
    ).fetchone() == (1, None, True)
    assert conn.execute(
        "SELECT version, archived_at, created_at IS NOT NULL FROM tire_sets WHERE id = %s",
        (tire_set,),
    ).fetchone() == (1, None, True)


# --- customers ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("first_name", ""),
        ("first_name", " Renata"),
        ("last_name", "x" * 81),
        ("phones", []),
    ],
)
def test_a_customer_without_a_proper_name_or_any_phone_is_refused(conn, dana, column, value):
    row = {"first_name": "Renata", "last_name": "Kowalczyk", "phones": ["(555) 014-2271"]}
    row[column] = value
    assert refused(
        conn,
        "INSERT INTO customers (first_name, last_name, phones, phone_digits, created_by,"
        " changed_by) VALUES (%s, %s, %s, '', %s, %s)",
        (row["first_name"], row["last_name"], row["phones"], dana, dana),
    )


def test_customer_notes_over_2000_characters_are_refused(conn, dana):
    customer = add_customer(conn, dana)
    assert not refused(conn, "UPDATE customers SET notes = %s", ("x" * 2000,))
    assert refused(conn, "UPDATE customers SET notes = %s WHERE id = %s", ("x" * 2001, customer))


# --- tire sets ----------------------------------------------------------------------------------


def test_a_tire_set_belongs_to_a_customer(conn, dana):
    assert refused(
        conn,
        "INSERT INTO tire_sets (customer_id, front_size, size_digits, on_wheels, created_by,"
        " changed_by) VALUES (-1, '225/60R17', '2256017', true, %s, %s)",
        (dana, dana),
    )


def test_the_accessories_default_to_unknown(conn, dana):
    tire_set = add_set(conn, add_customer(conn, dana), dana)
    assert conn.execute(
        "SELECT lug_nuts, center_caps, centering_rings, tpms_sensors FROM tire_sets WHERE id = %s",
        (tire_set,),
    ).fetchone() == ("unknown", "unknown", "unknown", "unknown")


@pytest.mark.parametrize("column", ["lug_nuts", "center_caps", "centering_rings", "tpms_sensors"])
def test_an_accessory_is_only_unknown_yes_or_no(conn, dana, column):
    add_set(conn, add_customer(conn, dana), dana)
    for value in ("unknown", "yes", "no"):
        assert not refused(conn, f"UPDATE tire_sets SET {column} = %s", (value,))
    assert refused(conn, f"UPDATE tire_sets SET {column} = 'maybe'")
    assert refused(conn, f"UPDATE tire_sets SET {column} = NULL")


def test_the_season_is_one_of_three_or_not_given(conn, dana):
    add_set(conn, add_customer(conn, dana), dana)
    for value in ("summer", "winter", "all_season", None):
        assert not refused(conn, "UPDATE tire_sets SET season = %s", (value,))
    assert refused(conn, "UPDATE tire_sets SET season = 'spring'")


def test_a_set_must_say_whether_it_is_on_wheels_and_have_a_front_size(conn, dana):
    add_set(conn, add_customer(conn, dana), dana)
    assert refused(conn, "UPDATE tire_sets SET on_wheels = NULL")
    assert refused(conn, "UPDATE tire_sets SET front_size = ''")
    assert refused(conn, "UPDATE tire_sets SET front_size = NULL")


# --- stays --------------------------------------------------------------------------------------


def test_a_second_open_stay_for_the_same_set_is_refused(conn, dana):
    tire_set = add_set(conn, add_customer(conn, dana), dana)
    open_stay(conn, tire_set, dana)
    assert refused(
        conn,
        "INSERT INTO stays (tire_set_id, checked_in_on, checked_in_by) VALUES (%s, %s, %s)",
        (tire_set, "2026-11-19", dana),
    )


def test_closed_stays_and_one_open_stay_are_allowed(conn, dana):
    tire_set = add_set(conn, add_customer(conn, dana), dana)
    close_stay(conn, open_stay(conn, tire_set, dana, "2025-11-14"), dana, "2026-04-20")
    close_stay(conn, open_stay(conn, tire_set, dana, "2026-05-01"), dana, "2026-05-02")
    open_stay(conn, tire_set, dana, "2026-11-18")
    assert conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE checked_out_on IS NULL) FROM stays"
        " WHERE tire_set_id = %s",
        (tire_set,),
    ).fetchone() == (3, 1)


def test_two_different_sets_can_each_have_an_open_stay(conn, dana):
    customer = add_customer(conn, dana)
    open_stay(conn, add_set(conn, customer, dana), dana)
    open_stay(conn, add_set(conn, customer, dana), dana)


def test_a_stay_checked_out_before_it_was_checked_in_is_refused(conn, dana):
    stay = open_stay(conn, add_set(conn, add_customer(conn, dana), dana), dana, "2026-11-18")
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        close_stay(conn, stay, dana, "2026-11-17")
    close_stay(conn, stay, dana, "2026-11-18")  # the same day is fine


def test_a_checked_out_stay_says_who_and_when(conn, dana):
    stay = open_stay(conn, add_set(conn, add_customer(conn, dana), dana), dana)
    assert refused(conn, "UPDATE stays SET checked_out_on = '2026-11-20' WHERE id = %s", (stay,))


# --- history ------------------------------------------------------------------------------------


@pytest.mark.parametrize("action", ACTIONS)
def test_history_records_each_kind_of_change(conn, dana, action):
    customer = add_customer(conn, dana)
    tire_set = None if action in CUSTOMER_ACTIONS else add_set(conn, customer, dana)
    record = add_history(conn, dana, customer, tire_set, action)
    assert conn.execute(
        "SELECT at IS NOT NULL, detail FROM inventory_history WHERE id = %s", (record,)
    ).fetchone() == (True, {})


def test_history_refuses_unknown_actions_and_mismatched_subjects(conn, dana):
    customer = add_customer(conn, dana)
    tire_set = add_set(conn, customer, dana)
    insert = (
        "INSERT INTO inventory_history (by_account_id, customer_id, tire_set_id, action)"
        " VALUES (%s, %s, %s, %s)"
    )
    assert refused(conn, insert, (dana, customer, tire_set, "deleted"))
    assert refused(conn, insert, (dana, customer, None, "checked_in"))  # a set action needs one
    assert refused(conn, insert, (dana, customer, tire_set, "customer_added"))  # has none
    assert refused(conn, insert, (None, customer, None, "customer_added"))  # always by someone


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE inventory_history SET action = 'checked_out'",
        "DELETE FROM inventory_history",
        "TRUNCATE inventory_history",
    ],
)
def test_history_can_not_be_changed_or_deleted(conn, dana, statement):
    customer = add_customer(conn, dana)
    record = add_history(conn, dana, customer, add_set(conn, customer, dana), "checked_in")
    assert refused(conn, statement)
    assert conn.execute(
        "SELECT action FROM inventory_history WHERE id = %s", (record,)
    ).fetchone() == ("checked_in",)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE admin_history SET action = 'turned_on'",
        "DELETE FROM admin_history",
        "TRUNCATE admin_history",
    ],
)
def test_account_history_is_still_append_only_with_the_shared_guard(conn, statement):
    marcus = add_account(conn, "marcus.o", "Marcus Oyelaran", is_admin=True)
    conn.execute(
        "INSERT INTO admin_history (by_account_id, account_id, action) VALUES (%s, %s,"
        " 'first_admin')",
        (marcus, marcus),
    )
    assert refused(conn, statement)
    assert conn.execute("SELECT count(*) FROM admin_history").fetchone()[0] == 1


def test_both_histories_use_one_shared_guard_function(conn):
    functions = {
        name
        for (name,) in conn.execute(
            "SELECT DISTINCT p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid"
            " JOIN pg_class c ON c.oid = t.tgrelid"
            " WHERE c.relname IN ('admin_history', 'inventory_history') AND NOT t.tgisinternal"
        )
    }
    assert functions == {"history_append_only"}
