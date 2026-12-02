"""The monthly figures check: do the numbers add up. Every part of a payment adds back to the payment, and the totals
reconcile to the money that came in and went out. A figure that's wrong is a worse problem than an ugly one, so this
is the check to trust. It reads only; it changes nothing."""
from monthly_checks.report import FAIL, OK, WARN, Report

PENNY = 0.005


def _totals(con, report: Report) -> None:
    parts, payments = con.execute(
        """SELECT (SELECT COALESCE(SUM(amount), 0) FROM transaction_lines),
                  (SELECT COALESCE(SUM(amount), 0) FROM transactions)""").fetchone()
    if abs(float(parts) - float(payments)) > PENNY:
        report.add(FAIL, "The figures don't reconcile to the payments",
                   f"Parts add to £{float(parts):,.2f}; the payments add to £{float(payments):,.2f}.")
    else:
        report.add(OK, "The figures reconcile to the payments", f"£{float(payments):,.2f} across all payments.")


def _split_parts(con, report: Report) -> None:
    rows = con.execute(
        """SELECT l.txn_id, SUM(l.amount), MAX(t.amount)
           FROM transaction_lines l JOIN transactions t ON t.id = l.txn_id
           WHERE l.line_no > 0
           GROUP BY l.txn_id
           HAVING ABS(SUM(l.amount) - MAX(t.amount)) > %s""", [PENNY]).fetchall()
    if rows:
        report.add(FAIL, f"{len(rows)} split payment(s) whose parts don't add to the payment",
                   ", ".join(r[0] for r in rows[:5]))


def _unplaced(con, report: Report) -> None:
    count = con.execute(
        """SELECT COUNT(DISTINCT txn_id) FROM transaction_lines
           WHERE line_no > 0 AND subcategory_id IS NULL""").fetchone()[0]
    if count:
        report.add(WARN, f"{count} split payment(s) have a part with no category",
                   "Reword that part on the payment page to sort it again.")


def run(con) -> Report:
    report = Report("figures")
    _totals(con, report)
    _split_parts(con, report)
    _unplaced(con, report)
    return report
