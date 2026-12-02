"""The invoices table and the stays' link to it (add-pdf-prefill design.md decision 2), checked
in a freshly migrated database."""

import psycopg
import pytest

from rollcall.migrate import apply_migrations
from tests.conftest import throwaway_database
from tests.test_accounts_schema import add_account, refused
from tests.test_inventory_schema import add_customer, add_set

HASH = "0123456789abcdef" * 4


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


INSERT = (
    "INSERT INTO invoices (sha256, filename, size_bytes, pages, read_values, reader, uploaded_by)"
    " VALUES (%(sha256)s, %(filename)s, %(size_bytes)s, %(pages)s, '{}', 1, %(by)s)"
)


def invoice_row(by: int) -> dict:
    return {"sha256": HASH, "filename": "invoice.pdf", "size_bytes": 2048, "pages": 1, "by": by}


def add_invoice(conn, by: int, **values) -> int:
    return conn.execute(INSERT + " RETURNING id", invoice_row(by) | values).fetchone()[0]


def add_stay(conn, tire_set: int, by: int, invoice_id) -> int:
    return conn.execute(
        "INSERT INTO stays (tire_set_id, checked_in_on, checked_in_by, invoice_id)"
        " VALUES (%s, '2026-11-18', %s, %s) RETURNING id",
        (tire_set, by, invoice_id),
    ).fetchone()[0]


def test_the_migration_makes_the_table_the_link_and_the_extension(conn):
    tables = {
        name
        for (name,) in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    }
    assert "invoices" in tables
    assert conn.execute(
        "SELECT data_type FROM information_schema.columns"
        " WHERE table_name = 'stays' AND column_name = 'invoice_id'"
    ).fetchone() == ("bigint",)
    assert conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'").fetchone()
    assert conn.execute("SELECT similarity('Kowalczyk', 'Kowalcyzk') > 0.3").fetchone()[0]


def test_a_new_invoice_gets_its_upload_time(conn, dana):
    invoice = add_invoice(conn, dana)
    assert conn.execute(
        "SELECT uploaded_at IS NOT NULL, uploaded_by FROM invoices WHERE id = %s", (invoice,)
    ).fetchone() == (True, dana)


def test_the_same_file_is_stored_once(conn, dana):
    add_invoice(conn, dana)
    assert refused(conn, INSERT, invoice_row(dana) | {"filename": "copy.pdf"})


@pytest.mark.parametrize(
    "sha256",
    ["", HASH[:63], HASH + "0", HASH.upper(), "g" + HASH[1:], " " + HASH[1:]],
    ids=["empty", "63", "65", "uppercase", "not-hex", "space"],
)
def test_sha256_must_be_64_lowercase_hex(conn, dana, sha256):
    assert refused(conn, INSERT, invoice_row(dana) | {"sha256": sha256})


@pytest.mark.parametrize("pages", [1, 50])
def test_pages_within_1_to_50_are_kept(conn, dana, pages):
    assert not refused(conn, INSERT, invoice_row(dana) | {"pages": pages})


@pytest.mark.parametrize("pages", [0, 51, -1])
def test_pages_outside_1_to_50_are_refused(conn, dana, pages):
    assert refused(conn, INSERT, invoice_row(dana) | {"pages": pages})


@pytest.mark.parametrize(
    "change",
    [{"filename": ""}, {"filename": "x" * 201}, {"size_bytes": 0}],
    ids=["empty-name", "long-name", "empty-file"],
)
def test_names_and_sizes_are_checked(conn, dana, change):
    assert refused(conn, INSERT, invoice_row(dana) | change)


def test_a_200_character_name_is_kept(conn, dana):
    assert not refused(conn, INSERT, invoice_row(dana) | {"filename": "x" * 200})


def test_a_stay_with_an_unknown_invoice_is_refused(conn, dana):
    tire_set = add_set(conn, add_customer(conn, dana), dana)
    assert refused(
        conn,
        "INSERT INTO stays (tire_set_id, checked_in_on, checked_in_by, invoice_id)"
        " VALUES (%s, '2026-11-18', %s, 999999)",
        (tire_set, dana),
    )


def test_one_invoice_can_be_attached_to_several_stays(conn, dana):
    invoice = add_invoice(conn, dana)
    customer = add_customer(conn, dana)
    first = add_stay(conn, add_set(conn, customer, dana), dana, invoice)
    second = add_stay(conn, add_set(conn, customer, dana), dana, invoice)
    assert first != second


def test_stays_without_an_invoice_still_work(conn, dana):
    tire_set = add_set(conn, add_customer(conn, dana), dana)
    stay = add_stay(conn, tire_set, dana, None)
    assert conn.execute("SELECT invoice_id FROM stays WHERE id = %s", (stay,)).fetchone() == (None,)
