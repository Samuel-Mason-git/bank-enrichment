"""The Overview's redesigned lower half: "Needs you" lists only what's waiting, each going where it's sorted, and
"Where did it go?" draws the biggest categories with the rest together."""
import json
from datetime import datetime
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import budgets
import database_functions
from tests.local_helpers import ensure_category, insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _now():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _app():
    st.cache_data.clear()
    return AppTest.from_file(DASHBOARD, default_timeout=60).run()


def _texts(at):
    """Every caption and page-link label on the page: where the "Needs you" lines appear."""
    return [c.value for c in at.caption] + [el.proto.label for el in at.get("page_link")]


def test_nothing_waiting_says_all_clear(db):
    database_functions._seed_taxonomy()
    insert_transaction(db, "p1", amount=-5.0, merchant_name="Pret", created_at=_now())
    label(db, "p1", "Food & Drink", "Groceries")
    at = _app()
    assert not at.exception
    assert any("All clear: nothing is waiting on you." in t for t in _texts(at))


def test_an_unclassified_payment_is_listed_with_its_way_to_the_queue(db):
    database_functions._seed_taxonomy()
    insert_transaction(db, "p1", amount=-5.0, merchant_name="Pret", created_at=_now())
    at = _app()
    assert any("1 payment in this range without a category" in t for t in _texts(at))


def test_an_unsorted_split_part_is_listed(db):
    database_functions._seed_taxonomy()
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "sp", amount=-8.70, merchant_name="Sainsbury's", created_at=_now(), user_context="Split: a, b")
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('sp', %s, 'telegram')",
               [json.dumps([{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "a"},
                            {"parent_id": None, "subcategory_id": None, "pence": 370, "context": "b"}])])
    at = _app()
    assert any("1 split payment has a part without a category" in t for t in _texts(at))


def test_a_budget_over_its_limit_is_listed(db):
    database_functions._seed_taxonomy()
    parent, _ = ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "big", amount=-90.0, merchant_name="Tesco", created_at=_now())
    label(db, "big", "Food & Drink", "Groceries")
    budgets.set_budget(parent, 50)
    at = _app()
    assert any("over budget: Food & Drink" in t for t in _texts(at))


def test_more_than_eight_categories_share_one_everything_else_bar(db):
    database_functions._seed_taxonomy()
    for i in range(10):
        ensure_category(db, f"Cat {i:02d}", "Sub")
        insert_transaction(db, f"t{i}", amount=-(10.0 + i), merchant_name=f"Shop {i}", created_at=_now())
        label(db, f"t{i}", f"Cat {i:02d}", "Sub")
    at = _app()
    bars = None
    for chart in at.get("plotly_chart"):
        spec = json.loads(chart.proto.spec)
        ys = spec["data"][0].get("y") or []
        if any("Everything else" in str(y) for y in ys):
            bars = ys
    assert bars is not None, "expected an Everything else bar"
    assert "Everything else (2)" in bars and len(bars) == 9
    table = next(d.value for d in at.dataframe if "% of total" in d.value.columns)
    assert len(table) == 10, "the table still lists every category"


def test_proposals_waiting_on_telegram_are_counted_by_kind(db):
    database_functions._seed_taxonomy()
    insert_transaction(db, "p1", amount=-5.0, merchant_name="Pret", created_at=_now())
    label(db, "p1", "Food & Drink", "Groceries")
    db.execute("INSERT INTO rule_suggestions (id, match_field, match_value, category, subcategory, proposed_at) VALUES "
               "(1, 'merchant_name', 'Pret', 'Food & Drink', 'Groceries', now()), "
               "(2, 'merchant_name', 'Tesco', 'Food & Drink', 'Groceries', now()), "
               "(3, 'merchant_name', 'Boots', 'Shopping', 'Health', now())")
    db.execute("UPDATE rule_suggestions SET status = 'approved' WHERE id = 3")
    db.execute("INSERT INTO category_proposals (id, options, proposed_at) VALUES (1, '[]', now())")
    at = _app()
    assert not at.exception
    # Rule suggestions can be answered on the Rules page, so they have their own line; the rest are Telegram's.
    assert any("2 rule suggestions waiting: answer on Rules, or on Telegram." in t for t in _texts(at))
    assert any("1 new category waiting for your answer on Telegram." in t for t in _texts(at))
    assert not any("All clear" in t for t in _texts(at))
