"""Where uploaded invoice PDFs are kept (add-pdf-prefill design.md decision 4).

Each file is named by its sha256: DATA_DIR/invoices/<first 2 hex>/<sha256>.pdf. The same bytes
are stored once, and the name on disk is never chosen by whoever uploaded the file. A file is
written to a temporary file beside it and moved into place, so nobody ever reads half a file,
and two uploads of the same file at once both end with the one complete copy.
"""

import hashlib
import os
import re
import tempfile
import unicodedata
from pathlib import Path

SHA256 = re.compile(r"[0-9a-f]{64}")
NAME_MAX = 200
FALLBACK_NAME = "invoice.pdf"  # the table refuses an empty name


def invoice_path(data_dir: Path, sha256: str) -> Path:
    if not SHA256.fullmatch(sha256):
        raise ValueError("not a sha256")
    return data_dir / "invoices" / sha256[:2] / f"{sha256}.pdf"


def store_pdf(data_dir: Path, pdf: bytes) -> str:
    """Keep the file if it isn't kept already, and return its sha256."""
    sha256 = hashlib.sha256(pdf).hexdigest()
    path = invoice_path(data_dir, sha256)
    if path.exists():
        return sha256
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".upload-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(pdf)
            file.flush()
            os.fsync(file.fileno())
        # Atomic. A second upload of the same bytes at once replaces like with like.
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    _sync_folder(path.parent)
    return sha256


def _sync_folder(folder: Path) -> None:
    """Make the new name itself survive a crash."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def clean_filename(name: str) -> str:
    """The uploaded file's name as shown to staff: no folders (Windows or not), no control or
    invisible formatting characters such as a right-to-left override, at most 200 characters."""
    name = re.split(r"[/\\]", name)[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf"))
    name = name.strip()[:NAME_MAX].rstrip()
    return FALLBACK_NAME if name in ("", ".", "..") else name
