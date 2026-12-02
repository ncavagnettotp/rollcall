"""Invoice routes (add-pdf-prefill design.md decisions 3, 4 and 8): uploading a PDF, and the tire
set form filled from it.

An upload is checked before anything is kept: its size (by its header, then by counting what
arrives), then the multipart form, then the file itself (pypdf, in a worker thread). Only then
are the file and its row written. A refusal shows the Home page's card again with what to do.
"""

from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from rollcall.db import transaction
from rollcall.inventory.pages import customer_url
from rollcall.invoices import reading
from rollcall.invoices.files import invoice_path, store_pdf
from rollcall.invoices.reading import ReadInvoice, UnreadablePdf
from rollcall.invoices.store import (
    CheckedOutSet,
    Suggestion,
    checked_out_sets,
    invoice_file,
    read_invoice,
    save_invoice,
    suggest_customers,
)
from rollcall.views.shared import Message
from rollcall.views.start import StartPage
from rollcall.views.tire_set import (
    CustomerMatch,
    Invoice,
    ReturningSet,
    TireSetForm,
    TireSetPage,
)
from rollcall.web import render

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


@router.get("/invoices/{invoice_id:int}/new-set")
async def new_set_from_invoice(request: Request, invoice_id: int):
    found = await run_in_threadpool(_read, request, invoice_id)
    if found is None:
        raise HTTPException(404)
    filename, read, suggestions, sets = found
    url = invoice_url(invoice_id)
    form = TireSetForm(
        heading="New tire set from an invoice",
        action_url=f"{url}/new-set",
        cancel_url="/",
        submit_label="Save and check in",
        values=read.tire_set,
        check_in=read.check_in,
        invoice=Invoice(filename, f"{url}.pdf", read.invoice_number),
        new_customer=read.customer,
        customer_matches=customer_matches(invoice_id, suggestions, sets),
        customer_choice=chosen_in_advance(suggestions),
    )
    page = TireSetPage(
        title=form.heading,
        customer=None,  # not known until staff choose one
        status=None,
        in_too_long=False,
        archived_on=None,
        details=None,
        current_stay=None,
        past_stays=(),
        actions=(),
        messages=read_messages(read),
        form=form,
    )
    return render(request, "pages/tire_set.html", {"page": page})


def _read(request: Request, invoice_id: int):
    """The invoice's name and what was read, the customers it suggests and their checked-out
    sets; None when there is no such invoice."""
    with request.app.state.pool.connection() as conn:
        found = read_invoice(conn, invoice_id)
        if found is None:
            return None
        filename, read = found
        suggestions = suggest_customers(conn, read)
        can_choose = [s.id for s in suggestions if not s.archived]
        return filename, read, suggestions, checked_out_sets(conn, can_choose, read)
