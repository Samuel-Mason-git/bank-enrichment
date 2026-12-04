"""The queue's status for split payments: a split with every part in a category is classified; a split with a part
still waiting is not. A split has no category of its own, so the payment's own label doesn't decide it."""
import json

from payment_store import get_payment, get_queue_transactions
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


def _full_parts(parent, groceries, coffee):
    return [{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "a"},
            {"parent_id": parent, "subcategory_id": coffee, "pence": 370, "context": "b"}]


def test_a_newer_partial_split_supersedes_an_older_full_one(db):
    insert_transaction(db, "supa", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "supa", _full_parts(parent, groceries, coffee))
    _split(db, "supa", [{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "a"},
                        {"parent_id": None, "subcategory_id": None, "pence": 370, "context": "b"}])
    assert _status("supa") == "enriched"


def test_a_newer_full_split_supersedes_an_older_partial_one(db):
    insert_transaction(db, "supb", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "supb", [{"parent_id": None, "subcategory_id": None, "pence": 500, "context": "a"},
                        {"parent_id": None, "subcategory_id": None, "pence": 370, "context": "b"}])
    _split(db, "supb", _full_parts(parent, groceries, coffee))
    assert _status("supb") == "classified"


def test_clearing_a_split_leaves_the_payment_waiting(db):
    insert_transaction(db, "clr", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "clr", _full_parts(parent, groceries, coffee))
    _split(db, "clr", [])
    assert _status("clr") == "enriched"


def test_a_part_with_a_parent_but_no_subcategory_is_not_placed(db):
    insert_transaction(db, "parent-only", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _split(db, "parent-only", [{"parent_id": parent, "subcategory_id": groceries, "pence": 500, "context": "a"},
                               {"parent_id": parent, "subcategory_id": None, "pence": 370, "context": "b"}])
    assert _status("parent-only") == "enriched"


def test_a_fully_placed_split_not_yet_enriched_is_still_pending(db):
    insert_transaction(db, "unenriched", amount=-8.70, answered=False)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "unenriched", _full_parts(parent, groceries, coffee))
    assert _status("unenriched") == "pending"


def test_a_skipped_split_stays_skipped(db):
    insert_transaction(db, "skipped-split", amount=-8.70, enriched_at="2026-12-01 18:43:44",
                       user_context="Split: a, b", skipped=True)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "skipped-split", _full_parts(parent, groceries, coffee))
    assert _status("skipped-split") == "skipped"


def test_the_payment_page_agrees_with_the_queue(db):
    insert_transaction(db, "both", amount=-8.70, enriched_at="2026-12-01 18:43:44", user_context="Split: a, b")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _split(db, "both", _full_parts(parent, groceries, coffee))
    assert get_payment("both")["status"] == _status("both") == "classified"
