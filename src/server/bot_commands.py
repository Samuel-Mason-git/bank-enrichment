"""The bot's quick look-up commands, answered from the data the app already keeps:

    /upcoming [days]           subscriptions and set payments due soon (30 days unless you say)
    /payday                    the next payday, and what usually goes out before it
    /subs                      active subscriptions and what they cost a month, with a button to switch one off
    /week [last]               this week's summary so far (or last week's), with its chart
    /month [last]              this month's summary so far (or last month's), with budgets and a chart
    /year [last]               the year in review so far (or last year's), with a chart of each month
    /spent <what>              a category or merchant: this month, last month, and the latest payments
    /unusual                   payments in the last 30 days far above what that merchant usually costs
    /review                    the oldest payment still waiting for your answer, as its card again
    /setbudget <category> <£>  set a monthly budget, after a tap to confirm (`off` clears it)

main.py hands a message here when `parse` recognises it, in a thread, so the webhook returns at once.
Each command builds a Reply; `send` delivers it. The message text is built by small functions that
take plain values, so they can be tested without a database. Nothing here calls Claude or Monzo.

Button taps (`subend:`, `setbudget:`) come through callbacks.py to `callback`."""
import html
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import alert_settings as AS
import app_settings
import budget_messages
import budgets as bg
import outgoings
from alerts import send_telegram_photo
from database_functions import _rows

log = logging.getLogger(__name__)

PER_MONTH = {"weekly": 52 / 12, "fortnightly": 26 / 12, "monthly": 1, "annual": 1 / 12}
UPCOMING_DAYS, MAX_UPCOMING_DAYS = 30, 90
MAX_LINES = 25            # the most payments or charges listed in one message, so it stays readable
LATEST_PAYMENTS = 5       # the payments /spent lists
UNUSUAL_DAYS = 30
FAILED = "Something went wrong answering that. Try again in a moment."

_COMMAND = re.compile(r"^/(\w+)(?:@\w+)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)


@dataclass
class Reply:
    text: str
    buttons: list[list[tuple[str, str]]] = field(default_factory=list)   # rows of (label, callback data)
    photo: bytes | None = None
    card: tuple[dict, list] | None = None   # a payment card to send after the text: (payload, quick categories)


def _e(text) -> str:
    return html.escape(str(text), quote=False)


def _money(x: float) -> str:
    """£12.50, or £1,250 once it's large enough that pence are noise."""
    return f"£{x:,.0f}" if abs(x) >= 1000 else f"£{x:,.2f}"


def _days(n: int) -> str:
    return f"{n} day{'s' if n != 1 else ''}"


# ── /upcoming ─────────────────────────────────────────────────────────────────

def upcoming_days(arg: str) -> int | None:
    """The window asked for: 30 days unless a number of days (1 to 90) is given; None for anything else."""
    arg = arg.strip().lower().removesuffix("days").removesuffix("d").strip()
    if not arg:
        return UPCOMING_DAYS
    return int(arg) if arg.isdigit() and 1 <= int(arg) <= MAX_UPCOMING_DAYS else None


def upcoming_text(up: outgoings.Upcoming, today: date, days: int, payday: date | None = None) -> str:
    head = f"📅 <b>The next {_days(days)}</b>"
    if not up.charges:
        lines = [f"{head}: nothing expected."]
    else:
        lines = [f"{head}: {_money(up.total)} expected, in {len(up.charges)} "
                 f"charge{'s' if len(up.charges) != 1 else ''}.", ""]
        for c in up.charges[:MAX_LINES]:
            when = f"expected {c.date:%a %d %b}, not in yet" if c.date < today else f"~{c.date:%a %d %b}"
            lines.append(f"{when} · {_e(c.name)} {_money(c.amount)}")
        rest = up.charges[MAX_LINES:]
        if rest:
            lines.append(f"and {len(rest)} more, {_money(sum(c.amount for c in rest))}")
    if payday and today <= payday < today + timedelta(days=days):
        lines += ["", f"💷 Payday ~{payday:%a %d %b} (an estimate)."]
    if up.undated:
        lines += ["", "No payment seen yet, so no date: " + ", ".join(_e(n) for n in up.undated)]
    if up.lapsed:
        lines += ["", "Missed their last two, so not expected: " + ", ".join(_e(n) for n in up.lapsed)]
    lines += ["", "<i>Dates are estimates from each one's last payment. Set them on the Subscriptions page.</i>"]
    return "\n".join(lines)


def _upcoming(today: date, until: date | None = None, days: int = UPCOMING_DAYS) -> outgoings.Upcoming:
    subs, claims = bg.subscription_payments(today)
    last_paid, usual_days = outgoings.schedule(claims)
    return outgoings.upcoming_charges(subs, last_paid, today, days=days, until=until, usual_days=usual_days)


def _forecast(today: date) -> outgoings.Forecast:
    income, spend = outgoings.read_money(today - timedelta(days=366))
    return outgoings.before_payday(income, spend, today)


def upcoming(arg: str, today: date) -> Reply:
    days = upcoming_days(arg)
    if days is None:
        return Reply(f"Send /upcoming on its own for the next {UPCOMING_DAYS} days, or with a number of days "
                     f"up to {MAX_UPCOMING_DAYS}, like <code>/upcoming 7</code>.")
    f = _forecast(today)
    return Reply(upcoming_text(_upcoming(today, days=days), today, days,
                               f.next_payday if f.status != "no_payday" else None))


# ── /payday ───────────────────────────────────────────────────────────────────

def payday_text(f: outgoings.Forecast, due: outgoings.Upcoming | None, today: date) -> str:
    if f.status == "no_payday":
        return ("💷 No regular payday found yet. It needs pay arriving on about the same day of the month "
                "for three months, in a category with the Income role.")
    days = (f.next_payday - today).days
    when = "today" if days <= 0 else f"in {_days(days)}"
    lines = [f"💷 <b>Next payday ~{f.next_payday:%a %d %b}</b>, {when}",
             f"Last pay {_money(f.last_pay)} on {f.last_payday:%d %b}."]
    if f.status == "ok":
        lines += ["", f"{_money(f.spent_so_far)} spent since then. A pay cycle usually takes "
                      f"{_money(f.cycle_spend)} (the median of your last {f.cycles_used}), so about "
                      f"<b>{_money(f.still_to_go)}</b> more before payday."]
        if days > 0 and f.still_to_go:
            lines.append(f"That's about {_money(f.still_to_go / days)} a day.")
    else:
        lines += ["", f"Spend before payday is forecast once there are {outgoings.CYCLES_NEEDED} full pay cycles "
                      f"at this pay; there {'is' if f.cycles_used == 1 else 'are'} {f.cycles_used} so far."]
    if due and due.charges:
        names = ", ".join(f"{_e(c.name)} {_money(c.amount)}" for c in due.charges[:8])
        more = f" and {len(due.charges) - 8} more" if len(due.charges) > 8 else ""
        lines += ["", f"Subscriptions due before then: {_money(due.total)} ({names}{more})."]
    lines += ["", "<i>Spending only: savings, investments and transfers aren't counted.</i>"]
    return "\n".join(lines)


def payday(arg: str, today: date) -> Reply:
    f = _forecast(today)
    due = _upcoming(today, until=f.next_payday) if f.status != "no_payday" else None
    return Reply(payday_text(f, due, today))


# ── /subs ─────────────────────────────────────────────────────────────────────

def subs_reply(subs: list[dict]) -> Reply:
    active = sorted((s for s in subs if s["active"]), key=lambda s: -float(s["amount"]) * PER_MONTH[s["frequency"]])
    if not active:
        return Reply("No active subscriptions. Add them on the dashboard's Subscriptions page.")
    per_month = sum(float(s["amount"]) * PER_MONTH[s["frequency"]] for s in active)
    lines = [f"🔁 <b>{len(active)} subscription{'s' if len(active) != 1 else ''}</b>: "
             f"{_money(per_month)} a month, {_money(per_month * 12)} a year", ""]
    for s in active[:MAX_LINES]:
        lines.append(f"{_e(s['name'])} · {_money(float(s['amount']))} {s['frequency']}")
    if len(active) > MAX_LINES:
        lines.append(f"and {len(active) - MAX_LINES} more on the Subscriptions page")
    lines += ["", "Cancelled one? Tap it to switch it off here. It stays on the Subscriptions page, "
                  "where you can switch it back on."]
    buttons = [(f"✖ {s['name'][:28]}", f"subend:{s['id']}") for s in active[:MAX_LINES]]
    return Reply("\n".join(lines), buttons=[buttons[i:i + 2] for i in range(0, len(buttons), 2)])


def subs(arg: str, today: date) -> Reply:
    return subs_reply(_rows("SELECT id, name, amount, frequency, active FROM subscriptions"))


def end_subscription(sub_id: int) -> str:
    rows = _rows("UPDATE subscriptions SET active = FALSE WHERE id = %s AND active RETURNING name", [sub_id])
    if not rows:
        return "That subscription is already switched off, or was deleted."
    log.info(f"Subscription {sub_id} switched off via Telegram")
    return (f"✅ <b>{_e(rows[0]['name'])}</b> switched off. Its payments are no longer expected, nor counted as "
            "fixed costs in your budgets. Switch it back on from the Subscriptions page.")


# ── /week and /month ──────────────────────────────────────────────────────────

def _last(arg: str) -> bool | None:
    """True for 'last', False for nothing, None for anything else."""
    arg = arg.strip().lower()
    return True if arg in ("last", "previous", "prev") else False if not arg else None


def week(arg: str, today: date) -> Reply:
    import weekly_summary as ws
    last = _last(arg)
    if last is None:
        return Reply("Send /week for this week so far, or <code>/week last</code> for last week.")
    day = today - timedelta(days=7) if last else today
    stats = ws.get_week_stats(ws._week_key(day))
    text = html.escape(ws.format_weekly_message(stats))
    if not last:
        text += f"\n\nSo far: Monday to {today:%A}."
    return Reply(text, photo=ws.week_chart(stats) if stats["total_spend"] > 0.005 else None)


def month(arg: str, today: date) -> Reply:
    import monthly_summary as ms
    import telegram_charts as charts
    last = _last(arg)
    if last is None:
        return Reply("Send /month for this month so far, or <code>/month last</code> for last month.")
    first = bg.add_months(bg.month_start(today), -1) if last else bg.month_start(today)
    stats = ms.get_month_stats(f"{first:%Y-%m}")
    message = ms.format_monthly_message(stats)
    standing = bg.month_budgets(month=first, today=today)
    if standing.statuses:
        message += "\n" + "\n".join(budget_messages.budget_lines(standing))
    text = html.escape(message)
    if not last:
        text += f"\n\nSo far: day {today.day} of {bg.month_end(today).day}."
    chart = (charts.spend_by_category(stats["spend_by_category"], f"Spending, {first:%B %Y}")
             if stats["spend_by_category"] else None)
    return Reply(text, photo=chart)


def year(arg: str, today: date) -> Reply:
    import year_summary as ys
    last = _last(arg)
    if last is None:
        return Reply("Send /year for this year so far, or <code>/year last</code> for last year.")
    stats = ys.get_year_stats(today.year - 1 if last else today.year, today)
    if stats is None:
        return Reply(f"No payments in {today.year - 1 if last else today.year} yet.")
    return Reply(ys.format_year_message(stats, today), photo=ys.year_chart(stats))


# ── /spent ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Target:
    label: str          # what the message calls it: "Groceries", or "payments to “tesco”"
    where: str          # a condition on transaction_lines
    params: tuple


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def find_target(term: str, categories: list[tuple[str, str | None]]) -> Target | list[str]:
    """What /spent looks at, from the live (category, subcategory) pairs: a category or subcategory named
    exactly, then the one whose name contains the term, then any payee containing it. Several categories
    containing the term are returned as a list of their names, to choose from."""
    t = term.strip().lower()
    parents = sorted({p for p, _ in categories})
    subs = sorted({s for _, s in categories if s})
    for name in parents:
        if name.lower() == t:
            return Target(name, "lower(llm_category) = %s", (t,))
    for name in subs:
        if name.lower() == t:
            return Target(name, "lower(llm_subcategory) = %s", (t,))
    near = [n for n in parents if t in n.lower()] + [n for n in subs if t in n.lower()]
    if len(near) == 1:
        return find_target(near[0], categories)
    if len(near) > 1:
        return near
    return Target(f"payments to “{term.strip()}”",
                  "COALESCE(merchant_name, '') || ' ' || COALESCE(counterparty_name, '') ILIKE %s", (_like(term.strip()),))


def spent_text(target: Target, rows: list[dict], today: date) -> str:
    """rows: one per payment, newest first: {"d": London date, "spend": positive pounds, "payee": str}."""
    this_first = bg.month_start(today)
    last_first = bg.add_months(this_first, -1)
    same_day = last_first + timedelta(days=min(today.day, bg.month_end(last_first).day) - 1)

    def total(a: date, b: date) -> tuple[float, int]:
        got = [r["spend"] for r in rows if a <= r["d"] <= b]
        return sum(got), len(got)

    now, n_now = total(this_first, today)
    then, _ = total(last_first, same_day)
    whole, _ = total(last_first, bg.month_end(last_first))
    lines = [f"🔎 <b>{_e(target.label)}</b>",
             f"{today:%B} so far: <b>{_money(now)}</b> ({n_now} payment{'s' if n_now != 1 else ''})"]
    if then or now:
        diff = now - then
        change = "the same as" if abs(diff) < 0.5 else f"{_money(abs(diff))} {'more' if diff > 0 else 'less'} than"
        lines.append(f"That's {change} {last_first:%B} by the same day ({_money(then)}).")
    lines.append(f"All of {last_first:%B}: {_money(whole)}")
    months = [total(bg.add_months(this_first, -i), bg.month_end(bg.add_months(this_first, -i)))[0] for i in (1, 2, 3)]
    lines.append(f"Average of the last three months: {_money(sum(months) / 3)}")
    if rows:
        lines += ["", "Latest:"]
        for r in rows[:LATEST_PAYMENTS]:
            lines.append(f"{r['d']:%a %d %b} · {_e(r['payee'])} {_money(r['spend'])}")
    return "\n".join(lines)


def spent(arg: str, today: date) -> Reply:
    term = arg.strip()
    if not term:
        return Reply("What should I look up? A category or part of a merchant's name, like "
                     "<code>/spent groceries</code> or <code>/spent tesco</code>.")
    cats = [(r["p"], r["s"]) for r in _rows(
        """SELECT p.name AS p, s.name AS s FROM parent_categories p
           LEFT JOIN subcategories s ON s.parent_id = p.id AND s.archived_at IS NULL
           WHERE p.archived_at IS NULL""")]
    target = find_target(term, cats)
    if isinstance(target, list):
        return Reply(f"“{_e(term)}” fits several categories: " + ", ".join(_e(n) for n in target[:12])
                     + ". Send /spent with one of them.")
    since = bg.add_months(bg.month_start(today), -3)
    rows = _rows(
        f"""SELECT (created_at AT TIME ZONE 'Europe/London')::date AS d, txn_id,
                   COALESCE(NULLIF(merchant_name, ''), NULLIF(counterparty_name, ''), description) AS payee,
                   -SUM(amount) AS spend
            FROM transaction_lines
            WHERE NOT skipped AND role = 'spend' AND amount < 0 AND created_at >= %s AND ({target.where})
            GROUP BY 1, 2, 3, created_at ORDER BY created_at DESC""",
        [since, *target.params])
    rows = [{"d": r["d"], "payee": r["payee"] or "?", "spend": float(r["spend"])} for r in rows]
    if not rows and target.label.startswith("payments to"):
        return Reply(f"No spending found for “{_e(term)}” since {since:%B}. Try a category, like "
                     "<code>/spent groceries</code>, or part of a merchant's name.")
    return Reply(spent_text(target, rows, today))


# ── /unusual ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Unusual:
    d: date
    payee: str
    spend: float
    usual: float
    count: int


def find_unusual(recent: list[dict], history: dict[str, list[tuple[str, float]]], z: float,
                 min_history: int, min_gap: float) -> list[Unusual]:
    """recent: {"id", "d", "payee", "spend"}; history: payee -> [(id, spend)] over the past year. The same test
    as the hourly alert (unusual_payments.unusual), each payment against the others to that payee."""
    import unusual_payments as up
    found = []
    for r in recent:
        past = [s for i, s in history.get(r["payee"], []) if i != r["id"]]
        usual = up.unusual(r["spend"], past, z, min_history, min_gap)
        if usual is not None:
            found.append(Unusual(r["d"], r["payee"], r["spend"], usual, len(past)))
    return sorted(found, key=lambda u: u.d, reverse=True)


def unusual_text(found: list[Unusual], days: int = UNUSUAL_DAYS) -> str:
    if not found:
        return (f"✅ Nothing unusual in the last {days} days: every payment was in line with what that merchant "
                "usually costs.")
    lines = [f"💸 <b>{len(found)} unusual payment{'s' if len(found) != 1 else ''}</b>, the last {days} days", ""]
    for u in found[:MAX_LINES]:
        lines.append(f"{u.d:%a %d %b} · {_e(u.payee)} {_money(u.spend)}, usually about {_money(u.usual)}")
    lines += ["", "<i>Judged against each merchant's past year, as set on the Settings page's Alerts tab.</i>"]
    return "\n".join(lines)


def unusual(arg: str, today: date) -> Reply:
    payee = "COALESCE(NULLIF(merchant_name, ''), NULLIF(counterparty_name, ''))"
    rows = _rows(
        f"""SELECT id, (created_at AT TIME ZONE 'Europe/London')::date AS d, {payee} AS payee, -amount AS spend
            FROM transactions
            WHERE amount < 0 AND NOT skipped AND {payee} IS NOT NULL AND created_at >= %s""",
        [today - timedelta(days=365 + UNUSUAL_DAYS)])
    history: dict[str, list[tuple[str, float]]] = {}
    for r in rows:
        if r["d"] >= today - timedelta(days=365):
            history.setdefault(r["payee"], []).append((r["id"], float(r["spend"])))
    recent = [{"id": r["id"], "d": r["d"], "payee": r["payee"], "spend": float(r["spend"])}
              for r in rows if r["d"] > today - timedelta(days=UNUSUAL_DAYS)]
    found = find_unusual(recent, history, AS.LEVELS[app_settings.get(AS.UNUSUAL_LEVEL)],
                         app_settings.get(AS.UNUSUAL_MIN_HISTORY), float(app_settings.get(AS.UNUSUAL_MIN_GAP)))
    return Reply(unusual_text(found))


# ── /review ───────────────────────────────────────────────────────────────────

def review_text(waiting: int, classifying: int, held: int) -> str:
    if waiting:
        head = (f"📋 <b>{waiting} payment{'s' if waiting != 1 else ''} waiting for your answer.</b> "
                + ("Here it is:" if waiting == 1 else "The oldest first; answer it, then /review for the next."))
    else:
        head = "✅ Nothing waiting for your answer."
    more = []
    if classifying:
        more.append(f"{classifying} answered and waiting for the classifier's next run")
    if held:
        more.append(f"{held} waiting for a new-category decision")
    return head + ("\n" + "; ".join(more).capitalize() + "." if more else "")


def review(arg: str, today: date) -> Reply:
    from server_db import get_quick_categories
    counts = _rows("""SELECT (SELECT COUNT(*) FROM needs_context) AS waiting,
                             (SELECT COUNT(*) FROM needs_label) AS classifying,
                             (SELECT COUNT(*) FROM transactions WHERE pending_category_proposal_id IS NOT NULL
                                                                  AND NOT skipped) AS held""")[0]
    text = review_text(counts["waiting"], counts["classifying"], counts["held"])
    if not counts["waiting"]:
        return Reply(text)
    oldest = _rows("""SELECT c.payload FROM needs_context n JOIN transaction_current c ON c.id = n.id
                      ORDER BY n.received_at LIMIT 1""")
    if not oldest:
        return Reply(text)
    payload = oldest[0]["payload"]
    data = payload.get("data") or {}
    merchant = (data.get("merchant") or {}).get("name") or (data.get("counterparty") or {}).get("name")
    try:
        quick = get_quick_categories(merchant)
    except Exception as e:
        log.warning(f"Quick categories not read for /review: {type(e).__name__}: {e}")
        quick = []
    return Reply(text, card=(payload, quick))


# ── /setbudget ────────────────────────────────────────────────────────────────

_AMOUNT = re.compile(r"^£?(\d[\d,]*(?:\.\d{1,2})?)$")


def parse_setbudget(arg: str) -> tuple[str, float | None] | None:
    """('Groceries', 300.0) from 'groceries 300' or 'Food & Drink £1,250'; (name, None) for 'name off';
    None when there's no category and amount."""
    words = arg.split()
    if len(words) < 2:
        return None
    name, last = " ".join(words[:-1]), words[-1].lower()
    if last in ("off", "none", "clear", "remove"):
        return name, None
    m = _AMOUNT.match(last)
    return (name, float(m.group(1).replace(",", ""))) if m else None


SETBUDGET_USAGE = ("Send a category and a monthly amount, like <code>/setbudget groceries 300</code>, or "
                   "<code>/setbudget groceries off</code> to remove its budget.")


def setbudget(arg: str, today: date) -> Reply:
    parsed = parse_setbudget(arg)
    if parsed is None:
        return Reply(SETBUDGET_USAGE)
    name, amount = parsed
    try:
        cat = bg.find_spend_category(name)
        if amount is not None:
            amount = bg.check_amount(amount)
    except bg.BudgetError as e:
        spend = [c["name"] for c in bg.spend_categories()]
        near = [n for n in spend if name.lower() in n.lower() or n.lower() in name.lower()]
        hint = (" Did you mean " + " or ".join(_e(n) for n in near[:3]) + "?") if near else \
               (" Spending categories: " + ", ".join(_e(n) for n in spend[:15]) + ".") if spend else ""
        return Reply(f"{_e(e)}{hint}")
    now = bg.current_budget(cat["id"])
    current = f"Now: {_money(now)} a month." if now is not None else "It has no budget yet."
    if amount is None:
        if now is None:
            return Reply(f"<b>{_e(cat['name'])}</b> has no budget to remove.")
        return Reply(f"Remove the budget for <b>{_e(cat['name'])}</b>? {current}",
                     buttons=[[("✅ Remove it", f"setbudget:clear:{cat['id']}"), ("✖ Keep it", "setbudget:no")]])
    suggested = bg.suggestions(bg.month_start(today)).get(cat["id"])
    hint = f"\nYour last three months suggest about {_money(suggested)}." if suggested else ""
    return Reply(f"Set <b>{_e(cat['name'])}</b> to <b>{_money(amount)}</b> a month? {current}{hint}",
                 buttons=[[("✅ Set it", f"setbudget:set:{cat['id']}:{round(amount * 100)}"),
                           ("✖ No thanks", "setbudget:no")]])


def answer_setbudget(data: str) -> str:
    """setbudget:set:<parent id>:<pence>, setbudget:clear:<parent id> or setbudget:no."""
    parts = data.split(":")
    if parts[1] == "no":
        return "👍 Left it as it was."
    parent_id = int(parts[2])
    name = next((c["name"] for c in bg.spend_categories() if c["id"] == parent_id), None)
    if name is None:
        return "That category isn't a spending category any more, so nothing changed."
    if parts[1] == "clear":
        bg.clear_budget(parent_id)
        log.info(f"Budget cleared via Telegram for category {parent_id}")
        return f"✅ <b>{_e(name)}</b> no longer has a budget."
    try:
        value = bg.set_budget(parent_id, int(parts[3]) / 100)
    except bg.BudgetError as e:
        return _e(e)
    log.info(f"Budget set via Telegram for category {parent_id}")
    return f"✅ <b>{_e(name)}</b> now has a {_money(value)} monthly budget."


# ── Routing ───────────────────────────────────────────────────────────────────

COMMANDS = {"upcoming": upcoming, "payday": payday, "subs": subs, "week": week, "month": month, "year": year,
            "spent": spent, "unusual": unusual, "review": review, "setbudget": setbudget}
CALLBACK_PREFIXES = ("subend:", "setbudget:")


def parse(text: str | None) -> tuple[str, str] | None:
    """(command, the rest) when the message is one of these commands, else None."""
    m = _COMMAND.match((text or "").strip())
    if not m or m.group(1).lower() not in COMMANDS:
        return None
    return m.group(1).lower(), (m.group(2) or "").strip()


def build(name: str, arg: str, today: date | None = None) -> Reply:
    try:
        return COMMANDS[name](arg, today or bg.today_london())
    except Exception as e:
        log.error(f"/{name} failed: {type(e).__name__}: {e}", exc_info=True)
        return Reply(FAILED)


def send(bot, chat_id: int, reply: Reply) -> None:
    """The reply's text (with its buttons), its chart and its card. A chart and a short text with no buttons go
    as one message, the text as the chart's caption; a chart that can't be sent is only logged."""
    markup = {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row]
                                  for row in reply.buttons]} if reply.buttons else None
    if reply.photo and not markup and len(reply.text) <= budget_messages.CAPTION_LIMIT:
        if send_telegram_photo(reply.photo, caption=reply.text):
            return
        log.warning("Chart not sent with its text: sending the text on its own")
        bot.send_message(chat_id, reply.text)
        return
    bot.send_message(chat_id, reply.text, reply_markup=markup)
    if reply.photo:
        budget_messages.send_charts(reply.photo)
    if reply.card:
        try:
            bot.send_card(reply.card[0], quick_categories=reply.card[1])
        except Exception as e:
            log.error(f"/review card not sent: {type(e).__name__}: {e}")
            bot.send_message(chat_id, "The payment's card couldn't be sent. Try /review again in a moment.")


def run(bot, chat_id: int, name: str, arg: str) -> None:
    """A command, from the webhook: built, then sent."""
    send(bot, chat_id, build(name, arg))


def callback(data: str) -> str:
    """A button tap on one of these commands' messages: the reply to send."""
    try:
        if data.startswith("subend:"):
            return end_subscription(int(data.split(":", 1)[1]))
        return answer_setbudget(data)
    except Exception as e:
        log.error(f"Button {data.split(':')[0]} failed: {type(e).__name__}: {e}", exc_info=True)
        return FAILED
