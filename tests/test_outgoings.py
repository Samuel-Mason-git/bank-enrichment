"""Upcoming outgoings: the pure functions with fixed dates, and the two sections that show them
(Subscriptions "Next 30 days", Budget "Before payday")."""
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import budgets as bg
import database_functions
import outgoings as og
import streamlit as st
import subscriptions
from tests.local_helpers import insert_transaction

_DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")
TODAY = date(2026, 12, 5)


def _sub(id, name, amount, frequency, active=True):
    return {"id": id, "name": name, "amount": amount, "frequency": frequency, "active": active}


# ── Next 30 days (pure) ────────────────────────────────────────────────────────

def test_a_monthly_charge_is_the_same_day_next_month():
    up = og.upcoming_charges([_sub(1, "Netflix", 10.99, "monthly")], {1: date(2026, 11, 20)}, TODAY)
    assert [(c.name, c.date, c.amount, c.estimated) for c in up.charges] == [
        ("Netflix", date(2026, 12, 20), 10.99, True)]
    assert up.total == 10.99


def test_a_weekly_charge_falls_every_week_in_the_window():
    up = og.upcoming_charges([_sub(1, "Gym", 5, "weekly")], {1: date(2026, 12, 1)}, TODAY, days=30)
    assert [c.date for c in up.charges] == [date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22),
                                            date(2026, 12, 29)]   # 5 Jan is the 31st day: outside
    assert up.total == 20


def test_a_fortnightly_charge():
    up = og.upcoming_charges([_sub(1, "Box", 12, "fortnightly")], {1: date(2026, 11, 30)}, TODAY)
    assert [c.date for c in up.charges] == [date(2026, 12, 14), date(2026, 12, 28)]


def test_an_annual_charge_counts_only_when_its_date_is_inside_the_window():
    inside = og.upcoming_charges([_sub(1, "Insurance", 100, "annual")], {1: date(2025, 12, 20)}, TODAY)
    outside = og.upcoming_charges([_sub(1, "Domain", 12, "annual")], {1: date(2026, 1, 10)}, TODAY)
    assert [c.date for c in inside.charges] == [date(2026, 12, 20)] and inside.total == 100
    assert outside.charges == [] and outside.total == 0


def test_an_inactive_subscription_is_left_out():
    up = og.upcoming_charges([_sub(1, "Old gym", 30, "monthly", active=False)], {1: date(2026, 11, 20)}, TODAY)
    assert up.charges == [] and up.undated == []


def test_a_date_already_past_moves_on_and_a_subscription_never_paid_has_no_date():
    up = og.upcoming_charges([_sub(1, "Late", 10, "monthly"), _sub(2, "New", 9, "monthly")],
                             {1: date(2026, 10, 1)}, TODAY)        # 1 Nov is long gone; 1 Dec is 4 days late
    assert [c.date for c in up.charges] == [date(2026, 12, 1), date(2027, 1, 1)]
    assert up.undated == ["New"]


def test_the_window_can_end_at_payday():
    subs = [_sub(1, "Netflix", 10, "monthly")]
    paid = {1: date(2026, 11, 20)}                                  # due 20 Dec
    assert og.upcoming_charges(subs, paid, TODAY, until=date(2026, 12, 25)).total == 10   # payday after
    assert og.upcoming_charges(subs, paid, TODAY, until=date(2026, 12, 15)).total == 0    # payday before


# ── Payday and the forecast (pure) ─────────────────────────────────────────────

def _salaries(months, day=25, pay=2000, year=2026):
    return [(date(year, m, day), pay) for m in months]


def test_paydays_come_from_the_largest_income_each_month():
    income = _salaries([8, 9, 10, 11]) + [(date(2026, 9, 3), 40)]      # a small refund is not payday
    assert og.detect_paydays(income) == [(date(2026, m, 25), 2000) for m in (8, 9, 10, 11)]


def test_irregular_or_too_little_income_gives_no_payday():
    assert og.detect_paydays(_salaries([9, 10])) == []
    scattered = [(date(2026, 8, 2), 900), (date(2026, 9, 20), 900), (date(2026, 10, 9), 900), (date(2026, 11, 28), 900)]
    assert og.detect_paydays(scattered) == []


def test_forecast_is_the_median_of_the_last_three_complete_cycles():
    income = _salaries([6, 7, 8, 9, 10, 11])
    spend = [(date(2026, 6, 30), 9999),                 # the oldest cycle is not one of the last three
             (date(2026, 7, 30), 300), (date(2026, 8, 30), 500), (date(2026, 9, 30), 400),
             (date(2026, 10, 30), 350),
             (date(2026, 12, 1), 150)]                  # this cycle so far (25 Nov onwards)
    f = og.before_payday(income, spend, TODAY)
    assert f.status == "ok" and f.cycles_used == 3
    assert f.cycle_spend == 400.0                       # median of 500, 400, 350
    assert (f.last_payday, f.next_payday, f.last_pay) == (date(2026, 11, 25), date(2026, 12, 25), 2000)
    assert f.spent_so_far == 150.0 and f.still_to_go == 250.0


def test_still_to_go_never_goes_below_zero():
    income = _salaries([8, 9, 10, 11])
    spend = [(date(2026, 8, 30), 100), (date(2026, 9, 30), 100), (date(2026, 10, 30), 100), (date(2026, 12, 1), 500)]
    assert og.before_payday(income, spend, TODAY).still_to_go == 0.0


def test_fewer_than_three_complete_cycles_is_not_enough_history():
    f = og.before_payday(_salaries([9, 10, 11]), [(date(2026, 10, 30), 100)], TODAY)    # two complete cycles
    assert f.status == "not_enough" and f.cycles_used == 2
    assert og.NOT_ENOUGH_HISTORY == "Not enough history yet"
    assert og.before_payday([], [], TODAY).status == "no_payday"


def test_a_pay_change_for_two_cycles_running_drops_the_older_cycles():
    # Pay 2000 until September, 2400 from October: 20% up at two paydays running (Oct, Nov).
    income = [(date(2026, 6, 25), 2000), (date(2026, 7, 25), 2000), (date(2026, 8, 25), 2000),
              (date(2026, 9, 25), 2000), (date(2026, 10, 25), 2400), (date(2026, 11, 25), 2400)]
    spend = [(date(2026, 7, 30), 100), (date(2026, 8, 30), 100), (date(2026, 9, 30), 100),
             (date(2026, 10, 30), 900)]
    assert og.first_cycle_at_current_pay(og.detect_paydays(income)) == 4
    f = og.before_payday(income, spend, TODAY)
    assert f.status == "not_enough" and f.cycles_used == 1      # only Oct 25 - Nov 25 is at the new pay


def test_one_odd_payday_is_not_a_pay_change_and_a_change_under_ten_percent_is_ignored():
    one_off = [(date(2026, m, 25), a) for m, a in ((7, 2000), (8, 2000), (9, 3000), (10, 2000), (11, 2000))]
    assert og.first_cycle_at_current_pay(og.detect_paydays(one_off)) == 0
    small = [(date(2026, m, 25), a) for m, a in ((7, 2000), (8, 2000), (9, 2150), (10, 2150), (11, 2150))]
    assert og.first_cycle_at_current_pay(og.detect_paydays(small)) == 0
    # After a lasting change, the older cycles are dropped and enough new ones give a forecast.
    long = [(date(2026, m, 25), 2000 if m < 7 else 2600) for m in range(1, 12)]
    spend = [(date(2026, m, 28), 100 * m) for m in range(1, 12)]
    f = og.before_payday(long, spend, TODAY)
    assert f.status == "ok" and f.cycles_used == 3 and f.cycle_spend == 900.0   # the last three cycles: spend 800, 900, 1000


def test_a_late_payday_is_expected_today():
    f = og.before_payday(_salaries([7, 8, 9, 10]), [], date(2026, 11, 29))      # due 25 Nov, not arrived
    assert f.next_payday == date(2026, 11, 29)


# ── The two sections ───────────────────────────────────────────────────────────

def _seed_money(db):
    database_functions._seed_taxonomy()
    for m in (7, 8, 9, 10, 11):
        insert_transaction(db, f"pay{m}", amount=2000, created_at=f"2026-{m:02d}-25 09:00:00",
                           llm_category="Income", llm_subcategory="Salary", counterparty_name="ACME LTD")
    for tid, amount, day in (("c1", -500, "2026-09-10"), ("c2", -400, "2026-10-10"), ("c3", -350, "2026-11-10"),
                             ("c5", -150, "2026-12-01")):
        insert_transaction(db, tid, amount=amount, created_at=f"{day} 12:00:00",
                           llm_category="Food & Drink", llm_subcategory="Groceries", merchant_name="Tesco")
    # Subscription payments (Spend too): Netflix last paid 26 Nov (so due 26 Dec), Gym weekly last paid 1 Dec.
    insert_transaction(db, "nf", amount=-10.99, created_at="2026-11-26 08:00:00", merchant_name="Netflix")
    insert_transaction(db, "gy", amount=-5, created_at="2026-12-01 08:00:00", merchant_name="Gym")
    subscriptions.upsert_subscription("Netflix", 10.99, "monthly", "Netflix")
    subscriptions.upsert_subscription("Gym", 5, "weekly", "Gym")
    old = subscriptions.upsert_subscription("Old", 30, "monthly", "Old")
    subscriptions.toggle_subscription(old)


def _page(monkeypatch, page):
    monkeypatch.setattr(bg, "today_london", lambda: TODAY)
    st.cache_data.clear()
    at = AppTest.from_file(_DASHBOARD, default_timeout=60)
    at.session_state["subs_auto_deactivated"] = True       # the real clock would switch these off
    at.switch_page(f"views/{page}.py").run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_subscriptions_next_30_days_lists_estimated_dates_and_the_functions_total(db, monkeypatch):
    _seed_money(db)
    at = _page(monkeypatch, "subscriptions")
    expected = og.upcoming_charges(
        subscriptions.get_subscriptions(),
        {s["id"]: {"Netflix": date(2026, 11, 26), "Gym": date(2026, 12, 1)}[s["name"]]
         for s in subscriptions.get_subscriptions() if s["active"]}, TODAY)
    assert [c.name for c in expected.charges] == ["Gym", "Gym", "Gym", "Netflix", "Gym"]   # 8, 15, 22 Dec, Netflix 26 Dec, 29 Dec
    assert "Next 30 days" in [s.value for s in at.subheader]
    assert at.metric[0].value == f"£{expected.total:,.2f}"
    frame = next(d.value for d in at.dataframe if "Expected" in d.value.columns)
    assert len(frame) == 5 and all(v.endswith("(estimate)") for v in frame["Expected"])
    assert "Old" not in frame["Subscription"].tolist()
    assert any("estimates" in c.value for c in at.caption)


def test_subscriptions_next_30_days_says_so_when_nothing_is_due(db, monkeypatch):
    database_functions._seed_taxonomy()
    at = _page(monkeypatch, "subscriptions")
    assert any(i.value == "Nothing expected in the next 30 days." for i in at.info)


def test_budget_before_payday_shows_the_forecast_and_subscriptions_due_before_payday(db, monkeypatch):
    _seed_money(db)
    at = _page(monkeypatch, "budget")
    assert "Before payday" in [s.value for s in at.subheader]
    income, spend = og.read_money(date(2025, 12, 4))
    f = og.before_payday(income, spend, TODAY)
    assert f.status == "ok" and f.cycle_spend == 400.0            # median of 500, 400, 350
    cards = " ".join(md.value for md in at.markdown)
    assert f.still_to_go == 234.01 and f.spent_so_far == 165.99     # 150 + Netflix 10.99 + Gym 5
    assert f"£{f.still_to_go:,.2f}" in cards and "25 Dec" in cards
    frame = next(d.value for d in at.dataframe if "Expected" in d.value.columns)
    assert frame["Subscription"].tolist() == ["Gym", "Gym", "Gym"]    # before 25 Dec: 8, 15, 22 (Netflix is the 26th)
    assert all(v.endswith("(estimate)") for v in frame["Expected"])


def test_budget_before_payday_says_not_enough_history(db, monkeypatch):
    database_functions._seed_taxonomy()
    for m in (10, 11):
        insert_transaction(db, f"pay{m}", amount=2000, created_at=f"2026-{m:02d}-25 09:00:00",
                           llm_category="Income", llm_subcategory="Salary", counterparty_name="ACME LTD")
    insert_transaction(db, "pay9", amount=2000, created_at="2026-09-25 09:00:00",
                       llm_category="Income", llm_subcategory="Salary", counterparty_name="ACME LTD")
    at = _page(monkeypatch, "budget")
    assert any(i.value.startswith("Not enough history yet") for i in at.info)
