"""What each subcategory looks like (its usual merchants and amounts), for the classifier and the placement judge, and creating categories."""
import statistics
from database_functions import _now, _rows, get_con, insert_with_next_id


def get_subcategory_stats() -> dict[tuple[str, str], dict]:
    """How big and how regular the transactions already in each subcategory
    are, keyed by (parent name, subcategory name): count, min/median/max
    absolute amount, and the median number of days between transactions once
    there are enough of them for that to mean anything.

    This is what lets a £282 one-off be seen as not belonging next to £1,315
    monthly rent -- the names alone say nothing about either."""
    rows = get_con().execute(
        """SELECT llm_category, llm_subcategory, ABS(amount::float8), created_at
           FROM transactions
           WHERE llm_category IS NOT NULL AND llm_subcategory IS NOT NULL"""
    ).fetchall()
    grouped: dict[tuple[str, str], list] = {}
    for category, subcategory, amount, created_at in rows:
        grouped.setdefault((category, subcategory), []).append((amount, created_at))
    stats = {}
    for key, items in grouped.items():
        amounts = [a for a, _ in items]
        dates = sorted(d for _, d in items if d)
        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        stats[key] = {
            "count": len(items),
            "min": min(amounts),
            "median": statistics.median(amounts),
            "max": max(amounts),
            "gap_days": statistics.median(gaps) if len(items) >= 3 and gaps else None,
        }
    return stats
def format_subcategory_stats(stat: dict) -> str:
    if stat["min"] == stat["max"]:
        amounts = f"always £{stat['min']:.2f}"
    else:
        amounts = f"£{stat['min']:.2f}-£{stat['max']:.2f}, median £{stat['median']:.2f}"
    if stat["gap_days"] is not None:
        rhythm = f"typically one every {stat['gap_days']:.0f} day(s)"
    else:
        rhythm = f"only {stat['count']} so far, no clear rhythm"
    return f"amounts {amounts}; {rhythm}"
def get_subcategory_examples(category: str, subcategory: str, limit: int = 6) -> list[dict]:
    return _rows(
        """SELECT amount, created_at, merchant_name, counterparty_name, description, user_context
           FROM transactions
           WHERE llm_category = %s AND llm_subcategory = %s
           ORDER BY created_at DESC LIMIT %s""",
        [category, subcategory, limit],
    )
def get_merchant_history(merchant_key: str, exclude_id: str) -> list[dict]:
    """Every other classified transaction from the same merchant or
    counterparty -- evidence both that something recurs and of where it has
    been put before."""
    return _rows(
        """SELECT llm_category, llm_subcategory, ABS(amount::float8) AS amount
           FROM transactions
           WHERE id != %s AND llm_category IS NOT NULL AND llm_subcategory IS NOT NULL
           AND (LOWER(TRIM(merchant_name)) = %s OR LOWER(TRIM(counterparty_name)) = %s)
           ORDER BY created_at, id""",
        [exclude_id, merchant_key, merchant_key],
    )
def upsert_parent(name: str) -> int:
    """Get or create a live parent category by name. Returns its id."""
    con = get_con()
    row = con.execute(
        "SELECT id FROM parent_categories WHERE name = %s AND archived_at IS NULL", [name]
    ).fetchone()
    if row:
        return row[0]
    return insert_with_next_id(
        con,
        "INSERT INTO parent_categories (id, name, created_at) VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM parent_categories), %s, %s) RETURNING id",
        [name, _now()], "parent_categories",
    )
def upsert_subcategory(name: str, parent_id: int) -> int:
    """Get or create a live subcategory by name + parent_id. Returns its id."""
    con = get_con()
    row = con.execute(
        "SELECT id FROM subcategories WHERE name = %s AND parent_id = %s AND archived_at IS NULL",
        [name, parent_id]
    ).fetchone()
    if row:
        return row[0]
    return insert_with_next_id(
        con,
        "INSERT INTO subcategories (id, name, parent_id, created_at) VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM subcategories), %s, %s, %s) RETURNING id",
        [name, parent_id, _now()], "subcategories",
    )
