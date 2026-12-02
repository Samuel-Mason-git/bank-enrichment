"""Run the monthly checks (see src/pipeline/monthly_checks/__init__.py).

The worker runs the database checks itself, once each run, and each runs only when it's due (report.FREQUENCY), so
nothing needs scheduling. process.py calls run_due_checks() after the taxonomy review, the same way.

By hand, from the repository root:

    python src/pipeline/run_monthly_checks.py                 # every check that's due
    python src/pipeline/run_monthly_checks.py rules figures   # these now, whether due or not
    python src/pipeline/run_monthly_checks.py code --tests    # the code check, with the test suite

The code check needs the repository on disk, so only the command line runs it. Each run is stored in check_reports,
and a check that isn't all clear is sent to Telegram, unless --no-telegram. The exit status is 1 if any check failed.
The checks only read; they use the app's own database connection.
"""
import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import alerts
import app_config
import app_settings
import checks_settings as CS
from database_functions import get_con, init_db
from monthly_checks import agents, code_health, figures, health, report as R, rules, taxonomy

REPO = Path(__file__).resolve().parents[2]
log = logging.getLogger("monthly_checks")

# name -> how often it's due
CHECKS = {"health": "weekly", "rules": "monthly", "taxonomy": "monthly", "figures": "monthly", "code": "monthly"}
# What the worker runs: the database checks. The code check needs the repository, so it's only run by hand.
WORKER_CHECKS = tuple(n for n in CHECKS if n != "code")


def make_client():
    """The Anthropic client for the agents, or None when they're switched off on the Settings page or there's no
    key. Without one, the checks still run; they just don't have an agent looking further."""
    if not app_settings.get(CS.AGENTS_ON):
        return None
    key = app_config.anthropic_key()
    if not key:
        log.warning("No Anthropic key, so the monthly checks' agents don't run; the deterministic checks do")
        return None
    import anthropic
    return anthropic.Anthropic(api_key=key)


def run_check(name: str, con, now: datetime, run_tests: bool, client=None) -> R.Report:
    if name == "health":
        return health.run(con, now)
    if name == "code":
        return code_health.run(REPO, run_tests)
    if name == "figures":
        return figures.run(con)
    report = {"rules": rules.run, "taxonomy": taxonomy.run}[name](con)
    if client is not None:
        {"rules": agents.review_rules, "taxonomy": agents.review_taxonomy}[name](report, client, con)
    return report


def due_names(con, now: datetime, allowed=tuple(CHECKS)) -> list[str]:
    """The checks among `allowed` that are due now."""
    return [n for n in allowed if R.is_due(R.last_run(con, n), CHECKS[n], now)]


def run_checks(names: list[str], con, now: datetime, run_tests: bool = False, telegram: bool = True,
               client=None) -> list[R.Report]:
    """Run these checks, store each run, and send anything not all clear. One check failing doesn't stop the rest."""
    reports = []
    for name in names:
        try:
            report = run_check(name, con, now, run_tests, client)
            R.store(con, report, now)
        except Exception as e:
            log.error(f"Monthly check '{name}' failed: {e}", exc_info=True)
            continue
        reports.append(report)
        if report.status != R.OK and telegram:
            alerts.send_telegram(report.as_text())
    return reports


def run_due_checks(con, now: datetime) -> list[R.Report]:
    """What the worker calls each run: the database checks that are due. Usually this does nothing."""
    return run_checks(due_names(con, now, WORKER_CHECKS), con, now, client=make_client())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the monthly checks.")
    parser.add_argument("checks", nargs="*", choices=list(CHECKS), help="checks to run now (default: those due)")
    parser.add_argument("--no-telegram", action="store_true", help="don't send anything that isn't all clear")
    parser.add_argument("--tests", action="store_true", help="include the test suite in the code check")
    parser.add_argument("--no-agents", action="store_true", help="run the deterministic checks only")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    con = get_con()
    now = datetime.now(timezone.utc)
    names = args.checks or due_names(con, now)
    if not names:
        print("Nothing is due.")
        return 0

    client = None if args.no_agents else make_client()
    reports = run_checks(names, con, now, args.tests, telegram=not args.no_telegram, client=client)
    for report in reports:
        print(report.summary())
        for finding in report.findings:
            print(f"  [{finding.severity}] {finding.title}" + (f" — {finding.detail}" if finding.detail else ""))
    return 1 if any(r.status == R.FAIL for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
