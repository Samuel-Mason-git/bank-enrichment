"""The context-first split, step by step: the words for each part, its amount, the rest, undo, and the checks."""
import pytest

import split_chat
from splits import Line


TXN = "tesco"


def _draft(total=5000):
    return split_chat.Draft(TXN, -total, "Tesco")


def _data(markup):
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


def _labels(markup):
    return [b["text"] for row in markup["inline_keyboard"] for b in row]


def test_the_first_question_asks_for_words_not_a_category():
    text, markup = split_chat.ask_context(_draft())
    assert "£50.00 to split" in text and "What was the next part" in text
    assert not any(d.startswith("splitcat") for d in _data(markup))
    assert f"splitno:{TXN}" in _data(markup)


def test_words_are_taken_and_normalised():
    draft = _draft()
    text, markup = split_chat.take_context(draft, "  toiletries   and  shampoo ")
    assert draft.pending == "toiletries and shampoo" and draft.step == "amount"
    assert "How much of it was" in text


def test_blank_words_are_refused():
    draft = _draft()
    text, markup = split_chat.take_context(draft, "   ")
    assert draft.pending is None and draft.step == "context" and "Type a few words" in text


def test_overlong_words_are_refused():
    draft = _draft()
    text, _ = split_chat.take_context(draft, "x" * (split_chat.MAX_CONTEXT + 1))
    assert draft.pending is None and "Keep it short" in text


def test_a_typed_amount_adds_the_part_with_its_words():
    draft = _draft()
    split_chat.take_context(draft, "coffee")
    text, _ = split_chat.take_amount(draft, "10")
    assert draft.parts == [Line(None, None, 1000, "coffee")]
    assert "£40.00 left" in text


def test_one_tap_amounts_stop_below_what_is_left_and_all_is_always_there():
    draft = _draft()
    split_chat.take_context(draft, "shop")
    split_chat.take_pence(draft, 4500)              # £5 left
    _, markup = split_chat.take_context(draft, "milk")
    labels = _labels(markup)
    assert "All £5.00" in labels
    assert not any(l.startswith("£") for l in labels)   # no quick amount is at or above £5


def test_the_rest_part_takes_what_is_left_without_asking_an_amount():
    draft = _draft()
    split_chat.take_context(draft, "toiletries")
    split_chat.take_pence(draft, 2000)
    draft.rest_next = True
    text, markup = split_chat.take_context(draft, "groceries")
    assert draft.parts[-1] == Line(None, None, 3000, "groceries")
    assert draft.step == "confirm" and "Save this split?" in text


def test_an_amount_more_than_is_left_is_refused():
    draft = _draft()
    split_chat.take_context(draft, "x")
    text, _ = split_chat.take_amount(draft, "60")
    assert draft.parts == [] and "more than" in text


def test_an_amount_with_no_words_is_refused():
    draft = _draft()
    text, _ = split_chat.take_amount(draft, "10")
    assert "Tell me what the part was first" in text and draft.parts == []


def test_undo_takes_the_last_part_back_and_asks_its_words_again():
    draft = _draft()
    split_chat.take_context(draft, "toiletries")
    split_chat.take_pence(draft, 2000)
    split_chat.take_context(draft, "coffee")
    split_chat.take_pence(draft, 1000)
    text, markup = split_chat.undo(draft)
    assert [p.context for p in draft.parts] == ["toiletries"]
    assert "£30.00 left" in text and draft.step == "context"


def test_confirm_only_when_nothing_is_left_and_it_checks_the_total():
    draft = _draft()
    split_chat.take_context(draft, "toiletries")
    split_chat.take_pence(draft, 2000)
    split_chat.take_context(draft, "coffee")
    text, markup = split_chat.take_pence(draft, 3000)
    assert draft.step == "confirm" and "Save this split?" in text
    assert _data(markup)[0] == f"splitok:{TXN}"


def test_one_part_that_is_the_whole_payment_is_not_offered_for_saving():
    draft = _draft()
    split_chat.take_context(draft, "toiletries")
    text, markup = split_chat.take_pence(draft, 5000)
    assert draft.step == "context" and "at least 2 parts" in text
    assert not any(d.startswith("splitok") for d in _data(markup))


def test_the_summary_lists_each_part_with_its_words():
    draft = _draft()
    split_chat.take_context(draft, "toiletries")
    split_chat.take_pence(draft, 2000)
    split_chat.take_context(draft, "coffee")
    split_chat.take_pence(draft, 3000)
    assert split_chat.summary_lines(draft) == "toiletries  £20.00\ncoffee  £30.00"


def test_words_with_html_characters_are_escaped_on_screen():
    draft = split_chat.Draft(TXN, -5000, "Tom & Jerry")
    split_chat.take_context(draft, "<b>x</b>")
    text, _ = split_chat.take_pence(draft, 1000)
    assert "&lt;b&gt;x&lt;/b&gt;" in text


@pytest.mark.parametrize("pence", [0, -1])
def test_a_zero_or_negative_part_is_refused(pence):
    draft = _draft()
    split_chat.take_context(draft, "x")
    text, _ = split_chat.take_pence(draft, pence)
    assert draft.parts == []
