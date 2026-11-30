"""Reading and saving splits of a payment across categories. Saving checks the lines through splits.validate."""
import json
from database_functions import get_con


def get_subcategory_options() -> list[dict]:
    """Every live subcategory as a form option: its label ("Parent › Sub") and its ids."""
    rows = get_con().execute("""
        SELECT p.name, s.name, p.id, s.id FROM subcategories s
        JOIN parent_categories p ON p.id = s.parent_id
        WHERE s.archived_at IS NULL AND p.archived_at IS NULL
        ORDER BY p.name, s.name
    """).fetchall()
    return [{"label": f"{p} › {s}", "parent_id": p_id, "subcategory_id": s_id} for p, s, p_id, s_id in rows]
def get_split(txn_id: str) -> list[dict]:
    """The current split of a payment: its lines, or [] if it isn't split."""
    row = get_con().execute(
        """SELECT lines FROM split_events WHERE txn_id = %s ORDER BY event_id DESC LIMIT 1""",
        [txn_id],
    ).fetchone()
    return list(row[0]) if row and row[0] else []
def set_split(txn_id: str, lines: list[dict], source: str) -> None:
    """Split a payment across categories, or clear the split with lines=[]. `lines` are dicts of
    {"parent_id", "subcategory_id", "pence"} (see splits.Line). The lines are checked against the
    payment first, so a split that doesn't add up is never stored. Each change is a new row, so the
    history of splits is kept."""
    import json
    import splits
    if source not in ("telegram", "dashboard"):
        raise ValueError(f"unknown split source {source!r}")
    con = get_con()
    if lines:
        splits.validate(con, txn_id, [splits.Line(int(l["parent_id"]), l.get("subcategory_id"), int(l["pence"]))
                                      for l in lines])
    con.execute(
        "INSERT INTO split_events (txn_id, lines, source) VALUES (%s, %s, %s)",
        [txn_id, json.dumps(lines), source],
    )
