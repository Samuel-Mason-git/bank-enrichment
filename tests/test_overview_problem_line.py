"""The failed-run count and the monthly checks' findings live on Settings -> Checks, not on the Overview."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

import database_functions

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _seed(db):
    database_functions._seed_taxonomy()
    when = datetime.now(timezone.utc) - timedelta(days=1)
    db.execute("INSERT INTO runs (started_at, finished_at, status, summary) VALUES (%s, %s, 'problems', '{}')",
               [when, when])
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES ('taxonomy', %s, 'warn', %s::jsonb)",
               [when, json.dumps([{"severity": "warn", "title": "Income › Reimbursements is income, but its name says money back",
                                   "detail": ""}])])


def test_the_overview_no_longer_shows_the_warning_line(db):
    _seed(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not any("failed step" in w.value for w in at.warning)


def test_the_checks_tab_shows_the_failed_run_count_and_the_latest_findings(db):
    _seed(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    at.switch_page("views/settings.py")
    at.run()
    assert not at.exception
    assert any("failed step" in w.value for w in at.warning)
    assert any("says money back" in m.value for m in at.markdown)
