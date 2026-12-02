"""The small PDF writer behind the gallery's sample invoice and the synthetic test invoices
(add-pdf-prefill design.md decision 11). The one-page case is also checked byte for byte by
test_mockups.py::test_committed_sample_invoice_is_what_the_script_makes."""

import re

from rollcall.mockups.pdf_writer import Page, Rule, Text, write_pdf


def objects(pdf: bytes) -> dict[int, bytes]:
    return {
        int(number): body
        for number, body in re.findall(rb"(\d+) 0 obj\n(.*?)\nendobj\n", pdf, flags=re.S)
    }


def test_two_pages_in_order():
    pdf = write_pdf(
        [
            Page([Text(48, 700, 10, False, "First page")], rules=[Rule(690, 0.5)]),
            Page([Text(48, 700, 10, True, "Second page")]),
        ]
    )
    assert pdf.startswith(b"%PDF-1.4\n")
    assert pdf.endswith(b"%%EOF\n")
    found = objects(pdf)
    assert b"/Type /Pages /Kids [3 0 R 4 0 R] /Count 2" in found[2]
    # each page points at its own content stream, which holds its own text
    first = int(re.search(rb"/Contents (\d+) 0 R", found[3]).group(1))
    second = int(re.search(rb"/Contents (\d+) 0 R", found[4]).group(1))
    assert b"(First page) Tj" in found[first]
    assert b"0.5 w 48 690 m 564 690 l S" in found[first]
    assert b"/F2 10 Tf" in found[second] and b"(Second page) Tj" in found[second]


def test_cross_reference_table_points_at_every_object():
    pdf = write_pdf([Page([Text(48, 700, 10, False, "a")]), Page([]), Page([])])
    xref_at = int(re.search(rb"startxref\n(\d+)\n", pdf).group(1))
    table = pdf[xref_at:].split(b"trailer")[0].splitlines()
    assert table[0] == b"xref"
    count = int(table[1].split()[1])
    entries = table[3 : 2 + count]
    assert len(entries) == count - 1 == len(objects(pdf))
    for number, entry in enumerate(entries, start=1):
        offset = int(entry.split()[0])
        assert pdf[offset:].startswith(b"%d 0 obj\n" % number)


def test_text_is_escaped():
    pdf = write_pdf([Page([Text(48, 700, 10, False, r"Lugs (Y) \ Inês")])])
    assert rb"(Lugs \(Y\) \\ In" in pdf
    assert "Inês".encode("latin-1") in pdf


def test_same_input_same_bytes():
    pages = [Page([Text(48, 700, 10, False, "Same")])]
    assert write_pdf(pages) == write_pdf(pages)
