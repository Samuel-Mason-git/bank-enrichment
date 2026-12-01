"""Refunds: suggesting the payment a refund returns, linking and unlinking it, and what the link does to the figures.
Every rule in refund_store's docstring has a test for both the case it allows and the case it refuses."""
import pytest

import refund_store as rs
from tests.local_helpers import ensure_category, insert_transaction, label


def _shop(db, tid="shop", amount=-40.0, merchant="Corner Shop", created="2026-08-10 12:00:00", counterparty=None,
          skipped=False):
    insert_transaction(db, tid, amount=amount, description=merchant.upper(), merchant_name=merchant,
                       counterparty_name=counterparty, created_at=created, skipped=skipped)
    ensure_category(db, "Food & Drink", "Groceries")
    label(db, tid, "Food & Drink", "Groceries")
    return tid


def _refund(db, tid="back", amount=40.0, merchant="Corner Shop", created="2026-08-12 12:00:00", is_load=False):
    insert_transaction(db, tid, amount=amount, description="REFUND", merchant_name=merchant, created_at=created,
                       is_load=is_load)
    return tid


def _category(db):
    """The category the shop payments are filed under (the helpers above file them there already)."""
    return ensure_category(db, "Food & Drink", "Groceries")


# ── suggesting ───────────────────────────────────────────────────────────────

def test_a_refund_from_the_same_merchant_is_suggested_with_the_exact_amount(db):
    _shop(db)
    _refund(db)
    _category(db)
    suggestion = rs.suggest(db, "back")
    assert suggestion["original_txn_id"] == "shop" and suggestion["amount_pence"] == 4000


def test_a_different_merchant_is_not_suggested(db):
    _shop(db)
    _refund(db, merchant="Another Shop")
    assert rs.suggest(db, "back") is None


def test_a_refund_outside_the_window_is_not_suggested(db):
    _shop(db, created="2026-01-01 12:00:00")
    _refund(db, created="2026-08-12 12:00:00")
    assert rs.suggest(db, "back") is None


def test_a_refund_with_no_payee_is_not_suggested(db):
    _shop(db, merchant="")
    _refund(db, merchant="")
    assert rs.suggest(db, "back") is None


def test_a_payment_that_came_after_the_refund_is_not_suggested(db):
    _shop(db, created="2026-08-15 12:00:00")
    _refund(db, created="2026-08-12 12:00:00")
    assert rs.suggest(db, "back") is None


def test_a_skipped_payment_is_not_suggested(db):
    _shop(db, skipped=True)
    _refund(db)
    assert rs.suggest(db, "back") is None


def test_the_exact_amount_is_preferred_over_the_nearest_in_time(db):
    _shop(db, tid="far", amount=-30.0, created="2026-08-11 12:00:00")
    _shop(db, tid="exact", amount=-40.0, created="2026-08-01 12:00:00")
    _refund(db, amount=40.0)
    assert rs.suggest(db, "back")["original_txn_id"] == "exact"


# ── linking ──────────────────────────────────────────────────────────────────

def test_linking_nets_the_original_and_the_refund_in_the_figures(db):
    _category(db)
    _shop(db)
    _refund(db)
    assert rs.link(db, "back", "shop") == 4000
    rows = db.execute("SELECT txn_id, amount FROM transaction_lines ORDER BY txn_id").fetchall()
    assert dict((r[0], float(r[1])) for r in rows) == {"shop": -0.0, "back": 0.0}


def test_a_partial_refund_leaves_the_rest_of_the_original_standing(db):
    _category(db)
    _shop(db, amount=-40.0)
    _refund(db, amount=15.0)
    assert rs.link(db, "back", "shop") == 1500
    shop_amount = float(db.execute("SELECT amount FROM transaction_lines WHERE txn_id = 'shop'").fetchone()[0])
    assert shop_amount == pytest.approx(-25.0)


def test_several_refunds_can_give_back_one_payment_but_not_more_than_it(db):
    _category(db)
    _shop(db, amount=-40.0)
    _refund(db, tid="r1", amount=25.0)
    _refund(db, tid="r2", amount=25.0, created="2026-08-13 12:00:00")
    assert rs.link(db, "r1", "shop") == 2500
    assert rs.link(db, "r2", "shop") == 1500          # only £15 of the £40 is left to give back
    assert [r["refund_txn_id"] for r in rs.refunds_of(db, "shop")] == ["r2", "r1"]


def test_a_refund_linked_twice_is_refused_until_it_is_unlinked(db):
    _category(db)
    _shop(db)
    _refund(db)
    rs.link(db, "back", "shop")
    with pytest.raises(ValueError, match="already linked"):
        rs.link(db, "back", "shop")


def test_unlinking_puts_the_payment_back_as_it_was(db):
    _category(db)
    _shop(db)
    _refund(db)
    rs.link(db, "back", "shop")
    rs.unlink(db, "back")
    assert rs.link_of(db, "back") is None
    assert rs.refunds_of(db, "shop") == []
    shop_amount = float(db.execute("SELECT amount FROM transaction_lines WHERE txn_id = 'shop'").fetchone()[0])
    assert shop_amount == -40.0


def test_unlinking_something_not_linked_is_refused(db):
    _refund(db)
    with pytest.raises(ValueError, match="isn't linked"):
        rs.unlink(db, "back")


@pytest.mark.parametrize("case", ["money out as a refund", "top-up as a refund", "money in as the original",
                                  "a skipped payment", "a split payment", "outside the window", "itself"])
def test_a_link_that_breaks_a_rule_is_refused(db, case):
    _category(db)
    _shop(db, tid="shop", amount=-40.0)
    _refund(db, tid="back", amount=40.0)
    if case == "money out as a refund":
        insert_transaction(db, "wrong", amount=-40.0, description="x", merchant_name="Corner Shop",
                           created_at="2026-08-12 12:00:00")
        target, original = "wrong", "shop"
    elif case == "top-up as a refund":
        insert_transaction(db, "topup", amount=40.0, description="x", merchant_name="Corner Shop",
                           created_at="2026-08-12 12:00:00", is_load=True)
        target, original = "topup", "shop"
    elif case == "money in as the original":
        target, original = "back", "back"
    elif case == "a skipped payment":
        insert_transaction(db, "old", amount=-40.0, description="x", merchant_name="Corner Shop",
                           created_at="2026-08-10 12:00:00", skipped=True)
        target, original = "back", "old"
    elif case == "a split payment":
        from payment_store import label_ids
        parent, groceries = label_ids("Food & Drink", "Groceries")
        db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('shop', %s, 'dashboard')",
                   ['[{"parent_id": %d, "subcategory_id": %d, "pence": 2000}, '
                    '{"parent_id": %d, "subcategory_id": %d, "pence": 2000}]' % (parent, groceries, parent, groceries)])
        target, original = "back", "shop"
    elif case == "outside the window":
        insert_transaction(db, "old", amount=-40.0, description="x", merchant_name="Corner Shop",
                           created_at="2025-01-01 12:00:00")
        target, original = "back", "old"
    else:
        target, original = "back", "back"
    with pytest.raises(ValueError):
        rs.link(db, target, original)
    assert rs.link_of(db, target) is None
