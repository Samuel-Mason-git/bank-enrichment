"""Run the monthly checks (see src/pipeline/monthly_checks/__init__.py).

The worker runs the database checks itself, once each run, and each runs only when it's due (report.FREQUENCY), so
nothing needs scheduling. process.py calls run_due_checks() after the taxonomy review, the same way.

By hand, from the repository root:

    python src/pipeline/run_monthly_checks.py                 # every check that's due
    python src/pipeline/run_monthly_checks.py rules figures   # these now, whether due or not
    python src/pipeline/run_monthly_checks.py code --tests    # the code check, with the test suite

The code check needs the repository on disk, so only the command line runs it. Each run is stored in check_reports,
and a check that isn't all clear is sent to Telegram, unless --no-telegram. The exit status is 1 if any check failed.

The rules, taxonomy and figures checks read through MONITOR_DB_USER, a read-only login (sql/postgres/monitor_role.sql).
Without it they use the app's own login, and the log says so.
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
# What the worker runs: the database checks. The code check needs the repository, so it's only run by hand.
WORKER_CHECKS = tuple(n for n in CHECKS if n != "code")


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


def due_names(con, now: datetime, allowed=tuple(CHECKS)) -> list[str]:
    """The checks among `allowed` that are due now."""
    return [n for n in allowed if R.is_due(R.last_run(con, n), CHECKS[n][0], now)]


def run_checks(names: list[str], con, now: datetime, run_tests: bool = False, telegram: bool = True) -> list[R.Report]:
    """Run these checks, store each run, and send anything not all clear. One check failing doesn't stop the rest."""
    monitor = None
    if any(CHECKS[n][1] == "monitor" for n in names):
        try:
            monitor = monitor_connection()
        except Exception as e:
            log.error(f"Couldn't connect as the monitoring login, so those checks read as the app's: {e}")
    reports = []
    try:
        for name in names:
            try:
                report = run_check(name, con, monitor, now, run_tests)
                R.store(con, report, now)
            except Exception as e:
                log.error(f"Monthly check '{name}' failed: {e}", exc_info=True)
                continue
            reports.append(report)
            if report.status != R.OK and telegram:
                alerts.send_telegram(report.as_text())
    finally:
        if monitor is not None:
            monitor.close()
    return reports


def run_due_checks(con, now: datetime) -> list[R.Report]:
    """What the worker calls each run: the database checks that are due. Usually this does nothing."""
    return run_checks(due_names(con, now, WORKER_CHECKS), con, now)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the monthly checks.")
    parser.add_argument("checks", nargs="*", choices=list(CHECKS), help="checks to run now (default: those due)")
    parser.add_argument("--no-telegram", action="store_true", help="don't send anything that isn't all clear")
    parser.add_argument("--tests", action="store_true", help="include the test suite in the code check")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    con = get_con()
    now = datetime.now(timezone.utc)
    names = args.checks or due_names(con, now)
    if not names:
        print("Nothing is due.")
        return 0

    reports = run_checks(names, con, now, args.tests, telegram=not args.no_telegram)
    for report in reports:
        print(report.summary())
        for finding in report.findings:
            print(f"  [{finding.severity}] {finding.title}" + (f" — {finding.detail}" if finding.detail else ""))
    return 1 if any(r.status == R.FAIL for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
