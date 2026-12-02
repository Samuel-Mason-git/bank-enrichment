"""The two monthly agents: rules and taxonomy. Each is given its deterministic check's findings and a set of tools that
only read: fixed queries with parameters, never free-form SQL. Their answers are checked in code before anything is
reported (see agent.py).

Figures and health aren't agents. Figures either add up or they don't, and an agent would only explain a failure.
Health is plain comparisons. Code health isn't an agent either: it runs by hand, and a person can read the file.
"""
import app_settings
import checks_settings as CS
import taxonomy_review as tr
from monthly_checks import agent as A
from monthly_checks.report import Report
from rule_suggestions import _text_matches

MAX_ROWS = 20   # rows a tool returns at most

PREAMBLE = ("You are checking a personal finance app. The deterministic check has already run, and its findings are "
            "in the question. Look further only where your tools give you a reason to. Report only what the tools "
            "showed you, with the names and numbers as evidence. Answer with a JSON array of up to "
            f"{A.MAX_FINDINGS} findings, each {{\"severity\": \"warn\" or \"fail\", \"title\": a short line, "
            "\"detail\": the evidence}}. Answer [] when nothing needs a person's attention. Don't suggest a change "
            "you can't back up from the data.")


def model() -> str:
    """The model the agents use, as set on the Settings page's Checks tab."""
    return app_settings.get(CS.MODEL)


# ── Rules ─────────────────────────────────────────────────────────────────────

def _payments(con) -> list[dict]:
    rows = con.execute("""SELECT id, merchant_name, counterparty_name, description, llm_category, llm_subcategory
                          FROM transactions""").fetchall()
    keys = ("id", "merchant_name", "counterparty_name", "description", "category", "subcategory")
    return [dict(zip(keys, r)) for r in rows]


def rules_tools(con) -> tuple[list[dict], dict]:
    def list_rules() -> dict:
        rows = con.execute(
            """SELECT r.id, r.name, r.match_field, r.match_type, r.match_value, r.match_field_2, r.enabled,
                      p.name, s.name
               FROM rules r LEFT JOIN subcategories s ON s.id = r.subcategory_id
               LEFT JOIN parent_categories p ON p.id = s.parent_id ORDER BY r.id""").fetchall()
        keys = ("id", "name", "match_field", "match_type", "match_value", "match_field_2", "enabled",
                "category", "subcategory")
        return {"rules": [dict(zip(keys, r)) for r in rows]}

    def rule_matches(rule_id: int) -> dict:
        r = con.execute("SELECT name, match_field, match_type, match_value, match_field_2 FROM rules WHERE id = %s",
                        [rule_id]).fetchone()
        if r is None:
            return {"error": f"no rule {rule_id}"}
        name, field, kind, value, field_2 = r
        if field_2 or field not in tr.TEXT_FIELDS or kind not in tr.TEXT_MATCHES:
            return {"rule": name, "checkable": False,
                    "why": "its condition is on an amount, a second condition, or another field"}
        caught = [p for p in _payments(con) if _text_matches(p.get(field) or "", kind, value)]
        return {"rule": name, "checkable": True, "count": len(caught),
                "payments": [{"id": p["id"], "payee": p["merchant_name"] or p["counterparty_name"],
                              "filed_as": f"{p['category']} › {p['subcategory']}"} for p in caught[:MAX_ROWS]]}

    def find_payments(text: str) -> dict:
        needle = str(text).casefold()
        found = [p for p in _payments(con) if needle in " ".join(
            str(p.get(k) or "") for k in ("merchant_name", "counterparty_name", "description")).casefold()]
        return {"count": len(found), "payments": [
            {"id": p["id"], "payee": p["merchant_name"] or p["counterparty_name"],
             "filed_as": f"{p['category']} › {p['subcategory']}"} for p in found[:MAX_ROWS]]}

    tools = [
        A.tool("list_rules", "Every rule, with what it matches and the category it files into."),
        A.tool("rule_matches", "The payments one rule catches, and how each is filed now.",
               {"rule_id": {"type": "integer"}}, ["rule_id"]),
        A.tool("find_payments", "Payments whose payee or description contains some text, and how each is filed.",
               {"text": {"type": "string"}}, ["text"]),
    ]
    return tools, {"list_rules": list_rules, "rule_matches": rule_matches, "find_payments": find_payments}


RULES_INSTRUCTIONS = PREAMBLE + (
    " Look for rules that would file a payment wrongly: a rule whose matches are mostly filed elsewhere, or two rules "
    "that disagree. Use rule_matches on any rule you're unsure of, and find_payments to see how a payee is filed.")


def review_rules(report: Report, client, con) -> None:
    tools, handlers = rules_tools(con)
    A.run_agent(report, client, "monthly_rules_agent", RULES_INSTRUCTIONS, tools, handlers, model=model())


# ── Taxonomy ──────────────────────────────────────────────────────────────────

def taxonomy_tools(con) -> tuple[list[dict], dict]:
    def category_tree() -> dict:
        roles = tr.full_roles(con)
        rows = con.execute(
            """SELECT p.name, s.name, COUNT(l.txn_id), COUNT(*) FILTER (WHERE l.amount > 0)
               FROM subcategories s JOIN parent_categories p ON p.id = s.parent_id
               LEFT JOIN transaction_lines l ON l.llm_category = p.name AND l.llm_subcategory = s.name
               WHERE s.archived_at IS NULL AND p.archived_at IS NULL
               GROUP BY p.name, s.name ORDER BY p.name, s.name""").fetchall()
        return {"categories": [{"category": p, "subcategory": s, "role": roles.get((p, s), "spend"),
                                "payments": int(n), "money_in": int(n_in)} for p, s, n, n_in in rows]}

    def subcategory_detail(parent: str, subcategory: str) -> dict:
        roles = tr.full_roles(con)
        merchants = con.execute(
            """SELECT COALESCE(merchant_name, counterparty_name), COUNT(*) FROM transactions
               WHERE llm_category = %s AND llm_subcategory = %s
               GROUP BY 1 ORDER BY 2 DESC LIMIT %s""", [parent, subcategory, MAX_ROWS]).fetchall()
        return {"subcategory": f"{parent} › {subcategory}", "role": roles.get((parent, subcategory), "spend"),
                "top_payees": [{"payee": m or "—", "payments": int(n)} for m, n in merchants],
                "rules": [{"name": r["name"], "match": f"{r['match_field']} {r['match_type']} {r['match_value']}"}
                          for r in tr.rules_on(parent, subcategory, con)]}

    tools = [
        A.tool("category_tree", "Every live category and subcategory, with its role and how many payments are in it."),
        A.tool("subcategory_detail", "One subcategory: its role, its biggest payees, and the rules that file into it.",
               {"parent": {"type": "string"}, "subcategory": {"type": "string"}}, ["parent", "subcategory"]),
    ]
    return tools, {"category_tree": category_tree, "subcategory_detail": subcategory_detail}


TAXONOMY_INSTRUCTIONS = PREAMBLE + (
    " Look at the category tree as a whole: whether a subcategory's role fits what passes through it (income that's "
    "really money back, spend that's really money in), and whether two categories should be one. Use "
    "subcategory_detail before you say anything about a single subcategory.")


def review_taxonomy(report: Report, client, con) -> None:
    tools, handlers = taxonomy_tools(con)
    A.run_agent(report, client, "monthly_taxonomy_agent", TAXONOMY_INSTRUCTIONS, tools, handlers, model=model())
