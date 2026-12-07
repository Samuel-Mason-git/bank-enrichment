"""Overview's system health card: a row per thing that keeps the figures true (failed runs, checks, the Monzo feed,
backups, Claude spend), or one green line when all is fine."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions
from tests.local_helpers import insert_transaction

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


@pytest.fixture
def backup_dir(tmp_path, monkeypatch):
    """An empty backups folder; tests add a backup to it when they want one."""
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    return tmp_path


def _add_backup(folder, days_ago=1):
    stamp = (datetime.now() - timedelta(days=days_ago)).strftime("%Y%m%d_%H%M%S")
    (folder / f"{stamp}_manual").mkdir()


def _seed_problems(db):
    st.cache_data.clear()
    database_functions._seed_taxonomy()
    when = datetime.now(timezone.utc) - timedelta(days=1)
    db.execute("INSERT INTO runs (started_at, finished_at, status, summary) VALUES (%s, %s, 'problems', '{}')",
               [when, when + timedelta(minutes=5)])
    db.execute("INSERT INTO log_events (logged_at, service, level, logger, message) "
               "VALUES (%s, 'worker', 'ERROR', 'process', 'Rule suggestions failed')", [when + timedelta(minutes=1)])
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('taxonomy', %s, 'warn', %s::jsonb)",
               [when, json.dumps([{"severity": "warn", "title": "Income › Reimbursements is income, but its name says money back",
                                   "detail": ""},
                                  {"severity": "warn", "title": "Shopping › Misc is unused", "detail": ""}])])


def _card(at) -> str:
    return " ".join(md.value for md in at.markdown)


def _all_fine(at) -> list[str]:
    return [c.value for c in at.caption if c.value.startswith("✅ All fine")]


def test_the_card_names_the_failed_step_and_the_check_finding_and_links_on(db, backup_dir):
    _seed_problems(db)
    _add_backup(backup_dir)
    insert_transaction(db, "tx_1", received_at=datetime.now(timezone.utc))
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    card = _card(at)
    assert "System health" in card
    assert "Rule suggestions failed" in card and "1 run this week" in card
    assert "Taxonomy check" in card and "says money back (+1 more)" in card
    assert "last payment arrived" in card and "last one 1 day ago" in card and "this month" in card
    pages = [el.proto.page for el in at.get("page_link")]
    assert "activity" in pages and "settings" in pages
    assert not _all_fine(at)


def test_all_fine_is_one_line_with_the_sync_backup_and_claude_spend(db, backup_dir):
    st.cache_data.clear()
    database_functions._seed_taxonomy()
    db.execute("INSERT INTO runs (started_at, status) VALUES (now() - INTERVAL '30 days', 'problems'), "
               "(now() - INTERVAL '1 day', 'ok')")
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('health', now(), 'ok', '[]'::jsonb)")
    db.execute("INSERT INTO llm_calls (started_at, job, model, cost_usd) VALUES (now(), 'classify_parents', 'm', 0.84)")
    insert_transaction(db, "tx_1", received_at=datetime.now(timezone.utc) - timedelta(hours=2))
    _add_backup(backup_dir, days_ago=3)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    (line,) = _all_fine(at)
    assert "synced 2 hours ago" in line and "backed up 3 days ago" in line and "0.84 on Claude this month" in line
    assert "System health" not in _card(at)


def test_a_quiet_monzo_feed_and_no_backups_are_flagged(db, backup_dir):
    st.cache_data.clear()
    database_functions._seed_taxonomy()
    insert_transaction(db, "tx_1", received_at=datetime.now(timezone.utc) - timedelta(days=5))
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    card = _card(at)
    assert "Monzo feed" in card and "last payment arrived 5 days ago" in card
    assert "Backups" in card and "none yet" in card
    assert not _all_fine(at)


def test_the_checks_tab_shows_the_failed_run_count_and_the_latest_findings(db, backup_dir):
    _seed_problems(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    at.switch_page("views/settings.py")
    at.run()
    assert not at.exception
    assert any("failed step" in w.value for w in at.warning)
    assert any("says money back" in m.value for m in at.markdown)


def test_a_long_error_is_cut_to_what_it_is_about_and_a_duplicate_finding_is_left_out(db, backup_dir):
    st.cache_data.clear()
    database_functions._seed_taxonomy()
    _add_backup(backup_dir)
    insert_transaction(db, "tx_1", received_at=datetime.now(timezone.utc))
    when = datetime.now(timezone.utc) - timedelta(days=1)
    db.execute("INSERT INTO runs (started_at, finished_at, status, summary) VALUES (%s, %s, 'problems', '{}')",
               [when, when + timedelta(minutes=5)])
    db.execute("INSERT INTO log_events (logged_at, service, level, logger, message) VALUES (%s, 'worker', 'ERROR', "
               "'taxonomy_review', %s)", [when + timedelta(minutes=1),
               "Taxonomy review failed for Consumables/Alcohol: Could not extract JSON array: Extra data\n"
               "Raw: I need to identify transactions where *Alcohol* is the wrong label"])
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('health', %s, 'warn', %s::jsonb)",
               [when, json.dumps([{"severity": "warn", "title": "4 run(s) this week had a failed step", "detail": ""}])])
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    card = _card(at)
    assert "**Taxonomy review failed for Consumables/Alcohol**" in card
    assert "Raw:" not in card and "Could not extract" not in card
    assert "Health check" not in card and "had a failed step" not in card
