"""The taxonomy reviewer as an agent: it can read the rules, the past decisions and the figures with tools before it
answers, and whatever it answers still has to pass the guardrails, including the history guard."""
import json
from types import SimpleNamespace

from taxonomy_review import (
    TOOLS, blocked_moves_from, decision_rows, filter_proposals, review_subcategory, run_tool,
)

TAX = {"Food & Drink": ["Lunches Out"], "Transfers": ["Inbound Transfer"], "Income": ["Refunds"]}
FORWARD = ("Food & Drink", "Lunches Out", "Transfers", "Inbound Transfer")


def _decision(status, source, target):
    return {"status": status, "source_parent": source[0], "source_sub": source[1],
            "target_parent": target[0], "target_sub": target[1]}


# ── The history guard ─────────────────────────────────────────────────────────

def test_an_applied_move_is_settled_in_both_directions():
    blocked = blocked_moves_from([_decision("applied", FORWARD[:2], FORWARD[2:])])
    assert FORWARD in blocked
    assert (FORWARD[2], FORWARD[3], FORWARD[0], FORWARD[1]) in blocked


def test_a_denied_move_is_not_offered_again_but_its_reverse_still_is():
    blocked = blocked_moves_from([_decision("denied", FORWARD[:2], FORWARD[2:])])
    assert FORWARD in blocked
    assert (FORWARD[2], FORWARD[3], FORWARD[0], FORWARD[1]) not in blocked


def test_the_filter_refuses_a_move_that_reverses_an_applied_one():
    proposal = {"action": "move", "target_sub": "Inbound Transfer", "rationale": "Belongs there.",
                "evidence_ids": [f"tx_{i}" for i in range(8)]}
    reverse = ("Income", "Refunds", "Transfers", "Inbound Transfer")
    kept = filter_proposals([proposal], source_size=10, valid_ids={f"tx_{i}" for i in range(10)}, taxonomy=TAX,
                            source_parent="Income", source_sub="Refunds", blocked_moves={reverse})
    assert kept == []
    allowed = filter_proposals([proposal], source_size=10, valid_ids={f"tx_{i}" for i in range(10)}, taxonomy=TAX,
                               source_parent="Income", source_sub="Refunds")
    assert len(allowed) == 1


def test_decision_rows_reads_applied_and_denied_proposals_only(db):
    db.execute("""INSERT INTO taxonomy_proposals
        (id, parent_name, source_sub, action, target_parent, proposed_sub, rationale, evidence_ids, status,
         proposed_at, run_key)
        VALUES (1, 'Transfers', 'Inbound Transfer', 'move', 'Income', 'Refunds', 'x', '[]', 'applied', NOW(), '2026-10'),
               (2, 'Food & Drink', 'Lunches Out', 'create', 'Food & Drink', 'Breakfasts', 'x', '[]', 'pending',
                NOW(), '2026-11')""")
    rows = decision_rows()
    assert [(r["status"], r["source_sub"], r["target_sub"]) for r in rows] == [("applied", "Inbound Transfer", "Refunds")]


# ── The reviewer's tool loop ──────────────────────────────────────────────────

class _FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


class _FakeClient:
    def __init__(self, replies):
        self.messages = _FakeMessages(replies)


def _tool_turn(name, args, tool_id="t1"):
    return SimpleNamespace(stop_reason="tool_use", usage=None,
                           content=[SimpleNamespace(type="tool_use", id=tool_id, name=name, input=args)])


def _text_turn(text):
    return SimpleNamespace(stop_reason="end_turn", usage=None, content=[SimpleNamespace(type="text", text=text)])


def _rows(n=10):
    # Each row differs in its context, so none is "indistinguishable" from another and no evidence gets expanded.
    return [{"id": f"tx_{i}", "amount": -3.0, "merchant": "Pret A Manger", "merchant_name": "Pret A Manger",
             "counterparty_name": None, "description": None, "context": f"lunch {i}"} for i in range(n)]


def test_the_reviewer_asks_for_a_tool_then_answers_with_what_it_learned(db):
    client = _FakeClient([_tool_turn("decision_history", {}), _text_turn("[]")])
    assert review_subcategory(client, "Food & Drink", "Lunches Out", _rows(), TAX) == []
    calls = client.messages.calls
    assert calls[0]["tools"] == TOOLS
    results = calls[1]["messages"][-1]["content"]
    assert results[0]["tool_use_id"] == "t1"
    assert json.loads(results[0]["content"]) == {"decisions": []}


def test_a_proposal_that_reverses_a_past_decision_is_refused_however_it_was_reached(db):
    proposal = [{"action": "move", "target_sub": "Inbound Transfer", "target_parent": "Transfers",
                 "rationale": "Belongs there.", "evidence_ids": [f"tx_{i}" for i in range(8)]}]
    answer = _text_turn(json.dumps(proposal))
    allowed = review_subcategory(_FakeClient([answer]), "Food & Drink", "Lunches Out", _rows(), TAX)
    assert len(allowed) == 1
    refused = review_subcategory(_FakeClient([answer]), "Food & Drink", "Lunches Out", _rows(), TAX,
                                 blocked_moves={FORWARD})
    assert refused == []


def test_the_tool_loop_gives_up_and_proposes_nothing_if_the_reviewer_never_answers(db):
    client = _FakeClient([_tool_turn("decision_history", {}, tool_id=f"t{i}") for i in range(10)])
    assert review_subcategory(client, "Food & Drink", "Lunches Out", _rows(), TAX) == []


def test_a_bad_tool_call_returns_an_error_for_the_reviewer_rather_than_failing_the_review(db):
    ctx = {"parent": "Food & Drink", "subcategory": "Lunches Out", "rows": _rows(), "roles": {}}
    out = run_tool("role_impact", {"evidence_ids": ["tx_0"]}, ctx)   # no target given
    assert "error" in out


def test_the_rule_impact_tool_reports_rules_on_the_group(db):
    from tests.local_helpers import ensure_category, insert_transaction
    import rule_store
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    rule_store.add_rule({"name": "Pret", "match_field": "merchant_name", "match_type": "contains",
                         "match_value": "pret", "auto_context": "", "auto_skip": False, "subcategory_id": lunches})
    ctx = {"parent": "Food & Drink", "subcategory": "Lunches Out", "rows": _rows(), "roles": {}}
    out = run_tool("rule_impact", {"evidence_ids": [f"tx_{i}" for i in range(10)]}, ctx)
    assert [r["name"] for r in out["repoint"]] == ["Pret"]
