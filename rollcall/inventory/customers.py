"""Customer routes: the new customer form (with the "Already a customer?" step) and, in later
tasks, the customer view, editing, archiving and restoring (design.md decisions 8 and 10).
"""

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import store as account_store
from rollcall.db import transaction
from rollcall.inventory import rules, store
from rollcall.views.customer import CustomerForm, CustomerInput, CustomerPage, PossibleDuplicate
from rollcall.views.shared import Message
from rollcall.web import read_form, render, values_need_fixing

CUSTOMERS_URL = "/customers"
NEW_CUSTOMER_URL = f"{CUSTOMERS_URL}/new"
SEARCH_URL = "/search"
TEMPLATE = "pages/customer.html"
FORM_BYTES = 8192
FORM_FIELDS = 30  # names, email, notes, version and the duplicates flag, plus the phones
MAX_PHONES = 20
SAVED = "Customer added. Add their first tire set."

router = APIRouter(prefix=CUSTOMERS_URL)


def customer_url(customer_id: int) -> str:
    return f"{CUSTOMERS_URL}/{customer_id}"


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
