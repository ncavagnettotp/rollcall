"""Shared test fixtures.

Every test session creates its own uniquely named PostgreSQL database on the throwaway server
from compose.test.yaml, and drops it at the end. Tests never touch SQLite or the app's real
database. Override the server with TEST_DATABASE_ADMIN_URL.
"""

import os
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cache

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from rollcall.accounts import sessions, store
from rollcall.db import transaction

ADMIN_URL = os.environ.get(
    "TEST_DATABASE_ADMIN_URL", "postgresql://postgres:postgres@127.0.0.1:55432/postgres"
)


def _url_for(database: str) -> str:
    base, _, _ = ADMIN_URL.rpartition("/")
    return f"{base}/{database}"


@contextmanager
def throwaway_database():
    """Create a uniquely named empty database, yield its URL, then drop it."""
    name = f"rollcall_test_{uuid.uuid4().hex[:12]}"
    try:
        admin = psycopg.connect(ADMIN_URL, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as error:
        pytest.exit(
            f"Test database server not reachable at {ADMIN_URL!r}. Run scripts/test.sh, or "
            f"start it with: docker compose -f compose.test.yaml up -d --wait\n{error}",
            returncode=2,
        )
    with admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield _url_for(name)
        finally:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture(scope="session")
def database_url():
    """One database shared by the whole test session."""
    with throwaway_database() as url:
        yield url


@pytest.fixture
def empty_database_url():
    """A fresh empty database for one test, for tests that need a clean slate."""
    with throwaway_database() as url:
        yield url


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def settings(database_url, tmp_path):
    from rollcall.config import load_settings

    return load_settings(
        {
            "DATABASE_URL": database_url,
            "SECRET_KEY": "test-secret-" + "x" * 32,
            "SHOP_TIMEZONE": "America/Chicago",
            "DATA_DIR": str(tmp_path / "data"),
        }
    )


# Browsers send the page's own origin with every form they post; Rollcall refuses posts
# without it (add-accounts design.md decision 6). Test browsers do the same by default.
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def client(settings):
    """A browser stand-in talking to a fully started app (pool open, migrations applied)."""
    from fastapi.testclient import TestClient

    from rollcall.main import create_app

    with TestClient(create_app(settings), headers=ORIGIN) as test_client:
        yield test_client


@pytest.fixture
def fresh_install(tmp_path):
    """A browser on Rollcall started with its own empty database: no staff accounts yet."""
    from fastapi.testclient import TestClient

    from rollcall.config import load_settings
    from rollcall.main import create_app

    with throwaway_database() as url:
        env = {
            "DATABASE_URL": url,
            "SECRET_KEY": "test-secret-" + "x" * 32,
            "SHOP_TIMEZONE": "America/Chicago",
            "DATA_DIR": str(tmp_path / "data"),
        }
        with TestClient(create_app(load_settings(env)), headers=ORIGIN) as browser:
            yield browser


# --- staff accounts ---------------------------------------------------------------------------

TEST_PASSWORD = "test-password-not-real"  # every test account's password unless given another


@dataclass(frozen=True)
class MadeAccount:
    id: int
    name: str
    username: str
    password: str


@cache
def _hash_of(password: str) -> str:
    """Hashing is slow on purpose; tests reuse one hash per password."""
    from rollcall.accounts.passwords import hash_password

    return hash_password(password)


@pytest.fixture
def make_account(client):
    """make_account(name, username=None, *, admin=False, ...) adds a staff account to the test
    database and returns it. The username defaults to a unique one, because the database is
    shared by the whole test session."""
    from rollcall.accounts import store

    def make(
        name: str = "Dana Whitfield",
        username: str | None = None,
        *,
        admin: bool = False,
        password: str = TEST_PASSWORD,
        must_change_password: bool = False,
        active: bool = True,
    ) -> MadeAccount:
        username = username or f"staff-{uuid.uuid4().hex[:10]}"
        with transaction(client.app.state.pool) as conn:
            account_id = store.insert_account(
                conn,
                name=name,
                username=username,
                password_hash=_hash_of(password),
                is_admin=admin,
                must_change_password=must_change_password,
                changed_by=None,
            )
            if not active:
                conn.execute(
                    "UPDATE staff_accounts SET active = false WHERE id = %s", (account_id,)
                )
        return MadeAccount(account_id, name, username, password)

    return make


@pytest.fixture
def new_browser(client):
    """new_browser() is another browser on the same running app, with its own cookies."""
    from fastapi.testclient import TestClient

    def make(**options) -> TestClient:
        return TestClient(client.app, headers=ORIGIN, **options)

    return make


@pytest.fixture
def signed_in_client(client, new_browser):
    """signed_in_client(account) is a new browser signed in as that account, holding a real
    session cookie. Starts the session as signing in does, through accounts.store."""
    from rollcall.accounts import sessions, store

    def sign_in(account: MadeAccount, browser=None):
        browser = browser or new_browser()
        with transaction(client.app.state.pool) as conn:
            token = store.start_session(conn, account.id)
        browser.cookies.set(sessions.COOKIE, token)
        return browser

    return sign_in


# --- customers and tire sets ------------------------------------------------------------------


def unique_phone() -> str:
    """A phone no other test uses: the test database is shared by the whole session, and the
    "Already a customer?" check matches on phones."""
    digits = f"{uuid.uuid4().int % 10**7:07d}"
    return f"(555) {digits[:3]}-{digits[3:]}"


@pytest.fixture
def fixture_staff(make_account):
    """The staff member who makes the fixture customers and sets."""
    return make_account("Fixture Staff")


@pytest.fixture
def make_customer(client, fixture_staff):
    """make_customer(first_name=..., last_name=..., phones=(...,), email=..., notes=...,
    by=account_id) saves a customer through inventory.store and returns its id. The name
    defaults to one no other test uses, the phone to a unique one."""
    from rollcall.inventory import store
    from rollcall.inventory.rules import CustomerValues

    def make(
        first_name: str = "Renata",
        last_name: str | None = None,
        phones: tuple[str, ...] | None = None,
        email: str | None = None,
        notes: str | None = None,
        by: int | None = None,
    ) -> int:
        values = CustomerValues(
            first_name,
            last_name or f"Testcustomer-{uuid.uuid4().hex[:8]}",
            phones or (unique_phone(),),
            email,
            notes,
        )
        with transaction(client.app.state.pool) as conn:
            return store.insert_customer(conn, values, by=by or fixture_staff.id)

    return make


@pytest.fixture
def make_set(client, fixture_staff):
    """make_set(customer_id, checked_in_on=date, ro_number=..., location=..., by=account_id,
    **set values) saves a set checked in through inventory.store and returns its id."""
    from rollcall.inventory import store
    from rollcall.inventory.rules import StayValues, TireSetValues

    def make(
        customer_id: int,
        *,
        checked_in_on: date | None = None,
        ro_number: str | None = None,
        location: str | None = None,
        by: int | None = None,
        **values,
    ) -> int:
        tire_set = {
            "front_size": "225/60R17",
            "rear_size": None,
            "brand_model": "Bridgestone Alenza",
            "on_wheels": True,
            "wheel_description": None,
            "season": None,
            "lug_nuts": "unknown",
            "center_caps": "unknown",
            "centering_rings": "unknown",
            "tpms_sensors": "unknown",
            "vehicle": None,
            "vin": None,
            "plate": None,
            "notes": None,
        } | values
        stay = StayValues(checked_in_on or date.today(), ro_number, location)
        with transaction(client.app.state.pool) as conn:
            return store.insert_tire_set(
                conn, customer_id, TireSetValues(**tire_set), stay, by=by or fixture_staff.id
            )

    return make


@pytest.fixture
def stay_rows(client):
    """stay_rows(tire_set_id): (checked_in_on, ro_number, location, checked_out_on), oldest
    first."""

    def read(tire_set_id: int) -> list[tuple]:
        with client.app.state.pool.connection() as conn:
            return conn.execute(
                "SELECT checked_in_on, ro_number, location, checked_out_on FROM stays"
                " WHERE tire_set_id = %s ORDER BY checked_in_on, id",
                (tire_set_id,),
            ).fetchall()

    return read


@pytest.fixture
def history_rows(client):
    """history_rows(customer_id): (action, by name, tire_set_id, detail), oldest first."""

    def read(customer_id: int) -> list[tuple]:
        with client.app.state.pool.connection() as conn:
            return conn.execute(
                "SELECT h.action, a.name, h.tire_set_id, h.detail FROM inventory_history h"
                " JOIN staff_accounts a ON a.id = h.by_account_id"
                " WHERE h.customer_id = %s ORDER BY h.at, h.id",
                (customer_id,),
            ).fetchall()

    return read


# --- a small shop on its own database, for Admin settings -------------------------------------


def add_account(
    browser, name, username, *, admin=False, active=True, temporary=False, last=None
) -> int:
    """Add an account straight to the database and return its id."""
    with transaction(browser.app.state.pool) as conn:
        account_id = store.insert_account(
            conn,
            name=name,
            username=username,
            password_hash=_hash_of(TEST_PASSWORD),
            is_admin=admin,
            must_change_password=temporary,
            changed_by=None,
        )
        conn.execute(
            "UPDATE staff_accounts SET active = %s, last_signed_in_at = %s WHERE id = %s",
            (active, last, account_id),
        )
    return account_id


def browser_for(app_browser, account_id) -> TestClient:
    """A new browser on the same app, signed in as the account."""
    browser = TestClient(app_browser.app, headers=ORIGIN)
    with transaction(app_browser.app.state.pool) as conn:
        browser.cookies.set(sessions.COOKIE, store.start_session(conn, account_id))
    return browser


@pytest.fixture
def shop(fresh_install):
    """Marcus (admin, looking at the page), Inês (admin), Dana, Jordan (temporary password),
    Kofi, and Kelsey (turned off)."""
    ids = {
        "Marcus": add_account(
            fresh_install,
            "Marcus Oyelaran",
            "marcus.o",
            admin=True,
            last=datetime(2026, 11, 18, 20, 2, tzinfo=UTC),
        ),
        "Kofi": add_account(fresh_install, "Kofi Mensah", "kofi"),
        "Dana": add_account(
            fresh_install, "Dana Whitfield", "dana", last=datetime(2026, 11, 18, 19, 55, tzinfo=UTC)
        ),
        "Ines": add_account(fresh_install, "Inês Carvalho", "ines", admin=True),
        "Jordan": add_account(fresh_install, "Jordan Pike", "jpike", temporary=True),
        "Kelsey": add_account(fresh_install, "Kelsey Pike", "kpike", active=False),
    }
    return ids


@pytest.fixture
def marcus(fresh_install, shop):
    return browser_for(fresh_install, shop["Marcus"])
