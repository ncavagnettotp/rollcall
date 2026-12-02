"""Opening a stored invoice (spec pdf-prefill: Keeping invoices, "Opening a stored invoice";
add-pdf-prefill design.md decision 4): exactly as uploaded, only for signed-in staff, and
shown inside Rollcall's own pages but no one else's."""

import hashlib

import pytest

from rollcall.invoices.files import invoice_path
from rollcall.invoices.routes import inline_disposition
from tests.invoice_pdfs import invoice_pdf
from tests.test_invoice_upload import form_url, upload


@pytest.fixture
def dana(make_account):
    return make_account("Dana Whitfield")


@pytest.fixture
def browser(signed_in_client, dana):
    return signed_in_client(dana)


def pdf_url(browser, pdf: bytes, filename="invoice-900123.pdf") -> str:
    return form_url(upload(browser, pdf, filename=filename)).removesuffix("/new-set") + ".pdf"


def test_the_invoice_opens_exactly_as_uploaded(browser):
    pdf = invoice_pdf({"48213": "48297"})  # a file no other test uploads, so its name is ours
    response = browser.get(pdf_url(browser, pdf))
    assert response.status_code == 200
    assert response.content == pdf
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'inline; filename="invoice-900123.pdf"'


def test_the_shown_name_is_the_cleaned_one(browser):
    pdf = invoice_pdf({"48213": "48296"})
    url = pdf_url(browser, pdf, filename="C:\\Downloads\\Facture é 900123.pdf")
    disposition = browser.get(url).headers["content-disposition"]
    assert disposition == "inline; filename*=utf-8''Facture%20%C3%A9%20900123.pdf"


@pytest.mark.parametrize(
    ("name", "header"),
    [
        ("invoice-900123.pdf", 'inline; filename="invoice-900123.pdf"'),
        ('a"b.pdf', "inline; filename*=utf-8''a%22b.pdf"),
        ("a\\b.pdf", "inline; filename*=utf-8''a%5Cb.pdf"),
        ("a;b c.pdf", 'inline; filename="a;b c.pdf"'),
        ("é.pdf", "inline; filename*=utf-8''%C3%A9.pdf"),
    ],
)
def test_nothing_in_a_name_can_end_the_header_value(name, header):
    """Browsers send a quote in a file name as %22, but another client may send it as it is."""
    assert inline_disposition(name) == header


def test_it_may_be_shown_inside_rollcalls_pages_only(browser):
    response = browser.get(pdf_url(browser, invoice_pdf()))
    policy = response.headers["content-security-policy"]
    assert "frame-ancestors 'self'" in policy
    assert "frame-ancestors 'none'" not in policy
    assert response.headers["x-content-type-options"] == "nosniff"


def test_the_form_beside_it_shows_this_file(browser):
    url = form_url(upload(browser, invoice_pdf()))
    pdf = url.removesuffix("/new-set") + ".pdf"
    assert f'<iframe src="{pdf}"' in browser.get(url).text
    assert browser.get(pdf).status_code == 200


def test_signed_out_it_is_sent_to_sign_in(browser, new_browser):
    url = pdf_url(browser, invoice_pdf())
    response = new_browser().get(url, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/sign-in?next=" + url.replace("/", "%2F")


def test_an_unknown_invoice_is_not_found(browser):
    response = browser.get("/invoices/999999999.pdf")
    assert response.status_code == 404
    assert "Page not found" in response.text


def test_a_file_missing_from_the_volume_is_not_found(browser, client):
    pdf = invoice_pdf({"48213": "48295"})
    url = pdf_url(browser, pdf)
    data_dir = client.app.state.settings.data_dir
    invoice_path(data_dir, hashlib.sha256(pdf).hexdigest()).unlink()
    response = browser.get(url)
    assert response.status_code == 404
    assert "Page not found" in response.text
