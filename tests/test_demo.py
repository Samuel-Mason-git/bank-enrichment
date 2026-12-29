"""Demo mode (demo/): invented payments that end with the current month, and settings that keep the
demo away from the live configuration. The seed itself runs against its own Docker database, so it
isn't run here; demo/run.py's first start is the check that it works."""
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


def test_the_same_month_gives_the_same_payments():
    assert build_payments(today=date(2026, 12, 29)) == build_payments(today=date(2026, 12, 29))


def test_every_payment_is_invented_and_filed():
    payments = build_payments(today=date(2026, 12, 29))
    assert all(p["payload"]["data"]["id"].startswith("tx_demo_") for p in payments)
    assert all(p["parent"] and p["subcategory"] for p in payments)


def test_demo_mode_reads_its_own_settings_file_and_blanks_every_key(monkeypatch):
    # Every variable it sets goes through monkeypatch first, so all of them are put back afterwards.
    for name in (*demo_env.BLANKED, "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME", "BANK_ENRICHMENT_ENV_FILE"):
        monkeypatch.setenv(name, "live-value")
    monkeypatch.setenv("DB_HOST", "10.0.0.252")
    demo_env.point_at_demo()
    assert os.environ["DB_HOST"] == "localhost" and os.environ["DB_NAME"].startswith("demo_")
    assert all(os.environ[name] == "" for name in demo_env.BLANKED)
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
