"""Temporary start page, so the frame can be seen before real pages exist.

Removed by add-dashboard, which takes over "/".
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Request

from rollcall.invoices.routes import UPLOAD_URL
from rollcall.views.start import StartPage
from rollcall.web import NavItem, render

router = APIRouter()
NAV_ITEM = NavItem("Home", "/")


@router.get("/")
def start_page(request: Request):
    page = StartPage(now=datetime.now(UTC), upload_url=UPLOAD_URL)
    return render(request, "start.html", {"page": page})
