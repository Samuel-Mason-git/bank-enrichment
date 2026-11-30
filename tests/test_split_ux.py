"""The split's conveniences: one-tap amounts, undo, paging through a long search, recent categories first, and the
progress shown at every step."""
import server_db
import split_chat
import split_flow
from splits import Line
from tests.local_helpers import ensure_category, insert_transaction

TXN = "tesco"


def _draft(total=5000):
    return split_chat.Draft(TXN, -total, "Tesco")


def _opt(parent, sub, label_text, sub_id):
    return {"label": label_text, "parent_id": parent, "subcategory_id": sub_id}


def _data(markup):
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


def test_one_tap_amounts_stop_below_what_is_left_and_offer_the_rest():
    draft = _draft()
    split_chat.choose(draft, _opt(1, 10, "Food & Drink › Groceries", 10))
    split_chat.take_pence(draft, 4500)                  # £5 left
    _, markup = split_chat.choose(draft, _opt(1, 11, "Food & Drink › Coffee Shops", 11))
    labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
    assert "All £5.00" in labels                        # the rest is always offered
    assert "£10" not in labels and "£20" not in labels  # more than £5 left: not offered


def test_the_quick_amounts_are_offered_when_they_fit():
    draft = _draft()
    _, markup = split_chat.choose(draft, _opt(1, 10, "Food & Drink › Groceries", 10))
    labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
    assert labels[:3] == ["£5", "£10", "£20"]
    assert "All £50.00" in labels


def test_a_tapped_amount_adds_the_part():
    draft = _draft()
    split_chat.choose(draft, _opt(1, 10, "Food & Drink › Groceries", 10))
    text, markup = split_chat.take_pence(draft, 2000)
    assert draft.parts == [Line(1, 10, 2000)] and "£30.00 left" in text


def test_undo_takes_the_last_part_back_and_asks_again():
    draft = _draft()
    split_chat.choose(draft, _opt(1, 10, "Food & Drink › Groceries", 10))
    split_chat.take_pence(draft, 2000)
    split_chat.choose(draft, _opt(1, 11, "Food & Drink › Coffee Shops", 11))
    split_chat.take_pence(draft, 1000)
    text, markup = split_chat.undo(draft, [])
    assert [line.pence for line in draft.parts] == [2000]
    assert draft.part_names == ["Food & Drink › Groceries"]
    assert "£30.00 left" in text
    assert f"splitundo:{TXN}" in _data(markup)


def test_undo_with_no_parts_just_asks_for_the_first_category():
    draft = _draft()
    text, markup = split_chat.undo(draft, [])
    assert draft.parts == [] and "Which category" in text
    assert f"splitundo:{TXN}" not in _data(markup)


def test_the_undo_button_appears_once_there_is_a_part():
    draft = _draft()
    _, markup = split_chat.ask_category(draft, [])
    assert f"splitundo:{TXN}" not in _data(markup)
    split_chat.choose(draft, _opt(1, 10, "Food & Drink › Groceries", 10))
    split_chat.take_pence(draft, 1000)
    _, markup = split_chat.ask_category(draft, [])
    assert f"splitundo:{TXN}" in _data(markup)


def test_a_long_search_shows_a_page_and_a_show_more_button_for_the_rest():
    options = [_opt(1, i, f"Food & Drink › Snack {i}", i) for i in range(12)]
    draft = _draft()
    text, markup = split_chat.search(draft, "snack", options)
    assert len([d for d in _data(markup) if d.startswith("splitcat:")]) == split_chat.SEARCH_LIMIT
    assert f"splitmore:{TXN}:{split_chat.SEARCH_LIMIT}" in _data(markup)
    text, markup = split_chat.search(draft, draft.query, options, offset=split_chat.SEARCH_LIMIT)
    assert len([d for d in _data(markup) if d.startswith("splitcat:")]) == 4
    assert not any(d.startswith("splitmore:") for d in _data(markup))


def test_the_progress_is_shown_at_every_step():
    draft = _draft()
    text, _ = split_chat.ask_category(draft, [])
    assert "£50.00 to split" in text
    split_chat.choose(draft, _opt(1, 10, "Food & Drink › Groceries", 10))
    split_chat.take_pence(draft, 2000)
    text, _ = split_chat.ask_category(draft, [])
    assert "✓ Food & Drink › Groceries" in text and "£30.00 left" in text


def test_recent_categories_come_first_after_the_merchants_own(db, monkeypatch):
    food, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, "old", amount=-50.0, description="x", created_at="2026-08-10 12:00:00")
    db.execute("INSERT INTO split_events (txn_id, lines, source) VALUES ('old', %s, 'dashboard')",
               ['[{"parent_id": %d, "subcategory_id": %d, "pence": 5000}]' % (food, coffee)])
    recent = server_db.recent_split_subcategories(db)
    assert recent and recent[0] == {"id": coffee, "subcategory": "Coffee Shops"}
    monkeypatch.setattr(split_flow, "get_quick_categories", lambda merchant: [{"id": groceries, "subcategory": "Groceries"}])
    quick = split_flow._quick_for(db, None)
    assert [q["subcategory"] for q in quick] == ["Groceries", "Coffee Shops"]


