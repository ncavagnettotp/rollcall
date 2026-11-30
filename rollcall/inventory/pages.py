"""Page data built from store rows, shared by the customer view, the tire set page and search:
a set's name and status, its line in a list, and history lines (design.md decisions 6 and 10)."""

from rollcall.inventory.history import describe
from rollcall.inventory.store import HistoryRow, SetRow
from rollcall.views.customer import Change, SetSummary
from rollcall.views.shared import Action, Link
from rollcall.views.tire_set import Status


def set_url(tire_set_id: int) -> str:
    return f"/sets/{tire_set_id}"


def customer_url(customer_id: int) -> str:
    return f"/customers/{customer_id}"


def set_title(front_size: str, rear_size: str | None, brand_model: str | None) -> str:
    """A set's name: its size or sizes and its brand and model, e.g. "225/60R17 Bridgestone
    Alenza" or "275/35R21 and 315/30R21 Pirelli P Zero"."""
    sizes = f"{front_size} and {rear_size}" if rear_size else front_size
    return f"{sizes} {brand_model}" if brand_model else sizes


def status_of(row: SetRow) -> Status:
    if row.archived_on is not None:
        return Status.ARCHIVED
    return Status.IN_SHOP if row.checked_in_on is not None else Status.OUT


def set_action(row: SetRow, *, customer_archived: bool, back: str) -> Action | None:
    """Check out (posting back to the page it was pressed on) or Check in; none while the set
    or its customer is archived."""
    status = status_of(row)
    if customer_archived or status is Status.ARCHIVED:
        return None
    if status is Status.IN_SHOP:
        url = f"{set_url(row.id)}/check-out"
        return Action("Check out", url, post=True, kind="secondary", fields=(("back", back),))
    return Action("Check in", f"{set_url(row.id)}/check-in", kind="secondary")


def set_summary(row: SetRow, *, customer_archived: bool, back: str) -> SetSummary:
    status = status_of(row)
    since = {
        Status.IN_SHOP: row.checked_in_on,
        Status.OUT: row.last_checked_out_on,
        Status.ARCHIVED: row.archived_on,
    }[status]
    return SetSummary(
        title=set_title(row.front_size, row.rear_size, row.brand_model),
        url=set_url(row.id),
        status=status,
        in_too_long=row.in_too_long,
        location=row.location,
        since=since,
        ro_number=row.ro_number,
        vehicle=row.vehicle,
        action=set_action(row, customer_archived=customer_archived, back=back),
    )


def change(row: HistoryRow) -> Change:
    link = None
    if row.tire_set_id is not None:
        title = set_title(row.front_size, row.rear_size, row.brand_model)
        link = Link(title, set_url(row.tire_set_id))
    return Change(row.at, row.by, describe(row.action, row.detail), link)
