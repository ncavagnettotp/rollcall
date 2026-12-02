"""All SQL for uploaded invoices (add-pdf-prefill design.md decisions 2 and 4)."""

from dataclasses import dataclass

import psycopg
from psycopg.types.json import Jsonb

from rollcall.inventory import rules
from rollcall.inventory.pages import set_title
from rollcall.invoices.files import clean_filename
from rollcall.invoices.reading import ReadInvoice

# How alike two names must be (pg_trgm similarity, 0 to 1) for a customer to be suggested. Tuned
# by tests/test_customer_suggestions.py: the names that must be suggested score 0.62 and up, the
# names that must not 0.30 and below.
SIMILAR_NAME = 0.45
MOST_SUGGESTIONS = 5


def save_invoice(
    conn: psycopg.Connection,
    *,
    sha256: str,
    filename: str,
    size_bytes: int,
    pages: int,
    read: ReadInvoice,
    reader: int,
    by: int,
) -> int:
    """The invoice row for this file, made on its first upload; returns its id.

    The same file uploaded again keeps its row, its first name and its first uploader. What was
    read is replaced only when this reader is newer than the one that read it before. Two saves
    of the same file at once both get the one row: the second waits for the first to commit.
    """
    found = conn.execute(
        "INSERT INTO invoices (sha256, filename, size_bytes, pages, read_values, reader,"
        " uploaded_by) VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (sha256) DO UPDATE"
        " SET read_values = EXCLUDED.read_values, reader = EXCLUDED.reader"
        " WHERE invoices.reader < EXCLUDED.reader"
        " RETURNING id",
        (sha256, clean_filename(filename), size_bytes, pages, Jsonb(read.to_json()), reader, by),
    ).fetchone()
    if found is None:  # already saved, and read by a reader at least as new
        found = conn.execute("SELECT id FROM invoices WHERE sha256 = %s", (sha256,)).fetchone()
    return found[0]


def read_invoice(conn: psycopg.Connection, invoice_id: int) -> tuple[str, ReadInvoice] | None:
    """The invoice's file name and what was read from it, or None when there is no such
    invoice."""
    found = conn.execute(
        "SELECT filename, read_values FROM invoices WHERE id = %s", (invoice_id,)
    ).fetchone()
    return None if found is None else (found[0], ReadInvoice.from_json(found[1]))


def invoice_file(conn: psycopg.Connection, invoice_id: int) -> tuple[str, str] | None:
    """The invoice's sha256 (which names its file) and its shown name, or None when there is no
    such invoice."""
    return conn.execute(
        "SELECT sha256, filename FROM invoices WHERE id = %s", (invoice_id,)
    ).fetchone()


# --- customer suggestions (decision 6) ----------------------------------------------------------


@dataclass(frozen=True)
class Suggestion:
    id: int
    name: str
    phones: tuple[str, ...]
    archived: bool
    exact: bool  # the same phone, email or name; otherwise only a similar name


def suggest_customers(conn: psycopg.Connection, read: ReadInvoice) -> list[Suggestion]:
    """At most five customers, archived ones too, who may be the invoice's customer: the same
    phone, email or name (exact), or a similar name. Exact ones first, then the most similar.

    Trigram similarity compares the words of a name in any order, so "Kowalczyk Renata" (read
    without a comma, first and last swapped) is as close to Renata Kowalczyk as the name itself.
    """
    first = " ".join(read.customer.first_name.split())
    last = " ".join(read.customer.last_name.split())
    phone = rules.parse_phone(read.customer.phone)
    digits = rules.phone_digits((phone,)).split() if phone else []
    rows = conn.execute(
        "SELECT id, first_name || ' ' || last_name, phones, archived_at IS NOT NULL, exact"
        " FROM (SELECT *,"
        "   string_to_array(phone_digits, ' ') && %(digits)s::text[]"
        "   OR coalesce(lower(email) = lower(%(email)s), false)"
        "   OR (lower(first_name) = lower(%(first)s) AND lower(last_name) = lower(%(last)s))"
        "     AS exact,"
        "   CASE WHEN %(name)s = '' THEN 0"
        "     ELSE similarity(lower(first_name || ' ' || last_name), lower(%(name)s)) END AS score"
        "   FROM customers) c"
        " WHERE exact OR score >= %(threshold)s"
        " ORDER BY exact DESC, score DESC, last_name, first_name, id"
        " LIMIT %(limit)s",
        {
            "digits": digits,
            "email": read.customer.email.strip(),
            "first": first,
            "last": last,
            "name": f"{first} {last}".strip(),
            "threshold": SIMILAR_NAME,
            "limit": MOST_SUGGESTIONS,
        },
    ).fetchall()
    return [Suggestion(*row[:2], tuple(row[2]), *row[3:]) for row in rows]


@dataclass(frozen=True)
class CheckedOutSet:
    id: int
    name: str
    matches_invoice: bool  # the invoice's front size is one of its sizes, or the same VIN


def checked_out_sets(
    conn: psycopg.Connection, customer_ids: list[int], read: ReadInvoice
) -> dict[int, list[CheckedOutSet]]:
    """Each customer's sets that are checked out and not archived, which the invoice could check
    in instead of adding a new set: the ones matching the invoice first, then the latest
    checked out. Customers with none are left out."""
    rows = conn.execute(
        "SELECT s.customer_id, s.id, s.front_size, s.rear_size, s.brand_model,"
        "   coalesce(%(size)s = ANY(string_to_array(s.size_digits, ' ')), false)"
        "   OR coalesce(s.vin = %(vin)s, false) AS matches"
        " FROM tire_sets s"
        " WHERE s.customer_id = ANY(%(ids)s) AND s.archived_at IS NULL"
        "   AND NOT EXISTS (SELECT FROM stays WHERE tire_set_id = s.id AND checked_out_on IS NULL)"
        " ORDER BY s.customer_id, matches DESC,"
        "   (SELECT max(checked_out_at) FROM stays WHERE tire_set_id = s.id) DESC NULLS LAST,"
        "   s.id DESC",
        {
            "ids": customer_ids,
            "size": rules.size_digits(read.tire_set.front_size) or None,
            "vin": read.tire_set.vin.strip().upper() or None,
        },
    ).fetchall()
    found: dict[int, list[CheckedOutSet]] = {}
    for customer_id, set_id, front, rear, brand_model, matches in rows:
        found.setdefault(customer_id, []).append(
            CheckedOutSet(set_id, set_title(front, rear, brand_model), matches)
        )
    return found
