"""Admin settings: staff accounts and the shop's "in too long" setting (add-accounts design.md
decisions 7, 9, 10 and 11). Admins only.

Every route here is on `router`, whose require_admin dependency refuses anyone else with 403, so
an action added later can't be left open by forgetting it. Admin status is read afresh on every
request by the access check, so an admin made staff a moment ago is refused at once.

Each account button posts the account's version as shown, so an action on a row someone else
changed meanwhile can be refused (the actions come in later tasks).
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import store
from rollcall.views.admin import AccountForm, AdminPage, SettingsForm, StaffAccount
from rollcall.views.shared import Action
from rollcall.web import NavItem, render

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
    accounts, settings = await run_in_threadpool(_read, request.app.state.pool)
    page = build_page(
        request.state.staff.account_id,
        accounts,
        settings,
        new_account="new" in request.query_params,
    )
    return render(request, TEMPLATE, {"page": page})


def _read(pool) -> tuple[list[store.AccountRow], store.ShopSettings]:
    with pool.connection() as conn:
        return store.list_accounts(conn), store.shop_settings(conn)


# --- building the page ------------------------------------------------------------------------


def _account_action(label: str, account: store.AccountRow, path: str, kind: str) -> Action:
    url = f"{ACCOUNTS_URL}/{account.id}/{path}"
    return Action(label, url, post=True, kind=kind, fields=(("version", str(account.version)),))


def _staff_account(account: store.AccountRow, your_id: int, only_admin: bool) -> StaffAccount:
    """One row: its buttons, or why it has none."""
    note = None
    if account.id == your_id:
        actions, note = (), ONLY_ADMIN if only_admin else YOURSELF
    elif not account.active:
        actions = (_account_action("Turn on", account, "turn-on", "secondary"),)
    else:
        role = (
            _account_action("Make staff", account, "make-staff", "secondary")
            if account.is_admin
            else _account_action("Make admin", account, "make-admin", "secondary")
        )
        actions = (
            _account_action("Reset password", account, "reset-password", "secondary"),
            role,
            _account_action("Turn off", account, "turn-off", "quiet"),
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
    new_account: bool = False,
) -> AdminPage:
    """The page for the admin with id your_id: active accounts admins first then by name, and
    turned-off accounts by name."""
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
        SettingsForm(SETTINGS_URL, str(settings.too_long_months)),
        () if new_account else (Action("New staff account", NEW_ACCOUNT_URL),),
        AccountForm(ACCOUNTS_URL, ADMIN_URL) if new_account else None,
    )
