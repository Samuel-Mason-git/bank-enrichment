"""The Category Drill-Down page: role-aware figures, shares of income, month by month, subcategories, merchants and
payments."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions
import trends
from tests.local_helpers import insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def test_a_categorys_figures_follow_its_roles_and_keep_excluded_sides_apart():
    lines = pd.DataFrame([
        {"amount": -50.0, "role": "spend"}, {"amount": 10.0, "role": "spend"},
        {"amount": -300.0, "role": "investment"}, {"amount": 100.0, "role": "investment"},
        {"amount": -40.0, "role": "transfer"}, {"amount": 25.0, "role": "excluded"},
    ])
    figures = {f["label"]: f["amount"] for f in trends.category_figures(lines)}
    assert figures == {"Invested": 200.0, "Spend": 50.0, "Excluded out": 40.0, "Excluded in": 25.0}
    assert trends.category_figures(lines)[0]["label"] == "Invested"   # biggest first


def _seed(db):
    database_functions._seed_taxonomy()
    rows = [("a", "2026-01-10", -100.0, "Tesco", "Groceries"), ("b", "2026-02-10", -150.0, "Tesco", "Groceries"),
            ("c", "2026-02-12", -50.0, "Pret", "Eating Out"), ("d", "2026-02-20", -30.0, "Uber", None)]
    for txn, day, amount, merchant, sub in rows:
        insert_transaction(db, txn, amount=amount, merchant_name=merchant, created_at=f"{day} 12:00:00")
        label(db, txn, "Food & Drink" if sub else "Transport", sub or "Taxi")
    for txn, day in (("p1", "2026-01-25"), ("p2", "2026-02-25")):
        insert_transaction(db, txn, amount=1000.0, counterparty_name="Employer", created_at=f"{day} 12:00:00")
        label(db, txn, "Income", "Salary")


def _app():
    st.cache_data.clear()
    at = AppTest.from_file(DASHBOARD, default_timeout=60).switch_page("views/drill_down.py").run()
    return at


def _cards(at) -> str:
    return " ".join(md.value for md in at.markdown if "background:" in md.value)


def test_the_page_opens_on_the_biggest_category_with_its_shares_and_figures(db):
    _seed(db)
    at = _app()
    assert not at.exception
    picker = at.selectbox(key="drill_selected_category")
    assert picker.value == "Income" and picker.options[0].startswith("Income · £2,000.00")
    picker.set_value("Food & Drink").run()
    assert ">Spend</div>" in _cards(at) and "£300.00" in _cards(at)
    line = next(md.value for md in at.markdown if md.value.startswith("**£300.00** spend"))
    assert line == "**£300.00** spend · 15.0% of income · 90.9% of all spend · 2 subcategories · 3 payments"


def test_each_subcategory_gets_a_panel_over_time_and_the_tables_show_shares(db):
    _seed(db)
    at = _app()
    at.selectbox(key="drill_selected_category").set_value("Food & Drink").run()
    specs = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
    panels = next(s for s in specs if any("Groceries" in a.get("text", "") for a in s["layout"].get("annotations", [])))
    assert {a["text"] for a in panels["layout"]["annotations"]} >= {"<b>Groceries</b>", "<b>Eating Out</b>"}
    subs = next(d.value for d in at.dataframe if "% of category" in d.value.columns and "Subcategory" in d.value.columns)
    groceries = subs.set_index("Subcategory").loc["Groceries"]
    assert groceries["Amount"] == 250 and round(groceries["% of category"], 1) == 83.3
    assert round(groceries["% of income"], 1) == 12.5
    merchants = next(d.value for d in at.dataframe if "Merchant" in d.value.columns)
    assert list(merchants["Merchant"]) == ["Tesco"]   # inside the biggest subcategory, Groceries, to start with


def test_payments_can_be_narrowed_to_one_subcategory(db):
    _seed(db)
    at = _app()
    at.selectbox(key="drill_selected_category").set_value("Food & Drink").run()
    at.selectbox(key="drill_payment_sub").set_value("Eating Out").run()
    assert not at.exception
    payments = next(d.value for d in at.dataframe if "Context" in d.value.columns)
    assert list(payments["Merchant / payee"]) == ["Pret"]
