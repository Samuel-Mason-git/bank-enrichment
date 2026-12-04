"""Changing one part's category: only that part moves, the change is a new split row, and a category that doesn't fit
the part's split is refused the same way any split save is."""
import json

import pytest

import splits
from tests.local_helpers import ensure_category, insert_transaction


def _two_part_split(db):
    insert_transaction(db, "sains", amount=-8.70, merchant_name="Sainsbury's", user_context="Split: groceries, coffee")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _, toiletries = ensure_category(db, "Personal Care & Consumables", "Toiletries")
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('sains', %s, 'telegram')",
               [json.dumps([{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "groceries"},
                            {"parent_id": parent, "subcategory_id": coffee, "pence": 370, "context": "coffee"}])])
    return parent, groceries, coffee, toiletries


def test_changing_one_part_moves_only_that_part(db):
    parent, groceries, coffee, toiletries = _two_part_split(db)
    ensure_category(db, "Personal Care & Consumables", "Toiletries")
    pc_parent = db.execute("SELECT id FROM parent_categories WHERE name = 'Personal Care & Consumables'").fetchone()[0]
    splits.set_part_category(db, "sains", 1, pc_parent, toiletries)
    lines = splits.latest_event_id(db, "sains")
    latest = db.execute("SELECT lines FROM split_events WHERE event_id = %s", [lines]).fetchone()[0]
    assert [(l["pence"], l["subcategory_id"]) for l in latest] == [(500, groceries), (370, toiletries)]


def test_the_change_is_a_new_row_and_the_old_split_is_kept(db):
    parent, groceries, coffee, toiletries = _two_part_split(db)
    before = splits.latest_event_id(db, "sains")
    pc_parent = db.execute("SELECT id FROM parent_categories WHERE name = 'Personal Care & Consumables'").fetchone()
    if pc_parent is None:
        ensure_category(db, "Personal Care & Consumables", "Toiletries")
        pc_parent = db.execute("SELECT id FROM parent_categories WHERE name = 'Personal Care & Consumables'").fetchone()
    splits.set_part_category(db, "sains", 0, pc_parent[0], toiletries)
    assert splits.latest_event_id(db, "sains") > before
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = 'sains'").fetchone()[0] == 2


def test_a_category_that_is_not_in_its_parent_is_refused(db):
    parent, groceries, coffee, toiletries = _two_part_split(db)
    before = splits.latest_event_id(db, "sains")
    with pytest.raises(ValueError):
        splits.set_part_category(db, "sains", 0, parent, toiletries)   # toiletries isn't under Food & Drink
    assert splits.latest_event_id(db, "sains") == before


def test_a_payment_that_is_not_split_is_refused(db):
    insert_transaction(db, "plain", amount=-4.00, merchant_name="Pret")
    with pytest.raises(ValueError, match="isn't split"):
        splits.set_part_category(db, "plain", 0, 1, None)
