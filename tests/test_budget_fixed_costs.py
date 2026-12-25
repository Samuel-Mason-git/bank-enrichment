"""Fixed costs inside budgets: which payments are a subscription's, when the next is due, and what that does
to a budget's standing, its messages and its charts."""
from datetime import date

import budget_messages
import budgets as bg
import outgoings as og
import subscriptions
import telegram_charts as charts
from tests.local_helpers import insert_transaction
from tests.test_budgets import _budget_since, _pid, shop, telegram  # noqa: F401  (fixtures)
from tests.test_finance_agent import agent_db, money  # noqa: F401  (fixtures the shop fixture needs)

EARLY_OCT = date(2026, 10, 5)


def _sub(id, name, amount, frequency="monthly"):
    return {"id": id, "name": name, "merchant_name": None, "amount": amount, "frequency": frequency, "active": True}


def _pay(id, payee, day, amount):
    return og.Payment(id, payee, day, amount, day)


# ── which payments, and when next (pure) ──────────────────────────────────────

def test_an_ordinary_order_from_the_same_shop_is_not_the_subscription():
    claims = og.match_payments([_sub(1, "Amazon", 8.99)], [
        _pay("a", "Amazon", date(2026, 11, 3), 8.99), _pay("b", "Amazon", date(2026, 11, 20), 64.00)])
    assert [p.id for p in claims[1]] == ["a"]


def test_one_payment_a_period_and_the_nearer_amount_wins():
    claims = og.match_payments([_sub(1, "Amazon", 8.99)], [
        _pay("order", "Amazon", date(2026, 11, 1), 9.80), _pay("prime", "Amazon", date(2026, 11, 3), 8.99)])
    assert [p.id for p in claims[1]] == ["prime"]


def test_two_subscriptions_with_one_payee_each_take_their_own():
    claims = og.match_payments([_sub(1, "Apple", 0.99), _sub(2, "Apple", 8.99)], [
        _pay("big", "Apple", date(2026, 11, 3), 8.99), _pay("small", "Apple", date(2026, 11, 4), 0.99)])
    assert ([p.id for p in claims[1]], [p.id for p in claims[2]]) == (["small"], ["big"])


def test_rent_paid_on_the_first_of_december_is_not_expected_again_that_month():
    up = og.upcoming_charges([_sub(1, "Rent", 900)], {1: date(2026, 12, 1)}, date(2026, 12, 5), until=date(2027, 1, 1))
    assert up.charges == []


def test_a_payment_taken_early_for_a_weekend_keeps_the_usual_day():
    paid = [date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1), date(2026, 10, 30)]
    assert og.usual_day(paid) == 1
    up = og.upcoming_charges([_sub(1, "Rent", 900)], {1: paid[-1]}, date(2026, 11, 2), days=40, usual_days={1: 1})
    assert [c.date for c in up.charges] == [date(2026, 12, 1)]


def test_a_late_charge_stays_expected_for_a_few_days():
    subs, paid = [_sub(1, "Energy", 100)], {1: date(2026, 11, 3)}
    assert og.upcoming_charges(subs, paid, date(2026, 12, 6), days=5).charges[0].date == date(2026, 12, 3)
    assert og.upcoming_charges(subs, paid, date(2026, 12, 12), days=5).charges == []


def test_two_missed_in_a_row_and_nothing_more_is_expected():
    up = og.upcoming_charges([_sub(1, "Old gym", 30)], {1: date(2026, 8, 3)}, date(2026, 12, 5))
    assert up.charges == [] and up.lapsed == ["Old gym"]


def test_an_annual_charge_lands_on_the_same_date():
    up = og.upcoming_charges([_sub(1, "Cover", 100, "annual")], {1: date(2025, 12, 20)}, date(2026, 12, 5))
    assert [c.date for c in up.charges] == [date(2026, 12, 20)]


# ── a budget with fixed costs ─────────────────────────────────────────────────

def _fixed(con):
    """Shopping: a box paid on 2 October (£40) and a club due on the 20th (£30, last paid 20 September)."""
    insert_transaction(con, "box_s", amount=-40, created_at="2026-09-02 12:00:00", llm_category="Shopping",
                       llm_subcategory="Clothing", merchant_name="Box")
    insert_transaction(con, "box_o", amount=-40, created_at="2026-10-02 12:00:00", llm_category="Shopping",
                       llm_subcategory="Clothing", merchant_name="Box")
    insert_transaction(con, "club_s", amount=-30, created_at="2026-09-20 12:00:00", llm_category="Shopping",
                       llm_subcategory="Clothing", merchant_name="Club")
    subscriptions.upsert_subscription("Box", 40, "monthly", "Box")
    subscriptions.upsert_subscription("Club", 30, "monthly", "Club")


def test_fixed_costs_are_counted_once_and_what_is_due_is_held_back(shop):
    _fixed(shop)
    bg.set_budget(_pid(shop, "Shopping"), 200)
    [s] = bg.month_budgets(today=EARLY_OCT).statuses
    assert (s.spent, s.fixed_paid, s.due, s.free) == (100.0, 40.0, 30.0, 70.0)
    assert s.projected == round(40 + 30 + 60 / 5 * 31, 2)       # only the other £60 carries on at its rate
    assert [(c.name, c.date) for c in s.due_charges] == [("Club", date(2026, 10, 20))]
    assert (s.room, s.state) == (130.0, "ok")


def test_money_still_due_can_put_a_category_over(shop, telegram):
    _fixed(shop)
    bg.set_budget(_pid(shop, "Shopping"), 120)
    mb = bg.month_budgets(today=EARLY_OCT)
    [s] = mb.statuses
    assert s.state == "over" and s.note == "will be £10 over once £30 due is paid"
    assert [kind for _, kind in bg.alerts_due(mb)] == ["over"]
    assert "will go over budget" in budget_messages.alert_text(s, "over", mb)
    assert bg.over_label(s) == ("will be", "£10 over")


def test_rent_on_the_first_does_not_set_off_nearly_used(shop):
    insert_transaction(shop, "rent", amount=-900, created_at="2026-10-01 12:00:00", llm_category="Shopping",
                       llm_subcategory="Clothing", counterparty_name="Landlord")
    subscriptions.upsert_subscription("Rent", 900, "monthly", "Landlord")
    bg.set_budget(_pid(shop, "Shopping"), 1100)                 # £960 spent, 87%, but £60 of the other £200
    bg.set_alerts_wanted(["early", "near", "over", "pace"])
    mb = bg.month_budgets(today=EARLY_OCT)
    assert mb.statuses[0].state == "ok" and bg.alerts_due(mb) == []


def test_the_message_and_both_bars_show_what_is_still_to_come(shop):
    _fixed(shop)
    bg.set_budget(_pid(shop, "Shopping"), 200)
    mb = bg.month_budgets(today=EARLY_OCT)
    text = budget_messages.digest_text(mb)
    assert "£30 still due · £70 free to spend" in text and "Still to come: Club £30 (~20th)" in text
    [s] = mb.statuses
    assert [(p.kind, round(p.start, 2), round(p.width, 2)) for p in bg.bar_segments(s)] == [
        ("paid", 0.0, 0.2), ("due", 0.2, 0.15), ("other", 0.35, 0.3)]
    assert bg.pace_position(s, 0.5) == (40 + 30 + 65) / 200
    assert charts.budget_bars(mb).startswith(b"\x89PNG")


def test_an_unbudgeted_charge_is_listed_apart(shop):
    _fixed(shop)
    bg.set_budget(_pid(shop, "Food & Drink"), 200)
    assert "Not budgeted, still due: Club £30 (~20th)" in budget_messages.digest_text(bg.month_budgets(today=EARLY_OCT))


def test_a_past_month_has_nothing_due(shop):
    _fixed(shop)
    _budget_since(shop, "Shopping", 200, "2026-01-10")
    [s] = bg.month_budgets(month=date(2026, 9, 1), today=EARLY_OCT).statuses
    assert (s.fixed_paid, s.due) == (70.0, 0.0)


def test_the_agent_login_can_work_out_fixed_costs(shop):
    import agent_tools
    _fixed(shop)
    _budget_since(shop, "Shopping", 200, "2026-01-10")
    [b] = agent_tools.get_budgets({"month": "2026-10-01"})["budgets"]
    assert "still_due" in b and b["fixed_costs_paid"] > 0


# ── which budget a subscription counts in ─────────────────────────────────────

def test_where_a_subscription_lands_in_the_budgets():
    def paid(*spend):
        return [og.Payment("a", "X", EARLY_OCT, 10.0, EARLY_OCT, spend)]

    assert bg.budget_place(paid(("Bills", 10.0)), {"Bills"}) == ("Bills", "")
    assert bg.budget_place(paid(("Bills", 3.0), ("Fun", 7.0)), {"Bills"}) == ("Fun", "no budget")   # largest part
    assert bg.budget_place([], set()) == (None, "no matching payment")
    assert bg.budget_place(paid((None, 10.0)), set()) == (None, "its payments aren't classified yet")
    assert bg.budget_place(paid(), set()) == (None, "its payments aren't classified as spending")


def test_the_subscriptions_page_says_which_budget_each_counts_in(db, monkeypatch):
    from tests.test_outgoings import _page, _seed_money
    _seed_money(db)                                         # Netflix and Gym payments, not classified
    insert_transaction(db, "box", amount=-20, created_at="2026-12-02 08:00:00", merchant_name="Box",
                       llm_category="Food & Drink", llm_subcategory="Groceries")
    subscriptions.upsert_subscription("Box", 20, "monthly", "Box")
    bg.set_budget(_pid(db, "Food & Drink"), 200)
    subscriptions.upsert_subscription("Ghost", 7, "monthly", "Nobody")
    text = " ".join(md.value for md in _page(monkeypatch, "subscriptions").markdown)
    assert "counts in <b>Food &amp; Drink</b></span>" in text
    assert "not in any budget: its payments aren't classified yet" in text
    assert "not in any budget: no matching payment" in text
