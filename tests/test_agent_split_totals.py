"""The Ask agent's totals count a split payment by its parts, as the dashboard does."""
import agent_sql
import agent_tools
import split_store
from tests.local_helpers import ensure_category, insert_transaction, label


def test_the_agent_totals_a_split_payment_by_its_parts(db, monkeypatch):
    monkeypatch.setattr(agent_sql, "_connect", lambda: db)
    monkeypatch.setattr(agent_sql, "_con", None)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    toiletries_parent, toiletries = ensure_category(db, "Personal Care & Consumables", "Toiletries")
    insert_transaction(db, "tesco", amount=-50.0, description="Tesco", merchant_name="Tesco",
                       created_at="2026-08-10 12:00:00")
    label(db, "tesco", "Food & Drink", "Groceries")
    split_store.set_split("tesco", [{"parent_id": toiletries_parent, "subcategory_id": toiletries, "pence": 2000},
                            {"parent_id": parent, "subcategory_id": groceries, "pence": 3000}], source="dashboard")

    result = agent_tools.get_totals({"group_by": "category", "date_from": "2026-08-01", "date_to": "2026-08-31"})
    rows = {r["category"]: r for r in result["groups"]} if "groups" in result else None
    assert rows is not None, result
    assert float(rows["Personal Care & Consumables"]["spend"]) == 20.0, result
    assert float(rows["Food & Drink"]["spend"]) == 30.0, result
