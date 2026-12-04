"""The queue's status for split payments: a split with every part in a category is classified; a split with a part
still waiting is not. A split has no category of its own, so the payment's own label doesn't decide it."""
import json

from payment_store import get_queue_transactions
from tests.local_helpers import ensure_category, insert_transaction


def _status(txn_id):
    return next(t["status"] for t in get_queue_transactions() if t["id"] == txn_id)


def _split(db, txn_id, parts):
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES (%s, %s, 'telegram')",
               [txn_id, json.dumps(parts)])


def test_a_split_with_every_part_in_a_category_is_classified(db):
    insert_transaction(db, "sains", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "sains", [{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "a"},
                         {"parent_id": parent, "subcategory_id": coffee, "pence": 370, "context": "b"}])
    assert _status("sains") == "classified"


def test_a_split_with_a_part_still_waiting_is_not_classified(db):
    insert_transaction(db, "sains2", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _split(db, "sains2", [{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "a"},
                          {"parent_id": None, "subcategory_id": None, "pence": 370, "context": "b"}])
    assert _status("sains2") == "enriched"


def test_an_unsplit_payment_still_waits_for_the_classifier(db):
    insert_transaction(db, "plain", amount=-4.00, enriched_at="2026-12-01 18:43:44", user_context="lunch")
    assert _status("plain") == "enriched"
