"""Reading a Protractor invoice into suggested form values (spec pdf-prefill: Values read from an
invoice; add-pdf-prefill design.md decisions 5 and 7).

Two steps: `extract_text` turns PDF bytes into pypdf's layout text (label and value stay on one
line), and `read_text` reads that text with plain string rules. Only the labeled header fields
and the tire storage section are read. Anything not found, or found twice with different values,
is left blank for staff, and the check-in date is never guessed. Nothing here validates: the
form's own rules do that when staff save, so a value read slightly wrong is shown, not dropped.
The layout knowledge comes from openspec/changes/plan-rollcall-rewrite/v1-lessons.md §1.
"""

import io
import re
from dataclasses import asdict, dataclass, field
from datetime import date

from pypdf import PdfReader

from rollcall.inventory import rules
from rollcall.views.tire_set import CheckInInput, CustomerInput, TireSetInput

# Bump when the reading rules change, so a stored invoice is read again on its next upload.
READER_VERSION = 1

NO_TEXT = (
    "Rollcall couldn't read any text in this PDF. Fill in the form from the invoice beside it."
)
NO_STORAGE = (
    "No tire storage found on this invoice. Fill in the tires from the invoice beside the form."
)
NO_DATE = "No invoice date found. Enter the check-in date."


MAX_PAGES = 50
MAX_TEXT = 1_000_000  # characters of extracted text; an invoice has a few thousand

NOT_A_PDF = "This file isn't a PDF. Choose the invoice PDF exported from Protractor."
PASSWORD_PROTECTED = (
    "This PDF is password-protected. Export it again from Protractor without a password."
)
TOO_MANY_PAGES = "This PDF has more than 50 pages. Export the invoice on its own and try again."
DAMAGED = "Rollcall couldn't open this PDF. Export it again from Protractor and try again."


class UnreadablePdf(ValueError):
    """The upload is refused; the message tells staff what to do."""


@dataclass(frozen=True)
class ExtractedText:
    text: str  # every page's layout text, joined by newlines
    pages: int


def extract_text(pdf: bytes) -> ExtractedText:
    """The PDF's text, laid out as on the page. Refuses, with UnreadablePdf, anything that is
    not a PDF (by its first bytes, whatever its name or type), needs a password to open, has no
    pages or more than 50, can't be read, or holds more text than any invoice would. A PDF
    locked only against printing or changes opens without a password, so it is read."""
    if not pdf.startswith(b"%PDF-"):
        raise UnreadablePdf(NOT_A_PDF)
    try:
        reader = PdfReader(io.BytesIO(pdf), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise UnreadablePdf(PASSWORD_PROTECTED)
        count = len(reader.pages)
        if count > MAX_PAGES:
            raise UnreadablePdf(TOO_MANY_PAGES)
        if count == 0:
            raise UnreadablePdf(DAMAGED)
        pages, size = [], 0
        for page in reader.pages:
            text = page.extract_text(extraction_mode="layout") or ""
            size += len(text)
            if size > MAX_TEXT:
                raise UnreadablePdf(DAMAGED)
            pages.append(text)
    except UnreadablePdf:
        raise
    except Exception:  # anything pypdf trips over: a damaged or hostile file
        raise UnreadablePdf(DAMAGED) from None
    return ExtractedText("\n".join(pages), count)


@dataclass(frozen=True)
class ReadInvoice:
    """What was read: text exactly as the forms take it, plus what staff should know."""

    invoice_number: str = ""
    customer: CustomerInput = field(default_factory=lambda: CustomerInput("", "", "", ""))
    tire_set: TireSetInput = field(default_factory=TireSetInput)
    check_in: CheckInInput = field(default_factory=lambda: CheckInInput(""))
    messages: tuple[str, ...] = ()

    def to_json(self) -> dict:
        return asdict(self) | {"messages": list(self.messages)}

    @classmethod
    def from_json(cls, data: dict) -> "ReadInvoice":
        return cls(
            invoice_number=data["invoice_number"],
            customer=CustomerInput(**data["customer"]),
            tire_set=TireSetInput(**data["tire_set"]),
            check_in=CheckInInput(**data["check_in"]),
            messages=tuple(data["messages"]),
        )


# --- the layout ---------------------------------------------------------------------------------

# Every page ends with "<export time> Invoice #<n> Page 1 of 2": dropped before anything else, so
# it never counts as a date and never interrupts a section that runs onto the next page.
FOOTER = re.compile(r"\bPage\s+\d+\s+of\s+\d+\s*$", re.I)
STORAGE_HEADING = re.compile(
    r"^\s*(?:Seasonal\s+Tire\s+Storage|Tire\s*(?:&|and)\s*Wheel\s+Storage|Wheel\s+Storage)\b", re.I
)
# What follows the storage section: the next service, the storage charge line ("Storage $99.99"),
# the totals or the legal text; or a line of underscores (an empty form field), which the shop's
# invoices print between the notes and the legal text.
SECTION_END = re.compile(
    r"^\s*(?:TPMS\s+Sensor|Mount,\s+Install|Alignment\s+Inspection|Lifetime\s+Alignment"
    r"|Total\s+Parts|Tire\s+Protection\s+Plan|Customer\s+acknowledges|Customer\s+is\s+solely"
    r"|I\s+hereby\s+authorize|Inspection\s*$|Service\s*$|Storage\s+\$|Sub\s+\$"
    r"|\S*_{5,}\s*$)",
    re.I,
)
# The legal text can also start in the middle of a line.
LEGAL = re.compile(r"Customer\s+acknowledges|Customer\s+is\s+solely|I\s+hereby\s+authorize", re.I)
# A label's value runs to the next gap of two or more spaces (the next column) or the line end.
VALUE = r"[ \t]*:?[ \t]+(?P<value>\S(?:.*?\S)?)(?=\s{2,}|$)"
# The customer's block under "Bill To" ends where the shop's column starts, far to the right.
COLUMN_GAP = re.compile(r"\s{8,}")
PHONE = re.compile(r"\(?\d{3}\)?[\s.-]*\d{3}[\s.-]*\d{4}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
VIN = re.compile(r"[A-HJ-NPR-Z0-9]{17}", re.I)
# A size as advisors type it: 225/60R17, 245/45ZR19, LT265/70R17, 35x12.50R20, or 225 60 17.
SIZE = re.compile(
    r"(?<![\w/.])(?:(?:P|LT)?\d{3}\s?/\s?\d{2}\s?Z?R\s?\d{2}"
    r"|(?:P|LT)?\d{3}[ -]\d{2}[ -](?:Z?R ?)?\d{2}"
    r"|(?:LT)?\d{2}(?:\.\d)?\s?X\s?\d{1,2}(?:\.\d{1,2})?\s?Z?R\s?\d{2})(?![\w/])",
    re.I,
)
WHEEL_WORDS = re.compile(r"\b(?:wheels?|rims?|alloys?)\b", re.I)
NO_WHEELS = re.compile(r"\b(?:no|without)\s+(?:wheels?|rims?)\b", re.I)
TIRES_ONLY = re.compile(r"\btires?\s+only\b", re.I)
ACCESSORIES = {"lug_nuts": "Lugs", "center_caps": "Center caps", "centering_rings": "Center rings"}
DATE_LABELS = ("Invoice Date", "Work Order Date", "Authorization Date")


def _label(label: str) -> re.Pattern:
    return re.compile(r"(?:^|\s{2,})" + label + VALUE, re.I)


BILL_TO = _label(r"Bill\s+To")
LABELS = {
    "vehicle": _label("Description"),
    "vin": _label("VIN"),
    "plate": _label(r"(?:License(?:\s+Plate)?|Plate)"),
    "invoice_number": _label(r"Invoice\s*#"),
    "ro_number": _label(r"Work\s+Order\s*#"),
} | {label: _label(label.replace(" ", r"\s+")) for label in DATE_LABELS}
# The customer's phone and email have their own labels on the shop's invoices; the first phone
# label that holds a phone wins, in this order.
PHONE_LABELS = [
    _label(label) for label in ("Cell", "Mobile", "Phone", "Home", r"Work(?!\s+Order)", "Tel")
]
EMAIL_LABEL = _label(r"E-?mail")


def _one(lines: list[str], pattern: re.Pattern) -> tuple[str, bool]:
    """The label's value and whether the label is there at all. A label found with two different
    values gives no value: staff type the right one."""
    values = {m["value"] for line in lines for m in pattern.finditer(line)}
    return (next(iter(values)) if len(values) == 1 else ""), bool(values)


# --- reading ------------------------------------------------------------------------------------


def read_text(text: str) -> ReadInvoice:
    lines = [line.rstrip() for line in text.splitlines() if not FOOTER.search(line)]
    if not any(line.strip() for line in lines):
        return ReadInvoice(messages=(NO_TEXT,))

    header_end = next(
        (
            i
            for i, line in enumerate(lines)
            if STORAGE_HEADING.match(line) or SECTION_END.match(line)
        ),
        len(lines),
    )
    header = lines[:header_end]
    found = {key: _one(header, pattern)[0] for key, pattern in LABELS.items()}
    vin = found["vin"].upper() if VIN.fullmatch(found["vin"]) else ""
    checked_in = _date(header)

    tires = _storage(lines)
    tire_set = TireSetInput(
        vehicle=found["vehicle"], vin=vin, plate=found["plate"], **(tires or {})
    )
    messages = []
    if not checked_in:
        messages.append(NO_DATE)
    if tires is None:
        messages.append(NO_STORAGE)
    return ReadInvoice(
        invoice_number=found["invoice_number"],
        customer=_customer(header),
        tire_set=tire_set,
        check_in=CheckInInput(checked_in, ro_number=found["ro_number"]),
        messages=tuple(messages),
    )


def _date(header: list[str]) -> str:
    """The first of the labeled dates that is there, as yyyy-mm-dd; never a guess."""
    for label in DATE_LABELS:
        value, present = _one(header, LABELS[label])
        if not present:
            continue
        # The date may be followed by a time: "11/18/2026 9:05 AM".
        if not (parts := DATE.match(value)) or value[parts.end() :][:1] not in ("", " "):
            return ""
        month, day, year = (int(part) for part in parts.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return ""
    return ""


def _customer(header: list[str]) -> CustomerInput:
    """The name after "Bill To"; the phone and email from their own labels ("Cell", "Email"), or
    else from the lines under Bill To. Only the left column of those lines counts: the shop's
    own address and phone may sit to the right on the same lines."""
    found = next(((i, m) for i, line in enumerate(header) if (m := BILL_TO.search(line))), None)
    if found is None:
        return CustomerInput("", "", "", "")
    index, bill_to = found
    column = bill_to.start("value")
    block = [COLUMN_GAP.split(header[index][column:])[0]]
    for line in header[index + 1 :]:
        if not line.strip() or line[:column].strip():
            break  # a blank line, or the next label at the left edge
        block.append(COLUMN_GAP.split(line[column:])[0])

    first, last = _name(block[0])
    labeled = [
        m["value"] for pattern in PHONE_LABELS for line in header for m in pattern.finditer(line)
    ]
    phones = (
        rules.parse_phone(m.group()) for text in labeled + block for m in PHONE.finditer(text)
    )
    phone = next((p for p in phones if p), "")
    labeled = [m["value"] for line in header for m in EMAIL_LABEL.finditer(line)]
    email = next((m.group() for text in labeled + block if (m := EMAIL.search(text))), "")
    return CustomerInput(first, last, phone, email)


def _name(bill_to: str) -> tuple[str, str]:
    """ "Last, First" when there is a comma; otherwise the last word is the last name."""
    if "," in bill_to:
        last, first = (part.strip() for part in bill_to.split(",", 1))
    else:
        *rest, last = bill_to.split() or [""]
        first = " ".join(rest)
    return first[: rules.NAME_MAX], last[: rules.NAME_MAX]


def _storage(lines: list[str]) -> dict[str, str] | None:
    """The tire fields read from the storage section, or None when there is no section."""
    start = next((i for i, line in enumerate(lines) if STORAGE_HEADING.match(line)), None)
    if start is None:
        return None
    section = []
    for line in lines[start + 1 :]:
        if SECTION_END.match(line) or STORAGE_HEADING.match(line):
            break
        section.append(line.strip())
    text = LEGAL.split(" ".join(section), maxsplit=1)[0]

    values = {key: _accessory(text, label) for key, label in ACCESSORIES.items()}
    notes = re.split(r"\bNotes?[_ :]*", text, maxsplit=1, flags=re.I)
    if len(notes) == 2:
        values |= _notes(notes[1])
    if TIRES_ONLY.search(lines[start]) or TIRES_ONLY.search(text):
        values |= {"on_wheels": "tires", "wheel_description": ""}
    return values


def _accessory(text: str, label: str) -> str:
    """A single Y or N is the advisor's answer; the untouched "Y / N", or two answers that
    disagree, stay unknown (never no)."""
    answers = {
        answer.upper()
        for answer, untouched in re.findall(
            r"\b" + label.replace(" ", r"\s+") + r"\s+([YN])\b(\s*/\s*[YN]\b)?", text, re.I
        )
        if not untouched
    }
    if len(answers) != 1:
        return "unknown"
    return "yes" if answers == {"Y"} else "no"


def _notes(notes: str) -> dict[str, str]:
    """Sizes, brand and model, and on wheels, from the advisor's free text, e.g.
    "225/60R17 Bridgestone Alenza on OEM alloys" or "Pirelli P Zero 275/35R21 and 315/30R21"."""
    notes = re.sub(r"\s*\$\d[\d,.]*", " ", notes)  # a charge printed on the same line
    sizes = [size for m in SIZE.finditer(notes) if (size := rules.parse_size(m.group()))]
    rest = SIZE.sub(" ", notes)
    values = {}
    if 1 <= len(sizes) <= 2:  # more than two: unclear which is which, so staff choose
        values["front_size"] = sizes[0]
        values["rear_size"] = sizes[1] if len(sizes) == 2 else ""
    wheels = re.search(r"\bon\s+(.+)$", rest, re.I)
    if NO_WHEELS.search(rest):
        pass  # "no wheels": not on wheels, but not said to be tires only either
    elif wheels and WHEEL_WORDS.search(wheels[1]):
        values["on_wheels"] = "wheels"
        values["wheel_description"] = _tidy(wheels[1])[: rules.TEXT_MAX]
        rest = rest[: wheels.start()]
    elif WHEEL_WORDS.search(rest):  # e.g. 'OEM 19" Wheels w/ Michelin tires': no description
        values["on_wheels"] = "wheels"
    values["brand_model"] = _tidy(re.sub(r"\band\b|[,&]", " ", rest, flags=re.I))[: rules.TEXT_MAX]
    return values


def _tidy(text: str) -> str:
    return " ".join(text.split()).strip(" .;:-")
