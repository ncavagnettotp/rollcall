"""Sample data for the temporary Home page (until add-dashboard takes over "/"): Rollcall is
running, and the "Start from an invoice" card (add-pdf-prefill)."""

from datetime import UTC, datetime

from rollcall.mockups.urls import page_url
from rollcall.views.start import StartPage

NOW = datetime(2026, 11, 18, 15, 5, tzinfo=UTC)
UPLOAD_TARGET = page_url("tire-set", "from-pdf")


def upload() -> dict:
    return {"page": StartPage(now=NOW, upload_url=UPLOAD_TARGET)}


def upload_error() -> dict:
    error = "This file isn't a PDF. Choose the invoice PDF exported from Protractor."
    return {"page": StartPage(now=NOW, upload_url=UPLOAD_TARGET, upload_error=error)}
