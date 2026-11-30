"""Admin settings: staff accounts and the shop's "in too long" setting (add-accounts design.md
decisions 7, 9, 10 and 11). Admins only.

Every route here is on `router`, whose require_admin dependency refuses anyone else with 403, so
an action added later can't be left open by forgetting it. Admin status is read afresh on every
request by the access check, so an admin made staff a moment ago is refused at once.

Each account button posts the account's version as shown. An action locks the acting admin's
row and the account's row (in id order), checks the acting admin is still an active admin and
that the version still matches, and only then changes anything. Its result is a one-time message
kept on the admin's own session (store.set_flash) and shown by the next GET /admin: that is how a
temporary password reaches only that admin, once, and never an address, cookie or log.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.errors import UniqueViolation
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import passwords, store
from rollcall.db import transaction
from rollcall.views.admin import AccountForm, AccountInput, AdminPage, SettingsForm, StaffAccount
from rollcall.views.shared import Action, Conflict, Message
from rollcall.web import NavItem, format_shop_time, read_form, render, values_need_fixing

ADMIN_URL = "/admin"
NAV_ITEM = NavItem("Admin settings", ADMIN_URL, admins_only=True)
NEW_ACCOUNT_URL = f"{ADMIN_URL}?new"
ACCOUNTS_URL = f"{ADMIN_URL}/accounts"
SETTINGS_URL = f"{ADMIN_URL}/settings"
TEMPLATE = "pages/admin.html"
TITLE = "Admin settings"

ONLY_ADMIN = (
    "The only admin, so it can't be made staff or turned off. Make another account an admin first."
)
YOURSELF = "Your own account: another admin can make it staff or turn it off."


def require_admin(request: Request) -> None:
    staff = request.state.staff
    if staff is None or not staff.is_admin:
        raise HTTPException(403)


router = APIRouter(prefix=ADMIN_URL, dependencies=[Depends(require_admin)])


@router.get("")
async def admin_page(request: Request):
    form = AccountForm(ACCOUNTS_URL, ADMIN_URL) if "new" in request.query_params else None
    return await _show(request, account_form=form)


async def _show(
    request: Request,
    *,
    account_form: AccountForm | None = None,
    settings_form: SettingsForm | None = None,
    messages: tuple[Message, ...] = (),
    status_code: int = 200,
):
    """The page as it is now, with this admin's waiting messages (shown once) first."""
    staff = request.state.staff
    accounts, settings, waiting = await run_in_threadpool(
        _read, request.app.state.pool, staff.session_token
    )
    page = build_page(
        staff.account_id,
        accounts,
        settings,
        account_form=account_form,
        settings_form=settings_form,
        messages=tuple(Message(m["text"], m["kind"]) for m in waiting) + messages,
    )
    return render(request, TEMPLATE, {"page": page}, status_code)


def _read(pool, token: str) -> tuple[list[store.AccountRow], store.ShopSettings, list[dict]]:
    with pool.connection() as conn:
        return store.list_accounts(conn), store.shop_settings(conn), store.take_flash(conn, token)


def _back_to_admin() -> RedirectResponse:
    return RedirectResponse(ADMIN_URL, status_code=303)


def _message(text: str, kind: str = "success") -> dict:
    return {"text": text, "kind": kind}


def _still_admin(locked: dict[int, store.LockedAccount], account_id: int) -> None:
    """Refuse an admin turned off or made staff a moment before their own action."""
    me = locked.get(account_id)
    if me is None or not (me.active and me.is_admin):
        raise HTTPException(403)


def _version(form: dict[str, str]) -> int:
    """The version a form was shown with. Not a number: the form wasn't made by Rollcall."""
    try:
        return int(form.get("version", ""))
    except ValueError:
        raise HTTPException(400) from None


async def _posted_version(request: Request) -> int:
    return _version(await read_form(request))


def changed_meanwhile(account: store.LockedAccount, shop_timezone) -> str:
    who = account.changed_by or "another admin"
    when = format_shop_time(account.changed_at, shop_timezone)
    return (
        f"{account.name}'s account was changed by {who} at {when} while you were looking. Check "
        "it and try again."
    )


# --- making an account ------------------------------------------------------------------------


def taken_message(conn, username: str, typed_name: str) -> str:
    """Says who has the username and suggests a free one: the username with the new person's
    last initial (or, with no name typed, the owner's), else with a number."""
    owner = store.name_with_username(conn, username) or "someone else"
    initial = ""
    for name in (typed_name, owner):
        words = name.split()
        if len(words) > 1 and words[-1][0].lower().isascii() and words[-1][0].isalpha():
            initial = words[-1][0].lower()
            break
    candidates = ([f"{username}.{initial}"] if initial else []) + [
        f"{username}{number}" for number in range(2, 100)
    ]
    candidates = [c for c in candidates if passwords.username_problem(c) is None]
    taken = store.usernames_taken(conn, candidates)
    free = next((c for c in candidates if c not in taken), None)
    suggestion = f"Try {free} or a different name." if free else "Try a different name."
    return f"{username} is already taken ({owner}). {suggestion}"


@router.post("/accounts")
async def make_account(request: Request):
    form = await read_form(request)
    name, typed_username = form.get("name", ""), form.get("username", "")
    values = AccountInput(name, typed_username, form.get("is_admin") == "yes")
    username = passwords.normalize_username(typed_username)
    pool = request.app.state.pool
    me = request.state.staff

    errors = {}
    if problem := passwords.name_problem(name):
        errors["name"] = problem
    if problem := passwords.username_problem(typed_username):
        errors["username"] = problem
    else:
        errors |= await run_in_threadpool(_username_free, pool, username, name)

    password = passwords.make_temporary_password()
    if not errors:
        password_hash = await run_in_threadpool(passwords.hash_password, password)
        errors = await run_in_threadpool(
            _make, pool, me, name.strip(), username, values.is_admin, password_hash, password
        )
    if errors:
        summary = Message(values_need_fixing(len(errors), "the account can be made"), "error")
        account_form = AccountForm(ACCOUNTS_URL, ADMIN_URL, values, errors)
        return await _show(request, account_form=account_form, messages=(summary,), status_code=422)
    return _back_to_admin()


def _username_free(pool, username: str, name: str) -> dict[str, str]:
    with pool.connection() as conn:
        if store.name_with_username(conn, username) is None:
            return {}
        return {"username": taken_message(conn, username, name)}


def _make(pool, me, name, username, is_admin, password_hash, password) -> dict[str, str]:
    """Make the account and leave its temporary password for this admin; or, when someone took
    the username a moment ago, the form's error."""
    try:
        with transaction(pool) as conn:
            _still_admin(store.lock_accounts(conn, [me.account_id]), me.account_id)
            store.create_account(
                conn,
                name=name,
                username=username,
                password_hash=password_hash,
                is_admin=is_admin,
                by_account_id=me.account_id,
            )
            made = _message(
                f"Account made for {name}. Temporary password: {password}. Give it to them in "
                "person; they choose their own when they first sign in. It is not shown again."
            )
            store.set_flash(conn, me.session_token, [made])
    except UniqueViolation:
        return _username_free(pool, username, name)
    return {}


# --- the buttons on an account: reset password, make admin / staff, turn off / on ------------

OWN_ACCOUNT = "You can't change your own account here; another admin can."


@dataclass(frozen=True)
class AccountChange:
    """What one account button does, once the shared checks have passed: change the locked
    account and return the message to show, or return a message saying why not."""

    apply: Callable[[psycopg.Connection, store.LockedAccount, int], dict]
    removes_admin: bool = False  # make staff, turn off: refused for the only admin


def _turned_off(account: store.LockedAccount) -> dict:
    return _message(f"{account.name}'s account is turned off. Turn it on first.", "error")


def _make_admin(conn, account, by) -> dict | None:
    if not account.active:
        return _turned_off(account)
    if account.is_admin:
        return _message(f"{account.name} is already an admin.", "error")
    store.change_account(conn, account.id, "made_admin", by, is_admin=True)
    return None


def _make_staff(conn, account, by) -> dict | None:
    if not account.active:
        return _turned_off(account)
    if not account.is_admin:
        return _message(f"{account.name} is already staff.", "error")
    store.change_account(conn, account.id, "made_staff", by, is_admin=False)
    return None


def _turn_off(conn, account, by) -> dict | None:
    if not account.active:
        return _message(f"{account.name}'s account is already turned off.", "error")
    store.change_account(conn, account.id, "turned_off", by, active=False)
    return None


def _turn_on(conn, account, by) -> dict | None:
    if account.active:
        return _message(f"{account.name}'s account is already on.", "error")
    store.change_account(conn, account.id, "turned_on", by, active=True)
    return None


ACTIONS = {
    "make-admin": AccountChange(_make_admin),
    "make-staff": AccountChange(_make_staff, removes_admin=True),
    "turn-off": AccountChange(_turn_off, removes_admin=True),
    "turn-on": AccountChange(_turn_on),
}


def _reset_to(password: str, password_hash: str) -> AccountChange:
    def apply(conn, account, by) -> dict:
        if not account.active:
            return _turned_off(account)
        store.reset_password(conn, account.id, password_hash, by)
        return _message(
            f"New temporary password for {account.name}: {password}. Their old password no "
            "longer works; they choose a new one when they sign in. It is not shown again."
        )

    return AccountChange(apply)


def _account_action(
    pool, me, account_id: int, version: int, shop_timezone, change: AccountChange
) -> None:
    """Run one account button. Locks the acting admin's row and the account's row (in id order)
    and, in this order: refuses an admin who lost admin a moment ago (403); refuses their own
    account; refuses a page older than the account's last change; then lets the change decide.
    Whatever it says is kept for this admin's next page.

    Holding both rows is what keeps an admin: nobody acts on their own account, and an acting
    admin is still an active admin, so the account acted on is never the only admin. Two admins
    removing each other wait in turn, and the second is no longer an admin."""
    with transaction(pool) as conn:
        locked = store.lock_accounts(conn, [me.account_id, account_id])
        _still_admin(locked, me.account_id)
        account = locked.get(account_id)
        if account is None:
            raise HTTPException(404)
        if account.id == me.account_id:
            only = change.removes_admin and store.active_admin_count(conn) == 1
            result = _message(ONLY_ADMIN if only else OWN_ACCOUNT, "error")
        elif account.version != version:
            result = _message(changed_meanwhile(account, shop_timezone), "error")
        else:
            result = change.apply(conn, account, me.account_id)
        if result:
            store.set_flash(conn, me.session_token, [result])


async def _run(request: Request, account_id: int, change: AccountChange):
    await run_in_threadpool(
        _account_action,
        request.app.state.pool,
        request.state.staff,
        account_id,
        await _posted_version(request),
        request.app.state.settings.shop_timezone,
        change,
    )
    return _back_to_admin()


@router.post("/accounts/{account_id}/reset-password")
async def reset_password(request: Request, account_id: int):
    password = passwords.make_temporary_password()
    password_hash = await run_in_threadpool(passwords.hash_password, password)
    return await _run(request, account_id, _reset_to(password, password_hash))


def _add_action_route(path: str, change: AccountChange) -> None:
    async def account_button(request: Request, account_id: int):
        return await _run(request, account_id, change)

    account_button.__name__ = path.replace("-", "_")
    router.add_api_route(f"/accounts/{{account_id}}/{path}", account_button, methods=["POST"])


for _path, _change in ACTIONS.items():
    _add_action_route(_path, _change)


# --- the "in too long" setting ---------------------------------------------------------------

WHOLE_MONTHS = "Enter whole months, from 1 to 36."
MONTHS_RANGE = range(1, 37)


def whole_months(typed: str) -> int | None:
    """The months typed, if they are a whole number from 1 to 36."""
    typed = typed.strip()
    if not re.fullmatch(r"[0-9]{1,3}", typed) or int(typed) not in MONTHS_RANGE:
        return None
    return int(typed)


@router.post("/settings")
async def save_settings(request: Request):
    """Saves the setting if it is still at the version the form was shown with. Otherwise the
    page shows who saved meanwhile, keeps the value typed, and carries the new version, so saving
    again replaces theirs."""
    form = await read_form(request)
    version = _version(form)
    typed = form.get("too_long_months", "")
    months = whole_months(typed)
    if months is None:
        settings_form = SettingsForm(
            SETTINGS_URL, typed, {"too_long_months": WHOLE_MONTHS}, version=version
        )
        not_saved = Message("The setting was not saved.", "error")
        return await _show(
            request, settings_form=settings_form, messages=(not_saved,), status_code=422
        )

    newer = await run_in_threadpool(
        _save_setting, request.app.state.pool, request.state.staff, months, version
    )
    if newer is not None:
        conflict = Conflict(newer.changed_by or "another admin", newer.changed_at, ADMIN_URL)
        settings_form = SettingsForm(
            SETTINGS_URL, typed.strip(), conflict=conflict, version=newer.version
        )
        return await _show(request, settings_form=settings_form, status_code=409)
    return _back_to_admin()


def _save_setting(pool, me, months: int, version: int) -> store.LockedSettings | None:
    """Save, or return the newer setting someone else saved since the form was shown."""
    with transaction(pool) as conn:
        _still_admin(store.lock_accounts(conn, [me.account_id]), me.account_id)
        current = store.lock_settings(conn)
        if current.version != version:
            return current
        if months != current.too_long_months:
            store.change_too_long_months(conn, current.too_long_months, months, me.account_id)
        return None


# --- building the page ------------------------------------------------------------------------


def _button(label: str, account: store.AccountRow, path: str, kind: str) -> Action:
    url = f"{ACCOUNTS_URL}/{account.id}/{path}"
    return Action(label, url, post=True, kind=kind, fields=(("version", str(account.version)),))


def _staff_account(account: store.AccountRow, your_id: int, only_admin: bool) -> StaffAccount:
    """One row: its buttons, or why it has none."""
    note = None
    if account.id == your_id:
        actions, note = (), ONLY_ADMIN if only_admin else YOURSELF
    elif not account.active:
        actions = (_button("Turn on", account, "turn-on", "secondary"),)
    else:
        role = (
            _button("Make staff", account, "make-staff", "secondary")
            if account.is_admin
            else _button("Make admin", account, "make-admin", "secondary")
        )
        actions = (
            _button("Reset password", account, "reset-password", "secondary"),
            role,
            _button("Turn off", account, "turn-off", "quiet"),
        )
    return StaffAccount(
        account.name,
        account.username,
        account.is_admin,
        account.active,
        account.must_change_password,
        account.last_signed_in_at,
        account.id == your_id,
        actions,
        note,
    )


def build_page(
    your_id: int,
    accounts: list[store.AccountRow],
    settings: store.ShopSettings,
    *,
    account_form: AccountForm | None = None,
    settings_form: SettingsForm | None = None,
    messages: tuple[Message, ...] = (),
) -> AdminPage:
    """The page for the admin with id your_id: active accounts admins first then by name, and
    turned-off accounts by name. With the new account form open, there is no button to open it.
    settings_form: the setting as typed, after a mistake or a conflict; else the stored one."""
    active = sorted(
        (a for a in accounts if a.active), key=lambda a: (not a.is_admin, a.name.casefold(), a.id)
    )
    turned_off = sorted(
        (a for a in accounts if not a.active), key=lambda a: (a.name.casefold(), a.id)
    )
    only_admin = sum(a.is_admin for a in active) == 1
    return AdminPage(
        TITLE,
        tuple(_staff_account(a, your_id, only_admin) for a in active),
        tuple(_staff_account(a, your_id, only_admin) for a in turned_off),
        settings_form
        or SettingsForm(SETTINGS_URL, str(settings.too_long_months), version=settings.version),
        () if account_form else (Action("New staff account", NEW_ACCOUNT_URL),),
        account_form,
        messages,
    )
