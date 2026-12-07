"""The Overview's "This month" section: where you stand today, whatever the sidebar range."""
from datetime import timedelta
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import budgets
import database_functions
import outgoings
from tests.local_helpers import insert_transaction, label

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
