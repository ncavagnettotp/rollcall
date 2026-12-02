"""All SQL for uploaded invoices (add-pdf-prefill design.md decisions 2 and 4)."""

import psycopg
from psycopg.types.json import Jsonb

from rollcall.invoices.files import clean_filename
from rollcall.invoices.reading import ReadInvoice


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
