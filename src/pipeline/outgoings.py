"""What goes out soon: the Subscriptions page's "Next 30 days" and the Budget page's "Before payday".

Pure functions over what the app already stores (subscriptions, and the ledger's income and spend), so
nothing new is kept. Outgoing means Spend only, as the Overview's Spend card counts it.

Subscriptions: each active subscription's next date is its last paid date plus one period (7, 14, 30 or
365 days), so every date is an estimate. A date already past is moved on by whole periods.

Payday: found from regular income. The largest income payment of each month is that month's pay; it is
regular when at least three months have one and most land within a few days of the same day of the month.
A pay cycle runs from one payday to the next. The forecast for a cycle is the median spend of the last three
complete cycles. If pay changed (it moved more than 10% from the old level at two paydays running), the
cycles before the change are dropped. With fewer than three complete cycles there is no forecast.

Kept free of pandas and Streamlit: the pages and, later, the Ask agent can both call it."""
import calendar
import statistics
from dataclasses import dataclass
from datetime import date, timedelta

PERIOD_DAYS = {"weekly": 7, "fortnightly": 14, "monthly": 30, "annual": 365}
CYCLES_NEEDED = 3
PAY_CHANGE = 0.10
PAYDAY_DRIFT_DAYS = 4          # how far from the usual day of the month a payday may land and still be regular
MIN_PAY_MONTHS = 3
NOT_ENOUGH_HISTORY = "Not enough history yet"


# ── Subscriptions due ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Charge:
    name: str
    date: date
    amount: float
    estimated: bool = True      # always true today: the date is inferred, never read off a schedule


@dataclass(frozen=True)
class Upcoming:
    charges: list[Charge]
    total: float
    undated: list[str]          # active subscriptions with no payment seen, so no date can be inferred


def upcoming_charges(subs: list[dict], last_paid: dict[int, date], today: date, days: int = 30,
                     until: date | None = None) -> Upcoming:
    """Expected charges from `today` up to `until` (exclusive), or `days` days ahead when no end is given.
    `subs` are subscription rows (id, name, amount, frequency, active); `last_paid` maps a subscription id
    to the date it was last paid. Inactive ones are left out. A weekly subscription can fall more than once
    in the window; an annual one only when its date does."""
    end = until if until is not None else today + timedelta(days=days)
    charges: list[Charge] = []
    undated: list[str] = []
    for s in subs:
        if not s["active"]:
            continue
        last = last_paid.get(s["id"])
        if last is None:
            undated.append(s["name"])
            continue
        step = timedelta(days=PERIOD_DAYS[s["frequency"]])
        due = last + step
        while due < today:
            due += step
        while due < end:
            charges.append(Charge(s["name"], due, float(s["amount"])))
            due += step
    charges.sort(key=lambda c: (c.date, c.name.lower()))
    return Upcoming(charges, round(sum(c.amount for c in charges), 2), sorted(undated))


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
