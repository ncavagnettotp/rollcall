"""The SQL for staff accounts and sessions (add-accounts design.md decisions 2 and 5).

Each function takes a connection; the caller decides the transaction. Session tokens are never
stored: only their SHA-256.
"""

import hashlib
import secrets
from dataclasses import dataclass

import psycopg


def new_token() -> str:
    """A session token for the cookie: 32 random bytes, URL-safe (43 characters)."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


@dataclass(frozen=True)
class Session:
    """A browser's session and the account it belongs to, as the access check needs them."""

    token_hash: bytes
    ended_reason: str | None  # turned-off or password-reset: an admin ended it
    account_id: int
    name: str
    username: str
    is_admin: bool
    active: bool
    must_change_password: bool
    version: int


def any_accounts(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM staff_accounts)").fetchone()[0]


def insert_account(
    conn: psycopg.Connection,
    *,
    name: str,
    username: str,
    password_hash: str,
    is_admin: bool,
    must_change_password: bool,
    changed_by: int | None,
) -> int:
    """Add an account and return its id. The values must already pass the rules in passwords.py;
    the database refuses anything else."""
    return conn.execute(
        "INSERT INTO staff_accounts"
        " (name, username, password_hash, is_admin, must_change_password, changed_by)"
        " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (name, username, password_hash, is_admin, must_change_password, changed_by),
    ).fetchone()[0]


def start_session(conn: psycopg.Connection, account_id: int) -> str:
    """Start a session for the account and return the token for the browser's cookie."""
    token = new_token()
    conn.execute(
        "INSERT INTO sessions (token_hash, account_id) VALUES (%s, %s)",
        (token_hash(token), account_id),
    )
    return token


def find_session(conn: psycopg.Connection, token: str) -> Session | None:
    row = conn.execute(
        "SELECT s.token_hash, s.ended_reason, a.id, a.name, a.username, a.is_admin, a.active,"
        " a.must_change_password, a.version"
        " FROM sessions s JOIN staff_accounts a ON a.id = s.account_id"
        " WHERE s.token_hash = %s",
        (token_hash(token),),
    ).fetchone()
    return Session(bytes(row[0]), *row[1:]) if row else None


def delete_session(conn: psycopg.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash(token),))
