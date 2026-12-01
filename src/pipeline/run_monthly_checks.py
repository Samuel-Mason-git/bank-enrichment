"""Run the monthly checks (see src/pipeline/monthly_checks/__init__.py).

    python src/pipeline/run_monthly_checks.py               # every check that's due
    python src/pipeline/run_monthly_checks.py rules figures  # these, now, whether due or not
    python src/pipeline/run_monthly_checks.py --due --no-telegram
    python src/pipeline/run_monthly_checks.py code --tests   # the code check, with the test suite

Each run is stored in check_reports. A check that isn't all clear is sent to Telegram, unless --no-telegram. The exit
status is 1 if any check failed, so a scheduler can see it. Schedule `--due` daily (docs/agents/monthly-checks.md):
each check runs when its frequency says it's due, so the day it runs doesn't need to be fixed.

The rules, taxonomy and figures checks read through MONITOR_DB_USER, a read-only login (sql/postgres/monitor_role.sql).
Without it they use the app's own login, and say so.
"""
import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import alerts
from database_functions import get_con, init_db
from monthly_checks import code_health, figures, health, report as R, rules, taxonomy

REPO = Path(__file__).resolve().parents[2]
log = logging.getLogger("monthly_checks")

# name -> (frequency, which connection it reads through)
CHECKS = {
    "health": ("weekly", "app"),
    "rules": ("monthly", "monitor"),
    "taxonomy": ("monthly", "monitor"),
    "figures": ("monthly", "monitor"),
    "code": ("monthly", "none"),
}


def monitor_connection():
    """A connection as the read-only monitoring login, or None if it isn't configured."""
    user = os.environ.get("MONITOR_DB_USER")
    if not user:
        return None
    import psycopg
    e = os.environ
    return psycopg.connect(host=e["DB_HOST"], port=e.get("DB_PORT", "5432"), dbname=e["DB_NAME"],
                           user=user, password=e["MONITOR_DB_PASSWORD"], connect_timeout=10, autocommit=True,
                           options="-c TimeZone=UTC")


def run_check(name: str, con, monitor, now: datetime, run_tests: bool) -> R.Report:
    if name == "health":
        return health.run(con, now)
    if name == "code":
        return code_health.run(REPO, run_tests)
    reader = monitor if monitor is not None else con
    if monitor is None:
        log.warning(f"{name}: MONITOR_DB_USER isn't set, so this check reads as the app's own login")
    return {"rules": rules.run, "taxonomy": taxonomy.run, "figures": figures.run}[name](reader)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the monthly checks.")
    parser.add_argument("checks", nargs="*", choices=list(CHECKS), help="checks to run now (default: those due)")
    parser.add_argument("--due", action="store_true", help="run only the checks that are due")
    parser.add_argument("--no-telegram", action="store_true", help="don't send anything that isn't all clear")
    parser.add_argument("--tests", action="store_true", help="include the test suite in the code check")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    con = get_con()
    now = datetime.now(timezone.utc)
    monitor = None
    if any(CHECKS[n][1] == "monitor" for n in (args.checks or CHECKS)):
        monitor = monitor_connection()

    if args.checks:
        names = args.checks
    else:
        names = [n for n, (freq, _) in CHECKS.items() if R.is_due(R.last_run(con, n), freq, now)]
    if not names:
        print("Nothing is due.")
        return 0

    failed = False
    for name in names:
        report = run_check(name, con, monitor, now, args.tests)
        R.store(con, report, now)
        print(report.summary())
        for finding in report.findings:
            print(f"  [{finding.severity}] {finding.title}" + (f" — {finding.detail}" if finding.detail else ""))
        if report.status != R.OK and not args.no_telegram:
            alerts.send_telegram(report.as_text())
        failed = failed or report.status == R.FAIL
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
