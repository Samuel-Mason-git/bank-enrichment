"""The split payments' lines, as the dashboard's category pages count them. The rows are the ones transaction_lines
gives for the same split payments (id, line_no, amount, llm_category, llm_subcategory, role), plus each line's own note, read from split_events
without reading the transaction_lines view. An unsplit payment has no rows here, and a split that was cleared
has none either."""
import ast
import json
from pathlib import Path

import split_store
from tests.local_helpers import ensure_category, insert_transaction, label

_COLUMNS = ["id", "line_no", "amount", "llm_category", "llm_subcategory", "role", "part_context"]


def _split_event(db, txn_id, lines):
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES (%s, %s, 'dashboard')",
               [txn_id, json.dumps(lines)])


def _seed(db):
    for i in range(20):
        insert_transaction(db, f"plain{i}", amount=-(5 + i), description="Shop", merchant_name="Shop",
                           created_at="2026-08-03 12:00:00")
        label(db, f"plain{i}", "Food & Drink", "Groceries")

    groc_parent, groc = ensure_category(db, "Food & Drink", "Groceries")
    toil_parent, toil = ensure_category(db, "Personal Care & Consumables", "Toiletries")
    coffee_parent, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    shop_parent, clothing = ensure_category(db, "Shopping", "Clothing")
    gifts_parent, gifts = ensure_category(db, "Shopping", "Gifts")
    bills_parent, _ = ensure_category(db, "Bills & Utilities", None)
    transport_parent, fuel = ensure_category(db, "Transport", "Fuel")

    # An expense in three lines, one per category.
    insert_transaction(db, "tesco", amount=-50.0, description="Tesco", merchant_name="Tesco",
                       created_at="2026-08-10 12:00:00")
    label(db, "tesco", "Food & Drink", "Groceries")
    _split_event(db, "tesco", [
        {"parent_id": toil_parent, "subcategory_id": toil, "pence": 2000},
        {"parent_id": coffee_parent, "subcategory_id": coffee, "pence": 1000},
        {"parent_id": groc_parent, "subcategory_id": groc, "pence": 2000},
    ])

    # A refund (money in): its lines are positive, and a category's role can be set by category_roles.
    insert_transaction(db, "ref", amount=30.0, description="Refund", merchant_name="Shop",
                       created_at="2026-08-12 12:00:00")
    label(db, "ref", "Shopping", "Clothing")
    db.execute("INSERT INTO category_roles (parent_id, subcategory_id, role) VALUES (%s, %s, 'saving')",
               [gifts_parent, gifts])
    _split_event(db, "ref", [
        {"parent_id": shop_parent, "subcategory_id": clothing, "pence": 1000},
        {"parent_id": gifts_parent, "subcategory_id": gifts, "pence": 2000},
    ])

    # Two splits: the later one is the split. A line with no subcategory takes its parent's category.
    insert_transaction(db, "rent", amount=-950.0, description="Rent", merchant_name="Landlord",
                       created_at="2026-08-01 09:00:00")
    label(db, "rent", "Bills & Utilities", None)
    _split_event(db, "rent", [{"parent_id": transport_parent, "subcategory_id": fuel, "pence": 95000}])
    _split_event(db, "rent", [
        {"parent_id": bills_parent, "subcategory_id": None, "pence": 60000},
        {"parent_id": transport_parent, "subcategory_id": fuel, "pence": 35000},
    ])

    # Split, then cleared: no longer a split.
    insert_transaction(db, "cleared", amount=-12.0, description="Cafe", merchant_name="Cafe",
                       created_at="2026-08-05 09:00:00")
    label(db, "cleared", "Food & Drink", "Coffee Shops")
    _split_event(db, "cleared", [{"parent_id": groc_parent, "subcategory_id": groc, "pence": 1200}])
    _split_event(db, "cleared", [])


def test_split_payments_return_the_rows_transaction_lines_gives(db):
    _seed(db)
    cols, rows = split_store.read_split_parts()
    from_view = db.execute("""
        SELECT txn_id, line_no, amount, llm_category, llm_subcategory, role FROM transaction_lines
        WHERE line_no > 0 AND txn_id IN ('tesco', 'ref', 'rent') ORDER BY txn_id, line_no
    """).fetchall()

    assert cols == _COLUMNS
    assert [[r[0], r[1], float(r[2]), r[3], r[4], r[5]] for r in rows] == [list(r) for r in from_view]
    assert [list(r) for r in rows] == [
        ["ref", 1, 10.0, "Shopping", "Clothing", "spend", None],
        ["ref", 2, 20.0, "Shopping", "Gifts", "saving", None],
        ["rent", 1, -600.0, "Bills & Utilities", None, "spend", None],
        ["rent", 2, -350.0, "Transport", "Fuel", "spend", None],
        ["tesco", 1, -20.0, "Personal Care & Consumables", "Toiletries", "spend", None],
        ["tesco", 2, -10.0, "Food & Drink", "Coffee Shops", "spend", None],
        ["tesco", 3, -20.0, "Food & Drink", "Groceries", "spend", None],
    ]


def test_cleared_split_matches_the_view_and_is_left_out(db):
    _seed(db)
    _, rows = split_store.read_split_parts()
    # The view still has the cleared payment, as one unsplit line (line_no 0); the read leaves it out.
    cleared_view = db.execute("""
        SELECT txn_id, line_no, amount, llm_category, llm_subcategory, role FROM transaction_lines
        WHERE txn_id = 'cleared' ORDER BY line_no
    """).fetchall()
    assert [list(r[:2]) for r in cleared_view] == [["cleared", 0]]
    assert float(cleared_view[0][2]) == -12.0
    assert [r for r in rows if r[0] == "cleared"] == []
    assert db.execute("""
        SELECT COUNT(*) FROM transaction_lines WHERE txn_id = 'cleared' AND line_no > 0
    """).fetchone()[0] == 0


def test_read_split_parts_sql_never_names_transaction_lines():
    # The docstring names the view on purpose, so only the SQL strings inside the function are checked.
    path = Path(split_store.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "read_split_parts")
    docstring = func.body[0].value
    sql = [n.value for n in ast.walk(func)
           if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not docstring]
    assert any("split_events" in s for s in sql), "expected the SQL to read split_events"
    assert not any("transaction_lines" in s for s in sql)


def test_each_line_brings_its_own_note(db):
    _seed(db)
    parent, _ = ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "noted", amount=-8.0, description="Shop", merchant_name="Shop",
                       created_at="2026-08-06 09:00:00")
    _split_event(db, "noted", [{"parent_id": parent, "subcategory_id": None, "pence": 500, "context": "Kombucha"},
                               {"parent_id": parent, "subcategory_id": None, "pence": 300, "context": ""}])
    _, rows = split_store.read_split_parts()
    assert [(r[1], r[6]) for r in rows if r[0] == "noted"] == [(1, "Kombucha"), (2, None)]
