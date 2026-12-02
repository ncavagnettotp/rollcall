"""The SQL for staff accounts and sessions (add-accounts design.md decisions 2 and 5).

Each function takes a connection; the caller decides the transaction. Session tokens are never
stored: only their SHA-256.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg
from psycopg.types.json import Jsonb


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


# The advisory lock that lets only one first-admin setup run at a time ("Setu").
SETUP_LOCK_KEY = 0x53657475


def make_first_admin(
    conn: psycopg.Connection, *, name: str, username: str, password_hash: str
) -> int | None:
    """Add the first account, as an admin signed in from now, and record it in history. Returns
    its id, or None when an account already exists (someone else set up first). Run inside a
    transaction: the lock is held until it ends, so two setups at once make one account."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (SETUP_LOCK_KEY,))
    if any_accounts(conn):
        return None
    account_id = insert_account(
        conn,
        name=name,
        username=username,
        password_hash=password_hash,
        is_admin=True,
        must_change_password=False,
        changed_by=None,
    )
    # Setting up signs them in, so it counts as their first sign-in.
    conn.execute("UPDATE staff_accounts SET last_signed_in_at = now() WHERE id = %s", (account_id,))
    record_history(conn, by_account_id=account_id, action="first_admin", account_id=account_id)
    return account_id


def record_history(
    conn: psycopg.Connection,
    *,
    by_account_id: int,
    action: str,
    account_id: int | None = None,
    detail: dict | None = None,
) -> None:
    """Add a row to admin_history, which can only grow."""
    conn.execute(
        "INSERT INTO admin_history (by_account_id, account_id, action, detail)"
        " VALUES (%s, %s, %s, %s)",
        (by_account_id, account_id, action, Jsonb(detail or {})),
    )


@dataclass(frozen=True)
class SignInAccount:
    """What signing in needs to know about the account with a username."""

    id: int
    password_hash: str
    active: bool
    must_change_password: bool


def find_account_by_username(conn: psycopg.Connection, username: str) -> SignInAccount | None:
    row = conn.execute(
        "SELECT id, password_hash, active, must_change_password FROM staff_accounts"
        " WHERE username = %s",
        (username,),
    ).fetchone()
    return SignInAccount(*row) if row else None


def recent_failures(conn: psycopg.Connection, username: str, window: timedelta) -> int:
    """How many failed sign-ins for this username in the last `window`."""
    return conn.execute(
        "SELECT count(*) FROM sign_in_failures WHERE username = %s AND at > now() - %s",
        (username, window),
    ).fetchone()[0]


def record_failure(conn: psycopg.Connection, username: str) -> None:
    conn.execute("INSERT INTO sign_in_failures (username) VALUES (%s)", (username,))


def record_sign_in(
    conn: psycopg.Connection, account_id: int, username: str, new_hash: str | None
) -> None:
    """A good sign-in: note the time, store an upgraded hash if there is one, and clear the
    username's failures. Also tidies up rows nobody will come back for: failures older than a
    day, and ended sessions whose browser has dropped the cookie by now."""
    conn.execute(
        "UPDATE staff_accounts SET last_signed_in_at = now(),"
        " password_hash = coalesce(%s, password_hash) WHERE id = %s",
        (new_hash, account_id),
    )
    conn.execute(
        "DELETE FROM sign_in_failures WHERE username = %s OR at < now() - interval '1 day'",
        (username,),
    )
    conn.execute(
        "DELETE FROM sessions WHERE ended_reason IS NOT NULL"
        " AND created_at < now() - interval '400 days'"
    )


def choose_own_password(
    conn: psycopg.Connection, account_id: int, version: int, password_hash: str, keep_token: str
) -> bool:
    """Replace a temporary password with the person's own, if the account is still at the
    version their form was shown with and still needs one. Ends every other session of the
    account and records it in history. Returns False, changing nothing, otherwise. Run inside a
    transaction: the account row stays locked until it ends."""
    row = conn.execute(
        "SELECT version, must_change_password FROM staff_accounts WHERE id = %s FOR UPDATE",
        (account_id,),
    ).fetchone()
    if row is None or row[0] != version or not row[1]:
        return False
    conn.execute(
        "UPDATE staff_accounts SET password_hash = %s, must_change_password = false,"
        " version = version + 1, changed_at = now(), changed_by = id WHERE id = %s",
        (password_hash, account_id),
    )
    conn.execute(
        "DELETE FROM sessions WHERE account_id = %s AND token_hash <> %s",
        (account_id, token_hash(keep_token)),
    )
    record_history(conn, by_account_id=account_id, action="password_chosen", account_id=account_id)
    return True


@dataclass(frozen=True)
class AccountRow:
    """An account as Admin settings lists it."""

    id: int
    name: str
    username: str
    is_admin: bool
    active: bool
    must_change_password: bool
    last_signed_in_at: datetime | None
    version: int


def list_accounts(conn: psycopg.Connection) -> list[AccountRow]:
    rows = conn.execute(
        "SELECT id, name, username, is_admin, active, must_change_password, last_signed_in_at,"
        " version FROM staff_accounts ORDER BY id"
    ).fetchall()
    return [AccountRow(*row) for row in rows]


@dataclass(frozen=True)
class ShopSettings:
    too_long_months: int
    version: int


def shop_settings(conn: psycopg.Connection) -> ShopSettings:
    return ShopSettings(
        *conn.execute("SELECT too_long_months, version FROM shop_settings WHERE id = 1").fetchone()
    )


def name_with_username(conn: psycopg.Connection, username: str) -> str | None:
    """The name on the account with this (lowercase) username, if there is one."""
    row = conn.execute(
        "SELECT name FROM staff_accounts WHERE username = %s", (username,)
    ).fetchone()
    return row[0] if row else None


def usernames_taken(conn: psycopg.Connection, usernames: list[str]) -> set[str]:
    rows = conn.execute(
        "SELECT username FROM staff_accounts WHERE username = ANY(%s)", (usernames,)
    ).fetchall()
    return {row[0] for row in rows}


def create_account(
    conn: psycopg.Connection,
    *,
    name: str,
    username: str,
    password_hash: str,
    is_admin: bool,
    by_account_id: int,
) -> int:
    """An admin makes an account with a temporary password; recorded in history. Raises
    psycopg.errors.UniqueViolation when the username was taken a moment ago."""
    account_id = insert_account(
        conn,
        name=name,
        username=username,
        password_hash=password_hash,
        is_admin=is_admin,
        must_change_password=True,
        changed_by=by_account_id,
    )
    record_history(
        conn,
        by_account_id=by_account_id,
        action="account_created",
        account_id=account_id,
        detail={"as": "admin" if is_admin else "staff"},
    )
    return account_id


@dataclass(frozen=True)
class LockedAccount:
    """An account row locked for an admin action, with who last changed it and when."""

    id: int
    name: str
    is_admin: bool
    active: bool
    version: int
    changed_by: str | None  # their name
    changed_at: datetime


def lock_accounts(conn: psycopg.Connection, account_ids: list[int]) -> dict[int, LockedAccount]:
    """Lock these account rows until the transaction ends, always in id order, so two admin
    actions on the same pair of accounts wait for each other instead of deadlocking."""
    # No join: a row locked after waiting is re-read as the other transaction left it, but a
    # joined row is not, so a joined name would be the old changer's or missing. A subquery is
    # evaluated against the row as it now is.
    rows = conn.execute(
        "SELECT a.id, a.name, a.is_admin, a.active, a.version,"
        " (SELECT c.name FROM staff_accounts c WHERE c.id = a.changed_by), a.changed_at"
        " FROM staff_accounts a WHERE a.id = ANY(%s) ORDER BY a.id FOR UPDATE",
        (sorted(set(account_ids)),),
    ).fetchall()
    return {row[0]: LockedAccount(*row) for row in rows}


def reset_password(
    conn: psycopg.Connection, account_id: int, password_hash: str, by_account_id: int
) -> None:
    """Give the account a new temporary password: the old one stops working, its sessions end
    with the reason shown at their next page, and it is recorded in history."""
    conn.execute(
        "UPDATE staff_accounts SET password_hash = %s, must_change_password = true,"
        " version = version + 1, changed_at = now(), changed_by = %s WHERE id = %s",
        (password_hash, by_account_id, account_id),
    )
    conn.execute(
        "UPDATE sessions SET ended_reason = 'password-reset' WHERE account_id = %s",
        (account_id,),
    )
    record_history(
        conn, by_account_id=by_account_id, action="password_reset", account_id=account_id
    )


def change_account(
    conn: psycopg.Connection,
    account_id: int,
    action: str,
    by_account_id: int,
    *,
    is_admin: bool | None = None,
    active: bool | None = None,
) -> None:
    """Make an account admin or staff, or turn it off or on, and record it in history. Turning
    off ends its sessions; each browser is told why at its next page."""
    conn.execute(
        "UPDATE staff_accounts SET is_admin = coalesce(%s, is_admin),"
        " active = coalesce(%s, active), version = version + 1, changed_at = now(),"
        " changed_by = %s WHERE id = %s",
        (is_admin, active, by_account_id, account_id),
    )
    if active is False:
        conn.execute(
            "UPDATE sessions SET ended_reason = 'turned-off' WHERE account_id = %s",
            (account_id,),
        )
    record_history(conn, by_account_id=by_account_id, action=action, account_id=account_id)


def active_admin_count(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM staff_accounts WHERE is_admin AND active").fetchone()[
        0
    ]


def set_flash(conn: psycopg.Connection, token: str, messages: list[dict]) -> None:
    """Messages for this browser's next page only, such as a temporary password."""
    conn.execute(
        "UPDATE sessions SET flash = %s WHERE token_hash = %s",
        (Jsonb(messages), token_hash(token)),
    )


def take_flash(conn: psycopg.Connection, token: str) -> list[dict]:
    """This browser's waiting messages, removed as they are read, so they are shown once."""
    row = conn.execute(
        "UPDATE sessions s SET flash = NULL"
        " FROM (SELECT token_hash, flash FROM sessions"
        "       WHERE token_hash = %s AND flash IS NOT NULL FOR UPDATE) waiting"
        " WHERE s.token_hash = waiting.token_hash RETURNING waiting.flash",
        (token_hash(token),),
    ).fetchone()
    return row[0] if row else []


@dataclass(frozen=True)
class LockedSettings:
    too_long_months: int
    version: int
    changed_by: str | None  # their name; None before anyone changed it
    changed_at: datetime


def lock_settings(conn: psycopg.Connection) -> LockedSettings:
    """The shop's settings row, locked until the transaction ends."""
    return LockedSettings(
        *conn.execute(
            # A subquery, not a join: see lock_accounts.
            "SELECT s.too_long_months, s.version,"
            " (SELECT c.name FROM staff_accounts c WHERE c.id = s.changed_by), s.changed_at"
            " FROM shop_settings s WHERE s.id = 1 FOR UPDATE"
        ).fetchone()
    )


def change_too_long_months(
    conn: psycopg.Connection, before: int, after: int, by_account_id: int
) -> None:
    conn.execute(
        "UPDATE shop_settings SET too_long_months = %s, version = version + 1,"
        " changed_at = now(), changed_by = %s WHERE id = 1",
        (after, by_account_id),
    )
    record_history(
        conn,
        by_account_id=by_account_id,
        action="setting_changed",
        detail={"setting": "too_long_months", "from": before, "to": after},
    )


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
