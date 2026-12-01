"""The monthly rules check: rules that point at nothing, rules that contradict each other, and rules that disagree
with how the payments they catch are actually filed. Reads rules and payments only; it changes nothing.

It checks the conditions the review can evaluate: a rule on a payee's name or description, matched the same way the
server matches it. A rule on an amount, or with a second condition, is listed as not checkable rather than guessed at."""
from monthly_checks.report import FAIL, OK, WARN, Report
import taxonomy_review as tr
from rule_suggestions import _text_matches

EXAMPLES = 3   # payments named per "filed elsewhere" finding


def _rules(con) -> list[dict]:
    rows = con.execute(
        """SELECT r.id, r.name, r.match_field, r.match_type, r.match_value, r.match_field_2, r.enabled,
                  p.name, s.name, (s.archived_at IS NOT NULL OR p.archived_at IS NOT NULL) AS archived
           FROM rules r
           LEFT JOIN subcategories s ON s.id = r.subcategory_id
           LEFT JOIN parent_categories p ON p.id = s.parent_id
           ORDER BY r.id""").fetchall()
    keys = ("id", "name", "match_field", "match_type", "match_value", "match_field_2", "enabled",
            "category", "subcategory", "archived")
    return [dict(zip(keys, r)) for r in rows]


def _checkable(rule: dict) -> bool:
    return (not rule["match_field_2"] and rule["match_field"] in tr.TEXT_FIELDS
            and rule["match_type"] in tr.TEXT_MATCHES)


def _payments(con) -> list[dict]:
    rows = con.execute(
        """SELECT id, merchant_name, counterparty_name, description, llm_category, llm_subcategory
           FROM transactions""").fetchall()
    keys = ("id", "merchant_name", "counterparty_name", "description", "category", "subcategory")
    return [dict(zip(keys, r)) for r in rows]


def run(con) -> Report:
    report = Report("rules")
    rules = _rules(con)
    enabled = [r for r in rules if r["enabled"]]
    payments = _payments(con)

    for rule in enabled:
        if rule["category"] and rule["archived"]:
            report.add(WARN, f"Rule '{rule['name']}' files into an archived category, so it's ignored",
                       f"It pointed at {rule['category']} › {rule['subcategory']}.")
        if not rule["match_value"] or not str(rule["match_value"]).strip():
            report.add(FAIL, f"Rule '{rule['name']}' has nothing to match", "Its match text is empty.")

    # Two rules with the same condition that file the same payments differently: whichever is tried first wins, and
    # the other never does anything.
    same: dict[tuple, list[dict]] = {}
    for rule in enabled:
        if _checkable(rule) and rule["category"]:
            key = (rule["match_field"], rule["match_type"], str(rule["match_value"]).casefold())
            same.setdefault(key, []).append(rule)
    for group in same.values():
        targets = {(r["category"], r["subcategory"]) for r in group}
        if len(targets) > 1:
            names = ", ".join(f"'{r['name']}' ({r['category']} › {r['subcategory']})" for r in group)
            report.add(FAIL, "Rules match the same payments but file them differently", names)

    for rule in enabled:
        if not _checkable(rule) or not rule["category"]:
            continue
        caught = [p for p in payments
                  if _text_matches(p.get(rule["match_field"]) or "", rule["match_type"], rule["match_value"])]
        if not caught:
            report.add(WARN, f"Rule '{rule['name']}' has never matched a payment",
                       "Check its text against how the payee's name really appears.")
            continue
        elsewhere = [p for p in caught if (p["category"], p["subcategory"]) != (rule["category"], rule["subcategory"])]
        if elsewhere:
            named = ", ".join(p["merchant_name"] or p["counterparty_name"] or "—" for p in elsewhere[:EXAMPLES])
            report.add(WARN,
                       f"{len(elsewhere)} payment(s) matched by '{rule['name']}' are filed somewhere else",
                       f"The rule says {rule['category']} › {rule['subcategory']}. Examples: {named}. They may be "
                       "right if you changed them by hand: check them on the Rules page.")

    uncheckable = [r for r in enabled if not _checkable(r)]
    if uncheckable:
        report.add(OK, f"{len(uncheckable)} rule(s) not checked here",
                   "Their conditions are on amounts, a second condition, or another field: " +
                   ", ".join(f"'{r['name']}'" for r in uncheckable))
    if not report.findings:
        report.add(OK, f"All {len(enabled)} enabled rule(s) agree with the payments they catch")
    return report
