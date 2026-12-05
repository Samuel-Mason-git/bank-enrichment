"""What goes out soon: the Subscriptions page's "Next 30 days", the Budget page's "Before payday", and the
fixed costs inside each monthly budget (budgets.py).

Pure functions over what the app already stores (subscriptions, and the ledger's income and spend), so
nothing new is kept. Outgoing means Spend only, as the Overview's Spend card counts it.

Subscriptions: a payment counts for a subscription when its text matches (payee_matches: by default the
merchant, payee or description is the subscription's, or the field and kind of match chosen for it, as a
rule has) and the amount is close to the stored one, so an ordinary order from the same shop isn't taken for it. The next date is the last such
payment plus one period: 7 or 14 days, the usual day of the next month, or the same date next year. Every
date is an estimate. One that hasn't arrived stays expected for a few days, then moves to the next period;
after two in a row are missed the subscription isn't expected any more until it is paid again.

Payday: found from regular income. The largest income payment of each month is that month's pay; it is
regular when at least three months have one and most land within a few days of the same day of the month.
A pay cycle runs from one payday to the next. The forecast for a cycle is the median spend of the last three
complete cycles. If pay changed (it moved more than 10% from the old level at two paydays running), the
cycles before the change are dropped. With fewer than three complete cycles there is no forecast.

Kept free of pandas and Streamlit: the pages and, later, the Ask agent can both call it."""
import calendar
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

PERIOD_DAYS = {"weekly": 7, "fortnightly": 14, "monthly": 30, "annual": 365}   # monthly and annual: roughly
LATE_DAYS = 5                  # how long a charge that hasn't arrived stays expected (3 for a weekly one)
AMOUNT_SLACK = 0.35            # how far from the stored amount a payment may be and still be the subscription,
AMOUNT_SLACK_MIN = 1.0         # or this many pounds, whichever is more (energy bills move; Prime doesn't)
USUAL_DAY_FROM = 6             # the payments a monthly subscription's usual day is read from
HISTORY_DAYS = 800             # how far back payments are read: enough to date an annual one
CYCLES_NEEDED = 3
PAY_CHANGE = 0.10
PAYDAY_DRIFT_DAYS = 4          # how far from the usual day of the month a payday may land and still be regular
MIN_PAY_MONTHS = 3
NOT_ENOUGH_HISTORY = "Not enough history yet"
MATCH_FIELDS = {None: "Merchant, payee or description", "merchant_name": "Merchant",
                "counterparty_name": "Payee", "description": "Description"}
MATCH_TYPES = {None: "is exactly", "contains": "contains", "regex": "matches regex"}


# ── Which payments are a subscription's ────────────────────────────────────────

@dataclass(frozen=True)
class Payment:
    id: str
    merchant: str | None
    date: date                                  # London date
    amount: float                               # the whole payment, positive
    counted: date                               # the day budgets count it on
    spend: tuple[tuple[str | None, float], ...] = ()   # its Spend-role parts: (parent category, positive amount)
    counterparty: str | None = None
    description: str | None = None


def payee_matches(sub: dict, merchant, counterparty, description, loose: bool = False) -> bool:
    """Whether a payment's text is this subscription's, judged as a rule judges text (case ignored). The text
    looked for is its merchant_name, or its name. With no field chosen, any of the three may carry it.
    `loose` reads an unchosen kind of match as "contains": for the auto switch-off, which should only fire when
    nothing even resembles the subscription. A broken regex matches nothing."""
    wanted = sub.get("merchant_name") or sub["name"]
    kind = sub.get("match_type") or ("contains" if loose else "exact")
    texts = {"merchant_name": merchant, "counterparty_name": counterparty, "description": description}
    field = sub.get("match_field")
    for text in ([texts[field]] if field else texts.values()):
        if not isinstance(text, str) or not text:
            continue
        if kind == "regex":
            try:
                if re.search(wanted, text, re.IGNORECASE):
                    return True
            except re.error:
                return False
        elif (wanted.lower() in text.lower()) if kind == "contains" else (wanted.lower() == text.lower()):
            return True
    return False


def usual_latest(sub: dict, found: list[tuple]) -> int | None:
    """Which of a subscription's matching payments, as (when, amount paid), is its latest: the newest, unless
    that one is a different amount and one of about the right amount sits within half a period before it. So a
    second charge from the same company isn't read as the price changing. None when there are none."""
    if not found:
        return None
    order = sorted(range(len(found)), key=lambda i: found[i][0], reverse=True)
    newest = order[0]
    if sub.get("amount") is None or amount_fits(float(sub["amount"]), found[newest][1]):
        return newest
    half = PERIOD_DAYS[sub["frequency"]] // 2
    return next((i for i in order[1:] if amount_fits(float(sub["amount"]), found[i][1])
                 and (found[newest][0] - found[i][0]).days < half), newest)


def amount_fits(stored: float, paid: float) -> bool:
    return abs(paid - stored) <= max(AMOUNT_SLACK_MIN, AMOUNT_SLACK * stored)


def match_payments(subs: list[dict], payments: list[Payment]) -> dict[int, list[Payment]]:
    """Each active subscription's payments, oldest first. Its text must match (payee_matches) and the amount be close to the stored one. A payment belongs to one subscription only, and
    a subscription takes one per period (at least half a period apart): of two that close together, the one
    nearer its amount."""
    active = [s for s in subs if s["active"]]
    claims: dict[int, list[Payment]] = {s["id"]: [] for s in active}

    def off(s: dict, p: Payment) -> float:
        return round(abs(p.amount - float(s["amount"])), 2)

    for p in sorted(payments, key=lambda p: (p.date, p.id)):
        fits = [s for s in active
                if payee_matches(s, p.merchant, p.counterparty, p.description)
                and amount_fits(float(s["amount"]), p.amount)]
        free = [s for s in fits
                if not claims[s["id"]] or (p.date - claims[s["id"]][-1].date).days >= PERIOD_DAYS[s["frequency"]] // 2]
        if free:
            best = min(free, key=lambda s: (off(s, p), claims[s["id"]][-1].date if claims[s["id"]] else date.min,
                                            s["id"]))
            claims[best["id"]].append(p)
            continue
        closer = [s for s in fits if off(s, p) < off(s, claims[s["id"]][-1])]
        if closer:
            claims[min(closer, key=lambda s: off(s, p))["id"]][-1] = p
    return claims


def usual_day(dates: list[date]) -> int:
    """The day of the month a monthly payment usually lands: the commonest of the last few, the most recent
    winning a tie, so a weekend shifting one payment doesn't move the date."""
    recent = [d.day for d in sorted(dates)[-USUAL_DAY_FROM:]]
    seen = Counter(recent)
    return next(day for day in reversed(recent) if seen[day] == max(seen.values()))


def schedule(claims: dict[int, list[Payment]]) -> tuple[dict[int, date], dict[int, int]]:
    """From match_payments: (when each subscription was last paid, its usual day of the month)."""
    paid = {sid: ps for sid, ps in claims.items() if ps}
    return ({sid: ps[-1].date for sid, ps in paid.items()},
            {sid: usual_day([p.date for p in ps]) for sid, ps in paid.items()})


# ── Subscriptions due ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Charge:
    name: str
    date: date                  # before today when it's expected and hasn't arrived
    amount: float
    estimated: bool = True      # always true today: the date is inferred, never read off a schedule
    sub_id: int | None = None


@dataclass(frozen=True)
class Upcoming:
    charges: list[Charge]
    total: float
    undated: list[str]          # active subscriptions with no payment seen, so no date can be inferred
    lapsed: list[str]           # active ones that missed two in a row, so nothing is expected


def _on_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _month_after(d: date, day: int) -> date:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return _on_day(y, m, day)


def _first_due(last: date, frequency: str, day: int) -> date:
    """The charge after the one paid on `last`. A monthly one is the first usual day more than half a month
    on, so a payment taken a day early for a weekend isn't expected again straight away."""
    if frequency == "monthly":
        due = _on_day(last.year, last.month, day)
        while (due - last).days <= PERIOD_DAYS["monthly"] // 2:
            due = _month_after(due, day)
        return due
    if frequency == "annual":
        return _on_day(last.year + 1, last.month, last.day)
    return last + timedelta(days=PERIOD_DAYS[frequency])


def _following(due: date, frequency: str, day: int) -> date:
    if frequency == "monthly":
        return _month_after(due, day)
    if frequency == "annual":
        return _on_day(due.year + 1, due.month, day)
    return due + timedelta(days=PERIOD_DAYS[frequency])


def upcoming_charges(subs: list[dict], last_paid: dict[int, date], today: date, days: int = 30,
                     until: date | None = None, usual_days: dict[int, int] | None = None) -> Upcoming:
    """Expected charges up to `until` (exclusive), or `days` days ahead of `today` when no end is given,
    including any a few days late. `subs` are subscription rows (id, name, amount, frequency, active);
    `last_paid` maps a subscription id to the date it was last paid, and `usual_days` a monthly one to its
    usual day of the month (else the day it was last paid). Inactive ones are left out. A weekly subscription
    can fall more than once in the window; an annual one only when its date does."""
    end = until if until is not None else today + timedelta(days=days)
    charges: list[Charge] = []
    undated: list[str] = []
    lapsed: list[str] = []
    for s in subs:
        if not s["active"]:
            continue
        last = last_paid.get(s["id"])
        if last is None:
            undated.append(s["name"])
            continue
        freq = s["frequency"]
        day = (usual_days or {}).get(s["id"], last.day) if freq == "monthly" else last.day
        oldest = today - timedelta(days=min(LATE_DAYS, PERIOD_DAYS[freq] // 2))   # the oldest still expected
        due = _first_due(last, freq, day)
        if _following(due, freq, day) < oldest:
            lapsed.append(s["name"])
            continue
        while due < end:
            if due >= oldest:
                charges.append(Charge(s["name"], due, float(s["amount"]), sub_id=s["id"]))
            due = _following(due, freq, day)
    charges.sort(key=lambda c: (c.date, c.name.lower()))
    return Upcoming(charges, round(sum(c.amount for c in charges), 2), sorted(undated), sorted(lapsed))


# ── Payday and pay cycles ──────────────────────────────────────────────────────

def detect_paydays(income: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """The regular pay payments, oldest first, as (date, amount); empty when income is not regular.
    The largest income payment of each month counts as that month's pay, unless it is under half the usual
    pay (a stray refund in a month with no pay)."""
    best: dict[tuple[int, int], tuple[date, float]] = {}
    for d, amount in income:
        if amount <= 0:
            continue
        key = (d.year, d.month)
        if key not in best or amount > best[key][1]:
            best[key] = (d, float(amount))
    if len(best) < MIN_PAY_MONTHS:
        return []
    usual = statistics.median(a for _, a in best.values())
    pays = sorted((v for v in best.values() if v[1] >= usual / 2), key=lambda v: v[0])
    if len(pays) < MIN_PAY_MONTHS:
        return []
    day = statistics.median(d.day for d, _ in pays)
    near = sum(1 for d, _ in pays if abs(d.day - day) <= PAYDAY_DRIFT_DAYS)
    return pays if near >= len(pays) * 0.75 else []


def first_cycle_at_current_pay(pays: list[tuple[date, float]]) -> int:
    """The index of the first payday at the current pay level. Pay has changed when, at two paydays running,
    it is more than 10% away from what it was just before, the old level was itself steady and the new
    level holds (so one odd month is not a change). The latest such change wins."""
    amounts = [a for _, a in pays]

    def apart(a: float, b: float) -> bool:
        return abs(a - b) / b > PAY_CHANGE

    for k in range(len(amounts) - 2, 0, -1):
        old = amounts[k - 1]
        steady_before = k < 2 or not apart(old, amounts[k - 2])
        if (steady_before and apart(amounts[k], old) and apart(amounts[k + 1], old)
                and not apart(amounts[k + 1], amounts[k])):
            return k
    return 0


def _next_payday(last: date, day: int, today: date) -> date:
    """The next payday after `last`: the usual day of the following month, or today if that has passed
    (pay that is late is expected any day now)."""
    y, m = (last.year + 1, 1) if last.month == 12 else (last.year, last.month + 1)
    due = date(y, m, min(day, calendar.monthrange(y, m)[1]))
    return max(due, today)


@dataclass(frozen=True)
class Forecast:
    status: str                         # "ok", "no_payday" or "not_enough"
    last_payday: date | None = None
    next_payday: date | None = None     # an estimate
    last_pay: float = 0.0               # the pay received on the last payday
    cycle_spend: float = 0.0            # median spend of the last three complete cycles
    spent_so_far: float = 0.0           # spend since the last payday
    still_to_go: float = 0.0            # cycle_spend minus spent_so_far, never below zero
    cycles_used: int = 0


def before_payday(income: list[tuple[date, float]], spend: list[tuple[date, float]], today: date) -> Forecast:
    """What is expected to go out before the next payday. `income` and `spend` are (date, positive amount)
    for money in and Spend-role money out. Only paydays up to `today` count."""
    pays = [p for p in detect_paydays([i for i in income if i[0] <= today]) if p[0] <= today]
    if not pays:
        return Forecast("no_payday")
    pays = pays[first_cycle_at_current_pay(pays):]
    last_day, last_pay = pays[-1]
    day = int(statistics.median(d.day for d, _ in pays))
    nxt = _next_payday(last_day, day, today)
    complete = [(pays[i][0], pays[i + 1][0]) for i in range(len(pays) - 1)][-CYCLES_NEEDED:]
    if len(complete) < CYCLES_NEEDED:
        return Forecast("not_enough", last_payday=last_day, next_payday=nxt, last_pay=last_pay,
                        cycles_used=len(complete))
    per_cycle = [sum(a for d, a in spend if start <= d < end) for start, end in complete]
    expected = float(statistics.median(per_cycle))
    so_far = float(sum(a for d, a in spend if last_day <= d <= today))
    return Forecast("ok", last_day, nxt, last_pay, round(expected, 2), round(so_far, 2),
                    round(max(expected - so_far, 0.0), 2), len(complete))


# ── Reading the ledger ─────────────────────────────────────────────────────────

def read_money(since: date) -> tuple[list[tuple[date, float]], list[tuple[date, float]]]:
    """(income, spend) from `since`: money in with an income role, and money out with a spend role, as
    (London date, positive amount). Skipped payments are left out; a split payment counts by its lines."""
    from database_functions import _rows
    rows = _rows("""SELECT (created_at AT TIME ZONE 'Europe/London')::date AS d, role, amount
                    FROM transaction_lines
                    WHERE NOT skipped AND created_at >= %s
                      AND ((role = 'income' AND amount > 0) OR (role = 'spend' AND amount < 0))""", [since])
    income = [(r["d"], float(r["amount"])) for r in rows if r["role"] == "income"]
    spend = [(r["d"], -float(r["amount"])) for r in rows if r["role"] == "spend"]
    return income, spend


def read_subscription_payments(subs: list[dict], today: date, con=None) -> dict[int, list[Payment]]:
    """match_payments over the ledger up to `today`. Skipped payments are left out. `con` is the connection
    to use (the Ask agent has its own read-only login)."""
    active = [s for s in subs if s["active"]]
    if not active:
        return {}
    if con is None:
        from database_functions import get_con
        con = get_con()
    rows = con.execute("""
        SELECT txn_id, merchant_name, (created_at AT TIME ZONE 'Europe/London')::date AS d,
               created_at::date AS counted, amount, role, llm_category, counterparty_name, description
        FROM transaction_lines
        WHERE NOT skipped AND amount < 0 AND created_at >= %s AND created_at < %s::date + 1""",
        [today - timedelta(days=HISTORY_DAYS), today]).fetchall()
    parts: dict[str, list] = {}
    for r in rows:
        parts.setdefault(r[0], []).append(r)
    payments = [Payment(txn, p[0][1], p[0][2], round(-sum(float(r[4]) for r in p), 2), p[0][3],
                        tuple((r[6], -float(r[4])) for r in p if r[5] == "spend"), p[0][7], p[0][8])
                for txn, p in parts.items() if any(payee_matches(s, p[0][1], p[0][7], p[0][8]) for s in active)]
    return match_payments(subs, payments)
