"""The Budget page's cards: the Over card is tinted with the spend colour when a category is over, and the
Left card with the income colour when there is room left. The Over budget count is red only when some category went over."""
import re
from datetime import date
from pathlib import Path

from streamlit.testing.v1 import AppTest

import budgets as bg
import streamlit as st
from tests.test_budgets import MID_OCT, _pid, shop  # noqa: F401  (shop is a fixture)
from tests.test_finance_agent import agent_db, money  # noqa: F401  (fixtures the shop fixture needs)
from ui import row_colors

_BUDGET_PAGE = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _card(at, label):
    """The HTML of the metric card whose label is `label`."""
    for md in at.markdown:
        if re.search(rf">{label}<", md.value) and "font-size:0.7rem" in md.value:
            return md.value
    raise AssertionError(f"no card labelled {label!r}")


def _set_shopping_budget(shop, amount):
    """Save a budget the way the page does, which also clears the page's 60-second cache."""
    bg.set_budget(_pid(shop, "Shopping"), amount)
    st.cache_data.clear()


def _budget_page(monkeypatch, month=None):
    monkeypatch.setattr(bg, "today_london", lambda: MID_OCT)
    at = AppTest.from_file(_BUDGET_PAGE, default_timeout=60)
    at.switch_page("views/budget.py").run()
    if month is not None:
        at.selectbox(key="budget_month").set_value(month).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_an_over_budget_card_is_red_and_a_left_card_is_green(shop, monkeypatch):
    _set_shopping_budget(shop, 50)          # £60 spent of £50 in October: over
    at = _budget_page(monkeypatch)
    assert f"background:{row_colors['Spend']}" in _card(at, "Over")
    assert f"background:{row_colors['Income']}" not in _card(at, "Over")

    _set_shopping_budget(shop, 1000)        # plenty left
    at = _budget_page(monkeypatch)
    assert f"background:{row_colors['Income']}" in _card(at, "Left")


def test_the_over_budget_count_is_red_only_when_something_went_over(shop, monkeypatch):
    september = date(2026, 9, 1)
    _set_shopping_budget(shop, 50)          # £95 spent in September: over
    at = _budget_page(monkeypatch, month=september)
    assert f"background:{row_colors['Spend']}" in _card(at, "Over budget")

    _set_shopping_budget(shop, 1000)        # nothing went over
    at = _budget_page(monkeypatch, month=september)
    assert f"background:{row_colors['Spend']}" not in _card(at, "Over budget")


def test_the_six_month_chart_says_its_budget_line_is_todays(shop, monkeypatch):
    """The dashed budget line is today's budget for every month, and the page says so under the heading."""
    _set_shopping_budget(shop, 50)
    at = _budget_page(monkeypatch)
    captions = [c.value for c in at.caption]
    assert any("today's budget, applied to every month" in c for c in captions)
    assert "Budget (today's)" in at.get("plotly_chart")[-1].proto.spec


def test_a_cold_budget_load_reads_the_ledger_once(shop, monkeypatch):
    """The page reads the payment ledger once for all its months: one read on a cold load, and none when
    the month changes or the page is rerun for the same month."""
    _set_shopping_budget(shop, 50)
    reads = []

    class Counting:
        def execute(self, sql, params=None):
            if "transaction_lines" in sql:
                reads.append(sql)
            return shop.execute(sql, params)

    monkeypatch.setattr(bg, "get_con", lambda: Counting())
    st.cache_data.clear()
    at = _budget_page(monkeypatch)
    assert len(reads) == 1
    at.selectbox(key="budget_month").set_value(date(2026, 9, 1)).run()
    assert not at.exception and len(reads) == 1
    at.run()                                    # a second rerun with the same month
    assert not at.exception and len(reads) == 1
