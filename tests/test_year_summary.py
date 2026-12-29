"""The year in review (src/pipeline/year_summary.py): its figures, its message, sending it once when a
year ends, and /year on Telegram. On the `money` ledger: September and October 2026."""
from datetime import date
from unittest.mock import patch

import bot_commands as bc
import year_summary as ys
from tests.test_finance_agent import agent_db, money  # noqa: F401  (fixtures)

MID_OCT = date(2026, 10, 15)
NEW_YEAR = date(2027, 1, 1)


def test_the_year_counts_money_as_the_monthly_summary_does(money):
    assert ys.get_year_stats(2026, MID_OCT).spend == 77.0                 # a year still going: up to today
    s = ys.get_year_stats(2026, NEW_YEAR)
    assert (s.spend, s.income, s.saved) == (107.0, 2000.0, 200.0)       # the skipped £999 left out
    assert s.first == date(2026, 9, 1) and s.last == date(2026, 12, 1)    # from the first payment to December
    assert [(m["month"].month, m["spent"]) for m in s.months] == [(9, 50.0), (10, 57.0), (11, 0.0), (12, 0.0)]
    assert s.categories[0] == {"category": "Food & Drink", "amount": 100.0}
    assert s.places[0] == {"place": "Tesco", "amount": 50.0, "payments": 2}
    assert s.payments == 9


def test_the_message_reads_as_shares_of_income_and_says_when_it_started(money):
    text = ys.format_year_message(ys.get_year_stats(2026, MID_OCT), MID_OCT)
    assert "2026 in review</b>, since September (so far)" in text
    assert "Spent £77.00 (4% of income)" in text                        # up to 15 October: not the £30 on the 20th
    assert "Put away £200.00 (10% of income)" in text
    assert "Food &amp; Drink: £70.00 · 91%" in text
    assert "Nandos: £50.00 over 1 payment\n" in text
    assert "A usual month" not in text           # only one finished month so far: no most and least


def test_a_finished_year_has_its_months_compared_and_no_so_far(money):
    text = ys.format_year_message(ys.get_year_stats(2026, NEW_YEAR), NEW_YEAR)
    assert "(so far)" not in text
    assert "A usual whole month" not in text      # September starts on the 10th, so only October is whole


def test_last_year_is_sent_once_when_the_year_ends(money):
    with patch.object(ys, "send_telegram", return_value=True) as sent, patch.object(ys.budget_messages, "send_charts"):
        assert ys.run(NEW_YEAR) is True
        assert ys.run(date(2027, 1, 2)) is False
    assert sent.call_count == 1
    assert money.execute("SELECT period_key, total_spend FROM summaries WHERE period = 'year'").fetchall() == [
        ("2026", 107)]


def test_a_review_telegram_refused_is_not_recorded_so_it_is_tried_again(money):
    with patch.object(ys, "send_telegram", return_value=False):
        try:
            ys.run(NEW_YEAR)
            raise AssertionError("a refused message should raise")
        except RuntimeError:
            pass
    assert not money.execute("SELECT 1 FROM summaries WHERE period = 'year'").fetchone()


def test_a_year_without_payments_sends_nothing(money):
    with patch.object(ys, "send_telegram") as sent:
        assert ys.run(date(2026, 3, 1)) is False                       # 2025 had none
    sent.assert_not_called()


def test_year_on_telegram(money):
    reply = bc.build("year", "", MID_OCT)
    assert "2026 in review" in reply.text and reply.photo
    assert bc.build("year", "last", MID_OCT).text == "No payments in 2025 yet."
    assert "<code>/year last</code>" in bc.build("year", "next", MID_OCT).text


def test_most_and_least_compare_whole_months_only(money):
    from tests.local_helpers import insert_transaction
    insert_transaction(money, "n1", amount=-80, created_at="2026-11-12 12:00:00", llm_category="Food & Drink",
                       llm_subcategory="Groceries", merchant_name="Tesco")
    text = ys.format_year_message(ys.get_year_stats(2026, NEW_YEAR), NEW_YEAR)
    assert "Most: November (£80.00)" in text and "Least: October (£57.00)" in text   # not September, partly there
