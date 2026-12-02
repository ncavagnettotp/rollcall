"""Reading an invoice (spec pdf-prefill: Values read from an invoice; design.md decision 5, 7).

Every invoice here is synthetic (tests/invoice_pdfs.py). read_text is pure string work, so most
cases go through a real PDF and pypdf's layout text, to prove the rules hold for what pypdf
actually produces.
"""

import io

import pytest

from rollcall.invoices.reading import (
    DAMAGED,
    MAX_TEXT,
    NO_DATE,
    NO_STORAGE,
    NO_TEXT,
    NOT_A_PDF,
    PASSWORD_PROTECTED,
    READER_VERSION,
    TOO_MANY_PAGES,
    ReadInvoice,
    UnreadablePdf,
    extract_text,
    read_text,
)
from rollcall.mockups.pdf_writer import Text
from rollcall.views.tire_set import CheckInInput, CustomerInput, TireSetInput
from tests.invoice_pdfs import NOTES_LINE, empty_pdf, invoice_pdf, notes


def read(pdf: bytes) -> ReadInvoice:
    return read_text(extract_text(pdf).text)


# --- the sample invoice -------------------------------------------------------------------------


def test_the_sample_invoice():
    found = read(invoice_pdf())
    assert found.invoice_number == "900123"
    assert found.customer == CustomerInput(
        "Renata", "Kowalczyk", "(555) 014-2271", "renata.k@example.com"
    )
    assert found.check_in == CheckInInput("2026-11-18", ro_number="48213", location="")
    assert found.tire_set == TireSetInput(
        front_size="225/60R17",
        rear_size="",
        brand_model="Bridgestone Alenza",
        on_wheels="wheels",
        wheel_description="OEM alloys",
        season="",  # never read
        lug_nuts="yes",
        center_caps="unknown",
        centering_rings="no",
        tpms_sensors="unknown",  # never read
        vehicle="2019 Subaru Outback",
        vin="JF2EXAMPLE0000001",
        plate="IL SMPL 123",
        notes="",  # never read
    )
    assert found.messages == ()


def test_reader_has_a_version():
    assert READER_VERSION == 1


def test_extract_text_counts_pages():
    assert extract_text(invoice_pdf()).pages == 1
    assert extract_text(invoice_pdf(split_below=490)).pages == 2


def test_read_values_survive_a_round_trip_as_json():
    found = read(invoice_pdf())
    assert ReadInvoice.from_json(found.to_json()) == found


# --- accessories --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("accessories", "lug_nuts", "center_caps", "centering_rings"),
    [
        ("Lugs Y / N Center caps Y / N Center rings Y / N", "unknown", "unknown", "unknown"),
        ("Lugs N  Center caps Y  Center rings Y", "no", "yes", "yes"),
        ("Lugs Y  Lugs N  Center caps N  Center rings Y / N", "unknown", "no", "unknown"),
    ],
)
def test_accessories(accessories, lug_nuts, center_caps, centering_rings):
    found = read(invoice_pdf(notes("225/60R17 Bridgestone Alenza", accessories)))
    assert (
        found.tire_set.lug_nuts,
        found.tire_set.center_caps,
        found.tire_set.centering_rings,
    ) == (lug_nuts, center_caps, centering_rings)


# --- the storage notes --------------------------------------------------------------------------


def test_staggered_set():
    found = read(invoice_pdf(notes("Pirelli P Zero 275/35R21 and 315/30R21")))
    assert found.tire_set.front_size == "275/35R21"
    assert found.tire_set.rear_size == "315/30R21"
    assert found.tire_set.brand_model == "Pirelli P Zero"


def test_three_sizes_give_none():
    found = read(invoice_pdf(notes("Michelin 225/60R17, 245/40R18 and 255/40R18")))
    assert (found.tire_set.front_size, found.tire_set.rear_size) == ("", "")


def test_flotation_and_light_truck_sizes():
    found = read(invoice_pdf(notes("BFGoodrich KO2 35x12.50R20")))
    assert found.tire_set.front_size == "35x12.50R20"
    assert found.tire_set.brand_model == "BFGoodrich KO2"
    found = read(invoice_pdf(notes("LT265/70R17 Toyo Open Country")))
    assert found.tire_set.front_size == "LT265/70R17"


@pytest.mark.parametrize(
    ("text", "on_wheels", "wheel_description", "brand_model"),
    [
        (
            "225/60R17 Bridgestone Alenza on OEM alloys",
            "wheels",
            "OEM alloys",
            "Bridgestone Alenza",
        ),
        ("285/45R22 Michelin on Asanti wheels", "wheels", "Asanti wheels", "Michelin"),
        ("205/55R16 Michelin X-Ice on steel rims", "wheels", "steel rims", "Michelin X-Ice"),
        ("225/60R17 Bridgestone Alenza", "", "", "Bridgestone Alenza"),
    ],
)
def test_on_wheels(text, on_wheels, wheel_description, brand_model):
    found = read(invoice_pdf(notes(text)))
    assert found.tire_set.on_wheels == on_wheels
    assert found.tire_set.wheel_description == wheel_description
    assert found.tire_set.brand_model == brand_model


def test_section_split_by_a_page_break_reads_as_one():
    one_page = read(invoice_pdf())
    two_pages = read(invoice_pdf(split_below=490))  # the accessories line goes to page 2
    assert extract_text(invoice_pdf(split_below=490)).pages == 2
    assert two_pages == one_page


def test_no_storage_section():
    found = read(
        invoice_pdf(
            {
                "Seasonal Tire Storage": None,
                "Store customers wheels/tires. 6 month maximum.": None,
                NOTES_LINE: None,
            }
        )
    )
    assert found.tire_set == TireSetInput(
        vehicle="2019 Subaru Outback", vin="JF2EXAMPLE0000001", plate="IL SMPL 123"
    )
    assert found.customer.last_name == "Kowalczyk"
    assert found.check_in == CheckInInput("2026-11-18", ro_number="48213")
    assert found.messages == (NO_STORAGE,)


# --- dates --------------------------------------------------------------------------------------


def test_only_footer_and_appointment_dates_give_no_date():
    appointment = Text(48, 300, 10, False, "Appointment 11/20/2026 9:00 AM")
    found = read(invoice_pdf({"Invoice Date": None}, add=[appointment]))
    assert found.check_in.checked_in == ""
    assert NO_DATE in found.messages
    assert NO_DATE == "No invoice date found. Enter the check-in date."


def test_work_order_date_when_there_is_no_invoice_date():
    found = read(invoice_pdf({"Invoice Date": "Work Order Date"}))
    assert found.check_in.checked_in == "2026-11-18"
    assert found.messages == ()


def test_a_date_that_is_not_a_date():
    found = read(invoice_pdf({"11/18/2026": "13/45/2026"}))
    assert found.check_in.checked_in == ""
    assert NO_DATE in found.messages


# --- a value found twice ------------------------------------------------------------------------


def test_two_different_work_order_numbers_give_no_ro():
    second = [
        Text(360, 628, 10, True, "Work Order #"),
        Text(450, 628, 10, False, "48299"),
    ]
    found = read(invoice_pdf(add=second))
    assert found.check_in.ro_number == ""


def test_the_same_value_twice_is_fine():
    again = [Text(360, 628, 10, True, "Work Order #"), Text(450, 628, 10, False, "48213")]
    assert read(invoice_pdf(add=again)).check_in.ro_number == "48213"


# --- names and contact --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bill_to", "first", "last"),
    [
        ("Kowalczyk, Renata", "Renata", "Kowalczyk"),
        ("Renata Kowalczyk", "Renata", "Kowalczyk"),
        ("Mary Ann Tanaka-Brooks", "Mary Ann", "Tanaka-Brooks"),
        ("Kowalczyk", "", "Kowalczyk"),
    ],
)
def test_names(bill_to, first, last):
    found = read(invoice_pdf({"Kowalczyk, Renata": bill_to}))
    assert (found.customer.first_name, found.customer.last_name) == (first, last)


def test_the_shop_phone_is_never_taken():
    """The shop's own phone, (555) 010-4400, is in the header too, on the right."""
    found = read(invoice_pdf({"(555) 014-2271": None}))
    assert found.customer.phone == ""
    assert found.customer.email == "renata.k@example.com"


def test_the_shop_phone_on_the_bill_to_line_is_never_taken():
    moved = [Text(360, 670, 10, False, "(555) 010-4400")]
    found = read(
        invoice_pdf({"(555) 014-2271": None, "Invoice #": None, "900123": None}, add=moved)
    )
    assert found.customer.phone == ""


def test_a_vin_that_is_not_a_vin_is_left_empty():
    found = read(invoice_pdf({"JF2EXAMPLE0000001": "JF2EXAMPLE00001"}))
    assert found.tire_set.vin == ""


# --- nothing to read ----------------------------------------------------------------------------


def test_no_text_at_all():
    found = read(empty_pdf())
    assert found == ReadInvoice(messages=(NO_TEXT,))
    assert NO_TEXT == (
        "Rollcall couldn't read any text in this PDF. Fill in the form from the invoice beside it."
    )
    assert NO_STORAGE == (
        "No tire storage found on this invoice. Fill in the tires from the invoice beside the form."
    )


def test_text_without_any_invoice_labels():
    found = read_text("Quarterly parts order\nWidgets  12\n")
    assert found.customer == CustomerInput("", "", "", "")
    assert found.tire_set == TireSetInput()
    assert NO_STORAGE in found.messages and NO_DATE in found.messages


# --- what extract_text refuses (spec: Uploading an invoice; design.md decision 3) ---------------


def encrypted(pdf: bytes, user_password: str) -> bytes:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    writer.encrypt(user_password, owner_password="owner-secret", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def refused(pdf: bytes) -> str:
    with pytest.raises(UnreadablePdf) as raised:
        extract_text(pdf)
    return str(raised.value)


@pytest.mark.parametrize(
    "content",
    [
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,  # a photo
        b"PK\x03\x04" + b"\x00" * 100,  # a Word file renamed to .pdf
        b"",
        b"  %PDF-1.4 not at the very start",
    ],
)
def test_not_a_pdf(content):
    assert refused(content) == NOT_A_PDF
    assert NOT_A_PDF == "This file isn't a PDF. Choose the invoice PDF exported from Protractor."


def test_password_protected():
    assert refused(encrypted(invoice_pdf(), "open-sesame")) == PASSWORD_PROTECTED
    assert PASSWORD_PROTECTED == (
        "This PDF is password-protected. Export it again from Protractor without a password."
    )


def test_locked_only_against_changes_is_read():
    """No password to open it, only to change or print it: it opens, so it is read."""
    assert read(encrypted(invoice_pdf(), "")) == read(invoice_pdf())


def test_more_than_fifty_pages():
    assert refused(empty_pdf(51)) == TOO_MANY_PAGES
    assert TOO_MANY_PAGES == (
        "This PDF has more than 50 pages. Export the invoice on its own and try again."
    )
    assert extract_text(empty_pdf(50)).pages == 50


@pytest.mark.parametrize("keep", [16, 200, 0.5])
def test_damaged(keep):
    pdf = invoice_pdf()
    cut = pdf[: int(len(pdf) * keep) if isinstance(keep, float) else keep]
    assert refused(cut) == DAMAGED
    assert DAMAGED == (
        "Rollcall couldn't open this PDF. Export it again from Protractor and try again."
    )


def test_garbage_after_the_header():
    assert refused(b"%PDF-1.4\n" + bytes(range(256)) * 40) == DAMAGED


def test_too_much_text(monkeypatch):
    assert MAX_TEXT == 1_000_000
    monkeypatch.setattr("rollcall.invoices.reading.MAX_TEXT", 500)
    assert refused(invoice_pdf()) == DAMAGED


# --- the layout of the shop's real invoices (task 2.3, checked against samples/private/) ---------
# The real invoices label the phone ("Cell") and email ("Email") at the left edge under Bill To,
# label the plate "Plate", print the invoice date with a time, and close the storage notes with
# a line of underscores before the legal text. Everything below is invented.

REAL_LAYOUT = {"License": "Plate", "11/18/2026": "11/18/2026 9:05 AM"}
CELL_AND_EMAIL = [Text(48, 656, 10, True, "Cell"), Text(48, 642, 10, True, "Email")]


def test_real_layout_header():
    found = read(invoice_pdf(REAL_LAYOUT, add=CELL_AND_EMAIL))
    assert found.customer == CustomerInput(
        "Renata", "Kowalczyk", "(555) 014-2271", "renata.k@example.com"
    )
    assert found.tire_set.plate == "IL SMPL 123"
    assert found.check_in.checked_in == "2026-11-18"
    assert found.messages == ()


def test_a_home_phone_when_there_is_no_cell():
    found = read(invoice_pdf(add=[Text(48, 656, 10, True, "Home")]))
    assert found.customer.phone == "(555) 014-2271"


def test_work_order_is_not_a_phone():
    found = read(invoice_pdf({"(555) 014-2271": None}))
    assert found.customer.phone == ""


def test_size_typed_with_spaces():
    found = read(invoice_pdf(notes("Firestone Destination 225 60 17")))
    assert found.tire_set.front_size == "225/60R17"
    assert found.tire_set.brand_model == "Firestone Destination"


def test_wheels_mentioned_without_on():
    found = read(invoice_pdf(notes('OEM 19" Wheels w/ Michelin tires 245/45ZR19')))
    assert found.tire_set.on_wheels == "wheels"
    assert found.tire_set.wheel_description == ""
    assert found.tire_set.front_size == "245/45ZR19"


def test_tires_only_in_the_heading():
    found = read(invoice_pdf({"Seasonal Tire Storage": "Seasonal Tire Storage - TIRES ONLY"}))
    assert found.tire_set.on_wheels == "tires"
    assert found.tire_set.wheel_description == ""


def test_no_wheels_is_not_on_wheels():
    found = read(invoice_pdf(notes("225/60R17 Bridgestone Alenza, no wheels")))
    assert found.tire_set.on_wheels == ""


def test_notes_end_at_a_line_of_underscores():
    after = [
        Text(48, 470, 9, False, "_" * 40),
        Text(48, 462, 9, False, "Store wheels on alloy rims in 245/40R18 racks"),
    ]
    found = read(invoice_pdf(notes("225/60R17 Bridgestone Alenza"), add=after))
    assert found.tire_set.front_size == "225/60R17"
    assert found.tire_set.rear_size == ""
    assert found.tire_set.on_wheels == ""


def test_notes_end_at_the_storage_charge():
    after = [
        Text(60, 470, 10, False, "Storage"),
        Text(500, 470, 10, False, "$99.99"),
        Text(48, 452, 9, False, "*Lugs Y with wheels on alloy rims 245/40R18*"),
    ]
    found = read(invoice_pdf(notes("225/60R17 Bridgestone Alenza"), add=after))
    assert found.tire_set.brand_model == "Bridgestone Alenza"
    assert found.tire_set.rear_size == ""
    assert found.tire_set.on_wheels == ""
    assert found.tire_set.lug_nuts == "yes"  # from the accessories line, not the note below


def test_notes_end_at_the_legal_text_mid_line():
    after = [
        Text(48, 470, 9, False, "Ends here. Customer acknowledges wheels on alloy rims 245/40R18"),
    ]
    found = read(invoice_pdf(notes("225/60R17 Bridgestone Alenza"), add=after))
    assert found.tire_set.rear_size == ""
    assert found.tire_set.on_wheels == ""
