"""Answering a rule suggestion, from the dashboard's Rules page or the Telegram card: one shared decision, so either
makes the same rule, and answering twice (or in both places at once) makes only one."""
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions
import proposal_answers
import rule_store
from database_functions import get_con

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _suggest(con, id=1, subcategory="Groceries", value="Tesco"):
    con.execute(
        """INSERT INTO rule_suggestions
           (id, match_field, match_value, category, subcategory, txn_count, auto_context, llm_reasoning, status,
            proposed_at)
           VALUES (%s, 'merchant_name', %s, 'Food & Drink', %s, 7, 'Weekly shop', 'Always groceries.', 'pending',
                   NOW())""",
        [id, value, subcategory])


def _status(con, id=1):
    row = con.execute("SELECT status FROM rule_suggestions WHERE id = %s", [id]).fetchone()
    return row[0] if row else None


class TestDecide:
    def test_approving_makes_an_exact_rule_with_a_fixed_placement(self, db):
        database_functions._seed_taxonomy()
        _suggest(db)
        d = proposal_answers.answer_rule(get_con(), 1, approve=True)
        assert d.outcome == "approved" and _status(db) == "approved"
        [rule] = rule_store.get_rules()
        assert (rule["match_field"], rule["match_type"], rule["match_value"], rule["auto_context"],
                rule["category"], rule["subcategory"]) == \
            ("merchant_name", "exact", "Tesco", "Weekly shop", "Food & Drink", "Groceries")

    def test_no_thanks_makes_no_rule(self, db):
        database_functions._seed_taxonomy()
        _suggest(db)
        assert proposal_answers.answer_rule(get_con(), 1, approve=False).outcome == "denied"
        assert _status(db) == "denied" and rule_store.get_rules() == []

    def test_answering_twice_makes_one_rule(self, db):
        database_functions._seed_taxonomy()
        _suggest(db)
        proposal_answers.answer_rule(get_con(), 1, approve=True)
        again = proposal_answers.answer_rule(get_con(), 1, approve=True)
        assert (again.outcome, again.status) == ("already", "approved")
        assert len(rule_store.get_rules()) == 1

    def test_a_category_deleted_since_drops_the_suggestion(self, db):
        database_functions._seed_taxonomy()
        _suggest(db, subcategory="Gone")
        assert proposal_answers.answer_rule(get_con(), 1, approve=True).outcome == "category_gone"
        assert _status(db) is None and rule_store.get_rules() == []

    def test_a_suggestion_that_isnt_there(self, db):
        assert proposal_answers.answer_rule(get_con(), 99, approve=True).outcome == "missing"


def _rules_page():
    st.cache_data.clear()
    at = AppTest.from_file(DASHBOARD, default_timeout=60)
    at.switch_page("views/rules.py")
    return at.run()


def test_the_rules_page_lists_a_suggestion_and_creates_the_rule(db):
    database_functions._seed_taxonomy()
    _suggest(db)
    _suggest(db, id=2, value="Aldi")
    at = _rules_page()
    assert not at.exception
    assert any(s.value == "Suggested rules (2)" for s in at.subheader)
    assert any("Always groceries." in c.value for c in at.caption)
    next(b for b in at.button if b.key == "rulesug_yes_1").click().run()
    assert not at.exception
    assert any("Rule made" in s.value and "Tesco" in s.value for s in at.success)
    assert _status(db, 1) == "approved" and [r["match_value"] for r in rule_store.get_rules()] == ["Tesco"]
    assert any(s.value == "Suggested rules (1)" for s in at.subheader)
    next(b for b in at.button if b.key == "rulesug_no_2").click().run()
    assert _status(db, 2) == "denied"
    assert not any(s.value.startswith("Suggested rules") for s in at.subheader)


def test_the_overview_points_a_waiting_suggestion_to_the_rules_page(db):
    database_functions._seed_taxonomy()
    _suggest(db)
    st.cache_data.clear()
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    links = [p.label for p in at.get("page_link")] + [c.value for c in at.caption]
    assert any("1 rule suggestion waiting: answer on Rules" in text for text in links)


# ── New-category cards, second looks and category changes ──────────────────

OPTIONS = [
    {"parent_name": "Food & Drink", "subcategory_name": "Meal Deals", "parent_is_new": False,
     "rationale": "Lunch deals from supermarkets."},
    {"parent_name": "Lunch", "subcategory_name": "Work Lunches", "parent_is_new": True, "rationale": "A new parent."},
]


def _category_card(con, id=1):
    con.execute("""INSERT INTO category_proposals (id, options, txn_ids, examples, proposed_at)
                   VALUES (%s, %s, '["t1", "t2"]', '["£4.50 · M&S · Meal Deal"]', NOW())""",
                [id, __import__("json").dumps(OPTIONS)])


def _change(con, id=1):
    con.execute("""INSERT INTO taxonomy_proposals (id, action, parent_name, source_sub, proposed_sub, rationale,
                                                   evidence_ids, examples, run_key, proposed_at)
                   VALUES (%s, 'create', 'Food & Drink', 'Groceries', 'Top-up Shop', 'Small shops between the big one.',
                           '["a", "b", "c"]', '["£6.20 · Co-op"]', '2026-12', NOW())""", [id])


class TestCategoryAnswers:
    def test_picking_an_option_records_it_for_the_next_run(self, db):
        _category_card(db)
        d = proposal_answers.answer_category(get_con(), 1, "select", 1)
        assert (d.outcome, d.label) == ("selected", "Lunch › Work Lunches")
        assert db.execute("SELECT status, selected_option FROM category_proposals").fetchone() == ("selected", 1)

    def test_try_again_and_none_of_these(self, db):
        _category_card(db, 1)
        _category_card(db, 2)
        assert proposal_answers.answer_category(get_con(), 1, "regenerate").outcome == "regenerate"
        assert proposal_answers.answer_category(get_con(), 2, "denyall").outcome == "denied"
        assert db.execute("SELECT id, status, regenerate_requested FROM category_proposals ORDER BY id").fetchall() \
            == [(1, "denied", True), (2, "denied", False)]

    def test_a_second_answer_is_told_the_first(self, db):
        _category_card(db)
        proposal_answers.answer_category(get_con(), 1, "select", 0)
        again = proposal_answers.answer_category(get_con(), 1, "denyall")
        assert (again.outcome, again.status) == ("already", "selected")
        assert db.execute("SELECT selected_option FROM category_proposals").fetchone() == (0,)

    def test_a_category_change_approved_then_answered_again(self, db):
        _change(db)
        assert proposal_answers.answer_taxonomy(get_con(), 1, True).label == "Top-up Shop"
        again = proposal_answers.answer_taxonomy(get_con(), 1, False)
        assert (again.outcome, again.status) == ("already", "approved")
        assert proposal_answers.answer_taxonomy(get_con(), 9, True).outcome == "missing"


def _queue_page():
    st.cache_data.clear()
    at = AppTest.from_file(DASHBOARD, default_timeout=60)
    at.switch_page("views/queue.py")
    return at.run()


def test_the_queue_page_answers_a_new_category_card_and_a_category_change(db):
    _category_card(db)
    _change(db)
    at = _queue_page()
    assert not at.exception
    assert any(s.value == "Questions waiting for you (2)" for s in at.subheader)
    assert any("Lunch deals from supermarkets." in c.value for c in at.caption)
    next(b for b in at.button if b.key == "catprop_1_0").click().run()
    assert not at.exception
    assert any("Picked Food & Drink › Meal Deals" in s.value for s in at.success)
    next(b for b in at.button if b.key == "taxprop_1_yes").click().run()
    assert any("Approved Top-up Shop" in s.value for s in at.success)
    assert db.execute("SELECT status FROM category_proposals").fetchone() == ("selected",)
    assert db.execute("SELECT status FROM taxonomy_proposals").fetchone() == ("approved",)
    assert not any(s.value.startswith("Questions waiting") for s in at.subheader)
