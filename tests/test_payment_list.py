"""The Queue and Payment pages read the same payment list through one cached loader, so opening
one after the other within the cache's TTL runs the query once."""
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import payment_list
from tests.local_helpers import insert_transaction

_DASHBOARD_PATH = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def test_queue_then_payment_page_within_ttl_queries_once(db, monkeypatch):
    insert_transaction(db, "tx_one", amount=-12.5, merchant_name="Tesco", answered=False)
    st.cache_data.clear()
    calls = []
    real = payment_list.get_queue_transactions

    def counting():
        calls.append(1)
        return real()

    monkeypatch.setattr(payment_list, "get_queue_transactions", counting)

    at = AppTest.from_file(_DASHBOARD_PATH, default_timeout=30)
    at.switch_page("views/queue.py")
    at.run()
    assert not at.exception
    at.switch_page("views/payment.py")
    at.run()
    assert not at.exception

    assert len(calls) == 1
    st.cache_data.clear()
