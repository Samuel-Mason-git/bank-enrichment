"""A payment linked to a refund can't be split, on either side of the link. The parts view nets refund links only
on unsplit payments, so a split would silently drop the netting. Unlinking first makes it possible again."""
import pytest

import refund_store as rs
import splits
from tests.local_helpers import ensure_category, insert_transaction, label


def _linked_pair(db):
    insert_transaction(db, "shop", amount=-40.0, description="CORNER SHOP", merchant_name="Corner Shop",
                       created_at="2026-08-10 12:00:00")
    insert_transaction(db, "back", amount=40.0, description="REFUND", merchant_name="Corner Shop",
                       created_at="2026-08-12 12:00:00")
    parent, sub = ensure_category(db, "Food & Drink", "Groceries")
    label(db, "shop", "Food & Drink", "Groceries")
    rs.link(db, "back", "shop")
    return parent


def _two_parts(parent):
    return [{"parent_id": parent, "subcategory_id": None, "pence": 2000},
            {"parent_id": parent, "subcategory_id": None, "pence": 2000}]


def test_a_linked_original_cannot_be_split(db):
    parent = _linked_pair(db)
    with pytest.raises(ValueError, match="linked to a refund"):
        splits.save(db, "shop", _two_parts(parent), "dashboard")
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = 'shop'").fetchone()[0] == 0


def test_a_linked_refund_cannot_be_split(db):
    parent = _linked_pair(db)
    with pytest.raises(ValueError, match="linked to a refund"):
        splits.save(db, "back", _two_parts(parent), "dashboard")
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = 'back'").fetchone()[0] == 0


def test_after_unlinking_the_payment_can_be_split(db):
    parent = _linked_pair(db)
    rs.unlink(db, "back")
    splits.save(db, "shop", _two_parts(parent), "dashboard")
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = 'shop'").fetchone()[0] == 1


def test_clearing_a_split_is_still_allowed_on_a_linked_payment(db):
    _linked_pair(db)
    splits.save(db, "shop", [], "dashboard")
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = 'shop'").fetchone()[0] == 1


def test_is_linked_is_true_on_both_sides_and_false_once_unlinked(db):
    _linked_pair(db)
    assert rs.is_linked(db, "shop") and rs.is_linked(db, "back")
    rs.unlink(db, "back")
    assert not rs.is_linked(db, "shop") and not rs.is_linked(db, "back")
