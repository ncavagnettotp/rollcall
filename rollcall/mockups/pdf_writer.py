"""A tiny PDF writer for invented invoices: the gallery's sample invoice
(scripts/make_sample_invoice.py) and the synthetic invoices the tests read.

Text in Helvetica or Helvetica-Bold and horizontal rules, on US letter pages, written by hand
with no library. The same input always gives the same bytes, so the committed sample can be
checked against the script. Never feed it anything copied from a real invoice.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

PAGE_WIDTH, PAGE_HEIGHT = 612, 792  # US letter, in points
LEFT, RIGHT = 48, 564


@dataclass(frozen=True)
class Text:
    x: float
    y: float  # counts up from the bottom of the page
    size: float
    bold: bool
    text: str  # must fit Latin-1 (the fonts use WinAnsi encoding)


@dataclass(frozen=True)
class Rule:
    """A horizontal line across the page."""

    y: float
    width: float  # line width
    left: float = LEFT
    right: float = RIGHT


@dataclass(frozen=True)
class Page:
    texts: Sequence[Text]
    rules: Sequence[Rule] = field(default_factory=tuple)


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _content(page: Page) -> bytes:
    lines = [f"{r.width} w {r.left} {r.y} m {r.right} {r.y} l S" for r in page.rules]
    for t in page.texts:
        font = "F2" if t.bold else "F1"
        lines.append(f"BT /{font} {t.size} Tf {t.x} {t.y} Td ({_escape(t.text)}) Tj ET")
    return "\n".join(lines).encode("latin-1")


def write_pdf(
    pages: Sequence[Page],
    *,
    title: str = "Sample invoice",
    producer: str = "Rollcall make_sample_invoice.py",
) -> bytes:
    """The whole PDF file.

    Objects: 1 catalog, 2 page tree, then one page object per page, the two fonts, one content
    stream per page and the document info. With one page this is the order the sample invoice
    has always had (page 3, fonts 4 and 5, content 6, info 7), so its bytes don't change.
    """
    n = len(pages)
    first_page, regular, bold = 3, 3 + n, 4 + n
    first_content = 5 + n
    info = first_content + n
    kids = " ".join(f"{first_page + i} 0 R" for i in range(n))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode(),
    ]
    for i in range(n):
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 {regular} 0 R /F2 {bold} 0 R >> >> "
                f"/Contents {first_content + i} 0 R >>"
            ).encode()
        )
    objects += [
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    for page in pages:
        content = _content(page)
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objects.append(f"<< /Title ({_escape(title)}) /Producer ({_escape(producer)}) >>".encode())

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\n" % (len(objects) + 1, info)
    out += b"startxref\n%d\n%%%%EOF\n" % xref_at
    return bytes(out)
