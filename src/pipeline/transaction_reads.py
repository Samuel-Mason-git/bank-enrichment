"""Reading payments and the taxonomy for the pipeline and the dashboard, and the headline counts."""

from database_functions import CURRENT_LABELS, _DEFAULT_ROLE, _rows, get_con


def get_all_transactions() -> list[dict]:
    return _rows("SELECT * FROM transactions ORDER BY created_at DESC")
def get_transaction(transaction_id: str) -> dict | None:
    rows = _rows("SELECT * FROM transactions WHERE id = %s", [transaction_id])
    return rows[0] if rows else None
def get_unclassified() -> list[dict]:
    """The classifier's to-do list: answered, not skipped, not fully labelled,
    and not held back behind a category proposal awaiting a Telegram decision
    (otherwise every run would re-submit those to the LLM and risk a duplicate
    proposal and card)."""
    return _rows("SELECT * FROM needs_label ORDER BY created_at DESC")
def get_parents() -> list[dict]:
    """Live parent categories, with how many transactions each holds."""
    return _rows(
        f"""WITH labels AS ({CURRENT_LABELS})
           SELECT p.id, p.name, p.created_at,
                  COUNT(t.txn_id) AS transaction_count,
                  COALESCE(pr.role, {_DEFAULT_ROLE}, 'spend') AS role
           FROM parent_categories p
           LEFT JOIN labels t ON t.parent_id = p.id
           LEFT JOIN category_roles pr ON pr.parent_id = p.id AND pr.subcategory_id IS NULL
           WHERE p.archived_at IS NULL
           GROUP BY p.id, p.name, p.created_at, pr.role
           ORDER BY transaction_count DESC, p.name ASC"""
    )
def get_subcategories() -> list[dict]:
    """Live subcategories, with how many transactions each holds."""
    return _rows(
        f"""WITH labels AS ({CURRENT_LABELS})
           SELECT s.id, s.name, s.parent_id, p.name AS parent_name, s.created_at,
                  COUNT(t.txn_id) AS transaction_count,
                  sr.role AS role_override,
                  COALESCE(pr.role, {_DEFAULT_ROLE}, 'spend') AS parent_role
           FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           LEFT JOIN labels t ON t.subcategory_id = s.id
           LEFT JOIN category_roles sr ON sr.subcategory_id = s.id
           LEFT JOIN category_roles pr ON pr.parent_id = p.id AND pr.subcategory_id IS NULL
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL
           GROUP BY s.id, s.name, s.parent_id, p.name, s.created_at, sr.role, pr.role
           ORDER BY p.name ASC, transaction_count DESC, s.name ASC"""
    )
def get_stats() -> dict:
    con = get_con()
    total = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    total_spend = con.execute(
        "SELECT SUM(amount) FROM transactions WHERE amount < 0"
    ).fetchone()[0] or 0
    total_income = con.execute(
        "SELECT SUM(amount) FROM transactions WHERE amount > 0"
    ).fetchone()[0] or 0
    unclassified = con.execute(
        "SELECT COUNT(*) FROM transactions WHERE llm_category IS NULL AND skipped = FALSE"
    ).fetchone()[0]
    skipped = con.execute(
        "SELECT COUNT(*) FROM transactions WHERE skipped = TRUE"
    ).fetchone()[0]
    by_category = con.execute(
        """SELECT llm_category, COUNT(*), SUM(amount)
           FROM transactions
           WHERE llm_category IS NOT NULL
           GROUP BY llm_category
           ORDER BY SUM(amount) ASC"""
    ).fetchall()
    return {
        "total": total,
        "total_spend": abs(total_spend),
        "total_income": total_income,
        "unclassified": unclassified,
        "skipped": skipped,
        "by_category": [
            {"category": r[0], "count": r[1], "total": r[2]}
            for r in by_category
        ],
    }
