"""The Overview's fuller picture: regular bills, which categories are moving, where it went by place, saving and
investing, income by source, the budgets, and how the payments were sorted."""
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

import budgets
import database_functions
import trends
from dashboard_helpers import label_summary, top_merchants
from subscriptions import upsert_subscription
from tests.local_helpers import date_budget_changes, ensure_category, insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _app():
    st.cache_data.clear()
    return AppTest.from_file(DASHBOARD, default_timeout=60).run()


def _months_back(n: int, day: int = 10) -> str:
    """A time in the month `n` months before this one."""
    first = pd.Timestamp(budgets.today_london()).to_period("M") - n
    return f"{first.start_time:%Y-%m}-{day:02d} 10:00:00"


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _lines(rows):
    out = pd.DataFrame([{"id": i, "created_at": pd.Timestamp(d), "amount": a, "role": r, "llm_category": c,
                         "llm_subcategory": None, "merchant_name": m, "counterparty_name": None, "description": None}
                        for i, d, a, r, c, m in rows])
    out["month"] = out["created_at"].dt.to_period("M").astype(str)
    return out


def _text(at) -> str:
    return " ".join([md.value for md in at.markdown] + [c.value for c in at.caption])


class TestHelpers:
    def test_top_merchants_counts_spend_by_place(self):
        lines = _lines([
            ("a", "2026-12-01", -30.0, "spend", "Food", "Tesco"), ("b", "2026-12-02", -20.0, "spend", "Food", "Tesco"),
            ("c", "2026-12-03", -50.0, "spend", "Fun", "Odeon"), ("d", "2026-12-04", -500.0, "saving", "Savings", "Pot"),
            ("e", "2026-12-05", 100.0, "income", "Income", "Employer"),
        ])
        top = top_merchants(lines)
        assert list(top["Place"]) == ["Odeon", "Tesco"]
        assert list(top["Payments"]) == [1, 2] and list(top["% of spend"]) == [50.0, 50.0]

    def test_label_summary_shares_and_the_classifiers_record(self):
        rows = pd.DataFrame([
            {"id": "a", "has_context": True, "model": "quick-tap", "ai_labelled": False, "corrected": False},
            {"id": "b", "has_context": True, "model": "manual", "ai_labelled": True, "corrected": True},
            {"id": "c", "has_context": False, "model": "claude-haiku-5-5", "ai_labelled": True, "corrected": False},
            {"id": "d", "has_context": False, "model": None, "ai_labelled": False, "corrected": False},
            {"id": "old", "has_context": True, "model": "rule", "ai_labelled": True, "corrected": True},
        ])
        s = label_summary(rows, {"a", "b", "c", "d"})
        assert (s["payments"], s["with_context"], s["by_you"], s["by_classifier"], s["by_rules"],
                s["uncategorised"]) == (4, 50.0, 50.0, 25.0, 0.0, 25.0)
        assert (s["ai_labelled"], s["corrected"]) == (3, 2)   # over every payment, not just the range

    def test_recent_typical_is_the_median_of_finished_months(self):
        rows = [(f"i{n}", _months_back(n), 1000.0 + n * 100, "income", "Income", "Employer") for n in range(1, 4)]
        rows.append(("now", _months_back(0), 50.0, "income", "Income", "Employer"))   # this month: not finished
        assert trends.recent_typical(_lines(rows), budgets.today_london(), "Income") == 1200.0

    def test_usual_movers_splits_up_from_down(self):
        rows = []
        for n in range(1, 7):
            lately = n <= 3
            rows.append((f"f{n}", _months_back(n), -(200.0 if lately else 100.0), "spend", "Food", "Tesco"))
            rows.append((f"t{n}", _months_back(n), -(20.0 if lately else 80.0), "spend", "Transport", "TfL"))
        up, down = trends.usual_movers(_lines(rows), budgets.today_london())
        assert list(up["Category"]) == ["Food"] and up.loc[0, "Change"] == 100.0
        assert list(down["Category"]) == ["Transport"] and down.loc[0, "Change"] == -60.0


def test_the_overview_shows_the_fuller_picture(db):
    database_functions._seed_taxonomy()
    food, _ = ensure_category(db, "Food & Drink", "Groceries")
    for n in range(1, 7):   # six finished months: pay, a food shop that's grown lately, and a pot deposit
        insert_transaction(db, f"pay{n}", amount=2000.0, counterparty_name="Employer", created_at=_months_back(n))
        label(db, f"pay{n}", "Income", "Salary")
        insert_transaction(db, f"food{n}", amount=-(300.0 if n <= 3 else 150.0), merchant_name="Tesco",
                           created_at=_months_back(n))
        label(db, f"food{n}", "Food & Drink", "Groceries")
    insert_transaction(db, "pay0", amount=2000.0, counterparty_name="Employer", created_at=_now())
    label(db, "pay0", "Income", "Salary")
    insert_transaction(db, "div0", amount=100.0, counterparty_name="Broker", created_at=_now())
    label(db, "div0", "Income", "Dividends")
    insert_transaction(db, "shop0", amount=-60.0, merchant_name="Tesco", created_at=_now(), user_context="weekly shop")
    label(db, "shop0", "Food & Drink", "Groceries", model="quick-tap")
    insert_transaction(db, "isa0", amount=-500.0, counterparty_name="ISA", created_at=_now())
    label(db, "isa0", "Investments", "Stocks & Shares ISA Contributions", model="claude-haiku-5-5")
    upsert_subscription("Netflix", 10.99, "monthly", merchant_name="Netflix")
    budgets.set_budget(food, 100)

    at = _app()
    assert not at.exception
    text = _text(at)
    for section in ("Regular bills", "Lately, against before", "Saving and investing", "Income by source",
                    "Your data", "Budgets", "And by place"):
        assert section in text, section
    cards = text + " ".join(md.value for md in at.markdown)
    assert "£10.99" in cards                                    # regular bills a month
    assert "0.5%" in cards                                      # of a usual £2,000 month
    assert "Put away in this range" in cards and "£500.00" in cards
    movers = [df.value for df in at.dataframe if "Change" in df.value.columns]
    assert movers and list(movers[0]["Category"]) == ["Food & Drink"]
    places = [df.value for df in at.dataframe if "Place" in df.value.columns]
    assert places and places[0].loc[0, "Place"] == "Tesco"
    assert "Budgeted" in cards and "£100.00" in cards and "A day, to stay in budget" in cards
    assert len(at.get("plotly_chart")) >= 1


def test_budgets_show_the_month_the_range_ends_in_and_each_month_over_a_longer_range(db):
    database_functions._seed_taxonomy()
    food, _ = ensure_category(db, "Food & Drink", "Groceries")
    budgets.set_budget(food, 100)
    date_budget_changes(db, _months_back(3))                  # set three months ago, so the past month had it
    insert_transaction(db, "old", amount=-150.0, merchant_name="Tesco", created_at=_months_back(2))
    label(db, "old", "Food & Drink", "Groceries")
    insert_transaction(db, "now", amount=-40.0, merchant_name="Tesco", created_at=_now())
    label(db, "now", "Food & Drink", "Groceries")
    at = _app()
    three_back = pd.Timestamp(_months_back(2)).date().replace(day=1)
    end_then = (pd.Timestamp(three_back) + pd.offsets.MonthEnd(0)).date()
    at.sidebar.date_input(key="date_from").set_value(three_back).run()
    at.sidebar.date_input(key="date_to").set_value(end_then).run()
    assert not at.exception
    text = _text(at)
    assert f"{three_back:%B %Y}" in text                      # the month the range ends in
    assert "Went over" in text and "1 of 1" in text           # a past month: how many went over, not a daily figure
    assert "A day, to stay in budget" not in text
    assert "Spent against budget, month by month" not in text  # one month: no month-by-month chart
    at.sidebar.date_input(key="date_from").set_value(date(three_back.year, three_back.month, 1)).run()
    at.sidebar.date_input(key="date_to").set_value(budgets.today_london()).run()
    assert "Spent against budget, month by month" in _text(at)


def test_a_past_month_without_budgets_says_so_rather_than_offering_to_start(db):
    database_functions._seed_taxonomy()
    food, _ = ensure_category(db, "Food & Drink", "Groceries")
    budgets.set_budget(food, 100)                             # set today: the past month had none
    insert_transaction(db, "old", amount=-150.0, merchant_name="Tesco", created_at=_months_back(2))
    label(db, "old", "Food & Drink", "Groceries")
    at = _app()
    month = pd.Timestamp(_months_back(2)).date().replace(day=1)
    at.sidebar.date_input(key="date_from").set_value(month).run()
    at.sidebar.date_input(key="date_to").set_value((pd.Timestamp(month) + pd.offsets.MonthEnd(0)).date()).run()
    assert not at.exception
    text = _text(at)
    assert f"You had no budgets in {month:%B %Y}" in text
    assert "No budgets yet" not in text
