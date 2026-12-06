"""How a subscription finds its payments: like a rule, by merchant, payee or description."""
from datetime import date

import pandas as pd

import database_functions
import outgoings as og
import subscription_alerts as sa
import subscriptions
from dashboard_helpers import latest_payment, should_deactivate_subscription
from tests.local_helpers import insert_transaction
from tests.test_outgoings import _page
from tests.test_subscription_alerts import _london_now


def _sub(name="Gym", text=None, field=None, kind=None, amount=18.39):
    return {"id": 1, "name": name, "merchant_name": text, "match_field": field, "match_type": kind,
            "amount": amount, "frequency": "monthly", "active": True}


def test_by_default_the_text_may_be_the_merchant_payee_or_description():
    s = _sub(text="THE GYM LTD")
    assert og.payee_matches(s, "The Gym Group", "the gym ltd", None)
    assert og.payee_matches(_sub("Perks"), None, None, "Perks")
    assert not og.payee_matches(s, "The Gym Group", None, "ref")


def test_a_chosen_field_and_kind_are_kept_to():
    s = _sub(text="gym", field="counterparty_name", kind="contains")
    assert og.payee_matches(s, None, "THE GYM LTD", None)
    assert not og.payee_matches(s, "The Gym Group", None, None)
    assert og.payee_matches(_sub(text="^the gym (ltd|group)$", kind="regex"), "The Gym Group", None, None)
    assert not og.payee_matches(_sub(text="(", kind="regex"), "(", None, None)


def test_a_second_charge_of_another_amount_is_not_the_latest_payment():
    s = _sub("Claude", "Anthropic", amount=18)
    df = pd.DataFrame([
        {"created_at": pd.Timestamp(d), "merchant_name": "Anthropic", "counterparty_name": None,
         "description": "x", "amount": a, "skipped": False} for d, a in (("2026-11-15", -18.0), ("2026-11-23", -90.0))])
    assert latest_payment(df, s) == (18.0, pd.Timestamp("2026-11-15"))
    assert should_deactivate_subscription(s, df, pd.Timestamp("2026-11-01")) is False


def test_a_real_price_rise_is_still_the_latest_payment():
    assert og.usual_latest(_sub(amount=10), [(date(2026, 10, 15), 10.0), (date(2026, 11, 15), 20.0)]) == 1


def test_a_name_that_varies_is_found_by_contains_in_budgets(db):
    database_functions._seed_taxonomy()
    insert_transaction(db, "oct", amount=-18.39, created_at="2026-10-12 08:00:00", counterparty_name="THE GYM LTD")
    insert_transaction(db, "nov", amount=-18.39, created_at="2026-11-10 08:00:00", merchant_name="The Gym Group")
    sid = subscriptions.upsert_subscription("Gym", 18.39, "monthly", "gym", None, "contains")
    claims = og.read_subscription_payments(subscriptions.get_subscriptions(), date(2026, 12, 5))
    assert [p.id for p in claims[sid]] == ["oct", "nov"]


def test_a_payment_with_only_a_description_can_be_a_subscription_and_is_alerted(db, alert_post):
    subscriptions.upsert_subscription("Monzo Perks", 7, "monthly", "Perks", "description")
    insert_transaction(db, "perk", amount=-9, created_at=_london_now(db), description="Perks")
    assert sa.run() == 1
    assert "up from £7.00" in alert_post.call_args.kwargs["json"]["text"]


def test_the_page_adds_a_subscription_and_shows_what_it_would_find(db, monkeypatch):
    database_functions._seed_taxonomy()
    insert_transaction(db, "nov", amount=-18.39, created_at="2026-11-10 08:00:00", counterparty_name="THE GYM LTD")
    at = _page(monkeypatch, "subscriptions")
    at.text_input(key="new_sub_0_name").input("Gym")
    at.number_input(key="new_sub_0_amount").set_value(18.39)
    at.selectbox(key="new_sub_0_type").set_value("contains").run()
    assert any(c.value.startswith("1 payment(s) match, 1 of them close") for c in at.caption)
    at.button(key="new_sub_0_add").click().run()
    assert not at.exception
    [saved] = subscriptions.get_subscriptions()
    assert (saved["name"], saved["merchant_name"], saved["match_field"], saved["match_type"]) == (
        "Gym", None, None, "contains")


def test_editing_keeps_the_saved_matching_and_enabling_says_so(db, monkeypatch):
    database_functions._seed_taxonomy()
    sid = subscriptions.upsert_subscription("Gym", 18.39, "monthly", "the gym", "counterparty_name", "contains")
    subscriptions.toggle_subscription(sid)
    at = _page(monkeypatch, "subscriptions")
    at.button(key=f"toggle_{sid}").click().run()
    assert any(s.value.startswith("Gym is now on") for s in at.success)
    at.button(key=f"edit_{sid}").click().run()
    at.button(key=f"edit_sub_{sid}_save").click().run()
    assert not at.exception
    [saved] = subscriptions.get_subscriptions()
    assert (saved["merchant_name"], saved["match_field"], saved["match_type"], saved["active"]) == (
        "the gym", "counterparty_name", "contains", True)


def test_picking_a_payment_fills_the_new_subscription(db, monkeypatch):
    database_functions._seed_taxonomy()
    insert_transaction(db, "dad", amount=-500, created_at="2026-12-02 08:00:00", counterparty_name="A Parent")
    at = _page(monkeypatch, "subscriptions")
    at.selectbox(key="new_sub_0_fill").set_value("dad").run()
    assert not at.exception
    assert any(c.value.startswith("1 payment(s) match, 1 of them close") for c in at.caption)
    at.button(key="new_sub_0_add").click().run()
    [saved] = subscriptions.get_subscriptions()
    assert (saved["name"], saved["merchant_name"], saved["match_field"], saved["match_type"], float(saved["amount"])) == (
        "A Parent", "A Parent", "counterparty_name", None, 500.0)

