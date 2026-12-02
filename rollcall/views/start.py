"""The temporary Home page's data, until add-dashboard takes over "/".

It says Rollcall is running and, once uploads work (add-pdf-prefill), has the "Start from an
invoice" card the dashboard will have.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class StartPage:
    now: datetime  # UTC; shown in the shop's time
    upload_url: str | None = None  # the upload card's target; None: no card
    upload_error: str | None = None  # why the last upload was refused
