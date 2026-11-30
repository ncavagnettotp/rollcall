"""The sign-in pages: setting up the first admin on a fresh install, signing in, signing out,
and choosing one's own password after signing in with a temporary one (add-accounts design.md
decisions 3, 5, 8, 9 and 11).

The setup form is open only while no staff account exists. Two people setting up at the same
moment make one account: store.make_first_admin holds a lock, and the second gets the sign-in
page with a message.

Signing in gives a wrong username and a wrong password the same message, and checks a password
either way, so neither the answer nor its timing tells anyone which usernames exist. Only after
the right password is someone told their account is turned off. After 10 failures for a username
within 15 minutes, tries for it are refused without checking the password; the refused tries
aren't counted, so more tries during the wait don't make it longer.
"""

from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import passwords, sessions, store
from rollcall.db import transaction
from rollcall.views.shared import Message
from rollcall.views.sign_in import (
    PasswordForm,
    SetupForm,
    SetupInput,
    SignInForm,
    SignInPage,
)
from rollcall.web import read_form, render, safe_return

router = APIRouter()

SETUP_URL = "/setup"
SIGN_IN_URL = "/sign-in"
SIGN_OUT_URL = "/sign-out"
NEW_PASSWORD_URL = "/password"
TEMPLATE = "pages/sign_in.html"
SETUP_TITLE = "Set up Rollcall"
SOMEONE_ELSE = "Rollcall was just set up by someone else. Sign in, or ask them for an account."
WRONG = "That username and password don't match. Check both and try again."
TURNED_OFF = (
    "This account is turned off, so it can't sign in. An admin can turn it back on in Admin "
    "settings."
)
TOO_MANY = (
    "Too many tries for this username. Wait 15 minutes, or ask an admin to give you a new "
    "temporary password."
)
# Why the browser was sent here (?reason=): a fixed message, never text from the address.
REASONS = {
    "signed-out": Message("Signed out."),
    "turned-off": Message("Your account was turned off by an admin.", "error"),
    "password-reset": Message(
        "An admin gave your account a new temporary password. Sign in with it.", "error"
    ),
}
THROTTLE_TRIES = 10
THROTTLE_WINDOW = timedelta(minutes=15)
HOW_MANY = {
    1: "One value needs",
    2: "Two values need",
    3: "Three values need",
    4: "Four values need",
}


def _show(request: Request, page: SignInPage, status_code: int = 200):
    """The sign-in page before anyone is signed in: no navigation in the frame."""
    return render(request, TEMPLATE, {"page": page, "nav_items": []}, status_code)


def _to_sign_in() -> RedirectResponse:
    return RedirectResponse(SIGN_IN_URL, status_code=303)


def _to_setup() -> RedirectResponse:
    return RedirectResponse(SETUP_URL, status_code=303)


def _session_cookie(request: Request, token: str | None) -> tuple[bytes, bytes]:
    return sessions.cookie_header(token, secure=request.url.scheme == "https")


# --- signing in -------------------------------------------------------------------------------


def _sign_in_action(request: Request) -> str:
    """The form posts back here, carrying the page first asked for."""
    asked_for = request.query_params.get("next")
    return SIGN_IN_URL + (f"?{urlencode({'next': asked_for})}" if asked_for else "")


@router.get(SIGN_IN_URL)
async def sign_in_form(request: Request):
    if not await sessions.accounts_exist(request):
        return _to_setup()
    reason = REASONS.get(request.query_params.get("reason", ""))
    page = SignInPage(
        "Sign in", (reason,) if reason else (), sign_in=SignInForm(_sign_in_action(request))
    )
    return _show(request, page)


@router.post(SIGN_IN_URL)
async def sign_in(request: Request):
    if not await sessions.accounts_exist(request):
        return _to_setup()

    form = await read_form(request)
    username = form.get("username", "")
    result = await run_in_threadpool(
        _attempt,
        request.app.state.pool,
        passwords.normalize_username(username),
        form.get("password", ""),
        request.cookies.get(sessions.COOKIE),
    )
    if result.token is None:
        error = Message(result.error, "error")
        page = SignInPage("Sign in", sign_in=SignInForm(_sign_in_action(request), username, error))
        return _show(request, page, 422)

    if result.must_change_password:
        go_to = NEW_PASSWORD_URL
    else:
        go_to = safe_return(request.query_params.get("next", "/"))
    response = RedirectResponse(go_to, status_code=303)
    response.raw_headers.append(_session_cookie(request, result.token))
    return response


@dataclass(frozen=True)
class _Attempt:
    error: str = ""  # why not, when token is None
    token: str | None = None
    must_change_password: bool = False


def _attempt(pool, username: str, password: str, old_token: str | None) -> _Attempt:
    """Check one sign-in. On success, start a session (ending this browser's old one)."""
    with pool.connection() as conn:
        if store.recent_failures(conn, username, THROTTLE_WINDOW) >= THROTTLE_TRIES:
            return _Attempt(TOO_MANY)
        account = store.find_account_by_username(conn, username)

    if account is None:
        right = passwords.verify_unknown_account(password)
    else:
        right = passwords.verify_password(account.password_hash, password)
    if not right:
        with pool.connection() as conn:
            store.record_failure(conn, username)
        return _Attempt(WRONG)
    if not account.active:
        return _Attempt(TURNED_OFF)

    new_hash = None
    if passwords.needs_rehash(account.password_hash):
        new_hash = passwords.hash_password(password)
    with transaction(pool) as conn:
        store.record_sign_in(conn, account.id, username, new_hash)
        if old_token:
            store.delete_session(conn, old_token)
        token = store.start_session(conn, account.id)
    return _Attempt(token=token, must_change_password=account.must_change_password)


@router.post(SIGN_OUT_URL)
async def sign_out(request: Request):
    """Ends this browser's session only. The access check let only a signed-in browser in."""
    staff = request.state.staff
    await run_in_threadpool(_end_session, request.app.state.pool, staff.session_token)
    response = RedirectResponse(f"{SIGN_IN_URL}?reason=signed-out", status_code=303)
    response.raw_headers.append(_session_cookie(request, None))
    return response


def _end_session(pool, token: str) -> None:
    with pool.connection() as conn:
        store.delete_session(conn, token)


# --- choosing a new password -----------------------------------------------------------------

NEW_PASSWORD_TITLE = "Choose a new password"


def _password_page(request: Request, errors: dict[str, str], status_code: int = 200):
    staff = request.state.staff
    form = PasswordForm(NEW_PASSWORD_URL, staff.name, SIGN_OUT_URL, errors, staff.version)
    return _show(request, SignInPage(NEW_PASSWORD_TITLE, change_password=form), status_code)


@router.get(NEW_PASSWORD_URL)
async def new_password_form(request: Request):
    if not await run_in_threadpool(_still_temporary, request.app.state.pool, request.state.staff):
        return RedirectResponse("/", status_code=303)
    return _password_page(request, {})


@router.post(NEW_PASSWORD_URL)
async def choose_new_password(request: Request):
    """Saves the person's own password. The form carries the account version it was shown
    with; if the account changed since (the same person saved in another browser), nothing is
    saved and this browser is signed out."""
    staff = request.state.staff
    pool = request.app.state.pool
    if not await run_in_threadpool(_still_temporary, pool, staff):
        return RedirectResponse("/", status_code=303)

    form = await read_form(request)
    try:
        version = int(form.get("version", ""))
    except ValueError:
        raise HTTPException(400) from None
    password = form.get("password", "")
    errors = passwords.password_problems(password, form.get("password_again", ""))
    if errors:
        return _password_page(request, errors, 422)

    password_hash = await run_in_threadpool(passwords.hash_password, password)
    saved = await run_in_threadpool(
        _choose_own_password, pool, staff.account_id, version, password_hash, staff.session_token
    )
    if not saved:
        response = RedirectResponse(SIGN_IN_URL, status_code=303)
        response.raw_headers.append(_session_cookie(request, None))
        return response
    return RedirectResponse("/", status_code=303)


def _still_temporary(pool, staff) -> bool:
    """Whether this account still signs in with a temporary password. Read afresh: the access
    check lets every signed-in account reach this address."""
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT must_change_password FROM staff_accounts WHERE id = %s", (staff.account_id,)
        ).fetchone()
    return bool(row and row[0])


def _choose_own_password(pool, account_id, version, password_hash, token) -> bool:
    with transaction(pool) as conn:
        saved = store.choose_own_password(conn, account_id, version, password_hash, token)
        if not saved:
            store.delete_session(conn, token)
        return saved


# --- setting up the first admin ---------------------------------------------------------------


@router.get(SETUP_URL)
async def setup_form(request: Request):
    if await sessions.accounts_exist(request):
        return _to_sign_in()
    return _show(request, SignInPage(SETUP_TITLE, setup=SetupForm(SETUP_URL)))


@router.post(SETUP_URL)
async def set_up(request: Request):
    if await sessions.accounts_exist(request):
        return _to_sign_in()

    form = await read_form(request)
    name, username = form.get("name", ""), form.get("username", "")
    password = form.get("password", "")
    errors = {
        field: problem
        for field, problem in (
            ("name", passwords.name_problem(name, yours=True)),
            ("username", passwords.username_problem(username)),
        )
        if problem
    } | passwords.password_problems(password, form.get("password_again", ""))
    if errors:
        summary = Message(f"{HOW_MANY[len(errors)]} fixing before Rollcall can be set up.", "error")
        setup = SetupForm(SETUP_URL, SetupInput(name, username), errors)
        return _show(request, SignInPage(SETUP_TITLE, (summary,), setup=setup), 422)

    password_hash = await run_in_threadpool(passwords.hash_password, password)
    token = await run_in_threadpool(
        _make_first_admin,
        request.app.state.pool,
        name.strip(),
        passwords.normalize_username(username),
        password_hash,
    )
    if token is None:
        page = SignInPage(
            "Sign in", (Message(SOMEONE_ELSE, "error"),), sign_in=SignInForm(SIGN_IN_URL)
        )
        return _show(request, page, 409)

    request.app.state.accounts_exist = True
    response = RedirectResponse("/", status_code=303)
    response.raw_headers.append(_session_cookie(request, token))
    return response


def _make_first_admin(pool, name: str, username: str, password_hash: str) -> str | None:
    """Make the first admin and start their session; None if someone else set up first."""
    with transaction(pool) as conn:
        account_id = store.make_first_admin(
            conn, name=name, username=username, password_hash=password_hash
        )
        return None if account_id is None else store.start_session(conn, account_id)
