"""The weekly health check: is the worker running on schedule, is anything stuck, is the queue backing up, is money
still arriving, and what the classifier has cost this month. It runs on the server's own login."""
from datetime import datetime, timedelta

import run_schedule
from monthly_checks.report import FAIL, OK, WARN, Report

QUEUE_WARN = 50                       # payments waiting for a label before it's worth a look
STUCK_AFTER = timedelta(hours=2)      # a run still "running" after this has most likely died
QUIET_AFTER = timedelta(days=7)       # no payment for this long: a quiet spell, or the webhook has stopped


def run(con, now: datetime) -> Report:
    report = Report("health")

    last_started, last_status = con.execute(
        "SELECT started_at, status FROM runs ORDER BY started_at DESC LIMIT 1").fetchone() or (None, None)
    missed = run_schedule.missed_run(last_started, now)
    if missed is not None:
        if last_started is None:
            report.add(FAIL, "The worker has never recorded a run", "Check the worker container is up.")
        else:
            report.add(FAIL, "The worker hasn't run when it was due",
                       f"Expected a run at {missed:%d %b %H:%M}; the last one started {last_started:%d %b %H:%M}.")
    else:
        report.add(OK, "The worker is running on schedule", f"Last run {last_started:%d %b %H:%M} ({last_status}).")

    stuck = con.execute("SELECT COUNT(*) FROM runs WHERE status = 'running' AND started_at < %s",
                        [now - STUCK_AFTER]).fetchone()[0]
    if stuck:
        report.add(WARN, f"{stuck} run(s) never finished", "They're marked running but stopped without saying so.")

    problems = con.execute("SELECT COUNT(*) FROM runs WHERE status = 'problems' AND started_at >= %s",
                           [now - timedelta(days=7)]).fetchone()[0]
    if problems:
        report.add(WARN, f"{problems} run(s) this week had a failed step",
                   "The Activity page lists what failed.")

    to_label = con.execute("SELECT COUNT(*) FROM needs_label").fetchone()[0]
    to_context = con.execute("SELECT COUNT(*) FROM needs_context").fetchone()[0]
    if to_label > QUEUE_WARN:
        report.add(WARN, f"{to_label} payments are waiting to be labelled",
                   "The classifier is falling behind, or has been failing.")
    else:
        report.add(OK, "The label queue is short", f"{to_label} to label, {to_context} waiting for context.")

    last_in = con.execute("SELECT MAX(received_at) FROM transactions_raw").fetchone()[0]
    if last_in is None:
        report.add(WARN, "No payment has ever arrived", "Check the Monzo webhook is set up.")
    elif now - last_in > QUIET_AFTER:
        report.add(WARN, f"No payment has arrived for {(now - last_in).days} days",
                   "A quiet spell is normal. If you've been spending, check the Monzo webhook.")
    else:
        report.add(OK, "Payments are arriving", f"Last one {last_in:%d %b %H:%M}.")

    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spend = con.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls WHERE started_at >= %s",
                        [month_start]).fetchone()[0]
    report.add(OK, f"Classifier spend this month: ${float(spend):.2f}")
    return report
