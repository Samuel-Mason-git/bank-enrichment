"""The Budget page's cards: the Over card is tinted with the spend colour when a category is over, and the
Left card with the income colour when there is room left. The Over budget count is red only when some category went over."""
import json
import re
from datetime import date, datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import budgets as bg
import subscriptions
import streamlit as st
from tests.local_helpers import date_budget_changes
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


def _set_shopping_budget(shop, amount, when="2026-01-10"):
    """Save a budget the way the page does, which also clears the page's 60-second cache. Dated January, so the
    months the tests look at had it."""
    since = shop.execute("SELECT COALESCE(max(change_id), 0) FROM settings_changes").fetchone()[0]
    bg.set_budget(_pid(shop, "Shopping"), amount)
    date_budget_changes(shop, when, since)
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


def test_the_six_month_chart_draws_each_months_own_budget(shop, monkeypatch):
    """The dashed line is what the budgets were in each month, with a gap before there were any."""
    _set_shopping_budget(shop, 50, when="2026-08-20")
    _set_shopping_budget(shop, 80, when="2026-10-02")
    at = _budget_page(monkeypatch)
    assert any("what the budgets were in each month" in c.value for c in at.caption)
    line = json.loads(at.get("plotly_chart")[-1].proto.spec)["data"][1]
    assert line["name"] == "Budget" and line["y"] == [None, None, None, 50, 50, 80]


def test_a_month_before_any_budget_says_so_and_the_form_still_has_todays(shop, monkeypatch):
    """Looking at a past month never puts that month's budgets in the form, where saving would set them now."""
    _set_shopping_budget(shop, 50, when="2026-09-05")
    _set_shopping_budget(shop, 80, when="2026-10-02")
    key = f"budget_{_pid(shop, 'Shopping')}"
    for month in (date(2026, 9, 1), date(2026, 8, 1)):
        at = _budget_page(monkeypatch, month=month)
        assert at.number_input(key=key).value == 80
    assert any("You had no budgets in August 2026" in i.value for i in at.info)
    assert not any("No budgets yet" in i.value for i in at.info)


def _save(at):
    next(b for b in at.button if b.label == "Save budgets").click().run()
    assert not at.exception, [e.value for e in at.exception]


def test_saving_while_looking_at_a_past_month_changes_this_months_budgets(shop, monkeypatch):
    """The form changes this month's budgets, not the ones of the month being looked at."""
    _set_shopping_budget(shop, 50, when="2026-09-05")
    _set_shopping_budget(shop, 80, when="2026-10-02")
    shopping = _pid(shop, "Shopping")
    for month, amount, saved in ((date(2026, 9, 1), 50.0, 50.0),       # what September had, but not October
                                 (date(2026, 8, 1), 0.0, None)):       # August had none, October does
        at = _budget_page(monkeypatch, month=month)
        at.number_input(key=f"budget_{shopping}").set_value(amount)
        _save(at)
        assert bg.current_budget(shopping) == saved


# A budget changed elsewhere (on Telegram, say) while the page is open. The page keeps its figures for a minute,
# so each is tried with the page still on the old ones, and once it has the new ones.

@pytest.fixture(params=["old figures", "new figures"])
def open_page(shop, monkeypatch, request):
    """Opens the page, makes a change elsewhere, edits some boxes and saves. Gives the page afterwards."""
    def go(elsewhere, edits):
        st.cache_data.clear()
        at = _budget_page(monkeypatch)
        elsewhere()
        if request.param == "new figures":
            st.cache_data.clear()
        for name, amount in edits.items():
            at.number_input(key=f"budget_{_pid(shop, name)}").set_value(amount)
        _save(at)
        return at
    return go


def _budgets(shop):
    return {name: bg.current_budget(_pid(shop, name)) for name in ("Food & Drink", "Shopping")}


def _boxes(at, shop):
    return {name: at.number_input(key=f"budget_{_pid(shop, name)}").value for name in ("Food & Drink", "Shopping")}


def _saved(at):
    return [s.value for s in at.success]


def test_a_budget_changed_elsewhere_survives_saving_another(shop, open_page):
    food = _pid(shop, "Food & Drink")
    bg.set_budget(food, 200)
    at = open_page(lambda: bg.set_budget(food, 300), {"Shopping": 90.0})
    assert _budgets(shop) == _boxes(at, shop) == {"Food & Drink": 300.0, "Shopping": 90.0}
    assert _saved(at) == ["Saved 1 change."]
    _save(at)                                               # what the boxes were filled from is what's stored
    assert _budgets(shop) == {"Food & Drink": 300.0, "Shopping": 90.0} and _saved(at) == ["Nothing had changed."]


def test_a_budget_added_elsewhere_is_not_deleted(shop, open_page):
    at = open_page(lambda: bg.set_budget(_pid(shop, "Food & Drink"), 300), {"Shopping": 90.0})
    assert _budgets(shop) == _boxes(at, shop) == {"Food & Drink": 300.0, "Shopping": 90.0}


def test_a_budget_removed_elsewhere_stays_removed(shop, open_page):
    food = _pid(shop, "Food & Drink")
    bg.set_budget(food, 200)
    at = open_page(lambda: bg.clear_budget(food), {"Shopping": 90.0})
    assert _budgets(shop) == {"Food & Drink": None, "Shopping": 90.0}
    assert _boxes(at, shop) == {"Food & Drink": 0.0, "Shopping": 90.0}


@pytest.mark.parametrize("mine, stored, saved", [(250.0, 250.0, "Saved 1 change."), (0.0, None, "Saved 1 change."),
                                                 (300.0, 300.0, "Nothing had changed.")])
def test_the_users_own_edit_wins_over_a_change_elsewhere(shop, open_page, mine, stored, saved):
    food = _pid(shop, "Food & Drink")
    bg.set_budget(food, 200)
    at = open_page(lambda: bg.set_budget(food, 300), {"Food & Drink": mine})
    assert _budgets(shop)["Food & Drink"] == stored and _boxes(at, shop)["Food & Drink"] == mine
    assert _saved(at) == [saved]


def test_a_rerun_leaves_the_boxes_in_the_browser_alone(shop, monkeypatch):
    """An amount typed but not saved is known only to the browser until the form is sent, so changing the month
    mustn't write the boxes again."""
    st.cache_data.clear()
    at = _budget_page(monkeypatch, month=date(2026, 9, 1))
    assert not at.number_input(key=f"budget_{_pid(shop, 'Shopping')}").proto.set_value


def test_filled_in_suggestions_are_saved(shop, monkeypatch):
    bg.set_budget(_pid(shop, "Food & Drink"), 200)
    st.cache_data.clear()
    at = _budget_page(monkeypatch)
    at.button(key="budget_fill_suggestions").click().run()
    assert _boxes(at, shop) == {"Food & Drink": 200.0, "Shopping": 110.0}
    assert _budgets(shop)["Shopping"] is None               # not until it's saved
    _save(at)
    assert _budgets(shop) == {"Food & Drink": 200.0, "Shopping": 110.0}
    assert _saved(at) == ["Saved 1 change."]


def test_a_problem_with_one_amount_keeps_the_others_that_were_saved(shop, monkeypatch):
    st.cache_data.clear()
    at = _budget_page(monkeypatch)
    for name, amount in (("Food & Drink", 0.5), ("Shopping", 90.0)):          # a budget is at least £1
        at.number_input(key=f"budget_{_pid(shop, name)}").set_value(amount)
    _save(at)
    assert any("Food & Drink" in e.value for e in at.error)
    at.run()
    assert _budgets(shop) == {"Food & Drink": None, "Shopping": 90.0}
    assert _boxes(at, shop) == {"Food & Drink": 0.5, "Shopping": 90.0}        # the bad one is still there to fix


def test_the_six_month_chart_has_a_gap_where_there_is_nothing_to_compare(shop, monkeypatch):
    """No budgets that month and none today: no bar, rather than a bar of £0."""
    _set_shopping_budget(shop, 50, when="2026-08-20")
    since = shop.execute("SELECT max(change_id) FROM settings_changes").fetchone()[0]
    bg.clear_budget(_pid(shop, "Shopping"))
    date_budget_changes(shop, "2026-10-02", since)
    st.cache_data.clear()
    at = _budget_page(monkeypatch)
    bars, line = json.loads(at.get("plotly_chart")[-1].proto.spec)["data"]
    assert bars["y"] == [None, None, None, 120, 95, None]
    assert line["y"] == [None, None, None, 50, 50, None]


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
