"""The year in review: one Telegram message after a year ends, and /year on demand.

What a year came to, counted as the monthly summary counts it (period_totals): spend, income, what was
put away and how much of income each was; the months that cost most and least; the categories and
places most of it went to; and how the year's payments got their context. A chart of each month's
spend goes after it.

The worker's first run in a new year sends last year's, once (recorded in `summaries` as period
'year'). A year with no payments sends nothing, and only the year just gone is sent, never older
ones. A year whose first payment came after January says so ("since June").
"""
import html
import logging
from dataclasses import dataclass
from datetime import date

import budget_messages
import budgets as bg
from alerts import send_telegram
from database_functions import get_con, now
from period_totals import get_category_totals_by_role, get_totals_by_role

log = logging.getLogger(__name__)

TOP = 5   # categories and places listed


@dataclass
class YearStats:
    year: int
    first: date                 # the first month with a payment, or 1 January
    first_day: date             # the first payment's day: after the 1st, that month is only partly there
    last: date                  # the last month counted: December, or this month for a year still going
    spend: float
    income: float
    saved: float                # saving and investing together, net
    months: list[dict]          # {"month", "spent", "income"}, first to last
    categories: list[dict]      # {"category", "amount"}, most first, all of them
    places: list[dict]          # {"place", "amount", "payments"}, most first, TOP of them
    payments: int
    by_you: int                 # context you gave: on Telegram, the dashboard, or before that (migration)
    by_rules: int

    @property
    def net(self) -> float:
        return self.income - self.spend


def _first_payment(con, year: int) -> date | None:
    row = con.execute("""SELECT min(created_at) FROM transactions
                         WHERE NOT skipped AND created_at >= %s AND created_at < %s""",
                      [f"{year}-01-01", f"{year + 1}-01-01"]).fetchone()
    return row[0].date() if row and row[0] else None


def get_year_stats(year: int, today: date | None = None) -> YearStats | None:
    """The year's figures, up to `today` for a year still going. None if it has no payments."""
    con = get_con()
    today = today or bg.today_london()
    first_day = _first_payment(con, year)
    if first_day is None:
        return None
    first = bg.month_start(first_day)
    last = bg.month_start(min(today, date(year, 12, 31)))
    span = (f"{year}-01-01", f"{min(today, date(year, 12, 31))} 23:59:59")

    totals = get_totals_by_role(*span)
    months, month = [], first
    while month <= last:
        t = get_totals_by_role(f"{month}", f"{bg.month_end(month)} 23:59:59")
        months.append({"month": month, "spent": float(t["spend"]), "income": float(t["income"])})
        month = bg.add_months(month, 1)

    places = con.execute("""
        SELECT COALESCE(merchant_name, counterparty_name, 'Unknown') AS place, sum(-amount), count(DISTINCT txn_id)
        FROM transaction_lines
        WHERE role = 'spend' AND amount < 0 AND NOT skipped AND created_at >= %s AND created_at <= %s
        GROUP BY 1 ORDER BY 2 DESC, 3 DESC, 1 LIMIT %s""", [*span, TOP]).fetchall()
    counts = con.execute("""
        WITH latest AS (SELECT DISTINCT ON (txn_id) txn_id, source FROM context_events
                        WHERE source <> 'request' ORDER BY txn_id, event_id DESC)
        SELECT count(*), count(*) FILTER (WHERE l.source IN ('telegram', 'dashboard', 'migration')),
               count(*) FILTER (WHERE l.source = 'rule')
        FROM transactions t LEFT JOIN latest l ON l.txn_id = t.id
        WHERE NOT t.skipped AND t.created_at >= %s AND t.created_at <= %s""", list(span)).fetchone()

    return YearStats(
        year=year, first=first, first_day=first_day, last=last,
        spend=float(totals["spend"]), income=float(totals["income"]),
        saved=float(totals["saving"] + totals["investment"]),
        months=months,
        categories=[{"category": r["category"], "amount": abs(float(r["total"]))}
                    for r in get_category_totals_by_role("spend", *span)],
        places=[{"place": p, "amount": float(a), "payments": n} for p, a, n in places],
        payments=counts[0], by_you=counts[1], by_rules=counts[2],
    )


def _money(value: float) -> str:
    return f"£{value:,.0f}" if abs(value) >= 1000 else f"£{value:,.2f}"


def _share(part: float, whole: float) -> str:
    return f" ({part / whole:.0%} of income)" if whole > 0.005 else ""


def format_year_message(s: YearStats, today: date | None = None) -> str:
    """The message, as Telegram HTML."""
    e = html.escape
    still_going = s.year == (today or bg.today_london()).year
    since = f", since {s.first:%B}" if s.first.month > 1 else ""
    lines = [f"🎆 <b>{s.year} in review</b>{e(since)}" + (" (so far)" if still_going else ""), ""]
    lines.append(f"💸 Spent {_money(s.spend)}{_share(s.spend, s.income)}")
    lines.append(f"💰 Came in {_money(s.income)}")
    lines.append(f"{'📈' if s.net >= 0 else '📉'} Net {_money(s.net)}{_share(s.net, s.income) if s.net > 0 else ''}")
    if abs(s.saved) > 0.005:
        lines.append(f"🏦 Put away {_money(s.saved)}{_share(s.saved, s.income) if s.saved > 0 else ''}")

    # Whole months only: not this one while it's going, nor a first month the history starts partway into.
    finished = [m for m in s.months if not (still_going and m["month"] == s.last)
                and not (m["month"] == s.first and s.first_day.day > 1)]
    spent_months = [m for m in finished if m["spent"] > 0.005]
    if len(spent_months) >= 2:
        high = max(spent_months, key=lambda m: m["spent"])
        low = min(spent_months, key=lambda m: m["spent"])
        average = sum(m["spent"] for m in spent_months) / len(spent_months)
        lines += ["", f"📅 A usual whole month: {_money(average)} spent",
                  f"   Most: {high['month']:%B} ({_money(high['spent'])})",
                  f"   Least: {low['month']:%B} ({_money(low['spent'])})"]

    if s.categories:
        lines += ["", "<b>Where it went</b>"]
        for c in s.categories[:TOP]:
            share = f" · {c['amount'] / s.spend:.0%}" if s.spend > 0.005 else ""
            lines.append(f"  • {e(c['category'])}: {_money(c['amount'])}{share}")
    if s.places:
        lines += ["", "<b>Most spent at</b>"]
        for p in s.places:
            lines.append(f"  • {e(p['place'])}: {_money(p['amount'])} over {p['payments']} "
                         f"payment{'s' if p['payments'] != 1 else ''}")

    if s.payments:
        lines += ["", f"🧾 {s.payments:,} payments: you explained {s.by_you:,}, and rules sorted {s.by_rules:,}."]
    return "\n".join(lines)


def year_chart(s: YearStats) -> bytes | None:
    import telegram_charts as charts
    points = [{"month": m["month"], "spent": m["spent"], "budget": None} for m in s.months]
    return charts.months_trend(points, f"Spending each month, {s.year}")


def run(today: date | None = None) -> bool:
    """Send last year's review, once, if it had any payments. True if one went."""
    today = today or bg.today_london()
    year = today.year - 1
    con = get_con()
    if con.execute("SELECT 1 FROM summaries WHERE period = 'year' AND period_key = %s", [str(year)]).fetchone():
        return False
    stats = get_year_stats(year, today)
    if stats is None:
        log.info(f"No payments in {year}: no year in review to send")
        return False
    if not send_telegram(format_year_message(stats, today)):
        raise RuntimeError("Telegram didn't take the year in review -- not recorded, so it's retried next run")
    con.execute("""INSERT INTO summaries (period, period_key, total_spend, total_income, net, total_saved, sent_at)
                   VALUES ('year', %s, %s, %s, %s, %s, %s)""",
                [str(year), stats.spend, stats.income, stats.net, stats.saved, now()])
    budget_messages.send_charts(year_chart(stats))
    log.info(f"Year in review sent and recorded for {year}")
    return True
