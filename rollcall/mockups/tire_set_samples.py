"""Sample data for the tire set page's gallery states. Every name and number is invented.

The main story follows Renata Kowalczyk's summer set, the one on the sample invoice
(scripts/make_sample_invoice.py): out since April, checked in again on 11/18/2026 with RO 48213.
"Today" in the gallery is 11/18/2026.

Links point at the gallery state that shows the result, so the owner can click through:
checked out -> check in -> checked in -> check out -> checked out -> archive -> archived -> restore.
"""

from dataclasses import replace
from datetime import UTC, date, datetime

from rollcall.mockups.urls import SAMPLE_INVOICE_URL, page_url
from rollcall.views.tire_set import (
    Accessories,
    Action,
    AlreadyUsed,
    CheckInForm,
    CheckInInput,
    Choice,
    Conflict,
    CustomerInput,
    CustomerMatch,
    CustomerSummary,
    Invoice,
    Link,
    Message,
    ReturningSet,
    Season,
    Status,
    Stay,
    TireSetDetails,
    TireSetForm,
    TireSetInput,
    TireSetPage,
)

TODAY = date(2026, 11, 18)


def state(slug: str) -> str:
    return page_url("tire-set", slug)


CUSTOMER_URL = page_url("customer", "active")
RENATA = CustomerSummary("Renata Kowalczyk", ("(555) 014-2271",), CUSTOMER_URL)


def invoice_link(number: str) -> Link:
    return Link(f"Invoice {number}", SAMPLE_INVOICE_URL)


# --- Renata's summer set --------------------------------------------------------------------

ALENZA = TireSetDetails(
    sizes=("225/60R17",),
    brand_model="Bridgestone Alenza",
    on_wheels=True,
    wheel_description="OEM alloys",
    season=Season.SUMMER,
    accessories=Accessories(Choice.YES, Choice.UNKNOWN, Choice.NO, Choice.YES),
    vehicle="2019 Subaru Outback",
    vin="JF2EXAMPLE0000001",
    plate="IL SMPL 123",
    notes="Wheel locks in the trunk, key in the glovebox.",
)


PAST_STAYS = (
    Stay(date(2025, 11, 14), "46872", "Rack B3", date(2026, 4, 20), None),
    Stay(date(2024, 11, 12), "45120", "Rack A1", date(2025, 4, 8), None),
    Stay(date(2023, 11, 20), "43391", None, date(2024, 4, 15), None),
)
CURRENT_STAY = Stay(TODAY, "48213", "Rack B3", None, invoice_link("900123"))

EDIT_ACTION = Action("Edit", state("edit"), kind="secondary")


def checked_in() -> dict:
    return {
        "page": TireSetPage(
            title="225/60R17 Bridgestone Alenza",
            customer=RENATA,
            status=Status.IN_SHOP,
            in_too_long=False,
            archived_on=None,
            details=ALENZA,
            current_stay=CURRENT_STAY,
            past_stays=PAST_STAYS,
            actions=(Action("Check out", state("checked-out"), post=True), EDIT_ACTION),
            messages=(Message("Checked in. Rack B3, RO 48213."),),
        )
    }


def checked_out() -> dict:
    return {
        "page": TireSetPage(
            title="225/60R17 Bridgestone Alenza",
            customer=RENATA,
            status=Status.OUT,
            in_too_long=False,
            archived_on=None,
            details=ALENZA,
            current_stay=None,
            past_stays=PAST_STAYS,
            actions=(
                Action("Check in", state("check-in")),
                EDIT_ACTION,
                Action("Archive", state("archived"), post=True, kind="quiet"),
            ),
        )
    }


def check_in() -> dict:
    page = checked_out()["page"]
    form = CheckInForm(
        action_url=state("checked-in"),
        cancel_url=state("checked-out"),
        values=CheckInInput(TODAY.isoformat()),
    )
    return {"page": replace(page, actions=(), check_in=form)}


def archived() -> dict:
    old_set = TireSetDetails(
        sizes=("205/60R16",),
        brand_model="Nokian Hakkapeliitta R5",
        on_wheels=True,
        wheel_description="Black steel wheels",
        season=Season.WINTER,
        accessories=Accessories(Choice.UNKNOWN, Choice.NO, Choice.NO, Choice.NO),
        vehicle="2014 Subaru Impreza",
        vin=None,
        plate=None,
        notes="Customer sold the Impreza; keeping the record for history.",
    )
    stays = (
        Stay(date(2025, 4, 2), "46010", "Rack D2", date(2025, 11, 10), None),
        Stay(date(2024, 4, 9), "44312", "Rack D2", date(2024, 11, 4), None),
    )
    return {
        "page": TireSetPage(
            title="205/60R16 Nokian Hakkapeliitta R5",
            customer=RENATA,
            status=Status.ARCHIVED,
            in_too_long=False,
            archived_on=date(2026, 4, 30),
            details=old_set,
            current_stay=None,
            past_stays=stays,
            actions=(Action("Restore", state("checked-out"), post=True, kind="secondary"),),
        )
    }


# --- forms ----------------------------------------------------------------------------------


def _form(**changes) -> TireSetForm:
    base = TireSetForm(
        heading="New tire set",
        action_url=state("checked-in"),
        cancel_url=CUSTOMER_URL,
        submit_label="Save and check in",
        values=TireSetInput(),
        check_in=CheckInInput(TODAY.isoformat()),
    )
    return replace(base, **changes)


def _new_page(form: TireSetForm, title: str = "New tire set") -> TireSetPage:
    return TireSetPage(
        title=title,
        customer=RENATA,
        status=None,
        in_too_long=False,
        archived_on=None,
        details=None,
        current_stay=None,
        past_stays=(),
        actions=(),
        form=form,
    )


def new_set() -> dict:
    return {"page": _new_page(_form())}


ALENZA_INPUT = TireSetInput(
    front_size="225/60R17",
    brand_model="Bridgestone Alenza",
    on_wheels="wheels",
    wheel_description="OEM alloys",
    season="summer",
    lug_nuts="yes",
    center_caps="unknown",
    centering_rings="no",
    tpms_sensors="yes",
    vehicle="2019 Subaru Outback",
    vin="JF2EXAMPLE0000001",
    plate="IL SMPL 123",
    notes="Wheel locks in the trunk, key in the glovebox.",
)


# --- filled from an invoice (add-pdf-prefill) ---------------------------------------------------

INVOICE = Invoice("invoice-900123.pdf", SAMPLE_INVOICE_URL, "900123")
READ_MESSAGE = Message("Read from invoice 900123. Check every value before saving.")
INVOICE_CUSTOMER = CustomerInput("Renata", "Kowalczyk", "(555) 014-2271", "renata.k@example.com")
RENATA_ID = "c-1042"
ALENZA_NAME = "225/60R17 Bridgestone Alenza"
CHECK_IN_FROM_PDF = state("check-in-from-pdf")


def _renata_match(**changes) -> CustomerMatch:
    match = CustomerMatch(RENATA_ID, "Renata Kowalczyk", ("(555) 014-2271",), CUSTOMER_URL)
    return replace(match, **changes)


def _from_pdf_form(**changes) -> TireSetForm:
    # A PDF never fills the storage location, season, TPMS sensors or notes.
    values = replace(ALENZA_INPUT, season="", tpms_sensors="unknown", notes="")
    base = _form(
        heading="New tire set from an invoice",
        values=values,
        check_in=CheckInInput("2026-11-18", ro_number="48213"),
        invoice=INVOICE,
        new_customer=INVOICE_CUSTOMER,
        customer_matches=(_renata_match(),),
        customer_choice=RENATA_ID,  # same name and phone: chosen in advance
    )
    return replace(base, **changes)


def _from_pdf_page(form: TireSetForm, messages=(READ_MESSAGE,)) -> dict:
    page = _new_page(form, title=form.heading)
    return {"page": replace(page, messages=messages)}


def from_pdf() -> dict:
    return _from_pdf_page(_from_pdf_form())


def from_pdf_returning() -> dict:
    """Renata comes back: her two checked-out sets are offered, the one the invoice matches
    first. An old archived record with her phone is listed too, but can't be chosen."""
    sets = (
        ReturningSet(ALENZA_NAME, CHECK_IN_FROM_PDF, matches_invoice=True),
        ReturningSet("205/55R16 Michelin X-Ice Snow", CHECK_IN_FROM_PDF),
    )
    old_record = CustomerMatch(
        "c-0388",
        "Renata Kowalczyk-Ruiz",
        ("(555) 014-2271",),
        page_url("customer", "archived"),
        archived=True,
    )
    form = _from_pdf_form(customer_matches=(_renata_match(sets=sets), old_record))
    return _from_pdf_page(form)


def check_in_from_pdf() -> dict:
    """Checking Renata's summer set in from the invoice: the invoice's plate replaces the stored
    one; what the invoice doesn't say (season, notes) keeps its stored value."""
    form = _form(
        heading=f"Check in {ALENZA_NAME} from invoice 900123",
        cancel_url=state("from-pdf-returning"),
        submit_label="Save and check in",
        values=ALENZA_INPUT,
        check_in=CheckInInput("2026-11-18", ro_number="48213"),
        invoice=INVOICE,
        version=7,
    )
    messages = (READ_MESSAGE, Message("The invoice changed the plate."))
    return _from_pdf_page(form, messages)


def from_pdf_already_used() -> dict:
    used = AlreadyUsed(
        "Marcus Oyelaran",
        datetime(2026, 11, 18, 20, 42, tzinfo=UTC),
        Link(ALENZA_NAME, state("checked-in")),
    )
    form = _from_pdf_form(already_used=used, hidden=(("seen_uses", "0"),))
    return _from_pdf_page(form, messages=())


def from_pdf_no_text() -> dict:
    """A scanned invoice: nothing could be read, so the form is empty beside it."""
    form = _form(
        heading="New tire set from an invoice",
        values=TireSetInput(),
        check_in=CheckInInput(""),
        invoice=Invoice("scan-0412.pdf", SAMPLE_INVOICE_URL, ""),
        new_customer=CustomerInput("", "", "", ""),
        customer_choice="new",  # nobody to suggest
    )
    message = Message(
        "Rollcall couldn't read any text in this PDF. Fill in the form from the invoice beside it.",
        "error",
    )
    return _from_pdf_page(form, messages=(message,))


def from_pdf_similar_only() -> dict:
    """The invoice misspells her name and has a new phone: Renata is suggested, not chosen."""
    form = _from_pdf_form(
        new_customer=CustomerInput("Renata", "Kowalcyzk", "(555) 014-9902", ""),
        customer_matches=(
            _renata_match(sets=(ReturningSet(ALENZA_NAME, CHECK_IN_FROM_PDF, True),)),
        ),
        customer_choice="",
    )
    return _from_pdf_page(form)


def form_errors() -> dict:
    values = replace(ALENZA_INPUT, front_size="22555", rear_size="245", vin="JF2EXAMPLE00001")
    errors = {
        "front_size": "Enter a full size, e.g. 225/60R17 or 35x12.50R20.",
        "rear_size": "Enter a full size, e.g. 255/55R17, or leave it empty.",
        "vin": "A VIN has 17 letters and digits; this one has 15.",
    }
    form = _form(
        values=values,
        check_in=CheckInInput("2026-11-18", "48213", "Rack B3"),
        errors=errors,
    )
    page = _new_page(form)
    messages = (Message("Three values need fixing before the set can be saved.", "error"),)
    return {"page": replace(page, messages=messages)}


def _edit_page(form: TireSetForm, messages=()) -> TireSetPage:
    page = checked_in()["page"]
    return replace(page, actions=(), messages=messages, form=form)


def _edit_form(**changes) -> TireSetForm:
    # The set is in the shop, so its current stay can be corrected too (add-customers-and-tire-
    # inventory design.md decision 9): the same Check in card as the new set form.
    current = CheckInInput(CURRENT_STAY.checked_in.isoformat(), "48213", "Rack B3")
    edit_values = {
        "heading": "Edit tire set",
        "cancel_url": state("checked-in"),
        "submit_label": "Save",
        "values": ALENZA_INPUT,
        "check_in": current,
    }
    return _form(**(edit_values | changes))


def edit() -> dict:
    return {"page": _edit_page(_edit_form())}


def save_conflict() -> dict:
    typed = replace(
        ALENZA_INPUT,
        notes="Wheel locks in the trunk, key in the glovebox. "
        "Customer asked for nitrogen fill on return.",
    )
    form = _edit_form(
        values=typed,
        conflict=Conflict(
            "Marcus Oyelaran", datetime(2026, 11, 18, 20, 42, tzinfo=UTC), state("edit")
        ),
    )
    return {"page": _edit_page(form)}


# --- staggered, long text --------------------------------------------------------------------


def staggered() -> dict:
    details = TireSetDetails(
        sizes=("275/35R21", "315/30R21"),
        brand_model="Pirelli P Zero PZ4 Elect Run Flat NCS (Porsche N0 approved)",
        on_wheels=True,
        wheel_description=(
            "21-inch Mission E Design wheels in satin Aurum, painted calipers side facing out, "
            "each wheel wrapped in its own bag"
        ),
        season=Season.SUMMER,
        accessories=Accessories(Choice.YES, Choice.YES, Choice.UNKNOWN, Choice.YES),
        vehicle="2022 Porsche Taycan 4S Cross Turismo Performance Battery Plus",
        vin="WP0EXAMPLE0000002",
        plate="IL VANDRSLT",
        notes=(
            "Customer prefers a call to Jonathan (assistant) before pickup, never a text. "
            "Spare is the same size as the rear and was never mounted; the LR has a plugged "
            "puncture from 2025 noted on RO 46511. Torque to 160 Nm by hand, no impact guns "
            "on these wheels under any circumstances."
        ),
    )
    stay = Stay(
        date(2026, 3, 2),
        "47205",
        "Mezzanine overflow rack, far left bay behind the alignment machine, top shelf",
        None,
        invoice_link("897310"),
    )
    customer = CustomerSummary(
        "Bartholomew Alexander Vandersloot-Okonkwo",
        ("(555) 019-8830", "(555) 012-4471"),
        page_url("customer", "long-text"),
    )
    return {
        "page": TireSetPage(
            title="275/35R21 and 315/30R21 Pirelli P Zero PZ4 Elect Run Flat NCS",
            customer=customer,
            status=Status.IN_SHOP,
            in_too_long=True,
            archived_on=None,
            details=details,
            current_stay=stay,
            past_stays=(),
            actions=(Action("Check out", state("checked-out"), post=True), EDIT_ACTION),
        )
    }
