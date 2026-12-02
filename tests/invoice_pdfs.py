"""Synthetic invoices for the tests: the gallery's sample invoice (scripts/make_sample_invoice.py),
changed line by line. Every value is invented; never copy anything from a real invoice here.

    invoice_pdf()                                  the sample, unchanged
    invoice_pdf({"Invoice Date": None})            a line removed (matched by its whole text)
    invoice_pdf({"48213": "48214"})                a line's text replaced
    invoice_pdf(add=[Text(48, 300, 10, False, "Appointment 11/20/2026")])
    invoice_pdf(split_below=490)                   lines under y=490 moved onto a second page
"""

import runpy
from dataclasses import replace
from pathlib import Path

from rollcall.mockups.pdf_writer import Page, Rule, Text, write_pdf

SCRIPT = runpy.run_path(str(Path(__file__).parent.parent / "scripts" / "make_sample_invoice.py"))
LINES = [Text(*line) for line in SCRIPT["TEXT"]]
RULES = [Rule(y, width) for y, width in SCRIPT["RULES"]]
FOOTER_Y = 48  # the export time and "Page 1 of 1" line at the bottom of every page
FOOTER = "11/18/2026 4:12 PM Invoice #900123 Page {page} of {pages}"

NOTES_LINE = next(line.text for line in LINES if "Notes__" in line.text)


def notes(text: str, accessories: str = "Lugs Y  Center caps Y / N  Center rings N") -> dict:
    """A change that replaces the storage section's accessories and notes line."""
    return {NOTES_LINE: f"{accessories}  Notes__{text}"}


def invoice_pdf(
    changes: dict[str, str | None] | None = None,
    *,
    add: list[Text] = (),
    split_below: float | None = None,
) -> bytes:
    changes = changes or {}
    unknown = set(changes) - {line.text for line in LINES}
    assert not unknown, f"no such line on the sample invoice: {unknown}"
    lines = []
    for line in LINES:
        if line.y == FOOTER_Y:
            continue  # each page gets its own footer below
        text = changes.get(line.text, line.text)
        if text is not None:
            lines.append(replace(line, text=text))
    lines += add

    if split_below is None:
        pages = [lines]
    else:
        # Page 2 starts at the top: the moved lines keep their order and spacing.
        shift = 740 - max(line.y for line in lines if line.y < split_below)
        pages = [
            [line for line in lines if line.y >= split_below],
            [replace(line, y=line.y + shift) for line in lines if line.y < split_below],
        ]
    count = len(pages)
    return write_pdf(
        [
            Page(
                [*texts, Text(48, FOOTER_Y, 8, False, FOOTER.format(page=n, pages=count))],
                rules=RULES if n == 1 else (),
            )
            for n, texts in enumerate(pages, start=1)
        ]
    )


def empty_pdf(pages: int = 1) -> bytes:
    """A PDF with no text at all, like a scan."""
    return write_pdf([Page([]) for _ in range(pages)])
