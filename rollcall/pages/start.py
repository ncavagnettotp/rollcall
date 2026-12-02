"""Temporary start page, so the frame can be seen before real pages exist.

Removed by add-dashboard, which takes over "/".
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Request

from rollcall.views.start import StartPage
from rollcall.web import NavItem, render

router = APIRouter()
NAV_ITEM = NavItem("Home", "/")


@router.get("/")
def start_page(request: Request):
    # The upload card appears once its route exists (add-pdf-prefill task 4.1).
    return render(request, "start.html", {"page": StartPage(now=datetime.now(UTC))})
