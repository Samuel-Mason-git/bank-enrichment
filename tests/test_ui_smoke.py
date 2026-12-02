"""Every dashboard page renders on seeded data without an exception. A page that breaks here is a page a user would hit."""
from datetime import date, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import database_functions
from tests.local_helpers import ensure_category, insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")
PAGES = ["overview", "transactions", "over_time", "merchants", "drill_down", "budget", "subscriptions",
         "queue", "payment", "activity", "rules", "ask", "ai", "settings"]


def _seed(db):
    database_functions._seed_taxonomy()
    today = date.today()
    ensure_category(db, "Food & Drink", "Groceries")
    ensure_category(db, "Income", "Salary")
    for i in range(12):
        day = (today - timedelta(days=i * 9)).isoformat()
        insert_transaction(db, f"tx_s{i}", amount=-12.5 - i, merchant_name="Tesco", created_at=f"{day} 12:00:00",
                           description="Tesco")
        label(db, f"tx_s{i}", "Food & Drink", "Groceries")
    insert_transaction(db, "tx_pay", amount=1500.0, merchant_name="Employer", created_at=f"{today.isoformat()} 09:00:00",
                       counterparty_name="Employer", description="Salary")
    label(db, "tx_pay", "Income", "Salary")
    insert_transaction(db, "tx_pending", amount=-4.0, merchant_name="Unknown Shop", description="Shop")


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(db, page):
    _seed(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60)
    at.run()
    if page != "overview":
        at.switch_page(f"views/{page}.py")
        at.run()
    assert not at.exception, [e.value for e in at.exception]
