"""Answering the questions the worker asks on Telegram: rule suggestions, new-category cards (and second looks) and
category changes. One place for each answer, so the Telegram card's buttons and the dashboard's own make the same
change, whichever is used first. Each answer is recorded only while the question is still pending: answering on
both at once, or twice, counts once, and the later one is told how it was already answered.

A rule is made at once. A category pick or a category change is only recorded: the next pipeline run creates the
category and moves or classifies the payments."""
from dataclasses import dataclass

from database_functions import insert_with_next_id, now


@dataclass
class Decision:
    """What answering did. outcome: "approved", "denied", "selected" (a category option picked), "regenerate" (fresh
    options asked for), "category_gone" (a rule suggestion's subcategory was deleted since, so it's dropped and no
    rule made), "missing" (no such question), or "already" (answered before: `status` says how)."""
    outcome: str
    match_value: str = ""
    category: str = ""
    subcategory: str = ""
    status: str = ""
    rule_id: int | None = None
    label: str = ""   # what was picked or proposed, as the card names it


def pending_rule_suggestions(con) -> list[dict]:
    """The suggestions waiting for an answer, oldest first, as their cards show them."""
    cur = con.execute("""SELECT id, match_field, match_value, category, subcategory, txn_count, auto_context,
                                llm_reasoning, proposed_at, sent_at
                         FROM rule_suggestions WHERE status = 'pending' ORDER BY proposed_at, id""")
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def answer_rule(con, suggestion_id: int, approve: bool) -> Decision:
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


def _rows(con, sql: str, params=()) -> list[dict]:
    cur = con.execute(sql, params)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def pending_category_proposals(con) -> list[dict]:
    """New-category cards and second looks waiting for a pick, oldest first: their options, examples and payments."""
    return _rows(con, """SELECT id, options, txn_ids, examples, proposed_at FROM category_proposals
                         WHERE status = 'pending' ORDER BY proposed_at, id""")


def option_label(option: dict) -> str:
    return f"{option['parent_name']} › {option['subcategory_name']}"


def answer_category(con, proposal_id: int, action: str, option: int | None = None) -> Decision:
    """action: "select" (with `option`, its index), "regenerate" (fresh options next run; these stay usable later),
    or "denyall" (none of these: they're ruled out)."""
    if action == "select":
        sql = ("UPDATE category_proposals SET status = 'selected', selected_option = %s, decided_at = %s "
               "WHERE id = %s AND status = 'pending' RETURNING options")
        params = [option, now(), proposal_id]
    elif action == "regenerate":
        # Recorded as "denied", but regenerate_requested keeps these options off the permanent denied-name
        # blocklist, since asking for something different isn't a verdict that these were wrong -- and it keeps
        # the hold on the payments until the fresh proposal takes them over.
        sql = ("UPDATE category_proposals SET status = 'denied', regenerate_requested = TRUE, decided_at = %s "
               "WHERE id = %s AND status = 'pending' RETURNING options")
        params = [now(), proposal_id]
    else:
        sql = ("UPDATE category_proposals SET status = 'denied', decided_at = %s "
               "WHERE id = %s AND status = 'pending' RETURNING options")
        params = [now(), proposal_id]
    claimed = con.execute(sql, params).fetchone()
    if claimed is None:
        row = con.execute("SELECT status FROM category_proposals WHERE id = %s", [proposal_id]).fetchone()
        return Decision("already", status=row[0]) if row else Decision("missing")
    if action == "select":
        return Decision("selected", label=option_label(claimed[0][option]))
    return Decision("regenerate" if action == "regenerate" else "denied")


def pending_taxonomy_proposals(con) -> list[dict]:
    """Category changes from the monthly review waiting for an answer, oldest first."""
    return _rows(con, """SELECT id, action, parent_name, source_sub, target_parent, proposed_sub, rationale,
                                jsonb_array_length(evidence_ids) AS evidence_count, examples, proposed_at
                         FROM taxonomy_proposals WHERE status = 'pending' ORDER BY proposed_at, id""")


def answer_taxonomy(con, proposal_id: int, approve: bool) -> Decision:
    claimed = con.execute(
        "UPDATE taxonomy_proposals SET status = %s, decided_at = %s WHERE id = %s AND status = 'pending' "
        "RETURNING proposed_sub",
        ["approved" if approve else "denied", now(), proposal_id]).fetchone()
    if claimed is None:
        row = con.execute("SELECT proposed_sub, status FROM taxonomy_proposals WHERE id = %s",
                          [proposal_id]).fetchone()
        return Decision("already", status=row[1], label=row[0]) if row else Decision("missing")
    return Decision("approved" if approve else "denied", label=claimed[0])
