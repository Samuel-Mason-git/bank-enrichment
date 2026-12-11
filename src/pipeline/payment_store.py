"""Changing what happens to a payment: its category, context, skip and delete, and the history of each. Also the queue of payments still waiting, one payment in full, and the lifetime counts."""
from datetime import datetime, timezone
from psycopg.types.json import Jsonb
from database_functions import LONDON, _now, _rows, get_con, log
from transaction_reads import get_transaction


# A split payment has no category of its own: its parts do. So it's classified once every part of its latest split
# has a category, and is still waiting for the classifier until then.
_SPLIT_PLACED_SQL = """EXISTS (
    SELECT 1 FROM (SELECT DISTINCT ON (txn_id) txn_id, lines FROM split_events
                   WHERE txn_id = t.id ORDER BY txn_id, event_id DESC) s
    WHERE jsonb_array_length(s.lines) > 0
      AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(s.lines) part
                      WHERE part->>'subcategory_id' IS NULL))"""
STATUS_SQL = f"""CASE WHEN t.skipped THEN 'skipped'
                     WHEN t.enriched_at IS NULL THEN 'pending'
                     WHEN {_SPLIT_PLACED_SQL} THEN 'classified'
                     WHEN t.llm_subcategory IS NULL AND t.pending_category_proposal_id IS NOT NULL THEN 'held'
                     WHEN t.llm_subcategory IS NULL THEN 'enriched'
                     ELSE 'classified' END"""
_RULE_NAME_SQL = """CASE WHEN {alias}.rule_id IS NOT NULL
                         THEN 'rule "' || COALESCE(r.name, '#' || {alias}.rule_id::TEXT) || '"' END"""
_SOURCE_BY_MODEL = {
    "quick-tap": "quick_tap", "rule": "rule", "category-proposal": "proposal",
    "taxonomy-proposal": "proposal", "manual": "manual", "judge": "judge",
}
# Paths where you chose the category for this payment yourself (label_events.by_owner). A taxonomy proposal is a
# restructure you approved for a group, not a call on each payment, so it isn't one.
_CHOSEN_BY_OWNER = {"quick-tap", "manual", "category-proposal"}
def update_classification(
    transaction_id: str,
    category: str | None,
    subcategory: str | None,
    confidence: float | None,
    model: str,
    source: str | None = None,
) -> None:
    """A new label for a transaction. Names that aren't (or are no longer) in
    the taxonomy can't be recorded against an id, so they raise rather than
    file the transaction somewhere that doesn't exist. A transaction that has
    just been classified -- by any path -- is never still waiting on a
    category decision, so any hold on it is released too."""
    parent_id, subcategory_id = label_ids(category, subcategory)
    if category is not None and (parent_id is None or (subcategory is not None and subcategory_id is None)):
        raise ValueError(f"{category!r} / {subcategory!r} isn't in the taxonomy")
    get_con().execute(
        """INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, model, confidence, set_at, by_owner)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        [transaction_id, parent_id, subcategory_id, source or _SOURCE_BY_MODEL.get(model, "llm"),
         model, confidence, _now(), model in _CHOSEN_BY_OWNER],
    )
    release_holds([transaction_id])
def clear_label(transaction_id: str, keep_parent: bool = False) -> None:
    """Take a transaction's label away (or just its subcategory), as deleting a
    category does."""
    t = get_transaction(transaction_id)
    parent_id = t["parent_id"] if (t and keep_parent) else None
    get_con().execute(
        """INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, set_at, by_owner)
           VALUES (%s, %s, NULL, 'manual', %s, FALSE)""",
        [transaction_id, parent_id, _now()],
    )
def update_transaction_details(transaction_id: str, created_at, user_context: str | None) -> None:
    """A corrected date and/or context from the dashboard, as a new context
    event. The date is kept as an override only if it differs from Monzo's
    own, so Monzo's stays in the payload untouched."""
    con = get_con()
    current = con.execute(
        """SELECT skipped, raw_payload -> 'data' ->> 'created'
           FROM transactions WHERE id = %s""",
        [transaction_id],
    ).fetchone()
    if not current:
        raise ValueError(f"No transaction {transaction_id}")
    skipped, monzo_created = current
    override = None
    if created_at:
        # A date typed in the dashboard is London time, as the dashboard shows it.
        wanted = created_at if isinstance(created_at, datetime) else datetime.fromisoformat(str(created_at))
        if wanted.tzinfo is None:
            wanted = wanted.replace(tzinfo=LONDON)
        monzo = datetime.fromisoformat(monzo_created.replace("Z", "+00:00")) if monzo_created else None
        if monzo is None or wanted != monzo:
            override = wanted
    con.execute(
        """INSERT INTO context_events (txn_id, user_context, skipped, created_at_override, source, set_at)
           VALUES (%s, %s, %s, %s, 'dashboard', %s)""",
        [transaction_id, user_context, bool(skipped), override, _now()],
    )
def release_holds(transaction_ids: list[str]) -> None:
    """Take these transactions out of whatever category proposal is holding
    them back from the classifier."""
    if not transaction_ids:
        return
    con = get_con()
    wanted = set(transaction_ids)
    for proposal_id, held in con.execute(
        "SELECT id, txn_ids FROM category_proposals WHERE txn_ids <> '[]'"
    ).fetchall():
        kept = [t for t in held if t not in wanted]
        if len(kept) != len(held):
            con.execute("UPDATE category_proposals SET txn_ids = %s WHERE id = %s", [Jsonb(kept), proposal_id])
def label_ids(category: str | None, subcategory: str | None) -> tuple[int | None, int | None]:
    """(parent id, subcategory id) of a live category pair, by name. Either is
    None if it doesn't exist (or the name was None)."""
    con = get_con()
    if category is None:
        return None, None
    parent = con.execute(
        "SELECT id FROM parent_categories WHERE name = %s AND archived_at IS NULL", [category]
    ).fetchone()
    if not parent:
        return None, None
    if subcategory is None:
        return parent[0], None
    sub = con.execute(
        "SELECT id FROM subcategories WHERE name = %s AND parent_id = %s AND archived_at IS NULL",
        [subcategory, parent[0]],
    ).fetchone()
    return parent[0], (sub[0] if sub else None)
def set_context(transaction_id: str, context: str | None, *, skipped: bool = False) -> None:
    """A payment's context given, changed, skipped or unskipped from the
    dashboard: a new context event carrying any corrected date forward. A label
    a rule set is cleared, since what you said now decides the category."""
    con = get_con()
    with con.transaction():
        previous = con.execute(
            """SELECT created_at_override FROM context_events
               WHERE txn_id = %s AND source <> 'request' ORDER BY event_id DESC LIMIT 1""",
            [transaction_id],
        ).fetchone()
        con.execute(
            """INSERT INTO context_events (txn_id, user_context, skipped, created_at_override, source, set_at)
               VALUES (%s, %s, %s, %s, 'dashboard', %s)""",
            [transaction_id, context, skipped, previous[0] if previous else None, _now()],
        )
        label_source = con.execute(
            "SELECT source FROM label_events WHERE txn_id = %s ORDER BY event_id DESC LIMIT 1", [transaction_id]
        ).fetchone()
        if label_source and label_source[0] == "rule":
            con.execute(
                "INSERT INTO label_events (txn_id, source, set_at, by_owner) VALUES (%s, 'manual', %s, FALSE)",
                [transaction_id, _now()],
            )
def skip_transaction(transaction_id: str) -> None:
    set_context(transaction_id, "Skipped", skipped=True)
def unskip_transaction(transaction_id: str) -> None:
    """Counted again, with no context: the classifier picks it up on its next run."""
    set_context(transaction_id, None, skipped=False)
def delete_transaction(transaction_id: str) -> None:
    """Gone for good, with its history -- for a test payment or a mistake, not
    for something you'd rather not see (skip that instead)."""
    con = get_con()
    with con.transaction():
        for table in ("label_events", "context_events", "judge_reviews", "transaction_updates"):
            con.execute(f"DELETE FROM {table} WHERE txn_id = %s", [transaction_id])
        con.execute("DELETE FROM transactions_raw WHERE id = %s", [transaction_id])
    log.info(f"Transaction deleted from the dashboard: {transaction_id}")
def get_queue_transactions() -> list[dict]:
    """Every payment with where it's up to and how often you were asked about
    it, newest first. The Queue page shows the pending and enriched ones."""
    return _rows(
        f"""WITH asks AS (SELECT txn_id, COUNT(*) AS times_asked, MAX(set_at) AS last_asked
                          FROM context_events WHERE source = 'request' GROUP BY txn_id)
            SELECT t.id, t.created_at, t.received_at, t.amount, t.merchant_name, t.counterparty_name,
                   t.description, t.user_context, t.skipped, t.llm_category, t.llm_subcategory,
                   {STATUS_SQL} AS status,
                   COALESCE(a.times_asked, 0) AS times_asked,
                   a.last_asked AT TIME ZONE 'Europe/London' AS last_asked
            FROM transactions t LEFT JOIN asks a ON a.txn_id = t.id
            ORDER BY t.created_at DESC"""
    )
def get_payment(transaction_id: str) -> dict | None:
    """One payment as the Payment page shows it: the transactions view's row,
    its status, and how often you were asked about it."""
    rows = _rows(
        f"""SELECT t.*, {STATUS_SQL} AS status,
                   (SELECT COUNT(*) FROM context_events e
                    WHERE e.txn_id = t.id AND e.source = 'request') AS times_asked
            FROM transactions t WHERE t.id = %s""",
        [transaction_id],
    )
    return rows[0] if rows else None
def get_payment_history(transaction_id: str) -> list[dict]:
    """Everything that's happened to a payment, oldest first: it arriving,
    Monzo updating it, each question, answer, skip and label (and which rule,
    if one did it), the judge's reviews, new-category suggestions, and every
    call to Claude that was about it (call_id set on those). Times in London."""
    return _rows(
        """SELECT h.at AT TIME ZONE 'Europe/London' AS at, h.kind, h.source, h.detail, h.extra, h.call_id FROM (
               SELECT received_at AS at, 'arrived' AS kind, 'webhook' AS source,
                      NULL::TEXT AS detail, NULL::TEXT AS extra, NULL::BIGINT AS call_id
               FROM transactions_raw WHERE id = %(id)s
               UNION ALL
               SELECT received_at, 'updated', source, NULL, NULL, NULL
               FROM transaction_updates WHERE txn_id = %(id)s
               UNION ALL
               SELECT c.set_at,
                      CASE WHEN c.source = 'request' THEN 'asked'
                           WHEN c.skipped THEN 'skipped'
                           WHEN c.tapped_subcategory_id IS NOT NULL THEN 'tapped'
                           WHEN c.user_context IS NULL AND c.source = 'rule' THEN 'rule'
                           WHEN c.user_context IS NULL THEN 'context cleared'
                           ELSE 'context' END,
                      c.source, COALESCE(c.user_context, (SELECT p.name || ' › ' || s.name FROM subcategories s
                                                          JOIN parent_categories p ON p.id = s.parent_id
                                                          WHERE s.id = c.tapped_subcategory_id)),
                      NULLIF(concat_ws(' · ', """ + _RULE_NAME_SQL.format(alias="c") + """,
                                       CASE WHEN c.created_at_override IS NOT NULL
                                            THEN 'date set to ' || to_char(c.created_at_override AT TIME ZONE 'Europe/London',
                                                                           'DD Mon YYYY HH24:MI') END), ''),
                      NULL
               FROM context_events c LEFT JOIN rules r ON r.id = c.rule_id WHERE c.txn_id = %(id)s
               UNION ALL
               SELECT l.set_at,
                      CASE WHEN l.parent_id IS NULL THEN 'label cleared' ELSE 'labelled' END,
                      l.source,
                      CASE WHEN p.name IS NOT NULL THEN p.name || COALESCE(' › ' || s.name, '') END,
                      NULLIF(concat_ws(' · ', """ + _RULE_NAME_SQL.format(alias="l") + """,
                                       CASE WHEN l.source <> 'rule' THEN l.model END,
                                       CASE WHEN l.confidence IS NOT NULL
                                            THEN round(l.confidence * 100)::TEXT || '%% sure' END), ''),
                      NULL
               FROM label_events l
               LEFT JOIN parent_categories p ON p.id = l.parent_id
               LEFT JOIN subcategories s ON s.id = l.subcategory_id
               LEFT JOIN rules r ON r.id = l.rule_id
               WHERE l.txn_id = %(id)s
               UNION ALL
               SELECT reviewed_at, 'reviewed', 'judge', category || ' › ' || subcategory, outcome, NULL
               FROM judge_reviews WHERE txn_id = %(id)s
               UNION ALL
               SELECT proposed_at, 'proposed', 'proposal',
                      (SELECT string_agg((o->>'parent_name') || ' › ' || (o->>'subcategory_name'), ' / ')
                       FROM jsonb_array_elements(options) o),
                      status, NULL
               FROM category_proposals WHERE txn_ids ? %(id)s
               UNION ALL
               SELECT started_at, 'llm call', job,
                      concat_ws(' · ', COALESCE(response_model, model), (input_tokens + cache_read_tokens + cache_write_5m_tokens
                                + cache_write_1h_tokens)::TEXT || ' in / ' || output_tokens::TEXT || ' out'),
                      concat_ws(' · ', CASE WHEN cost_usd IS NOT NULL THEN '$' || round(cost_usd, 4)::TEXT END,
                                CASE WHEN error IS NOT NULL THEN 'failed' END,
                                CASE WHEN parsed = false THEN 'reply unusable' END),
                      call_id
               FROM llm_calls WHERE txn_ids ? %(id)s
           ) h
           ORDER BY h.at""",
        {"id": transaction_id},
    )
def get_lifetime_stats() -> dict:
    """Totals since the start, as the server's old queue page showed them."""
    return _rows(
        """SELECT (SELECT COUNT(*) FROM transactions_raw) AS received,
                  (SELECT COUNT(*) FROM context_events WHERE source = 'request') AS asked,
                  (SELECT COUNT(DISTINCT txn_id) FROM context_events
                   WHERE source NOT IN ('request', 'timeout')
                     AND (user_context IS NOT NULL OR tapped_subcategory_id IS NOT NULL)) AS answered,
                  (SELECT COUNT(*) FROM (SELECT DISTINCT ON (txn_id) subcategory_id FROM label_events
                                         ORDER BY txn_id, event_id DESC) l
                   WHERE l.subcategory_id IS NOT NULL) AS classified"""
    )[0]
