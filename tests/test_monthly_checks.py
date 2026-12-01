"""The monthly checks: each one finds the problem it's for, stays quiet on a sound app, and reads only what the monitor
role is granted. The report model and the due logic are checked without a database; the checks themselves run
against the test Postgres."""
import inspect
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import rule_store
import taxonomy_review as tr
from monthly_checks import code_health, figures, health, report as R, rules, taxonomy
from tests.local_helpers import ensure_category, insert_transaction

REPO = Path(__file__).parent.parent
NOW = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)


def _statuses(report):
    return {f.title: f.severity for f in report.findings}


def _has(report, severity, fragment):
    return any(f.severity == severity and fragment in f.title for f in report.findings)


# ── Report and due logic (no database) ────────────────────────────────────────

def test_a_report_is_as_bad_as_its_worst_finding():
    r = R.Report("x")
    assert r.status == R.OK
    r.add(R.WARN, "w")
    assert r.status == R.WARN
    r.add(R.FAIL, "f")
    assert r.status == R.FAIL


def test_an_unknown_severity_is_refused():
    with pytest.raises(ValueError):
        R.Finding("maybe", "x")


def test_a_check_is_due_when_it_has_never_run_or_its_frequency_has_passed():
    assert R.is_due(None, "monthly", NOW)
    assert not R.is_due(NOW - timedelta(days=3), "weekly", NOW)
    assert R.is_due(NOW - timedelta(days=8), "weekly", NOW)
    assert not R.is_due(NOW - timedelta(days=20), "monthly", NOW)
    assert R.is_due(NOW - timedelta(days=29), "monthly", NOW)


def test_the_summary_says_all_clear_only_when_nothing_needs_a_look():
    r = R.Report("rules")
    r.add(R.OK, "fine")
    assert r.summary() == "rules: all clear"
    r.add(R.WARN, "look")
    assert r.summary() == "rules: 1 to look at"


# ── Code check (repository only) ──────────────────────────────────────────────

def _repo(tmp_path, big_lines=0, doc="", test_text="import splits\n"):
    (tmp_path / "src" / "pipeline").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "docs").mkdir(exist_ok=True)
    if big_lines:
        (tmp_path / "src" / "pipeline" / "huge.py").write_text("x = 1\n" * big_lines, encoding="utf-8")
    (tmp_path / "src" / "pipeline" / "splits.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "pipeline" / "forgotten.py").write_text("", encoding="utf-8")
    (tmp_path / "tests" / "test_x.py").write_text(test_text, encoding="utf-8")
    (tmp_path / "docs" / "page.md").write_text(doc, encoding="utf-8")
    return tmp_path


def test_a_big_file_and_an_untested_module_are_warned_about(tmp_path):
    report = code_health.run(_repo(tmp_path, big_lines=900))
    assert _has(report, R.WARN, "file(s) are over 800 lines")
    assert _has(report, R.WARN, "pipeline module(s) no test mentions")
    assert any("forgotten" in f.detail for f in report.findings)


def test_a_broken_doc_link_fails_and_a_working_one_does_not(tmp_path):
    doc = "[ok](target.md) and [gone](missing.md) and [web](https://example.com)"
    _repo(tmp_path, doc=doc)
    (tmp_path / "docs" / "target.md").write_text("", encoding="utf-8")
    report = code_health.run(tmp_path)
    fails = [f for f in report.findings if f.severity == R.FAIL]
    assert len(fails) == 1 and "missing.md" in fails[0].detail


def test_a_sound_repository_is_all_clear(tmp_path):
    report = code_health.run(_repo(tmp_path, test_text="import splits\nimport forgotten\n"))
    assert report.status == R.OK


# ── The monitor role's reach ──────────────────────────────────────────────────

def _granted():
    sql = (REPO / "sql" / "postgres" / "monitor_role.sql").read_text(encoding="utf-8")
    grant = re.search(r"GRANT SELECT ON (.*?) TO bank_enrichment_monitor", sql, re.DOTALL).group(1)
    return {name.strip() for name in grant.replace("\n", " ").split(",")}


def _relations(source: str) -> set[str]:
    """Every relation a piece of SQL reads: the FROM and JOIN names, less the names of its own CTEs."""
    # SQL keywords are upper case in these modules; lower-case "from" is English in docstrings, not a read.
    ctes = set(re.findall(r"WITH\s+(\w+)\s+AS", source))
    ctes |= set(re.findall(r",\s*(\w+)\s+AS\s*\(", source))
    names = set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", source))
    return names - ctes


def test_every_read_the_monitor_checks_make_is_granted_to_the_monitor_role():
    sources = [inspect.getsource(module) for module in (rules, taxonomy, figures)]
    sources += [inspect.getsource(fn) for fn in (tr.full_roles, tr.rules_on, tr.structural_findings)]
    read = set().union(*(_relations(s) for s in sources))
    assert read, "found no reads to check"
    assert read <= _granted(), f"the monitor role can't read: {sorted(read - _granted())}"


# ── Persistence ───────────────────────────────────────────────────────────────

def test_a_stored_run_is_remembered_and_makes_the_check_not_due(db):
    r = R.Report("rules")
    r.add(R.WARN, "something")
    R.store(db, r, NOW)
    assert R.last_run(db, "rules") == NOW
    assert not R.is_due(R.last_run(db, "rules"), "monthly", NOW + timedelta(days=1))
    row = db.execute("SELECT status, findings FROM check_reports WHERE check_name = 'rules'").fetchone()
    assert row[0] == "warn"
    assert row[1] == json.loads(r.as_json())


# ── Health (the worker's own login) ───────────────────────────────────────────

def _run(db, started, status="ok"):
    db.execute("INSERT INTO runs (started_at, status) VALUES (%s, %s)", [started, status])


def test_health_is_all_clear_when_the_worker_ran_on_time(db):
    _run(db, NOW - timedelta(minutes=5))
    insert_transaction(db, "p", amount=-3.0, received_at=NOW - timedelta(days=1))
    report = health.run(db, NOW)
    assert [(f.severity, f.title) for f in report.findings if f.severity != R.OK] == []


def test_health_fails_when_the_worker_has_not_run_when_due(db):
    _run(db, NOW - timedelta(hours=5))
    report = health.run(db, NOW)
    assert _has(report, R.FAIL, "hasn't run when it was due")


def test_health_fails_when_the_worker_has_never_run(db):
    assert _has(health.run(db, NOW), R.FAIL, "never recorded a run")


def test_health_warns_about_a_run_that_never_finished(db):
    _run(db, NOW - timedelta(minutes=5))
    _run(db, NOW - timedelta(days=2), status="running")
    assert _has(health.run(db, NOW), R.WARN, "never finished")


def test_health_warns_when_no_payment_has_arrived_for_a_week(db):
    _run(db, NOW - timedelta(minutes=5))
    db.execute("INSERT INTO transactions_raw (id, payload, received_at) VALUES ('old', '{}', %s)",
               [NOW - timedelta(days=10)])
    assert _has(health.run(db, NOW), R.WARN, "No payment has arrived for 10 days")


# ── Rules ─────────────────────────────────────────────────────────────────────

def _rule(name, value, sub_id, field="merchant_name"):
    return rule_store.add_rule({"name": name, "match_field": field, "match_type": "contains",
                                "match_value": value, "auto_context": "", "auto_skip": False,
                                "subcategory_id": sub_id})


def test_two_rules_that_file_the_same_payments_differently_fail(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _rule("Pret", "pret", lunches)
    _rule("Pret again", "PRET", coffee)
    assert _has(rules.run(db), R.FAIL, "match the same payments but file them differently")


def test_a_rule_that_has_never_matched_anything_is_warned_about(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    _rule("Dead", "nowhere-at-all", lunches)
    assert _has(rules.run(db), R.WARN, "'Dead' has never matched a payment")


def test_payments_a_rule_catches_but_that_are_filed_elsewhere_are_warned_about(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    _rule("Pret", "pret", lunches)
    insert_transaction(db, "p1", amount=-3.0, merchant_name="Pret A Manger",
                       llm_category="Food & Drink", llm_subcategory="Coffee Shops")
    assert _has(rules.run(db), R.WARN, "1 payment(s) matched by 'Pret' are filed somewhere else")


def test_a_sound_rule_set_is_all_clear(db):
    _, lunches = ensure_category(db, "Food & Drink", "Lunches Out")
    _rule("Pret", "pret", lunches)
    insert_transaction(db, "p1", amount=-3.0, merchant_name="Pret A Manger",
                       llm_category="Food & Drink", llm_subcategory="Lunches Out")
    report = rules.run(db)
    assert report.status == R.OK


# ── Taxonomy ──────────────────────────────────────────────────────────────────

def test_an_unused_subcategory_is_warned_about(db):
    ensure_category(db, "Food & Drink", "Lunches Out")
    ensure_category(db, "Food & Drink", "Old Thing")
    insert_transaction(db, "p1", amount=-3.0, llm_category="Food & Drink", llm_subcategory="Lunches Out")
    report = taxonomy.run(db)
    assert _has(report, R.WARN, "with nothing in them")
    assert any("Food & Drink › Old Thing" in f.detail for f in report.findings)


def test_near_duplicate_names_are_warned_about(db):
    ensure_category(db, "Food & Drink", "Coffee Shops")
    ensure_category(db, "Food & Drink", "Coffee Shop")
    assert _has(taxonomy.run(db), R.WARN, "look like the same thing")


def test_sibling_categories_are_not_mistaken_for_duplicates(db):
    ensure_category(db, "Transfers", "Inbound Transfer")
    ensure_category(db, "Transfers", "Outbound Transfer")
    ensure_category(db, "Bills & Utilities", "Insurance")
    ensure_category(db, "Transport", "Car Insurance")
    assert not _has(taxonomy.run(db), R.WARN, "look like the same thing")


def test_a_long_unused_list_is_shortened_in_the_finding(db):
    for i in range(20):
        ensure_category(db, "Shopping", f"Unused {i:02d}")
    finding = next(f for f in taxonomy.run(db).findings if "nothing in them" in f.title)
    assert "and 5 more" in finding.detail


def test_the_runner_knows_every_check_and_which_login_each_reads_through():
    import run_monthly_checks as runner
    assert set(runner.CHECKS) == {"health", "rules", "taxonomy", "figures", "code"}
    assert runner.CHECKS["health"] == ("weekly", "app")
    assert all(runner.CHECKS[n][1] == "monitor" for n in ("rules", "taxonomy", "figures"))


def test_refunds_filed_as_income_are_warned_about_through_the_taxonomy_check(db):
    insert_transaction(db, "r1", amount=-10.0, llm_category="Income", llm_subcategory="Reimbursements")
    insert_transaction(db, "r2", amount=12.0, llm_category="Income", llm_subcategory="Reimbursements")
    assert any("says money back" in f.title for f in taxonomy.run(db).findings)


# ── Figures ───────────────────────────────────────────────────────────────────

def test_figures_reconcile_on_a_sound_ledger(db):
    _, groceries = ensure_category(db, "Food & Drink", "Groceries")
    insert_transaction(db, "p1", amount=-12.5, llm_category="Food & Drink", llm_subcategory="Groceries")
    report = figures.run(db)
    assert report.status == R.OK
    assert _has(report, R.OK, "reconcile to the payments")


def test_figures_fail_when_a_splits_parts_do_not_add_to_the_payment(db):
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, "p1", amount=-50.0, llm_category="Food & Drink", llm_subcategory="Groceries")
    # Written straight to the table, past the checks splits.save makes: this is what the check must catch.
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('p1', %s, 'dashboard')",
               [json.dumps([{"parent_id": parent, "subcategory_id": groceries, "pence": 4000},
                            {"parent_id": parent, "subcategory_id": coffee, "pence": 500}])])
    report = figures.run(db)
    assert report.status == R.FAIL
    assert _has(report, R.FAIL, "split payment(s) whose parts don't add to the payment")


def test_figures_warn_about_split_parts_with_no_category(db):
    insert_transaction(db, "p1", amount=-50.0)
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('p1', %s, 'telegram')",
               [json.dumps([{"parent_id": None, "subcategory_id": None, "pence": 2000, "context": "a"},
                            {"parent_id": None, "subcategory_id": None, "pence": 3000, "context": "b"}])])
    report = figures.run(db)
    assert _has(report, R.WARN, "have a part with no category")


# ── The worker's run ──────────────────────────────────────────────────────────

def test_the_worker_runs_the_database_checks_once_then_leaves_them_until_due(db, monkeypatch):
    import run_monthly_checks as runner
    sent = []
    monkeypatch.setattr(runner.alerts, "send_telegram", lambda text: sent.append(text) or True)
    first = runner.run_due_checks(db, NOW)
    assert {r.check for r in first} == {"health", "rules", "taxonomy", "figures"}, "the code check is never the worker's"
    assert runner.run_due_checks(db, NOW + timedelta(hours=1)) == []
    assert any("never recorded a run" in t for t in sent), "the health failure on a fresh database is sent"


def test_a_check_that_crashes_does_not_stop_the_others(db, monkeypatch):
    import run_monthly_checks as runner
    monkeypatch.setattr(runner.alerts, "send_telegram", lambda text: True)

    def broken(con, now):
        raise RuntimeError("boom")

    monkeypatch.setattr(runner, "run_check", lambda name, con, monitor, now, t: (
        broken(con, now) if name == "rules" else runner.health.run(con, now) if name == "health" else
        R.Report(name)))
    reports = runner.run_checks(["rules", "health", "figures"], db, NOW, telegram=False)
    assert [r.check for r in reports] == ["health", "figures"]
