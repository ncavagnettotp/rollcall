"""Invoice routes (add-pdf-prefill design.md decisions 3, 4 and 8): uploading a PDF, and the tire
set form filled from it.

An upload is checked before anything is kept: its size (by its header, then by counting what
arrives), then the multipart form, then the file itself (pypdf, in a worker thread). Only then
are the file and its row written. A refusal shows the Home page's card again with what to do.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from psycopg.errors import UniqueViolation
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from rollcall.accounts import store as account_store
from rollcall.db import transaction
from rollcall.inventory import rules, store
from rollcall.inventory.customers import archived_message, posted_version
from rollcall.inventory.pages import customer_url, set_title, set_url
from rollcall.inventory.tire_sets import (
    after_second_open_stay,
    as_typed,
    checked_in_message,
    form_page,
    locked_for_check_in,
    refused,
    typed_check_in,
    typed_set,
)
from rollcall.invoices import reading
from rollcall.invoices.files import invoice_path, store_pdf
from rollcall.invoices.reading import ReadInvoice, UnreadablePdf
from rollcall.invoices.store import (
    CheckedOutSet,
    Suggestion,
    checked_out_sets,
    invoice_file,
    invoice_uses,
    last_use,
    lock_invoice,
    read_invoice,
    save_invoice,
    suggest_customers,
)
from rollcall.views.customer import CustomerInput as NewCustomer
from rollcall.views.shared import Conflict, Link, Message
from rollcall.views.start import StartPage
from rollcall.views.tire_set import (
    AlreadyUsed,
    CheckInInput,
    CustomerInput,
    CustomerMatch,
    Invoice,
    ReturningSet,
    TireSetForm,
    TireSetInput,
    TireSetPage,
)
from rollcall.web import read_form, render, values_need_fixing

router = APIRouter()

UPLOAD_URL = "/invoices"
MAX_FILE = 10 * 1024 * 1024  # the spec's "10 MB"
MAX_BODY = MAX_FILE + 64 * 1024  # the file plus the form around it
TOO_LARGE = "This PDF is larger than 10 MB. Export the invoice on its own and try again."
NO_FILE = "Choose a PDF first."
# Asks staff to fill something in themselves, so shown as an error; the rest is shown as read.
NEEDS_STAFF = (reading.NO_TEXT, reading.NO_DATE, reading.NO_STORAGE)


class TooLarge(Exception):
    pass


def home_with_error(request: Request, error: str, status_code: int):
    page = StartPage(now=datetime.now(UTC), upload_url=UPLOAD_URL, upload_error=error)
    return render(request, "start.html", {"page": page}, status_code)


async def capped_stream(request: Request):
    """The body as it arrives, stopping with TooLarge once it passes MAX_BODY, whatever its
    content-length header said."""
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_BODY:
            raise TooLarge
        yield chunk


async def uploaded_file(request: Request) -> tuple[str, bytes] | None:
    """The `invoice` file's name and bytes, or None when no file was sent. Raises TooLarge."""
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_BODY:
        raise TooLarge
    if not request.headers.get("content-type", "").startswith("multipart/form-data"):
        return None
    parser = MultiPartParser(request.headers, capped_stream(request), max_files=1, max_fields=5)
    try:
        form = await parser.parse()
    except MultiPartException:
        raise HTTPException(400) from None
    try:
        upload = form.get("invoice")
        if not isinstance(upload, UploadFile):
            return None
        pdf = await upload.read(MAX_FILE + 1)
        if len(pdf) > MAX_FILE:
            raise TooLarge
        return (upload.filename or "", pdf) if pdf else None
    finally:
        await form.close()


@router.post(UPLOAD_URL)
async def upload_invoice(request: Request):
    try:
        found = await uploaded_file(request)
    except TooLarge:
        return home_with_error(request, TOO_LARGE, 413)
    if found is None:
        return home_with_error(request, NO_FILE, 422)
    filename, pdf = found
    try:
        extracted = await run_in_threadpool(reading.extract_text, pdf)
    except UnreadablePdf as refusal:
        return home_with_error(request, str(refusal), 422)
    read = reading.read_text(extracted.text)
    invoice_id = await run_in_threadpool(_keep, request, filename, pdf, extracted.pages, read)
    return RedirectResponse(f"/invoices/{invoice_id}/new-set", status_code=303)


def _keep(request: Request, filename: str, pdf: bytes, pages: int, read: ReadInvoice) -> int:
    """The file first, then its row, so a row never points at a missing file."""
    sha256 = store_pdf(request.app.state.settings.data_dir, pdf)
    with transaction(request.app.state.pool) as conn:
        return save_invoice(
            conn,
            sha256=sha256,
            filename=filename,
            size_bytes=len(pdf),
            pages=pages,
            read=read,
            reader=reading.READER_VERSION,
            by=request.state.staff.account_id,
        )


@router.get("/invoices/{invoice_id:int}.pdf")
async def invoice_pdf(request: Request, invoice_id: int):
    """The stored file exactly as uploaded, shown in the browser under its cleaned name. web.py
    lets a PDF be shown inside Rollcall's own pages (the invoice beside the form)."""
    found = await run_in_threadpool(_file, request, invoice_id)
    if found is None:
        raise HTTPException(404)
    path, filename = found
    headers = {"content-disposition": inline_disposition(filename)}
    return FileResponse(path, media_type="application/pdf", headers=headers)


def inline_disposition(filename: str) -> str:
    """Show the file in the browser under its name. A plain ASCII name without quotes or
    backslashes is sent as it is; any other is percent-encoded as filename* (RFC 6266), so
    nothing in it can end the header's value. (Starlette's own escapes a quote twice.)"""
    if filename.isascii() and filename.isprintable() and not any(c in filename for c in '"\\'):
        return f'inline; filename="{filename}"'
    return f"inline; filename*=utf-8''{quote(filename, safe='')}"


def _file(request: Request, invoice_id: int):
    with request.app.state.pool.connection() as conn:
        found = invoice_file(conn, invoice_id)
    if found is None:
        return None
    sha256, filename = found
    path = invoice_path(request.app.state.settings.data_dir, sha256)
    return (path, filename) if path.is_file() else None  # gone from the volume: not found


# --- the form filled from an invoice -------------------------------------------------------------


def invoice_url(invoice_id: int) -> str:
    return f"/invoices/{invoice_id}"


def read_messages(read: ReadInvoice) -> tuple[Message, ...]:
    """What staff should know about the reading: that it was read, unless nothing could be, and
    what they must fill in themselves."""
    messages = []
    if reading.NO_TEXT not in read.messages:
        source = f"invoice {read.invoice_number}" if read.invoice_number else "the invoice"
        messages.append(Message(f"Read from {source}. Check every value before saving."))
    kinds = {text: "error" if text in NEEDS_STAFF else "success" for text in read.messages}
    return (*messages, *(Message(text, kinds[text]) for text in read.messages))


def customer_matches(
    invoice_id: int, suggestions: list[Suggestion], sets: dict[int, list[CheckedOutSet]]
) -> tuple[CustomerMatch, ...]:
    """The Customer card's suggestions, each with the checked-out sets the invoice could check
    in instead (none for an archived customer, who can't be chosen)."""
    url = invoice_url(invoice_id)
    return tuple(
        CustomerMatch(
            id=str(found.id),
            name=found.name,
            phones=found.phones,
            url=customer_url(found.id),
            archived=found.archived,
            sets=tuple(
                ReturningSet(s.name, f"{url}/sets/{s.id}/check-in", s.matches_invoice)
                for s in sets.get(found.id, ())
            ),
        )
        for found in suggestions
    )


def chosen_in_advance(suggestions: list[Suggestion]) -> str:
    """The first exact suggestion that can be chosen; nothing when there are only similar names
    (staff must choose); New customer when nobody was suggested."""
    if not suggestions:
        return "new"
    return next((str(s.id) for s in suggestions if s.exact and not s.archived), "")


@dataclass(frozen=True)
class Opened:
    """An invoice as its form needs it: its file name, what was read, the customers it suggests
    and their checked-out sets, and how many stays it is attached to now."""

    filename: str
    read: ReadInvoice
    suggestions: list[Suggestion]
    sets: dict[int, list[CheckedOutSet]]
    uses: int


def new_set_form(
    invoice_id: int,
    opened: Opened,
    *,
    values: TireSetInput,
    check_in: CheckInInput,
    new_customer: CustomerInput,
    choice: str,
    seen_uses: int,
    **changes,
) -> TireSetForm:
    url = invoice_url(invoice_id)
    return TireSetForm(
        heading="New tire set from an invoice",
        action_url=f"{url}/new-set",
        cancel_url="/",
        submit_label="Save and check in",
        values=values,
        check_in=check_in,
        invoice=Invoice(opened.filename, f"{url}.pdf", opened.read.invoice_number),
        new_customer=new_customer,
        customer_matches=customer_matches(invoice_id, opened.suggestions, opened.sets),
        customer_choice=choice,
        hidden=(("seen_uses", str(seen_uses)),),
        **changes,
    )


def new_set_page(form: TireSetForm, messages: tuple[Message, ...]) -> TireSetPage:
    return TireSetPage(
        title=form.heading,
        customer=None,  # not known until staff choose one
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


@router.get("/invoices/{invoice_id:int}/new-set")
async def new_set_from_invoice(request: Request, invoice_id: int):
    opened = await run_in_threadpool(_open, request, invoice_id)
    read = opened.read
    form = new_set_form(
        invoice_id,
        opened,
        values=read.tire_set,
        check_in=read.check_in,
        new_customer=read.customer,
        choice=chosen_in_advance(opened.suggestions),
        seen_uses=opened.uses,  # a save from it after this asks first (decision 8)
    )
    return render(request, "pages/tire_set.html", {"page": new_set_page(form, read_messages(read))})


def _open(request: Request, invoice_id: int) -> Opened:
    with request.app.state.pool.connection() as conn:
        found = read_invoice(conn, invoice_id)
        if found is None:
            raise HTTPException(404)
        filename, read = found
        suggestions = suggest_customers(conn, read)
        can_choose = [s.id for s in suggestions if not s.archived]
        sets = checked_out_sets(conn, can_choose, read)
        return Opened(filename, read, suggestions, sets, invoice_uses(conn, invoice_id))


# --- saving a new set from it -------------------------------------------------------------------

CHOOSE = "Choose the customer: one of these, or New customer from the invoice."
FORM_BYTES = 16384  # as the New tire set form, plus the customer's four fields
FORM_FIELDS = 50


@dataclass(frozen=True)
class Typed:
    """The posted form, as typed."""

    values: TireSetInput
    check_in: CheckInInput
    customer: CustomerInput  # the New customer fields
    choice: str  # a customer id, "new", or "" (none chosen)
    seen_uses: int  # stays with this invoice when the form was opened
    confirm: bool  # "Save anyway"


def typed_form(form: dict[str, str]) -> Typed:
    seen = form.get("seen_uses", "")
    return Typed(
        values=typed_set(form),
        check_in=typed_check_in(form),
        customer=CustomerInput(
            form.get("first_name", ""),
            form.get("last_name", ""),
            form.get("phone", ""),
            form.get("email", ""),
        ),
        choice=form.get("customer", ""),
        seen_uses=int(seen) if seen.isdigit() and len(seen) < 10 else 0,
        confirm=form.get("confirm") == "1",
    )


@router.post("/invoices/{invoice_id:int}/new-set")
async def save_new_set_from_invoice(request: Request, invoice_id: int):
    """Add the set (and the new customer, if chosen), checked in with the invoice attached; or
    show the form again, beside the invoice, saying why not."""
    typed = typed_form(await read_form(request, max_bytes=FORM_BYTES, max_fields=FORM_FIELDS))
    result = await run_in_threadpool(_save_new_set, request, invoice_id, typed)
    if isinstance(result, Response):
        return result
    seen_uses, status, messages, changes = result
    opened = await run_in_threadpool(_open, request, invoice_id)
    form = new_set_form(
        invoice_id,
        opened,
        values=typed.values,
        check_in=typed.check_in,
        new_customer=typed.customer,
        choice=typed.choice,
        seen_uses=seen_uses,
        **changes,
    )
    return render(request, "pages/tire_set.html", {"page": new_set_page(form, messages)}, status)


def _checked(typed: Typed, today):
    """The set, its stay and the new customer (when chosen) as they will be saved, and every
    mistake by field name. The new customer's one phone field is `phone`."""
    values, errors = rules.check_tire_set(typed.values)
    stay, stay_errors = rules.check_stay(typed.check_in, today)
    errors |= stay_errors
    customer = None
    if typed.choice == "new":
        c = typed.customer
        customer, customer_errors = rules.check_customer(
            NewCustomer(c.first_name, c.last_name, (c.phone,), c.email, "")
        )
        for name, message in customer_errors.items():
            errors["phone" if name.startswith("phones-") else name] = message
    elif not (typed.choice.isdigit() and len(typed.choice) < 19):
        errors["customer"] = CHOOSE
    return values, stay, customer, errors


def _save_new_set(request: Request, invoice_id: int, typed: Typed):
    """Save and return the redirect to the new set; or return what the form must say instead:
    (seen_uses, status, messages, form changes)."""
    staff = request.state.staff
    settings = request.app.state.settings
    with transaction(request.app.state.pool) as conn:
        today = store.shop_today(conn, settings.shop_timezone.key)
        values, stay, new_customer, errors = _checked(typed, today)
        customer_id = None
        if not errors and new_customer is None:
            customer = store.lock_customer(conn, int(typed.choice))
            if customer is None:
                errors["customer"] = CHOOSE
            elif customer.archived:
                text = archived_message(customer.name)["text"]
                return typed.seen_uses, 409, (Message(text, "error"),), {}
            else:
                customer_id = customer.id
        if errors:
            summary = Message(values_need_fixing(len(errors), "the set can be saved"), "error")
            return typed.seen_uses, 422, (summary,), {"errors": errors}
        uses = lock_invoice(conn, invoice_id)  # after the customer: the lock order
        if uses is None:
            raise HTTPException(404)
        if uses > typed.seen_uses and not typed.confirm:
            last = last_use(conn, invoice_id)
            used = AlreadyUsed(last.by, last.at, Link(last.set_name, set_url(last.tire_set_id)))
            return uses, 409, (), {"already_used": used}
        if new_customer is not None:
            customer_id = store.insert_customer(conn, new_customer, by=staff.account_id)
        tire_set_id = store.insert_tire_set(
            conn, customer_id, values, stay, by=staff.account_id, invoice_id=invoice_id
        )
        account_store.set_flash(conn, staff.session_token, [checked_in_message(stay)])
    return RedirectResponse(set_url(tire_set_id), status_code=303)


# --- checking a returning set in from it --------------------------------------------------------

# What the message calls each field, in the form's order (store.SET_FIELDS).
FIELD_NAMES = {
    "front_size": "the front size",
    "rear_size": "the rear size",
    "brand_model": "the brand and model",
    "on_wheels": "how it is stored",
    "wheel_description": "the wheel description",
    "season": "the season",
    "lug_nuts": "the lug nuts",
    "center_caps": "the center caps",
    "centering_rings": "the centering rings",
    "tpms_sensors": "the TPMS sensors",
    "vehicle": "the vehicle",
    "vin": "the VIN",
    "plate": "the plate",
    "notes": "the notes",
}
ACCESSORIES = ("lug_nuts", "center_caps", "centering_rings", "tpms_sensors")


def _said(field: str, value: str) -> bool:
    """Whether the invoice gives this field: an accessory only as yes or no, how it is stored
    only when it says so, anything else when it isn't blank."""
    if field in ACCESSORIES:
        return value in ("yes", "no")
    if field == "on_wheels":
        return value in ("wheels", "tires")
    return bool(value.strip())


def _same(field: str, stored: str, read: str) -> bool:
    if field in ("front_size", "rear_size"):
        return (rules.parse_size(read) or read) == (rules.parse_size(stored) or stored)
    return " ".join(read.split()).casefold() == " ".join(stored.split()).casefold()


def overlay(stored: TireSetInput, read: TireSetInput) -> tuple[TireSetInput, list[str]]:
    """The stored set with every value the invoice gives in place of its own (a blank never
    wipes one), and the fields that changed."""
    changed = {
        field: getattr(read, field)
        for field in FIELD_NAMES
        if _said(field, getattr(read, field))
        and not _same(field, getattr(stored, field), getattr(read, field))
    }
    return replace(stored, **changed), list(changed)


def changed_message(fields: list[str]) -> Message:
    """ "The invoice changed the plate and the vehicle.", or that nothing differs."""
    if not fields:
        return Message("Nothing on the set differs from the invoice.")
    names = [FIELD_NAMES[field] for field in fields]
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return Message(f"The invoice changed {listed}.")


def check_in_url(invoice_id: int, tire_set_id: int) -> str:
    return f"{invoice_url(invoice_id)}/sets/{tire_set_id}/check-in"


def check_in_form(
    invoice_id: int,
    tire_set: store.LockedTireSet,
    filename: str,
    read: ReadInvoice,
    *,
    values: TireSetInput,
    check_in: CheckInInput,
    **changes,
) -> TireSetForm:
    name = set_title(*tire_set.name_parts)
    source = f"invoice {read.invoice_number}" if read.invoice_number else "the invoice"
    url = invoice_url(invoice_id)
    return TireSetForm(
        heading=f"Check in {name} from {source}",
        action_url=check_in_url(invoice_id, tire_set.id),
        cancel_url=f"{url}/new-set",
        submit_label="Save and check in",
        values=values,
        check_in=check_in,
        invoice=Invoice(filename, f"{url}.pdf", read.invoice_number),
        version=tire_set.version,
        **changes,
    )


@router.get("/invoices/{invoice_id:int}/sets/{tire_set_id:int}/check-in")
async def check_in_from_invoice(request: Request, invoice_id: int, tire_set_id: int):
    found = await run_in_threadpool(_open_check_in, request, invoice_id, tire_set_id)
    if isinstance(found, Response):
        return found
    filename, read, tire_set, customer = found
    values, changed = overlay(as_typed(tire_set.values), read.tire_set)
    form = check_in_form(
        invoice_id, tire_set, filename, read, values=values, check_in=read.check_in
    )
    messages = (*read_messages(read), changed_message(changed))
    page = form_page(customer, form, form.heading, messages)
    return render(request, "pages/tire_set.html", {"page": page})


def _open_check_in(request: Request, invoice_id: int, tire_set_id: int):
    """The invoice, the locked set and its customer; or 404, or back to the set with why it
    can't be checked in (the set page's own messages)."""
    shop_timezone = request.app.state.settings.shop_timezone
    with transaction(request.app.state.pool) as conn:
        found = read_invoice(conn, invoice_id)
        if found is None:
            raise HTTPException(404)
        tire_set, refusal = locked_for_check_in(conn, tire_set_id, shop_timezone)
        if refusal:
            return refused(conn, request.state.staff.session_token, tire_set_id, refusal)
        customer = store.read_customer(conn, tire_set.customer_id, shop_timezone.key)
        return *found, tire_set, customer


@router.post("/invoices/{invoice_id:int}/sets/{tire_set_id:int}/check-in")
async def save_check_in_from_invoice(request: Request, invoice_id: int, tire_set_id: int):
    """Save the changed details and start a new stay with the invoice attached, in one
    transaction; or refuse, changing nothing."""
    form = await read_form(request, max_bytes=FORM_BYTES, max_fields=FORM_FIELDS)
    typed, typed_stay = typed_set(form), typed_check_in(form)
    version = posted_version(form)
    try:
        result = await run_in_threadpool(
            _save_check_in, request, invoice_id, tire_set_id, typed, typed_stay, version
        )
    except UniqueViolation:
        # Checked in past the lock: the database's own guard. Answer as any second check-in.
        result = await run_in_threadpool(after_second_open_stay, request, tire_set_id)
    if isinstance(result, Response):
        return result
    status, messages, filename, read, tire_set, customer, changes = result
    page_form = check_in_form(
        invoice_id, tire_set, filename, read, values=typed, check_in=typed_stay, **changes
    )
    page = form_page(customer, page_form, page_form.heading, messages)
    return render(request, "pages/tire_set.html", {"page": page}, status)


def _save_check_in(request: Request, invoice_id: int, tire_set_id: int, typed, typed_stay, version):
    """Save and return the redirect to the set; or return what the form must say instead."""
    staff = request.state.staff
    shop_timezone = request.app.state.settings.shop_timezone
    with transaction(request.app.state.pool) as conn:
        found = read_invoice(conn, invoice_id)
        if found is None:
            raise HTTPException(404)
        tire_set, refusal = locked_for_check_in(conn, tire_set_id, shop_timezone)
        if refusal:
            return refused(conn, staff.session_token, tire_set_id, refusal)
        customer = store.read_customer(conn, tire_set.customer_id, shop_timezone.key)
        context = (*found, tire_set, customer)
        if tire_set.version != version:
            reload = check_in_url(invoice_id, tire_set_id)
            conflict = Conflict(tire_set.changed_by, tire_set.changed_at, reload)
            return 409, (), *context, {"conflict": conflict}
        today = store.shop_today(conn, shop_timezone.key)
        values, errors = rules.check_tire_set(typed)
        stay, stay_errors = rules.check_stay(
            typed_stay, today, earliest=tire_set.last_checked_out_on
        )
        errors |= stay_errors
        if errors:
            summary = Message(values_need_fixing(len(errors), "the set can be saved"), "error")
            return 422, (summary,), *context, {"errors": errors}
        store.update_tire_set(conn, tire_set, values, None, by=staff.account_id)
        store.check_in(conn, tire_set, stay, by=staff.account_id, invoice_id=invoice_id)
        account_store.set_flash(conn, staff.session_token, [checked_in_message(stay)])
    return RedirectResponse(set_url(tire_set_id), status_code=303)
