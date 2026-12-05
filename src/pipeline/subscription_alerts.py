"""Telegram alerts about your subscriptions, from the payments that come in.

Two kinds, each sent once:
  - price: the newest payment to a subscription's merchant is a different
    amount from the one stored for it, by at least 50p and 5%. Keyed by that
    payment, so a later payment at the new price doesn't alert again.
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


def _latest_payments() -> list[tuple[dict, dict]]:
    """(subscription, its latest payment) for every active one that has been paid."""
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
        at = outgoings.usual_latest(s, [(t["created_at"], float(t["paid"])) for t in mine])
        if at is not None:
            out.append((s, mine[at]))
    return out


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
    for row in _price_candidates() if price_on else []:
        stored, paid = float(row["amount"]), float(row["paid"])
        if not price_changed(stored, paid, pounds, percent) or _sent(row["id"], "price", row["txn_id"]):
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
