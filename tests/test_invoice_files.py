"""The invoice file store (add-pdf-prefill design.md decision 4): files named by their sha256
under DATA_DIR/invoices/, written so a reader never sees half a file."""

import hashlib
import os
import threading

import pytest

from rollcall.invoices import files
from rollcall.invoices.files import clean_filename, invoice_path, store_pdf
from tests.invoice_pdfs import invoice_pdf

PDF = invoice_pdf()
SHA = hashlib.sha256(PDF).hexdigest()


def everything_under(folder) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_a_file_is_stored_under_its_hash_with_the_same_bytes(tmp_path):
    assert store_pdf(tmp_path, PDF) == SHA
    path = tmp_path / "invoices" / SHA[:2] / f"{SHA}.pdf"
    assert invoice_path(tmp_path, SHA) == path
    assert path.read_bytes() == PDF
    assert everything_under(tmp_path) == [f"invoices/{SHA[:2]}/{SHA}.pdf"]


def test_storing_it_twice_keeps_one_file_and_leaves_it_alone(tmp_path):
    store_pdf(tmp_path, PDF)
    before = os.stat(invoice_path(tmp_path, SHA))
    assert store_pdf(tmp_path, PDF) == SHA
    after = os.stat(invoice_path(tmp_path, SHA))
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert len(everything_under(tmp_path)) == 1


def test_different_files_are_kept_apart(tmp_path):
    other = invoice_pdf({"48213": "48214"})
    store_pdf(tmp_path, PDF)
    other_sha = store_pdf(tmp_path, other)
    assert other_sha != SHA
    assert invoice_path(tmp_path, other_sha).read_bytes() == other
    assert len(everything_under(tmp_path)) == 2


def test_two_threads_storing_the_same_bytes_leave_one_complete_file(tmp_path):
    start = threading.Barrier(8)
    results, errors = [], []

    def upload():
        start.wait()
        try:
            results.append(store_pdf(tmp_path, PDF))
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=upload) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert results == [SHA] * 8
    assert everything_under(tmp_path) == [f"invoices/{SHA[:2]}/{SHA}.pdf"]
    assert invoice_path(tmp_path, SHA).read_bytes() == PDF


def test_a_failed_write_leaves_no_temporary_file(tmp_path, monkeypatch):
    def broken_fsync(fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(files.os, "fsync", broken_fsync)
    with pytest.raises(OSError):
        store_pdf(tmp_path, PDF)
    assert everything_under(tmp_path) == []


@pytest.mark.parametrize(
    "sha256", ["", "../" + SHA[3:], SHA.upper(), SHA[:63], SHA + "0", "/" + SHA[1:]]
)
def test_only_a_real_hash_makes_a_path(tmp_path, sha256):
    with pytest.raises(ValueError):
        invoice_path(tmp_path, sha256)


@pytest.mark.parametrize(
    ("name", "cleaned"),
    [
        ("Invoice 900123.pdf", "Invoice 900123.pdf"),
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\front desk\\Downloads\\Invoice 900123.pdf", "Invoice 900123.pdf"),
        ("Invoice\x00 900123\r\n.pdf", "Invoice 900123.pdf"),
        ("Invoice\u202efdp.exe", "Invoicefdp.exe"),  # right-to-left override
        ("Facture é 900123.pdf", "Facture é 900123.pdf"),
        ("  Invoice.pdf  ", "Invoice.pdf"),
        ("x" * 300 + ".pdf", "x" * 200),
        ("", "invoice.pdf"),
        ("   ", "invoice.pdf"),
        ("..", "invoice.pdf"),
        ("folder/", "invoice.pdf"),
        ("\x01\x02", "invoice.pdf"),
    ],
)
def test_file_names_are_cleaned(name, cleaned):
    assert clean_filename(name) == cleaned


def test_a_cleaned_name_is_never_over_200_characters():
    assert len(clean_filename("é" * 500)) == 200
    assert clean_filename("x" * 198 + " y") == "x" * 198 + " y"  # exactly 200: kept whole
    assert not clean_filename("x" * 199 + " " + "y" * 5).endswith(" ")
