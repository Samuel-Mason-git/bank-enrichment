"""The classification error table: flagging a classification (classification_flags), the taxonomy change log
(taxonomy_changes), the views classifier_errors and taxonomy_moves, and the two sections on AI usage."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import classification_flags
import llm_calls
import taxonomy_edit
from tests.local_helpers import ensure_category, insert_transaction

_DASHBOARD_PATH = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _app(page: str) -> AppTest:
    at = AppTest.from_file(_DASHBOARD_PATH, default_timeout=30)
    at.switch_page(f"views/{page}.py")
    return at.run()


@pytest.fixture(autouse=True)
def _clear_cache():
    import streamlit as st
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def _classified(db, txn_id, prompt_version, sub=("Food & Drink", "Groceries"), call_at="2026-10-01 09:00",
                label_at="2026-10-01 10:00"):
    """A payment the classifier labelled, with the call that did it."""
    insert_transaction(db, txn_id, amount=-10, merchant_name="Shop")
    parent_id, sub_id = ensure_category(db, *sub)
    db.execute("""INSERT INTO llm_calls (started_at, job, prompt_version, model, txn_ids)
                  VALUES (%s, 'classify_subcategories', %s, 'claude-sonnet-4-6', %s)""",
               [call_at, prompt_version, json.dumps([txn_id])])
    return db.execute(
        """INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, model, set_at)
           VALUES (%s, %s, %s, 'llm', 'claude-sonnet-4-6', %s) RETURNING event_id""",
        [txn_id, parent_id, sub_id, label_at]).fetchone()[0]


def _count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_a_flag_is_in_classifier_errors_only(db):
    _classified(db, "t1", "v1")
    classification_flags.flag_classification("t1", "not groceries")
    assert _count(db, "classification_flags") == 1
    assert _count(db, "classifier_errors") == 1
    assert _count(db, "taxonomy_moves") == 0
    row = db.execute("SELECT txn_id, prompt_version, model, note FROM classifier_errors").fetchone()
    assert row == ("t1", "v1", "claude-sonnet-4-6", "not groceries")


def test_flagging_writes_nothing_else(db):
    _classified(db, "t1", "v1")
    before = {t: _count(db, t) for t in ("label_events", "transactions_raw", "split_events", "subcategories",
                                         "parent_categories", "taxonomy_changes")}
    classification_flags.flag_classification("t1")
    assert {t: _count(db, t) for t in before} == before


def test_a_manual_correction_alone_is_not_an_error(db):
    _classified(db, "t1", "v1")
    parent_id, sub_id = ensure_category(db, "Food & Drink", "Eating Out")
    db.execute("""INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, set_at)
                  VALUES ('t1', %s, %s, 'manual', '2026-10-02')""", [parent_id, sub_id])
    assert _count(db, "classifier_errors") == 0


def test_only_a_classifier_label_can_be_flagged(db):
    insert_transaction(db, "t1", amount=-10)
    parent_id, sub_id = ensure_category(db, "Food & Drink", "Groceries")
    db.execute("""INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, set_at)
                  VALUES ('t1', %s, %s, 'manual', '2026-10-02')""", [parent_id, sub_id])
    with pytest.raises(classification_flags.NotFlaggable):
        classification_flags.flag_classification("t1")
    assert _count(db, "classification_flags") == 0


def test_a_rename_is_in_taxonomy_moves_only(db):
    _classified(db, "t1", "v1")
    _classified(db, "t2", "v1")
    _, sub_id = ensure_category(db, "Food & Drink", "Groceries")
    parent_id = db.execute("SELECT parent_id FROM subcategories WHERE id = %s", [sub_id]).fetchone()[0]
    taxonomy_edit.edit_subcategory(sub_id, "Supermarkets", parent_id)
    assert _count(db, "taxonomy_changes") == 1
    assert _count(db, "classification_flags") == 0
    assert _count(db, "classifier_errors") == 0
    rows = db.execute("SELECT kind, old_name, new_name, txn_id FROM taxonomy_moves ORDER BY txn_id").fetchall()
    assert rows == [("rename", "Groceries", "Supermarkets", "t1"), ("rename", "Groceries", "Supermarkets", "t2")]


def test_editing_a_subcategory_without_a_change_logs_nothing(db):
    _, sub_id = ensure_category(db, "Food & Drink", "Groceries")
    parent_id = db.execute("SELECT parent_id FROM subcategories WHERE id = %s", [sub_id]).fetchone()[0]
    taxonomy_edit.edit_subcategory(sub_id, "Groceries", parent_id)
    assert _count(db, "taxonomy_changes") == 0


def test_merge_and_delete_are_logged(db):
    _classified(db, "t1", "v1")
    _, a = ensure_category(db, "Food & Drink", "Groceries")
    _, b = ensure_category(db, "Food & Drink", "Eating Out")
    taxonomy_edit.move_all_transactions(a, b)
    taxonomy_edit.delete_subcategory(b)
    kinds = db.execute("SELECT kind, merged_into_id FROM taxonomy_changes ORDER BY change_id").fetchall()
    assert kinds == [("merge", b), ("delete", None)]
    assert _count(db, "classifier_errors") == 0


def test_errors_per_prompt_version_match_a_hand_count(db):
    # Hand count: v1 labelled four payments and three were flagged (two in October, one in November);
    # v2 labelled two and one was flagged (November). One v1 payment was corrected by hand but never flagged.
    for txn in ("a", "b", "c", "d"):
        _classified(db, txn, "v1")
    for txn in ("e", "f"):
        _classified(db, txn, "v2", call_at="2026-10-05 09:00", label_at="2026-10-05 10:00")
    parent_id, sub_id = ensure_category(db, "Food & Drink", "Eating Out")
    db.execute("""INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, set_at)
                  VALUES ('d', %s, %s, 'manual', '2026-10-06')""", [parent_id, sub_id])
    for txn, when in (("a", "2026-10-10 12:00"), ("b", "2026-10-11 12:00"), ("c", "2026-11-02 12:00"),
                      ("e", "2026-11-03 12:00")):
        classification_flags.flag_classification(txn)
        db.execute("UPDATE classification_flags SET flagged_at = %s WHERE txn_id = %s", [when, txn])
    assert llm_calls.classifier_errors_by_month() == [
        {"month": "2026-11", "prompt_version": "v1", "errors": 1},
        {"month": "2026-11", "prompt_version": "v2", "errors": 1},
        {"month": "2026-10", "prompt_version": "v1", "errors": 2},
    ]


def test_ai_page_empty_states(db):
    at = _app("ai")
    assert not at.exception
    captions = [c.value for c in at.caption]
    assert "No classifier errors flagged." in captions
    assert any(m.value == "**Taxonomy moves**" for m in at.markdown)


def test_ai_page_shows_flags_and_moves(db):
    _classified(db, "t1", "v1")
    classification_flags.flag_classification("t1")
    _, sub_id = ensure_category(db, "Food & Drink", "Groceries")
    parent_id = db.execute("SELECT parent_id FROM subcategories WHERE id = %s", [sub_id]).fetchone()[0]
    taxonomy_edit.edit_subcategory(sub_id, "Supermarkets", parent_id)
    at = _app("ai")
    assert not at.exception
    assert "No classifier errors flagged." not in [c.value for c in at.caption]
    frames = [d.value for d in at.dataframe]
    assert any("Prompt version" in f.columns and f["Flagged"].tolist() == [1] for f in frames)
    assert any("Was" in f.columns and f["Payments"].tolist() == [1] for f in frames)


def test_transactions_row_flag_button_writes_one_flag(db):
    _classified(db, "t1", "v1")
    at = _app("transactions")
    assert not at.exception
    button = next(b for b in at.button if b.label == "This classification is wrong")
    button.click().run()
    assert not at.exception
    assert _count(db, "classification_flags") == 1
    assert _count(db, "classifier_errors") == 1
    assert _count(db, "taxonomy_moves") == 0
