"""The monthly figures check: do the numbers add up. Every part of a payment adds back to the payment, the totals
reconcile to the money that came in and went out, refund links never give back more than was paid or came in, and
no refund is linked to a split. A figure that's wrong is a worse problem than an ugly one, so this is the check to
trust. It reads only; it changes nothing."""
from monthly_checks.report import FAIL, OK, WARN, Report

PENNY = 0.005

# The current link for each refund: the newest row, unless it's an unlink (amount 0).
CURRENT_LINKS = """
WITH current_links AS (
    SELECT DISTINCT ON (refund_txn_id) refund_txn_id, original_txn_id, amount_pence
    FROM refund_links ORDER BY refund_txn_id, event_id DESC
)"""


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


def _refund_links(con, report: Report) -> None:
    over_given = con.execute(
        CURRENT_LINKS + """
        SELECT c.original_txn_id, SUM(c.amount_pence) / 100.0, -MAX(t.amount)
        FROM current_links c JOIN transactions t ON t.id = c.original_txn_id
        WHERE c.amount_pence > 0
        GROUP BY c.original_txn_id
        HAVING SUM(c.amount_pence) / 100.0 > -MAX(t.amount) + %s""", [PENNY]).fetchall()
    for txn, given, paid in over_given:
        report.add(FAIL, f"Refunds give back more than was paid on {txn}",
                   f"£{float(given):,.2f} given back of £{float(paid):,.2f} paid.")

    over_linked = con.execute(
        CURRENT_LINKS + """
        SELECT c.refund_txn_id, c.amount_pence / 100.0, t.amount
        FROM current_links c JOIN transactions t ON t.id = c.refund_txn_id
        WHERE c.amount_pence > 0 AND c.amount_pence / 100.0 > t.amount + %s""", [PENNY]).fetchall()
    for txn, linked, received in over_linked:
        report.add(FAIL, f"A refund links more than it brought in: {txn}",
                   f"£{float(linked):,.2f} linked of £{float(received):,.2f} received.")

    on_splits = con.execute(
        CURRENT_LINKS + """
        SELECT c.refund_txn_id FROM current_links c
        WHERE c.amount_pence > 0
          AND (EXISTS (SELECT 1 FROM transaction_lines l WHERE l.txn_id = c.original_txn_id AND l.line_no > 0)
            OR EXISTS (SELECT 1 FROM transaction_lines l WHERE l.txn_id = c.refund_txn_id AND l.line_no > 0))""").fetchall()
    if on_splits:
        report.add(FAIL, f"{len(on_splits)} refund link(s) on split payments",
                   "A split payment's parts don't net its refund. Unlink it, or unsplit the payment.")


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
    _refund_links(con, report)
    _unplaced(con, report)
    return report
