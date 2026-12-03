"""Tire set routes: adding a set (checked in as it is saved), the set page, editing it (with its
current stay), checking out, checking in, archiving and restoring (design.md decisions 5, 8, 9
and 10).
"""

from dataclasses import replace

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from psycopg.errors import UniqueViolation
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import store as account_store
from rollcall.db import transaction
from rollcall.inventory import pages, rules, store
from rollcall.inventory.customers import archived_message, posted_version
from rollcall.inventory.pages import customer_url, set_url
from rollcall.views.shared import Action, Conflict, Link, Message
from rollcall.views.tire_set import (
    Accessories,
    CheckInForm,
    CheckInInput,
    Choice,
    CustomerSummary,
    Season,
    Status,
    Stay,
    TireSetDetails,
    TireSetForm,
    TireSetInput,
    TireSetPage,
)
from rollcall.web import format_shop_time, read_form, render, safe_return, values_need_fixing

TEMPLATE = "pages/tire_set.html"
FORM_BYTES = 16384  # notes up to 2,000 characters, and room for everything else
FORM_FIELDS = 40  # the set's fields, the check-in's, the version and hidden fields

router = APIRouter()


def checked_in_message(stay: rules.StayValues) -> dict:
    """ "Checked in. Rack B3, RO 48213.", leaving out what is missing."""
    where = ", ".join(
        part for part in (stay.location, stay.ro_number and f"RO {stay.ro_number}") if part
    )
    return {"text": f"Checked in. {where}." if where else "Checked in.", "kind": "success"}


def typed_set(form: dict[str, str]) -> TireSetInput:
    """The set's values as typed; an accessory not posted at all is left unknown."""
    text = {
        name: form.get(name, "")
        for name in (
            "front_size",
            "rear_size",
            "brand_model",
            "on_wheels",
            "wheel_description",
            "season",
            "vehicle",
            "vin",
            "plate",
            "notes",
        )
    }
    choices = {
        name: form.get(name, Choice.UNKNOWN.value)
        for name in ("lug_nuts", "center_caps", "centering_rings", "tpms_sensors")
    }
    return TireSetInput(**text, **choices)


def typed_check_in(form: dict[str, str]) -> CheckInInput:
    return CheckInInput(
        form.get("checked_in", ""), form.get("ro_number", ""), form.get("location", "")
    )


def customer_summary(customer: store.CustomerRow) -> CustomerSummary:
    return CustomerSummary(customer.name, customer.phones, customer_url(customer.id))


def form_page(
    customer: store.CustomerRow, form: TireSetForm, title: str, messages=()
) -> TireSetPage:
    """The tire set page showing only its form."""
    return TireSetPage(
        title=title,
        customer=customer_summary(customer),
        status=None,
        in_too_long=False,
        archived_on=None,
        details=None,
        current_stay=None,
        past_stays=(),
        actions=(),
        messages=messages,
        form=form,
    )


def new_form(customer_id: int, values: TireSetInput, check_in: CheckInInput, **changes):
    return TireSetForm(
        heading="New tire set",
        action_url=f"{customer_url(customer_id)}/sets",
        cancel_url=customer_url(customer_id),
        submit_label="Save and check in",
        values=values,
        check_in=check_in,
        **changes,
    )


# --- adding a set -------------------------------------------------------------------------------


@router.get("/customers/{customer_id:int}/sets/new")
async def new_set(request: Request, customer_id: int):
    found = await run_in_threadpool(_customer_for_new_set, request, customer_id)
    if isinstance(found, Response):
        return found
    customer, today = found
    form = new_form(customer.id, TireSetInput(), CheckInInput(today.isoformat()))
    return render(request, TEMPLATE, {"page": form_page(customer, form, "New tire set")})


def _customer_for_new_set(request: Request, customer_id: int):
    """The customer and the shop's today, or the answer when no set can be added: 404, or back
    to the customer with the archived message."""
    shop_timezone = request.app.state.settings.shop_timezone.key
    with transaction(request.app.state.pool) as conn:
        customer = store.read_customer(conn, customer_id, shop_timezone)
        if customer is None:
            raise HTTPException(404)
        if customer.archived_on is not None:
            token = request.state.staff.session_token
            account_store.set_flash(conn, token, [archived_message(customer.name)])
            return RedirectResponse(customer_url(customer.id), status_code=303)
        return customer, store.shop_today(conn, shop_timezone)


@router.post("/customers/{customer_id:int}/sets")
async def create_set(request: Request, customer_id: int):
    form = await read_form(request, max_bytes=FORM_BYTES, max_fields=FORM_FIELDS)
    found = await run_in_threadpool(_customer_for_new_set, request, customer_id)
    if isinstance(found, Response):
        return found
    customer, today = found
    typed, typed_stay = typed_set(form), typed_check_in(form)
    values, errors = rules.check_tire_set(typed)
    stay, stay_errors = rules.check_stay(typed_stay, today)
    errors |= stay_errors
    if errors:
        summary = Message(values_need_fixing(len(errors), "the set can be saved"), "error")
        page_form = new_form(customer.id, typed, typed_stay, errors=errors)
        page = form_page(customer, page_form, "New tire set", (summary,))
        return render(request, TEMPLATE, {"page": page}, 422)
    return await run_in_threadpool(_save_new_set, request, customer.id, values, stay)


def _save_new_set(request: Request, customer_id: int, values, stay) -> RedirectResponse:
    staff = request.state.staff
    with transaction(request.app.state.pool) as conn:
        customer = store.lock_customer(conn, customer_id)  # archived meanwhile?
        if customer.archived:
            account_store.set_flash(conn, staff.session_token, [archived_message(customer.name)])
            return RedirectResponse(customer_url(customer_id), status_code=303)
        tire_set_id = store.insert_tire_set(conn, customer_id, values, stay, by=staff.account_id)
        account_store.set_flash(conn, staff.session_token, [checked_in_message(stay)])
    return RedirectResponse(set_url(tire_set_id), status_code=303)


# --- the set page -------------------------------------------------------------------------------


@router.get("/sets/{tire_set_id:int}")
async def tire_set_page(request: Request, tire_set_id: int):
    shop_timezone = request.app.state.settings.shop_timezone.key
    found = await run_in_threadpool(
        _read_page,
        request.app.state.pool,
        tire_set_id,
        shop_timezone,
        request.state.staff.session_token,
    )
    if found is None:
        raise HTTPException(404)
    tire_set, customer, stays, waiting = found
    messages = tuple(Message(m["text"], m["kind"]) for m in waiting)
    return render(request, TEMPLATE, {"page": set_page(tire_set, customer, stays, messages)})


def _read_page(pool, tire_set_id: int, shop_timezone: str, token: str | None):
    """The set, its customer, its stays and, given a session token, that browser's waiting
    messages (taken: shown once)."""
    with pool.connection() as conn:
        tire_set = store.read_tire_set(conn, tire_set_id, shop_timezone)
        if tire_set is None:
            return None
        customer = store.read_customer(conn, tire_set.summary.customer_id, shop_timezone)
        stays = store.stays(conn, tire_set_id)
        waiting = account_store.take_flash(conn, token) if token else []
        return tire_set, customer, stays, waiting


def details(values: rules.TireSetValues) -> TireSetDetails:
    return TireSetDetails(
        sizes=tuple(size for size in (values.front_size, values.rear_size) if size),
        brand_model=values.brand_model or "–",
        on_wheels=values.on_wheels,
        wheel_description=values.wheel_description,
        season=Season(values.season) if values.season else None,
        accessories=Accessories(
            Choice(values.lug_nuts),
            Choice(values.center_caps),
            Choice(values.centering_rings),
            Choice(values.tpms_sensors),
        ),
        vehicle=values.vehicle,
        vin=values.vin,
        plate=values.plate,
        notes=values.notes,
    )


def stay(row: store.StayRow) -> Stay:
    """A stay, linking the invoice it was checked in from: "Invoice 900123", or just "Invoice"
    when no number was read from it."""
    invoice = None
    if row.invoice_id is not None:
        label = f"Invoice {row.invoice_number}" if row.invoice_number else "Invoice"
        invoice = Link(label, f"/invoices/{row.invoice_id}.pdf")
    return Stay(row.checked_in_on, row.ro_number, row.location, row.checked_out_on, invoice)


def set_actions(tire_set_id: int, status: Status) -> tuple[Action, ...]:
    """In the shop: Check out and Edit; out: Check in, Edit and Archive; archived: Restore."""
    url = set_url(tire_set_id)
    edit = Action("Edit", f"{url}/edit", kind="secondary")
    if status is Status.IN_SHOP:
        back = (("back", url),)
        return (Action("Check out", f"{url}/check-out", post=True, fields=back), edit)
    if status is Status.OUT:
        archive = Action("Archive", f"{url}/archive", post=True, kind="quiet")
        return (Action("Check in", f"{url}/check-in"), edit, archive)
    return (Action("Restore", f"{url}/restore", post=True, kind="secondary"),)


def set_page(
    tire_set: store.TireSetRow,
    customer: store.CustomerRow,
    stays: list[store.StayRow],
    messages: tuple[Message, ...],
) -> TireSetPage:
    """No buttons while the customer is archived: the set can't be used until they are
    restored."""
    summary = tire_set.summary
    status = pages.status_of(summary)
    actions = set_actions(summary.id, status)
    if customer.archived_on is not None:
        actions = ()
        note = f"{customer.name} is archived. Restore the customer to use this set."
        messages += (Message(note, "error"),)
    current = [row for row in stays if row.checked_out_on is None]
    return TireSetPage(
        title=pages.set_title(summary.front_size, summary.rear_size, summary.brand_model),
        customer=customer_summary(customer),
        status=status,
        in_too_long=summary.in_too_long,
        archived_on=summary.archived_on,
        details=details(tire_set.values),
        current_stay=stay(current[0]) if current else None,
        past_stays=tuple(stay(row) for row in stays if row.checked_out_on is not None),
        actions=actions,
        messages=messages,
    )


# --- editing ------------------------------------------------------------------------------------

SET_ARCHIVED = {"text": "This set is archived. Restore it first.", "kind": "error"}


def as_typed(values: rules.TireSetValues) -> TireSetInput:
    return TireSetInput(
        front_size=values.front_size,
        rear_size=values.rear_size or "",
        brand_model=values.brand_model or "",
        on_wheels="wheels" if values.on_wheels else "tires",
        wheel_description=values.wheel_description or "",
        season=values.season or "",
        lug_nuts=values.lug_nuts,
        center_caps=values.center_caps,
        centering_rings=values.centering_rings,
        tpms_sensors=values.tpms_sensors,
        vehicle=values.vehicle or "",
        vin=values.vin or "",
        plate=values.plate or "",
        notes=values.notes or "",
    )


def stay_as_typed(stay: rules.StayValues) -> CheckInInput:
    return CheckInInput(stay.checked_in.isoformat(), stay.ro_number or "", stay.location or "")


def edit_form(tire_set_id: int, values, check_in, version: int, **changes) -> TireSetForm:
    url = set_url(tire_set_id)
    form = {
        "heading": "Edit tire set",
        "action_url": url,
        "cancel_url": url,
        "submit_label": "Save",
        "values": values,
        "check_in": check_in,
        "version": version,
    }
    return TireSetForm(**(form | changes))


def _locked(conn, tire_set_id: int, token: str):
    """The set and its customer, locked in that order (design.md decision 5), or the answer when
    the set can't be edited: 404, or back to the set with the archived message."""
    customer_id = store.customer_of_set(conn, tire_set_id)
    if customer_id is None:
        raise HTTPException(404)
    customer = store.lock_customer(conn, customer_id)
    tire_set = store.lock_tire_set(conn, tire_set_id)
    refusal = None
    if tire_set.archived:
        refusal = SET_ARCHIVED
    elif customer.archived:
        refusal = archived_message(customer.name)
    if refusal:
        account_store.set_flash(conn, token, [refusal])
        return RedirectResponse(set_url(tire_set_id), status_code=303)
    return customer, tire_set


async def _page_without_buttons(
    request: Request, tire_set_id: int, form: TireSetForm | None, messages=()
):
    """The set page as the set is now, without its buttons: for the edit form (in place of the
    details) or the check-in step (in place of the buttons)."""
    shop_timezone = request.app.state.settings.shop_timezone.key
    found = await run_in_threadpool(
        _read_page, request.app.state.pool, tire_set_id, shop_timezone, None
    )
    if found is None:
        raise HTTPException(404)
    tire_set, customer, stays, _ = found
    page = set_page(tire_set, customer, stays, ())
    return replace(page, actions=(), messages=messages, form=form)


@router.get("/sets/{tire_set_id:int}/edit")
async def edit_set(request: Request, tire_set_id: int):
    found = await run_in_threadpool(_open_edit, request, tire_set_id)
    if isinstance(found, Response):
        return found
    tire_set = found
    check_in = stay_as_typed(tire_set.open_stay.values) if tire_set.open_stay else None
    form = edit_form(tire_set.id, as_typed(tire_set.values), check_in, tire_set.version)
    return render(
        request, TEMPLATE, {"page": await _page_without_buttons(request, tire_set_id, form)}
    )


def _open_edit(request: Request, tire_set_id: int):
    with transaction(request.app.state.pool) as conn:
        found = _locked(conn, tire_set_id, request.state.staff.session_token)
        return found if isinstance(found, Response) else found[1]


@router.post("/sets/{tire_set_id:int}")
async def save_set(request: Request, tire_set_id: int):
    form = await read_form(request, max_bytes=FORM_BYTES, max_fields=FORM_FIELDS)
    version = posted_version(form)
    typed = typed_set(form)
    typed_stay = typed_check_in(form) if "checked_in" in form else None
    result = await run_in_threadpool(_save_edit, request, tire_set_id, typed, typed_stay, version)
    if isinstance(result, Response):
        return result
    kind, page_form = result
    if kind == "errors":
        count = len(page_form.errors)
        summary = Message(values_need_fixing(count, "the set can be saved"), "error")
        page = await _page_without_buttons(request, tire_set_id, page_form, (summary,))
        return render(request, TEMPLATE, {"page": page}, 422)
    page = await _page_without_buttons(request, tire_set_id, page_form)
    return render(request, TEMPLATE, {"page": page}, 409)


def _save_edit(request: Request, tire_set_id: int, typed, typed_stay, version: int):
    """Save; or return the form with its mistakes, or with the set as someone else saved it
    since the form was opened (a check-out counts: it changes the version too)."""
    staff = request.state.staff
    shop_timezone = request.app.state.settings.shop_timezone.key
    with transaction(request.app.state.pool) as conn:
        found = _locked(conn, tire_set_id, staff.session_token)
        if isinstance(found, Response):
            return found
        _, tire_set = found
        if tire_set.version != version:
            conflict = Conflict(
                tire_set.changed_by, tire_set.changed_at, f"{set_url(tire_set_id)}/edit"
            )
            check_in = typed_stay if tire_set.open_stay else None
            form = edit_form(tire_set_id, typed, check_in, tire_set.version, conflict=conflict)
            return "conflict", form
        values, errors = rules.check_tire_set(typed)
        stay = None
        if tire_set.open_stay is not None and typed_stay is not None:
            today = store.shop_today(conn, shop_timezone)
            stay, stay_errors = rules.check_stay(
                typed_stay, today, earliest=tire_set.last_checked_out_on
            )
            errors |= stay_errors
        if errors:
            return "errors", edit_form(tire_set_id, typed, typed_stay, version, errors=errors)
        store.update_tire_set(conn, tire_set, values, stay, by=staff.account_id)
    return RedirectResponse(set_url(tire_set_id), status_code=303)


# --- check out ----------------------------------------------------------------------------------


def back_to(form: dict[str, str], tire_set_id: int) -> str:
    """The page a button was pressed on (its hidden `back` field), if it is inside Rollcall;
    otherwise the set's page."""
    back = form.get("back", "")
    return back if back and safe_return(back) == back else set_url(tire_set_id)


def already(
    conn, tire_set: store.LockedTireSet, action: str, done: str, shop_timezone, never=None
) -> dict:
    """The "Already <done> by <name> at <time>." message: who did it last, from history.
    `never`: what to say when it was never done through Rollcall."""
    last = store.last_change(conn, tire_set.customer_id, action, tire_set.id)
    if last is None:
        return {"text": never or f"This set is already {done}.", "kind": "error"}
    when = format_shop_time(last.at, shop_timezone)
    return {"text": f"Already {done} by {last.by} at {when}.", "kind": "error"}


@router.post("/sets/{tire_set_id:int}/check-out")
async def check_out(request: Request, tire_set_id: int):
    form = await read_form(request)
    return await run_in_threadpool(_check_out, request, tire_set_id, back_to(form, tire_set_id))


def _check_out(request: Request, tire_set_id: int, back: str) -> RedirectResponse:
    """Check the set out today, back to the page it was pressed on; or, when it is not in the
    shop (someone was quicker), to the set as it now is with who did it."""
    staff = request.state.staff
    settings = request.app.state.settings
    with transaction(request.app.state.pool) as conn:
        customer_id = store.customer_of_set(conn, tire_set_id)
        if customer_id is None:
            raise HTTPException(404)
        store.lock_customer(conn, customer_id)
        tire_set = store.lock_tire_set(conn, tire_set_id)
        if tire_set.open_stay is None:
            refusal = already(conn, tire_set, "checked_out", "checked out", settings.shop_timezone)
            account_store.set_flash(conn, staff.session_token, [refusal])
            return RedirectResponse(set_url(tire_set_id), status_code=303)
        today = store.shop_today(conn, settings.shop_timezone.key)
        store.check_out(conn, tire_set, today, by=staff.account_id)
        title = pages.set_title(*tire_set.name_parts)
        account_store.set_flash(
            conn, staff.session_token, [{"text": f"Checked out {title}.", "kind": "success"}]
        )
    return RedirectResponse(back, status_code=303)


# --- check in -----------------------------------------------------------------------------------


def locked_for_check_in(conn, tire_set_id: int, shop_timezone):
    """The customer and set, locked in that order, and why they can't be checked in, if so."""
    customer_id = store.customer_of_set(conn, tire_set_id)
    if customer_id is None:
        raise HTTPException(404)
    customer = store.lock_customer(conn, customer_id)
    tire_set = store.lock_tire_set(conn, tire_set_id)
    refusal = None
    if tire_set.archived:
        refusal = SET_ARCHIVED
    elif customer.archived:
        refusal = archived_message(customer.name)
    elif tire_set.open_stay is not None:
        refusal = already(conn, tire_set, "checked_in", "checked in", shop_timezone)
    return tire_set, refusal


def refused(conn, token: str, tire_set_id: int, refusal: dict) -> RedirectResponse:
    account_store.set_flash(conn, token, [refusal])
    return RedirectResponse(set_url(tire_set_id), status_code=303)


async def _check_in_page(request: Request, tire_set_id: int, step: CheckInForm, messages=()):
    """The set page with the Check in step open in place of its buttons."""
    page = await _page_without_buttons(request, tire_set_id, None, messages)
    return replace(page, check_in=step)


def check_in_step(tire_set_id: int, values: CheckInInput, errors=None) -> CheckInForm:
    url = set_url(tire_set_id)
    return CheckInForm(f"{url}/check-in", url, values, errors or {})


@router.get("/sets/{tire_set_id:int}/check-in")
async def check_in_form(request: Request, tire_set_id: int):
    result = await run_in_threadpool(_open_check_in, request, tire_set_id)
    if isinstance(result, Response):
        return result
    step = check_in_step(tire_set_id, CheckInInput(result.isoformat()))
    return render(request, TEMPLATE, {"page": await _check_in_page(request, tire_set_id, step)})


def _open_check_in(request: Request, tire_set_id: int):
    """The shop's today, or the answer when the set can't be checked in."""
    settings = request.app.state.settings
    with transaction(request.app.state.pool) as conn:
        _, refusal = locked_for_check_in(conn, tire_set_id, settings.shop_timezone)
        if refusal:
            return refused(conn, request.state.staff.session_token, tire_set_id, refusal)
        return store.shop_today(conn, settings.shop_timezone.key)


@router.post("/sets/{tire_set_id:int}/check-in")
async def check_in(request: Request, tire_set_id: int):
    typed = typed_check_in(await read_form(request))
    try:
        result = await run_in_threadpool(_check_in, request, tire_set_id, typed)
    except UniqueViolation:
        # The set gained an open stay past the lock: the database's own guard (design.md
        # decision 5). Answer as for any check-in that came second.
        result = await run_in_threadpool(after_second_open_stay, request, tire_set_id)
    if isinstance(result, Response):
        return result
    summary = Message(values_need_fixing(len(result), "the set can be checked in"), "error")
    step = check_in_step(tire_set_id, typed, result)
    page = await _check_in_page(request, tire_set_id, step, (summary,))
    return render(request, TEMPLATE, {"page": page}, 422)


def _check_in(request: Request, tire_set_id: int, typed: CheckInInput):
    """Start a new stay; or return the mistakes; or the answer when it can't be checked in."""
    staff = request.state.staff
    settings = request.app.state.settings
    with transaction(request.app.state.pool) as conn:
        tire_set, refusal = locked_for_check_in(conn, tire_set_id, settings.shop_timezone)
        if refusal:
            return refused(conn, staff.session_token, tire_set_id, refusal)
        today = store.shop_today(conn, settings.shop_timezone.key)
        stay, errors = rules.check_stay(typed, today, earliest=tire_set.last_checked_out_on)
        if errors:
            return errors
        store.check_in(conn, tire_set, stay, by=staff.account_id)
        account_store.set_flash(conn, staff.session_token, [checked_in_message(stay)])
    return RedirectResponse(set_url(tire_set_id), status_code=303)


def after_second_open_stay(request: Request, tire_set_id: int) -> RedirectResponse:
    settings = request.app.state.settings
    with transaction(request.app.state.pool) as conn:
        tire_set = store.lock_tire_set(conn, tire_set_id)
        refusal = already(conn, tire_set, "checked_in", "checked in", settings.shop_timezone)
        return refused(conn, request.state.staff.session_token, tire_set_id, refusal)


# --- archive and restore ------------------------------------------------------------------------


@router.post("/sets/{tire_set_id:int}/archive")
async def archive_set(request: Request, tire_set_id: int):
    await read_form(request)  # an empty form; refuses an oversized body
    return await run_in_threadpool(_archive_or_restore, request, tire_set_id, True)


@router.post("/sets/{tire_set_id:int}/restore")
async def restore_set(request: Request, tire_set_id: int):
    await read_form(request)
    return await run_in_threadpool(_archive_or_restore, request, tire_set_id, False)


def _archive_or_restore(request: Request, tire_set_id: int, archive: bool) -> RedirectResponse:
    """Archive (only while out) or restore (only while the customer isn't archived) the set, or
    leave a message saying why not. Back to the set either way."""
    staff = request.state.staff
    shop_timezone = request.app.state.settings.shop_timezone
    with transaction(request.app.state.pool) as conn:
        customer_id = store.customer_of_set(conn, tire_set_id)
        if customer_id is None:
            raise HTTPException(404)
        customer = store.lock_customer(conn, customer_id)
        tire_set = store.lock_tire_set(conn, tire_set_id)
        refusal = None
        if tire_set.archived == archive:
            if archive:
                refusal = already(conn, tire_set, "set_archived", "archived", shop_timezone)
            else:
                never = "This set is not archived."
                refusal = already(conn, tire_set, "set_restored", "restored", shop_timezone, never)
        elif customer.archived:
            refusal = archived_message(customer.name)
        elif archive and tire_set.open_stay is not None:
            refusal = {"text": "Check the set out before archiving it.", "kind": "error"}
        if refusal:
            return refused(conn, staff.session_token, tire_set_id, refusal)
        store.set_tire_set_archived(conn, tire_set, archive, by=staff.account_id)
    return RedirectResponse(set_url(tire_set_id), status_code=303)
