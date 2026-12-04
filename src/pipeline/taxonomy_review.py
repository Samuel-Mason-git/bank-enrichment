"""Monthly taxonomy-gap review.

The classifier sees transactions one batch at a time, so it can create a
subcategory when a *single* transaction fits nothing -- but it can never notice
that a *pattern* across many transactions deserves its own label. Eight
breakfasts filed under "Lunches Out" over three months are obvious in aggregate
and invisible per-batch.

This runs once a month over whole subcategories rather than batches, asks for
coherent clusters, and enforces hard numeric guardrails on whatever comes back.
It only ever proposes: nothing is created or moved until the user approves the
Telegram card.

Beyond the size guardrails, a proposal must also keep the figures honest. Money
in can't be filed as spend, money out can't be filed as income, and money going
back is filed under Refunds, not a category of its own. Each card says what
else approving would change: the role change in the figures, and the rules that
file payments under the subcategory being left. Structural problems that no
single review can see (an income category holding money out, say) are logged.
"""
import json
import llm_json
import app_config
import logging
import re
import time
from datetime import date

import anthropic

import llm_calls
from database_functions import get_con, init_db, insert_with_next_id, now
from rule_suggestions import _text_matches


CLAUDE_SECRET = app_config.anthropic_key()
MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 2048
MAX_TOOL_ROUNDS = 6   # how many times the reviewer may ask for a tool before it must answer

# ── Guardrails ────────────────────────────────────────────────────────────────
# Deliberately strict. A proposal costs the user a decision and, if approved,
# permanently reshapes the taxonomy -- so the bar is "obviously its own thing",
# not "arguably separable". These are enforced in code AFTER the model answers,
# because soft prompt wording alone has already proven insufficient elsewhere
# in this pipeline (the merchant-tag override).
MIN_SUBCATEGORY_SIZE = 8      # below this there isn't enough to judge
MIN_CLUSTER_SIZE = 6          # a cluster smaller than this is a one-off
MIN_CLUSTER_SHARE = 0.25      # must be a real slice of its parent
MAX_CLUSTER_SHARE = 0.90      # taking nearly all of it is a rename, not a split
MAX_PROPOSALS_PER_RUN = 2     # at most two decisions to make per month

# Money going back is a refund, and belongs under Refunds (excluded). A category for it (under Income, say) would
# count money back as income, or hide what a payment really cost.
REFUND_SHAPED = re.compile(r"refund|reimburs|repay|money back|pay ?back", re.IGNORECASE)
# The rule conditions this review can check against a payment's own text. Anything else is listed for a person.
TEXT_FIELDS = {"merchant_name", "counterparty_name", "description"}
TEXT_MATCHES = {"exact", "contains", "regex"}

log = logging.getLogger(__name__)


# ── Pure logic (unit tested without a database or an API) ─────────────────────

def run_key(today: date | None = None) -> str:
    """One review per calendar month."""
    return (today or date.today()).strftime("%Y-%m")


def filter_proposals(
    proposals: list[dict],
    source_size: int,
    valid_ids: set[str],
    taxonomy: dict[str, list[str]],
    source_parent: str = "",
    source_sub: str = "",
    blocked_names: set[str] | None = None,
    roles: dict | None = None,
    money_in: bool = False,
    blocked_moves: set | None = None,
) -> list[dict]:
    """Apply the guardrails to whatever the model proposed.

    Two actions are allowed and each has the opposite existence requirement: a
    "create" must name something that does NOT exist, a "move" must name
    something that DOES. Both are re-checked here rather than trusted to the
    prompt, so a model that ignores the instruction cannot invent a duplicate
    category or move transactions into a subcategory that isn't there.

    Evidence ids are intersected with `valid_ids` rather than trusted: the model
    is echoing ids back from a prompt, and an id that isn't actually in this
    subcategory would move a transaction the user never reviewed."""
    existing = {s.lower(): (p, s) for p, subs in taxonomy.items() for s in subs}
    parents = {p.lower() for p in taxonomy}
    kept = []
    for p in proposals:
        action = (p.get("action") or "create").strip().lower()
        name = (p.get("target_sub") or p.get("proposed_sub") or "").strip()
        rationale = (p.get("rationale") or "").strip()
        ids = [i for i in dict.fromkeys(p.get("evidence_ids") or []) if i in valid_ids]
        if not name or not rationale or action not in ("create", "move"):
            continue

        if action == "create":
            if name.lower() in existing or name.lower() in parents:
                log.info(f"Rejected create '{name}': that category already exists")
                continue
            # Names already put to the user in an earlier month, whatever they
            # answered. Re-asking a question they already declined is nagging.
            if name.lower() in (blocked_names or set()):
                log.info(f"Rejected create '{name}': already proposed in an earlier run")
                continue
            target_parent = (p.get("target_parent") or source_parent).strip() or source_parent
        else:
            if name.lower() not in existing:
                log.info(f"Rejected move to '{name}': no such subcategory")
                continue
            target_parent, name = existing[name.lower()]
            if (target_parent, name) == (source_parent, source_sub):
                log.info(f"Rejected move to '{name}': that is where they already are")
                continue

        if REFUND_SHAPED.search(name) or REFUND_SHAPED.search(rationale):
            log.info(f"Rejected '{name}': money going back is a refund; file it under Refunds")
            continue
        if blocked_moves and (source_parent, source_sub, target_parent, name) in blocked_moves:
            log.info(f"Rejected '{name}': a past decision already settled this move, or reverses it")
            continue
        if roles is not None:
            role = target_role(roles, target_parent, name if action == "move" else None)
            if money_in and role == "spend":
                log.info(f"Rejected '{name}': money in would be filed as spend")
                continue
            if not money_in and role == "income":
                log.info(f"Rejected '{name}': money out would be filed as income")
                continue

        if len(ids) < MIN_CLUSTER_SIZE:
            log.info(f"Rejected proposal '{name}': {len(ids)} transactions < {MIN_CLUSTER_SIZE}")
            continue
        share = len(ids) / source_size if source_size else 0
        if share < MIN_CLUSTER_SHARE:
            log.info(f"Rejected proposal '{name}': {share:.0%} of parent < {MIN_CLUSTER_SHARE:.0%}")
            continue
        if share > MAX_CLUSTER_SHARE:
            log.info(f"Rejected proposal '{name}': {share:.0%} of parent is a rename, not a split")
            continue

        kept.append({**p, "action": action, "target_sub": name,
                     "target_parent": target_parent, "rationale": rationale,
                     "evidence_ids": ids, "evidence_count": len(ids)})
    # Biggest, most clear-cut clusters first, so the cap keeps the best ones.
    kept.sort(key=lambda p: p["evidence_count"], reverse=True)
    return kept[:MAX_PROPOSALS_PER_RUN]


def blocked_moves_from(decisions: list[dict]) -> set[tuple[str, str, str, str]]:
    """The moves a new proposal may not make, given past decisions. A denied move is never offered again. An applied
    move is settled, so neither repeating it nor reversing it is offered. Each decision is a dict with status,
    source_parent, source_sub, target_parent and target_sub."""
    blocked = set()
    for d in decisions:
        move = (d["source_parent"], d["source_sub"], d["target_parent"], d["target_sub"])
        if d["status"] == "denied":
            blocked.add(move)
        elif d["status"] == "applied":
            blocked.add(move)
            blocked.add((move[2], move[3], move[0], move[1]))
    return blocked


def target_role(roles: dict, parent: str, sub: str | None) -> str:
    """The role a subcategory has in the figures, or (with sub None) what a new one under this parent would have."""
    return roles.get((parent, sub)) or roles.get((parent, None)) or "spend"


def group_is_money_in(rows: list[dict]) -> bool:
    """Whether most of a group is money coming in. A group is judged by its direction, since money in and money
    out belong to different roles."""
    money_in = sum(1 for r in rows if float(r["amount"]) > 0)
    return money_in * 2 > len(rows)


AMOUNT_MATCHES = {"amount_range", "amount_exact", "amount_positive", "amount_negative"}


def _amount_matches(amount: float, match_type: str, match_value: str | None) -> bool:
    """The same amount tests the server's rules apply (check_rules._matches), on a row's amount in pounds."""
    pence = round(float(amount) * 100)
    try:
        if match_type == "amount_range":
            low, high = (match_value or "").split("-")
            return round(float(low) * 100) <= abs(pence) <= round(float(high) * 100)
        if match_type == "amount_exact":
            return abs(pence) == round(float(match_value) * 100)
    except ValueError:
        return False
    if match_type == "amount_negative":
        return pence < 0
    if match_type == "amount_positive":
        return pence > 0
    return False


def _checkable(field: str, match_type: str) -> bool:
    return (field == "amount" and match_type in AMOUNT_MATCHES) or (field in TEXT_FIELDS and match_type in TEXT_MATCHES)


def _condition_holds(row: dict, field: str, match_type: str, match_value: str | None) -> bool:
    """Whether one checkable rule condition holds for a row."""
    if field == "amount":
        return _amount_matches(row.get("amount") or 0, match_type, match_value)
    return _text_matches(row.get(field) or "", match_type, match_value or "")


def rule_coverage(rules: list[dict], rows: list[dict], evidence_ids: set[str]) -> dict[str, list[dict]]:
    """What happens to each rule that files payments under the subcategory being left, if the group moves.

    repoint: it catches only payments in the group, so it moves with them.
    split: it catches payments both inside and outside the group, so it's left alone for a person to decide.
    unverifiable: a condition this review can't evaluate (a field it has no value for, or a match type it doesn't
    know). Text and amount conditions are both checked, and a rule with two of them must satisfy both.
    A rule that catches nothing in the group doesn't change, and isn't listed."""
    out: dict[str, list[dict]] = {"repoint": [], "split": [], "unverifiable": []}
    for rule in rules:
        conditions = [(rule["match_field"], rule["match_type"], rule["match_value"])]
        if rule.get("match_field_2") and rule.get("match_type_2"):
            conditions.append((rule["match_field_2"], rule["match_type_2"], rule.get("match_value_2")))
        if not all(_checkable(f, t) for f, t, _ in conditions):
            out["unverifiable"].append(rule)
            continue
        caught = {r["id"] for r in rows
                  if all(_condition_holds(r, f, t, v) for f, t, v in conditions)}
        if not caught & evidence_ids:
            continue
        out["repoint" if caught <= evidence_ids else "split"].append(rule)
    return out


def role_change_note(source_role: str, dest_role: str, pounds: float) -> str:
    if source_role == dest_role:
        return ""
    return f"In your figures this moves £{pounds:,.2f} from {source_role} to {dest_role}."


def annotate(proposal: dict, rows: list[dict], roles: dict, rules: list[dict]) -> dict:
    """The proposal, with its rationale saying what approving changes beyond the transactions listed: the role
    change in the figures, and the rules that would be moved with them or need a person to look."""
    evidence = set(proposal["evidence_ids"])
    coverage = rule_coverage(rules, rows, evidence)
    dest_sub = proposal["target_sub"] if proposal["action"] == "move" else None
    pounds = sum(abs(float(r["amount"])) for r in rows if r["id"] in evidence)
    notes = []
    note = role_change_note(target_role(roles, proposal["parent_name"], proposal["source_sub"]),
                            target_role(roles, proposal["target_parent"], dest_sub), pounds)
    if note:
        notes.append(note)
    if coverage["repoint"]:
        notes.append(f"Also moves the rule(s) {_names(coverage['repoint'])} to it.")
    if coverage["split"]:
        notes.append(f"Rule(s) {_names(coverage['split'])} catch payments both inside and outside this group, "
                     "so they stay where they are: check them on the Rules page.")
    if coverage["unverifiable"]:
        notes.append(f"Rule(s) {_names(coverage['unverifiable'])} can't be checked here: "
                     "check them on the Rules page.")
    return {**proposal, "rationale": " ".join([proposal["rationale"], *notes])}


def _names(rules: list[dict]) -> str:
    return ", ".join(f"'{r['name']}'" for r in rules)


def _identity(row: dict) -> tuple[str, str] | None:
    """What makes two transactions indistinguishable to the user: the same payee
    and the same thing written about it. None when either is missing, so sparse
    rows never match each other on emptiness alone."""
    merchant = (row.get("merchant") or "").strip().casefold()
    context = (row.get("context") or "").strip().casefold()
    return (merchant, context) if (merchant and context) else None


def expand_evidence(evidence_ids: list[str], rows: list[dict]) -> list[str]:
    """Pull in every transaction indistinguishable from one already in the
    evidence.

    The model writes out ids by hand and does not do it consistently. Seven
    identical "Train tickets for work" at Trip.com produced six inside the
    proposed group and one outside, so applying it left two identical
    transactions in different subcategories -- a difference no user can be
    shown a reason for, because there isn't one.

    Expanding here rather than at apply time is deliberate: the card has to
    state the true count, or "approving moves only the transactions listed on
    that card" stops being true."""
    by_id = {r["id"]: r for r in rows}
    keys = {k for i in evidence_ids if (k := _identity(by_id.get(i) or {})) is not None}
    expanded = dict.fromkeys(evidence_ids)
    if keys:
        for r in rows:
            if _identity(r) in keys:
                expanded[r["id"]] = None
    return list(expanded)


def build_prompt(parent: str, subcategory: str, rows: list[dict],
                 taxonomy: dict[str, list[str]] | None = None) -> str:
    lines = "\n".join(
        f'  {r["id"]} | £{abs(float(r["amount"])):.2f} | {r.get("merchant") or "—"} | {r.get("context") or "—"}'
        for r in rows
    )
    # Without the rest of the taxonomy the reviewer is blind in the same way the
    # per-batch classifier is: it cannot see that a mislabelled group already has
    # a home, so "create a new subcategory" becomes its only available answer,
    # and it can propose a name that already exists elsewhere.
    taxonomy_block = ""
    if taxonomy:
        listed = "\n".join(
            f"  {p}: {', '.join(sorted(subs))}" for p, subs in sorted(taxonomy.items())
        )
        taxonomy_block = f"""
Your existing categories and subcategories:
{listed}
"""
    return f"""Below is EVERY transaction currently filed under the subcategory "{subcategory}" (inside the parent category "{parent}").
{taxonomy_block}

Your job is to find transactions that the name "{subcategory}" actively MISDESCRIBES, and that form a group large and coherent enough to deserve a subcategory of their own.

The test is not "are these different from each other". Almost any group of transactions can be subdivided somehow, and doing so is harmful — it creates a taxonomy too fine-grained to maintain. The test is whether calling these transactions "{subcategory}" is simply WRONG.

Be extremely conservative. Returning an empty list is the correct and expected answer most of the time.

Do NOT propose a group that differs only by:
- where it was bought (a supermarket lunch and a restaurant lunch are both lunch)
- format, brand, or price point (a £3 meal deal and a £10 sit-down meal are both the same meal)
- the specific product, when the occasion is the same ("Bread" and "Milk" are both a grocery shop)
- being cheaper, quicker, or more convenient versions of the same thing

DO propose when the transactions are a genuinely different KIND of thing from what the subcategory name claims — a different occasion, or a different PURPOSE for the spending:
- a breakfast is not a lunch — different meal, so "Breakfast wrap" does not belong in "Lunches Out"
- regular travel to work is a fixed, recurring commitment, not the same kind of spending as occasional discretionary travel — different purpose
- a gift bought for someone else is not shopping for yourself

Note carefully how these differ from the exclusions above. The exclusions are all the SAME purpose bought a different way. These are the same sort of item bought for a DIFFERENT reason. Purpose is what matters, never venue, format or price.

When you do find such a group, there are two possible answers, and you must pick the right one:

1. "move" — the group belongs in a subcategory that ALREADY EXISTS in the list above. Prefer this whenever something in that list genuinely fits, since a near-duplicate of an existing category is the worst possible outcome.
2. "create" — nothing in the list above fits. This is a perfectly good answer and you should use it without hesitation when it is true. Check the list first, but do not force a bad "move" onto a group that has no real home yet.

Further rules:
- A group must contain at least {MIN_CLUSTER_SIZE} of the transactions listed.
- Do NOT propose a group that covers nearly all of these transactions — that is a rename, not a split, and is not wanted.
- A new subcategory name must be short, specific, and consistent in style with the existing ones.
- Never "create" a name that already appears in the list above, and never "move" to a subcategory that is not in it.
- Every id you list in evidence_ids must be copied exactly from the list below.

Respond ONLY with a raw JSON array, no markdown and no commentary. Each object must have:
  "action": either "move" or "create"
  "target_sub": the existing subcategory to move into, or the new one to create
  "target_parent": the parent category it sits under (for "move", the parent it already has above)
  "rationale": one short sentence the user will read on a phone
  "evidence_ids": the exact transaction ids belonging to that group
An empty array [] means nothing here is mislabelled.

Transactions ({len(rows)} total) — id | amount | merchant | context:
{lines}"""


# ── Database reads ────────────────────────────────────────────────────────────

def reviewable_subcategories() -> list[dict]:
    """Subcategories with enough transactions to judge, biggest first."""
    rows = get_con().execute(
        """SELECT llm_category, llm_subcategory, COUNT(*) AS n
           FROM transactions
           WHERE llm_category IS NOT NULL AND llm_subcategory IS NOT NULL
           GROUP BY 1, 2 HAVING COUNT(*) >= %s
           ORDER BY n DESC""",
        [MIN_SUBCATEGORY_SIZE],
    ).fetchall()
    return [{"parent": r[0], "subcategory": r[1], "size": r[2]} for r in rows]


def transactions_in(parent: str, subcategory: str) -> list[dict]:
    rows = get_con().execute(
        """SELECT id, amount, merchant_name, counterparty_name, user_context, description
           FROM transactions
           WHERE llm_category = %s AND llm_subcategory = %s
           ORDER BY created_at""",
        [parent, subcategory],
    ).fetchall()
    return [{"id": r[0], "amount": r[1], "merchant": r[2] or r[3], "context": r[4],
             "merchant_name": r[2], "counterparty_name": r[3], "description": r[5]} for r in rows]


def full_taxonomy() -> dict[str, list[str]]:
    """{parent: [subcategory, ...]} -- shown to the reviewer so it can prefer
    moving into a category that already exists over inventing a near-duplicate."""
    rows = get_con().execute(
        """SELECT p.name, s.name FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL
           ORDER BY p.name, s.name"""
    ).fetchall()
    taxonomy: dict[str, list[str]] = {}
    for parent, sub in rows:
        taxonomy.setdefault(parent, []).append(sub)
    return taxonomy


def full_roles(con=None) -> dict[tuple[str, str | None], str]:
    """Each live category's role in the figures: {(parent, subcategory): role}, and {(parent, None): role} for the
    parent itself. Same precedence as transaction_roles: the subcategory's own, else its parent's, else the
    built-in default, else spend. `con` lets a read-only connection be used (the monthly checks do)."""
    con = con or get_con()
    roles: dict[tuple[str, str | None], str] = {}
    for parent, role in con.execute(
        """SELECT p.name, COALESCE(pr.role, default_role_for_parent(p.name), 'spend')
           FROM parent_categories p
           LEFT JOIN category_roles pr ON pr.parent_id = p.id AND pr.subcategory_id IS NULL
           WHERE p.archived_at IS NULL"""
    ).fetchall():
        roles[(parent, None)] = role
    for parent, sub, role in con.execute(
        """SELECT p.name, s.name, COALESCE(sr.role, pr.role, default_role_for_parent(p.name), 'spend')
           FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           LEFT JOIN category_roles sr ON sr.subcategory_id = s.id
           LEFT JOIN category_roles pr ON pr.parent_id = p.id AND pr.subcategory_id IS NULL
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL"""
    ).fetchall():
        roles[(parent, sub)] = role
    return roles


def rules_on(parent: str, subcategory: str, con=None) -> list[dict]:
    """The enabled rules that file payments under this subcategory. They keep doing so after a change unless
    they're moved with it."""
    rows = (con or get_con()).execute(
        """SELECT r.id, r.name, r.match_field, r.match_type, r.match_value, r.match_field_2
           FROM rules r
           JOIN subcategories s ON s.id = r.subcategory_id
           JOIN parent_categories p ON p.id = s.parent_id
           WHERE p.name = %s AND s.name = %s AND r.enabled
           ORDER BY r.id""",
        [parent, subcategory],
    ).fetchall()
    keys = ("id", "name", "match_field", "match_type", "match_value", "match_field_2")
    return [dict(zip(keys, r)) for r in rows]


def structural_findings(roles: dict | None = None, con=None) -> list[str]:
    """Problems in the taxonomy's shape that a single review can't see: a category's role against what actually
    passes through it, and rules pointing at archived categories. Reports only; nothing is changed."""
    con = con or get_con()
    roles = roles if roles is not None else full_roles(con)
    findings = []
    counts = con.execute(
        """SELECT llm_category, llm_subcategory, COUNT(*), COUNT(*) FILTER (WHERE amount > 0)
           FROM transactions
           WHERE llm_category IS NOT NULL AND llm_subcategory IS NOT NULL
           GROUP BY 1, 2 ORDER BY 1, 2"""
    ).fetchall()
    for parent, sub, n, n_in in counts:
        role = target_role(roles, parent, sub)
        if role == "income" and n - n_in > 0:
            findings.append(f"{parent} › {sub} is income, but {n - n_in} payment(s) out are filed there.")
        if role == "income" and REFUND_SHAPED.search(sub):
            findings.append(f"{parent} › {sub} is income, but its name says money back, so it counts refunds as "
                            "income. Move them to Refunds, or make it excluded.")
        if role == "spend" and n >= MIN_SUBCATEGORY_SIZE and n_in * 2 > n:
            findings.append(f"{parent} › {sub} is spend, but most of its {n} payments are money in: they may be "
                            "refunds or transfers.")
    for (name,) in con.execute(
        """SELECT r.name FROM rules r
           LEFT JOIN subcategories s ON s.id = r.subcategory_id
           LEFT JOIN parent_categories p ON p.id = s.parent_id
           WHERE r.subcategory_id IS NOT NULL AND r.enabled
             AND (s.archived_at IS NOT NULL OR p.archived_at IS NOT NULL)
           ORDER BY r.id"""
    ).fetchall():
        findings.append(f"Rule '{name}' points at an archived category, so it's ignored.")
    return findings


def decision_rows(subcategory: str | None = None, con=None) -> list[dict]:
    """Past decisions on the taxonomy review's proposals (applied or denied), optionally only those touching one
    subcategory. Newest first."""
    sql = """SELECT status, parent_name, source_sub, COALESCE(target_parent, parent_name), proposed_sub,
                    proposed_at, rationale
             FROM taxonomy_proposals WHERE status IN ('applied', 'denied')"""
    params: list = []
    if subcategory is not None:
        sql += " AND (source_sub = %s OR proposed_sub = %s)"
        params = [subcategory, subcategory]
    rows = (con or get_con()).execute(sql + " ORDER BY proposed_at DESC", params).fetchall()
    keys = ("status", "source_parent", "source_sub", "target_parent", "target_sub", "proposed_at", "rationale")
    return [dict(zip(keys, r)) for r in rows]


TOOLS = [
    {"name": "rule_impact",
     "description": "The rules that file payments under the subcategory under review, and what would happen to each "
                    "if the given transactions moved out: repoint (it catches only them, so it would move with them), "
                    "split (it also catches payments that would stay), or unverifiable (a condition not checkable here).",
     "input_schema": {"type": "object", "properties": {
         "evidence_ids": {"type": "array", "items": {"type": "string"},
                          "description": "The transaction ids you would move."}},
         "required": ["evidence_ids"]}},
    {"name": "decision_history",
     "description": "Past decisions on this subcategory: proposals approved (and applied) or denied. Read these "
                    "before proposing anything, so you don't reverse or repeat one.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "role_impact",
     "description": "What moving the given transactions to a target category does to the figures: the role each "
                    "side has, and the pounds that would change category.",
     "input_schema": {"type": "object", "properties": {
         "evidence_ids": {"type": "array", "items": {"type": "string"}},
         "target_parent": {"type": "string"},
         "target_sub": {"type": "string", "description": "Omit for a new category."}},
         "required": ["evidence_ids", "target_parent"]}},
]

TOOL_NOTE = """

You have three tools that read the rules, past decisions and the figures. Use them before you answer: call
rule_impact with the transactions you'd propose to move, decision_history for this subcategory, and role_impact for
any move or new category. Don't propose anything that repeats or reverses a past decision. Then answer with the JSON array."""


def run_tool(name: str, args: dict, ctx: dict) -> dict:
    """Answer one tool call from the reviewer. Read-only; a bad call returns an error for the reviewer to read,
    rather than failing the review."""
    rows = ctx["rows"]
    evidence = set(args.get("evidence_ids") or [])
    try:
        if name == "rule_impact":
            coverage = rule_coverage(rules_on(ctx["parent"], ctx["subcategory"], ctx.get("con")), rows, evidence)
            return {k: [{"name": r["name"], "match": f"{r['match_field']} {r['match_type']} {r['match_value']}"}
                        for r in v] for k, v in coverage.items()}
        if name == "decision_history":
            return {"decisions": [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in d.items()}
                                  for d in decision_rows(ctx["subcategory"], ctx.get("con"))]}
        if name == "role_impact":
            target = args["target_parent"]
            dest_sub = args.get("target_sub") or None
            roles = ctx["roles"]
            pounds = sum(abs(float(r["amount"])) for r in rows if r["id"] in evidence)
            return {"from_role": target_role(roles, ctx["parent"], ctx["subcategory"]),
                    "to_role": target_role(roles, target, dest_sub),
                    "pounds_moved": round(pounds, 2)}
        return {"error": f"no tool called {name!r}"}
    except (KeyError, TypeError, ValueError) as e:
        return {"error": f"could not answer: {e}"}


def already_reviewed(key: str) -> bool:
    return get_con().execute(
        "SELECT COUNT(*) FROM taxonomy_proposals WHERE run_key = %s", [key]
    ).fetchone()[0] > 0


def previously_proposed_names() -> set[str]:
    """A name the user already denied must not come back next month -- that is
    nagging, and it is the fastest way to make them ignore the cards entirely."""
    return {
        r[0].lower()
        for r in get_con().execute("SELECT proposed_sub FROM taxonomy_proposals").fetchall()
    }


# ── LLM ───────────────────────────────────────────────────────────────────────

def _extract_json(raw: str) -> list:
    try:
        return llm_json.first_json(raw, "[")
    except ValueError as e:
        raise ValueError(f"Could not extract JSON array: {e}\nRaw: {raw[:200]}")


def review_subcategory(client, parent: str, subcategory: str, rows: list[dict],
                       taxonomy: dict[str, list[str]],
                       blocked_names: set[str] | None = None,
                       roles: dict | None = None,
                       blocked_moves: set | None = None) -> list[dict]:
    prompt = build_prompt(parent, subcategory, rows, taxonomy)
    log.debug(f"Taxonomy review prompt for {parent}/{subcategory}:\n{prompt}")
    ctx = {"parent": parent, "subcategory": subcategory, "rows": rows, "roles": roles or {}}
    try:
        messages = [{"role": "user", "content": prompt + TOOL_NOTE}]
        for _ in range(MAX_TOOL_ROUNDS):
            response = llm_calls.create(
                client, job="taxonomy_review", prompt_fn=build_prompt, txn_ids=[r["id"] for r in rows],
                model=MODEL, max_tokens=MAX_TOKENS, tools=TOOLS, messages=messages,
            )
            if getattr(response, "stop_reason", None) != "tool_use":
                break
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": block.id,
                 "content": json.dumps(run_tool(block.name, block.input, ctx), default=str)}
                for block in response.content if getattr(block, "type", None) == "tool_use"
            ]})
        else:
            raise ValueError(f"the reviewer asked for tools {MAX_TOOL_ROUNDS} times and never answered")
        raw = llm_calls.response_text(response)
        log.debug(f"Taxonomy review response for {subcategory}:\n{raw}")
        try:
            proposals = _extract_json(raw)
        except ValueError:
            llm_calls.parsed(False)
            raise
        llm_calls.parsed(True, len(proposals))
    except Exception as e:
        log.error(f"Taxonomy review failed for {parent}/{subcategory}: {e}")
        return []
    # Before the guardrails, so size and share are judged on the set that would
    # actually move rather than the subset the model happened to write down.
    for p in proposals:
        if isinstance(p, dict) and p.get("evidence_ids"):
            p["evidence_ids"] = expand_evidence(p["evidence_ids"], rows)
    filtered = filter_proposals(
        proposals, source_size=len(rows), valid_ids={r["id"] for r in rows},
        taxonomy=taxonomy, source_parent=parent, source_sub=subcategory,
        blocked_names=blocked_names, roles=roles, money_in=group_is_money_in(rows),
        blocked_moves=blocked_moves,
    )
    for p in filtered:
        p["parent_name"] = parent
        p["source_sub"] = subcategory
    return filtered


# ── Persistence ───────────────────────────────────────────────────────────────

def store_proposals(proposals: list[dict], key: str) -> list[dict]:
    """Write this month's proposals, whole -- the server sends the card for any
    pending proposal it hasn't sent yet. Anything still undecided from an
    earlier month is superseded by these, so it expires."""
    con = get_con()
    con.execute("UPDATE taxonomy_proposals SET status = 'expired' WHERE status = 'pending'")
    stored = []
    for p in proposals:
        proposal_id = insert_with_next_id(
            con,
            """INSERT INTO taxonomy_proposals
               (id, parent_name, source_sub, action, target_parent, proposed_sub,
                rationale, evidence_ids, examples, status, proposed_at, run_key)
               VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM taxonomy_proposals), %s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)
               RETURNING id""",
            [p["parent_name"], p["source_sub"], p["action"], p["target_parent"],
             p["target_sub"], p["rationale"], json.dumps(p["evidence_ids"]),
             json.dumps(p.get("examples", [])), now(), key],
            "taxonomy_proposals",
        )
        stored.append({**p, "id": proposal_id})
    return stored


def _record_empty_run(key: str) -> None:
    """A month where nothing met the bar still has to be recorded, or the review
    re-runs on every pipeline pass for the rest of the month. Stored as an
    already-expired sentinel row so it never reaches Telegram."""
    con = get_con()
    insert_with_next_id(
        con,
        """INSERT INTO taxonomy_proposals
           (id, parent_name, source_sub, action, target_parent, proposed_sub,
            rationale, evidence_ids, status, proposed_at, run_key)
           VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM taxonomy_proposals), '—', '—', 'create', '—', %s,
                   'No clusters met the guardrails.', '[]', 'expired', %s, %s) RETURNING id""",
        [f"(no proposals {key})", now(), key], "taxonomy_proposals",
    )


def apply_approved(proposal: dict) -> int:
    """Create the subcategory and move exactly the transactions whose ids were
    shown on the card. Returns how many are now under it.

    Re-checks each transaction is still where it was: the user may have
    recategorised some by hand in the dashboard between the card being sent and
    approved, and an approval should never override a later manual decision."""
    from payment_store import update_classification
    from subcategory_profiles import upsert_parent, upsert_subcategory

    con = get_con()
    ids = proposal["evidence_ids"]
    if not ids:
        return 0
    # A "move" targets a category that already exists, so target_parent may
    # differ from the source parent -- the label has to name both, or the
    # transaction ends up with a subcategory that doesn't belong to its parent
    # and disappears from every category-based view.
    target_parent = proposal.get("target_parent") or proposal["parent_name"]
    target_sub = proposal["proposed_sub"]
    if proposal.get("action", "create") == "create":
        upsert_subcategory(target_sub, upsert_parent(target_parent))

    placeholders = ", ".join("%s" for _ in ids)
    still_there = [r[0] for r in con.execute(
        f"""SELECT id FROM transactions
            WHERE id IN ({placeholders}) AND llm_category = %s AND llm_subcategory = %s""",
        [*ids, proposal["parent_name"], proposal["source_sub"]],
    ).fetchall()]
    # Rules that catch only this group move with it. Worked out before the moves, while the source still holds them.
    repoint = rule_coverage(rules_on(proposal["parent_name"], proposal["source_sub"]),
                            transactions_in(proposal["parent_name"], proposal["source_sub"]),
                            set(still_there))["repoint"]
    for txn_id in still_there:
        update_classification(txn_id, target_parent, target_sub, None, "taxonomy-proposal")
    if repoint:
        target_id = con.execute(
            """SELECT s.id FROM subcategories s JOIN parent_categories p ON p.id = s.parent_id
               WHERE p.name = %s AND s.name = %s AND s.archived_at IS NULL""",
            [target_parent, target_sub],
        ).fetchone()[0]
        con.execute("UPDATE rules SET subcategory_id = %s WHERE id = ANY(%s)",
                    [target_id, [r["id"] for r in repoint]])
    count = con.execute(
        "SELECT COUNT(*) FROM transactions WHERE llm_category = %s AND llm_subcategory = %s",
        [target_parent, target_sub],
    ).fetchone()[0]
    log.info(f"Applied '{target_sub}' — {count} transaction(s) now under it")
    return count


def collect_decisions() -> int:
    """Apply what was approved on Telegram since the last run (the server
    records the decision on the proposal itself). Returns how many were applied.
    A denial needs nothing doing: it's already recorded, and it keeps that name
    from being proposed again."""
    con = get_con()
    applied = 0
    for row in con.execute(
        """SELECT id, parent_name, source_sub, action, target_parent, proposed_sub, evidence_ids
           FROM taxonomy_proposals WHERE status = 'approved' ORDER BY id"""
    ).fetchall():
        proposal = dict(zip(
            ("id", "parent_name", "source_sub", "action", "target_parent", "proposed_sub", "evidence_ids"), row))
        try:
            apply_approved(proposal)
            con.execute("UPDATE taxonomy_proposals SET status = 'applied', applied_at = %s WHERE id = %s",
                        [now(), proposal["id"]])
            applied += 1
        except Exception as e:
            log.error(f"Failed to apply taxonomy decision {proposal['id']}: {e}", exc_info=True)
    return applied


def run(today: date | None = None) -> list[dict]:
    """Review once per calendar month. Returns the proposals sent, if any."""
    key = run_key(today)
    init_db()
    if already_reviewed(key):
        log.info(f"Taxonomy review already run for {key} — skipping")
        return []
    if not CLAUDE_SECRET:
        log.error("ANTHROPIC_API_KEY not set — skipping taxonomy review")
        return []
    run_start = time.time()
    log.info(f"--- Taxonomy review started ({key}) ---")
    client = anthropic.Anthropic(api_key=CLAUDE_SECRET)
    taxonomy = full_taxonomy()
    roles = full_roles()
    blocked_moves = blocked_moves_from(decision_rows())
    # Names already proposed (approved OR denied) are off the table, so a
    # rejected idea never comes back a month later. Folded into the taxonomy so
    # a "create" collides with them exactly as it would an existing category.
    denied = previously_proposed_names()
    found: list[dict] = []

    candidates = reviewable_subcategories()
    # One API call per subcategory, so say how many are coming -- otherwise the
    # only sign of this stage in the log is a burst of bare httpx lines from the
    # SDK, which looks like a runaway loop rather than a bounded monthly job.
    log.info(
        f"Reviewing {len(candidates)} subcategories with at least "
        f"{MIN_SUBCATEGORY_SIZE} transactions (one request each)"
    )
    for i, sub in enumerate(candidates, 1):
        rows = transactions_in(sub["parent"], sub["subcategory"])
        if len(rows) < MIN_SUBCATEGORY_SIZE:
            continue
        t0 = time.time()
        proposals = review_subcategory(client, sub["parent"], sub["subcategory"],
                                       rows, taxonomy, blocked_names=denied, roles=roles,
                                       blocked_moves=blocked_moves)
        rules = rules_on(sub["parent"], sub["subcategory"])
        proposals = [annotate(p, rows, roles, rules) for p in proposals]
        log.info(
            f"  [{i}/{len(candidates)}] {sub['subcategory']} ({len(rows)} transactions, "
            f"{time.time() - t0:.1f}s) — "
            + (", ".join(f"{p['action']} '{p['target_sub']}' ({p['evidence_count']})"
                         for p in proposals) if proposals else "nothing to propose")
        )
        for p in proposals:
            p["examples"] = [
                r["context"] for r in rows
                if r["id"] in p["evidence_ids"] and r["context"]
            ][:4]
            found.append(p)
            denied.add(p["target_sub"].lower())

    for finding in structural_findings(roles):
        log.warning(f"Taxonomy: {finding}")

    if not found:
        log.info(
            f"--- Taxonomy review complete in {time.time() - run_start:.1f}s "
            f"— nothing clear enough to propose, next review in {key[:4]}-"
            f"{int(key[5:]) % 12 + 1:02d} ---"
        )
        _record_empty_run(key)
        return []

    found.sort(key=lambda p: p["evidence_count"], reverse=True)
    found = found[:MAX_PROPOSALS_PER_RUN]
    stored = store_proposals(found, key)
    log.info(
        f"--- Taxonomy review complete in {time.time() - run_start:.1f}s "
        f"— {len(stored)} proposal(s); the server sends their cards ---"
    )
    return stored
