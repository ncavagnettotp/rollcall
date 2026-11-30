"""Shared test fixtures.

Every test session creates its own uniquely named PostgreSQL database on the throwaway server
from compose.test.yaml, and drops it at the end. Tests never touch SQLite or the app's real
database. Override the server with TEST_DATABASE_ADMIN_URL.
"""

import os
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

import psycopg
import pytest
from psycopg import sql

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
