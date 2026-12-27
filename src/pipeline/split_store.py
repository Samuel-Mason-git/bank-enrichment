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


def read_split_parts() -> tuple[list[str], list[tuple]]:
    """The lines of every split payment (its latest split, if that has lines), as (columns, rows): one row per
    line, with the same values transaction_lines gives for them: id, line_no, amount (signed like the payment),
    llm_category, llm_subcategory and role, then
    part_context: the line's own note, if it has one. It reads split_events and the category tables only, so the
    transaction_lines view, which works out every payment, is never read here."""
    result = get_con().execute("""
        WITH latest AS (
            SELECT DISTINCT ON (txn_id) txn_id, lines FROM split_events ORDER BY txn_id, event_id DESC
        ),
        parts AS (
            SELECT t.id AS txn_id, o.n AS line_no,
                   SIGN(t.amount) * (l->>'pence')::NUMERIC / 100 AS amount,
                   (l->>'parent_id')::INTEGER AS parent_id,
                   NULLIF(l->>'subcategory_id', '')::INTEGER AS subcategory_id,
                   NULLIF(l->>'context', '') AS part_context
            FROM latest s
            JOIN transactions t ON t.id = s.txn_id
            CROSS JOIN LATERAL jsonb_array_elements(s.lines) WITH ORDINALITY AS o(l, n)
            WHERE jsonb_array_length(s.lines) > 0
        )
        SELECT p.txn_id AS id, p.line_no, p.amount,
               pc.name AS llm_category,
               sc.name AS llm_subcategory,
               COALESCE(sub_role.role, parent_role.role,
                        default_role_for_parent(pc.name),
                        CASE WHEN pc.name IS NOT NULL THEN 'spend' END,
                        CASE WHEN p.amount >= 0 THEN 'income' ELSE 'spend' END) AS role,
               p.part_context
        FROM parts p
        LEFT JOIN subcategories sc ON sc.id = p.subcategory_id
        LEFT JOIN parent_categories pc ON pc.id = COALESCE(sc.parent_id, p.parent_id)
        LEFT JOIN category_roles sub_role ON sub_role.subcategory_id = p.subcategory_id
        LEFT JOIN category_roles parent_role
            ON parent_role.parent_id = pc.id AND parent_role.subcategory_id IS NULL
        ORDER BY p.txn_id, p.line_no
    """)
    cols = [c.name for c in result.description]
    return cols, result.fetchall()


def set_split(txn_id: str, lines: list[dict], source: str) -> None:
    """Split a payment across categories, or clear the split with lines=[]. See splits.save: the one place a
    split is checked and written."""
    import splits
    splits.save(get_con(), txn_id, lines, source)