"""The owner's "this classification is wrong" flag. One append-only row in classification_flags per flag, against the
label the payment holds now. Only a classifier label can be flagged (a rule's or your own is not the classifier's
error), and nothing else is written: not the label, the payment, its split or the categories."""
from database_functions import _now, get_con


class NotFlaggable(ValueError):
    """The payment has no classifier label to flag."""


def flag_classification(txn_id: str, note: str | None = None, reason: str = "wrong") -> int:
    """Flag the payment's current label as wrong. Returns the new flag_id."""
    con = get_con()
    row = con.execute("SELECT event_id, source FROM label_events WHERE txn_id = %s ORDER BY event_id DESC LIMIT 1",
                      [txn_id]).fetchone()
    if row is None or row[1] != "llm":
        raise NotFlaggable("This payment's category wasn't set by the classifier, so there is nothing to flag.")
    return con.execute(
        """INSERT INTO classification_flags (txn_id, label_event_id, flagged_at, reason, note)
           VALUES (%s, %s, %s, %s, %s) RETURNING flag_id""",
        [txn_id, row[0], _now(), reason, (note or "").strip() or None],
    ).fetchone()[0]
