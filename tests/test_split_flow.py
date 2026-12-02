"""The bot's side of a context-first split: start, the words and amounts, save, then the background sort. The
database, the bot and the Anthropic client are stubbed; the save's checks themselves are in test_splits.py."""
from unittest.mock import MagicMock

import pytest

import contextlib

import split_flow
import splits
from splits import Line


class Recorder:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text, reply_markup))


class FakeCon:
    def __init__(self, amount=-5000):
        self.amount = amount

    def transaction(self):
        return contextlib.nullcontext()

    def execute(self, sql, params=None):
        result = MagicMock()
        if "merchant" in sql:     # the sort's query reads the merchant and the amount together
            result.fetchone.return_value = ("Sainsbury's", self.amount)
        else:
            result.fetchone.return_value = (self.amount,)
        return result


@pytest.fixture
def flow(monkeypatch):
    bot = Recorder()
    con = FakeCon()
    saved = []
    context = []
    monkeypatch.setattr(split_flow, "bot", bot)
    monkeypatch.setattr(split_flow, "label_for", lambda con_, txn: "Sainsbury's")
    monkeypatch.setattr(split_flow, "get_con", lambda: con)
    monkeypatch.setattr(split_flow, "record_context", lambda con_, txn, text, **kw: context.append(text))
    monkeypatch.setattr(split_flow, "_drafts", {})
    # each save is event 7; the sort only writes if the split is still event 7
    def save_and_record(con_, txn, lines, source, record=None):
        saved.append((txn, list(lines), source))
        if record is not None:
            record(con_)
        return 7

    monkeypatch.setattr(splits, "save_context_split", save_and_record)
    monkeypatch.setattr(splits, "latest_event_id", lambda con_, txn: 7)
    # the sort checks its categories against the database; these tests have no categories in it, and
    # test_split_sort covers that check against a real one
    monkeypatch.setattr(splits, "validate", lambda con_, txn, lines: None)
    # no event loop in these tests, so the 10-minute expiry timer is not started
    monkeypatch.setattr(split_flow.asyncio, "create_task", lambda coro: (coro.close(), None)[1])
    return {"bot": bot, "con": con, "saved": saved, "context": context}


def _last_text(bot):
    return bot.sent[-1][1]


def test_start_asks_for_the_words_of_the_first_part_with_no_category_list(flow):
    split_flow.callback(7, "split:tesco")
    text = _last_text(flow["bot"])
    assert "£50.00 to split" in text and "What was the next part" in text
    buttons = [b["callback_data"] for row in flow["bot"].sent[-1][2]["inline_keyboard"] for b in row]
    assert not any(b.startswith("splitcat") for b in buttons)


def test_a_full_split_is_saved_with_its_words_and_then_sorted(flow, monkeypatch):
    bot = flow["bot"]
    # The save starts the sort on a background thread. Record it rather than let it race this test; the test runs
    # the sort itself, below.
    started = []

    class _Deferred:
        def __init__(self, target=None, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            started.append(self)

    monkeypatch.setattr(split_flow.threading, "Thread", _Deferred)
    split_flow.callback(7, "split:tesco")
    split_flow.text(7, "toiletries")
    split_flow.callback(7, "splitamt:tesco:2000")
    split_flow.text(7, "coffee")
    split_flow.text(7, "30")
    assert split_flow.active(7)
    split_flow.callback(7, "splitok:tesco")

    txn, lines, source = flow["saved"][0]
    assert txn == "tesco" and source == "telegram"
    assert lines == [Line(None, None, 2000, "toiletries"), Line(None, None, 3000, "coffee")]
    assert flow["context"] == ["Split: toiletries, coffee"]
    assert not split_flow.active(7)
    assert "Saved" in bot.sent[-1][1] or any("Saved" in m[1] for m in bot.sent)

    # the background sort, run here synchronously
    sorted_parts = [Line(1, 10, 2000, "toiletries"), Line(2, 20, 3000, "coffee")]
    monkeypatch.setattr(split_flow, "subcategory",
                        lambda con, sub_id: {10: (1, "Shopping", "Toiletries"), 20: (2, "Eating out", "Coffee")}[sub_id])
    import app_config
    import split_classify
    monkeypatch.setattr(app_config, "anthropic_key", lambda: "fake-key")
    monkeypatch.setattr(split_classify, "classify_parts", lambda client, parts, merchant, total: sorted_parts)
    assert len(started) == 1
    started[0].target(*started[0].args)

    sorted_msg = bot.sent[-1][1]
    assert sorted_msg.startswith("Sorted:")
    assert "Shopping › Toiletries" in sorted_msg and "Eating out › Coffee" in sorted_msg
    # the typed split, then the sorted one as a new row; the newest is the one that counts
    assert len(flow["saved"]) == 2 and flow["saved"][-1][1] == sorted_parts


def test_a_part_the_sort_cannot_place_says_so(flow, monkeypatch):
    import app_config
    import split_classify
    monkeypatch.setattr(app_config, "anthropic_key", lambda: "fake-key")
    monkeypatch.setattr(split_classify, "classify_parts", lambda client, parts, merchant, total: parts)
    monkeypatch.setattr(splits, "save_context_split", lambda *a, **k: 7)
    split_flow._classify_later(7, "tesco", [Line(None, None, 2000, "mystery"), Line(None, None, 3000, "x")], 7)
    assert "Unclassified (reword it on the dashboard to sort it again)" in flow["bot"].sent[-1][1]


def test_no_anthropic_key_says_the_parts_are_unclassified(flow, monkeypatch):
    import app_config
    monkeypatch.setattr(app_config, "anthropic_key", lambda: None)
    split_flow._classify_later(7, "tesco", [Line(None, None, 2000, "x")], 7)
    assert "Unclassified for now" in flow["bot"].sent[-1][1]


def test_a_refused_save_keeps_the_split_open(flow, monkeypatch):
    def refuse(con, txn, lines, source, record=None):
        raise ValueError("The parts add up to £1.00 more than the payment.")
    monkeypatch.setattr(splits, "save_context_split", refuse)
    split_flow.callback(7, "split:tesco")
    split_flow.text(7, "toiletries")
    split_flow.callback(7, "splitamt:tesco:2000")
    split_flow.callback(7, "splitok:tesco")
    assert "Couldn't save the split" in flow["bot"].sent[-1][1]


def test_cancel_changes_nothing(flow):
    split_flow.callback(7, "split:tesco")
    split_flow.text(7, "toiletries")
    split_flow.callback(7, "splitno:tesco")
    assert flow["saved"] == [] and not split_flow.active(7)
    assert "Nothing was changed" in flow["bot"].sent[-1][1]


def test_a_button_for_another_payment_is_refused(flow):
    split_flow.callback(7, "split:tesco")
    split_flow.callback(7, "splitok:other")
    assert "has ended" in flow["bot"].sent[-1][1]
    assert flow["saved"] == []
