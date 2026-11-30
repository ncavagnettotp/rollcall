"""The session cookie and the access check on every request (add-accounts design.md decisions 5
and 6).

Default deny: every address needs a signed-in staff account unless it is in OPEN. A route added
later is protected without anyone remembering to protect it.
"""

from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from rollcall.accounts import store
from rollcall.web import render_error

COOKIE = "rollcall_session"
# The longest browsers keep a cookie. Sessions have no time limit (owner, 2026-11-30), so every
# signed-in response sends the cookie again with a fresh 400 days.
COOKIE_MAX_AGE = 400 * 24 * 60 * 60

OPEN_PATHS = frozenset({"/sign-in", "/setup", "/health", "/theme"})
OPEN_PREFIXES = ("/static/", "/mockups/")  # the gallery: only registered when MOCKUPS=on
NEW_PASSWORD_PATHS = frozenset({"/password", "/sign-out"})  # all a temporary password may use
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class Staff:
    """The signed-in staff member, on request.state.staff."""

    account_id: int
    name: str
    username: str
    is_admin: bool
    version: int  # of the account, as read at the start of this request
    session_token: str


def is_open(path: str) -> bool:
    return path in OPEN_PATHS or path == "/mockups" or path.startswith(OPEN_PREFIXES)


def from_this_site(request: Request) -> bool:
    """True when a form was posted by a Rollcall page: its Origin (or, failing that, its
    Referer) names this host. Browsers send Origin with every form post."""
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        return False
    parts = urlsplit(source)
    host = request.headers.get("host", "")
    return parts.scheme in ("http", "https") and bool(host) and parts.netloc.lower() == host.lower()


def cookie_header(token: str | None, *, secure: bool) -> tuple[bytes, bytes]:
    """The Set-Cookie header that keeps the session (or, with no token, forgets it)."""
    response = Response()
    if token is None:
        response.delete_cookie(COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
    else:
        response.set_cookie(
            COOKIE,
            token,
            max_age=COOKIE_MAX_AGE,
            path="/",
            secure=secure,
            httponly=True,
            samesite="lax",
        )
    return next((k, v) for k, v in response.raw_headers if k == b"set-cookie")


def go_to(request: Request, url: str) -> Response:
    """Send the browser to url: a redirect, or for htmx a header that moves the whole window."""
    if request.headers.get("HX-Request") == "true":
        return Response(status_code=200, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)


def sign_in_url(request: Request, reason: str | None = None) -> str:
    """The sign-in page, returning afterwards to the address that was asked for."""
    asked_for = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    values = {"next": asked_for} | ({"reason": reason} if reason else {})
    return "/sign-in?" + urlencode(values)


class RequireStaff:
    """Lets a request through only for a signed-in staff member; see the module docstring.

    Added inside web.CatchErrors, so a failure here gets the usual error page and headers.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        secure = scope.get("scheme") == "https"
        scope.setdefault("state", {})["staff"] = None

        if request.method in UNSAFE_METHODS and not from_this_site(request):
            refused = render_error(
                request,
                403,
                "Not sent",
                "This form didn't come from a Rollcall page, so nothing was changed. Go back to "
                "Rollcall and try again.",
            )
            await refused(scope, receive, send)
            return

        if is_open(request.url.path):
            await self.app(scope, receive, send)
            return

        pool = request.app.state.pool
        if not await accounts_exist(request):
            await go_to(request, "/setup")(scope, receive, send)
            return

        token = request.cookies.get(COOKIE)
        session = await run_in_threadpool(_find, pool, token) if token else None

        if session is None:
            response = go_to(request, sign_in_url(request))
            if token:
                response.raw_headers.append(cookie_header(None, secure=secure))
            await response(scope, receive, send)
            return

        if session.ended_reason or not session.active:
            await run_in_threadpool(_delete, pool, token)
            reason = session.ended_reason or "turned-off"
            response = go_to(request, sign_in_url(request, reason))
            response.raw_headers.append(cookie_header(None, secure=secure))
            await response(scope, receive, send)
            return

        if session.must_change_password and request.url.path not in NEW_PASSWORD_PATHS:
            await go_to(request, "/password")(scope, receive, send)
            return

        scope["state"]["staff"] = Staff(
            session.account_id,
            session.name,
            session.username,
            session.is_admin,
            session.version,
            token,
        )
        keep = cookie_header(token, secure=secure)

        async def send_signed_in(message: Message):
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"
                ]
                headers.append((b"cache-control", b"no-store"))
                # A page that sets the session cookie itself (signing out) decides; else renew it.
                sets_session = any(
                    k.lower() == b"set-cookie" and v.startswith(COOKIE.encode() + b"=")
                    for k, v in headers
                )
                if not sets_session:
                    headers.append(keep)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_signed_in)


async def accounts_exist(request: Request) -> bool:
    """Whether any staff account exists. Accounts are never deleted, so once one exists the
    answer is kept for the life of the app."""
    state = request.app.state
    if not getattr(state, "accounts_exist", False):
        state.accounts_exist = await run_in_threadpool(_any_accounts, state.pool)
    return state.accounts_exist


def _any_accounts(pool) -> bool:
    with pool.connection() as conn:
        return store.any_accounts(conn)


def _find(pool, token: str) -> store.Session | None:
    with pool.connection() as conn:
        return store.find_session(conn, token)


def _delete(pool, token: str) -> None:
    with pool.connection() as conn:
        store.delete_session(conn, token)
