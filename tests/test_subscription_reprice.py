"""A subscription's price that has repeated: when it's asked about, and what the buttons do."""
from datetime import datetime, timedelta

import pytest

import alert_settings as AS
import app_settings
import subscription_alerts as sa
import subscriptions
from tests.server_helpers import replies, tap
from tests.test_subscription_alerts import _charge, _sub

NOW = datetime(2026, 12, 5)


def _s(amount=7.0, frequency="monthly"):
    return {"amount": amount, "frequency": frequency}


def _monthly(*amounts, newest=datetime(2026, 11, 23)):
    return [(newest - timedelta(days=30 * i), a) for i, a in enumerate(amounts)]


@pytest.mark.parametrize("payments, expect", [
    (_monthly(9, 9, 9), 9),
    (_monthly(9, 9, 7), None),                  # only twice so far
    (_monthly(9, 12, 9), None),                 # a bill that varies
    (_monthly(7, 7, 7), None),                  # unchanged
    (_monthly(20, 20, 20), 20),                 # too far from £7 to count in budgets, still a new price
    (_monthly(9, 9, 9, newest=datetime(2026, 8, 1)), None),                     # long stopped
    ([(NOW - timedelta(days=d), 9) for d in (1, 2, 3)], None),                  # three in three days
])
def test_when_a_price_has_moved(payments, expect):
    assert sa.new_price(_s(), payments, 3, 0.5, 5, NOW) == expect


def test_a_second_charge_from_the_same_company_is_not_a_new_price():
    paid = _monthly(18, 18, 18, newest=datetime(2026, 11, 15)) + _monthly(90, 90, 90, newest=datetime(2026, 11, 23))
    assert sa.new_price(_s(18), paid, 3, 0.5, 5, NOW) is None


def _three(db, amount=9.0):
    for i, days in enumerate((61, 31, 0.1)):
        _charge(db, f"p{i}", amount, days_ago=days)


def _buttons(post):
    return post.call_args.kwargs["json"]["reply_markup"]["inline_keyboard"][0]


def test_it_asks_once_with_two_buttons_and_no_second_price_message(db, alert_post):
    sid = _sub(db, amount=7)
    _three(db)
    assert sa.run() == 1 and sa.run() == 0
    assert "has charged £9.00 the last 3 times" in alert_post.call_args.kwargs["json"]["text"]
    assert [(b["text"], b["callback_data"]) for b in _buttons(alert_post)] == [
        ("Update to £9.00", f"subprice:set:{sid}:700:900"), ("Keep £7.00", f"subprice:keep:{sid}:700:900")]


def _amount(db, sid):
    return float(db.execute("SELECT amount FROM subscriptions WHERE id = %s", [sid]).fetchone()[0])


def test_update_changes_the_amount_once(db):
    sid = _sub(db, amount=7)
    assert replies(tap(db, f"subprice:set:{sid}:700:900")) == ["✅ <b>StreamBox</b> is now £9.00."]
    assert _amount(db, sid) == 9.0
    assert "has changed since I asked" in replies(tap(db, f"subprice:set:{sid}:700:900"))[0]


def test_keep_leaves_it_and_stops_the_price_messages(db, alert_post):
    sid = _sub(db, amount=7)
    assert "stays at £7.00" in replies(tap(db, f"subprice:keep:{sid}:700:900"))[0]
    _three(db)
    assert sa.run() == 0 and _amount(db, sid) == 7.0


def test_a_tap_for_a_deleted_subscription_says_so(db):
    sid = _sub(db)
    subscriptions.delete_subscription(sid)
    assert replies(tap(db, f"subprice:set:{sid}:1099:1299")) == ["That subscription no longer exists."]


def test_switched_off_it_does_not_ask(db, alert_post):
    _sub(db, amount=7)
    _three(db)
    app_settings.save(AS.SUB_REPRICE_ON, False)
    app_settings.save(AS.SUB_PRICE_ON, False)
    assert sa.run() == 0
