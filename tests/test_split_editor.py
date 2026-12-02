"""The split editor on the payment details page: describe each part in words, give its amount, save. The save goes
through the same checks and the same sort as the Telegram bot, so these check the page's side of it."""
import streamlit as st
from pathlib import Path

from streamlit.testing.v1 import AppTest

import app_config
import split_classify
import split_store
from splits import Line
from tests.local_helpers import ensure_category, insert_transaction, label

_DASHBOARD_PATH = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _tesco(db):
    ensure_category(db, "Food & Drink", "Groceries")
    ensure_category(db, "Food & Drink", "Coffee Shops")
    ensure_category(db, "Personal Care & Consumables", "Toiletries")
    insert_transaction(db, "tesco", amount=-50.0, description="Tesco", merchant_name="Tesco",
                       created_at="2026-08-10 12:00:00")
    label(db, "tesco", "Food & Drink", "Groceries")


def _page() -> AppTest:
    st.cache_data.clear()
    at = AppTest.from_file(_DASHBOARD_PATH, default_timeout=30)
    at.switch_page("views/payment.py")
    at.run()
    at.selectbox(key="payment_id").set_value("tesco").run()
    return at


def _no_key(monkeypatch):
    monkeypatch.setattr(app_config, "anthropic_key", lambda: None)


def test_saving_a_split_stores_its_words_and_the_rest(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    at = _page()
    at.text_input(key="split_words_0").set_value("toiletries")
    at.text_input(key="split_amt_0").set_value("20")
    at.text_input(key="split_words_1").set_value("coffee")
    at.text_input(key="split_amt_1").set_value("10")
    at.text_input(key="split_words_2").set_value("groceries")
    at.text_input(key="split_amt_2").set_value("")          # takes the rest
    at.button(key="split_save").click().run()

    assert not at.exception
    lines = split_store.get_split("tesco")
    assert sorted((l["pence"], l["context"]) for l in lines) == [
        (1000, "coffee"), (2000, "groceries"), (2000, "toiletries")]
    assert sum(l["pence"] for l in lines) == 5000


def test_the_words_become_the_payments_context(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    at = _page()
    at.text_input(key="split_words_0").set_value("toiletries")
    at.text_input(key="split_amt_0").set_value("20")
    at.text_input(key="split_words_1").set_value("coffee")
    at.text_input(key="split_amt_1").set_value("")
    at.button(key="split_save").click().run()

    row = db.execute("SELECT user_context FROM context_events WHERE txn_id = 'tesco' ORDER BY event_id DESC "
                     "LIMIT 1").fetchone()
    assert row[0] == "Split: toiletries, coffee"


def test_the_parts_are_sorted_into_categories_when_the_classifier_places_them(db, monkeypatch):
    _tesco(db)
    monkeypatch.setattr(app_config, "anthropic_key", lambda: "fake-key")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")

    def fake_classify(client, parts, merchant, total):
        return [Line(parent, groceries, 3000, "groceries"), Line(parent, coffee, 2000, "coffee")]

    monkeypatch.setattr(split_classify, "classify_parts", fake_classify)
    at = _page()
    at.text_input(key="split_words_0").set_value("groceries")
    at.text_input(key="split_amt_0").set_value("30")
    at.text_input(key="split_words_1").set_value("coffee")
    at.text_input(key="split_amt_1").set_value("")
    at.button(key="split_save").click().run()

    assert not at.exception
    current = split_store.get_split("tesco")
    assert {(l["subcategory_id"], l["pence"]) for l in current} == {(groceries, 3000), (coffee, 2000)}
    assert any("Each part has been sorted" in s.value for s in at.success)


def test_a_part_the_classifier_cannot_place_stays_unclassified_and_is_saved(db, monkeypatch):
    _tesco(db)
    monkeypatch.setattr(app_config, "anthropic_key", lambda: "fake-key")
    monkeypatch.setattr(split_classify, "classify_parts", lambda client, parts, merchant, total: parts)
    at = _page()
    at.text_input(key="split_words_0").set_value("mystery")
    at.text_input(key="split_amt_0").set_value("20")
    at.text_input(key="split_words_1").set_value("other")
    at.text_input(key="split_amt_1").set_value("")
    at.button(key="split_save").click().run()

    lines = split_store.get_split("tesco")
    assert sum(l["pence"] for l in lines) == 5000
    assert all(l.get("subcategory_id") is None for l in lines)


def test_a_part_without_words_is_refused_and_nothing_is_saved(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    at = _page()
    at.text_input(key="split_amt_0").set_value("30")         # an amount with nothing said about it
    at.text_input(key="split_words_1").set_value("coffee")
    at.text_input(key="split_amt_1").set_value("20")
    at.button(key="split_save").click().run()

    assert any("Say what part 1 was" in e.value for e in at.error)
    assert split_store.get_split("tesco") == []


def test_a_split_that_does_not_add_up_says_so_and_saves_nothing(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    at = _page()
    at.text_input(key="split_words_0").set_value("groceries")
    at.text_input(key="split_amt_0").set_value("30")
    at.text_input(key="split_words_1").set_value("coffee")
    at.text_input(key="split_amt_1").set_value("10")
    at.button(key="split_save").click().run()

    assert any("still to be given" in e.value for e in at.error)
    assert split_store.get_split("tesco") == []


def test_clearing_the_split_puts_the_payment_back(db, monkeypatch):
    _tesco(db)
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    split_store.set_split("tesco", [{"parent_id": parent, "subcategory_id": groceries, "pence": 3000},
                                    {"parent_id": parent, "subcategory_id": coffee, "pence": 2000}],
                          source="dashboard")
    at = _page()
    at.button(key="split_clear").click().run()
    assert split_store.get_split("tesco") == []


def test_a_skipped_payment_shows_why_it_cannot_be_split_and_no_form(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    from payment_store import set_context
    set_context("tesco", "Declined (CARD_REQUIRES_ACTIVATION)", skipped=True)
    at = _page()
    assert not at.exception
    assert any("is skipped" in i.value for i in at.info)
    assert not any(b.key == "split_save" for b in at.button)


def test_an_existing_split_fills_the_form_so_one_part_can_be_changed(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    split_store.set_split("tesco", [
        {"parent_id": None, "subcategory_id": None, "pence": 2000, "context": "toiletries"},
        {"parent_id": None, "subcategory_id": None, "pence": 3000, "context": "groceries"},
    ], source="dashboard")
    at = _page()
    assert at.text_input(key="split_words_0").value == "toiletries"
    assert at.text_input(key="split_amt_0").value == "20.00"
    assert at.text_input(key="split_words_1").value == "groceries"
    assert at.text_input(key="split_amt_1").value == "30.00"


def test_unplaced_parts_are_counted_on_the_page(db, monkeypatch):
    _tesco(db)
    _no_key(monkeypatch)
    split_store.set_split("tesco", [
        {"parent_id": None, "subcategory_id": None, "pence": 2000, "context": "mystery"},
        {"parent_id": None, "subcategory_id": None, "pence": 3000, "context": "other"},
    ], source="dashboard")
    at = _page()
    assert any("2 part(s) aren't in a category yet" in w.value for w in at.warning)
