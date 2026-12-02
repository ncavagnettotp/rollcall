"""Saving an uploaded invoice's row (add-pdf-prefill design.md decisions 2 and 4): one row per
file, whoever uploads it and however many at once, re-read only by a newer reader."""

import hashlib
import secrets
import threading

import psycopg
import pytest

from rollcall.invoices.reading import ReadInvoice
from rollcall.invoices.store import read_invoice, save_invoice
from rollcall.migrate import apply_migrations
from rollcall.views.tire_set import CheckInInput
from tests.conftest import throwaway_database
from tests.test_accounts_schema import add_account

OLD = ReadInvoice(invoice_number="900123", check_in=CheckInInput("11/18/2026"))
NEW = ReadInvoice(invoice_number="900123", check_in=CheckInInput("11/18/2026"), messages=("x",))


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


@pytest.fixture
def committed_accounts(migrated_url) -> tuple[int, int]:
    """Two accounts other connections can see, for the tests that commit."""
    suffix = secrets.token_hex(4)
    with psycopg.connect(migrated_url, autocommit=True) as conn:
        return (
            add_account(conn, username=f"dana-{suffix}"),
            add_account(conn, username=f"marcus-{suffix}", name="Marcus Oyelaran"),
        )


def a_hash() -> str:
    """A fresh sha256, so tests that commit never meet each other's rows."""
    return hashlib.sha256(secrets.token_bytes(16)).hexdigest()


def save(conn, by: int, sha256: str, *, read=OLD, reader=1, filename="Invoice 900123.pdf"):
    return save_invoice(
        conn,
        sha256=sha256,
        filename=filename,
        size_bytes=2048,
        pages=2,
        read=read,
        reader=reader,
        by=by,
    )


def row(conn, invoice_id: int) -> tuple:
    return conn.execute(
        "SELECT sha256, filename, size_bytes, pages, read_values, reader, uploaded_by"
        " FROM invoices WHERE id = %s",
        (invoice_id,),
    ).fetchone()


def test_a_new_file_gets_a_row_with_what_was_read(conn, dana):
    sha256 = a_hash()
    invoice = save(conn, dana, sha256)
    assert row(conn, invoice) == (
        sha256,
        "Invoice 900123.pdf",
        2048,
        2,
        OLD.to_json(),
        1,
        dana,
    )
    assert ReadInvoice.from_json(row(conn, invoice)[4]) == OLD


def test_the_same_bytes_give_the_same_row(conn, dana):
    sha256 = a_hash()
    first = save(conn, dana, sha256)
    assert save(conn, dana, sha256, filename="renamed copy.pdf") == first
    assert (
        conn.execute("SELECT count(*) FROM invoices WHERE sha256 = %s", (sha256,)).fetchone()[0]
        == 1
    )
    assert row(conn, first)[1] == "Invoice 900123.pdf"  # the first name stays


def test_the_first_uploader_is_kept(conn, dana):
    marcus = add_account(conn, username="marcus", name="Marcus Oyelaran")
    sha256 = a_hash()
    invoice = save(conn, dana, sha256)
    save(conn, marcus, sha256)
    save(conn, marcus, sha256, read=NEW, reader=2)  # even when re-read
    assert row(conn, invoice)[6] == dana


def test_a_lower_reader_is_replaced_by_the_current_one(conn, dana):
    sha256 = a_hash()
    invoice = save(conn, dana, sha256, read=OLD, reader=1)
    assert save(conn, dana, sha256, read=NEW, reader=2) == invoice
    assert row(conn, invoice)[4:6] == (NEW.to_json(), 2)


def test_an_equal_reader_is_not_replaced(conn, dana):
    sha256 = a_hash()
    invoice = save(conn, dana, sha256, read=OLD, reader=2)
    save(conn, dana, sha256, read=NEW, reader=2)
    assert row(conn, invoice)[4:6] == (OLD.to_json(), 2)


def test_a_newer_reader_is_never_replaced_by_an_older_one(conn, dana):
    """While an older copy of the app is still running during an update."""
    sha256 = a_hash()
    invoice = save(conn, dana, sha256, read=NEW, reader=3)
    save(conn, dana, sha256, read=OLD, reader=2)
    assert row(conn, invoice)[4:6] == (NEW.to_json(), 3)


def test_the_file_name_is_cleaned_before_it_is_saved(conn, dana):
    invoice = save(conn, dana, a_hash(), filename="C:\\Downloads\\Invoice\x00 900123.pdf")
    assert row(conn, invoice)[1] == "Invoice 900123.pdf"


def test_an_invoice_is_read_back_with_its_name_and_values(conn, dana):
    invoice = save(conn, dana, a_hash(), read=NEW)
    assert read_invoice(conn, invoice) == ("Invoice 900123.pdf", NEW)


def test_an_unknown_invoice_reads_as_none(conn):
    assert read_invoice(conn, 999_999_999) is None


def waiting_save(url: str, by: int, sha256: str, results: list) -> threading.Thread:
    """Save from a second connection in a thread; it blocks while another transaction holds an
    uncommitted row for the same file."""

    def run():
        with psycopg.connect(url) as other:
            results.append(save(other, by, sha256))
            other.commit()

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def wait_until_blocked(url: str) -> None:
    with psycopg.connect(url, autocommit=True) as watcher:
        for _ in range(500):
            if watcher.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                " AND wait_event_type = 'Lock'"
            ).fetchone()[0]:
                return
            threading.Event().wait(0.01)
    raise AssertionError("the second save never waited")


def test_a_save_waiting_on_another_gets_its_row_once_it_commits(migrated_url, committed_accounts):
    dana, marcus = committed_accounts
    sha256, results = a_hash(), []
    with psycopg.connect(migrated_url) as first:
        mine = save(first, dana, sha256)
        thread = waiting_save(migrated_url, marcus, sha256, results)
        wait_until_blocked(migrated_url)
        first.commit()
    thread.join(timeout=10)
    assert results == [mine]


def test_a_save_waiting_on_another_makes_its_own_row_if_that_rolls_back(
    migrated_url, committed_accounts
):
    dana, marcus = committed_accounts
    sha256, results = a_hash(), []
    with psycopg.connect(migrated_url) as first:
        save(first, dana, sha256)
        thread = waiting_save(migrated_url, marcus, sha256, results)
        wait_until_blocked(migrated_url)
        first.rollback()
    thread.join(timeout=10)
    with psycopg.connect(migrated_url) as check:
        assert check.execute(
            "SELECT id, uploaded_by FROM invoices WHERE sha256 = %s", (sha256,)
        ).fetchall() == [(results[0], marcus)]


def test_eight_connections_saving_the_same_file_at_once_share_one_row(
    migrated_url, committed_accounts
):
    dana, _ = committed_accounts
    sha256, start = a_hash(), threading.Barrier(8)
    results, errors = [], []

    def upload():
        try:
            with psycopg.connect(migrated_url) as conn:
                start.wait()
                results.append(save(conn, dana, sha256))
                conn.commit()
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=upload) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert errors == []
    assert len(results) == 8 and len(set(results)) == 1
