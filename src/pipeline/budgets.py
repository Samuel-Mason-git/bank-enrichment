"""Monthly budgets per parent category: what's been spent against each, how
fast, and what that means -- worked out in one place for everything that shows
or acts on a budget: the Budget page, the Telegram messages and alerts, and the
Ask agent (through its own read-only login, so every function takes the
connection to use).

Only spend categories can have a budget. What counts against one is the
category's outgoing spend-role money, exactly as the Overview counts spend:
transfers, pot moves and refunds never use up a budget. Budgets run per
calendar month, London time. A past month is judged on the budgets it had: one set
or changed during a month counts for the whole of that month and the ones after.

Fixed costs: payments to your confirmed subscriptions (rent included, if it
is one) are known in advance, so they are kept apart from the rest. A budget
counts what has been paid, what is still due this month, and what that leaves
free. Over means spent plus still due is more than the budget.

Pace: how far through the month it is, against how much of what's left after
fixed costs is gone. A category is "off pace" from day 7 when its other
spending at the rate so far would end the month more than 10% over that. The
"nearly used" and halfway points are measured the same way, so rent landing on
the 1st doesn't set them off.

Kept free of pandas: the worker runs it."""
import calendar
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg

import app_settings
import outgoings
from database_functions import get_con, get_setting, set_setting

log = logging.getLogger(__name__)

LONDON = ZoneInfo("Europe/London")

NEAR = 0.80            # the default "nearly used up" point; the Budgets tab sets it
PACE_OVER = 1.10       # the default: off pace when heading for more than this much of the budget
PACE_FROM_DAY = 7      # the default: too early before this to call a pace
MIN_BUDGET, MAX_BUDGET = 1, 100_000
SUGGEST_MONTHS = 3

# Settings (app_settings), changed on the Budget page.
DIGEST_SETTING = "budget_digest"   # how the budget message comes: see digest_settings()
ALERTS_SETTING = "budget_alerts"                 # the kinds of instant alert wanted
ALERT_KINDS = ("early", "near", "over", "pace", "week")
DEFAULT_ALERT_KINDS = ("near", "over", "pace")   # the halfway and weekly alerts are turned on by you, not by default
DIGEST_LAST_SENT = "budget_digest_last_sent"     # London date of the last digest
WEEK_ALERTED = "budget_week_alerted"             # the ISO week the weekly alert was last sent for
MUTED_SETTING = "budget_alerts_muted"            # parent ids whose alerts are off

# The alert thresholds and quiet hours, as settings with ranges (app_settings.Setting).
EARLY_PCT = app_settings.Setting("budget_early_percent", 50, 10, 90)
NEAR_PCT = app_settings.Setting("budget_near_percent", 80, 50, 100)
PACE_OVER_PCT = app_settings.Setting("budget_pace_over_percent", 110, 100, 200)
PACE_FROM = app_settings.Setting("budget_pace_from_day", 7, 1, 28)
WEEK_LIMIT = app_settings.Setting("budget_week_limit", 0, 0, 100_000)
QUIET_FROM = app_settings.Setting("budget_quiet_from_hour", 22, 0, 23)
QUIET_TO = app_settings.Setting("budget_quiet_to_hour", 8, 0, 23)
THRESHOLD_SETTINGS = [EARLY_PCT, NEAR_PCT, PACE_OVER_PCT, PACE_FROM, WEEK_LIMIT, QUIET_FROM, QUIET_TO]


def thresholds() -> dict:
    """The alert thresholds and quiet hours in use: each saved value, or its default."""
    return {
        "early": app_settings.get(EARLY_PCT) / 100,
        "near": app_settings.get(NEAR_PCT) / 100,
        "pace_over": app_settings.get(PACE_OVER_PCT) / 100,
        "pace_from": app_settings.get(PACE_FROM),
        "week_limit": float(app_settings.get(WEEK_LIMIT)),
        "quiet_from": app_settings.get(QUIET_FROM),
        "quiet_to": app_settings.get(QUIET_TO),
    }


def in_quiet_hours(hour: int, th: dict) -> bool:
    """Whether alerts wait at this hour (London). From and to the same hour means no quiet hours.
    A window across midnight, like 22 to 8, is quiet from 22 until 8 the next morning."""
    start, end = th["quiet_from"], th["quiet_to"]
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def muted_parents() -> set[int]:
    value = get_setting(MUTED_SETTING, [])
    return {int(x) for x in value} if isinstance(value, list) else set()


def set_muted_parents(parent_ids) -> None:
    set_setting(MUTED_SETTING, sorted(int(x) for x in parent_ids))


class BudgetError(ValueError):
    """A budget that can't be set: unknown category, not a spend category, or
    an amount out of range. The message says which, plainly."""


# ── Months ────────────────────────────────────────────────────────────────────

def today_london() -> date:
    return datetime.now(LONDON).date()


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


# ── Reading ───────────────────────────────────────────────────────────────────

def _rows(con, sql: str, params: list | None = None) -> list[dict]:
    cur = con.execute(sql, params or [])
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


_SPEND_PARENTS = """SELECT p.id, p.name FROM parent_categories p
                    LEFT JOIN category_roles pr ON pr.parent_id = p.id AND pr.subcategory_id IS NULL
                    WHERE p.archived_at IS NULL
                      AND COALESCE(pr.role, default_role_for_parent(p.name), 'spend') = 'spend'"""


def spend_categories(con=None) -> list[dict]:
    """Live parent categories whose role is spend: the ones a budget can be on."""
    return _rows(con or get_con(), _SPEND_PARENTS + " ORDER BY p.name")


def spent_by_category(first: date, last: date, con=None) -> dict[str | None, float]:
    """Outgoing spend-role money per parent category in [first, last], as the
    Overview's Actual Spend counts it: every spend-role row, classified or not (an unclassified
    payment is under the key None), skipped transactions left out."""
    rows = _rows(con or get_con(), """
        SELECT llm_category AS category,
               COALESCE(-SUM(amount) FILTER (WHERE role = 'spend' AND amount < 0), 0) AS spent
        FROM transaction_lines
        WHERE NOT skipped
          AND created_at >= %s AND created_at < %s::date + 1
        GROUP BY 1""", [first, last])
    return {r["category"]: float(r["spent"]) for r in rows}


def spend_by_month(first: date, last: date, con=None) -> dict[tuple[date, str], Decimal]:
    """Outgoing spend-role money per (month, parent category) for the whole months from `first` to `last`
    (both month-aligned: `first` the 1st, `last` the month's last day). The same money spent_by_category
    counts, read in one query, so a page that needs several months reads the ledger once. Hand the result
    to month_budgets, suggestions or history as `spend`."""
    rows = _rows(con or get_con(), """
        SELECT date_trunc('month', created_at)::date AS m, llm_category AS category,
               COALESCE(-SUM(amount) FILTER (WHERE role = 'spend' AND amount < 0), 0) AS spent
        FROM transaction_lines
        WHERE NOT skipped
          AND created_at >= %s AND created_at < %s::date + 1
        GROUP BY 1, 2""", [first, last])
    return {(r["m"], r["category"]): r["spent"] for r in rows}


def _spent_in(spend: dict[tuple[date, str], Decimal], first: date, last: date) -> dict[str, float]:
    """spent_by_category for the months first..last, from a spend_by_month result. Summed exactly, so the
    figures are the ones spent_by_category gives."""
    totals: dict[str, Decimal] = {}
    for (m, category), amount in spend.items():
        if first <= m <= last:
            totals[category] = totals.get(category, Decimal(0)) + amount
    return {category: float(amount) for category, amount in totals.items()}


def suggestions(month: date, con=None, spend: dict[tuple[date, str], Decimal] | None = None) -> dict[int, float]:
    """A starting budget per spend category: the average of the full months
    before `month` (up to three), rounded up to the next £10. Categories with
    no spending then get no suggestion. The spend totals come from `spend` if
    given (see spend_by_month), else one query; and one more counts how many of
    those months had any transactions."""
    con = con or get_con()
    first = add_months(month_start(month), -SUGGEST_MONTHS)
    last = month_start(month) - timedelta(days=1)
    if spend is None:
        spend = spend_by_month(first, last, con)
    spent = _spent_in(spend, first, last)
    months = max(int(_rows(con, """SELECT COUNT(DISTINCT date_trunc('month', created_at)) AS n
                                   FROM transaction_roles WHERE NOT skipped
                                    AND created_at >= %s AND created_at < %s::date + 1""",
                           [first, last])[0]["n"] or 0), 1)
    out = {}
    for c in spend_categories(con):
        avg = spent.get(c["name"], 0.0) / months
        if avg > 0:
            out[c["id"]] = float(max(10, math.ceil(avg / 10) * 10))
    return out


@dataclass
class BudgetStatus:
    parent_id: int
    category: str
    budget: float
    spent: float
    left: float          # negative when over
    used: float          # spent / budget
    projected: float     # where the month ends at this rate (the spend so far, for a past month)
    state: str           # "ok" | "pace" | "near" | "over"
    note: str            # one plain line: "on track", "£40 left, 9 days to go", ...
    fixed_paid: float = 0.0   # the part of `spent` that went on subscriptions
    due: float = 0.0          # subscriptions still expected this month
    due_charges: list = field(default_factory=list)   # those, as outgoings.Charge

    @property
    def other(self) -> float:
        """Spending that isn't a fixed cost."""
        return round(self.spent - self.fixed_paid, 2)

    @property
    def room(self) -> float:
        """What the budget leaves for other spending once fixed costs are covered. Never below zero."""
        return round(max(self.budget - self.fixed_paid - self.due, 0.0), 2)

    @property
    def free(self) -> float:
        """Left to spend after what is still due; negative when that goes over."""
        return round(self.budget - self.spent - self.due, 2)

    @property
    def room_used(self) -> float:
        """How much of the room other spending has taken. With no fixed costs, the same as `used`."""
        if self.room > 0:
            return round(self.other / self.room, 4)
        return 1.0 if self.other > 0 else 0.0


@dataclass
class MonthBudgets:
    month: date                      # the 1st
    day: int                         # days of the month gone, counting today (all of them for a past month)
    days: int                        # days in the month
    current: bool                    # this month (pace and alerts only make sense for it)
    statuses: list[BudgetStatus] = field(default_factory=list)
    unbudgeted: list[dict] = field(default_factory=list)   # spend categories with no budget: spent, suggested, due
    all_spend: float = 0.0           # every spend-role payment in the month: the Overview's Actual Spend
    unclassified: float = 0.0        # the part of all_spend with no category yet

    @property
    def budgeted(self) -> float:
        return round(sum(s.budget for s in self.statuses), 2)

    @property
    def spent(self) -> float:
        return round(sum(s.spent for s in self.statuses), 2)

    @property
    def outside_budgets(self) -> float:
        """Spend in the month that no budget covers: unbudgeted categories, unclassified payments, and
        spend-role payments under a parent that is not a spending category."""
        return round(self.all_spend - self.spent, 2)

    @property
    def projected(self) -> float:
        return round(sum(s.projected for s in self.statuses), 2)

    @property
    def due(self) -> float:
        return round(sum(s.due for s in self.statuses), 2)

    @property
    def free(self) -> float:
        return round(self.budgeted - self.spent - self.due, 2)

    @property
    def due_charges(self) -> list:
        """What is still to come in budgeted categories, soonest first."""
        return sorted((c for s in self.statuses for c in s.due_charges), key=lambda c: (c.date, c.name.lower()))

    @property
    def pace(self) -> float:
        """How far through the month it is, 0-1: where spending 'on pace' would be."""
        return self.day / self.days if self.days else 1.0


def subscription_payments(today: date | None = None, con=None) -> tuple[list[dict], dict]:
    """The active subscriptions and each one's payments up to today: what fixed_costs works from. A page that
    needs several months reads this once and hands it to month_budgets as `fixed`."""
    con = con or get_con()
    subs = _rows(con, """SELECT id, name, merchant_name, amount, frequency, active, match_field, match_type
                        FROM subscriptions WHERE active""")
    return subs, outgoings.read_subscription_payments(subs, today or today_london(), con)


def fixed_costs(first: date, today: date, fixed: tuple[list[dict], dict]) -> tuple[dict[str, float], dict[str, list]]:
    """For the month starting `first`, per parent category: what has been paid to confirmed subscriptions, and
    (for this month only) the charges still expected. A charge goes in the category of the subscription's
    latest classified payment; one never paid as classified spend is in none."""
    last = month_end(first)
    subs, claims = fixed
    paid: dict[str, float] = {}
    for payments in claims.values():
        for p in payments:
            if first <= p.counted <= last:
                for category, amount in p.spend:
                    if category:
                        paid[category] = paid.get(category, 0.0) + amount
    due: dict[str, list] = {}
    if first == month_start(today):
        last_paid, days = outgoings.schedule(claims)
        coming = outgoings.upcoming_charges(subs, last_paid, today, until=last + timedelta(days=1), usual_days=days)
        for charge in coming.charges:
            category = _category_of(claims[charge.sub_id])
            if category:
                due.setdefault(category, []).append(charge)
    return {category: round(amount, 2) for category, amount in paid.items()}, due


def _category_of(payments: list) -> str | None:
    """The category of the latest payment that has one: its largest, for a split payment."""
    for p in reversed(payments):
        named = [part for part in p.spend if part[0]]
        if named:
            return max(named, key=lambda part: part[1])[0]
    return None


def _state(s: BudgetStatus, day: int, current: bool, th: dict | None = None) -> str:
    th = th or {"near": NEAR, "pace_over": PACE_OVER, "pace_from": PACE_FROM_DAY}
    if s.spent > s.budget or s.free < 0:
        return "over"
    if s.room > 0 and s.other >= s.room * th["near"]:
        return "near"
    if current and day >= th["pace_from"] and s.projected - s.fixed_paid - s.due > s.room * th["pace_over"]:
        return "pace"
    return "ok"


def _note(s: BudgetStatus, day: int, days: int, current: bool) -> str:
    if s.state == "over":
        if s.spent <= s.budget:
            return f"will be £{-s.free:,.0f} over once £{s.due:,.0f} due is paid"
        return f"£{-s.left:,.0f} over" + (f", £{s.due:,.0f} still due" if s.due else "")
    if not current:
        return f"£{s.left:,.0f} under"
    due = f"£{s.due:,.0f} due · " if s.due else ""
    to_go = days - day
    if s.state == "near":
        return f"{due}£{s.free:,.0f} {'free' if s.due else 'left'}, {to_go} day{'s' if to_go != 1 else ''} to go"
    if s.state == "pace":
        return f"{due}at this rate £{s.projected - s.budget:,.0f} over by the {ordinal(days)}"
    return f"{due}£{s.free:,.0f} free" if s.due else "on track"


def budget_place(payments: list, budgeted: set[str]) -> tuple[str | None, str]:
    """Where a subscription lands in the budgets, from its matched payments: (category, "") when it counts in
    one with a budget, (category, "no budget") when that category has none, else (None, why it is in none)."""
    category = _category_of(payments)
    if category:
        return category, "" if category in budgeted else "no budget"
    if not payments:
        return None, "no matching payment"
    if any(p.spend for p in payments):
        return None, "its payments aren't classified yet"
    return None, "its payments aren't classified as spending"


def budgeted_categories(con=None) -> set[str]:
    return {r["name"] for r in _rows(con or get_con(), """
        SELECT p.name FROM budgets b JOIN parent_categories p ON p.id = b.parent_id
        WHERE p.archived_at IS NULL""")}


@dataclass(frozen=True)
class Segment:
    kind: str       # "paid" (fixed, paid), "due" (fixed, still due) or "other"
    start: float    # as shares of the budget, never past 1
    width: float


def bar_segments(s: BudgetStatus) -> list[Segment]:
    """A budget bar from the left: fixed costs paid, fixed costs due, then other spending. Cut off at the
    budget line; empty parts are left out. Both charts (dashboard and Telegram) draw these."""
    out, at = [], 0.0
    for kind, amount in (("paid", s.fixed_paid), ("due", s.due), ("other", s.other)):
        width = min(amount / s.budget, 1.0 - at)
        if width > 1e-9:
            out.append(Segment(kind, at, width))
            at += width
    return out


def pace_position(s: BudgetStatus, pace: float) -> float:
    """Where the bar would reach if other spending were on pace: past the fixed costs, `pace` of the room."""
    return min((s.fixed_paid + s.due + s.room * pace) / s.budget, 1.0)


def over_label(s: BudgetStatus) -> tuple[str, str] | None:
    """The two lines past the budget line for a category that is, or will be, over."""
    if s.spent > s.budget:
        return f"+{s.used - 1.0:.0%} over", f"£{s.spent - s.budget:,.0f} extra"
    if s.free < 0:
        return "will be", f"£{-s.free:,.0f} over"
    return None


def budgets_by_month(months: list[date], today: date | None = None, con=None) -> dict[date, dict[int, float]]:
    """The budgets in force in each month (1sts): {month: {parent_id: amount}}. This month (and any later one)
    has today's. A past month has what it ended with, from the record of every change (budget_history), so a
    budget set since doesn't reach back into it. Only categories that are still spending ones count.

    The dashboard can be running newer code than the server, which makes the view on start: until it's there,
    past months get today's budgets."""
    con = con or get_con()
    this_month = month_start(today or today_london())
    live = {c["id"] for c in spend_categories(con)}
    now = {r["parent_id"]: float(r["monthly_amount"])
           for r in _rows(con, "SELECT parent_id, monthly_amount FROM budgets") if r["parent_id"] in live}
    if all(m >= this_month for m in months):
        return {m: now for m in months}
    try:
        changes = _rows(con, "SELECT parent_id, month, monthly_amount FROM budget_history ORDER BY change_id")
    except (psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege) as e:
        log.warning(f"Past budgets not read, so past months get today's: {type(e).__name__}: {e}")
        return {m: now for m in months}
    out = {}
    for m in months:
        if m >= this_month:
            out[m] = now
            continue
        latest = {c["parent_id"]: c["monthly_amount"] for c in changes
                  if c["month"] <= m and c["parent_id"] in live}
        out[m] = {pid: float(amount) for pid, amount in latest.items() if amount is not None}
    return out


def month_budgets(month: date | None = None, today: date | None = None, con=None,
                  spend: dict[tuple[date, str], Decimal] | None = None,
                  fixed: tuple[list[dict], dict] | None = None) -> MonthBudgets:
    """Every budget's standing for a month (default: this one), and the spend
    categories without a budget, with a suggested amount for each. `spend` is
    an optional spend_by_month result covering this month and the three before it,
    and `fixed` an optional subscription_payments result for today."""
    con = con or get_con()
    today = today or today_london()
    first = month_start(month or today)
    last = month_end(first)
    days = last.day
    current = first == month_start(today)
    day = today.day if current else (days if first < month_start(today) else 0)

    categories = {c["id"]: c["name"] for c in spend_categories(con)}
    budgets = budgets_by_month([first], today, con)[first]
    if spend is None:
        spend = spend_by_month(add_months(first, -SUGGEST_MONTHS), last, con)
    spent = _spent_in(spend, first, last)
    fixed_paid, coming = fixed_costs(first, today, fixed or subscription_payments(today, con))
    th = thresholds()

    mb = MonthBudgets(month=first, day=day, days=days, current=current,
                      all_spend=round(sum(spent.values()), 2),
                      unclassified=round(spent.get(None, 0.0), 2))
    for pid, name in sorted(categories.items(), key=lambda kv: kv[1]):
        s = round(spent.get(name, 0.0), 2)
        charges = coming.get(name, [])
        due = round(sum(c.amount for c in charges), 2)
        if pid in budgets:
            b = budgets[pid]
            paid = min(fixed_paid.get(name, 0.0), s)
            # Fixed costs are counted once each; only the other spending carries on at its rate.
            projected = round(paid + due + (s - paid) / day * days, 2) if current and day else s
            status = BudgetStatus(
                parent_id=pid, category=name, budget=b, spent=s, left=round(b - s, 2), used=round(s / b, 4),
                projected=projected, state="ok", note="", fixed_paid=paid, due=due, due_charges=charges)
            status.state = _state(status, day, current, th)
            status.note = _note(status, day, days, current)
            mb.statuses.append(status)
        else:
            mb.unbudgeted.append({"parent_id": pid, "category": name, "spent": s, "due": due, "due_charges": charges})
    if mb.unbudgeted:
        suggested = suggestions(first, con, spend)
        for u in mb.unbudgeted:
            u["suggested"] = suggested.get(u["parent_id"])
        mb.unbudgeted.sort(key=lambda u: (-u["spent"], -(u["suggested"] or 0), u["category"]))
    mb.statuses.sort(key=lambda s: -s.used)
    return mb


def history(months: int = 6, today: date | None = None, con=None,
            spend: dict[tuple[date, str], Decimal] | None = None, end: date | None = None) -> list[dict]:
    """Spend in budgeted categories per month, the last `months` up to `end`'s (default: this one), against the
    budgets each month had. A month with no budgets has None for its budget, and its spend is that of today's
    budgeted categories, so there is still something to compare with; with none today either, its spend is None
    too. One read for all the months together, unless `spend` (a spend_by_month result covering them) is given."""
    con = con or get_con()
    today = today or today_london()
    names = {c["id"]: c["name"] for c in spend_categories(con)}
    this_month = month_start(today)
    last = month_start(end or today)
    first = add_months(last, -(months - 1))
    starts = [add_months(first, i) for i in range(months)]
    budgets = {m: {names[pid]: amount for pid, amount in b.items()}
               for m, b in budgets_by_month([*starts, this_month], today, con).items()}
    if spend is None:
        spend = spend_by_month(first, month_end(last), con)
    out = []
    for m in starts:
        counted = budgets[m] or budgets[this_month]
        spent = sum((spend.get((m, category), Decimal(0)) for category in counted), Decimal(0))
        out.append({"month": m, "spent": round(float(spent), 2) if counted else None,
                    "budget": round(sum(budgets[m].values()), 2) if budgets[m] else None})
    return out


# ── Changing ──────────────────────────────────────────────────────────────────

def find_spend_category(name: str, con=None) -> dict:
    """The spend category with this name (case ignored), or a BudgetError."""
    con = con or get_con()
    rows = [c for c in spend_categories(con) if c["name"].strip().lower() == (name or "").strip().lower()]
    if rows:
        return rows[0]
    exists = _rows(con, "SELECT 1 FROM parent_categories WHERE archived_at IS NULL AND lower(name) = lower(%s)", [name])
    if exists:
        raise BudgetError(f"{name} isn't a spending category, so it can't have a budget.")
    raise BudgetError(f"There's no category called {name!r}.")


def check_amount(amount) -> float:
    try:
        value = round(float(amount), 2)
    except (TypeError, ValueError):
        raise BudgetError(f"{amount!r} isn't an amount.")
    if not (MIN_BUDGET <= value <= MAX_BUDGET):
        raise BudgetError(f"A budget has to be between £{MIN_BUDGET} and £{MAX_BUDGET:,}.")
    return value


def set_budget(parent_id: int, amount, con=None) -> float:
    """Set a category's monthly budget. Only spend categories; £1 to £100,000."""
    con = con or get_con()
    value = check_amount(amount)
    if parent_id not in {c["id"] for c in spend_categories(con)}:
        raise BudgetError("Only a spending category can have a budget.")
    con.execute("""INSERT INTO budgets (parent_id, monthly_amount, updated_at) VALUES (%s, %s, now())
                   ON CONFLICT (parent_id) DO UPDATE SET monthly_amount = EXCLUDED.monthly_amount,
                                                         updated_at = EXCLUDED.updated_at""",
                [parent_id, value])
    return value


def clear_budget(parent_id: int, con=None) -> None:
    (con or get_con()).execute("DELETE FROM budgets WHERE parent_id = %s", [parent_id])


def current_budget(parent_id: int, con=None) -> float | None:
    row = (con or get_con()).execute("SELECT monthly_amount FROM budgets WHERE parent_id = %s", [parent_id]).fetchone()
    return float(row[0]) if row else None


# ── Settings: how often messages come, which alerts ───────────────────────────

# How often the budget message comes. Each mode is decided on London's date:
#   off       never
#   daily     every morning
#   weekdays  Monday to Friday
#   days      on the days of the week chosen (any mix: Mon and Thu for twice a week)
#   monthly   once a month, on the chosen day of the month (1 to 28)
# The worker runs hourly from 08:00, so the first run of the day sends it.
DIGEST_MODES = {
    "off": "Off",
    "daily": "Every morning",
    "weekdays": "Weekdays only (Mon to Fri)",
    "days": "On the days I choose",
    "monthly": "Once a month, on a day I choose",
}
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DEFAULT_DIGEST = {"mode": "days", "days": [0], "monthday": 1}   # Mondays, as before


def digest_settings() -> dict:
    """How the budget message is set to come: {"mode", "days", "monthday"}.
    Reads the older values too ("off", "daily", "weekly")."""
    value = get_setting(DIGEST_SETTING, None)
    if value is None:
        return dict(DEFAULT_DIGEST)
    if isinstance(value, str):
        value = {"off": {"mode": "off"}, "daily": {"mode": "daily"},
                 "weekly": {"mode": "days", "days": [0]}}.get(value, {})
    mode = value.get("mode") if isinstance(value, dict) else None
    if mode not in DIGEST_MODES:
        return dict(DEFAULT_DIGEST)
    days = sorted({int(d) for d in value.get("days", []) if 0 <= int(d) <= 6}) if mode == "days" else []
    monthday = min(max(int(value.get("monthday", 1)), 1), 28) if mode == "monthly" else 1
    return {"mode": mode, "days": days, "monthday": monthday}


def set_digest(mode: str, days=(), monthday: int = 1) -> None:
    """Choose how the budget message comes. Errors say what's wrong, plainly."""
    if mode not in DIGEST_MODES:
        raise BudgetError(f"How often must be one of: {', '.join(DIGEST_MODES)}.")
    days = sorted({int(d) for d in days})
    if mode == "days":
        if not days or any(d < 0 or d > 6 for d in days):
            raise BudgetError("Choose at least one day of the week.")
    if mode == "monthly" and not (1 <= int(monthday) <= 28):
        raise BudgetError("Choose a day of the month from 1 to 28.")
    set_setting(DIGEST_SETTING, {"mode": mode, "days": days if mode == "days" else [],
                                 "monthday": int(monthday) if mode == "monthly" else 1})


def alerts_wanted() -> set[str]:
    value = get_setting(ALERTS_SETTING, list(DEFAULT_ALERT_KINDS))
    return {k for k in (value if isinstance(value, list) else DEFAULT_ALERT_KINDS) if k in ALERT_KINDS}


def set_alerts_wanted(kinds) -> None:
    set_setting(ALERTS_SETTING, [k for k in ALERT_KINDS if k in set(kinds)])


def due_today(settings: dict, day: date) -> bool:
    """Whether the budget message is due on this day, under these settings."""
    mode = settings["mode"]
    if mode == "off":
        return False
    if mode == "daily":
        return True
    if mode == "weekdays":
        return day.weekday() < 5
    if mode == "days":
        return day.weekday() in settings["days"]
    last = calendar.monthrange(day.year, day.month)[1]
    return day.day == min(settings["monthday"], last)


def digest_due(now: datetime | None = None) -> bool:
    """Whether today's budget message is still to go: due today, and not sent yet."""
    now = now or datetime.now(LONDON)
    if not due_today(digest_settings(), now.date()):
        return False
    return get_setting(DIGEST_LAST_SENT) != now.date().isoformat()


def digest_sent(now: datetime | None = None) -> None:
    set_setting(DIGEST_LAST_SENT, (now or datetime.now(LONDON)).date().isoformat())


# ── Alerts: once per category per month ───────────────────────────────────────

def alerts_due(mb: MonthBudgets, con=None) -> list[tuple[BudgetStatus, str]]:
    """The alerts this month's standing calls for that haven't been sent yet, that you
    want, and whose category isn't muted. At most one per category per run: the most serious."""
    if not mb.current:
        return []
    con = con or get_con()
    th = thresholds()
    wanted = alerts_wanted()
    muted = muted_parents()
    sent = {(r["parent_id"], r["kind"]) for r in _rows(
        con, "SELECT parent_id, kind FROM budget_alerts WHERE month = %s", [mb.month])}
    due = []
    for s in mb.statuses:
        if s.parent_id in muted:
            continue
        for kind in ("over", "near", "pace", "early"):
            hit = (kind == "over" and s.state == "over") or \
                  (kind == "near" and s.room_used >= th["near"]) or \
                  (kind == "pace" and s.state == "pace") or \
                  (kind == "early" and s.room_used >= th["early"])
            if hit and kind in wanted and (s.parent_id, kind) not in sent:
                due.append((s, kind))
                break
    return due


def week_alert_due(today: date, con=None) -> float | None:
    """This week's spend across the budgeted categories, if it's over the weekly limit and the
    weekly alert hasn't gone for this week yet. None otherwise. Monday to today, London time."""
    th = thresholds()
    if "week" not in alerts_wanted() or th["week_limit"] <= 0:
        return None
    con = con or get_con()
    monday = today - timedelta(days=today.weekday())
    if get_setting(WEEK_ALERTED) == _iso_week(today):
        return None
    names = {r["name"] for r in _rows(con, "SELECT p.name FROM parent_categories p JOIN budgets b ON b.parent_id = p.id")}
    spent = spent_by_category(monday, today, con)
    total = round(sum(v for k, v in spent.items() if k in names), 2)
    return total if total > th["week_limit"] else None


def mark_week_alerted(today: date) -> None:
    set_setting(WEEK_ALERTED, _iso_week(today))


def _iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def alert_sent(status: BudgetStatus, kind: str, month: date, con=None) -> None:
    """Recorded once sent. A stronger alert also counts as the weaker ones, so a category that
    jumps straight past several isn't told about each."""
    con = con or get_con()
    covers = {"over": {"over", "near", "early"}, "near": {"near", "early"}}.get(kind, {kind})
    for k in covers:
        con.execute("""INSERT INTO budget_alerts (parent_id, month, kind) VALUES (%s, %s, %s)
                       ON CONFLICT DO NOTHING""", [status.parent_id, month, k])


def alert_history(con=None) -> list[dict]:
    """Every budget alert sent, newest month first: the month, the category, the kind and when it went
    out (London time). Nothing is cut off, so the history runs back as far as the alerts do."""
    con = con or get_con()
    return _rows(con, """SELECT b.month, p.name AS category, b.kind,
                                b.sent_at AT TIME ZONE 'Europe/London' AS sent_at
                         FROM budget_alerts b
                         JOIN parent_categories p ON p.id = b.parent_id
                         ORDER BY b.month DESC, p.name, b.sent_at""")
