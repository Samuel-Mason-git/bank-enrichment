"""Telegram alerts about your subscriptions, from the payments that come in.

Three kinds, each sent once:
  - price: the newest payment to a subscription's merchant is a different
    amount from the one stored for it, by at least 50p and 5%. Keyed by that
    payment, so a later payment at the new price doesn't alert again.
  - reprice: the last few payments (3 by default) have all been the same new
    amount. Asks, with buttons, whether to change the stored amount to it;
    nothing changes without a tap.
  - missed: the last payment to the merchant is older than the subscription's
    period plus a grace period. Keyed by that last payment, so the same gap
    alerts once, and a new gap later alerts again.

Subscriptions are detected on the dashboard, which uses pandas. The worker
doesn't carry pandas, so these checks read the stored subscriptions and the
transactions directly, and find each one's payments as the budgets do
(outgoings.payee_matches). A subscription with no payment ever seen isn't
checked.
"""
import html
import app_settings
import logging
from datetime import date

from alerts import send_telegram
import alert_settings as AS
import outgoings
from database_functions import _rows, get_con, now

log = logging.getLogger(__name__)

PRICE_LOOKBACK_DAYS = 3   # only a payment this recent can show a new price, so a first run doesn't alert on old ones
PERIOD_DAYS = {"weekly": 7, "fortnightly": 14, "monthly": 31, "annual": 366}
# A missed payment is reported only for two weeks after it becomes one. A gap that's older
# than that (a cancelled subscription, or one never deactivated) stays quiet, so the first run
# after deploying doesn't send one message per old subscription.
MISSED_WINDOW_DAYS = 14


def price_changed(stored: float, paid: float, pounds: float, percent: float) -> bool:
    """Whether a payment differs from the stored amount enough to mention: at least
    `pounds`, and at least `percent` of the stored amount."""
    return abs(paid - stored) >= max(pounds, percent / 100 * stored)


def missed(days_since: int, frequency: str, grace_days: int) -> bool:
    """Whether the gap since the last payment is a missed payment that's still new."""
    late_after = PERIOD_DAYS[frequency] + grace_days
    return late_after < days_since <= late_after + MISSED_WINDOW_DAYS


def _london_now():
    return get_con().execute("SELECT NOW() AT TIME ZONE 'Europe/London'").fetchone()[0]


def _sent(sub_id: int, kind: str, ref: str) -> bool:
    return bool(get_con().execute(
        "SELECT 1 FROM subscription_alerts WHERE sub_id = %s AND kind = %s AND ref = %s",
        [sub_id, kind, ref]).fetchone())


def _record(sub_id: int, kind: str, ref: str) -> None:
    get_con().execute(
        "INSERT INTO subscription_alerts (sub_id, kind, ref, sent_at) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
        [sub_id, kind, ref, now()])


def _price_alert(name: str, stored: float, paid: float) -> str:
    direction = "up from" if paid > stored else "down from"
    return (f"🔁 <b>{html.escape(name, quote=False)}</b> charged £{paid:,.2f}, {direction} £{stored:,.2f} "
            f"on your subscriptions. If that's the new price, update it on the Subscriptions page.")


def _missed_alert(name: str, last: date, frequency: str) -> str:
    return (f"⏳ <b>{html.escape(name, quote=False)}</b> hasn't charged since {last.day} {last:%b}. "
            f"It's usually {frequency}. Cancelled, or just late?")


def _payments_by_subscription() -> list[tuple[dict, list[dict]]]:
    """(subscription, the payments whose text is its) for every active one that has been paid."""
    subs = _rows("SELECT * FROM subscriptions WHERE active ORDER BY id")
    if not subs:
        return []
    paid = _rows(
        """SELECT id, merchant_name, counterparty_name, description, -amount AS paid, created_at,
                  created_at >= (NOW() AT TIME ZONE 'Europe/London') - make_interval(days => %s) AS recent
           FROM transactions
           WHERE amount < 0 AND NOT skipped
             AND created_at >= (NOW() AT TIME ZONE 'Europe/London') - make_interval(days => %s)""",
        [PRICE_LOOKBACK_DAYS, outgoings.HISTORY_DAYS])
    out = []
    for s in subs:
        mine = [t for t in paid
                if outgoings.payee_matches(s, t["merchant_name"], t["counterparty_name"], t["description"])]
        if mine:
            out.append((s, mine))
    return out


def _latest_payments() -> list[tuple[dict, dict]]:
    """(subscription, its latest payment) for every active one that has been paid."""
    return [(s, mine[outgoings.usual_latest(s, [(t["created_at"], float(t["paid"])) for t in mine])])
            for s, mine in _payments_by_subscription()]


def new_price(sub: dict, payments: list[tuple], count: int, pounds: float, percent: float, now) -> float | None:
    """The amount a subscription has moved to, from its matching payments as (when, paid): the newest, when the
    last `count` of them all differ from the stored amount, agree with each other, came about a period apart and
    are still coming. A charge of another amount close to one of the stored amount is a second charge, not part
    of the run. None otherwise."""
    stored = float(sub["amount"])
    period = PERIOD_DAYS[sub["frequency"]]
    usual = [when for when, paid in payments if outgoings.amount_fits(stored, paid)]
    run_of = sorted(((when, paid) for when, paid in payments
                     if outgoings.amount_fits(stored, paid)
                     or not any(abs((when - other).days) < period // 2 for other in usual)), reverse=True)[:count]
    if len(run_of) < count or (now - run_of[0][0]).days > period + MISSED_WINDOW_DAYS:
        return None
    if any(not period // 2 <= (later[0] - earlier[0]).days <= period * 3 // 2
           for later, earlier in zip(run_of, run_of[1:])):
        return None
    newest = run_of[0][1]
    if all(price_changed(stored, paid, pounds, percent) and not price_changed(newest, paid, pounds, percent)
           for _, paid in run_of):
        return newest
    return None


def _pence(amount) -> int:
    return round(float(amount) * 100)


def _answered(sub_id: int, kinds: tuple[str, ...], stored: float, paid: float, pounds: float, percent: float) -> bool:
    """Whether this change of price, or one too close to it to matter, has been recorded as one of `kinds`."""
    rows = _rows("SELECT ref FROM subscription_alerts WHERE sub_id = %s AND kind = ANY(%s)", [sub_id, list(kinds)])
    for row in rows:
        old, new = (int(x) for x in row["ref"].split(">"))
        if old == _pence(stored) and not price_changed(new / 100, paid, pounds, percent):
            return True
    return False


def _ask_new_price(sub: dict, stored: float, new: float, count: int) -> bool:
    ids = f"{sub['id']}:{_pence(stored)}:{_pence(new)}"
    return send_telegram(
        f"🔁 <b>{html.escape(sub['name'], quote=False)}</b> has charged £{new:,.2f} the last {count} times.\n"
        f"Your subscription says £{stored:,.2f}.",
        buttons=[(f"Update to £{new:,.2f}", f"subprice:set:{ids}"), (f"Keep £{stored:,.2f}", f"subprice:keep:{ids}")])


def _ask_new_prices(pounds: float, percent: float) -> int:
    count = app_settings.get(AS.SUB_REPRICE_COUNT)
    today = _london_now()
    sent = 0
    for s, mine in _payments_by_subscription():
        stored = float(s["amount"])
        new = new_price(s, [(t["created_at"], float(t["paid"])) for t in mine], count, pounds, percent, today)
        if new is None or _answered(s["id"], ("reprice", "kept"), stored, new, pounds, percent):
            continue
        if _ask_new_price(s, stored, new, count):
            _record(s["id"], "reprice", f"{_pence(stored)}>{_pence(new)}")
            # The question says the price changed, so the one-off price alert for these payments isn't needed too.
            for t in mine:
                if t["recent"]:
                    _record(s["id"], "price", t["id"])
            sent += 1
            log.info("Asked about a subscription's new price")
        else:
            log.warning("Subscription price question not sent: Telegram refused it; it will be tried again")
    return sent


def answer_price(con, sub_id: int, action: str, old_pence: int, new_pence: int) -> str:
    """A tap on the price question: "set" takes on the new amount, "keep" leaves it and stops asking about that
    one. Returns what to say back. Changes nothing if the subscription has changed since it was asked."""
    row = con.execute("SELECT name, amount FROM subscriptions WHERE id = %s", [sub_id]).fetchone()
    if not row:
        return "That subscription no longer exists."
    name, amount = html.escape(row[0], quote=False), float(row[1])
    if _pence(amount) != old_pence:
        return f"<b>{name}</b> has changed since I asked, so I've left it at £{amount:,.2f}."
    if action == "set":
        con.execute("UPDATE subscriptions SET amount = %s WHERE id = %s", [new_pence / 100, sub_id])
        return f"✅ <b>{name}</b> is now £{new_pence / 100:,.2f}."
    con.execute("""INSERT INTO subscription_alerts (sub_id, kind, ref, sent_at) VALUES (%s, 'kept', %s, now())
                   ON CONFLICT DO NOTHING""", [sub_id, f"{old_pence}>{new_pence}"])
    return f"👍 <b>{name}</b> stays at £{amount:,.2f}. I won't ask about £{new_pence / 100:,.2f} again."


def _price_candidates() -> list[dict]:
    return [{"id": s["id"], "name": s["name"], "amount": s["amount"], "txn_id": t["id"], "paid": t["paid"]}
            for s, t in _latest_payments() if t["recent"]]


def _last_seen() -> list[dict]:
    return [{"id": s["id"], "name": s["name"], "frequency": s["frequency"], "last_seen": t["created_at"]}
            for s, t in _latest_payments()]


def run() -> int:
    """Send the alerts that are due. Returns how many were sent. Each kind is
    checked only while it's switched on."""
    sent = 0
    price_on = app_settings.get(AS.SUB_PRICE_ON)
    pounds = float(app_settings.get(AS.SUB_PRICE_POUNDS))
    percent = float(app_settings.get(AS.SUB_PRICE_PERCENT))
    if app_settings.get(AS.SUB_REPRICE_ON):
        sent += _ask_new_prices(pounds, percent)
    for row in _price_candidates() if price_on else []:
        stored, paid = float(row["amount"]), float(row["paid"])
        if (not price_changed(stored, paid, pounds, percent) or _sent(row["id"], "price", row["txn_id"])
                or _answered(row["id"], ("kept",), stored, paid, pounds, percent)):
            continue
        if send_telegram(_price_alert(row["name"], stored, paid)):
            _record(row["id"], "price", row["txn_id"])
            sent += 1
            log.info("Sent a subscription price alert")
        else:
            log.warning("Subscription price alert not sent: Telegram refused it; it will be tried again")

    if not app_settings.get(AS.SUB_MISSED_ON):
        return sent
    grace = app_settings.get(AS.SUB_MISSED_GRACE)
    today = _london_now()
    for row in _last_seen():
        last = row["last_seen"]
        days_since = (today - last).days
        if not missed(days_since, row["frequency"], grace):
            continue
        ref = last.date().isoformat()
        if _sent(row["id"], "missed", ref):
            continue
        if send_telegram(_missed_alert(row["name"], last.date(), row["frequency"])):
            _record(row["id"], "missed", ref)
            sent += 1
            log.info("Sent a missed-subscription alert")
        else:
            log.warning("Missed-subscription alert not sent: Telegram refused it; it will be tried again")
    return sent
