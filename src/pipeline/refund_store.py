"""Refunds: linking money that came back (a refund) to the payment it returns.

A link nets the original payment's spend, and the refund itself, in the parts view (schema.sql), so a refund
reduces the category it was spent in instead of counting as income. The rules, all checked here:

- the refund is money in, not a top-up, and isn't skipped or split;
- the original is money out, not skipped, not split, and happened before the refund;
- both are within REFUND_WINDOW_DAYS of each other;
- a refund links to one original at a time, and an original can be given back in several refunds, but never
  more than its amount;
- the amount linked is the smaller of what's left of the refund and what's left of the original.

Links are append-only, like splits: the newest row for a refund is its link, and amount 0 unlinks it.
"""
from datetime import timedelta

REFUND_WINDOW_DAYS = 90
SOURCES = ("dashboard", "suggested")


def _txn(con, txn_id: str) -> dict | None:
    row = con.execute(
        """SELECT t.id, round(t.amount * 100)::BIGINT AS pence,
                  lower(trim(coalesce(t.merchant_name, ''))) AS merchant,
                  lower(trim(coalesce(t.counterparty_name, ''))) AS counterparty,
                  t.created_at, t.is_load, t.skipped,
                  EXISTS (SELECT 1 FROM transaction_lines l WHERE l.txn_id = t.id AND l.line_no > 0) AS is_split,
                  coalesce(t.description, '') AS description
           FROM transactions t WHERE t.id = %s""", [txn_id]).fetchone()
    if not row:
        return None
    keys = ["id", "pence", "merchant", "counterparty", "created_at", "is_load", "skipped", "is_split", "description"]
    return dict(zip(keys, row))


def _current_link(con, refund_id: str) -> tuple[str, int] | None:
    """(original payment id, pence linked) for a refund's current link, or None if it isn't linked."""
    row = con.execute(
        """SELECT original_txn_id, amount_pence FROM refund_links WHERE refund_txn_id = %s
           ORDER BY event_id DESC LIMIT 1""", [refund_id]).fetchone()
    if not row or row[1] <= 0:
        return None
    return row[0], int(row[1])


def linked_in(con, refund_id: str) -> int:
    """Pence of this refund that's already matched to an original payment."""
    link_ = _current_link(con, refund_id)
    return link_[1] if link_ else 0


def linked_out(con, original_id: str) -> int:
    """Pence of this original payment that's already been given back, across all its refunds."""
    row = con.execute(
        """SELECT COALESCE(SUM(amount_pence), 0) FROM (
               SELECT DISTINCT ON (refund_txn_id) refund_txn_id, original_txn_id, amount_pence
               FROM refund_links ORDER BY refund_txn_id, event_id DESC) c
           WHERE original_txn_id = %s AND amount_pence > 0""", [original_id]).fetchone()
    return int(row[0])


def _within_window(refund: dict, original: dict) -> bool:
    return (original["created_at"] <= refund["created_at"]
            and refund["created_at"] - original["created_at"] <= timedelta(days=REFUND_WINDOW_DAYS))


def _same_payee(refund: dict, original: dict) -> bool:
    if refund["merchant"] and refund["merchant"] == original["merchant"]:
        return True
    return bool(refund["counterparty"]) and refund["counterparty"] == original["counterparty"]


def suggest(con, refund_id: str) -> dict | None:
    """The payment this refund most likely returns, or None. Same payee, within the window, with something left
    to give back. An exact amount is preferred, then the nearest in time."""
    refund = _txn(con, refund_id)
    if not refund or refund["pence"] <= 0 or refund["is_load"] or refund["skipped"] or refund["is_split"]:
        return None
    left_in = refund["pence"] - linked_in(con, refund_id)
    if left_in <= 0 or not (refund["merchant"] or refund["counterparty"]):
        return None
    candidate_ids = con.execute(
        """SELECT t.id FROM transactions t
           WHERE t.amount < 0 AND NOT t.skipped AND NOT t.is_load AND t.id <> %s
             AND t.created_at <= %s AND t.created_at >= %s
             AND NOT EXISTS (SELECT 1 FROM transaction_lines l WHERE l.txn_id = t.id AND l.line_no > 0)""",
        [refund_id, refund["created_at"], refund["created_at"] - timedelta(days=REFUND_WINDOW_DAYS)]).fetchall()
    best = None
    for (original_id,) in candidate_ids:
        original = _txn(con, original_id)
        if not original or not _same_payee(refund, original):
            continue
        left_out = -original["pence"] - linked_out(con, original_id)
        if left_out <= 0:
            continue
        amount = min(left_in, left_out)
        gap = abs((refund["created_at"] - original["created_at"]).total_seconds())
        rank = (amount == left_in, -gap)
        if best is None or rank > best[0]:
            best = (rank, {"original_txn_id": original_id, "amount_pence": amount,
                           "created_at": original["created_at"], "description": original["description"]})
    return best[1] if best else None


def link(con, refund_id: str, original_id: str, source: str = "dashboard") -> int:
    """Link a refund to the payment it returns. Returns the pence linked. Raises ValueError, with the reason,
    if the pair doesn't follow the rules in this module's docstring."""
    if source not in SOURCES:
        raise ValueError(f"unknown refund source {source!r}")
    if refund_id == original_id:
        raise ValueError("A payment can't be a refund of itself.")
    with con.transaction():
        # Lock both payments until the link is written, so two links at once can't each see the same room left
        # on the original and together give back more than it cost.
        con.execute("SELECT id FROM transactions_raw WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
                    [[refund_id, original_id]])
        refund, original = _txn(con, refund_id), _txn(con, original_id)
        if not refund or not original:
            raise ValueError("That payment isn't in the database any more.")
        if refund["pence"] <= 0 or refund["is_load"]:
            raise ValueError("A refund is money coming back in, and not a top-up.")
        if original["pence"] >= 0 or original["is_load"]:
            raise ValueError("A refund returns money that went out, so it has to be linked to a payment out.")
        if refund["skipped"] or original["skipped"]:
            raise ValueError("A skipped payment can't be linked.")
        if refund["is_split"] or original["is_split"]:
            raise ValueError("A split payment can't be linked to a refund. Link the refund to an unsplit payment.")
        if not _within_window(refund, original):
            raise ValueError(f"A refund has to come after the payment it returns, and within "
                             f"{REFUND_WINDOW_DAYS} days.")
        if linked_in(con, refund_id):
            raise ValueError("This refund is already linked. Unlink it first to choose another payment.")
        left_out = -original["pence"] - linked_out(con, original_id)
        if left_out <= 0:
            raise ValueError("Everything in that payment has already been given back.")
        amount = min(refund["pence"], left_out)
        con.execute(
            "INSERT INTO refund_links (refund_txn_id, original_txn_id, amount_pence, source) VALUES (%s, %s, %s, %s)",
            [refund_id, original_id, amount, source])
    return amount


def is_linked(con, txn_id: str) -> bool:
    """Whether a payment is linked to a refund, either as the refund or as the payment it returns. A split can't be
    saved on such a payment: the parts view nets the links only on unsplit payments."""
    row = con.execute(
        """SELECT EXISTS (SELECT 1 FROM (
               SELECT DISTINCT ON (refund_txn_id) refund_txn_id, original_txn_id, amount_pence
               FROM refund_links ORDER BY refund_txn_id, event_id DESC) c
           WHERE c.amount_pence > 0 AND (c.refund_txn_id = %s OR c.original_txn_id = %s))""",
        [txn_id, txn_id]).fetchone()
    return bool(row[0])


def unlink(con, refund_id: str) -> None:
    """Take a refund's link back off. Raises ValueError if it isn't linked."""
    link_ = _current_link(con, refund_id)
    if not link_:
        raise ValueError("That refund isn't linked to anything.")
    con.execute(
        "INSERT INTO refund_links (refund_txn_id, original_txn_id, amount_pence, source) VALUES (%s, %s, 0, 'dashboard')",
        [refund_id, link_[0]])


def refunds_of(con, original_id: str) -> list[dict]:
    """The refunds currently linked to a payment, newest first."""
    rows = con.execute(
        """SELECT c.refund_txn_id, c.amount_pence, t.created_at, coalesce(t.description, '')
           FROM (SELECT DISTINCT ON (refund_txn_id) refund_txn_id, original_txn_id, amount_pence
                 FROM refund_links ORDER BY refund_txn_id, event_id DESC) c
           JOIN transactions t ON t.id = c.refund_txn_id
           WHERE c.original_txn_id = %s AND c.amount_pence > 0
           ORDER BY t.created_at DESC""", [original_id]).fetchall()
    return [{"refund_txn_id": r[0], "amount_pence": int(r[1]), "created_at": r[2], "description": r[3]} for r in rows]


def link_of(con, refund_id: str) -> dict | None:
    """The payment a refund is currently linked to, or None."""
    link_ = _current_link(con, refund_id)
    if not link_:
        return None
    original = _txn(con, link_[0])
    return {"original_txn_id": link_[0], "amount_pence": link_[1],
            "description": original["description"] if original else "",
            "created_at": original["created_at"] if original else None}
