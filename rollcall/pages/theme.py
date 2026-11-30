"""The light/dark switch in the header of every page (add-ui-components design.md decision 9).

The switch is a small form posting `mode` (light, dark or device) and `next` (the address it was
on). The choice is kept in a cookie for that browser; device forgets it, so the page follows the
device's own setting again. The answer always leads back inside Rollcall.

The form is read with web.read_form. No CSRF token: a forged post could only change a colour
scheme.
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from rollcall.web import THEME_COOKIE, THEME_MODES, read_form, safe_return

router = APIRouter()

ONE_YEAR = 365 * 24 * 60 * 60
MAX_FORM_BYTES = 2048  # two short fields


@router.post("/theme")
async def choose_theme(request: Request):
    form = await read_form(request, max_bytes=MAX_FORM_BYTES)
    mode = form.get("mode")
    if mode not in (*THEME_MODES, "device"):
        raise HTTPException(400)
    response = RedirectResponse(safe_return(form.get("next", "/")), status_code=303)
    if mode == "device":
        response.delete_cookie(THEME_COOKIE, path="/", httponly=True, samesite="lax")
    else:
        response.set_cookie(
            THEME_COOKIE, mode, max_age=ONE_YEAR, path="/", httponly=True, samesite="lax"
        )
    return response
