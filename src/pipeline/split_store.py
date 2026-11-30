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
    """Split a payment across categories, or clear the split with lines=[]. See splits.save: the one place a
    split is checked and written."""
    import splits
    splits.save(get_con(), txn_id, lines, source)