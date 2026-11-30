"""Tire set routes: adding a set (checked in as it is saved), the set page and, in later tasks,
editing, checking in and out, archiving and restoring (design.md decisions 5, 8, 9 and 10).
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import store as account_store
from rollcall.db import transaction
from rollcall.inventory import pages, rules, store
from rollcall.inventory.customers import archived_message
from rollcall.inventory.pages import customer_url, set_url
from rollcall.views.shared import Action, Message
from rollcall.views.tire_set import (
    Accessories,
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
from rollcall.web import read_form, render, values_need_fixing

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


def _read_page(pool, tire_set_id: int, shop_timezone: str, token: str):
    with pool.connection() as conn:
        tire_set = store.read_tire_set(conn, tire_set_id, shop_timezone)
        if tire_set is None:
            return None
        customer = store.read_customer(conn, tire_set.summary.customer_id, shop_timezone)
        stays = store.stays(conn, tire_set_id)
        return tire_set, customer, stays, account_store.take_flash(conn, token)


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
    return Stay(row.checked_in_on, row.ro_number, row.location, row.checked_out_on, None)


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
