"""Sorting a saved split's parts: a sort that finishes after the split was changed again must not overwrite the newer
split, and a split payment is classified by its parts rather than as a whole."""
import pytest

from splits import Line
import splits
import split_classify
from tests.local_helpers import ensure_category, insert_transaction


def _tesco(db):
    insert_transaction(db, "tesco", amount=-50.0, description="Tesco", merchant_name="Tesco",
                       created_at="2026-08-10 12:00:00")


def _latest(db):
    row = db.execute("SELECT lines FROM split_events WHERE txn_id = 'tesco' ORDER BY event_id DESC LIMIT 1").fetchone()
    return row[0]


def test_a_sort_with_nothing_newer_is_saved_with_its_categories(db, monkeypatch):
    _tesco(db)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    parts = [Line(None, None, 2000, "groceries"), Line(None, None, 3000, "more groceries")]
    saved = splits.save_context_split(db, "tesco", parts, "telegram")

    def classify(client, parts_, merchant, total):
        return [Line(parent, groceries, 2000, "groceries"), parts_[1]]

    monkeypatch.setattr(split_classify, "classify_parts", classify)
    placed = split_classify.sort_saved_split(db, "tesco", parts, "telegram", object(), saved)
    assert placed is not None
    assert _latest(db)[0]["subcategory_id"] == groceries


def test_a_sort_is_not_saved_over_a_split_saved_while_it_ran(db, monkeypatch):
    _tesco(db)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    parts = [Line(None, None, 2000, "groceries"), Line(None, None, 3000, "coffee")]
    saved = splits.save_context_split(db, "tesco", parts, "telegram")

    def classify_while_user_saves_again(client, parts_, merchant, total):
        # the user saves a new split while the classifier is still working on the old one
        splits.save_context_split(db, "tesco", [Line(None, None, 1000, "a"), Line(None, None, 4000, "b")], "dashboard")
        return [Line(parent, groceries, 2000, "groceries"), Line(None, None, 3000, "coffee")]

    monkeypatch.setattr(split_classify, "classify_parts", classify_while_user_saves_again)
    result = split_classify.sort_saved_split(db, "tesco", parts, "telegram", object(), saved)

    assert result is None
    latest = _latest(db)
    assert [l["context"] for l in latest] == ["a", "b"]
    assert all(l["subcategory_id"] is None for l in latest)


def test_a_sort_adds_a_row_and_keeps_the_typed_one(db, monkeypatch):
    # split_events is append-only: the typed split stays, and the sorted one is the newest row. The bronze export
    # takes only new rows, so an edited row would never reach it.
    _tesco(db)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    parts = [Line(None, None, 2000, "groceries"), Line(None, None, 3000, "more groceries")]
    saved = splits.save_context_split(db, "tesco", parts, "dashboard")

    def classify(client, parts_, merchant, total):
        return [Line(parent, groceries, 2000, "groceries"), parts_[1]]

    monkeypatch.setattr(split_classify, "classify_parts", classify)
    split_classify.sort_saved_split(db, "tesco", parts, "dashboard", object(), saved)

    rows = db.execute("SELECT COUNT(*) FROM split_events WHERE txn_id = 'tesco'").fetchone()[0]
    assert rows == 2
    typed = db.execute("SELECT lines FROM split_events WHERE event_id = %s", [saved]).fetchone()[0]
    assert typed[0]["subcategory_id"] is None
    assert _latest(db)[0]["subcategory_id"] == groceries


def test_a_save_whose_context_fails_to_record_is_not_kept(db):
    # regression: the split used to be written before its context, so a failure left a split behind and a retry
    # saved it twice
    _tesco(db)

    def fail(con):
        raise RuntimeError("context failed")

    with pytest.raises(RuntimeError):
        splits.save_context_split(db, "tesco", [Line(None, None, 2000, "a"), Line(None, None, 3000, "b")],
                                  "telegram", record=fail)
    assert splits.latest_event_id(db, "tesco") is None


def test_saving_returns_the_new_event_id(db):
    _tesco(db)
    first = splits.save_context_split(db, "tesco", [Line(None, None, 2000, "a"), Line(None, None, 3000, "b")],
                                      "telegram")
    second = splits.save_context_split(db, "tesco", [Line(None, None, 1000, "c"), Line(None, None, 4000, "d")],
                                       "telegram")
    assert second > first
    assert splits.latest_event_id(db, "tesco") == second


def test_a_split_payment_is_not_the_classifiers_to_label_as_a_whole(db):
    _tesco(db)
    ensure_category(db, "Food & Drink", "Groceries")
    before = {r[0] for r in db.execute("SELECT id FROM needs_label").fetchall()}
    assert "tesco" in before
    splits.save_context_split(db, "tesco", [Line(None, None, 2000, "a"), Line(None, None, 3000, "b")], "telegram")
    after = {r[0] for r in db.execute("SELECT id FROM needs_label").fetchall()}
    assert "tesco" not in after
