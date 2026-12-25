"""The finance agent's tools: each one the agent can call, its JSON definition, and running one by name. Every tool reads through the agent's own connection (agent_sql)."""
import logging
import re
import agent_sql
from agent_sql import MAX_RESULT_CHARS, ToolError, _clean, _date, _json, _plain, _q, agent_con

log = logging.getLogger("finance_agent")  # the same name the agent logged under, so its log is unchanged


MAX_GROUPS = 60
MAX_TRANSACTIONS = 100
_METRICS = """
    COALESCE(-SUM(amount) FILTER (WHERE role = 'spend' AND amount < 0), 0)                          AS spend,
    COALESCE(SUM(amount) FILTER (WHERE role = 'income' AND amount > 0), 0)                          AS income,
    COALESCE(-SUM(amount) FILTER (WHERE role = 'investment'), 0)                                    AS invested,
    COALESCE(-SUM(amount) FILTER (WHERE role = 'saving'), 0)                                        AS saved,
    COALESCE(-SUM(amount) FILTER (WHERE role IN ('transfer', 'excluded') AND amount < 0), 0)        AS transferred_out,
    COALESCE(SUM(amount) FILTER (WHERE role IN ('transfer', 'excluded') AND amount > 0), 0)         AS transferred_in,
    COUNT(*)                                                                                        AS transactions"""
_PAYEE = "COALESCE(NULLIF(merchant_name, ''), NULLIF(counterparty_name, ''), description)"
_GROUPS = {
    "none": [],
    "category": [("COALESCE(llm_category, 'Unclassified')", "category")],
    "subcategory": [("COALESCE(llm_category, 'Unclassified')", "category"),
                    ("COALESCE(llm_subcategory, '-')", "subcategory")],
    "month": [("to_char(created_at, 'YYYY-MM')", "month")],
    "merchant": [(_PAYEE, "merchant")],
}
def _filters(args: dict) -> tuple[list[str], list]:
    """WHERE clauses shared by get_totals and find_transactions. Skipped
    transactions are left out, as the dashboard does by default."""
    where, params = ["NOT skipped"], []
    d_from, d_to = _date(args.get("date_from"), "date_from"), _date(args.get("date_to"), "date_to")
    if d_from:
        where.append("created_at >= %s")
        params.append(d_from)
    if d_to:
        where.append("created_at < %s::date + 1")
        params.append(d_to)
    if args.get("category"):
        where.append("lower(llm_category) = lower(%s)")
        params.append(args["category"])
    if args.get("subcategory"):
        where.append("lower(llm_subcategory) = lower(%s)")
        params.append(args["subcategory"])
    if args.get("text"):
        where.append("(merchant_name ILIKE %s OR counterparty_name ILIKE %s OR description ILIKE %s OR user_context ILIKE %s)")
        params.extend([f"%{args['text']}%"] * 4)
    return where, params
def get_totals(args: dict) -> dict:
    group_by = args.get("group_by") or "none"
    if group_by not in _GROUPS:
        raise ToolError(f"group_by must be one of {', '.join(_GROUPS)}")
    where, params = _filters(args)
    cols = _GROUPS[group_by]
    select = ", ".join(f"{expr} AS {alias}" for expr, alias in cols)
    sql = f"SELECT {select + ',' if select else ''} {_METRICS} FROM transaction_lines WHERE {' AND '.join(where)}"
    if cols:
        sql += f" GROUP BY {', '.join(str(i + 1) for i in range(len(cols)))}"
        # Wrapped so ORDER BY can use the metric names inside an expression.
        sql = f"SELECT * FROM ({sql}) g " + (
            "ORDER BY 1" if group_by == "month" else
            "ORDER BY GREATEST(spend, income, ABS(invested), ABS(saved), transferred_out, transferred_in) DESC")
    rows = _q(sql, params)
    result = {"period": {"from": args.get("date_from") or "all time", "to": args.get("date_to") or "today"}}
    if not cols:
        result["totals"] = _clean(rows[0])
        return result
    result["groups"] = [_clean(r) for r in rows[:MAX_GROUPS]]
    if len(rows) > MAX_GROUPS:
        result["note"] = f"{len(rows) - MAX_GROUPS} smaller group(s) left out"
    return result
def find_transactions(args: dict) -> dict:
    where, params = _filters(args)
    direction = args.get("direction")
    if direction == "out":
        where.append("amount < 0")
    elif direction == "in":
        where.append("amount > 0")
    elif direction:
        raise ToolError("direction must be 'in' or 'out'")
    for key, op in (("min_amount", ">="), ("max_amount", "<=")):
        if args.get(key) is not None:
            where.append(f"ABS(amount) {op} %s")
            params.append(float(args[key]))
    sort = {"newest": "created_at DESC", "oldest": "created_at ASC",
            "largest": "ABS(amount) DESC, created_at ASC, id"}.get(args.get("sort") or "newest")
    if sort is None:
        raise ToolError("sort must be newest, oldest or largest")
    limit = max(1, min(int(args.get("limit") or 25), MAX_TRANSACTIONS))
    clause = " AND ".join(where)

    summary = _q(
        f"""SELECT COUNT(*) AS matches,
                   COALESCE(-SUM(amount) FILTER (WHERE amount < 0), 0) AS money_out,
                   COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0) AS money_in
            FROM transaction_roles WHERE {clause}""", params)[0]
    rows = _q(
        f"""SELECT id, created_at::date AS date, amount, {_PAYEE} AS payee, description,
                   user_context AS context, llm_category AS category, llm_subcategory AS subcategory, role
            FROM transaction_roles WHERE {clause} ORDER BY {sort} LIMIT %s""", params + [limit])
    out = {"matches": summary["matches"], "money_out": _plain(summary["money_out"]),
           "money_in": _plain(summary["money_in"]), "transactions": [_clean(r) for r in rows]}
    if summary["matches"] > len(rows):
        out["note"] = f"showing {len(rows)} of {summary['matches']}; money_out/money_in cover all of them"
    return out
def list_subscriptions(args: dict) -> dict:
    monthly_factor = {"weekly": 52 / 12, "fortnightly": 26 / 12, "monthly": 1, "annual": 1 / 12}
    subs = _q("""SELECT name, merchant_name, match_field, match_type, amount, frequency, active FROM subscriptions
               ORDER BY active DESC, name""")
    for s in subs:
        s["per_month"] = float(s["amount"]) * monthly_factor[s["frequency"]]
    active = [s for s in subs if s["active"]]
    per_month = sum(s["per_month"] for s in active)
    return {"active_per_month": _plain(per_month), "active_per_year": _plain(per_month * 12),
            "subscriptions": [{**_clean(s), "active": s["active"]} for s in subs]}
def list_categories(args: dict) -> dict:
    """Read from the granted tables only (the agent can't see label_events)."""
    counts: dict[tuple, int] = {}
    for r in _q("""SELECT parent_id, subcategory_id, COUNT(*) AS n FROM transaction_lines
                   WHERE parent_id IS NOT NULL AND NOT skipped GROUP BY 1, 2"""):
        counts[(r["parent_id"], r["subcategory_id"])] = r["n"]
    rows = _q("""SELECT p.id AS parent_id, p.name AS parent,
                        COALESCE(pr.role, default_role_for_parent(p.name), 'spend') AS parent_role,
                        s.id AS sub_id, s.name AS sub, sr.role AS sub_role
                 FROM parent_categories p
                 LEFT JOIN subcategories s ON s.parent_id = p.id AND s.archived_at IS NULL
                 LEFT JOIN category_roles pr ON pr.parent_id = p.id AND pr.subcategory_id IS NULL
                 LEFT JOIN category_roles sr ON sr.subcategory_id = s.id
                 WHERE p.archived_at IS NULL
                 ORDER BY p.name, s.name""")
    cats: dict[str, dict] = {}
    for r in rows:
        cat = cats.setdefault(r["parent"], {
            "name": r["parent"], "role": r["parent_role"],
            "transactions": sum(n for (pid, _), n in counts.items() if pid == r["parent_id"]),
            "subcategories": []})
        if r["sub"]:
            cat["subcategories"].append({"name": r["sub"], "transactions": counts.get((r["parent_id"], r["sub_id"]), 0),
                                         **({"role": r["sub_role"]} if r["sub_role"] else {})})
    for cat in cats.values():
        cat["subcategories"].sort(key=lambda sub: -sub["transactions"])
    return {"categories": sorted(cats.values(), key=lambda c: -c["transactions"])}
_SQL_START = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
def run_sql(args: dict) -> dict:
    query = (args.get("query") or "").strip().rstrip(";").strip()
    if not _SQL_START.match(query):
        raise ToolError("Only a single SELECT (or WITH ... SELECT) query is allowed.")
    if ";" in query:
        raise ToolError("One statement only: no semicolons inside the query.")
    con = agent_con()
    try:
        # Read-only whatever the query says, and given up on after the timeout.
        with con.transaction():
            con.execute("SET TRANSACTION READ ONLY")
            con.execute(f"SET LOCAL statement_timeout = {int(agent_sql.SQL_TIMEOUT_MS)}")
            cur = con.execute(query)
            cols = [c.name for c in cur.description] if cur.description else []
            rows = cur.fetchmany(agent_sql.SQL_MAX_ROWS + 1)
    except Exception as e:
        raise ToolError(f"{type(e).__name__}: {str(e).strip()[:500]}")
    out = {"columns": cols, "rows": [[_plain(v) for v in r] for r in rows[:agent_sql.SQL_MAX_ROWS]]}
    if len(rows) > agent_sql.SQL_MAX_ROWS:
        out["note"] = f"cut at {agent_sql.SQL_MAX_ROWS} rows: aggregate in SQL instead of listing"
    return out
CHART_METRICS = ("spend", "income", "invested", "saved", "transferred_out", "transferred_in")
CHART_GROUPS = ("category", "subcategory", "month", "merchant")
CHART_MAX_BARS = 25
def build_chart(args: dict) -> dict:
    metric, group_by = args.get("metric"), args.get("group_by")
    if metric not in CHART_METRICS:
        raise ToolError(f"metric must be one of {', '.join(CHART_METRICS)}")
    if group_by not in CHART_GROUPS:
        raise ToolError(f"group_by must be one of {', '.join(CHART_GROUPS)}")
    kind = args.get("kind") or ("line" if group_by == "month" else "bar")
    if kind not in ("bar", "line"):
        raise ToolError("kind must be bar or line")
    top_n = max(1, min(int(args.get("top_n") or 12), CHART_MAX_BARS))
    filters = {k: args[k] for k in ("date_from", "date_to", "category", "subcategory", "text") if args.get(k)}
    rows = get_totals({**filters, "group_by": group_by})["groups"]

    def label(r):
        if group_by == "subcategory":
            return r["subcategory"] if args.get("category") else f"{r['category']} › {r['subcategory']}"
        return str(r[group_by])

    points = [{"label": label(r), "value": float(r.get(metric, 0))} for r in rows]
    if group_by != "month":
        points = sorted((p for p in points if p["value"]), key=lambda p: -p["value"])
        if len(points) > top_n:
            rest = points[top_n:]
            points = points[:top_n] + [{"label": f"Everything else ({len(rest)})",
                                        "value": round(sum(p["value"] for p in rest), 2)}]
    if not any(p["value"] for p in points):
        raise ToolError(f"Nothing to chart: no {metric} for that period and filter.")
    return {"kind": kind, "title": str(args.get("title") or "").strip()[:80] or f"{metric.title()} by {group_by}",
            "metric": metric, "group_by": group_by,
            "period": {"from": args.get("date_from") or "all time", "to": args.get("date_to") or "today"},
            "points": points}
def chart_summary(chart: dict) -> dict:
    """What the model is told: the chart is on screen, and its shape."""
    biggest = max(chart["points"], key=lambda p: p["value"])
    return {"chart_shown": True, "points": len(chart["points"]),
            "total": round(sum(p["value"] for p in chart["points"]), 2),
            "largest": [biggest["label"], biggest["value"]]}
def get_budgets(args: dict) -> dict:
    import budgets as bg
    month = _date(args.get("month"), "month")
    mb = bg.month_budgets(month=month, con=agent_con())
    out = {"month": mb.month.strftime("%B %Y"), "day": mb.day, "days_in_month": mb.days,
           "share_of_month_gone": round(mb.pace, 2),
           "budgets": [{"category": st.category, "budget": st.budget, "spent": st.spent, "left": st.left,
                        "used": f"{st.used:.0%}", "projected_month_end": st.projected,
                        "fixed_costs_paid": st.fixed_paid, "still_due": st.due, "free_after_due": st.free,
                        "status": st.state, "note": st.note} for st in mb.statuses],
           "no_budget": [_clean({"category": u["category"], "spent": u["spent"], "suggested": u["suggested"]})
                         for u in mb.unbudgeted]}
    if mb.statuses:
        out["totals"] = {"budgeted": mb.budgeted, "spent": mb.spent, "projected_month_end": mb.projected}
    elif mb.month < bg.month_start(bg.today_london()):
        out["note"] = (f"There were no budgets in {out['month']}. This month may have some: call again without a "
                       "month to see.")
    else:
        out["note"] = "No budgets are set yet. The user sets them on the Budget page, or confirms one you propose."
    return out
def build_proposal(args: dict) -> dict:
    """A budget proposal, checked as setting it would be; nothing is written."""
    import budgets as bg
    try:
        category = bg.find_spend_category(args.get("category") or "", con=agent_con())
        amount = bg.check_amount(args.get("monthly_amount"))
    except bg.BudgetError as e:
        raise ToolError(str(e))
    return {"parent_id": category["id"], "category": category["name"], "amount": amount,
            "current": bg.current_budget(category["id"], con=agent_con()),
            "reason": str(args.get("reason") or "").strip()[:300]}
TOOL_FUNCTIONS = {
    "get_totals": get_totals,
    "find_transactions": find_transactions,
    "list_subscriptions": list_subscriptions,
    "list_categories": list_categories,
    "run_sql": run_sql,
    "get_budgets": get_budgets,
}
TOOL_LABELS = {
    "get_totals": "Adding up totals",
    "find_transactions": "Looking through transactions",
    "list_subscriptions": "Checking subscriptions",
    "list_categories": "Reading your categories",
    "run_sql": "Running a query",
    "show_chart": "Drawing a chart",
    "get_budgets": "Checking your budgets",
    "propose_budget": "Suggesting a budget",
}
_PERIOD = {
    "date_from": {"type": "string", "description": "First day included, YYYY-MM-DD. Omit for all time."},
    "date_to": {"type": "string", "description": "Last day included, YYYY-MM-DD. Omit for up to today."},
    "category": {"type": "string", "description": "Only this parent category (exact name from list_categories)."},
    "subcategory": {"type": "string", "description": "Only this subcategory (exact name from list_categories)."},
    "text": {"type": "string", "description": "Only transactions whose merchant, payee, description or the user's note contains this."},
}
TOOLS = [
    {
        "name": "get_totals",
        "description": (
            "Money totals for a period, optionally grouped -- the way to answer 'how much'. Counts exactly as the "
            "dashboard does: spend = outgoing spend-role money; income = incoming income-role money; invested / "
            "saved = net money into investments / savings; transferred_out / transferred_in = transfers and "
            "excluded items (e.g. refunds, moves between own accounts), never counted as spend or income. "
            "Zero figures are left out of each row. Call it twice to compare two periods."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                **_PERIOD,
                "group_by": {"type": "string", "enum": list(_GROUPS),
                             "description": "Split the totals by category, subcategory, month or merchant (default none)."},
            },
        },
    },
    {
        "name": "find_transactions",
        "description": (
            "Individual transactions matching filters, with how many matched and their money in/out in total "
            "(covering every match, not only the ones listed). Amounts are negative for money out. Use it for "
            "'when did I last...', 'show me...', or to see what makes up a total."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                **_PERIOD,
                "direction": {"type": "string", "enum": ["in", "out"]},
                "min_amount": {"type": "number", "description": "Smallest size in £, ignoring direction."},
                "max_amount": {"type": "number", "description": "Largest size in £, ignoring direction."},
                "sort": {"type": "string", "enum": ["newest", "oldest", "largest"]},
                "limit": {"type": "integer", "description": f"How many to list (default 25, at most {MAX_TRANSACTIONS})."},
            },
        },
    },
    {
        "name": "list_subscriptions",
        "description": "The user's confirmed subscriptions: amount, how often, whether active, and the active ones' cost per month and year.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_categories",
        "description": (
            "Every category and subcategory with its role (spend, income, investment, saving, transfer, excluded) "
            "and how many transactions it holds. Use it to turn the user's words ('eating out', 'bills') into "
            "the exact category names the other tools filter on."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "run_sql",
        "description": (
            "Last resort, for questions the other tools can't answer: one read-only PostgreSQL SELECT, "
            f"{agent_sql.SQL_TIMEOUT_MS // 1000}s timeout, at most {agent_sql.SQL_MAX_ROWS} rows -- aggregate in SQL rather than listing rows. "
            "Query the view transaction_lines for totals by category: one row per part of a payment (a split payment "
            "has one row per part; an unsplit payment has one row). Columns: txn_id, amount (NUMERIC £, negative = money "
            "out), created_at (London time, no zone), description, merchant_name, counterparty_name, user_context (the "
            "user's own note), llm_category (parent category), llm_subcategory, role (spend | income | investment | "
            "saving | transfer | excluded), skipped (BOOLEAN). For a list of whole payments, query transaction_roles "
            "instead: id, amount (NUMERIC £, negative = money out), created_at (London "
            "time, no zone), description, merchant_name, counterparty_name, user_context (the user's own note), "
            "monzo_category, llm_category (parent category), llm_subcategory, role (spend | income | investment | "
            "saving | transfer | excluded), skipped (BOOLEAN: leave skipped rows out, as the dashboard does). "
            "Totals must follow the role rules in get_totals' description -- never sum transfers into spend. "
            "The only other tables it can read: subscriptions (name, merchant_name, match_field, match_type, amount, frequency, active), "
            "parent_categories, subcategories, category_roles, budgets (parent_id, monthly_amount: today's only) and "
            "budget_history (change_id, changed_at, month, parent_id, monthly_amount: every budget change, NULL = "
            "removed; a past month's budget for a category is its row with the latest change_id where month <= that "
            "month)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The SELECT statement."}},
            "required": ["query"],
        },
    },
]
BUDGET_TOOLS = [
    {
        "name": "get_budgets",
        "description": (
            "The user's monthly budgets (one per spending parent category) for a month, default this one (a past "
            "month has the budgets it had then): each budget, spent so far, left, used %, where it's heading by month end at the rate so far, and a status "
            "(ok, pace = heading more than 10% over, near = 80% used, over = spent plus subscriptions still due "
            "exceeds it; near and pace are judged on what is left after fixed costs). Spent counts as the dashboard counts "
            "spend. Also lists, as no_budget, spending categories with no budget in that month (a past month's "
            "may have one now), with a suggested amount (the average of the three full months before it). Use it for 'am I on track', 'what's left for…', 'how are my budgets'."
        ),
        "input_schema": {"type": "object", "properties": {
            "month": {"type": "string", "description": "Any date in the month, YYYY-MM-DD. Omit for this month."}}},
    },
    {
        "name": "propose_budget",
        "description": (
            "Propose setting (or changing) one category's monthly budget. This changes nothing by itself: the "
            "user sees your proposal with a button and decides. Only when the user asks for a budget or asks "
            "what one should be, and only for a spending parent category (exact name from list_categories or "
            "get_budgets). Base the amount on their actual spending (get_budgets' suggestion, or totals), and "
            "say in your answer that it's waiting for them to confirm. One call per category."
        ),
        "input_schema": {"type": "object", "properties": {
            "category": {"type": "string", "description": "The parent category, exactly as named."},
            "monthly_amount": {"type": "number", "description": "The monthly budget in £ (1 to 100,000)."},
            "reason": {"type": "string", "description": "One short sentence: why this amount."}},
            "required": ["category", "monthly_amount"]},
    },
]
CHART_TOOL = {
    "name": "show_chart",
    "description": (
        "Show the user a chart under your answer -- only when one genuinely helps: several categories, "
        "merchants or months side by side. Don't chart a single figure. You choose what to plot; the "
        "figures are fetched from the data by the same rules as get_totals, so you never type them. "
        "Months come out in order as a line; anything else as bars, biggest first, the smallest "
        "folded into 'Everything else'. Still give the key figures in words."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A short title, e.g. 'Spending by category, October 2026'."},
            "metric": {"type": "string", "enum": list(CHART_METRICS)},
            "group_by": {"type": "string", "enum": list(CHART_GROUPS)},
            "kind": {"type": "string", "enum": ["bar", "line"], "description": "Default: line for months, bar otherwise."},
            "top_n": {"type": "integer", "description": f"Bars to show before 'Everything else' (default 12, at most {CHART_MAX_BARS})."},
            **_PERIOD,
        },
        "required": ["title", "metric", "group_by"],
    },
}
def run_tool(name: str, args: dict) -> tuple[str, bool]:
    """(result text, is_error). A bad call comes back as an error the model
    can read and correct, never as an exception out of the loop."""
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return f"No tool called {name!r}.", True
    try:
        return _json(fn(args or {})), False
    except ToolError as e:
        return str(e), True
    except Exception as e:
        log.exception(f"finance agent tool {name} failed")
        return f"The tool failed: {type(e).__name__}: {e}"[:500], True
