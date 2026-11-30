"""Totals by role and by category: what counts as income, spend, investment, saving and transfers, for the Overview, the summaries and the budgets."""

from database_functions import _rows, get_con


ROLES = ("income", "spend", "investment", "saving", "transfer", "excluded")
def _validate_role(role: str) -> None:
    if role not in ROLES:
        raise ValueError(f"Invalid role {role!r} — must be one of {ROLES}")
def get_totals_by_role(date_from: str, date_to: str) -> dict[str, float]:
    """Directional totals per role in [date_from, date_to]. Always returns all
    of ROLES as keys (0.0 default) so callers never need a .get() guard.

    income sums its positive (incoming) side. "saving"/"investment" net their
    two sides together (a deposit and a later withdrawal are the same pot or
    account, so £500 in then £200 back out is genuinely £300 net saved/
    invested, not two unrelated amounts). Every other role -- "spend", and
    bidirectional ones like "transfer" (an Inbound and an Outbound Transfer
    subcategory can both carry that role) -- sums only its negative (outgoing)
    side as a positive magnitude: those can mix genuinely unrelated inbound and
    outbound movements (a refund in, an unrelated bill out), so summing every
    sign together would let them cancel into a number that looks meaningful
    but isn't (e.g. -674 + 540 nets to -134 instead of reporting the true £674
    that actually went out)."""
    con = get_con()
    rows = con.execute(
        """SELECT role, COALESCE(SUM(
               CASE WHEN role = 'income' THEN GREATEST(amount, 0)
                    WHEN role IN ('saving', 'investment') THEN -amount
                    ELSE GREATEST(-amount, 0) END
           ), 0) FROM transaction_lines
           WHERE skipped = FALSE AND created_at BETWEEN %s AND %s
           GROUP BY role""",
        [date_from, date_to]
    ).fetchall()
    totals = {r[0]: float(r[1]) for r in rows}
    for role in ROLES:
        totals.setdefault(role, 0.0)
    return totals
def get_category_totals_by_role(role: str, date_from: str, date_to: str) -> list[dict]:
    """Per-category breakdown for one role, e.g. "Spend by category". Only
    includes classified transactions -- unclassified ones surface separately
    as their own "Unclassified" bucket wherever this is displayed.

    Spend counts only the money going out, and income only the money coming in,
    as get_totals_by_role does, so the categories add up to the total. (Summing
    both sides would let a deposit coming back cancel the bill it was for.)
    Spend comes back as positive amounts."""
    _validate_role(role)
    if role == "spend":
        amount = "GREATEST(-amount, 0)"
    elif role == "income":
        amount = "GREATEST(amount, 0)"
    else:
        amount = "amount"
    return _rows(
        f"""SELECT llm_category AS category, SUM({amount}) AS total
           FROM transaction_lines
           WHERE role = %s AND llm_category IS NOT NULL
             AND skipped = FALSE AND created_at BETWEEN %s AND %s
           GROUP BY llm_category
           HAVING SUM({amount}) <> 0
           ORDER BY total DESC""",
        [role, date_from, date_to]
    )
