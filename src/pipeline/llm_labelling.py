import json
import llm_json
import app_config
import logging
import sys
import time
from logging.handlers import RotatingFileHandler
import anthropic

from database_functions import init_db, log_path
from payment_store import update_classification
from subcategory_profiles import upsert_parent, upsert_subcategory, get_subcategory_stats, format_subcategory_stats
from transaction_reads import get_unclassified, get_parents, get_subcategories
import alerts
import app_settings
import classifier_settings as CS
import llm_calls
import category_proposals
import placement_judge


CLAUDE_SECRET = app_config.anthropic_key()
MODEL = "claude-sonnet-4-6"   # the default; the Settings page's Classification tab sets the one used (classifier_settings)
# Which model each call uses -- see llm_calls.request_kwargs for the settings.
# Compare candidates on your own labelled history with model_eval.py before
# changing one.
#
# Pass 0 and the judge run on Haiku 5.5 with thinking: on 90 labelled
# transactions (model_eval.py, 2026-11-12) it made no wrong Pass 0 matches
# (Sonnet 4.6: 3.7%), matched the judge's catch rate with fewer false alarms,
# at ~6% of the cost -- and those two calls are most of the spend. Thinking
# earns its keep there: without it Pass 0 matched 73% instead of 87%. Pass 1/2
# stay on Sonnet 4.6, where Haiku was a few points weaker.
_HAIKU = {"model": "claude-haiku-5-5", "effort": "low", "thinking": True}
JOBS: dict[str, dict] = {
    "match_existing": _HAIKU,
    "classify_parents": {"model": MODEL},
    "classify_subcategories": {"model": MODEL},
    "propose_alternatives": {"model": MODEL},
    "regenerate_options": {"model": MODEL},
    "placement_judge": _HAIKU,
}


CLASSIFY_PASSES = ("classify_parents", "classify_subcategories", "propose_alternatives", "regenerate_options")


def job(name: str) -> dict:
    """A pass's model settings. The classifying passes use the model chosen on the
    Settings page, read when the pass runs; the others use JOBS as they are."""
    if name in CLASSIFY_PASSES:
        return {"model": app_settings.get(CS.MODEL)}
    return JOBS[name]
BATCH_SIZE = 15
# Output tokens are billed per token generated, so a ceiling well above what
# a batch needs costs nothing -- while hitting it truncates the JSON, fails
# _extract_json(), and drops all BATCH_SIZE transactions from that pass. A
# full batch of 15 needs roughly 600-700 tokens; this leaves real headroom
# for longer category names and larger batches.
MAX_TOKENS = 4096
# Cap on candidate placements offered per novel category proposal (the primary
# pick plus up to this many alternatives) -- enough room for "new parent",
# "stretch-fit into an existing one", and one more idea, without turning the
# Telegram card into an unreadable wall of buttons.
MAX_OPTIONS = 3

LOG_PATH = log_path("llm_classifier.log")

log = logging.getLogger(__name__)


def _configure_standalone_logging():
    """Only used when this script is run directly — when imported (e.g. by
    process.py), the importing entrypoint owns root logger configuration so
    its own log file actually receives these log lines."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            RotatingFileHandler(LOG_PATH, maxBytes=5_000_000, backupCount=5, encoding="utf-8"),
            logging.StreamHandler(stream=open(sys.stdout.fileno(), mode="w", encoding="utf-8", buffering=1, closefd=False)),
        ]
    )


# ── Prompt builders ────────────────────────────────────────────────────────────

def _payload_facts(t: dict) -> list[str]:
    """Where the purchase happened and how it was made, read out of the raw
    Monzo payload. This is context the bank already provides, so surfacing it
    to the classifier means the user doesn't have to type it -- e.g. an
    in-person purchase in Spain is evidently holiday spend without them
    writing "on holiday" on every single transaction.

    Returns an empty list rather than raising for anything unparseable: a bad
    payload should cost the prompt some detail, never abort a whole batch."""
    raw = t.get("raw_payload")
    if not raw:
        return []
    try:
        payload = json.loads(raw) if isinstance(raw, str) else raw
        data = payload.get("data") or {}
    except (AttributeError, TypeError, ValueError):
        return []

    facts = []
    merchant = data.get("merchant") or {}
    if merchant:
        if merchant.get("atm"):
            facts.append("Type: ATM cash withdrawal")
        elif merchant.get("online"):
            # An online merchant's address is its registered office, not
            # anywhere the user has been -- reporting it as a location would
            # turn a subscription billed from San Francisco into a trip to
            # California. Say it was online and give no place at all.
            facts.append("Type: online purchase (merchant location is not where the user was)")
        else:
            address = merchant.get("address") or {}
            where = ", ".join(
                p for p in (address.get("city"), address.get("country")) if p
            )
            if where:
                facts.append(f"Purchased in person in: {where}")

    # Monzo's own tags for the merchant (#groceries, #takeaway, ...). They
    # describe what the shop sells, not what was bought -- #groceries covers a
    # supermarket run that was actually toiletries or cigarettes -- so they go
    # in as a hint about the merchant and never as a category assignment.
    tags = (merchant.get("suggested_tags") or "").split()
    if tags:
        facts.append(
            "Merchant's general product range, NOT what was bought "
            f"(ignore entirely when the context says what it was): {' '.join(tags)}"
        )

    local_currency = data.get("local_currency")
    local_amount = data.get("local_amount")
    if local_currency and local_currency != data.get("currency") and local_amount is not None:
        # Monzo reports amounts in minor units.
        facts.append(f"Charged in {local_currency} ({abs(local_amount) / 100:.2f} {local_currency})")
    return facts


def _format_transaction(t: dict) -> str:
    parts = [
        f"ID: {t['id']}",
        f"Amount: £{t['amount']:.2f} ({'money in' if t['amount'] > 0 else 'money out'})",
    ]
    if t.get("merchant_name"):
        parts.append(f"Merchant: {t['merchant_name']}")
    # Direct debits and bank transfers populate counterparty_name instead of
    # merchant_name, and their description is a payment reference ("89GJTS7",
    # "NO REF") that says nothing. Without this the classifier sees no payee at
    # all for those and has only the user's context to go on -- which is why
    # they currently have to type "Electricity Bill" next to OCTOPUS ENERGY.
    if t.get("counterparty_name"):
        parts.append(f"Counterparty: {t['counterparty_name']}")
    if t.get("description"):
        parts.append(f"Description: {t['description']}")
    if t.get("user_context"):
        parts.append(f"Context: {t['user_context']}")
    if t.get("monzo_category"):
        parts.append(f"Bank category: {t['monzo_category']}")
    parts.extend(_payload_facts(t))
    return " | ".join(parts)


_P0_STATS_RULE = (
    "Each subcategory below shows the amounts and rhythm of what it already holds. A transaction whose amount or timing is far "
    "outside that pattern — for example a one-off payment next to a subcategory of regular recurring ones — is probably a different "
    "kind of thing, so return null rather than matching it."
)
_P2_STATS_RULE = (
    "Each existing subcategory shows the amounts and rhythm of what it already holds. Treat a transaction whose amount or timing is far "
    "outside a subcategory's pattern — for example a one-off payment next to a subcategory of regular recurring ones — as probably NOT belonging "
    "to it, even if the topic seems related. In that case propose a new, accurately named subcategory rather than forcing the fit."
)


def _with_stats(subcategories: list[dict]) -> list[dict]:
    """Attach each subcategory's amount/rhythm profile as a 'stats' string, for
    the Pass 0/2 prompts to print. Carried on the dicts rather than passed as
    another argument so the pass functions keep their signatures. A subcategory
    with nothing in it yet simply has no stats."""
    stats = get_subcategory_stats()
    enriched = []
    for s in subcategories:
        stat = stats.get((s["parent_name"], s["name"]))
        enriched.append({**s, "stats": format_subcategory_stats(stat)} if stat else s)
    return enriched


def _stats_suffix(s: dict) -> str:
    return f" — {s['stats']}" if s.get("stats") else ""


def _pass0_prompt(transactions: list[dict], subcategories: list[dict]) -> str:
    sub_lines = "\n".join(
        f"  - {s['name']} (under: {s['parent_name']}){_stats_suffix(s)}"
        for s in subcategories
    )
    stats_rule = f"\n- {_P0_STATS_RULE}" if any(s.get("stats") for s in subcategories) else ""
    txn_lines = "\n".join(
        f"{i+1}. {_format_transaction(t)}" for i, t in enumerate(transactions)
    )
    return f"""You are classifying personal bank transactions. Your job is to check whether each transaction is an unambiguous, high-confidence match for an existing subcategory.

Existing subcategories (with their parent category):
{sub_lines}

Instructions:{stats_rule}
- Return a match ONLY if you are highly confident — the transaction clearly and obviously belongs to that subcategory with no reasonable alternative.
- If there is any doubt, any ambiguity, or any other subcategory that could plausibly fit, return null. It is far better to leave a transaction unmatched than to assign it incorrectly.
- Think carefully about overlapping subcategories — pick the most specific and accurate fit, not just the first plausible one.
- A transaction with a context like "weekly shop" clearly matches "Supermarkets". A transaction with a vague description and no context should return null.
- Respond ONLY with valid JSON: an array of objects with "id", "category", and "subcategory" keys.
- Use null (not a string) when there is no high-confidence match.
- Output ONLY the raw JSON array. No analysis, no reasoning, no markdown. Just the JSON.
- Example: [{{"id": "tx_abc", "category": "Consumables", "subcategory": "Tobacco & Nicotine"}}, {{"id": "tx_xyz", "category": null, "subcategory": null}}]

Transactions:
{txn_lines}"""


def _pass1_prompt(transactions: list[dict], parents: list[dict], denied_parent_names: set[str] | None = None) -> str:
    existing = ""
    if parents:
        existing = "Existing parent categories (reuse these where they fit):\n"
        for p in parents:
            existing += f"  - {p['name']} ({p['transaction_count']} transactions)\n"
    else:
        existing = "No parent categories exist yet — you will create them all.\n"

    denied_block = ""
    if denied_parent_names:
        names = ", ".join(sorted(denied_parent_names))
        denied_block = (
            f"\nThe user already declined creating these exact category names — do not propose them again. "
            f"This is NOT a signal to prefer an existing category over a new one — rejecting an idea says nothing "
            f"about whether an existing category is the right answer either. Judge the fit on its own merits and "
            f"propose whatever genuinely fits best, new or existing, other than these: {names}\n"
        )

    txn_lines = "\n".join(
        f"{i+1}. {_format_transaction(t)}" for i, t in enumerate(transactions)
    )

    return f"""You are classifying personal bank transactions into parent categories for a budgeting system.

{existing}{denied_block}
Instructions:
- Assign each transaction to the single most appropriate parent category.
- Reuse existing categories wherever they genuinely fit — only create a new one if no existing category is a good match.
- Think carefully about overlap between categories. For example, a train journey could be Transport or Holidays & Travel — use the context to decide which is most accurate, not just the most obvious surface label.
- A holiday/travel category applies when the transaction is part of a trip away. Treat an in-person purchase in a foreign country as holiday spend unless the context says otherwise (a work trip, a relocation, someone living abroad) — the "Purchased in person in" line is reliable evidence of where the user actually was. An online purchase is NOT evidence of travel no matter which country the merchant is registered in, so never infer a trip from one. A flight, hotel, or Airbnb bought at home with no context does not automatically qualify, but context saying "holiday in Spain" or "weekend trip to Amsterdam" does. Regular commuting, local travel, and day-to-day transport belong in Transport.
- Use the human context field as the primary signal — it tells you what the transaction actually was.
- Prefer precision over speed: if a transaction could reasonably fit two categories, pick the one that best reflects its true purpose based on all available information.
- Judge new-parent creation purely on fit, never on how established or convenient the closest existing parent is. If a transaction only fits an existing parent because it's loosely, thematically related — not because it's genuinely the same kind of thing that parent already represents — a new parent is NOT a worse answer than that stretch-fit. Only prefer an existing parent when the transaction is a genuine match for what it already represents, not merely adjacent to it.
- Output ONLY the raw JSON array. No analysis, no reasoning, no markdown. Just the JSON.
- Example: [{{"id": "tx_abc", "category": "Eating Out"}}, ...]

Transactions:
{txn_lines}"""


def _pass2_prompt(transactions: list[dict], parent_name: str, subcategories: list[dict], all_parent_names: list[str], denied_sub_names: set[str] | None = None) -> str:
    existing_subs = [s for s in subcategories if s["parent_name"] == parent_name]

    existing = ""
    if existing_subs:
        existing = f"Existing subcategories under '{parent_name}':\n"
        for s in existing_subs:
            existing += f"  - {s['name']} ({s['transaction_count']} transactions){_stats_suffix(s)}\n"
    else:
        existing = f"No subcategories under '{parent_name}' yet — you will create them.\n"
    stats_rule = f"\n- {_P2_STATS_RULE}" if any(s.get("stats") for s in existing_subs) else ""

    denied_block = ""
    if denied_sub_names:
        names = ", ".join(sorted(denied_sub_names))
        denied_block = (
            f"\nThe user already declined creating these exact subcategory names — do not propose them again. "
            f"This is NOT a signal to prefer an existing subcategory over a new one — judge the fit on its own "
            f"merits and propose whatever genuinely fits best, new or existing, other than these: {names}\n"
        )

    forbidden = ", ".join(f'"{n}"' for n in all_parent_names)

    txn_lines = "\n".join(
        f"{i+1}. {_format_transaction(t)}" for i, t in enumerate(transactions)
    )

    return f"""You are assigning subcategories to bank transactions already classified under the parent category "{parent_name}".

{existing}{denied_block}
Instructions:{stats_rule}
- Assign each transaction to the single most appropriate subcategory within "{parent_name}".
- Reuse existing subcategories wherever they genuinely fit — only create a new one when no existing subcategory accurately describes this transaction.
- Think carefully about overlap between existing subcategories. If two subcategories could plausibly apply, pick the one that is the best and most specific fit given all available information.
- Keep subcategories specific but not overly granular — they should be meaningful groupings, not one-off labels.
- New subcategory names should be clear, concise, and consistent in style with existing ones.
- Subcategory names must NOT be identical to any parent category name. Forbidden names: {forbidden}.
- Output ONLY the raw JSON array. No analysis, no reasoning, no markdown. Just the JSON.
- Example: [{{"id": "tx_abc", "subcategory": "Accommodation"}}, ...]

Transactions:
{txn_lines}"""


def _pass3_prompt(groups: list[dict], parents: list[dict], subcategories: list[dict]) -> str:
    subs_by_parent: dict[str, list[str]] = {}
    for s in subcategories:
        subs_by_parent.setdefault(s["parent_name"], []).append(s["name"])
    taxonomy_lines = [
        f"  {p['name']}: {', '.join(sorted(subs_by_parent.get(p['name'], []))) or '(no subcategories yet)'}"
        for p in parents
    ]
    taxonomy_block = "\n".join(taxonomy_lines) or "  (no categories exist yet)"

    group_blocks = []
    for g in groups:
        first_choice = (
            f'{"NEW parent" if g["primary_is_new_parent"] else "existing parent"} "{g["primary_parent"]}" '
            f'> new subcategory "{g["primary_sub"]}"'
        )
        examples = "\n".join(f"    - {e}" for e in g["examples"]) or "    (no examples)"
        group_blocks.append(
            f'Group {g["index"]}:\n  First choice: {first_choice}\n  Example transactions:\n{examples}'
        )
    groups_block = "\n\n".join(group_blocks)

    return f"""You previously gave a first-choice category placement to some transactions that didn't cleanly fit anything in the existing taxonomy. Your job now is to suggest, for each group below, up to 2 genuinely DIFFERENT alternative placements the user could pick instead of the first choice.

Existing taxonomy:
{taxonomy_block}

{groups_block}

Instructions:
- An alternative must be a real, distinct idea — not a reworded version of the first choice, and not a trivial rename of it.
- Returning no alternatives for a group is correct and expected when the first choice is clearly the only sensible placement. Do not invent one just to fill space.
- An alternative may reuse an existing parent/subcategory from the taxonomy above (a stretch-fit you weren't confident enough to match automatically), or propose a different new category entirely.
- Give each alternative a one-sentence rationale a person can read on their phone and immediately understand.
- Respond ONLY with valid JSON: an array of {{"group": <index>, "alternatives": [{{"parent_name": ..., "subcategory_name": ..., "rationale": ...}}, ...]}}. Use an empty "alternatives" list when there is nothing genuinely different to offer.
- Output ONLY the raw JSON array. No analysis, no markdown."""


def _pass_regenerate_prompt(previous_options: list[dict], examples: list[str], parents: list[dict], subcategories: list[dict]) -> str:
    subs_by_parent: dict[str, list[str]] = {}
    for s in subcategories:
        subs_by_parent.setdefault(s["parent_name"], []).append(s["name"])
    taxonomy_lines = [
        f"  {p['name']}: {', '.join(sorted(subs_by_parent.get(p['name'], []))) or '(no subcategories yet)'}"
        for p in parents
    ]
    taxonomy_block = "\n".join(taxonomy_lines) or "  (no categories exist yet)"

    previous_lines = "\n".join(
        f'  - {o["parent_name"]} › {o["subcategory_name"]}' for o in previous_options
    )
    examples_block = "\n".join(f"  - {e}" for e in examples) or "  (no examples)"

    return f"""You previously proposed the placements below for a group of transactions, and the user asked to see different options instead of any of these.

Previously proposed (the user did not want any of these — do not repeat them, and do not just reword one):
{previous_lines}

Example transactions in this group:
{examples_block}

Existing taxonomy:
{taxonomy_block}

Instructions:
- Propose up to {MAX_OPTIONS} genuinely new candidate placements, each meaningfully different from every one listed above and from each other.
- Think about what the previous set got wrong as a whole — were they all stretch-fits into existing categories when something new is actually warranted, or all new-category ideas when something existing genuinely fits? Try a different angle, not just different wording.
- Each option may reuse an existing parent/subcategory from the taxonomy above, or propose a new one.
- Give each option a one-sentence rationale a person can read on their phone and immediately understand.
- Respond ONLY with valid JSON: an array of {{"parent_name": ..., "subcategory_name": ..., "rationale": ...}}. Return an empty array only if you genuinely cannot think of anything different to propose.
- Output ONLY the raw JSON array. No analysis, no markdown."""


# ── LLM calls ─────────────────────────────────────────────────────────────────

def _extract_json(raw: str) -> list:
    """Extract a JSON array from a response that may contain surrounding text, and text after it (llm_json)."""
    try:
        return llm_json.first_json(raw, "[")
    except ValueError as e:
        raise ValueError(f"Could not extract JSON array from response: {e}\nRaw: {raw[:200]}")


def _parsed(raw: str, expected: int | None) -> list:
    """_extract_json, with whether it worked recorded against the call."""
    try:
        results = _extract_json(raw)
    except ValueError:
        llm_calls.parsed(False, 0, expected)
        raise
    llm_calls.parsed(True, len(results), expected)
    return results


def _warn_if_truncated(response, pass_name: str, batch_size: int) -> None:
    """A response cut off at max_tokens produces invalid JSON, which then looks
    exactly like a bad reply from the model -- and costs the entire batch. Say
    so explicitly, because the fix (raise MAX_TOKENS or lower BATCH_SIZE) is
    completely different from the fix for a genuinely malformed response."""
    if getattr(response, "stop_reason", None) == "max_tokens":
        log.error(
            f"{pass_name} hit the {MAX_TOKENS}-token output limit and was truncated -- "
            f"all {batch_size} transactions in this batch will be dropped from this pass. "
            f"Raise MAX_TOKENS or lower BATCH_SIZE (currently {BATCH_SIZE})."
        )


def match_existing(client: anthropic.Anthropic, transactions: list[dict], subcategories: list[dict]) -> dict[str, dict]:
    """Returns {transaction_id: {"category": ..., "subcategory": ...}} for confident matches only."""
    if not subcategories:
        return {}
    prompt = _pass0_prompt(transactions, subcategories)
    log.info("Pass 0: matching against existing taxonomy")
    try:
        response = llm_calls.create(
            client, job="match_existing", prompt_fn=_pass0_prompt, txn_ids=[t["id"] for t in transactions],
            **llm_calls.request_kwargs(JOBS["match_existing"], MAX_TOKENS),
            messages=[{"role": "user", "content": prompt}]
        )
        _warn_if_truncated(response, "Pass 0", len(transactions))
        raw = llm_calls.response_text(response)
        results = _parsed(raw, len(transactions))
        # Pass 0 only matches against what exists: a pair that isn't in the taxonomy
        # (the model naming a subcategory as its own parent, say) would otherwise be
        # created by the upserts after it, skipping the new-category card. Such a
        # transaction is left unmatched for Passes 1 and 2 instead.
        known = {(s["parent_name"].strip().lower(), s["name"].strip().lower()): (s["parent_name"], s["name"])
                 for s in subcategories}
        matched = {}
        for r in results:
            if not (r.get("category") and r.get("subcategory")):
                continue
            pair = known.get((str(r["category"]).strip().lower(), str(r["subcategory"]).strip().lower()))
            if pair is None:
                log.warning(f"  Pass 0 named {r['category']!r} / {r['subcategory']!r} for {r.get('id')}, "
                            f"which isn't in the taxonomy; left for Passes 1 and 2")
                continue
            matched[r["id"]] = {"category": pair[0], "subcategory": pair[1]}
        return matched
    except Exception as e:
        log.error(f"Pass 0 LLM error: {e}")
        alerts.llm_failure("Pass 0", e)
        return {}


def classify_parents(client: anthropic.Anthropic, transactions: list[dict], parents: list[dict], denied_parent_names: set[str] | None = None) -> dict[str, str]:
    """Returns {transaction_id: parent_category_name}"""
    prompt = _pass1_prompt(transactions, parents, denied_parent_names)
    log.info("Pass 1: classifying parent categories")
    # Prompts and responses carry your context sentences, so they sit at debug
    # level rather than being printed unconditionally -- the scheduled task
    # captures stdout, and that is not somewhere personal spending detail
    # belongs by default.
    log.debug(f"Pass 1 prompt:\n{prompt}")
    try:
        response = llm_calls.create(
            client, job="classify_parents", prompt_fn=_pass1_prompt, txn_ids=[t["id"] for t in transactions],
            **llm_calls.request_kwargs(job("classify_parents"), MAX_TOKENS),
            messages=[{"role": "user", "content": prompt}]
        )
        _warn_if_truncated(response, "Pass 1", len(transactions))
        raw = llm_calls.response_text(response)
        log.debug(f"Pass 1 response:\n{raw}")
        results = _parsed(raw, len(transactions))
        return {r["id"]: r["category"] for r in results}
    except Exception as e:
        log.error(f"Pass 1 LLM error: {e}")
        alerts.llm_failure("Pass 1", e)
        return {}


def classify_subcategories(client: anthropic.Anthropic, transactions: list[dict], parent_name: str, subcategories: list[dict], all_parent_names: list[str], denied_sub_names: set[str] | None = None) -> dict[str, str]:
    """Returns {transaction_id: subcategory_name}"""
    prompt = _pass2_prompt(transactions, parent_name, subcategories, all_parent_names, denied_sub_names)
    log.info(f"Pass 2: assigning subcategories under '{parent_name}'")
    log.debug(f"Pass 2 prompt ({parent_name}):\n{prompt}")
    try:
        response = llm_calls.create(
            client, job="classify_subcategories", prompt_fn=_pass2_prompt, txn_ids=[t["id"] for t in transactions],
            **llm_calls.request_kwargs(job("classify_subcategories"), MAX_TOKENS),
            messages=[{"role": "user", "content": prompt}]
        )
        _warn_if_truncated(response, f"Pass 2 ({parent_name})", len(transactions))
        raw = llm_calls.response_text(response)
        log.debug(f"Pass 2 response ({parent_name}):\n{raw}")
        results = _parsed(raw, len(transactions))
        return {r["id"]: r["subcategory"] for r in results}
    except Exception as e:
        log.error(f"Pass 2 LLM error for '{parent_name}': {e}")
        alerts.llm_failure("Pass 2", e)
        return {}


def propose_alternatives(client: anthropic.Anthropic, groups: list[dict], parents: list[dict], subcategories: list[dict]) -> dict[int, list[dict]]:
    """Returns {group_index: [{"parent_name", "subcategory_name", "rationale"}, ...]} --
    empty for a group the model found nothing genuinely different to offer."""
    if not groups:
        return {}
    prompt = _pass3_prompt(groups, parents, subcategories)
    log.info(f"Pass 3: proposing alternatives for {len(groups)} novel group(s)")
    log.debug(f"Pass 3 prompt:\n{prompt}")
    try:
        response = llm_calls.create(
            client, job="propose_alternatives", prompt_fn=_pass3_prompt, txn_ids=[tid for g in groups for tid in g.get("txn_ids", [])],
            **llm_calls.request_kwargs(job("propose_alternatives"), MAX_TOKENS),
            messages=[{"role": "user", "content": prompt}]
        )
        _warn_if_truncated(response, "Pass 3", len(groups))
        raw = llm_calls.response_text(response)
        log.debug(f"Pass 3 response:\n{raw}")
        results = _parsed(raw, len(groups))
        return {r["group"]: r.get("alternatives") or [] for r in results}
    except Exception as e:
        log.error(f"Pass 3 LLM error: {e}")
        alerts.llm_failure("Pass 3", e)
        return {}


def propose_regenerated_options(client: anthropic.Anthropic, previous_options: list[dict], examples: list[str], parents: list[dict], subcategories: list[dict], txn_ids=()) -> list[dict]:
    """Returns up to MAX_OPTIONS fresh candidate options for a "Try again" tap,
    each carrying parent_is_new computed from the current taxonomy (never
    trusted from the model) and excluding anything matching a previously
    shown (parent, subcategory) pair."""
    prompt = _pass_regenerate_prompt(previous_options, examples, parents, subcategories)
    log.info("Regenerating category options")
    log.debug(f"Regenerate prompt:\n{prompt}")
    try:
        response = llm_calls.create(
            client, job="regenerate_options", prompt_fn=_pass_regenerate_prompt, txn_ids=txn_ids,
            **llm_calls.request_kwargs(job("regenerate_options"), MAX_TOKENS),
            messages=[{"role": "user", "content": prompt}]
        )
        _warn_if_truncated(response, "Regenerate", 1)
        raw = llm_calls.response_text(response)
        log.debug(f"Regenerate response:\n{raw}")
        results = _parsed(raw, None)
    except Exception as e:
        log.error(f"Regenerate LLM error: {e}")
        alerts.llm_failure("regenerating category options", e)
        return []

    existing_parent_names = {p["name"].strip().lower() for p in parents}
    seen = {(o["parent_name"].strip().lower(), o["subcategory_name"].strip().lower()) for o in previous_options}
    options = []
    for r in results:
        p_name, s_name = r.get("parent_name"), r.get("subcategory_name")
        if not p_name or not s_name or len(options) >= MAX_OPTIONS:
            continue
        key = (p_name.strip().lower(), s_name.strip().lower())
        if key in seen:
            continue
        seen.add(key)
        options.append({
            "parent_name": p_name,
            "subcategory_name": s_name,
            "parent_is_new": p_name.strip().lower() not in existing_parent_names,
            "rationale": r.get("rationale") or "An alternative placement.",
        })
    return options


# ── Placement judge ───────────────────────────────────────────────────────────

def make_placement_reviewer() -> placement_judge.PlacementReviewer:
    """For process.py's quick-tap step, which runs before run() and so has no
    client of its own. Without a key the reviewer is simply off and every tap
    is applied as tapped."""
    client = anthropic.Anthropic(api_key=CLAUDE_SECRET) if CLAUDE_SECRET else None
    return placement_judge.PlacementReviewer(client, JOBS["placement_judge"], _format_transaction, gate_check=lambda: True)


# ── Regenerate ────────────────────────────────────────────────────────────────

def _carry_over_judge_card(previous_options: list[dict], options: list[dict]) -> list[dict]:
    """"Try again" on a placement-judge card asks for fresh suggestions, but the
    choice that means "the original placement was fine" must survive it -- it
    is not one of the ideas being replaced -- and the new options stay marked
    as belonging to a second-look card (see placement_judge.hold_options)."""
    if not any(o.get("judge") for o in previous_options):
        return options
    keep = [o for o in previous_options if o.get("is_original")]
    fresh = [{**o, "judge": True} for o in options][:max(MAX_OPTIONS - len(keep), 0)]
    return fresh + keep


def regenerate_category_proposals() -> int:
    """For every proposal answered with "Try again", ask Claude for a fresh
    set of options that avoid repeating what was already shown, and hand the
    waiting transactions to a brand-new proposal. Returns how many were
    regenerated.

    Deliberately its own pass rather than folded into run(): it acts on a
    small, specific set of already-locked transactions identified by
    category_proposals.pending_regenerations(), not on whatever
    get_unclassified() happens to return."""
    pending = category_proposals.pending_regenerations()
    if not pending:
        return 0
    if not CLAUDE_SECRET:
        log.error("ANTHROPIC_API_KEY not set -- cannot regenerate category proposals")
        return 0

    client = anthropic.Anthropic(api_key=CLAUDE_SECRET)
    parents = get_parents()
    subcategories = get_subcategories()
    new_proposal_ids: list[int] = []
    regenerated = 0

    for item in pending:
        options = propose_regenerated_options(
            client, item["previous_options"], item["examples"], parents, subcategories, txn_ids=item["txn_ids"]
        )
        if not options:
            log.warning(
                f"Regeneration for proposal {item['old_id']} returned nothing new -- "
                f"its {len(item['txn_ids'])} transaction(s) remain locked to it until answered differently"
            )
            continue
        options = _carry_over_judge_card(item["previous_options"], options)
        proposal_id, is_new = category_proposals.register_group(options, item["txn_ids"])
        if is_new:
            new_proposal_ids.append(proposal_id)
        regenerated += 1
        log.info(f"  [REGENERATED] proposal {item['old_id']} -> {proposal_id} ({len(options)} option(s))")

    category_proposals.sync_new_proposals(new_proposal_ids)
    return regenerated


# ── Main ───────────────────────────────────────────────────────────────────────

def run():
    run_start = time.time()
    log.info("--- LLM Classifier run started ---")

    if not CLAUDE_SECRET:
        log.error("ANTHROPIC_API_KEY not set in config/.env -- nothing classified")
        return

    t0 = time.time()
    log.info("Connecting to the database")
    init_db()
    log.info(f"Database ready ({time.time() - t0:.2f}s)")

    t0 = time.time()
    log.info("Fetching unclassified transactions")
    unclassified = get_unclassified()
    log.info(f"Found {len(unclassified)} unclassified transactions ({time.time() - t0:.2f}s)")

    if not unclassified:
        log.info("Nothing to classify -- database is fully classified")
        return

    client = anthropic.Anthropic(api_key=CLAUDE_SECRET)

    # A new parent/subcategory name is held for approval on Telegram rather than
    # created outright. (The switch once fell back to creating names straight
    # away while the server couldn't yet deliver the cards; with one shared
    # database it always can.)
    gate_novel = True
    denied_parents = category_proposals.denied_parent_names()
    denied_subs = category_proposals.denied_sub_names()
    new_proposal_ids: list[int] = []

    # A questioned placement is held behind the same kind of card as a new
    # category, so the judge is pointless -- and stays off -- when the gate is.
    reviewer = placement_judge.PlacementReviewer(client, JOBS["placement_judge"], _format_transaction, gate_check=lambda: gate_novel)

    total_classified = 0
    batches = [unclassified[i:i + BATCH_SIZE] for i in range(0, len(unclassified), BATCH_SIZE)]
    log.info(f"Processing {len(unclassified)} transactions in {len(batches)} batch(es) of up to {BATCH_SIZE}")

    for batch_num, batch in enumerate(batches, 1):
        log.info(f"--- Batch {batch_num}/{len(batches)} ({len(batch)} transactions) ---")

        # Refresh taxonomy before each batch so new categories from prior batches are visible
        parents = get_parents()
        subcategories = _with_stats(get_subcategories())
        existing_parent_names = {p["name"].strip().lower() for p in parents}

        # ── Pass 0: match against existing taxonomy ────────────────────────────
        t0 = time.time()
        existing_map = match_existing(client, batch, subcategories)
        unmatched = [t for t in batch if t["id"] not in existing_map]
        log.info(f"Pass 0 complete ({time.time() - t0:.2f}s) — {len(existing_map)} matched, {len(unmatched)} need classification")

        # ── Pass 1: parent categories (unmatched only) ─────────────────────────
        parent_map: dict[str, str] = {}
        if unmatched:
            t0 = time.time()
            parent_map = classify_parents(client, unmatched, parents, denied_parents)
            log.info(f"Pass 1 complete ({time.time() - t0:.2f}s) — {len(parent_map)}/{len(unmatched)} assigned")

        # A name Pass 1 assigned that wasn't in the taxonomy at the start of
        # this batch -- held for approval rather than created outright.
        novel_parent_txn_ids = {
            tid for tid, name in parent_map.items()
            if gate_novel and name.strip().lower() not in existing_parent_names
        }

        # Upsert parent categories that already exist -- novel ones are not
        # created here, only proposed once Pass 2 has a subcategory for them.
        parent_id_map: dict[str, int] = {}
        for name in set(parent_map.values()):
            if not gate_novel or name.strip().lower() in existing_parent_names:
                parent_id_map[name] = upsert_parent(name)
        for match in existing_map.values():
            name = match["category"]
            if name not in parent_id_map:
                parent_id_map[name] = upsert_parent(name)

        # ── Pass 2: subcategories (unmatched only) ─────────────────────────────
        sub_map: dict[str, str] = {}
        existing_subs_by_parent: dict[str, set[str]] = {}
        if unmatched and parent_map:
            subcategories = _with_stats(get_subcategories())
            for s in subcategories:
                existing_subs_by_parent.setdefault(s["parent_name"].strip().lower(), set()).add(s["name"].strip().lower())

            # Includes this batch's novel parent names too, so a subcategory
            # can't collide with a parent that hasn't been created yet either.
            all_parent_names = list({p["name"] for p in parents} | set(parent_map.values()))

            by_parent: dict[str, list[dict]] = {}
            for t in unmatched:
                p_name = parent_map.get(t["id"])
                if p_name:
                    by_parent.setdefault(p_name, []).append(t)

            for p_name, txns in by_parent.items():
                t0 = time.time()
                result = classify_subcategories(client, txns, p_name, subcategories, all_parent_names, denied_subs)
                sub_map.update(result)
                log.info(f"Pass 2 '{p_name}' ({time.time() - t0:.2f}s) — {len(result)}/{len(txns)} assigned")

        # Upsert subcategories from Pass 0 matches (ensure they exist in taxonomy)
        for match in existing_map.values():
            p_id = parent_id_map.get(match["category"])
            if p_id:
                upsert_subcategory(match["subcategory"], p_id)

        # ── Write classifications back, or hold new (parent, subcategory)
        # pairs for Telegram approval instead of creating them outright ──────
        novel_groups: dict[tuple[str, str], list[str]] = {}
        novel_group_is_new_parent: dict[tuple[str, str], bool] = {}
        # Placements into EXISTING categories, not written yet: the judge gets
        # a look at them all together (its calls run concurrently) before any
        # is committed. (transaction, parent, subcategory, log tag)
        placements: list[tuple[dict, str, str, str]] = []

        for t in batch:
            txn_id = t["id"]
            if txn_id in existing_map:
                placements.append((t, existing_map[txn_id]["category"], existing_map[txn_id]["subcategory"], "P0"))
                continue

            p_name = parent_map.get(txn_id)
            s_name = sub_map.get(txn_id)
            if not p_name:
                log.warning(f"  No classification for {txn_id} — skipping")
                continue

            parent_is_novel = txn_id in novel_parent_txn_ids
            sub_is_novel = bool(s_name) and s_name.strip().lower() not in existing_subs_by_parent.get(p_name.strip().lower(), set())
            if gate_novel and (parent_is_novel or sub_is_novel):
                if not s_name:
                    log.warning(f"  {txn_id} needs a new category but Pass 2 assigned no subcategory — retrying next run")
                    continue
                key = (p_name, s_name)
                novel_groups.setdefault(key, []).append(txn_id)
                novel_group_is_new_parent[key] = parent_is_novel
                continue

            placements.append((t, p_name, s_name, "P1+2"))

        # ── Second opinion on placements into existing categories ──────────────
        # A placement the judge objects to is written AND held behind a card
        # (suggestion vs. keep it) -- it stays classified exactly where the
        # classifier put it while the card waits, the same as a piece of older
        # history reviewed by judge_backlog.py, rather than becoming invisible
        # in the dashboard's "unclassified" view for as long as the card sits
        # unanswered. One the judge could not get a verdict on is NOT written
        # -- it stays unclassified and is picked up again next run, rather than
        # being saved unreviewed.
        review = reviewer.review([(t, p, s) for t, p, s, _ in placements])
        objections = review.objections

        for t, p_name, s_name, tag in placements:
            if t["id"] in review.unavailable:
                continue
            if tag == "P1+2":
                if not (s_name or "").strip():
                    # The reply named no subcategory: leave it unclassified for the next run, rather than
                    # failing the whole pass on a blank name.
                    log.warning(f"  {t['id']}: the reply gave no subcategory name; left unclassified")
                    continue
                upsert_subcategory(s_name, parent_id_map[p_name])
            update_classification(t["id"], p_name, s_name, None,
                                  job("match_existing" if tag == "P0" else "classify_parents")["model"])
            total_classified += 1
            log.info(f"  [{tag}] {t['id']} -> {p_name} / {s_name or '—'}")

        if objections:
            reviewer.hold([(t, p, s, objections[t["id"]]) for t, p, s, _ in placements if t["id"] in objections])

        # ── Pass 3: propose a few alternative placements for each novel group ──
        if novel_groups:
            group_keys = list(novel_groups.keys())
            batch_by_id = {t["id"]: t for t in batch}
            alt_groups = [
                {
                    "index": i,
                    "primary_parent": p_name,
                    "primary_sub": s_name,
                    "primary_is_new_parent": novel_group_is_new_parent[(p_name, s_name)],
                    "txn_ids": novel_groups[(p_name, s_name)],
                    "examples": [
                        _format_transaction(batch_by_id[tid]) for tid in novel_groups[(p_name, s_name)][:3]
                    ],
                }
                for i, (p_name, s_name) in enumerate(group_keys)
            ]
            t0 = time.time()
            alternatives_by_index = propose_alternatives(client, alt_groups, parents, subcategories)
            log.info(f"Pass 3 complete ({time.time() - t0:.2f}s)")

            for i, (p_name, s_name) in enumerate(group_keys):
                txn_ids = novel_groups[(p_name, s_name)]
                options = [{
                    "parent_name": p_name,
                    "subcategory_name": s_name,
                    "parent_is_new": novel_group_is_new_parent[(p_name, s_name)],
                    "rationale": "Best fit based on the transaction details.",
                }]
                seen = {(p_name.strip().lower(), s_name.strip().lower())}
                for alt in alternatives_by_index.get(i, []):
                    alt_p, alt_s = alt.get("parent_name"), alt.get("subcategory_name")
                    if not alt_p or not alt_s or len(options) >= MAX_OPTIONS:
                        continue
                    key = (alt_p.strip().lower(), alt_s.strip().lower())
                    if key in seen:
                        continue
                    seen.add(key)
                    options.append({
                        "parent_name": alt_p,
                        "subcategory_name": alt_s,
                        "parent_is_new": alt_p.strip().lower() not in existing_parent_names,
                        "rationale": alt.get("rationale") or "An alternative placement.",
                    })

                proposal_id, is_new = category_proposals.register_group(options, txn_ids)
                if is_new:
                    new_proposal_ids.append(proposal_id)
                log.info(
                    f"  [HOLD] {len(txn_ids)} transaction(s) awaiting approval — "
                    f"{len(options)} option(s), primary '{p_name} / {s_name}'"
                )

    new_proposal_ids.extend(reviewer.new_proposal_ids)
    category_proposals.sync_new_proposals(new_proposal_ids)

    if reviewer.unavailable_count:
        log.error(
            f"{reviewer.unavailable_count} transaction(s) were left unclassified because the placement judge "
            f"could not review them — they will be retried on the next run"
        )

    log.info(f"--- Run complete: {total_classified}/{len(unclassified)} classified in {time.time() - run_start:.2f}s ---")

if __name__ == "__main__":
    _configure_standalone_logging()
    run()
