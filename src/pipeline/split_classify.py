"""Classifying the parts of a split. Each part's words are its context, and they go through the same classifier as a
payment's context: the existing matching pass first, then the parent and subcategory passes for what's left. A part
the classifier can't place stays unclassified, rather than being guessed.

Each part is shaped like a transaction (its words as the user's note, the split's merchant and the part's amount),
so the classifier's own prompts and checks are used unchanged.
"""
import json
import logging

import splits
from splits import Line
from transaction_reads import get_parents, get_subcategories

log = logging.getLogger(__name__)


def _as_transaction(index: int, line: Line, merchant: str | None, sign: int) -> dict:
    return {
        "id": f"part-{index}",
        "amount": sign * line.pence / 100,
        "merchant_name": merchant,
        "counterparty_name": None,
        "description": "",
        "user_context": line.context,
        "monzo_category": None,
        "merchant_category": None,
        "is_load": False,
        "created_at": None,
    }


def classify_parts(client, lines: list[Line], merchant: str | None, total_pence: int) -> list[Line]:
    """The lines with their categories filled in wherever the classifier placed them. Lines that already have a
    category, or no words, are returned unchanged. `total_pence` is the payment's amount, signed, so a part of a
    payment out is shown as money out."""
    import llm_labelling as ll

    sign = -1 if total_pence < 0 else 1
    todo = [i for i, line in enumerate(lines) if line.subcategory_id is None and line.context.strip()]
    if not todo:
        return lines
    transactions = [_as_transaction(i, lines[i], merchant, sign) for i in todo]
    subcategories = ll._with_stats(get_subcategories())
    parents = get_parents()
    by_name = {(s["parent_name"], s["name"]): s for s in subcategories}
    parent_by_name = {p["name"]: p for p in parents}

    placed: dict[str, tuple[int | None, int | None]] = {}   # part id -> (parent id, subcategory id)
    matched = ll.match_existing(client, transactions, subcategories) or {}
    for tid, m in matched.items():
        s = by_name.get((m.get("category"), m.get("subcategory")))
        if s:
            placed[tid] = (s["parent_id"], s["id"])

    leftovers = [t for t in transactions if t["id"] not in placed]
    if leftovers:
        parent_names = ll.classify_parents(client, leftovers, parents) or {}
        groups: dict[str, list[dict]] = {}
        for t in leftovers:
            name = parent_names.get(t["id"])
            if name in parent_by_name:
                groups.setdefault(name, []).append(t)
        for parent_name, group in groups.items():
            subs_here = [s for s in subcategories if s["parent_name"] == parent_name]
            sub_names = ll.classify_subcategories(client, group, parent_name, subs_here,
                                                  [p["name"] for p in parents]) or {}
            for t in group:
                s = by_name.get((parent_name, sub_names.get(t["id"])))
                if s:
                    placed[t["id"]] = (s["parent_id"], s["id"])

    out = list(lines)
    for i in todo:
        if f"part-{i}" in placed:
            parent_id, sub_id = placed[f"part-{i}"]
            out[i] = Line(parent_id, sub_id, lines[i].pence, lines[i].context)
    log.info(f"Split parts classified: {sum(1 for i in todo if f'part-{i}' in placed)} of {len(todo)}")
    return out


def sort_saved_split(con, transaction_id: str, parts: list[Line], source: str, client,
                     saved_event_id: int) -> list[Line] | None:
    """Sort a saved split's parts into categories. Used by the Telegram bot and the dashboard alike, so a split is
    sorted the same way wherever it was entered.

    The categories are filled in on the row the save created, so one split is one row in split_events. The
    user's own changes still add rows; only this machine step updates in place. `source` is accepted for the
    callers' benefit; the row keeps the source it was saved with.

    `saved_event_id` is the event id of the split that was saved. If the payment has been split again since (a
    newer save), this writes nothing and returns None: the newer split is the one the user wants, and the
    sort's result for the old parts would overwrite it. Otherwise returns the parts as placed; any the
    classifier can't place stay unclassified."""
    row = con.execute("SELECT payload->'data'->'merchant'->>'name', (payload->'data'->>'amount')::BIGINT "
                      "FROM transactions_raw WHERE id = %s", [transaction_id]).fetchone()
    if not row or row[1] is None:
        raise ValueError(f"No transaction {transaction_id}")
    merchant, amount = row
    placed = classify_parts(client, parts, merchant, int(amount))
    with con.transaction():
        con.execute("SELECT 1 FROM transactions_raw WHERE id = %s FOR UPDATE", [transaction_id]).fetchall()
        if splits.latest_event_id(con, transaction_id) != saved_event_id:
            log.info(f"Split of {transaction_id} changed while its parts were sorted; the sort is not saved")
            return None
        splits.validate(con, transaction_id, placed)
        con.execute("UPDATE split_events SET lines = %s WHERE event_id = %s",
                    [json.dumps([line.as_json() for line in placed]), saved_event_id])
    return placed
