"""The Overview's "This month" section: where you stand today, whatever the sidebar range."""
from datetime import datetime, timedelta
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import budgets
import database_functions
import outgoings
from tests.local_helpers import ensure_category, insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _app():
    st.cache_data.clear()
    return AppTest.from_file(DASHBOARD, default_timeout=60).run()


def _cards(at) -> str:
    return " ".join(md.value for md in at.markdown)


def _seed(db):
    database_functions._seed_taxonomy()
    insert_transaction(db, "p1", amount=-5.0, merchant_name="Pret")
    label(db, "p1", "Food & Drink", "Groceries")


def test_the_payday_forecast_shows_what_is_still_to_go_and_when_pay_lands(db, monkeypatch):
    _seed(db)
    today = budgets.today_london()
    monkeypatch.setattr(outgoings, "before_payday", lambda income, spend, day: outgoings.Forecast(
        "ok", last_payday=today - timedelta(days=10), next_payday=today + timedelta(days=18), last_pay=2400.0,
        cycle_spend=1500.0, spent_so_far=860.0, still_to_go=640.0, cycles_used=3))
    at = _app()
    assert not at.exception
    cards = _cards(at)
    assert "This month" in cards
    assert "Still to go before payday" in cards and "£640.00" in cards
    assert "Next payday" in cards and f"{today + timedelta(days=18):%d %b}" in cards


def test_without_a_regular_payday_it_says_so_instead_of_a_forecast(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr(outgoings, "before_payday", lambda income, spend, day: outgoings.Forecast("no_payday"))
    at = _app()
    assert not at.exception
    assert "Still to go before payday" not in _cards(at)
    assert any("No regular payday found yet" in c.value for c in at.caption)


def test_budget_left_and_a_daily_figure_to_stay_in_it(db):
    database_functions._seed_taxonomy()
    parent, _ = ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "p1", amount=-40.0, merchant_name="Tesco",
                       created_at=datetime.now().replace(microsecond=0).isoformat(sep=" "))
    label(db, "p1", "Food & Drink", "Groceries")
    budgets.set_budget(parent, 100)
    mb = budgets.month_budgets()
    days_left = mb.days - mb.day + 1
    at = _app()
    assert not at.exception
    cards = _cards(at)
    assert "Budget left" in cards and "£60.00" in cards
    assert "A day, to stay in budget" in cards and f"£{60 / days_left:,.2f}" in cards


def test_an_overspent_month_has_no_daily_figure(db):
    database_functions._seed_taxonomy()
    parent, _ = ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "p1", amount=-140.0, merchant_name="Tesco",
                       created_at=datetime.now().replace(microsecond=0).isoformat(sep=" "))
    label(db, "p1", "Food & Drink", "Groceries")
    budgets.set_budget(parent, 100)
    at = _app()
    assert not at.exception
    cards = _cards(at)
    assert "Budget left" in cards and "−£40.00" in cards
    assert "A day, to stay in budget" in cards


def test_the_spending_pace_compares_this_month_with_a_usual_one(db):
    database_functions._seed_taxonomy()
    today = budgets.today_london()
    last_month = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    insert_transaction(db, "then", amount=-200.0, merchant_name="Tesco", created_at=f"{last_month} 09:00:00")
    insert_transaction(db, "now", amount=-50.0, merchant_name="Tesco", created_at=f"{today.replace(day=1)} 09:00:00")
    for txn in ("then", "now"):
        label(db, txn, "Food & Drink", "Groceries")
    at = _app()
    assert not at.exception
    cards = _cards(at)
    assert f"day {today.day}: £50.00 spent, usually £200.00 by now, so £150.00 less than usual" in cards
    specs = " ".join(chart.proto.spec for chart in at.get("plotly_chart"))
    assert "Usual (last 3 months)" in specs
