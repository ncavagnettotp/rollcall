"""The "changed by" name read under a row lock, after waiting for another save.

When a locking query has to wait, PostgreSQL re-reads only the locked row as the other
transaction left it; a joined row is not re-read, so a name joined on changed_by can come back
wrong or empty. The name must be looked up from the row as it now is.
"""

import threading
import time

import psycopg
import pytest

from rollcall.accounts import store


def _waiting_lock(database_url, read):
    """Run read(conn) in a thread on its own connection; return (thread, results)."""
    results = []

    def run():
        with psycopg.connect(database_url) as conn, conn.transaction():
            results.append(read(conn))

    return threading.Thread(target=run), results


def _blocked_on_lock(db, timeout=10.0) -> None:
    """Wait until another backend is waiting for a row lock."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        waiting = db.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
        ).fetchone()[0]
        if waiting:
            return
        time.sleep(0.02)
    pytest.fail("the second transaction never waited for the lock")


def test_lock_accounts_names_whoever_saved_while_it_waited(database_url, db, make_account):
    target = make_account("Kofi Mensah")
    ines = make_account("Inês Carvalho", admin=True)
    with psycopg.connect(database_url) as first:
        first.execute(
            "UPDATE staff_accounts SET is_admin = true, version = version + 1,"
            " changed_at = now(), changed_by = %s WHERE id = %s",
            (ines.id, target.id),
        )
        thread, results = _waiting_lock(
            database_url, lambda conn: store.lock_accounts(conn, [target.id])
        )
        thread.start()
        _blocked_on_lock(db)
        first.commit()
    thread.join(timeout=10)

    locked = results[0][target.id]
    assert locked.is_admin
    assert locked.changed_by == "Inês Carvalho"


def test_lock_settings_names_whoever_saved_while_it_waited(database_url, db, make_account):
    ines = make_account("Inês Carvalho", admin=True)
    with psycopg.connect(database_url) as first:
        months = first.execute("SELECT too_long_months FROM shop_settings").fetchone()[0]
        first.execute(
            "UPDATE shop_settings SET too_long_months = %s, version = version + 1,"
            " changed_at = now(), changed_by = %s WHERE id = 1",
            (months, ines.id),
        )
        thread, results = _waiting_lock(database_url, store.lock_settings)
        thread.start()
        _blocked_on_lock(db)
        first.commit()
    thread.join(timeout=10)

    assert results[0].changed_by == "Inês Carvalho"
