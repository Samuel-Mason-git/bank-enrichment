"""The taxonomy review's checks on what it's about to change: money in and out must stay in roles that fit them,
money going back belongs under Refunds, and each card says what else approving would disturb: the role
change in the figures and the rules that file the group. Pure checks first; the database ones after."""
import pytest

import rule_store
import taxonomy_review as tr
from taxonomy_review import annotate, filter_proposals, rule_coverage
from tests.local_helpers import ensure_category, insert_transaction

TAXONOMY = {
    "Food & Drink": ["Lunches Out", "Coffee Shops"],
    "Income": ["Salary"],
    "Transfers": ["Inbound Transfer"],
    "Transport": ["Public Transport"],
}
ROLES = {
    ("Food & Drink", None): "spend", ("Food & Drink", "Lunches Out"): "spend",
    ("Food & Drink", "Coffee Shops"): "spend",
    ("Income", None): "income", ("Income", "Salary"): "income",
    ("Transfers", None): "transfer", ("Transfers", "Inbound Transfer"): "transfer",
    ("Transport", None): "spend", ("Transport", "Public Transport"): "spend",
}
IDS = [f"tx_{i}" for i in range(8)]


def _create(name, parent, rationale="A different kind of spending.", ids=IDS):
    return {"action": "create", "target_sub": name, "target_parent": parent,
            "rationale": rationale, "evidence_ids": list(ids)}


def _move(name, rationale="Belongs here.", ids=IDS):
    return {"action": "move", "target_sub": name, "rationale": rationale, "evidence_ids": list(ids)}


def _filter(proposals, money_in, source_parent="Transfers", source_sub="Inbound Transfer", roles=ROLES):
    return filter_proposals(proposals, source_size=10, valid_ids=set(IDS), taxonomy=TAXONOMY,
                            source_parent=source_parent, source_sub=source_sub, roles=roles, money_in=money_in)


# ── Direction and roles ───────────────────────────────────────────────────────

def test_money_in_is_not_filed_as_spend():
    kept = _filter([_move("Lunches Out")], money_in=True)
    assert kept == []


def test_money_in_can_be_filed_as_income():
    kept = _filter([_move("Salary")], money_in=True, source_parent="Food & Drink", source_sub="Lunches Out")
    assert [p["target_sub"] for p in kept] == ["Salary"]


def test_money_out_is_not_filed_as_income():
    kept = _filter([_move("Salary")], money_in=False, source_parent="Food & Drink", source_sub="Lunches Out")
    assert kept == []


def test_a_new_category_under_income_is_judged_by_its_parents_role():
    assert _filter([_create("Gifts", "Income")], money_in=True, source_parent="Food & Drink",
                   source_sub="Lunches Out")
    assert _filter([_create("Gifts", "Income")], money_in=False, source_parent="Food & Drink",
                   source_sub="Lunches Out") == []


def test_without_roles_the_direction_checks_are_not_applied():
    kept = filter_proposals([_move("Lunches Out")], source_size=10, valid_ids=set(IDS), taxonomy=TAXONOMY,
                            source_parent="Transfers", source_sub="Inbound Transfer")
    assert [p["target_sub"] for p in kept] == ["Lunches Out"]


# ── Refund-shaped groups ──────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["Reimbursements", "Refunds", "Money Back", "Repayments", "Payback"])
def test_a_refund_shaped_category_is_refused(name):
    assert _filter([_create(name, "Income")], money_in=True, source_parent="Food & Drink",
                   source_sub="Lunches Out") == []


def test_a_rationale_about_money_back_is_refused_too():
    kept = _filter([_create("Gifts", "Income", rationale="These are refunds from the shop.")], money_in=True,
                   source_parent="Food & Drink", source_sub="Lunches Out")
    assert kept == []


# ── Rules that file the group ─────────────────────────────────────────────────

def _row(i, merchant):
    return {"id": f"t{i}", "amount": -3.0, "merchant_name": merchant, "counterparty_name": None, "description": None}


PRET = {"id": 1, "name": "Pret", "match_field": "merchant_name", "match_type": "contains", "match_value": "pret",
        "match_field_2": None}
ROWS = [_row(0, "Pret A Manger"), _row(1, "Pret A Manger"), _row(2, "Pret A Manger"), _row(9, "Tesco")]


def test_a_rule_that_catches_only_the_group_is_repointed():
    cov = rule_coverage([PRET], ROWS, {"t0", "t1", "t2"})
    assert [r["name"] for r in cov["repoint"]] == ["Pret"] and not cov["split"]


def test_a_rule_that_also_catches_payments_outside_the_group_is_left_for_a_person():
    cov = rule_coverage([PRET], ROWS, {"t0"})
    assert cov["repoint"] == [] and [r["name"] for r in cov["split"]] == ["Pret"]


def test_a_rule_on_a_condition_the_review_cannot_check_is_listed():
    amount_rule = {**PRET, "match_field": "amount", "match_type": "exact", "match_value": "-3"}
    assert [r["name"] for r in rule_coverage([amount_rule], ROWS, {"t0"})["unverifiable"]] == ["Pret"]
    scheme_rule = {**PRET, "match_field_2": "scheme", "match_type_2": "exact", "match_value_2": "uk_retail_pot"}
    assert [r["name"] for r in rule_coverage([scheme_rule], ROWS, {"t0"})["unverifiable"]] == ["Pret"]


def _amount_row(i, merchant, amount):
    return {**_row(i, merchant), "id": f"a{i}", "amount": amount}


def test_a_second_text_condition_is_checked_against_the_group():
    both = {**PRET, "match_field_2": "description", "match_type_2": "contains", "match_value_2": "lunch"}
    rows = [_row(0, "Pret A Manger") | {"description": "lunch"}, _row(1, "Pret A Manger") | {"description": "dinner"}]
    cov = rule_coverage([both], rows, {"t0"})
    assert cov["unverifiable"] == [] and cov["split"] == [] and cov["repoint"] == [both]


def test_an_amount_range_condition_is_checked_so_the_rule_moves_or_stays():
    # Like 'Heni repays Anthropic': a name plus an amount between £80 and £100.
    heni = {"id": 29, "name": "Heni repays Anthropic", "match_field": "counterparty_name", "match_type": "contains",
            "match_value": "HENI", "match_field_2": "amount", "match_type_2": "amount_range", "match_value_2": "80-100"}
    rows = [_amount_row(0, "x", -90.0) | {"counterparty_name": "HENI"},
            _amount_row(1, "x", -20.0) | {"counterparty_name": "HENI"},
            _amount_row(2, "x", -85.0) | {"counterparty_name": "HENI"}]
    assert rule_coverage([heni], rows, {"a0", "a2"})["repoint"] == [heni]
    assert [r["name"] for r in rule_coverage([heni], rows, {"a0"})["split"]] == ["Heni repays Anthropic"]
    assert rule_coverage([heni], rows, {"a1"})["unverifiable"] == []
    assert rule_coverage([heni], rows, {"a1"})["repoint"] == [] and rule_coverage([heni], rows, {"a1"})["split"] == []


def test_amount_direction_is_checked():
    out_rule = {**PRET, "match_field": "merchant_name", "match_type": "contains", "match_value": "pret",
                "match_field_2": "amount", "match_type_2": "amount_negative", "match_value_2": None}
    rows = [_amount_row(0, "Pret A Manger", -3.0), _amount_row(1, "Pret A Manger", 3.0)]
    assert rule_coverage([out_rule], rows, {"a0"})["repoint"] == [out_rule]


def test_a_rule_that_catches_nothing_in_the_group_is_not_listed():
    cov = rule_coverage([PRET], ROWS, {"t9"})
    assert all(not v for v in cov.values())


def test_the_card_says_when_the_role_changes_and_which_rules_move():
    proposal = {**_create("Breakfasts", "Food & Drink"), "parent_name": "Food & Drink",
                "source_sub": "Lunches Out", "target_sub": "Breakfasts", "evidence_ids": ["t0", "t1", "t2"]}
    out = annotate(proposal, ROWS, ROLES, [PRET])
    assert "Also moves the rule(s) 'Pret' to it." in out["rationale"]
    assert "from" not in out["rationale"], "spend to spend changes nothing in the figures"


def test_the_card_states_a_change_of_role_in_pounds():
    proposal = {**_create("Gifts", "Transfers"), "parent_name": "Food & Drink", "source_sub": "Lunches Out",
                "target_sub": "Gifts", "evidence_ids": ["t0", "t1", "t2"]}
    out = annotate(proposal, ROWS, ROLES, [])
    assert "moves £9.00 from spend to transfer" in out["rationale"]


# ── Database ──────────────────────────────────────────────────────────────────

def test_structural_findings_flag_refunds_filed_as_income(db):
    insert_transaction(db, "r1", amount=-10.0, llm_category="Income", llm_subcategory="Reimbursements")
    insert_transaction(db, "r2", amount=12.0, llm_category="Income", llm_subcategory="Reimbursements")
    findings = tr.structural_findings()
    assert any("Reimbursements is income, but its name says money back" in f for f in findings)
    assert any("1 payment(s) out are filed there" in f for f in findings)


def test_structural_findings_flag_a_spend_category_that_is_mostly_money_in(db):
    for i in range(8):
        insert_transaction(db, f"in_{i}", amount=5.0, llm_category="Food & Drink", llm_subcategory="Lunches Out")
    ensure_category(db, "Food & Drink", "Lunches Out")
    findings = tr.structural_findings()
    assert any("Lunches Out is spend, but most of its 8 payments are money in" in f for f in findings)


def test_structural_findings_are_quiet_for_a_sound_taxonomy(db):
    insert_transaction(db, "s1", amount=-3.0, llm_category="Food & Drink", llm_subcategory="Lunches Out")
    insert_transaction(db, "s2", amount=1500.0, llm_category="Income", llm_subcategory="Salary")
    assert tr.structural_findings() == []


def _approve(db, source_extra=None):
    """A Pret rule on Lunches Out, three Pret lunches and a Tesco shop there, and a proposal to split off the
    three Pret lunches as Breakfasts. Returns (proposal, the Lunches Out subcategory id)."""
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    for i in range(3):
        insert_transaction(db, f"pret_{i}", amount=-3.0, merchant_name="Pret A Manger",
                           llm_category="Food & Drink", llm_subcategory="Lunches Out")
    insert_transaction(db, "tesco", amount=-9.0, merchant_name="Tesco",
                       llm_category="Food & Drink", llm_subcategory="Lunches Out")
    if source_extra:
        insert_transaction(db, "pret_outside", amount=-3.0, merchant_name="Pret A Manger",
                           llm_category="Food & Drink", llm_subcategory="Lunches Out")
    rule_store.add_rule({"name": "Pret", "match_field": "merchant_name", "match_type": "contains",
                         "match_value": "pret", "auto_context": "", "auto_skip": False, "subcategory_id": lunches})
    proposal = {"id": 1, "parent_name": "Food & Drink", "source_sub": "Lunches Out", "action": "create",
                "target_parent": "Food & Drink", "proposed_sub": "Breakfasts",
                "evidence_ids": ["pret_0", "pret_1", "pret_2"]}
    return proposal


def _rule_sub(db):
    return db.execute("""SELECT s.name FROM rules r JOIN subcategories s ON s.id = r.subcategory_id
                         WHERE r.name = 'Pret'""").fetchone()[0]


def test_approving_a_group_moves_the_rule_that_caught_only_that_group(db):
    proposal = _approve(db)
    assert tr.apply_approved(proposal) == 3
    assert _rule_sub(db) == "Breakfasts"


def test_approving_a_group_leaves_a_rule_that_also_catches_other_payments(db):
    proposal = _approve(db, source_extra=True)
    tr.apply_approved(proposal)
    assert _rule_sub(db) == "Lunches Out"
