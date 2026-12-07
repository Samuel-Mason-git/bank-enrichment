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
