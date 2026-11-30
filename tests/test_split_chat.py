"""Splitting in Telegram: the questions, the buttons and the checks, one step at a time. The bot's messages
are checked here without sending anything; the saving goes through the same checks as the dashboard."""
import pytest

import server_db
import split_chat
from splits import Line
from tests.local_helpers import ensure_category, insert_transaction

TXN = "tesco"
OPTIONS = [
    {"label": "Food & Drink › Groceries", "parent_id": 1, "subcategory_id": 10},
    {"label": "Food & Drink › Coffee Shops", "parent_id": 1, "subcategory_id": 11},
    {"label": "Personal Care & Consumables › Toiletries", "parent_id": 2, "subcategory_id": 20},
]
QUICK = [{"id": 10, "subcategory": "Groceries"}, {"id": 11, "subcategory": "Coffee Shops"}]


def _draft(total=5000):
    return split_chat.Draft(TXN, -total, "Tesco")


def _buttons(markup):
    return [b for row in markup["inline_keyboard"] for b in row]


def _choose(draft, label_index):
    text, markup = split_chat.choose(draft, OPTIONS[label_index])
    return text, markup


# ── asking ───────────────────────────────────────────────────────────────────

def test_the_first_question_offers_the_quick_categories_as_buttons():
    text, markup = split_chat.ask_category(_draft(), QUICK)
    assert "£50.00 to split" in text
    data = [b["callback_data"] for b in _buttons(markup)]
    assert f"splitcat:{TXN}:10" in data and f"splitcat:{TXN}:11" in data
    assert f"splitno:{TXN}" in data


def test_every_button_fits_telegrams_limit_of_64_bytes():
    _, markup = split_chat.ask_category(_draft(), QUICK)
    assert all(len(b["callback_data"].encode()) <= 64 for b in _buttons(markup))


# ── searching ────────────────────────────────────────────────────────────────

def test_typed_letters_find_matching_categories_whatever_the_case():
    text, markup = split_chat.search(_draft(), "toilet", OPTIONS)
    assert [b["text"] for b in _buttons(markup)][:1] == ["Personal Care & Consumables › Toiletries"]


def test_a_search_with_no_match_says_so_and_offers_to_cancel():
    text, markup = split_chat.search(_draft(), "zzz", OPTIONS)
    assert "Nothing matches" in text
    assert [b["callback_data"] for b in _buttons(markup)] == [f"splitno:{TXN}"]


def test_a_blank_search_matches_nothing():
    text, _ = split_chat.search(_draft(), "   ", OPTIONS)
    assert "Nothing matches" in text


# ── amounts ──────────────────────────────────────────────────────────────────

def test_choosing_a_category_asks_for_its_amount_with_one_tap_amounts():
    draft = _draft()
    text, markup = _choose(draft, 0)
    assert draft.step == "amount"
    assert "How much" in text and "Groceries" in text
    data = [b["callback_data"] for b in _buttons(markup)]
    assert f"splitamt:{TXN}:500" in data and f"splitamt:{TXN}:5000" in data


def test_a_typed_amount_is_added_and_the_rest_is_shown():
    draft = _draft()
    _choose(draft, 0)
    text, markup = split_chat.take_amount(draft, "20")
    assert draft.parts == [Line(1, 10, 2000)]
    assert "£30.00 left" in text
    assert [b["callback_data"] for b in _buttons(markup)][:2] == [f"splitadd:{TXN}", f"splitrest:{TXN}"]


def test_an_amount_more_than_is_left_is_refused_and_nothing_is_added():
    draft = _draft()
    _choose(draft, 0)
    text, markup = split_chat.take_amount(draft, "60")
    assert "more than" in text and draft.parts == [] and markup is None


@pytest.mark.parametrize("typed", ["abc", "0", "-5", "12.345", ""])
def test_something_that_is_not_an_amount_is_refused(typed):
    draft = _draft()
    _choose(draft, 0)
    text, _ = split_chat.take_amount(draft, typed)
    assert draft.parts == [] and text


def test_an_amount_with_no_category_chosen_is_refused():
    text, _ = split_chat.take_amount(_draft(), "10")
    assert "Pick a category first" in text


# ── finishing ────────────────────────────────────────────────────────────────

def test_adding_parts_until_nothing_is_left_goes_to_confirm():
    draft = _draft()
    _choose(draft, 0)
    split_chat.take_amount(draft, "20")
    _choose(draft, 1)
    text, markup = split_chat.take_amount(draft, "10")
    _choose(draft, 2)
    text, markup = split_chat.take_amount(draft, "20")
    assert draft.step == "confirm"
    assert "Save this split?" in text and "Toiletries" in text and "Groceries" in text
    assert [b["callback_data"] for b in _buttons(markup)] == [f"splitok:{TXN}", f"splitno:{TXN}", f"splitundo:{TXN}"]


def test_the_rest_goes_to_one_category():
    draft = _draft()
    _choose(draft, 0)
    split_chat.take_amount(draft, "20")
    draft.rest_next = True
    _choose(draft, 1)
    assert draft.parts == [Line(1, 10, 2000), Line(1, 11, 3000)]
    assert draft.step == "confirm"


def test_the_rest_button_is_the_only_one_that_fills_the_last_part():
    draft = _draft()
    _choose(draft, 0)
    split_chat.take_amount(draft, "20")
    text, markup = split_chat.after_part(draft)
    assert f"splitrest:{TXN}" in [b["callback_data"] for b in _buttons(markup)]


def test_a_split_of_one_part_is_not_confirmed():
    draft = _draft()
    _choose(draft, 0)
    draft.rest_next = True
    draft.parts = []
    text, markup = split_chat.choose(draft, OPTIONS[0])
    assert "at least 2 parts" in text
    assert draft.step == "category"


def test_the_summary_lists_each_part_with_its_amount():
    draft = _draft()
    _choose(draft, 0)
    split_chat.take_amount(draft, "20")
    _choose(draft, 1)
    split_chat.take_amount(draft, "30")
    assert split_chat.summary_lines(draft) == "Food & Drink › Groceries  £20.00\nFood & Drink › Coffee Shops  £30.00"


def test_a_label_with_html_characters_is_escaped():
    draft = split_chat.Draft(TXN, -5000, "Tom & Jerry <shop>")
    text, _ = split_chat.ask_category(draft, QUICK)
    assert "Tom &amp; Jerry &lt;shop&gt;" in text


# ── saving ───────────────────────────────────────────────────────────────────

def _tesco(db):
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, TXN, amount=-50.0, description="Tesco", merchant_name="Tesco",
                       created_at="2026-08-10 12:00:00")
    return parent, groceries, coffee


def test_a_telegram_split_is_saved_and_checked(db):
    parent, groceries, coffee = _tesco(db)
    server_db.set_split(db, TXN, [{"parent_id": parent, "subcategory_id": groceries, "pence": 4000},
                                  {"parent_id": parent, "subcategory_id": coffee, "pence": 1000}], "telegram")
    rows = db.execute("SELECT source, lines FROM split_events WHERE txn_id = %s", [TXN]).fetchall()
    assert rows[0][0] == "telegram" and len(rows[0][1]) == 2


def test_a_split_that_does_not_add_up_is_refused_and_not_saved(db):
    parent, groceries, coffee = _tesco(db)
    with pytest.raises(ValueError):
        server_db.set_split(db, TXN, [{"parent_id": parent, "subcategory_id": groceries, "pence": 4000},
                                      {"parent_id": parent, "subcategory_id": coffee, "pence": 500}], "telegram")
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = %s", [TXN]).fetchone()[0] == 0


def test_a_split_of_a_payment_that_is_not_there_is_refused(db):
    with pytest.raises(ValueError):
        server_db.set_split(db, "nope", [{"parent_id": 1, "subcategory_id": 1, "pence": 100},
                                         {"parent_id": 1, "subcategory_id": 2, "pence": 100}], "telegram")
