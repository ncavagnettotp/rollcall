"""Customer routes: the new customer form (with the "Already a customer?" step), the customer
view, editing, archiving and restoring (design.md decisions 5, 8 and 10).
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import store as account_store
from rollcall.db import transaction
from rollcall.inventory import pages, rules, store
from rollcall.inventory.pages import customer_url
from rollcall.views.customer import (
    CustomerDetails,
    CustomerForm,
    CustomerInput,
    CustomerPage,
    PossibleDuplicate,
)
from rollcall.views.shared import Action, Conflict, Message
from rollcall.views.tire_set import Status
from rollcall.web import format_shop_time, read_form, render, values_need_fixing

CUSTOMERS_URL = "/customers"
NEW_CUSTOMER_URL = f"{CUSTOMERS_URL}/new"
SEARCH_URL = "/search"
TEMPLATE = "pages/customer.html"
FORM_BYTES = 8192
FORM_FIELDS = 30  # names, email, notes, version and the duplicates flag, plus the phones
MAX_PHONES = 20
SAVED = "Customer added. Add their first tire set."

router = APIRouter(prefix=CUSTOMERS_URL)


def form_page(form: CustomerForm, title: str, messages: tuple[Message, ...] = ()) -> CustomerPage:
    """The customer page showing only its form."""
    return CustomerPage(
        title=title,
        archived_on=None,
        details=None,
        in_shop=(),
        out=(),
        archived_sets=(),
        history=(),
        actions=(),
        add_set_url=None,
        messages=messages,
        form=form,
    )


def typed_customer(form: dict[str, str]) -> CustomerInput:
    """The customer form's values as typed. Phones are phones-0, phones-1… in row order."""
    rows = sorted(
        int(name.removeprefix("phones-"))
        for name in form
        if name.startswith("phones-") and name.removeprefix("phones-").isdigit()
    )
    return CustomerInput(
        first_name=form.get("first_name", ""),
        last_name=form.get("last_name", ""),
        phones=tuple(form[f"phones-{row}"] for row in rows[:MAX_PHONES]),
        email=form.get("email", ""),
        notes=form.get("notes", ""),
    )


def new_form(values: CustomerInput | None = None, **changes) -> CustomerForm:
    form = {
        "heading": "New customer",
        "action_url": CUSTOMERS_URL,
        "cancel_url": SEARCH_URL,
        "submit_label": "Save customer",
        "values": values or CustomerInput(),
    }
    return CustomerForm(**(form | changes))


@router.get("/new")
def new_customer(request: Request):
    return render(request, TEMPLATE, {"page": form_page(new_form(), "New customer")})


@router.post("")
async def create_customer(request: Request):
    form = await read_form(request, max_bytes=FORM_BYTES, max_fields=FORM_FIELDS)
    typed = typed_customer(form)
    values, errors = rules.check_customer(typed)
    if errors:
        summary = Message(values_need_fixing(len(errors), "the customer can be saved"), "error")
        page = form_page(new_form(typed, errors=errors), "New customer", (summary,))
        return render(request, TEMPLATE, {"page": page}, 422)

    staff = request.state.staff
    seen_duplicates = form.get("duplicates_seen") == "1"
    saved, duplicates = await run_in_threadpool(
        _save_new, request.app.state.pool, values, staff, seen_duplicates
    )
    if saved is None:
        shown = tuple(
            PossibleDuplicate(found.name, found.phones, customer_url(found.id))
            for found in duplicates
        )
        page_form = new_form(
            typed,
            submit_label="Save as a new customer",
            duplicates=shown,
            hidden=(("duplicates_seen", "1"),),
        )
        return render(request, TEMPLATE, {"page": form_page(page_form, "New customer")})
    return RedirectResponse(customer_url(saved), status_code=303)


def _save_new(pool, values: rules.CustomerValues, staff, seen_duplicates: bool):
    """Save the customer, unless customers with that name or phone exist and the person hasn't
    seen them yet: then save nothing and return them."""
    with transaction(pool) as conn:
        if not seen_duplicates:
            duplicates = store.find_duplicates(conn, values)
            if duplicates:
                return None, duplicates
        customer_id = store.insert_customer(conn, values, by=staff.account_id)
        account_store.set_flash(conn, staff.session_token, [{"text": SAVED, "kind": "success"}])
        return customer_id, []


# --- the customer view --------------------------------------------------------------------------


@router.get("/{customer_id:int}")
async def customer_view(request: Request, customer_id: int):
    staff = request.state.staff
    shop_timezone = request.app.state.settings.shop_timezone.key
    found = await run_in_threadpool(
        _read_view, request.app.state.pool, customer_id, shop_timezone, staff.session_token
    )
    if found is None:
        raise HTTPException(404)
    customer, sets, history, waiting = found
    page = view_page(customer, sets, history, tuple(Message(m["text"], m["kind"]) for m in waiting))
    return render(request, TEMPLATE, {"page": page})


def _read_view(pool, customer_id: int, shop_timezone: str, token: str):
    with pool.connection() as conn:
        customer = store.read_customer(conn, customer_id, shop_timezone)
        if customer is None:
            return None
        return (
            customer,
            store.customer_sets(conn, customer_id, shop_timezone),
            store.customer_history(conn, customer_id),
            account_store.take_flash(conn, token),
        )


def view_page(
    customer: store.CustomerRow,
    sets: list[store.SetRow],
    history: list[store.HistoryRow],
    messages: tuple[Message, ...],
) -> CustomerPage:
    """In the shop longest in first; out most recently out first; archived most recently
    archived first. Archived customers can only be restored."""
    url = customer_url(customer.id)
    archived = customer.archived_on is not None
    summaries = [
        (row, pages.set_summary(row, customer_archived=archived, back=url)) for row in sets
    ]

    def group(status: Status, newest_first: bool):
        rows = [(row, summary) for row, summary in summaries if summary.status is status]
        rows.sort(key=lambda pair: (pair[1].since, pair[0].id), reverse=newest_first)
        return tuple(summary for _, summary in rows)

    in_shop = group(Status.IN_SHOP, newest_first=False)
    add_set_url = None if archived else f"{url}/sets/new"
    if archived:
        actions = (Action("Restore", f"{url}/restore", post=True, kind="secondary"),)
    else:
        actions = (
            Action("Add tire set", add_set_url),
            Action("Edit", f"{url}/edit", kind="secondary"),
        )
        if not in_shop:
            actions += (Action("Archive", f"{url}/archive", post=True, kind="quiet"),)
    return CustomerPage(
        title=customer.name,
        archived_on=customer.archived_on,
        details=CustomerDetails(customer.phones, customer.email, customer.notes),
        in_shop=in_shop,
        out=group(Status.OUT, newest_first=True),
        archived_sets=group(Status.ARCHIVED, newest_first=True),
        history=tuple(pages.change(row) for row in history),
        actions=actions,
        add_set_url=add_set_url,
        messages=messages,
    )


# --- editing ------------------------------------------------------------------------------------


def archived_message(name: str) -> dict:
    return {"text": f"{name} is archived. Restore the customer first.", "kind": "error"}


def edit_form(customer_id: int, values: CustomerInput, version: int, **changes) -> CustomerForm:
    url = customer_url(customer_id)
    form = {
        "heading": "Edit customer",
        "action_url": url,
        "cancel_url": url,
        "submit_label": "Save",
        "values": values,
        "version": version,
    }
    return CustomerForm(**(form | changes))


def as_typed(values: rules.CustomerValues) -> CustomerInput:
    return CustomerInput(
        values.first_name, values.last_name, values.phones, values.email or "", values.notes or ""
    )


def posted_version(form: dict[str, str]) -> int:
    """The version the form was opened with. Missing or not a number: not Rollcall's form."""
    try:
        return int(form.get("version", ""))
    except ValueError:
        raise HTTPException(400) from None


@router.get("/{customer_id:int}/edit")
async def edit_customer(request: Request, customer_id: int):
    staff = request.state.staff
    customer = await run_in_threadpool(
        _lock_or_refuse, request.app.state.pool, customer_id, staff.session_token
    )
    if isinstance(customer, Response):
        return customer
    form = edit_form(customer.id, as_typed(customer.values), customer.version)
    return render(request, TEMPLATE, {"page": form_page(form, customer.name)})


def _lock_or_refuse(pool, customer_id: int, token: str):
    """The customer as it is now, or the answer when it can't be edited: 404, or back to the
    view with the archived message."""
    with transaction(pool) as conn:
        customer = store.lock_customer(conn, customer_id)
        if customer is None:
            raise HTTPException(404)
        if customer.archived:
            account_store.set_flash(conn, token, [archived_message(customer.name)])
            return RedirectResponse(customer_url(customer.id), status_code=303)
        return customer


@router.post("/{customer_id:int}")
async def save_customer(request: Request, customer_id: int):
    form = await read_form(request, max_bytes=FORM_BYTES, max_fields=FORM_FIELDS)
    version = posted_version(form)
    typed = typed_customer(form)
    values, errors = rules.check_customer(typed)
    staff = request.state.staff
    if errors:
        name = await run_in_threadpool(_name_of, request.app.state.pool, customer_id)
        summary = Message(values_need_fixing(len(errors), "the customer can be saved"), "error")
        page_form = edit_form(customer_id, typed, version, errors=errors)
        return render(request, TEMPLATE, {"page": form_page(page_form, name, (summary,))}, 422)

    newer = await run_in_threadpool(
        _save_edit, request.app.state.pool, customer_id, values, version, staff
    )
    if isinstance(newer, Response):
        return newer
    conflict = Conflict(newer.changed_by, newer.changed_at, f"{customer_url(customer_id)}/edit")
    page_form = edit_form(customer_id, typed, newer.version, conflict=conflict)
    return render(request, TEMPLATE, {"page": form_page(page_form, newer.name)}, 409)


def _name_of(pool, customer_id: int) -> str:
    with pool.connection() as conn:
        customer = store.read_customer(conn, customer_id, "UTC")
    if customer is None:
        raise HTTPException(404)
    return customer.name


def _save_edit(pool, customer_id: int, values: rules.CustomerValues, version: int, staff):
    """Save, or return the customer as someone else saved it since the form was opened."""
    with transaction(pool) as conn:
        customer = store.lock_customer(conn, customer_id)
        if customer is None:
            raise HTTPException(404)
        if customer.archived:
            account_store.set_flash(conn, staff.session_token, [archived_message(customer.name)])
        elif customer.version != version:
            return customer
        else:
            store.update_customer(conn, customer, values, by=staff.account_id)
    return RedirectResponse(customer_url(customer_id), status_code=303)


# --- archiving and restoring --------------------------------------------------------------------


def error(text: str) -> dict:
    return {"text": text, "kind": "error"}


@router.post("/{customer_id:int}/archive")
async def archive_customer(request: Request, customer_id: int):
    return await _archive_or_restore(request, customer_id, archive=True)


@router.post("/{customer_id:int}/restore")
async def restore_customer(request: Request, customer_id: int):
    return await _archive_or_restore(request, customer_id, archive=False)


async def _archive_or_restore(request: Request, customer_id: int, *, archive: bool):
    await read_form(request)  # an empty form; refuses an oversized body
    settings = request.app.state.settings
    await run_in_threadpool(
        _change_archived,
        request.app.state.pool,
        customer_id,
        archive,
        request.state.staff,
        settings.shop_timezone,
    )
    return RedirectResponse(customer_url(customer_id), status_code=303)


def _change_archived(pool, customer_id: int, archive: bool, staff, shop_timezone) -> None:
    """Archive (only with no set in the shop) or restore the customer, or leave a message saying
    why not: already done (by whom and when), or a set still in the shop."""
    with transaction(pool) as conn:
        customer = store.lock_customer(conn, customer_id)
        if customer is None:
            raise HTTPException(404)
        refusal = None
        if customer.archived == archive:
            action = "customer_archived" if archive else "customer_restored"
            last = store.last_change(conn, customer.id, action)
            if last is None:  # never done through Rollcall
                refusal = f"{customer.name} is {'already' if archive else 'not'} archived."
            else:
                done = "archived" if archive else "restored"
                when = format_shop_time(last.at, shop_timezone)
                refusal = f"Already {done} by {last.by} at {when}."
        elif archive and store.lock_sets_in_shop(conn, customer.id):
            refusal = f"Check out every tire set before archiving {customer.name}."
        if refusal:
            account_store.set_flash(conn, staff.session_token, [error(refusal)])
        else:
            store.set_customer_archived(conn, customer, archive, by=staff.account_id)
