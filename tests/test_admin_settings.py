"""The "in too long" setting on Admin settings (accounts spec: The "in too long" setting, Account
and setting history; add-accounts design.md decisions 9 and 10).

Each test starts Rollcall on its own empty database with conftest.py's `shop`: Marcus and Inês
are admins; the setting starts at 6.
"""

import html
import re
from datetime import UTC, datetime

import pytest

from tests.conftest import browser_for

WHOLE_MONTHS = "Enter whole months, from 1 to 36."


def text(response) -> str:
    return html.unescape(response.text)


def shown_version(page_html: str) -> str:
    form = page_html[page_html.index('action="/admin/settings"') :]
    return re.search(r'name="version" value="(\d+)"', form)[1]


def save(browser, months, version=None):
    version = version or shown_version(browser.get("/admin").text)
    return browser.post(
        "/admin/settings",
        data={"too_long_months": months, "version": version},
        follow_redirects=False,
    )


def setting(browser):
    with browser.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT too_long_months, version, changed_by FROM shop_settings"
        ).fetchone()


def history(browser):
    with browser.app.state.pool.connection() as conn:
        return conn.execute(
            "SELECT by_account_id, account_id, detail, at FROM admin_history"
            " WHERE action = 'setting_changed'"
        ).fetchall()


def test_the_form_starts_at_6_and_carries_its_version(marcus):
    page = marcus.get("/admin").text
    assert 'name="too_long_months" type="number" value="6"' in page
    assert shown_version(page) == "1"


def test_saving_8_stores_8_and_shows_it(marcus, shop):
    response = save(marcus, "8")
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
    assert setting(marcus) == (8, 2, shop["Marcus"])
    assert 'name="too_long_months" type="number" value="8"' in marcus.get("/admin").text


def test_spaces_around_the_number_are_fine(marcus):
    save(marcus, " 12 ")
    assert setting(marcus)[0] == 12


def test_history_records_the_change_from_6_to_8(marcus, shop):
    save(marcus, "8")
    [(by, account, detail, at)] = history(marcus)
    assert (by, account) == (shop["Marcus"], None)
    assert detail == {"setting": "too_long_months", "from": 6, "to": 8}
    assert at is not None


def test_saving_the_same_value_changes_nothing(marcus):
    save(marcus, "6")
    assert setting(marcus)[:2] == (6, 1)
    assert history(marcus) == []


@pytest.mark.parametrize("typed", ["6.5", "0", "37", "", "six", "-3", "1e1"])
def test_anything_but_whole_months_from_1_to_36_is_refused(marcus, typed):
    response = save(marcus, typed)
    assert response.status_code == 422
    page = text(response)
    assert WHOLE_MONTHS in page
    assert "The setting was not saved." in page
    assert f'name="too_long_months" type="number" value="{typed}"' in page
    assert setting(marcus)[:2] == (6, 1)
    assert history(marcus) == []


@pytest.mark.parametrize("typed", ["1", "36"])
def test_the_ends_of_the_range_are_allowed(marcus, typed):
    assert save(marcus, typed).status_code == 303
    assert setting(marcus)[0] == int(typed)


def test_a_save_from_an_older_page_shows_the_conflict(fresh_install, marcus, shop):
    """Inês saves 7, then Marcus saves 8 from the page he opened while it was 6."""
    marcus_version = shown_version(marcus.get("/admin").text)
    ines = browser_for(fresh_install, shop["Ines"])
    save(ines, "7")
    with fresh_install.app.state.pool.connection() as conn:
        conn.execute(
            "UPDATE shop_settings SET changed_at = %s",
            (datetime(2026, 11, 18, 20, 42, tzinfo=UTC),),
        )

    response = save(marcus, "8", version=marcus_version)

    assert response.status_code == 409
    page = text(response)
    assert "Save conflict" in page
    assert "The setting was changed by Inês Carvalho at 11/18/2026 2:42 PM" in page
    assert 'name="too_long_months" type="number" value="8"' in page  # his value, kept
    assert '<a href="/admin">load their version</a>' in page
    assert setting(fresh_install)[0] == 7
    assert len(history(fresh_install)) == 1

    # Saving again from the conflict page replaces Inês's value, as the card says.
    again = save(marcus, "8", version=shown_version(response.text))
    assert again.status_code == 303
    assert setting(fresh_install)[0] == 8
    [_, (by, _, detail, _)] = sorted(history(fresh_install), key=lambda row: row[3])
    assert (by, detail["from"], detail["to"]) == (shop["Marcus"], 7, 8)


def test_their_version_loads_with_the_reload_link(fresh_install, marcus, shop):
    marcus_version = shown_version(marcus.get("/admin").text)
    save(browser_for(fresh_install, shop["Ines"]), "7")
    save(marcus, "8", version=marcus_version)
    assert 'type="number" value="7"' in marcus.get("/admin").text


def test_a_version_that_is_not_a_number_is_refused(marcus):
    assert save(marcus, "8", version="x").status_code == 400


def test_staff_can_not_change_the_setting(fresh_install, shop):
    dana = browser_for(fresh_install, shop["Dana"])
    assert save(dana, "8", version="1").status_code == 403
    assert setting(fresh_install)[:2] == (6, 1)
