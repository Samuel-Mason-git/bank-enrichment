"""The Overview's "Worth a look": payments in the range that stand out, each opening its Payment details page."""
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions
from dashboard_helpers import unusual_payments_in
from tests.local_helpers import insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _app():
    st.cache_data.clear()
    return AppTest.from_file(DASHBOARD, default_timeout=60).run()


def _ago(days):
    return (datetime.now() - timedelta(days=days)).replace(microsecond=0).isoformat(sep=" ")


def _payments(rows):
    return pd.DataFrame([{"id": i, "created_at": pd.Timestamp(d), "amount": a, "merchant_name": m,
                          "counterparty_name": None, "skipped": False} for i, d, a, m in rows])


def test_a_payment_far_above_its_payees_usual_is_found_against_the_year_before_it():
    rows = [(f"c{k}", f"2026-0{k}-10", -10.0, "Cafe") for k in range(1, 8)]
    rows += [("big", "2026-11-10", -80.0, "Cafe"), ("same", "2026-11-12", -11.0, "Cafe"),
             ("new", "2026-11-12", -500.0, "Never seen")]
    found = unusual_payments_in(_payments(rows), {"big", "same", "new"}, z=3.5, min_history=5, min_gap=5)
    assert list(found["id"]) == ["big"]
    assert found.loc[0, "Usual"] == 10.0 and found.loc[0, "Times usual"] == 8.0


def test_payments_outside_the_range_are_history_only():
    rows = [(f"c{k}", f"2026-0{k}-10", -10.0, "Cafe") for k in range(1, 8)] + [("big", "2026-11-10", -80.0, "Cafe")]
    assert unusual_payments_in(_payments(rows), {"c7"}, z=3.5, min_history=5, min_gap=5).empty


def test_the_overview_lists_an_unusual_payment_in_the_range(db):
    database_functions._seed_taxonomy()
    for k in range(6):
        insert_transaction(db, f"c{k}", amount=-10.0, merchant_name="Cafe Nero", created_at=_ago(40 + k * 7))
    insert_transaction(db, "big", amount=-85.0, merchant_name="Cafe Nero", created_at=_ago(0))
    for txn in [f"c{k}" for k in range(6)] + ["big"]:
        label(db, txn, "Food & Drink", "Groceries")
    at = _app()
    assert not at.exception
    assert any("Unusual payments" in md.value for md in at.markdown)
    table = at.dataframe[[i for i, df in enumerate(at.dataframe) if "× usual" in df.value.columns
                          or "Times usual" in df.value.columns][0]].value
    assert list(table["Payee"]) == ["Cafe Nero"] and table.loc[0, "Amount"] == 85.0


def test_biggest_payments_count_a_split_payments_spend_parts_only():
    from dashboard_helpers import biggest_payments
    lines = pd.DataFrame([
        {"id": "rent", "created_at": pd.Timestamp("2026-12-01"), "amount": -900.0, "role": "spend",
         "merchant_name": None, "counterparty_name": "Landlord", "llm_category": "Housing"},
        {"id": "shop", "created_at": pd.Timestamp("2026-12-02"), "amount": -60.0, "role": "spend",
         "merchant_name": "Tesco", "counterparty_name": None, "llm_category": "Food & Drink"},
        {"id": "shop", "created_at": pd.Timestamp("2026-12-02"), "amount": -40.0, "role": "spend",
         "merchant_name": "Tesco", "counterparty_name": None, "llm_category": "Household"},
        {"id": "shop", "created_at": pd.Timestamp("2026-12-02"), "amount": -500.0, "role": "saving",
         "merchant_name": "Tesco", "counterparty_name": None, "llm_category": "Savings"},
        {"id": "pay", "created_at": pd.Timestamp("2026-12-03"), "amount": 2000.0, "role": "income",
         "merchant_name": None, "counterparty_name": "Employer", "llm_category": "Income"},
    ])
    big = biggest_payments(lines)
    assert list(big["id"]) == ["rent", "shop"]
    assert big.loc[1, "Amount"] == 100.0 and big.loc[1, "Category"] == "Food & Drink"
    assert big.loc[0, "Payee"] == "Landlord"


def test_the_overview_lists_the_biggest_payments_with_their_share(db):
    database_functions._seed_taxonomy()
    for k, amount in enumerate([-300.0, -50.0, -25.0]):
        insert_transaction(db, f"p{k}", amount=amount, merchant_name=f"Shop {k}", created_at=_ago(0))
        label(db, f"p{k}", "Food & Drink", "Groceries")
    at = _app()
    assert not at.exception
    assert any("Biggest payments" in md.value for md in at.markdown)
    assert any("The top 3 are 100% of this range's spending." in c.value for c in at.caption)
    table = next(df.value for df in at.dataframe if "Category" in df.value.columns and "Payee" in df.value.columns)
    assert list(table["Payee"]) == ["Shop 0", "Shop 1", "Shop 2"]


def test_new_payees_are_those_first_paid_in_the_range():
    from datetime import date
    from dashboard_helpers import new_payees
    payments = _payments([("old1", "2026-10-01", -5.0, "Pret"), ("old2", "2026-12-03", -6.0, "Pret"),
                          ("new1", "2026-12-02", -9.99, "Streamify"), ("new2", "2026-12-05", -9.99, "Streamify"),
                          ("new3", "2026-12-06", -40.0, "Garage")])
    found = new_payees(payments, {"old2", "new1", "new2", "new3"}, date(2026, 12, 1))
    assert list(found["Payee"]) == ["Garage", "Streamify"]
    assert list(found["id"]) == ["new3", "new1"] and list(found["Times"]) == [1, 2]


def test_the_overview_lists_a_payee_paid_for_the_first_time(db):
    database_functions._seed_taxonomy()
    insert_transaction(db, "old", amount=-5.0, merchant_name="Pret", created_at=_ago(200))
    insert_transaction(db, "again", amount=-5.0, merchant_name="Pret", created_at=_ago(0))
    insert_transaction(db, "fresh", amount=-12.0, merchant_name="Streamify", created_at=_ago(0))
    for txn in ("old", "again", "fresh"):
        label(db, txn, "Food & Drink", "Groceries")
    at = _app()
    assert any("starts with your history" in c.value for c in at.caption)   # All time: everyone is new
    at.sidebar.radio(key="date_preset").set_value("This month").run()
    assert not at.exception
    assert any("New places" in md.value for md in at.markdown)
    table = next(df.value for df in at.dataframe if "Times" in df.value.columns)
    assert list(table["Payee"]) == ["Streamify"]
