"""The Overview's line about failed runs can be hidden with its x for the current dashboard session. Nothing is
stored, so a reload shows it again."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

import database_functions

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _failed_run(db):
    database_functions._seed_taxonomy()
    when = datetime.now(timezone.utc) - timedelta(days=1)
    db.execute("INSERT INTO runs (started_at, finished_at, status, summary) VALUES (%s, %s, 'problems', '{}')",
               [when, when])


def _line(at):
    return [w.value for w in at.warning if "failed step" in w.value]


def test_the_line_shows_then_the_x_hides_it_for_this_session(db):
    _failed_run(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert _line(at), "the line should show with a failed run in the last week"
    at.button(key="hide_problem_line").click().run()
    assert not _line(at)


def test_a_fresh_load_shows_the_line_again(db):
    _failed_run(db)
    at = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    at.button(key="hide_problem_line").click().run()
    fresh = AppTest.from_file(DASHBOARD, default_timeout=60).run()
    assert _line(fresh), "nothing is stored, so a new session shows the line again"
