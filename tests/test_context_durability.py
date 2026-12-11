"""Context and placement kept apart, so the categories can be wiped and rebuilt
from the context: every label keeps the names it was filed under, and whether
you chose it; a quick tap keeps the subcategory tapped, not its name as context."""
import payment_store
import taxonomy_edit
from database_functions import apply_quick_tap_classifications, get_con
from llm_labelling import _format_transaction
from subcategory_profiles import upsert_parent, upsert_subcategory
from tests.local_helpers import write_to_db
from transaction_reads import get_transaction


def _txn(id="tx_1", user_context="morning coffee"):
    return {"id": id, "user_context": user_context, "received_at": "2026-01-15T10:00:00",
            "enriched_at": "2026-01-15T10:00:01",
            "payload": {"data": {"amount": -350, "currency": "GBP", "description": "NERO",
                                 "merchant": {"name": "Caffe Nero"}, "created": "2026-01-15T10:00:00Z"}}}


def _coffee():
    pid = upsert_parent("Food & Drink")
    return pid, upsert_subcategory("Coffee Shops", pid)


def _tap(txn_id, subcategory_id):
    """A quick tap, as the server records it (server_db.record_context)."""
    get_con().execute(
        """INSERT INTO context_events (txn_id, user_context, source, tapped_subcategory_id)
           VALUES (%s, NULL, 'telegram', %s)""", [txn_id, subcategory_id])


def _labels(txn_id="tx_1"):
    return [tuple(r) for r in get_con().execute(
        "SELECT source, placed_as, by_owner FROM label_events WHERE txn_id = %s ORDER BY event_id", [txn_id])]


class TestQuickTap:
    def test_a_tap_is_filed_from_the_subcategory_tapped(self, db):
        _, sub = _coffee()
        write_to_db(get_con(), [_txn(user_context=None)])
        _tap("tx_1", sub)
        assert apply_quick_tap_classifications() == 1
        t = get_transaction("tx_1")
        assert (t["user_context"], t["llm_subcategory"], t["llm_model"]) == (None, "Coffee Shops", "quick-tap")
        assert _labels() == [("quick_tap", "Food & Drink › Coffee Shops", True)]

    def test_a_tap_on_a_category_deleted_since_is_left_for_the_classifier_with_the_tap(self, db):
        _, sub = _coffee()
        write_to_db(get_con(), [_txn(user_context=None)])
        _tap("tx_1", sub)
        taxonomy_edit.delete_subcategory(sub)
        assert apply_quick_tap_classifications() == 0
        assert "Owner tapped: Food & Drink › Coffee Shops" in _format_transaction(get_transaction("tx_1"))


class TestPlacedAs:
    def test_survives_a_rename_and_a_wipe(self, db):
        pid, sub = _coffee()
        write_to_db(get_con(), [_txn()])
        payment_store.update_classification("tx_1", "Food & Drink", "Coffee Shops", None, "manual")
        taxonomy_edit.edit_subcategory(sub, "Cafés", pid)
        taxonomy_edit.wipe_taxonomy()
        assert _labels() == [("manual", "Food & Drink › Coffee Shops", True), ("manual", None, False)]
        # ...and the context it was all for is still there.
        assert get_transaction("tx_1")["user_context"] == "morning coffee"

    def test_a_category_alone(self, db):
        upsert_parent("Food & Drink")
        write_to_db(get_con(), [_txn()])
        payment_store.update_classification("tx_1", "Food & Drink", None, 0.9, "claude-x")
        assert _labels() == [("llm", "Food & Drink", False)]


class TestByOwner:
    def test_only_your_own_choices_count(self, db):
        pid, sub = _coffee()
        other = upsert_subcategory("Bakery", pid)
        write_to_db(get_con(), [_txn(id) for id in ("tx_1", "tx_2", "tx_3")])
        payment_store.update_classification("tx_1", "Food & Drink", "Coffee Shops", 0.9, "claude-x")
        payment_store.update_classification("tx_2", "Food & Drink", "Coffee Shops", None, "manual")
        payment_store.update_classification("tx_3", "Food & Drink", "Coffee Shops", None, "category-proposal")
        taxonomy_edit.move_all_transactions(sub, other)  # a restructure, not a call on each payment
        assert [_labels(t)[0][2] for t in ("tx_1", "tx_2", "tx_3")] == [False, True, True]
        assert {_labels(t)[1] for t in ("tx_1", "tx_2", "tx_3")} == {("manual", "Food & Drink › Bakery", False)}
