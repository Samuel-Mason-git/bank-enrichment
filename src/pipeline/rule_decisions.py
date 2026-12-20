"""Answering a rule suggestion: "Create rule" or "No thanks". One place for it, so the Telegram card's buttons and the
dashboard's Rules page make the same rule and record the same answer, whichever is used first."""
from dataclasses import dataclass

from database_functions import insert_with_next_id, now


@dataclass
class Decision:
    """What answering did. outcome: "approved" (a rule was made), "denied", "category_gone" (its subcategory was
    deleted since, so the suggestion is dropped and no rule made), "missing" (no such suggestion), or "already"
    (answered before: `status` says how)."""
    outcome: str
    match_value: str = ""
    category: str = ""
    subcategory: str = ""
    status: str = ""
    rule_id: int | None = None


def pending_rule_suggestions(con) -> list[dict]:
    """The suggestions waiting for an answer, oldest first, as their cards show them."""
    cur = con.execute("""SELECT id, match_field, match_value, category, subcategory, txn_count, auto_context,
                                llm_reasoning, proposed_at, sent_at
                         FROM rule_suggestions WHERE status = 'pending' ORDER BY proposed_at, id""")
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def decide(con, suggestion_id: int, approve: bool) -> Decision:
    """Answer one suggestion. Approving makes an exact-match rule with its context and a fixed placement: the
    pattern was never once categorised differently, and was judged single-purpose before it was suggested.
    The answer is recorded first, and only while it's still pending, so the card and the dashboard answering at
    once can't both make a rule."""
    claimed = con.execute(
        """UPDATE rule_suggestions SET status = %s, decided_at = %s WHERE id = %s AND status = 'pending'
           RETURNING match_field, match_value, auto_context, category, subcategory""",
        ["approved" if approve else "denied", now(), suggestion_id]).fetchone()
    if claimed is None:
        row = con.execute("SELECT match_value, category, subcategory, status FROM rule_suggestions WHERE id = %s",
                          [suggestion_id]).fetchone()
        return Decision("already", *row[:3], status=row[3]) if row else Decision("missing")
    match_field, match_value, auto_context, category, subcategory = claimed
    if not approve:
        return Decision("denied", match_value, category, subcategory)
    found = con.execute(
        """SELECT s.id FROM subcategories s JOIN parent_categories p ON p.id = s.parent_id
           WHERE p.name = %s AND s.name = %s AND s.archived_at IS NULL AND p.archived_at IS NULL""",
        [category, subcategory]).fetchone()
    if found is None:
        # Suggested again if it still fits, against the categories as they are now.
        con.execute("DELETE FROM rule_suggestions WHERE id = %s", [suggestion_id])
        return Decision("category_gone", match_value, category, subcategory)
    rule_id = insert_with_next_id(
        con,
        """INSERT INTO rules (id, name, match_field, match_type, match_value, auto_context, subcategory_id)
           VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM rules), %s, %s, 'exact', %s, %s, %s) RETURNING id""",
        [f"Suggested: {match_value}", match_field, match_value, auto_context, found[0]], "rules",
    )
    return Decision("approved", match_value, category, subcategory, rule_id=rule_id)
