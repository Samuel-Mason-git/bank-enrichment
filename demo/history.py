"""The demo's history: how the invented payments were answered and sorted, and what the app did along the way.

The seed stores the payments; this gives them the trail a real setup builds up, so every page has
something to show:

  - each payment's card being sent, then answered on Telegram (a quick tap or a note), sorted by a
    rule, or left until it timed out, with the classifier filing what a quick tap or rule didn't;
  - the hourly runs (08:00 to 22:00) for the last RUN_DAYS days, the Claude calls each one made and what they cost,
    a couple of runs with problems and the warnings and errors they logged;
  - the last few payments still waiting for an answer (the queue), one held on a second-look card,
    one split shop, a rule suggestion waiting for a decision;
  - the weekly and monthly summaries that would have been sent, the budget alerts, and the monthly
    checks' reports.

The app's own functions write the rows wherever there is one (labels, splits, proposals, summaries
and checks), with the clock set to when each thing happened. Pure invention: no network, no Claude.
"""
import json
import math
import random
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

RUN_DAYS = 90          # runs are kept this long, as clear_old keeps them
WAITING = 3            # the newest payments, still waiting for an answer
QUICK_TAP = 0.62       # of the answered payments: a quick tap ...
NOTE = 0.26            # ... a note (the classifier files it); the rest time out after a day
TIMEOUT = timedelta(hours=24)
RUN_HOURS = range(8, 23)
LONDON = ZoneInfo("Europe/London")

NOTES = {
    ("Food & Drink", "Groceries"): ["weekly shop", "top-up shop", "big shop for the week"],
    ("Food & Drink", "Restaurants"): ["dinner with friends", "birthday meal"],
    ("Food & Drink", "Takeaway"): ["Friday takeaway", "too tired to cook"],
    ("Food & Drink", "Lunches Out"): ["lunch near the office", "team lunch"],
    ("Food & Drink", "Bars & Pubs"): ["drinks after work", "pub quiz"],
    ("Shopping", "Gifts"): ["present for Mum", "wedding gift"],
    ("Shopping", "Clothing"): ["new jeans", "winter coat"],
    ("Entertainment", "Events"): ["gig tickets", "festival day ticket"],
    ("Entertainment", "Hobbies"): ["paint and brushes", "climbing wall"],
    ("Health", "Dental"): ["check-up"],
    ("Transport", "Car Maintenance"): ["MOT and service"],
    ("Transport", "Fuel"): ["filled up the car"],
}
RULES = [  # (name, merchant field, value, context, parent, subcategory)
    ("Morning coffee", "merchant_name", "Morning Brew Co", "", "Food & Drink", "Coffee Shops"),
    ("Rent", "counterparty_name", "Juniper Lettings", "Rent", "Bills & Utilities", "Rent"),
    ("Salary", "counterparty_name", "Lanternworks Ltd", "Salary", "Income", "Salary"),
]
EVERYDAY = {"Food & Drink", "Shopping", "Entertainment", "Transport", "Personal Care & Consumables"}
HELD_NOTE = "cushions and a lamp for the flat"
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-4-6"


@contextmanager
def clock(*modules):
    """Make these modules' `_now()` return a time we choose, as `clock.at = ...`."""
    state = {"at": None}
    saved = [(m, m._now) for m in modules]
    for m in modules:
        m._now = lambda: state["at"]
    try:
        yield state
    finally:
        for m, fn in saved:
            m._now = fn


def _created(item) -> datetime:
    return datetime.fromisoformat(item["payload"]["data"]["created"].replace("Z", "+00:00"))


def _payee(item) -> str:
    data = item["payload"]["data"]
    return (data["merchant"] or data["counterparty"])["name"]


def _runs_then(t: datetime) -> bool:
    """Whether the worker runs in this hour: hourly from 08:00 to 22:00, London time."""
    return t.astimezone(LONDON).hour in RUN_HOURS


def _next_run(t: datetime) -> datetime:
    """The hourly run that picks up something that happened at t."""
    run = t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while not _runs_then(run):
        run += timedelta(hours=1)
    return run


def _answer_delay(rng: random.Random) -> timedelta:
    """How long an answer took: usually minutes, sometimes hours."""
    minutes = rng.lognormvariate(math.log(20), 1.2)
    return timedelta(minutes=min(max(minutes, 1), 14 * 60))


def add_rules(con, ids) -> dict:
    """The demo's rules, keyed by the payee they match."""
    import rule_store
    found = {}
    for name, field, value, context, parent, sub in RULES:
        rule_store.add_rule({"name": name, "match_field": field, "match_type": "exact", "match_value": value,
                             "auto_context": context, "auto_skip": False, "subcategory_id": ids[(parent, sub)]})
        rule_id = con.execute("SELECT MAX(id) FROM rules").fetchone()[0]
        found[value] = (rule_id, context, parent, sub)
    return found


def answer_and_file(con, payments: list[dict], now: datetime, ids: dict) -> dict:
    """Each payment's card, its answer and its label, at the times they'd have happened. Returns what the
    runs need: the classifier's labels by the run that made them, and the payments left waiting."""
    import payment_store
    rng = random.Random(7)
    rules = add_rules(con, ids)
    ordered = sorted(payments, key=_created)
    everyday = [p for p in ordered if _payee(p) not in rules and p["parent"] in EVERYDAY]
    waiting = {p["payload"]["data"]["id"] for p in everyday[-WAITING:]}
    by_run: dict[datetime, list[tuple[str, str]]] = {}
    seen: dict[tuple[str, str], int] = {}
    held = _held_payment(ordered, waiting)

    def event(txn, source, at, context=None):
        con.execute("INSERT INTO context_events (txn_id, user_context, source, set_at) VALUES (%s, %s, %s, %s)",
                    [txn, context, source, at])

    with clock(payment_store) as c:
        for item in ordered:
            txn, created, pair = item["payload"]["data"]["id"], _created(item), (item["parent"], item["subcategory"])
            payee = _payee(item)
            if payee in rules:
                rule_id, context, *_ = rules[payee]
                con.execute("""INSERT INTO context_events (txn_id, user_context, source, rule_id, set_at)
                               VALUES (%s, %s, 'rule', %s, %s)""", [txn, context or None, rule_id, created])
                c["at"] = created
                payment_store.update_classification(txn, *pair, None, "rule")
                con.execute("""UPDATE label_events SET rule_id = %s
                               WHERE event_id = (SELECT MAX(event_id) FROM label_events WHERE txn_id = %s)""",
                            [rule_id, txn])
                continue
            event(txn, "request", created + timedelta(minutes=1))
            if txn in waiting:
                if created < now - timedelta(hours=4):
                    event(txn, "request", created + timedelta(hours=4))   # the nudge
                continue
            if txn == held:          # a note the second look reads as homeware: held on a card, not filed
                event(txn, "telegram", created + timedelta(minutes=9), HELD_NOTE)
                continue
            seen[pair] = seen.get(pair, 0) + 1
            notes = NOTES.get(pair)
            r = rng.random()
            delay = _answer_delay(rng)
            if created + delay > now:      # not answered yet: still in the queue
                continue
            if r < QUICK_TAP or not notes and r < QUICK_TAP + NOTE:
                answered = created + delay
                event(txn, "telegram", answered, f"{pair[0]} - {pair[1]}")
                c["at"] = answered
                payment_store.update_classification(txn, *pair, None, "quick-tap")
                continue
            if r < QUICK_TAP + NOTE:
                answered = created + delay
                event(txn, "telegram", answered, notes[seen[pair] % len(notes)])
            else:
                if created + TIMEOUT > now:
                    continue
                event(txn, "request", created + timedelta(hours=4))
                answered = created + TIMEOUT
                event(txn, "timeout", answered)
            run = _next_run(answered)
            if run > now:          # the next run hasn't happened yet: waiting for the classifier
                continue
            model = HAIKU if rng.random() < 0.6 else SONNET
            c["at"] = run + timedelta(seconds=40)
            payment_store.update_classification(txn, *pair, round(rng.uniform(0.82, 0.99), 4), model)
            by_run.setdefault(run, []).append((txn, model))
    return {"by_run": by_run, "held": held, "waiting": waiting}


def _held_payment(ordered: list[dict], waiting: set[str]) -> str:
    """The payment the second look questioned: the newest General Retail one not still waiting for an answer."""
    for item in reversed(ordered):
        if (item["parent"], item["subcategory"]) == ("Shopping", "General Retail") \
                and item["payload"]["data"]["id"] not in waiting:
            return item["payload"]["data"]["id"]
    raise ValueError("the demo payments have no General Retail payment to hold")


def _prompt_fn(job):
    """The function that builds each job's prompt, so calls carry the version a real one would."""
    import llm_labelling
    import placement_judge
    return {"match_existing": llm_labelling._pass0_prompt, "classify_parents": llm_labelling._pass1_prompt,
            "classify_subcategories": llm_labelling._pass2_prompt,
            "placement_judge": placement_judge.build_prompt}[job]


def _call(con, run_id, at, job, model, txn_ids, rng, error=None):
    import llm_calls
    fn = _prompt_fn(job)
    # Straight into this database: llm_calls._store_version skips versions this process stored elsewhere.
    version, source = llm_calls._version_and_source(fn)
    if source is not None:
        con.execute("INSERT INTO prompt_versions (prompt_version, source) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    [version, source])
    n = max(len(txn_ids), 1)
    tokens = {"input": 900 + 260 * n, "cache_write_5m": 0, "cache_write_1h": 0,
              "cache_read": 3800 if model == SONNET else 0, "output": 120 + 90 * n}
    cost = llm_calls.cost(llm_calls.prices_for(model, at.date()), tokens)
    con.execute(
        """INSERT INTO llm_calls (started_at, duration_ms, run_id, job, prompt_version, model, input_tokens, cache_write_5m_tokens,
               cache_write_1h_tokens, cache_read_tokens, output_tokens, cost_usd, txn_ids, error, parsed, answered,
               expected, stop_reason)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 0, 0, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        [at, rng.randint(1800, 9000), run_id, job, version, model, tokens["input"], tokens["cache_read"], tokens["output"],
         0 if error else cost, json.dumps(txn_ids), error, None if error else True,
         None if error else len(txn_ids), len(txn_ids), None if error else "end_turn"])
    return 0 if error else cost


def runs(con, now: datetime, by_run: dict) -> None:
    """The hourly runs of the last RUN_DAYS days, each with the Claude calls it made and the judge's
    verdicts, and a few that had problems."""
    rng = random.Random(11)
    first = (now - timedelta(days=RUN_DAYS)).replace(minute=0, second=0, microsecond=0)
    hours = int((now - first).total_seconds() // 3600)
    daytime = [h for h in range(hours) if _runs_then(first + timedelta(hours=h))]
    # The skipped run and the failed ones are hours the classifier labelled nothing in, since a skipped run
    # makes no calls and a failed one leaves its payments for the next.
    quiet = [h for h in daytime if first + timedelta(hours=h) not in by_run]
    skipped_hour, *problems = rng.sample(quiet, 4)
    problem_hours = set(problems)
    for h in range(hours + 1):
        start = first + timedelta(hours=h)
        if start > now:
            break
        if not _runs_then(start):
            continue
        if h == skipped_hour:
            con.execute("INSERT INTO runs (started_at, finished_at, status) VALUES (%s, %s, 'skipped')",
                        [start, start])
            continue
        labelled = by_run.get(start, [])
        run_id = con.execute("INSERT INTO runs (started_at, status) VALUES (%s, 'running') RETURNING run_id",
                             [start]).fetchone()[0]
        summary, spent, calls = {}, 0.0, 0
        at = start + timedelta(seconds=5)
        if labelled:
            sonnet = [t for t, m in labelled if m == SONNET]
            spent += _call(con, run_id, at, "match_existing", HAIKU, [t for t, _ in labelled], rng)
            calls += 1
            if sonnet:
                spent += _call(con, run_id, at, "classify_parents", SONNET, sonnet, rng)
                spent += _call(con, run_id, at, "classify_subcategories", SONNET, sonnet, rng)
                calls += 2
            spent += _call(con, run_id, at, "placement_judge", HAIKU, [t for t, _ in labelled], rng)
            calls += 1
            for t, _ in labelled:
                con.execute("""INSERT INTO judge_reviews (txn_id, merchant_key, category, subcategory, outcome, reviewed_at)
                               SELECT id, NULL, llm_category, llm_subcategory, 'approved', %s FROM transactions WHERE id = %s""",
                            [start + timedelta(seconds=50), t])
            summary["labelled_llm"] = len(labelled)
        status = "ok"
        if h in problem_hours:
            _call(con, run_id, at, "classify_parents", SONNET, [], rng, error="overloaded_error: Overloaded (529)")
            calls += 1
            con.execute("""INSERT INTO log_events (logged_at, service, level, logger, message)
                           VALUES (%s, 'worker', 'ERROR', 'llm_labelling', %s)""",
                        [start + timedelta(seconds=20),
                         "Claude was overloaded (529) after 3 tries: the classifier step stopped; "
                         "its payments are tried again next run"])
            summary["errors"] = 1
            status = "problems"
        if calls:
            summary["llm_calls"] = calls
            summary["llm_cost_usd"] = round(spent, 4)
        steps = {"quick_taps": round(rng.uniform(0.02, 0.2), 2), "category_decisions": 0.01,
                 "classifier": round(rng.uniform(3, 14), 2) if labelled else 0.01,
                 "taxonomy_review": 0.01, "monthly_checks": 0.01}
        con.execute("UPDATE runs SET finished_at = %s, status = %s, summary = %s, steps = %s, memory = %s WHERE run_id = %s",
                    [start + timedelta(seconds=sum(steps.values()) + 4), status, json.dumps(summary),
                     json.dumps(steps), json.dumps({"current_mb": rng.randint(150, 210), "peak_mb": 260,
                                                    "limit_mb": 512}), run_id])
    con.execute("""UPDATE prompt_versions v SET first_used_at = c.first FROM (
                       SELECT prompt_version, MIN(started_at) AS first FROM llm_calls GROUP BY 1) c
                   WHERE c.prompt_version = v.prompt_version""")
    for _ in range(4):   # the odd warning from the server
        at = first + timedelta(hours=rng.randrange(hours), minutes=rng.randrange(60))
        con.execute("""INSERT INTO log_events (logged_at, service, level, logger, message)
                       VALUES (%s, 'server', 'WARNING', 'telegram', %s)""",
                    [at, "Telegram took more than 5s to answer; the card was sent on the second try"])


def held_card(con, held: str, now: datetime) -> None:
    """The second look questioning one payment's place, on a card waiting for a tap."""
    import category_proposals
    row = con.execute("SELECT created_at FROM transactions WHERE id = %s", [held]).fetchone()
    at = _next_run(row[0] + timedelta(minutes=9)) + timedelta(seconds=50)
    options = [
        {"parent_name": "Shopping", "subcategory_name": "Home Goods", "parent_is_new": False,
         "rationale": "Second look: this shop sells homeware, and the note says it was things for the flat.",
         "judge": True},
        {"parent_name": "Shopping", "subcategory_name": "General Retail", "parent_is_new": False,
         "rationale": "Keep it where it was.", "judge": True, "is_original": True},
    ]
    with clock(category_proposals) as c:
        c["at"] = at
        pid, _ = category_proposals.register_group(options, [held])
    con.execute("UPDATE category_proposals SET sent_at = %s WHERE id = %s", [at + timedelta(seconds=30), pid])
    con.execute("""INSERT INTO judge_reviews (txn_id, merchant_key, category, subcategory, outcome, reviewed_at)
                   VALUES (%s, NULL, 'Shopping', 'General Retail', 'held', %s)""", [held, at])


def split_shop(con, ids: dict) -> None:
    """The newest big supermarket shop, split between food and things for the flat."""
    import splits
    row = con.execute("""SELECT id, -amount_pence, set_at FROM (
                             SELECT t.id, (r.payload->'data'->>'amount')::int AS amount_pence, e.set_at
                             FROM transactions t JOIN transactions_raw r ON r.id = t.id
                             JOIN context_events e ON e.txn_id = t.id AND e.source = 'telegram'
                             WHERE t.llm_subcategory = 'Groceries' AND (r.payload->'data'->>'amount')::int < -6000) x
                         ORDER BY set_at DESC LIMIT 1""").fetchone()
    if row is None:
        raise ValueError("the demo payments have no shop over £60 to split")
    txn, pence, _ = row
    household = pence // 4
    food, home = ids[("Food & Drink", "Groceries")], ids[("Shopping", "Home Goods")]
    splits.save(con, txn, [
        {"parent_id": food[0], "subcategory_id": food[1], "pence": pence - household, "context": "food for the week"},
        {"parent_id": home[0], "subcategory_id": home[1], "pence": household, "context": "bin bags and a lamp"},
    ], "telegram")


def rule_suggestion(con, now: datetime) -> None:
    """A rule the classifier thinks worth having, waiting for a yes or no."""
    n = con.execute("SELECT COUNT(*) FROM transactions WHERE merchant_name = 'Fresh Market'").fetchone()[0]
    at = now - timedelta(days=2, hours=3)
    con.execute("""INSERT INTO rule_suggestions (id, match_field, match_value, category, subcategory, txn_count,
                       auto_context, llm_reasoning, status, proposed_at, sent_at)
                   VALUES (1, 'merchant_name', 'Fresh Market', 'Food & Drink', 'Groceries', %s, '', %s,
                           'pending', %s, %s)""",
                [n, f"All {n} Fresh Market payments were food shopping, filed under Groceries every time.", at,
                 at + timedelta(seconds=20)])


def summaries(con, today: date) -> None:
    """The weekly and monthly summaries that would have gone out, with the app's own figures."""
    import monthly_summary
    import weekly_summary
    first = con.execute("SELECT MIN(created_at)::date FROM transactions").fetchone()[0]
    monday = first + timedelta(days=(7 - first.weekday()) % 7)
    while monday + timedelta(days=6) < today:
        key = weekly_summary._week_key(monday)
        s = weekly_summary.get_week_stats(key)
        _summary(con, "week", key, s, monday + timedelta(days=7, hours=8))
        monday += timedelta(days=7)
    month = first.replace(day=1)
    while month < today.replace(day=1):
        nxt = (month + timedelta(days=32)).replace(day=1)
        key = month.strftime("%Y-%m")
        _summary(con, "month", key, monthly_summary.get_month_stats(key), nxt)
        month = nxt


def _summary(con, period, key, s, sent: date | datetime) -> None:
    at = sent if isinstance(sent, datetime) else datetime(sent.year, sent.month, sent.day, 8, tzinfo=timezone.utc)
    con.execute("""INSERT INTO summaries (period, period_key, total_spend, total_income, net, total_invested,
                       total_saved, sent_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                [period, key, s["total_spend"], s["total_income"], s["net"], s["total_invested"],
                 s["total_saved"], at])


def budget_alerts(con, now: datetime, budgets: dict[str, float]) -> None:
    """The near and over alerts each budget would have sent, month by month."""
    import budgets as bg
    first = con.execute("SELECT MIN(created_at)::date FROM transactions").fetchone()[0].replace(day=1)
    spend = bg.spend_by_month(first, bg.month_end(now.date()), con)
    parents = dict(con.execute("SELECT name, id FROM parent_categories").fetchall())
    for (month, name), spent in spend.items():
        if name not in budgets:
            continue
        share = float(spent) / budgets[name]
        for kind, line, day in (("near", 0.8, 18), ("over", 1.0, 26)):
            if share >= line:
                sent = datetime(month.year, month.month, min(day, 28), 13, tzinfo=timezone.utc)
                con.execute("INSERT INTO budget_alerts (parent_id, month, kind, sent_at) VALUES (%s, %s, %s, %s)",
                            [parents[name], month, kind, min(sent, now)])


def checks(con, now: datetime) -> None:
    """The monthly checks that don't need Claude, run the way the worker runs them."""
    from monthly_checks import figures, health, report, rules, taxonomy
    at = now - timedelta(days=now.day - 1)
    for r in (health.run(con, now), figures.run(con), rules.run(con), taxonomy.run(con)):
        report.store(con, r, at.replace(hour=7, minute=0))


def backdate_settings(con, first: datetime) -> None:
    """The categories, roles and rules as set up the day the history starts, not today."""
    con.execute("UPDATE settings_changes SET changed_at = %s WHERE changed_at > %s",
                [first.replace(hour=9), first])
