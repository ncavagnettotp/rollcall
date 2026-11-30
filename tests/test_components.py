"""Shared components and strict templates (spec: Pages built from shared components)."""

import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import pytest
from jinja2 import UndefinedError

from rollcall.web import make_templates


@pytest.fixture
def env():
    return make_templates(ZoneInfo("America/Chicago"), nav_items=[]).env


@dataclass(frozen=True)
class Customer:
    first_name: str


# --- a missing value is an error, never a blank ----------------------------------------------


def test_missing_field_on_the_page_data_names_the_field(env):
    page = env.from_string("<h1>{{ customer.first_name }} {{ customer.last_name }}</h1>")
    with pytest.raises(UndefinedError) as caught:
        page.render(customer=Customer(first_name="Dana"))
    assert "last_name" in str(caught.value)


def test_missing_page_data_names_it(env):
    with pytest.raises(UndefinedError) as caught:
        env.from_string("<p>{{ tire_set.size }}</p>").render()
    assert "tire_set" in str(caught.value)


def test_missing_value_in_a_test_is_also_an_error(env):
    with pytest.raises(UndefinedError):
        env.from_string("{% if customer.notes %}notes{% endif %}").render(customer=Customer("Dana"))


def test_optional_values_are_explicit_none(env):
    page = env.from_string("{% if notes %}{{ notes }}{% else %}No notes{% endif %}")
    assert page.render(notes=None) == "No notes"


def test_shop_date_filter(env):
    from datetime import date

    assert env.from_string("{{ day | shop_date }}").render(day=date(2026, 3, 2)) == "3/2/2026"


@pytest.mark.parametrize(("number", "shown"), [(0, "0 sets"), (1, "1 set"), (38, "38 sets")])
def test_count_filter_says_how_many(env, number, shown):
    assert env.from_string('{{ n | count("set") }}').render(n=number) == shown


# --- components -------------------------------------------------------------------------------


def render_component(env, source: str, **values) -> str:
    return env.from_string(source).render(**values)


def test_field_component(env):
    html = render_component(
        env,
        '{% from "components/field.html" import field %}'
        '{{ field("ro", "RO number", value="48213", error="Use digits only") }}',
    )
    assert '<label for="f-ro">RO number' in html
    assert 'id="f-ro" name="ro" type="text" value="48213"' in html
    assert 'aria-invalid="true" aria-describedby="e-ro"' in html
    assert '<small id="e-ro">Use digits only</small>' in html


def test_field_component_without_error_shows_the_hint(env):
    html = render_component(
        env,
        '{% from "components/field.html" import field %}'
        '{{ field("location", "Storage location", hint="e.g. Rack B3", required=True) }}',
    )
    assert "aria-invalid" not in html
    assert 'aria-describedby="h-location"' in html
    assert '<small id="h-location">e.g. Rack B3</small>' in html
    assert " required" in html


def test_password_field_never_shows_its_value(env):
    html = render_component(
        env,
        '{% from "components/field.html" import field %}'
        '{{ field("password", "Password", value="hunter2", type="password", '
        'autocomplete="current-password") }}',
    )
    assert 'type="password" value=""' in html
    assert "hunter2" not in html
    assert 'autocomplete="current-password"' in html


def test_button_component(env):
    source = '{% from "components/button.html" import button %}'
    assert render_component(env, source + '{{ button("Save") }}') == (
        '<button type="submit" class="rc-button rc-primary">Save</button>'
    )
    assert render_component(env, source + '{{ button("Cancel", "link", "button") }}') == (
        '<button type="button" class="rc-link-button">Cancel</button>'
    )
    edit = '{{ button("Edit", "secondary", icon_name="edit") }}'
    with_icon = render_component(env, source + edit)
    assert with_icon.startswith('<button type="submit" class="rc-button rc-secondary"><svg')
    assert with_icon.endswith("</svg>Edit</button>")


ACTION_BUTTON = '{% from "components/button.html" import action_button %}{{ action_button(a) }}'


def test_an_action_posts_its_hidden_fields(env):
    """An admin's button sends the account version it was shown (add-accounts design 10)."""
    from rollcall.views.shared import Action

    action = Action(
        "Make admin", "/admin/accounts/7/make-admin", post=True, fields=(("version", "3"),)
    )
    html = render_component(env, ACTION_BUTTON, a=action)
    assert html.strip().startswith('<form method="post" action="/admin/accounts/7/make-admin">')
    assert '<input type="hidden" name="version" value="3">' in html
    assert html.index('name="version"') < html.index("<button")


def test_hidden_field_values_are_escaped(env):
    from rollcall.views.shared import Action

    action = Action("Go", "/x", post=True, fields=(("note", '"><script>'),))
    html = render_component(env, ACTION_BUTTON, a=action)
    assert "<script>" not in html
    assert 'value="&#34;&gt;&lt;script&gt;"' in html


def test_an_action_without_fields_is_unchanged(env):
    from rollcall.views.shared import Action

    html = render_component(env, ACTION_BUTTON, a=Action("Turn off", "/x", post=True))
    assert 'type="hidden"' not in html


# --- navigation for admins only ---------------------------------------------------------------


def frame_html(env, signed_in) -> str:
    """The frame alone, as the page at / would show it to `signed_in`."""
    from starlette.requests import Request

    from rollcall.web import NavItem

    request = Request({"type": "http", "path": "/", "query_string": b"", "headers": []})
    nav_items = [NavItem("Home", "/"), NavItem("Admin", "/admin", admins_only=True)]
    return env.get_template("base.html").render(
        request=request, nav_items=nav_items, signed_in=signed_in
    )


def test_the_admin_link_is_shown_to_admins():
    from rollcall.views.frame import SignedInStaff

    env = make_templates(ZoneInfo("America/Chicago"), nav_items=[]).env
    html = frame_html(env, SignedInStaff("Marcus Oyelaran", True, "/sign-out"))
    assert 'href="/admin"' in html
    assert 'href="/"' in html


@pytest.mark.parametrize("staff_is_admin", [False, None], ids=["staff", "signed-out"])
def test_the_admin_link_is_hidden_from_staff_and_when_signed_out(env, staff_is_admin):
    from rollcall.views.frame import SignedInStaff

    signed_in = None if staff_is_admin is None else SignedInStaff("Dana", False, "/sign-out")
    html = frame_html(env, signed_in)
    assert 'href="/admin"' not in html
    assert ">Home</a>" in html


def test_admins_only_is_off_by_default():
    from rollcall.web import NavItem

    assert NavItem("Home", "/").admins_only is False


def test_403_says_for_admins_only():
    from rollcall.web import FRIENDLY

    title, message = FRIENDLY[403]
    assert title == "For admins only"
    assert "admin" in message.lower()


# --- the small form reader and safe return addresses -------------------------------------------


@pytest.mark.parametrize(
    ("address", "safe"),
    [
        ("/admin", "/admin"),
        ("/search?q=nokian", "/search?q=nokian"),
        ("//example.com", "/"),
        ("/\\example.com", "/"),
        ("https://example.com", "/"),
        ("admin", "/"),
        ("", "/"),
        ("/a\nb", "/"),
    ],
)
def test_safe_return_stays_inside_rollcall(address, safe):
    from rollcall.web import safe_return

    assert safe_return(address) == safe


def form_request(body: bytes):
    from starlette.requests import Request

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {"type": "http", "method": "POST", "path": "/", "query_string": b"", "headers": []}
    return Request(scope, receive)


def test_read_form_reads_a_small_form():
    import asyncio

    from rollcall.web import read_form

    form = asyncio.run(read_form(form_request(b"username=dana&password=a+b%26c&blank=")))
    assert form == {"username": "dana", "password": "a b&c", "blank": ""}


def test_read_form_refuses_a_form_over_its_limit():
    import asyncio

    from fastapi import HTTPException

    from rollcall.web import read_form

    with pytest.raises(HTTPException) as caught:
        asyncio.run(read_form(form_request(b"x=" + b"a" * 100), max_bytes=50))
    assert caught.value.status_code == 400
    assert asyncio.run(read_form(form_request(b"x=" + b"a" * 100), max_bytes=200)) == {
        "x": "a" * 100
    }


def test_read_form_refuses_more_fields_than_allowed():
    import asyncio

    from fastapi import HTTPException

    from rollcall.web import read_form

    body = "&".join(f"f{n}=x" for n in range(12)).encode()
    with pytest.raises(HTTPException) as caught:
        asyncio.run(read_form(form_request(body)))  # 10 by default
    assert caught.value.status_code == 400
    assert len(asyncio.run(read_form(form_request(body), max_fields=12))) == 12


def test_table_component(env):
    source = '{% from "components/table.html" import table %}{{ table(headers, rows) }}'
    html = render_component(env, source, headers=["Size", "Brand"], rows=[["225/55R17", "Nokian"]])
    assert '<th scope="col">Size</th>' in html
    assert "<td>225/55R17</td>" in html


def test_empty_table_says_so(env):
    source = '{% from "components/table.html" import table %}{{ table(["Size"], [], "No tires") }}'
    assert '<td colspan="1">No tires</td>' in render_component(env, source)


def test_old_macros_file_is_gone():
    from rollcall.web import TEMPLATES_DIR

    assert not (TEMPLATES_DIR / "macros.html").exists()


def test_pages_define_no_components_of_their_own():
    """Pages import their parts from components/, so a part looks the same on every page."""
    from rollcall.web import TEMPLATES_DIR

    pages = sorted((TEMPLATES_DIR / "pages").glob("*.html"))
    assert pages
    for page in pages:
        assert "{% macro" not in page.read_text(), page.name


@pytest.mark.parametrize(
    "source",
    [
        '{% from "components/badge.html" import status_badge %}{{ status_badge(s, True) }}',
        '{% from "components/pill.html" import pill %}{{ pill("3 stays", "blue") }}',
    ],
)
def test_pills_always_carry_a_word(env, source):
    """Colour is never the only signal (spec: Light and dark mode, Readable in both modes)."""
    from rollcall.views.tire_set import Status

    html = render_component(env, source, s=Status.IN_SHOP)
    assert re.sub(r"<[^>]+>", "", html).strip()


# --- forms carry their record's version and hidden fields (add-customers-and-tire-inventory
# --- design 8) and the segmented choice can show an error -------------------------------------

HIDDEN = '{% from "components/field.html" import hidden_fields %}{{ hidden_fields(form) }}'


@dataclass(frozen=True)
class FormState:
    version: int | None
    hidden: tuple[tuple[str, str], ...] = ()


def test_hidden_fields_carry_the_version_and_the_extra_fields(env):
    html = render_component(env, HIDDEN, form=FormState(4, (("duplicates_seen", "1"),)))
    assert html == (
        '<input type="hidden" name="version" value="4">'
        '<input type="hidden" name="duplicates_seen" value="1">'
    )


def test_hidden_fields_are_empty_for_a_new_record_and_escape_their_values(env):
    assert render_component(env, HIDDEN, form=FormState(None)) == ""
    html = render_component(env, HIDDEN, form=FormState(None, (("back", '"><b>'),)))
    assert "<b>" not in html
    assert 'value="&#34;&gt;&lt;b&gt;"' in html


SEGMENTED = (
    '{% from "components/choice.html" import segmented %}'
    '{{ segmented("on_wheels", "Stored", "", [("wheels", "On wheels"), ("tires", "Tires only")],'
    " error=error) }}"
)


def test_a_segmented_choice_shows_its_error_like_a_field(env):
    html = render_component(env, SEGMENTED, error="Choose On wheels or Tires only.")
    assert '<fieldset class="rc-seg rc-invalid" aria-describedby="e-on_wheels">' in html
    assert html.count('aria-invalid="true"') == 2  # each radio button
    assert (
        '<small id="e-on_wheels" class="rc-error">Choose On wheels or Tires only.</small>' in html
    )


def test_a_segmented_choice_without_an_error_is_unchanged(env):
    html = render_component(env, SEGMENTED, error=None)
    assert '<fieldset class="rc-seg">' in html
    assert "aria-invalid" not in html
    assert "<small" not in html


def page_html(env, template: str, page) -> str:
    from starlette.requests import Request

    request = Request({"type": "http", "path": "/x", "query_string": b"", "headers": []})
    return env.get_template(template).render(
        request=request, nav_items=[], signed_in=None, page=page
    )


def form_html(html: str) -> str:
    """The page's main form (the one posting the record), from <form to </form>."""
    start = html.index('<form method="post" action="/the-form"')
    return html[start : html.index("</form>", start)]


def test_the_customer_form_posts_its_version_and_hidden_fields(env):
    from dataclasses import replace

    from rollcall.mockups import customer_samples

    page = customer_samples.edit()["page"]
    form = replace(page.form, action_url="/the-form", version=7, hidden=(("duplicates_seen", "1"),))
    html = form_html(page_html(env, "pages/customer.html", replace(page, form=form)))
    assert '<input type="hidden" name="version" value="7">' in html
    assert '<input type="hidden" name="duplicates_seen" value="1">' in html


def test_the_tire_set_form_posts_its_version_and_hidden_fields(env):
    from dataclasses import replace

    from rollcall.mockups import tire_set_samples

    page = tire_set_samples.edit()["page"]
    form = replace(page.form, action_url="/the-form", version=3, hidden=(("back", "/sets/9"),))
    html = form_html(page_html(env, "pages/tire_set.html", replace(page, form=form)))
    assert '<input type="hidden" name="version" value="3">' in html
    assert '<input type="hidden" name="back" value="/sets/9">' in html


def test_the_tire_set_form_shows_the_stored_error_beside_the_choice(env):
    from dataclasses import replace

    from rollcall.mockups import tire_set_samples

    page = tire_set_samples.new_set()["page"]
    form = replace(page.form, errors={"on_wheels": "Choose On wheels or Tires only."})
    html = page_html(env, "pages/tire_set.html", replace(page, form=form))
    assert (
        '<small id="e-on_wheels" class="rc-error">Choose On wheels or Tires only.</small>' in html
    )


def test_the_gallery_forms_carry_no_version(env):
    from rollcall.mockups import customer_samples, tire_set_samples

    customer = page_html(env, "pages/customer.html", customer_samples.edit()["page"])
    tire_set = page_html(env, "pages/tire_set.html", tire_set_samples.edit()["page"])
    assert 'name="version"' not in customer
    assert 'name="version"' not in tire_set
