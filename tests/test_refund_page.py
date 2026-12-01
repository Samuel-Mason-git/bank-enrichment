"""The refund section on the payment details page: a refund is suggested for linking, linking and unlinking
it work, and the payment it returned lists it."""
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import refund_store as rs
from tests.local_helpers import ensure_category, insert_transaction, label

_DASHBOARD_PATH = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _seed(db):
    ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "shop", amount=-40.0, description="CORNER SHOP", merchant_name="Corner Shop",
                       created_at="2026-08-10 12:00:00")
    label(db, "shop", "Food & Drink", "Groceries")
    insert_transaction(db, "back", amount=40.0, description="REFUND", merchant_name="Corner Shop",
                       created_at="2026-08-12 12:00:00")


def _page(payment_id: str) -> AppTest:
    st.cache_data.clear()
    at = AppTest.from_file(_DASHBOARD_PATH, default_timeout=30)
    at.switch_page("views/payment.py")
    at.run()
    at.selectbox(key="payment_id").set_value(payment_id).run()
    return at


def test_a_refund_is_suggested_and_linking_it_from_the_page_works(db):
    _seed(db)
    at = _page("back")
    assert not at.exception
    assert any("may be a refund of" in i.value for i in at.info)
    at.button(key="refund_link_back").click().run()
    assert not at.exception
    assert rs.link_of(db, "back")["original_txn_id"] == "shop"


def test_the_payment_it_returned_lists_the_refund(db):
    _seed(db)
    rs.link(db, "back", "shop")
    at = _page("shop")
    assert not at.exception
    assert any("Refunded" in m.value and "40" in m.value for m in at.markdown)


def test_unlinking_from_the_refund_page_takes_the_link_away(db):
    _seed(db)
    rs.link(db, "back", "shop")
    at = _page("back")
    at.button(key="refund_unlink_back").click().run()
    assert not at.exception
    assert rs.link_of(db, "back") is None
