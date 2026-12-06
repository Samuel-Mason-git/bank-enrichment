"""The Budget page's cards: the Over card is tinted with the spend colour when a category is over, and the
Left card with the income colour when there is room left. The Over budget count is red only when some category went over."""
import json
import re
from datetime import date, datetime
from pathlib import Path

from streamlit.testing.v1 import AppTest

import budgets as bg
import subscriptions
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


def test_every_budget_bar_label_names_its_status_and_the_axis_grows_for_long_labels(shop, monkeypatch):
    """Status is in words as well as colour, and the over-budget note still shows."""
    _set_shopping_budget(shop, 50)          # over
    at = _budget_page(monkeypatch)
    fig = json.loads(at.get("plotly_chart")[0].proto.spec)
    labels = fig["data"][0]["y"]
    assert labels and all(any(w in label for w in ("Over", "Nearly used", "Off pace", "On track")) for label in labels)
    assert "Shopping  ·  🔴 Over  ·  " in labels[0]
    assert any("% over" in a["text"] for a in fig["layout"]["annotations"])   # over-budget note still shows
    assert fig["layout"]["yaxis"]["automargin"] is True


def test_the_six_month_chart_says_its_budget_line_is_todays(shop, monkeypatch):
    """The dashed budget line is today's budget for every month, and the page says so under the heading."""
    _set_shopping_budget(shop, 50)
    at = _budget_page(monkeypatch)
    captions = [c.value for c in at.caption]
    assert any("today's budget, applied to every month" in c for c in captions)
    assert "Budget (today's)" in at.get("plotly_chart")[-1].proto.spec


def test_a_cold_budget_load_reads_the_ledger_once(shop, monkeypatch):
    """The page reads the payment ledger once for all its months, and once for the subscriptions' payments:
    two reads on a cold load, and none when the month changes or the page is rerun for the same month."""
    subscriptions.upsert_subscription("Zara", 60, "monthly", "Zara")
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
    assert len(reads) == 2
    at.selectbox(key="budget_month").set_value(date(2026, 9, 1)).run()
    assert not at.exception and len(reads) == 2
    at.run()                                    # a second rerun with the same month
    assert not at.exception and len(reads) == 2


def test_the_alert_history_lists_every_alert_by_month_with_none_cut_off(shop, monkeypatch):
    """Each budget alert sent is listed under its month, newest month first. An alert older than the six
    months the chart shows is still listed."""
    food = _pid(shop, "Food & Drink")
    for parent, month, kind, sent in ((food, date(2025, 3, 1), "over", datetime(2025, 3, 20, 9, 30)),
                                      (food, date(2026, 10, 1), "near", datetime(2026, 10, 12, 18, 5))):
        shop.execute("INSERT INTO budget_alerts (parent_id, month, kind, sent_at) VALUES (%s, %s, %s, %s)",
                     [parent, month, kind, sent])
    at = _budget_page(monkeypatch)
    labels = [e.label for e in at.expander]
    assert "October 2026: 1 alert" in labels
    assert "March 2025: 1 alert" in labels
    assert labels.index("October 2026: 1 alert") < labels.index("March 2025: 1 alert")
    frames = [d.value for d in at.dataframe if "Alert" in d.value.columns]
    assert [f["Alert"].tolist() for f in frames] == [["Nearly used"], ["Over budget"]]
    assert [f["Category"].tolist() for f in frames] == [["Food & Drink"], ["Food & Drink"]]
    assert frames[0]["Sent"].tolist()[0].startswith("12 Oct 2026")
    # Every row in budget_alerts is listed, and no more: the page matches a SELECT over the table.
    stored = shop.execute("SELECT COUNT(*) FROM budget_alerts").fetchone()[0]
    assert stored == 2 and sum(len(f) for f in frames) == stored
    # Shopping has no alerts, so it appears in no alert table.
    assert not any("Shopping" in f["Category"].tolist() for f in frames)


def test_the_current_months_bar_is_labelled_so_far_and_the_caption_says_it_is_partial(shop, monkeypatch):
    """Item 2: the six-month chart's current month reads "Oct 2026 (so far)", past months are plain, and the
    caption says the marked bar is partial. When the current month is outside the window, nothing is added."""
    _set_shopping_budget(shop, 50)
    at = _budget_page(monkeypatch)
    spec = str(at.get("plotly_chart")[-1].proto.spec)
    assert "Oct 2026 (so far)" in spec
    assert "Sep 2026 (so far)" not in spec and "Sep 2026" in spec
    assert any("(so far)" in c.value and "partial" in c.value for c in at.caption)


def test_the_history_bars_and_pace_marker_use_a_colour_that_shows_on_the_dark_theme(shop, monkeypatch):
    """Item 5: the bars and the pace marker are drawn in a light blue, not the navy that vanished on the dark
    page, and both use the one colour. How it reads on screen is for the owner's eyes."""
    _set_shopping_budget(shop, 50)
    at = _budget_page(monkeypatch)
    charts = [str(el.proto.spec) for el in at.get("plotly_chart")]
    assert all("#1f3a5f" not in c for c in charts)
    assert "#3498db" in charts[-1]        # the history bars
    assert "#3498db" in charts[0]         # the pace marker and its legend entry


def test_the_bars_label_an_over_budget_category_as_well_as_the_budget_line(shop, monkeypatch):
    _set_shopping_budget(shop, 50)                          # £60 spent: over
    spec = _budget_page(monkeypatch).get("plotly_chart")[0].proto.spec
    assert "+20% over" in spec and '"text":"budget"' in spec



def test_budget_card_figures_size_to_their_card(shop, monkeypatch):
    """Budget cards use the same fit-to-card figure as the other pages, so a long figure is not cut off."""
    _set_shopping_budget(shop, 50)
    at = _budget_page(monkeypatch)
    figures = [md.value for md in at.markdown if "font-variant-numeric:tabular-nums" in md.value]
    assert figures, "expected card figures on the Budget page"
    assert all("font-size:clamp(0.8rem,16cqw,1.6rem)" in v and "container-type:inline-size" in v for v in figures)
