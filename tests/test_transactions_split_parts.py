"""The Transactions page shows a split payment one row per part, each with its own category, and keeps split payments out
of the whole-payment editable table."""
import json
from datetime import date, datetime
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions
from tests.local_helpers import ensure_category, insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _page():
    st.cache_data.clear()   # the loaders are cached for a minute; an earlier test's split must not leak in
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    at.switch_page("views/transactions.py")
    return at.run()


def test_a_split_payment_is_listed_by_part_and_not_in_the_payment_table(db):
    database_functions._seed_taxonomy()
    now = datetime.now().replace(microsecond=0).isoformat(sep=" ")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, "split_tx", amount=-8.70, merchant_name="Sainsbury's", created_at=now,
                       description="SAINSBURYS MILTON KEYNES", user_context="Split: groceries, coffee")
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('split_tx', %s, 'telegram')",
               [json.dumps([{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "groceries"},
                            {"parent_id": parent, "subcategory_id": coffee, "pence": 370, "context": "coffee"}])])
    insert_transaction(db, "plain_tx", amount=-4.00, merchant_name="Pret", created_at=now, user_context="lunch")
    label(db, "plain_tx", "Food & Drink", "Groceries")

    at = _page()
    assert not at.exception
    assert any("Split payments, by part (1)" in s_.value for s_ in at.subheader)
    assert any("Edit transactions (1)" in s_.value for s_ in at.subheader)
    split_table = next(df.value for df in at.dataframe if "Part category" in df.value.columns)
    assert list(split_table["Context"]) == ["groceries", "coffee"]
    assert list(split_table["Description"]) == ["SAINSBURYS MILTON KEYNES"] * 2


def test_the_export_csv_gets_the_split_by_part_and_not_the_whole_payment(db, monkeypatch):
    """The page hands its CSV button the rows it lists: a split payment as its parts, never as one whole row."""
    import dashboard_helpers
    database_functions._seed_taxonomy()
    now = datetime.now().replace(microsecond=0).isoformat(sep=" ")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, "split_tx", amount=-8.70, merchant_name="Sainsbury's", created_at=now, user_context="Split")
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('split_tx', %s, 'telegram')",
               [json.dumps([{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "groceries"},
                            {"parent_id": parent, "subcategory_id": coffee, "pence": 370, "context": "coffee"}])])
    insert_transaction(db, "plain_tx", amount=-4.00, merchant_name="Pret", created_at=now, user_context="lunch")
    label(db, "plain_tx", "Food & Drink", "Groceries")

    seen = []
    real = dashboard_helpers.export_csv
    monkeypatch.setattr(dashboard_helpers, "export_csv", lambda rows: (seen.append(rows), real(rows))[1])
    at = _page()
    assert not at.exception
    assert seen, "the Transactions page never built a CSV"
    rows = seen[-1]
    assert sorted(rows["amount"]) == [-5.0, -4.0, -3.7]      # the payment, then the two parts; no -8.70 row
