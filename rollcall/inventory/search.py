"""The search page (tire-inventory spec: Search, Search filters; design.md decision 7).

One box: every word typed must be found in the customer's name or phones, or in one of their
tire sets. A customer found by name or phone is listed with all their sets; otherwise with only
the sets that matched, and a count of the others.
"""

import re
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from rollcall.inventory import pages, store
from rollcall.inventory.store import SearchWord
from rollcall.views.search import Filter, FilterLink, SearchPage, SearchResult
from rollcall.views.shared import Action
from rollcall.web import NavItem, render

SEARCH_URL = "/search"
NAV_ITEM = NavItem("Search", SEARCH_URL)
TEMPLATE = "pages/search.html"
MAX_LENGTH = 100  # characters of the query; the rest is ignored
MAX_WORDS = 10
MIN_DIGITS = 3  # fewer digits than this are matched as text only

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


@router.get(SEARCH_URL)
async def search_page(request: Request):
    query = request.query_params.get("q", "").strip()[:MAX_LENGTH]
    try:
        chosen = Filter(request.query_params.get("filter", Filter.ALL.value))
    except ValueError:
        chosen = Filter.ALL
    words = read_words(query)
    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    results = ()
    if words:
        shop_timezone = request.app.state.settings.shop_timezone.key
        results = await run_in_threadpool(
            _results, request.app.state.pool, words, shop_timezone, here
        )
    page = SearchPage(
        title="Search",
        action_url=SEARCH_URL,
        query=query,
        filter=chosen,
        filters=filter_links(query, chosen),
        note=None,
        searched=bool(words) or chosen is not Filter.ALL,
        customers=len(results),
        sets=sum(len(result.sets) for result in results),
        results=results,
        paging=None,
        archived_match=None,
        actions=(Action("New customer", "/customers/new"),),
    )
    return render(request, TEMPLATE, {"page": page})


def _results(pool, words: list[SearchWord], shop_timezone: str, here: str):
    with pool.connection() as conn:
        by_name = store.customers_matching_by_name(conn, words)
        matching_sets = store.sets_matching(conn, words)
        ids = sorted(by_name | {customer for _, customer in matching_sets})
        customers = store.customers_by_id(conn, ids, shop_timezone)
        sets = store.sets_of_customers(conn, ids, shop_timezone)
        matched_ids = {tire_set for tire_set, _ in matching_sets}
        fields = store.searched_fields(conn, sorted(matched_ids))

    results = []
    for customer in customers:
        own = [row for row in sets if row.customer_id == customer.id and row.archived_on is None]
        listed = own if customer.id in by_name else [row for row in own if row.id in matched_ids]
        listed.sort(
            key=lambda row: (
                pages.set_title(row.front_size, row.rear_size, row.brand_model),
                row.id,
            )
        )
        matched = None
        if customer.id not in by_name:
            unexplained = [word for word in words if not _in_name(word, customer)]
            matched = what_matched(fields[listed[0].id], unexplained)
        results.append(
            SearchResult(
                name=customer.name,
                url=pages.customer_url(customer.id),
                phones=customer.phones,
                archived=customer.archived_on is not None,
                matched=matched,
                sets=tuple(
                    pages.set_summary(row, customer_archived=False, back=here) for row in listed
                ),
                more_sets=len(own) - len(listed),
            )
        )
    return tuple(results)
