"""The accounts tables (add-accounts design.md decision 2), checked in a freshly migrated database.

The database itself refuses bad rows, so a mistake in the app can't store them either.
"""

import psycopg
import pytest

from rollcall.migrate import apply_migrations
from tests.conftest import throwaway_database

TABLES = {"staff_accounts", "sessions", "sign_in_failures", "shop_settings", "admin_history"}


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


def add_account(conn, username="dana", name="Dana Whitfield", **values) -> int:
    row = {"is_admin": False, "must_change_password": True} | values
    return conn.execute(
        "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
        " must_change_password) VALUES (%s, %s, 'not-a-real-hash', %s, %s) RETURNING id",
        (name, username, row["is_admin"], row["must_change_password"]),
    ).fetchone()[0]


def refused(conn, statement: str, params=()) -> bool:
    """True when a rule refuses the statement: a check, unique or reference constraint, or the
    history guard. Any other error (a missing table, a typo) fails the test instead. Leaves the
    transaction usable."""
    try:
        with conn.transaction():
            conn.execute(statement, params)
    except (psycopg.errors.IntegrityError, psycopg.errors.RaiseException):
        return True
    return False


def test_the_migration_makes_the_five_tables(conn):
    found = {
        name
        for (name,) in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    }
    assert found >= TABLES


def test_a_new_account_starts_active_at_version_1_with_times(conn):
    account = add_account(conn)
    row = conn.execute(
        "SELECT active, version, created_at IS NOT NULL, changed_at IS NOT NULL,"
        " last_signed_in_at FROM staff_accounts WHERE id = %s",
        (account,),
    ).fetchone()
    assert row == (True, 1, True, True, None)


def test_the_shop_settings_row_starts_at_6_months(conn):
    assert conn.execute("SELECT id, too_long_months, version FROM shop_settings").fetchall() == [
        (1, 6, 1)
    ]


def test_a_second_shop_settings_row_is_refused(conn):
    assert refused(conn, "INSERT INTO shop_settings (id) VALUES (2)")
    assert refused(conn, "INSERT INTO shop_settings DEFAULT VALUES")


@pytest.mark.parametrize("months", [0, 37])
def test_too_long_months_outside_1_to_36_is_refused(conn, months):
    assert refused(conn, "UPDATE shop_settings SET too_long_months = %s", (months,))


@pytest.mark.parametrize("months", [1, 36])
def test_too_long_months_at_the_limits_is_allowed(conn, months):
    assert not refused(conn, "UPDATE shop_settings SET too_long_months = %s", (months,))


@pytest.mark.parametrize(
    "username",
    ["marcus o", "Marcus.O", "DANA", "d", ".dana", "-dana", "dana_w", "dana@shop", "x" * 41],
)
def test_badly_formed_usernames_are_refused(conn, username):
    assert refused(
        conn,
        "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
        " must_change_password) VALUES ('Someone', %s, 'h', false, true)",
        (username,),
    )


@pytest.mark.parametrize("username", ["marcus.o", "jpike", "dana-w", "k2", "x" * 40])
def test_well_formed_usernames_are_allowed(conn, username):
    add_account(conn, username)


def test_two_usernames_differing_only_in_case_are_refused(conn):
    add_account(conn, "dana")
    assert refused(
        conn,
        "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
        " must_change_password) VALUES ('Dana Two', 'DANA', 'h', false, true)",
    )
    assert refused(
        conn,
        "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
        " must_change_password) VALUES ('Dana Two', 'dana', 'h', false, true)",
    )


@pytest.mark.parametrize("name", ["", " Dana", "Dana ", "x" * 81])
def test_blank_padded_or_long_names_are_refused(conn, name):
    assert refused(
        conn,
        "INSERT INTO staff_accounts (name, username, password_hash, is_admin,"
        " must_change_password) VALUES (%s, 'someone', 'h', false, true)",
        (name,),
    )


def test_a_session_belongs_to_an_account_and_stores_a_32_byte_hash(conn):
    account = add_account(conn)
    conn.execute(
        "INSERT INTO sessions (token_hash, account_id) VALUES (%s, %s)", (b"\x01" * 32, account)
    )
    assert refused(
        conn, "INSERT INTO sessions (token_hash, account_id) VALUES (%s, %s)", (b"short", account)
    )
    assert refused(
        conn, "INSERT INTO sessions (token_hash, account_id) VALUES (%s, %s)", (b"\x02" * 32, -1)
    )


def test_a_session_can_only_end_for_a_known_reason(conn):
    account = add_account(conn)
    conn.execute(
        "INSERT INTO sessions (token_hash, account_id) VALUES (%s, %s)", (b"\x03" * 32, account)
    )
    for reason in ("turned-off", "password-reset"):
        assert not refused(conn, "UPDATE sessions SET ended_reason = %s", (reason,))
    assert refused(conn, "UPDATE sessions SET ended_reason = 'bored'")


def test_sign_in_failures_are_recorded_with_a_time(conn):
    conn.execute("INSERT INTO sign_in_failures (username) VALUES ('nobody')")
    assert (
        conn.execute("SELECT count(*) FROM sign_in_failures WHERE at IS NOT NULL").fetchone()[0]
        >= 1
    )


def add_history(conn, by: int, account: int | None, action: str) -> int:
    return conn.execute(
        "INSERT INTO admin_history (by_account_id, account_id, action) VALUES (%s, %s, %s)"
        " RETURNING id",
        (by, account, action),
    ).fetchone()[0]


def test_history_records_account_changes_and_setting_changes(conn):
    marcus = add_account(conn, "marcus.o", "Marcus Oyelaran", is_admin=True)
    dana = add_account(conn)
    add_history(conn, marcus, dana, "made_admin")
    add_history(conn, marcus, None, "setting_changed")


def test_history_refuses_unknown_actions_and_mismatched_subjects(conn):
    marcus = add_account(conn, "marcus.o", "Marcus Oyelaran", is_admin=True)
    insert = "INSERT INTO admin_history (by_account_id, account_id, action) VALUES (%s, %s, %s)"
    assert refused(conn, insert, (marcus, marcus, "deleted"))
    assert refused(conn, insert, (marcus, None, "made_admin"))  # an account action needs one
    assert refused(conn, insert, (marcus, marcus, "setting_changed"))  # a setting has none


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE admin_history SET action = 'turned_on'",
        "DELETE FROM admin_history",
        "TRUNCATE admin_history",
    ],
)
def test_history_can_not_be_changed_or_deleted(conn, statement):
    marcus = add_account(conn, "marcus.o", "Marcus Oyelaran", is_admin=True)
    record = add_history(conn, marcus, marcus, "first_admin")
    assert refused(conn, statement)
    assert conn.execute("SELECT action FROM admin_history WHERE id = %s", (record,)).fetchone() == (
        "first_admin",
    )


def test_an_account_named_in_history_can_not_be_deleted(conn):
    marcus = add_account(conn, "marcus.o", "Marcus Oyelaran", is_admin=True)
    add_history(conn, marcus, marcus, "first_admin")
    assert refused(conn, "DELETE FROM staff_accounts WHERE id = %s", (marcus,))
