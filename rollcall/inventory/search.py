"""The search page (tire-inventory spec: Search, Search filters; design.md decision 7).

One box: every word typed must be found in the customer's name or phones, or in one of their
tire sets. A customer found by name or phone is listed with all their sets; otherwise with only
the sets that matched, and a count of the others.
"""

import re
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from rollcall.accounts import store as account_store
from rollcall.inventory import pages, store
from rollcall.inventory.store import SearchWord
from rollcall.views.search import Filter, FilterLink, Paging, SearchPage, SearchResult
from rollcall.views.shared import Action, Link, Message
from rollcall.views.tire_set import Status
from rollcall.web import NavItem, render

SEARCH_URL = "/search"
NAV_ITEM = NavItem("Search", SEARCH_URL)
TEMPLATE = "pages/search.html"
MAX_LENGTH = 100  # characters of the query; the rest is ignored
MAX_WORDS = 10
MIN_DIGITS = 3  # fewer digits than this are matched as text only
PER_PAGE = 20  # customers

# A word that reads like a size or a phone: digits, their punctuation, and only the letters a
# size has (P or LT before it, R or ZR or X inside). "225/60", "LT265/70R17", "35x12.50R20",
# "(555)", "014-2271". Not "jf2", which is the start of a VIN, not every 2 in every phone.
NUMBERISH = re.compile(r"(?:P|LT)?[\d/().+\-]*(?:(?:ZR|R|X)[\d/().+\-]*)*")

router = APIRouter()


def _word(typed: str) -> SearchWord:
    escaped = typed.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    digits = re.sub(r"\D", "", typed)
    numberish = NUMBERISH.fullmatch(typed.upper()) and len(digits) >= MIN_DIGITS
    return SearchWord(typed, f"%{escaped}%", digits if numberish else None)


def read_words(query: str) -> list[SearchWord]:
    """The query's words. A query of number-like parts only ("235 70 18", "(555) 014 2271") is
    one number: a size or phone typed with spaces."""
    parts = query.split()[:MAX_WORDS]
    if len(parts) > 1 and all(NUMBERISH.fullmatch(part.upper()) for part in parts):
        return [_word("".join(parts))]
    return [_word(part) for part in parts]


def search_url(query: str, choice: Filter) -> str:
    if not query and choice is Filter.ALL:
        return SEARCH_URL
    return f"{SEARCH_URL}?{urlencode({'q': query, 'filter': choice.value})}"


def filter_links(query: str, current: Filter) -> tuple[FilterLink, ...]:
    return tuple(
        FilterLink(choice, search_url(query, choice), choice is current) for choice in Filter
    )


def _in_name(word: SearchWord, customer: store.CustomerRow) -> bool:
    if word.text.lower() in customer.name.lower():
        return True
    phone_digits = "".join(re.sub(r"\D", "", phone) for phone in customer.phones)
    return bool(word.digits) and word.digits in phone_digits


def what_matched(fields: store.SearchedFields, words: list[SearchWord]) -> str | None:
    """The first of the set's fields (size, brand and model, vehicle, VIN, plate, RO, location)
    holding a word that isn't in the customer's name or phones, e.g. "size 225/60R17"."""
    for label, values in (
        ("size", fields.sizes),
        ("brand and model", (fields.brand_model,)),
        ("vehicle", (fields.vehicle,)),
        ("VIN", (fields.vin,)),
        ("plate", (fields.plate,)),
        ("RO", fields.ro_numbers),
        ("location", (fields.location,)),
    ):
        for value in values:
            if value is None:
                continue
            for word in words:
                by_digits = (
                    label == "size" and word.digits and word.digits in re.sub(r"\D", "", value)
                )
                if by_digits or (label != "size" and word.text.lower() in value.lower()):
                    return f"{label} {value}"
    return None


NOTES = {
    Filter.IN_SHOP: "Sets in the shop now. Longest first.",
    Filter.ARCHIVED: "Archived customers and archived tire sets: hidden everywhere else.",
}


def note(chosen: Filter, months: int) -> str | None:
    if chosen is Filter.TOO_LONG:
        length = "1 month" if months == 1 else f"{months} months"
        return f"In the shop longer than {length} (set in Admin settings). Longest first."
    return NOTES.get(chosen)


def allows(chosen: Filter, row: store.SetRow, customer: store.CustomerRow) -> bool:
    """Whether the filter lists this set (design.md decision 7)."""
    customer_archived = customer.archived_on is not None
    if chosen is Filter.ARCHIVED:
        return customer_archived or row.archived_on is not None
    if customer_archived or row.archived_on is not None:
        return False
    status = pages.status_of(row)
    return {
        Filter.ALL: True,
        Filter.IN_SHOP: status is Status.IN_SHOP,
        Filter.OUT: status is Status.OUT,
        Filter.TOO_LONG: row.in_too_long,
    }[chosen]


def page_number(asked: str) -> int:
    try:
        return max(1, int(asked))
    except ValueError:
        return 1


@router.get(SEARCH_URL)
async def search_page(request: Request):
    query = request.query_params.get("q", "").strip()[:MAX_LENGTH]
    try:
        chosen = Filter(request.query_params.get("filter", Filter.ALL.value))
    except ValueError:
        chosen = Filter.ALL
    words = read_words(query)
    searched = bool(words) or chosen is not Filter.ALL
    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    shop_timezone = request.app.state.settings.shop_timezone.key
    token = request.state.staff.session_token
    found = await run_in_threadpool(
        _search, request.app.state.pool, words, chosen, searched, shop_timezone, here, token
    )
    results, months, archived_matches, waiting = found

    paging = None
    shown = results
    if len(results) > PER_PAGE:
        pages_in_all = (len(results) + PER_PAGE - 1) // PER_PAGE
        number = min(page_number(request.query_params.get("page", "1")), pages_in_all)
        first = (number - 1) * PER_PAGE
        shown = results[first : first + PER_PAGE]
        base = search_url(query, chosen) if query or chosen is not Filter.ALL else SEARCH_URL
        joiner = "&" if "?" in base else "?"
        previous_url = None
        if number > 1:
            previous_url = base if number == 2 else f"{base}{joiner}page={number - 1}"
        next_url = f"{base}{joiner}page={number + 1}" if number < pages_in_all else None
        paging = Paging(first + 1, first + len(shown), previous_url, next_url)

    archived_match = None
    if archived_matches:
        label = "match" if archived_matches == 1 else "matches"
        archived_match = Link(
            f"Show {archived_matches} archived {label}", search_url(query, Filter.ARCHIVED)
        )
    page = SearchPage(
        title="Search",
        action_url=SEARCH_URL,
        query=query,
        filter=chosen,
        filters=filter_links(query, chosen),
        note=note(chosen, months),
        searched=searched,
        customers=len(results),
        sets=sum(len(result.sets) for result in results),
        results=tuple(shown),
        paging=paging,
        archived_match=archived_match,
        actions=(Action("New customer", "/customers/new"),),
        messages=tuple(Message(m["text"], m["kind"]) for m in waiting),
    )
    return render(request, TEMPLATE, {"page": page})


def _search(pool, words, chosen: Filter, searched, shop_timezone: str, here: str, token):
    """Every result (paging is the caller's), the "in too long" months, when nothing is found
    outside Archived how many customers Archived would find, and, given a session token, that
    browser's waiting messages (taken: shown once), e.g. after Check out in the results."""
    with pool.connection() as conn:
        months = store.too_long_months(conn)
        waiting = account_store.take_flash(conn, token) if token else []
        if not searched:
            return [], months, 0, waiting
        if words:
            by_name = store.customers_matching_by_name(conn, words)
            matching_sets = store.sets_matching(conn, words)
            ids = by_name | {customer for _, customer in matching_sets}
        else:
            by_name, matching_sets = None, []
            ids = store.all_customer_ids(conn)
        customers = store.customers_by_id(conn, sorted(ids), shop_timezone)
        sets = store.sets_of_customers(conn, sorted(ids), shop_timezone)
        matched_ids = {tire_set for tire_set, _ in matching_sets}
        fields = store.searched_fields(conn, sorted(matched_ids)) if words else {}

    def results_for(choice: Filter) -> list[SearchResult]:
        return _results(customers, sets, words, by_name, matched_ids, fields, choice, here)

    results = results_for(chosen)
    archived_matches = 0
    if not results and words and chosen is not Filter.ARCHIVED:
        archived_matches = len(results_for(Filter.ARCHIVED))
    return results, months, archived_matches, waiting


def _results(customers, sets, words, by_name, matched_ids, fields, chosen, here):
    """The customers the filter lists, in the filter's order, each with their listed sets."""
    by_customer: dict[int, list[store.SetRow]] = {}
    for row in sets:
        by_customer.setdefault(row.customer_id, []).append(row)
    longest_first = chosen in (Filter.IN_SHOP, Filter.TOO_LONG)

    def set_order(row: store.SetRow):
        if longest_first:
            return (row.checked_in_on, row.id)
        return (pages.set_title(row.front_size, row.rear_size, row.brand_model), row.id)

    found = []
    for customer in customers:  # by last name, first name, id
        archived = customer.archived_on is not None
        allowed = [row for row in by_customer.get(customer.id, []) if allows(chosen, row, customer)]
        whole = by_name is None or customer.id in by_name
        listed = allowed if whole else [row for row in allowed if row.id in matched_ids]
        # A customer with no listed set is a result only when found as a whole: under All (no
        # sets yet), or under Archived when they are archived (with no sets).
        without_sets = (
            archived if chosen is Filter.ARCHIVED else chosen is Filter.ALL and not archived
        )
        if not listed and not (whole and without_sets):
            continue
        listed.sort(key=set_order)
        matched = None
        if not whole:
            unexplained = [word for word in words if not _in_name(word, customer)]
            matched = what_matched(fields[listed[0].id], unexplained)
        result = SearchResult(
            name=customer.name,
            url=pages.customer_url(customer.id),
            phones=customer.phones,
            archived=archived,
            matched=matched,
            sets=tuple(
                pages.set_summary(row, customer_archived=archived, back=here) for row in listed
            ),
            more_sets=len(allowed) - len(listed),
        )
        found.append((result, listed))
    if longest_first:
        found.sort(key=lambda pair: pair[1][0].checked_in_on)  # stable: name order on ties
    return [result for result, _ in found]
