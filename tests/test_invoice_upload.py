"""Uploading an invoice (spec pdf-prefill: Uploading an invoice, Keeping invoices; add-pdf-prefill
design.md decisions 3 and 4): the limits come before any parsing, a refusal stores nothing, and
an upload alone changes nothing in inventory or history."""

import hashlib
import html
import re

import pytest

from rollcall.invoices.files import invoice_path
from rollcall.invoices.reading import (
    DAMAGED,
    NO_TEXT,
    NOT_A_PDF,
    PASSWORD_PROTECTED,
    TOO_MANY_PAGES,
)
from tests.invoice_pdfs import empty_pdf, invoice_pdf
from tests.test_invoice_reading import encrypted

UPLOAD = "/invoices"
MiB = 1024 * 1024
TOO_LARGE = "This PDF is larger than 10 MB. Export the invoice on its own and try again."
NO_FILE = "Choose a PDF first."
READ = "Read from invoice 900123. Check every value before saving."


def text(response) -> str:
    return html.unescape(response.text)


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


@pytest.fixture
def data_dir(client):
    return client.app.state.settings.data_dir


def upload(browser, pdf: bytes, filename="invoice-900123.pdf", content_type="application/pdf"):
    return browser.post(
        UPLOAD, files={"invoice": (filename, pdf, content_type)}, follow_redirects=False
    )


def multipart(pdf: bytes, filename="invoice-900123.pdf") -> tuple[bytes, str]:
    """A hand-built upload body, for the tests that send their own length."""
    boundary = "rollcall-test-boundary"
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="invoice"; filename="{filename}"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + pdf
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={boundary}"


def stored_files(data_dir) -> list[str]:
    folder = data_dir / "invoices"
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def query(client, statement: str, params=()) -> list[tuple]:
    with client.app.state.pool.connection() as conn:
        return conn.execute(statement, params).fetchall()


def invoice_count(client) -> int:
    return query(client, "SELECT count(*) FROM invoices")[0][0]


def form_url(response) -> str:
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert re.fullmatch(r"/invoices/\d+/new-set", location), location
    return location


def invoice_id(response) -> int:
    return int(form_url(response).split("/")[2])


# --- the card -----------------------------------------------------------------------------------


def test_home_has_the_upload_card(browser):
    page = browser.get("/")
    assert page.status_code == 200
    assert "Start from an invoice" in page.text
    assert 'action="/invoices"' in page.text
    assert 'enctype="multipart/form-data"' in page.text
    assert 'name="invoice" type="file"' in page.text


# --- an invoice ---------------------------------------------------------------------------------


def test_the_sample_opens_the_form_filled_from_it(browser, client, data_dir):
    pdf = invoice_pdf()
    response = upload(browser, pdf)
    number = invoice_id(response)

    form = browser.get(form_url(response))
    assert form.status_code == 200
    page = text(form)
    assert "New tire set from an invoice" in page
    assert READ in page
    # The invoice beside the form.
    assert f'<iframe src="/invoices/{number}.pdf"' in page
    assert "invoice-900123.pdf" in page
    # What was read: the customer, the vehicle, the check-in and the tires.
    for value in (
        "Renata",
        "Kowalczyk",
        "(555) 014-2271",
        "renata.k@example.com",
        "2019 Subaru Outback",
        "JF2EXAMPLE0000001",
        "IL SMPL 123",
        "48213",
        "2026-11-18",
        "225/60R17",
        "Bridgestone Alenza",
        "OEM alloys",
    ):
        assert f'value="{value}"' in page, value
    # Nobody is suggested yet (task 5.1), so New customer is chosen.
    assert re.search(r'value="new" required checked', page)

    sha256 = hashlib.sha256(pdf).hexdigest()
    assert invoice_path(data_dir, sha256).read_bytes() == pdf
    assert query(
        client, "SELECT sha256, size_bytes, pages FROM invoices WHERE id = %s", (number,)
    ) == [(sha256, len(pdf), 1)]


def test_the_same_file_twice_reuses_the_stored_copy(
    browser, client, dana, signed_in_client, make_account, data_dir
):
    marcus = signed_in_client(make_account("Marcus Oyelaran"))
    pdf = invoice_pdf({"48213": "48299"})  # a file no other test uploads
    first = upload(browser, pdf)
    second = upload(marcus, pdf, filename="copy.pdf")
    assert form_url(first) == form_url(second)
    assert len(stored_files(data_dir)) == 1
    sha256 = hashlib.sha256(pdf).hexdigest()
    assert query(
        client, "SELECT filename, uploaded_by FROM invoices WHERE sha256 = %s", (sha256,)
    ) == [("invoice-900123.pdf", dana.id)]  # the first upload's name and uploader


def test_an_invoice_without_text_opens_an_empty_form_beside_it(browser):
    form = browser.get(form_url(upload(browser, empty_pdf(), filename="scan-0412.pdf")))
    page = text(form)
    assert NO_TEXT in page
    assert "Read from" not in page
    assert "scan-0412.pdf" in page
    assert 'value="225/60R17"' not in page


def test_an_invoice_without_a_number_still_says_it_was_read(browser):
    form = browser.get(form_url(upload(browser, invoice_pdf({"900123": None}))))
    page = text(form)
    assert "Read from the invoice. Check every value before saving." in page
    assert 'value="Kowalczyk"' in page


def test_an_unknown_invoice_has_no_form(browser):
    assert browser.get("/invoices/999999999/new-set").status_code == 404


# --- refusals -----------------------------------------------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + bytes(2000)
DOCX = b"PK\x03\x04\x14\x00\x06\x00" + b"[Content_Types].xml" + bytes(2000)


def assert_refused(response, client, data_dir, status: int, message: str, rows_before: int):
    assert response.status_code == status, response.text
    page = text(response)
    assert "Start from an invoice" in page  # the Home page's card, showing why
    assert re.search(r'<small id="e-invoice" role="alert">([^<]*)</small>', page)[1] == message
    assert 'aria-invalid="true"' in page
    assert invoice_count(client) == rows_before
    assert stored_files(data_dir) == []


@pytest.mark.parametrize(
    ("pdf", "filename", "status", "message"),
    [
        (PNG, "photo.png", 422, NOT_A_PDF),
        (DOCX, "invoice-900123.pdf", 422, NOT_A_PDF),
        (empty_pdf(51), "invoice-900123.pdf", 422, TOO_MANY_PAGES),
        (encrypted(invoice_pdf(), "open-sesame"), "invoice-900123.pdf", 422, PASSWORD_PROTECTED),
        (b"%PDF-1.7\n" + bytes(range(256)) * 8, "invoice-900123.pdf", 422, DAMAGED),
        (b"", "invoice-900123.pdf", 422, NO_FILE),
    ],
    ids=["photo", "docx-renamed", "51-pages", "encrypted", "damaged", "empty-file"],
)
def test_a_refused_file_stores_nothing(browser, client, data_dir, pdf, filename, status, message):
    before = invoice_count(client)
    response = upload(browser, pdf, filename=filename)
    assert_refused(response, client, data_dir, status, message, before)


def test_a_file_over_10_mib_is_refused(browser, client, data_dir):
    before = invoice_count(client)
    response = upload(browser, b"%PDF-1.7\n" + bytes(10 * MiB))
    assert_refused(response, client, data_dir, 413, TOO_LARGE, before)


def test_a_body_over_the_cap_is_refused_by_its_header(browser, client, data_dir):
    before = invoice_count(client)
    response = upload(browser, b"%PDF-1.7\n" + bytes(11 * MiB))
    assert_refused(response, client, data_dir, 413, TOO_LARGE, before)


def test_a_lying_length_is_caught_while_reading(browser, client, data_dir):
    before = invoice_count(client)
    body, content_type = multipart(b"%PDF-1.7\n" + bytes(11 * MiB))
    response = browser.post(
        UPLOAD,
        content=body,
        headers={"content-type": content_type, "content-length": "1000"},
        follow_redirects=False,
    )
    assert_refused(response, client, data_dir, 413, TOO_LARGE, before)


def test_a_body_with_no_length_is_counted_too(browser, client, data_dir):
    before = invoice_count(client)
    body, content_type = multipart(b"%PDF-1.7\n" + bytes(11 * MiB))

    def chunks():
        for start in range(0, len(body), MiB):
            yield body[start : start + MiB]

    response = browser.post(
        UPLOAD, content=chunks(), headers={"content-type": content_type}, follow_redirects=False
    )
    assert_refused(response, client, data_dir, 413, TOO_LARGE, before)


def test_a_card_sent_without_a_file_asks_for_one(browser, client, data_dir):
    before = invoice_count(client)
    response = browser.post(UPLOAD, files={"other": ("x", b"x")}, follow_redirects=False)
    assert_refused(response, client, data_dir, 422, NO_FILE, before)


def test_a_post_that_isnt_an_upload_asks_for_a_file(browser, client, data_dir):
    before = invoice_count(client)
    response = browser.post(UPLOAD, data={"invoice": "x"}, follow_redirects=False)
    assert_refused(response, client, data_dir, 422, NO_FILE, before)


def test_signed_out_the_upload_is_sent_to_sign_in(new_browser, client, data_dir):
    before = invoice_count(client)
    response = upload(new_browser(), invoice_pdf())
    assert response.status_code == 303
    assert response.headers["location"] == "/sign-in?next=%2Finvoices"
    assert invoice_count(client) == before
    assert not (data_dir / "invoices").exists()


def test_signed_out_the_form_is_sent_to_sign_in(browser, new_browser):
    url = form_url(upload(browser, invoice_pdf()))
    response = new_browser().get(url, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/sign-in?")


# --- an abandoned upload ------------------------------------------------------------------------


def test_an_abandoned_upload_changes_nothing(browser, client):
    def counts():
        return query(
            client,
            "SELECT (SELECT count(*) FROM customers), (SELECT count(*) FROM tire_sets),"
            " (SELECT count(*) FROM stays), (SELECT count(*) FROM inventory_history)",
        )

    before = counts()
    url = form_url(upload(browser, invoice_pdf({"48213": "48298"})))  # no other test uses it
    assert browser.get(url).status_code == 200
    assert browser.get("/").status_code == 200  # gone elsewhere without saving
    assert counts() == before
    number = int(url.split("/")[2])
    assert query(client, "SELECT count(*) FROM stays WHERE invoice_id = %s", (number,)) == [(0,)]
