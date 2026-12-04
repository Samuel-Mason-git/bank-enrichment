"""The Overview's line about failed runs can be hidden with its x, and comes back from Settings -> Checks."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

import app_settings
import checks_settings as CS
import database_functions

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _failed_run(db):
    database_functions._seed_taxonomy()
    db.execute("INSERT INTO runs (started_at, finished_at, status, summary) VALUES (%s, %s, 'problems', '{}')",
               [datetime.now(timezone.utc) - timedelta(days=1), datetime.now(timezone.utc) - timedelta(days=1)])


def _line(at):
    return [w.value for w in at.warning if "failed step" in w.value]


def test_the_line_shows_then_the_x_hides_it_for_good(db):
    _failed_run(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert _line(at), "the line should show with a failed run in the last week"
    at.button(key="hide_problem_line").click().run()
    assert not _line(at)
    assert app_settings.get(CS.OVERVIEW_LINE_ON) is False
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not _line(at), "still hidden on the next load"


def test_settings_brings_the_line_back(db):
    _failed_run(db)
    app_settings.save(CS.OVERVIEW_LINE_ON, False)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert not _line(at)
    app_settings.save(CS.OVERVIEW_LINE_ON, True)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert _line(at)
