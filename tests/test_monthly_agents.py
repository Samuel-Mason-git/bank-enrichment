"""The monthly agents (rules and taxonomy): their tools read the data, their loop answers only with findings it can
back up, their model comes from the Settings page, and they stay off when they're switched off or there's no key."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import app_settings
import checks_settings as CS
import rule_store
import run_monthly_checks as runner
from monthly_checks import agent as A
from monthly_checks import agents
from monthly_checks.report import FAIL, OK, WARN, Report
from tests.local_helpers import ensure_category, insert_transaction


# ── Parsing the agent's answer ────────────────────────────────────────────────

def test_findings_are_read_from_the_answer_and_malformed_ones_are_dropped():
    raw = ('Here you go: [{"severity": "warn", "title": "Pret is filed as coffee", "detail": "3 payments"},'
           ' {"severity": "ok", "title": "fine"}, {"severity": "fail", "title": ""}, "junk",'
           ' {"severity": "fail", "title": "Two rules disagree", "detail": "Pret and PRET"}]')
    found = A.parse_findings(raw)
    assert [f["title"] for f in found] == ["Pret is filed as coffee", "Two rules disagree"]


def test_findings_are_capped_so_one_run_cannot_flood_the_report():
    raw = json.dumps([{"severity": "warn", "title": f"t{i}"} for i in range(20)])
    assert len(A.parse_findings(raw)) == A.MAX_FINDINGS


def test_an_answer_with_no_array_is_an_error_not_an_empty_list():
    with pytest.raises(ValueError):
        A.parse_findings("I could not find anything.")


# ── The loop ──────────────────────────────────────────────────────────────────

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


def test_the_agent_calls_a_tool_then_answers_and_its_model_is_the_one_given(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    rule_store.add_rule({"name": "Pret", "match_field": "merchant_name", "match_type": "contains",
                         "match_value": "pret", "auto_context": "", "auto_skip": False, "subcategory_id": lunches})
    tools, handlers = agents.rules_tools(db)
    client = _FakeClient([_tool_turn("list_rules", {}),
                          _text_turn('[{"severity": "warn", "title": "Pret has no matches", "detail": "0 payments"}]')])
    found = A.investigate(client, "job", "instructions", "question", tools, handlers, model="claude-haiku-5-5")
    assert found == [{"severity": "warn", "title": "Pret has no matches", "detail": "0 payments"}]
    assert all(call["model"] == "claude-haiku-5-5" for call in client.messages.calls)
    tool_result = json.loads(client.messages.calls[1]["messages"][-1]["content"][0]["content"])
    assert tool_result["rules"][0]["name"] == "Pret"


def test_a_tool_the_agent_invents_is_answered_with_an_error_not_a_crash(db):
    tools, handlers = agents.rules_tools(db)
    client = _FakeClient([_tool_turn("run_sql", {"query": "DROP TABLE rules"}), _text_turn("[]")])
    assert A.investigate(client, "job", "i", "q", tools, handlers, model="m") == []
    result = json.loads(client.messages.calls[1]["messages"][-1]["content"][0]["content"])
    assert "no tool called" in result["error"]


def test_an_agent_that_never_answers_is_reported_and_the_deterministic_findings_stand(db):
    report = Report("rules")
    report.add(WARN, "a deterministic finding")
    tools, handlers = agents.rules_tools(db)
    client = _FakeClient([_tool_turn("list_rules", {}, tool_id=f"t{i}") for i in range(A.MAX_ROUNDS + 2)])
    A.run_agent(report, client, "job", "i", tools, handlers, model="m")
    titles = [f.title for f in report.findings]
    assert "a deterministic finding" in titles
    assert any(f.severity == WARN and "couldn't finish" in f.title for f in report.findings)


def test_agent_findings_are_added_marked_as_the_agents(db):
    report = Report("rules")
    report.add(WARN, "a deterministic finding")
    tools, handlers = agents.rules_tools(db)
    client = _FakeClient([_text_turn('[{"severity": "fail", "title": "Two rules disagree", "detail": "x"}]')])
    A.run_agent(report, client, "job", "i", tools, handlers, model="m")
    assert [f.title for f in report.findings] == ["a deterministic finding", "Agent: Two rules disagree"]


# ── The tools ─────────────────────────────────────────────────────────────────

def test_rule_matches_says_which_payments_a_rule_catches_and_how_they_are_filed(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    rule_store.add_rule({"name": "Pret", "match_field": "merchant_name", "match_type": "contains",
                         "match_value": "pret", "auto_context": "", "auto_skip": False, "subcategory_id": lunches})
    insert_transaction(db, "p1", amount=-3.0, merchant_name="Pret A Manger",
                       llm_category="Food & Drink", llm_subcategory="Coffee Shops")
    _, handlers = agents.rules_tools(db)
    out = handlers["rule_matches"](rule_id=1)
    assert out["checkable"] and out["count"] == 1
    assert out["payments"][0]["filed_as"] == "Food & Drink › Coffee Shops"


def test_rule_matches_declines_a_rule_it_cannot_check(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    rule_store.add_rule({"name": "Amount", "match_field": "amount", "match_type": "exact", "match_value": "-3",
                         "auto_context": "", "auto_skip": False, "subcategory_id": lunches})
    _, handlers = agents.rules_tools(db)
    assert handlers["rule_matches"](rule_id=1)["checkable"] is False


def test_the_category_tree_tool_gives_roles_and_counts(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    insert_transaction(db, "p1", amount=-3.0, llm_category="Food & Drink", llm_subcategory="Lunches Out")
    _, handlers = agents.taxonomy_tools(db)
    tree = handlers["category_tree"]()["categories"]
    lunch = next(c for c in tree if c["subcategory"] == "Lunches Out")
    assert lunch["role"] == "spend" and lunch["payments"] == 1 and lunch["money_in"] == 0


def test_the_subcategory_tool_gives_its_biggest_payees_and_rules(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    rule_store.add_rule({"name": "Pret", "match_field": "merchant_name", "match_type": "contains",
                         "match_value": "pret", "auto_context": "", "auto_skip": False, "subcategory_id": lunches})
    insert_transaction(db, "p1", amount=-3.0, merchant_name="Pret A Manger",
                       llm_category="Food & Drink", llm_subcategory="Lunches Out")
    _, handlers = agents.taxonomy_tools(db)
    out = handlers["subcategory_detail"](parent="Food & Drink", subcategory="Lunches Out")
    assert out["top_payees"][0]["payee"] == "Pret A Manger"
    assert out["rules"][0]["name"] == "Pret"


# ── Settings ──────────────────────────────────────────────────────────────────

def test_the_agents_default_to_haiku_and_are_on(db):
    assert app_settings.get(CS.MODEL) == "claude-haiku-5-5"
    assert app_settings.get(CS.AGENTS_ON) is True
    assert agents.model() == "claude-haiku-5-5"


def test_the_model_setting_refuses_a_model_it_does_not_offer(db):
    with pytest.raises(ValueError):
        app_settings.save(CS.MODEL, "claude-made-up-1")


def test_switching_the_agents_off_gives_no_client(db):
    app_settings.save(CS.AGENTS_ON, False)
    assert runner.make_client() is None


def test_no_anthropic_key_gives_no_client_but_the_checks_still_run(db, monkeypatch):
    import app_config
    monkeypatch.setattr(app_config, "anthropic_key", lambda: None)
    assert runner.make_client() is None


NOW = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)


def test_figures_and_health_never_get_an_agent(db, monkeypatch):
    called = []
    monkeypatch.setattr(agents, "review_rules", lambda *a: called.append("rules"))
    monkeypatch.setattr(agents, "review_taxonomy", lambda *a: called.append("taxonomy"))
    runner.run_check("figures", db, NOW, False, client=object())
    runner.run_check("health", db, NOW, False, client=object())
    assert called == []


def test_rules_and_taxonomy_get_their_agent_when_there_is_a_client(db, monkeypatch):
    seen = []
    client = object()
    monkeypatch.setattr(agents, "review_rules", lambda report, c, con: seen.append(("rules", c is client)))
    monkeypatch.setattr(agents, "review_taxonomy", lambda report, c, con: seen.append(("taxonomy", c is client)))
    runner.run_check("rules", db, NOW, False, client=client)
    runner.run_check("taxonomy", db, NOW, False, client=client)
    assert seen == [("rules", True), ("taxonomy", True)]
