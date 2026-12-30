"""Demo mode (demo/): invented payments that end with the current month, settings that keep the demo
away from the live configuration, and the seed's history, filled into the test database."""
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "demo"))

import demo_env  # noqa: E402
from generate_payments import MONTHS, build_payments  # noqa: E402


def test_the_payments_end_this_month_and_never_after_today():
    today = date(2026, 12, 29)
    days = [p["payload"]["data"]["created"][:10] for p in build_payments(today=today)]
    assert max(days) <= "2026-12-29" and max(days) >= "2026-12-01"
    assert min(days)[:7] == "2026-07"                         # MONTHS months, ending with December
    assert MONTHS == 6


def test_nothing_is_dated_after_until_even_later_the_same_day():
    from datetime import datetime, timezone
    until = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)   # payments are stamped 12:00, so the 1st's are left out
    days = [p["payload"]["data"]["created"] for p in build_payments(today=until.date(), until=until)]
    assert max(days) < "2026-12-01T09"


def test_the_demo_is_reachable_from_this_machine_only():
    compose = (ROOT / "demo" / "docker-compose.yml").read_text()
    assert '"127.0.0.1:5433:5432"' in compose
    assert '"--server.address", "127.0.0.1"' in (ROOT / "demo" / "run.py").read_text()


def test_a_fill_that_didnt_finish_stops_the_demo_instead_of_opening_it(monkeypatch):
    import psycopg
    import pytest
    import run

    class Con:
        def __init__(self, finished):
            self.answers = iter([(1,), (run.seed.FINISHED if finished else None,)])
        def execute(self, *_):
            row = next(self.answers)
            return type("Result", (), {"fetchone": lambda _self: row})()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(psycopg, "connect", lambda **_: Con(finished=False))
    with pytest.raises(SystemExit, match="didn't finish"):
        run._seeded()
    monkeypatch.setattr(psycopg, "connect", lambda **_: Con(finished=True))
    assert run._seeded() is True


def test_the_same_month_gives_the_same_payments():
    assert build_payments(today=date(2026, 12, 29)) == build_payments(today=date(2026, 12, 29))


def test_every_payment_is_invented_and_filed():
    payments = build_payments(today=date(2026, 12, 29))
    assert all(p["payload"]["data"]["id"].startswith("tx_demo_") for p in payments)
    assert all(p["parent"] and p["subcategory"] for p in payments)


def test_demo_mode_reads_its_own_settings_file_and_blanks_every_key(monkeypatch):
    # Every variable it sets goes through monkeypatch first, so all of them are put back afterwards.
    for name in (*demo_env.BLANKED, "LOG_DIR", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME", "BANK_ENRICHMENT_ENV_FILE"):
        monkeypatch.setenv(name, "live-value")
    monkeypatch.setenv("DB_HOST", "10.0.0.252")
    demo_env.point_at_demo()
    assert os.environ["DB_HOST"] == "127.0.0.1" and os.environ["DB_NAME"].startswith("demo_")
    assert all(os.environ[name] == "" for name in demo_env.BLANKED)
    assert {"BRONZE_S3_SECRET", "BRONZE_S3_KEY_ID", "BRONZE_S3_ENDPOINT"} <= set(demo_env.BLANKED)
    assert os.environ["LOG_DIR"] == str(demo_env.LOG_DIR)
    assert os.environ["BANK_ENRICHMENT_ENV_FILE"].endswith("demo.env")


def test_the_app_reads_the_named_settings_file_instead_of_config_env(tmp_path):
    env_file = tmp_path / "other.env"
    env_file.write_text("SOME_DEMO_SETTING=from-the-other-file\n")
    code = ("import os, app_config; print(app_config.ENV_FILE); print(os.getenv('SOME_DEMO_SETTING'))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=ROOT / "src" / "pipeline",
                         env={**os.environ, "BANK_ENRICHMENT_ENV_FILE": str(env_file)}).stdout.split()
    assert out == [str(env_file), "from-the-other-file"]


def test_demo_env_holds_nothing_secret():
    names = {line.split("=", 1)[0] for line in (ROOT / "demo" / "demo.env").read_text().splitlines()
             if line and not line.startswith("#")}
    assert names == {"DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME"}


# ── The seed's history ────────────────────────────────────────────────────────

def test_the_seed_gives_every_page_something_to_show(db, monkeypatch):
    import history
    import llm_calls
    import seed
    from zoneinfo import ZoneInfo
    # As if an earlier test had stored every prompt wording in another database: the seed still writes them here.
    monkeypatch.setattr(llm_calls, "_stored", {llm_calls.prompt_version(history._prompt_fn(job)) for job in
                                               ("match_existing", "classify_parents", "classify_subcategories",
                                                "placement_judge")})
    assert seed.fill(db, date(2026, 12, 29)) > 700
    count = lambda sql: db.execute(sql).fetchone()[0]
    for table in ("runs", "llm_calls", "log_events", "judge_reviews", "split_events", "rule_suggestions",
                  "category_proposals", "summaries", "check_reports", "budget_alerts", "prompt_versions"):
        assert count(f"SELECT COUNT(*) FROM {table}"), f"{table} is empty"
    assert count("SELECT COUNT(*) FROM needs_context") == history.WAITING
    assert count("SELECT COUNT(*) FROM llm_calls WHERE prompt_version IS NULL") == 0
    # Quick taps, the classifier and rules all filed some
    sources = dict(db.execute("SELECT source, COUNT(*) FROM label_events GROUP BY 1").fetchall())
    assert {"quick_tap", "llm", "rule"} <= set(sources)
    # Runs only in the worker's hours, and nothing dated after the day it was seeded for
    hours = {r[0].astimezone(ZoneInfo("Europe/London")).hour for r in db.execute("SELECT started_at FROM runs")}
    assert hours <= set(history.RUN_HOURS)
    assert count("SELECT COUNT(*) FROM label_events WHERE set_at > '2026-12-29 18:00+00'") == 0
    assert count("SELECT COUNT(*) FROM budget_alerts WHERE sent_at > '2026-12-29 18:00+00'") == 0
    assert count("SELECT COUNT(*) FROM llm_calls c LEFT JOIN prompt_versions v USING (prompt_version) "
                 "WHERE v.prompt_version IS NULL") == 0
    # A skipped run made no calls and a failed one filed nothing, so the classifier labelled nothing in either
    assert count("""SELECT COUNT(*) FROM runs r JOIN label_events e ON e.source = 'llm'
                        AND e.set_at >= r.started_at AND e.set_at < r.started_at + interval '1 hour'
                    WHERE r.status IN ('skipped', 'problems')""") == 0
