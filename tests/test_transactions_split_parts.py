"""The Transactions page shows a split payment one row per part, read-only, and keeps split payments out of the
editable table: a split has no category of its own to edit."""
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


def test_a_split_payment_shows_one_row_per_part_and_not_in_the_editable_table(db):
    database_functions._seed_taxonomy()
    now = datetime.now().replace(microsecond=0).isoformat(sep=" ")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, "split_tx", amount=-8.70, merchant_name="Sainsbury's", created_at=now,
                       user_context="Split: groceries, coffee")
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('split_tx', %s, 'telegram')",
               [json.dumps([{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "groceries"},
                            {"parent_id": parent, "subcategory_id": coffee, "pence": 370, "context": "coffee"}])])
    insert_transaction(db, "plain_tx", amount=-4.00, merchant_name="Pret", created_at=now, user_context="lunch")
    label(db, "plain_tx", "Food & Drink", "Groceries")

    at = _page()
    assert not at.exception
    parts = [d.value for d in at.dataframe if "Part category" in d.value.columns]
    assert len(parts) == 1
    cats = sorted(parts[0]["Part category"])
    assert cats == ["Food & Drink › Coffee Shops", "Food & Drink › Groceries"]
    assert sorted(parts[0]["Payment ID"]) == ["split_tx", "split_tx"]
    assert any("Edit transactions (1)" in s.value for s in at.subheader)
