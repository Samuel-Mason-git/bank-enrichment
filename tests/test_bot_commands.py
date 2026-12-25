"""The look-up commands on Telegram (src/server/bot_commands.py): /upcoming, /payday, /subs, /week,
/month, /spent, /unusual, /review and /setbudget -- how they're recognised, the messages they build,
their buttons, and the webhook handing them over. The message builders take plain values, so most of
this runs without a database; the tests on the `money` fixture need Postgres and run in CI."""
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

import bot_commands as bc
import budgets as bg
import outgoings as o
from tests.local_helpers import date_budget_changes, insert_transaction
from tests.test_ask_telegram import _message
from tests.test_finance_agent import agent_db, money  # noqa: F401  (fixtures)

MID_OCT = date(2026, 10, 15)


# ── Recognising a command ─────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("/spent takeaway", ("spent", "takeaway")), ("/SPENT  Food & Drink ", ("spent", "Food & Drink")),
    ("/upcoming@MyBot 7", ("upcoming", "7")), ("/week", ("week", "")), ("/setbudget groceries 300",
                                                                        ("setbudget", "groceries 300")),
    ("/budget", None), ("/help", None), ("/ask what?", None), ("/spentx", None), ("weekly shop", None),
    ("please /spent food", None), ("", None), (None, None),
])
def test_only_these_commands_are_recognised(text, expected):
    assert bc.parse(text) == expected


def test_the_webhook_hands_a_command_over_and_takes_it_as_no_payment_answer():
    with patch("bot_commands.run") as run:
        bot, chats, record_context = _message("/spent takeaway")
    run.assert_called_once_with(bot, 12345, "spent", "takeaway")
    record_context.assert_not_called()           # the waiting payment's answer is untouched
    chats.start.assert_not_called()


def test_a_command_that_fails_says_so_rather_than_going_quiet():
    with patch.dict(bc.COMMANDS, {"week": MagicMock(side_effect=RuntimeError("db gone"))}):
        assert bc.build("week", "", MID_OCT).text == bc.FAILED


# ── Sending ───────────────────────────────────────────────────────────────────

def test_a_chart_with_a_short_text_goes_as_one_message():
    bot = MagicMock()
    with patch("bot_commands.send_telegram_photo", return_value=True) as photo:
        bc.send(bot, 1, bc.Reply("hello", photo=b"png"))
    photo.assert_called_once_with(b"png", caption="hello")
    bot.send_message.assert_not_called()


def test_buttons_go_with_the_text_and_a_card_follows_it():
    bot = MagicMock()
    bc.send(bot, 1, bc.Reply("pick", buttons=[[("A", "subend:1")]], card=({"data": {}}, [])))
    bot.send_message.assert_called_once_with(
        1, "pick", reply_markup={"inline_keyboard": [[{"text": "A", "callback_data": "subend:1"}]]})
    bot.send_card.assert_called_once_with({"data": {}}, quick_categories=[])


# ── /upcoming and /payday ─────────────────────────────────────────────────────

@pytest.mark.parametrize("arg, days", [("", 30), ("7", 7), ("14 days", 14), ("90", 90), ("91", None),
                                       ("0", None), ("soon", None)])
def test_upcoming_takes_a_number_of_days(arg, days):
    assert bc.upcoming_days(arg) == days


def test_upcoming_lists_the_charges_late_ones_and_payday():
    up = o.Upcoming([o.Charge("Gym", date(2026, 10, 13), 30.0), o.Charge("Netflix", date(2026, 10, 20), 10.99)],
                    40.99, ["Domain"], ["Old & gym"])
    text = bc.upcoming_text(up, MID_OCT, 30, payday=date(2026, 10, 28))
    assert "📅 <b>The next 30 days</b>: £40.99 expected, in 2 charges." in text
    assert "expected Tue 13 Oct, not in yet · Gym £30.00" in text
    assert "~Tue 20 Oct · Netflix £10.99" in text
    assert "💷 Payday ~Wed 28 Oct" in text
    assert "no date: Domain" in text and "not expected: Old &amp; gym" in text


def test_payday_needs_a_regular_payday():
    assert "No regular payday found yet" in bc.payday_text(o.Forecast("no_payday"), None, MID_OCT)


def test_payday_says_what_is_still_to_go_and_what_is_due():
    f = o.Forecast("ok", date(2026, 9, 28), date(2026, 10, 28), 2400.0, 1900.0, 1350.0, 550.0, 3)
    due = o.Upcoming([o.Charge("Netflix", date(2026, 10, 20), 10.99)], 10.99, [], [])
    text = bc.payday_text(f, due, MID_OCT)
    assert "<b>Next payday ~Wed 28 Oct</b>, in 13 days" in text
    assert "Last pay £2,400 on 28 Sep." in text
    assert "about <b>£550.00</b> more before payday" in text
    assert "That's about £42.31 a day." in text
    assert "Subscriptions due before then: £10.99 (Netflix £10.99)." in text


def test_payday_without_enough_cycles_says_how_many_there_are():
    f = o.Forecast("not_enough", date(2026, 9, 28), date(2026, 10, 28), 2400.0, cycles_used=1)
    assert "there is 1 so far" in bc.payday_text(f, None, MID_OCT)


# ── /subs ─────────────────────────────────────────────────────────────────────

def test_subs_lists_the_active_ones_biggest_first_with_a_button_each():
    reply = bc.subs_reply([
        {"id": 1, "name": "Netflix", "amount": 10.99, "frequency": "monthly", "active": True},
        {"id": 2, "name": "Domain", "amount": 12, "frequency": "annual", "active": True},
        {"id": 3, "name": "Old gym", "amount": 30, "frequency": "monthly", "active": False},
    ])
    assert "🔁 <b>2 subscriptions</b>: £11.99 a month, £143.88 a year" in reply.text
    assert reply.text.index("Netflix") < reply.text.index("Domain")
    assert "Old gym" not in reply.text
    assert reply.buttons == [[("✖ Netflix", "subend:1"), ("✖ Domain", "subend:2")]]


def test_subs_with_none_says_where_to_add_them():
    assert bc.subs_reply([]).buttons == []


# ── /spent ────────────────────────────────────────────────────────────────────

CATS = [("Food & Drink", "Groceries"), ("Food & Drink", "Takeaway"), ("Transport", "Taxi"), ("Transport", "Train")]


@pytest.mark.parametrize("term, label", [
    ("food & drink", "Food & Drink"), ("groceries", "Groceries"), ("take", "Takeaway"),
    ("tesco", "payments to “tesco”"),
])
def test_spent_finds_a_category_then_a_merchant(term, label):
    assert bc.find_target(term, CATS).label == label


def test_spent_lists_the_categories_when_several_fit():
    assert bc.find_target("t", CATS) == ["Transport", "Takeaway", "Taxi", "Train"]


def test_spent_compares_this_month_with_last_by_the_same_day():
    rows = [{"d": date(2026, 10, 12), "spend": 20.0, "payee": "Tesco"},
            {"d": date(2026, 9, 10), "spend": 15.0, "payee": "Tesco"},
            {"d": date(2026, 9, 25), "spend": 40.0, "payee": "Lidl"}]
    text = bc.spent_text(bc.Target("Groceries", "", ()), rows, MID_OCT)
    assert "October so far: <b>£20.00</b> (1 payment)" in text
    assert "That's £5.00 more than September by the same day (£15.00)." in text
    assert "All of September: £55.00" in text
    assert "Average of the last three months: £18.33" in text
    assert "Mon 12 Oct · Tesco £20.00" in text


def test_spent_escapes_what_it_searches_for():
    assert bc._like("50%_off") == "%50\\%\\_off%"


def test_spent_reads_the_ledger(money):
    text = bc.build("spent", "groceries", MID_OCT).text
    assert "October so far: <b>£20.00</b> (1 payment)" in text      # g2 is after the 15th; k1 is skipped
    assert "Mon 05 Oct · Tesco £20.00" in text


# ── /unusual ──────────────────────────────────────────────────────────────────

def test_unusual_finds_a_payment_far_above_the_usual():
    history = {"Cafe": [(f"c{i}", 3.0 + i * 0.1) for i in range(8)] + [("big", 60.0)]}
    recent = [{"id": "big", "d": date(2026, 10, 10), "payee": "Cafe", "spend": 60.0},
              {"id": "c1", "d": date(2026, 10, 11), "payee": "Cafe", "spend": 3.1}]
    found = bc.find_unusual(recent, history, z=3.5, min_history=5, min_gap=5)
    assert [(u.payee, u.spend, u.count) for u in found] == [("Cafe", 60.0, 8)]
    assert "Sat 10 Oct · Cafe £60.00, usually about £3.3" in bc.unusual_text(found)


def test_unusual_with_nothing_found_says_so():
    assert bc.unusual_text([]).startswith("✅ Nothing unusual in the last 30 days")


# ── /review ───────────────────────────────────────────────────────────────────

def test_review_text_counts_what_is_waiting_where():
    assert bc.review_text(3, 2, 1) == ("📋 <b>3 payments waiting for your answer.</b> The oldest first; answer it, "
                                       "then /review for the next.\n2 answered and waiting for the classifier's "
                                       "next run; 1 waiting for a new-category decision.")
    assert bc.review_text(0, 0, 0) == "✅ Nothing waiting for your answer."


def test_review_sends_the_oldest_waiting_payment_as_a_card(money):
    insert_transaction(money, "w_new", amount=-5, created_at="2026-10-14 12:00:00", merchant_name="Pret",
                       answered=False)
    insert_transaction(money, "w_old", amount=-8, created_at="2026-10-13 12:00:00", merchant_name="Boots",
                       answered=False)
    with patch("server_db.get_quick_categories", return_value=[]):
        reply = bc.build("review", "", MID_OCT)
    assert reply.text.startswith("📋 <b>2 payments waiting for your answer.</b>")
    assert reply.card[0]["data"]["id"] == "w_old"


# ── /setbudget ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("arg, parsed", [
    ("groceries 300", ("groceries", 300.0)), ("Food & Drink £1,250.50", ("Food & Drink", 1250.5)),
    ("groceries off", ("groceries", None)), ("groceries", None), ("", None), ("groceries lots", None),
])
def test_setbudget_reads_a_category_and_an_amount(arg, parsed):
    assert bc.parse_setbudget(arg) == parsed


def _pid(con, name):
    return con.execute("SELECT id FROM parent_categories WHERE name = %s", [name]).fetchone()[0]


def test_setbudget_asks_then_sets_on_the_tap(money):
    reply = bc.build("setbudget", "food & drink 400", MID_OCT)
    assert reply.text.startswith("Set <b>Food &amp; Drink</b> to <b>£400.00</b> a month? It has no budget yet.")
    assert bg.current_budget(_pid(money, "Food & Drink")) is None          # nothing until the tap
    (yes, no), = reply.buttons
    assert bc.callback(yes[1]) == "✅ <b>Food &amp; Drink</b> now has a £400.00 monthly budget."
    assert bg.current_budget(_pid(money, "Food & Drink")) == 400.0
    assert bc.callback(no[1]) == "👍 Left it as it was."


def test_setbudget_off_removes_a_budget_after_a_tap(money):
    bg.set_budget(_pid(money, "Food & Drink"), 400)
    reply = bc.build("setbudget", "food & drink off", MID_OCT)
    assert "Now: £400.00 a month." in reply.text
    bc.callback(reply.buttons[0][0][1])
    assert bg.current_budget(_pid(money, "Food & Drink")) is None


def test_setbudget_turns_down_what_cannot_have_a_budget(money):
    assert "isn't a spending category" in bc.build("setbudget", "income 300", MID_OCT).text
    assert "Did you mean Food &amp; Drink?" in bc.build("setbudget", "food 300", MID_OCT).text
    assert "between £1 and £100,000" in bc.build("setbudget", "food & drink 0", MID_OCT).text


# ── /subs, /week and /month on the ledger ─────────────────────────────────────

def test_a_subs_button_switches_one_off_once(money):
    reply = bc.build("subs", "", MID_OCT)
    netflix = next(data for row in reply.buttons for label, data in row if "Netflix" in label)
    assert bc.callback(netflix).startswith("✅ <b>Netflix</b> switched off.")
    assert bc.callback(netflix).startswith("That subscription is already switched off")
    assert not money.execute("SELECT active FROM subscriptions WHERE name = 'Netflix'").fetchone()[0]


def test_week_and_month_answer_from_the_summaries(money):
    month = bc.build("month", "", MID_OCT)
    assert "October 2026 Summary" in month.text and "Income: £2000.00" in month.text
    assert "So far: day 15 of 31." in month.text
    assert "September 2026 Summary" in bc.build("month", "last", MID_OCT).text


def test_month_last_uses_the_budget_last_month_had(money):
    food = money.execute("SELECT id FROM parent_categories WHERE name = 'Food & Drink'").fetchone()[0]
    bg.set_budget(food, 40)
    since = date_budget_changes(money, "2026-09-05")
    bg.set_budget(food, 200)
    date_budget_changes(money, "2026-10-02", since)
    assert "Budgets, September: £50 of £40" in bc.build("month", "last", MID_OCT).text
    assert "£50 of £200" in bc.build("month", "", MID_OCT).text
    assert "Week 42, 2026" in bc.build("week", "", MID_OCT).text
    assert "last week" in bc.build("week", "next", MID_OCT).text           # anything else: how to use it
