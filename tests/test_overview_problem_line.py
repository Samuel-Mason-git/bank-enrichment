"""Overview's health footer: one quiet line naming what failed, or saying all is fine."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _seed(db):
    st.cache_data.clear()
    database_functions._seed_taxonomy()
    when = datetime.now(timezone.utc) - timedelta(days=1)
    db.execute("INSERT INTO runs (started_at, finished_at, status, summary) VALUES (%s, %s, 'problems', '{}')",
               [when, when])
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('taxonomy', %s, 'warn', %s::jsonb)",
               [when, json.dumps([{"severity": "warn", "title": "Income › Reimbursements is income, but its name says money back",
                                   "detail": ""}])])


def _footer(at):
    return [c.value for c in at.caption if "Needs a look" in c.value]


def test_the_overview_footer_names_the_failed_runs_and_the_warning_check_and_links_on(db):
    _seed(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    (line,) = _footer(at)
    assert "1 run in the last 7 days had a failed step" in line and "taxonomy" in line
    pages = [el.proto.page for el in at.get("page_link")]
    assert "activity" in pages and "settings" in pages


def test_the_overview_footer_is_absent_when_runs_and_checks_are_clean(db):
    st.cache_data.clear()
    database_functions._seed_taxonomy()
    db.execute("INSERT INTO runs (started_at, status) VALUES (now() - INTERVAL '30 days', 'problems'), "
               "(now() - INTERVAL '1 day', 'ok')")
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('health', now(), 'ok', '[]'::jsonb)")
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    assert not _footer(at)
    assert any("Checks and recent runs are fine." in c.value for c in at.caption)


def test_the_checks_tab_shows_the_failed_run_count_and_the_latest_findings(db):
    _seed(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    at.switch_page("views/settings.py")
    at.run()
    assert not at.exception
    assert any("failed step" in w.value for w in at.warning)
    assert any("says money back" in m.value for m in at.markdown)


def test_the_footer_names_two_warning_checks_in_plain_english(db):
    _seed(db)
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('health', now(), 'warn', '[]'::jsonb)")
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not at.exception
    (line,) = _footer(at)
    assert "the health and taxonomy checks need a look" in line
